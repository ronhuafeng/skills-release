package sessionmanagement

import (
	"os"
	"os/exec"
	"path/filepath"
	"testing"
)

func TestMainCheckoutAcceptsOnlyTheMainWorkingTree(t *testing.T) {
	if _, err := exec.LookPath("git"); err != nil {
		t.Skip("git is not installed")
	}
	base, err := filepath.EvalSymlinks(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	repo := filepath.Join(base, "repo")
	run := func(dir string, args ...string) {
		t.Helper()
		command := exec.Command("git", args...)
		command.Dir = dir
		command.Env = append(os.Environ(), "GIT_AUTHOR_NAME=t", "GIT_AUTHOR_EMAIL=t@t", "GIT_COMMITTER_NAME=t", "GIT_COMMITTER_EMAIL=t@t")
		if output, err := command.CombinedOutput(); err != nil {
			t.Fatalf("git %v: %v: %s", args, err, output)
		}
	}
	if err := os.MkdirAll(filepath.Join(repo, "sub"), 0o700); err != nil {
		t.Fatal(err)
	}
	run(repo, "init", "-q", "-b", "main")
	run(repo, "commit", "-q", "--allow-empty", "-m", "init")
	run(repo, "worktree", "add", "-q", "-b", "feature", filepath.Join(base, "linked"))

	checkout, err := mainCheckout(repo)
	if err != nil || checkout.Branch != "main" || checkout.SHA == "" {
		t.Fatalf("main checkout = %#v, error = %v", checkout, err)
	}
	if _, err := mainCheckout(filepath.Join(base, "linked")); err == nil {
		t.Fatal("a linked worktree must be refused")
	}
	if _, err := mainCheckout(filepath.Join(repo, "sub")); err == nil {
		t.Fatal("a directory below the top must be refused")
	}
}
