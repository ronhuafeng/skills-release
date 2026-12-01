package sessionmanagement

import (
	"os"
	"os/exec"
	"path/filepath"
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

func TestSwapMovesTreeAsideOnceAndRefusesRepeat(t *testing.T) {
	previous := codexRunning
	codexRunning = func() (bool, error) { return false, nil }
	t.Cleanup(func() { codexRunning = previous })

	home, err := filepath.EvalSymlinks(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	writeSplitSource(t, home, t.TempDir(), "019f5eb8-06b5-7813-84a2-f5ec6b85a473")
	if err := os.WriteFile(filepath.Join(home, "state_5.sqlite"), []byte("db"), 0o600); err != nil {
		t.Fatal(err)
	}
	staged := filepath.Join(filepath.Dir(home), filepath.Base(home)+"-swap-stage")
	t.Cleanup(func() { os.RemoveAll(staged) })
	if _, err := StageStore(StageRequest{CodexHome: home, OutputCodexHome: staged}); err != nil {
		t.Fatal(err)
	}
	receiptPath := filepath.Join(t.TempDir(), "swap-receipt.json")
	state := t.TempDir()
	if err := os.WriteFile(filepath.Join(state, "state_5.sqlite"), []byte("carried"), 0o600); err != nil {
		t.Fatal(err)
	}

	if _, err := SwapStore(home, staged, receiptPath, ""); err == nil {
		t.Fatal("a swap without carried databases must be refused")
	}
	codexRunning = func() (bool, error) { return true, nil }
	if _, err := SwapStore(home, staged, receiptPath, state); err == nil {
		t.Fatal("a running Codex must refuse the swap")
	}
	codexRunning = func() (bool, error) { return false, nil }

	receipt, err := SwapStore(home, staged, receiptPath, state)
	if err != nil || receipt.Status != "swapped" {
		t.Fatalf("receipt = %#v, error = %v", receipt, err)
	}
	for _, move := range receipt.Moves {
		if !move.Done {
			t.Fatalf("move not done: %#v", move)
		}
	}
	if _, err := os.Stat(filepath.Join(receipt.AsideDir, "state_5.sqlite")); err != nil {
		t.Fatal("the old database must be kept aside")
	}
	if content, err := os.ReadFile(filepath.Join(home, "state_5.sqlite")); err != nil || string(content) != "carried" {
		t.Fatal("the carried database must replace the live one")
	}
	if inventory, err := InspectStore(home); err != nil || len(inventory.Threads) != 1 {
		t.Fatalf("live home after swap = %#v, %v", inventory, err)
	}
	if _, err := SwapStore(home, staged, receiptPath, state); err == nil {
		t.Fatal("an existing receipt must refuse a second swap")
	}
}

func TestSwapRefusesWhenSourceChangedAfterStage(t *testing.T) {
	previous := codexRunning
	codexRunning = func() (bool, error) { return false, nil }
	t.Cleanup(func() { codexRunning = previous })

	home, err := filepath.EvalSymlinks(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	path := writeSplitSource(t, home, t.TempDir(), "019f5eb8-06b5-7813-84a2-f5ec6b85a473")
	staged := filepath.Join(filepath.Dir(home), filepath.Base(home)+"-swap-stage")
	t.Cleanup(func() { os.RemoveAll(staged) })
	if _, err := StageStore(StageRequest{CodexHome: home, OutputCodexHome: staged}); err != nil {
		t.Fatal(err)
	}
	file, err := os.OpenFile(path, os.O_APPEND|os.O_WRONLY, 0o600)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := file.WriteString(`{"timestamp":"2026-01-01T00:00:13Z","ordinal":13,"type":"turn_context","payload":{}}` + "\n"); err != nil {
		t.Fatal(err)
	}
	file.Close()
	receipt, err := SwapStore(home, staged, filepath.Join(t.TempDir(), "receipt.json"), t.TempDir())
	if err == nil || receipt.Status != "refused" || len(receipt.Moves) != 0 {
		t.Fatalf("a changed source must refuse before any move: %#v, %v", receipt, err)
	}
}
