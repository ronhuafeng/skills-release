package sessionmanagement

import (
	"context"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"

	"github.com/ronhuafeng/llm-go/codexsdk/protocolv2"
)

// RebindRequest moves one local root thread to another working directory on
// the same machine, typically from a removed Codex worktree back to the
// repository it was made from.
type RebindRequest struct {
	CodexHome string `json:"codex_home"`
	ThreadID  string `json:"thread_id"`
	CWD       string `json:"cwd"`
}

// RebindResult reports what the thread was bound to before and after.
type RebindResult struct {
	ThreadID  string `json:"thread_id"`
	OldCWD    string `json:"old_cwd"`
	CWD       string `json:"cwd"`
	OldBranch string `json:"old_branch,omitempty"`
	Branch    string `json:"branch,omitempty"`
	SHA       string `json:"sha,omitempty"`
}

type gitCheckout struct {
	Branch string
	SHA    string
	Origin string
}

// mainCheckout requires cwd to be the top of a repository's main working tree,
// not a linked worktree, and returns its current branch, commit, and origin.
func mainCheckout(cwd string) (gitCheckout, error) {
	git := func(args ...string) (string, error) {
		output, err := exec.Command("git", append([]string{"-C", cwd}, args...)...).Output()
		return strings.TrimSpace(string(output)), err
	}
	top, err := git("rev-parse", "--show-toplevel")
	if err != nil {
		return gitCheckout{}, fmt.Errorf("%s is not inside a Git repository", cwd)
	}
	resolved, err := filepath.EvalSymlinks(cwd)
	if err != nil {
		return gitCheckout{}, err
	}
	if top != resolved {
		return gitCheckout{}, fmt.Errorf("%s is not the top of its repository (%s is)", cwd, top)
	}
	gitDir, err := git("rev-parse", "--absolute-git-dir")
	if err != nil {
		return gitCheckout{}, err
	}
	commonDir, err := git("rev-parse", "--path-format=absolute", "--git-common-dir")
	if err != nil {
		return gitCheckout{}, err
	}
	if filepath.Clean(gitDir) != filepath.Clean(commonDir) {
		return gitCheckout{}, fmt.Errorf("%s is a linked worktree, not the main checkout", cwd)
	}
	checkout := gitCheckout{}
	checkout.Branch, _ = git("symbolic-ref", "--quiet", "--short", "HEAD")
	checkout.SHA, _ = git("rev-parse", "HEAD")
	checkout.Origin, _ = git("remote", "get-url", "origin")
	return checkout, nil
}

// RebindThread binds one idle root thread to cwd through the native resume
// override, which Codex persists as a settings record in the thread's own
// history, then points the thread's Git metadata at cwd's checkout. Codex
// must not be running, so the command's own app-server is the only writer.
// Each mutation is issued once.
func RebindThread(ctx context.Context, req RebindRequest) (RebindResult, error) {
	result := RebindResult{ThreadID: req.ThreadID, CWD: req.CWD}
	if !absoluteCleanPath(req.CodexHome) || !absoluteCleanPath(req.CWD) {
		return result, fmt.Errorf("codex home and cwd must be absolute clean paths")
	}
	if info, err := os.Stat(req.CWD); err != nil || !info.IsDir() {
		return result, fmt.Errorf("cwd is not an existing directory: %s", req.CWD)
	}
	checkout, err := mainCheckout(req.CWD)
	if err != nil {
		return result, err
	}
	running, err := codexRunning()
	if err != nil || running {
		return result, fmt.Errorf("Codex must not be running (running=%v, error=%v)", running, err)
	}

	client, err := homeAppServer(req.CodexHome, "session-management-rebind")
	if err != nil {
		return result, err
	}
	threads := client.Threads()
	read, err := threads.Read(ctx, protocolv2.ThreadReadParams{ThreadID: req.ThreadID})
	if err != nil {
		client.Close()
		return result, fmt.Errorf("read thread: %w", err)
	}
	result.OldCWD = read.Thread.CWD
	if info, ok := nullableValue(read.Thread.GitInfo); ok {
		result.OldBranch, _ = nullableValue(info.Branch)
	}
	if _, isSubagent := nullableValue(read.Thread.ParentThreadID); isSubagent {
		client.Close()
		return result, fmt.Errorf("thread is a subagent; rebind its root thread")
	}
	if read.Thread.Status.Kind() != protocolv2.ThreadStatusKindNotLoaded {
		client.Close()
		return result, fmt.Errorf("thread is %s, want notLoaded", read.Thread.Status.Kind())
	}
	if read.Thread.CWD == req.CWD {
		client.Close()
		return result, fmt.Errorf("thread is already bound to %s", req.CWD)
	}
	if _, err := threads.Resume(ctx, protocolv2.ThreadResumeParams{
		ThreadID: req.ThreadID, CWD: protocolv2.Value(req.CWD),
	}); err != nil {
		client.Close()
		return result, fmt.Errorf("resume with the new cwd (issued once; do not repeat): %w", err)
	}
	gitInfo := protocolv2.ThreadMetadataGitInfoUpdateParams{}
	if checkout.Branch != "" {
		gitInfo.Branch = protocolv2.Value(checkout.Branch)
	}
	if checkout.SHA != "" {
		gitInfo.SHA = protocolv2.Value(checkout.SHA)
	}
	if checkout.Origin != "" {
		gitInfo.OriginURL = protocolv2.Value(checkout.Origin)
	}
	if _, err := threads.MetadataUpdate(ctx, protocolv2.ThreadMetadataUpdateParams{
		ThreadID: req.ThreadID, GitInfo: protocolv2.Value(gitInfo),
	}); err != nil {
		client.Close()
		return result, fmt.Errorf("update Git metadata (cwd already rebound; do not resume again): %w", err)
	}
	if err := client.Close(); err != nil {
		return result, err
	}

	// Read back through a fresh app-server, which loads only persisted state.
	verify, err := homeAppServer(req.CodexHome, "session-management-rebind-verify")
	if err != nil {
		return result, err
	}
	defer verify.Close()
	after, err := verify.Threads().Read(ctx, protocolv2.ThreadReadParams{ThreadID: req.ThreadID})
	if err != nil {
		return result, fmt.Errorf("read back: %w", err)
	}
	if after.Thread.CWD != req.CWD {
		return result, fmt.Errorf("read back cwd %s, want %s", after.Thread.CWD, req.CWD)
	}
	if info, ok := nullableValue(after.Thread.GitInfo); ok {
		result.Branch, _ = nullableValue(info.Branch)
		result.SHA, _ = nullableValue(info.SHA)
	}
	if checkout.Branch != "" && result.Branch != checkout.Branch {
		return result, fmt.Errorf("read back branch %s, want %s", result.Branch, checkout.Branch)
	}
	return result, nil
}
