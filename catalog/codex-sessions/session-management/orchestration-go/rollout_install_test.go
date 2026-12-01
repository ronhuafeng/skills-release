package sessionmanagement

import (
	"os"
	"path/filepath"
	"testing"
)

func TestLocalCollisionSeesCompressedAndSegmentFiles(t *testing.T) {
	id := "019f5eb8-06b5-7813-84a2-f5ec6b85a473"
	for _, name := range []string{
		"rollout-2026-01-01T00-00-00-" + id + ".jsonl.zst",
		"rollout-2026-01-01T00-00-00-" + id + "_019f5eb8-06b5-7813-84a2-f5ec6b85a474.jsonl",
	} {
		home := t.TempDir()
		path := filepath.Join(home, "archived_sessions", name)
		if err := os.MkdirAll(filepath.Dir(path), 0o700); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(path, []byte("x"), 0o600); err != nil {
			t.Fatal(err)
		}
		collides, err := localRolloutIDCollision(home, id)
		if err != nil || !collides {
			t.Fatalf("%s: collides = %v, error = %v", name, collides, err)
		}
	}
}
