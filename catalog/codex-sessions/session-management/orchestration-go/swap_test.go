package sessionmanagement

import (
	"os/exec"
	"regexp"
	"testing"
)

func TestCodexProcessPatternMatchesDesktopHelpers(t *testing.T) {
	if _, err := exec.LookPath("pgrep"); err != nil {
		t.Skip("pgrep is not installed")
	}
	pattern := regexp.MustCompile(codexProcessPattern)
	for _, command := range []string{
		"/Applications/ChatGPT.app/Contents/Frameworks/Codex Framework.framework/Versions/1/Helpers/Codex (Renderer)",
		"/Applications/ChatGPT.app/Contents/MacOS/ChatGPT",
		"/Applications/Codex.app/Contents/MacOS/Codex",
		"codex app-server --stdio",
	} {
		if !pattern.MatchString(command) {
			t.Fatalf("pattern misses %q", command)
		}
	}
	if pattern.MatchString("/usr/bin/ssh host codex-session-management") {
		t.Fatal("pattern matches an unrelated command")
	}
}
