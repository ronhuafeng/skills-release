package sessionmanagement

import (
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestDigestShowsUserMessagesAndFinalAnswersOfRoots(t *testing.T) {
	home := t.TempDir()
	rootID := "019f5eb8-06b5-7813-84a2-f5ec6b85a473"
	childID := "019f5eb8-06b5-7813-84a2-f5ec6b85a474"
	rootPath := writeSplitSource(t, home, t.TempDir(), rootID)
	child := fmt.Sprintf(`{"timestamp":"2026-01-01T00:00:10Z","ordinal":0,"type":"session_meta","payload":{"id":%q,"session_id":%q,"timestamp":"2026-01-01T00:00:10Z","cwd":"/work","originator":"t","cli_version":"1","history_mode":"paginated","source":{"subagent":{"thread_spawn":{"parent_thread_id":%q}}}}}`+"\n", childID, childID, rootID)
	if err := os.WriteFile(filepath.Join(filepath.Dir(rootPath), "rollout-2026-01-01T00-00-10-"+childID+".jsonl"), []byte(child), 0o600); err != nil {
		t.Fatal(err)
	}
	digests, err := DigestStore(home, false)
	if err != nil || len(digests) != 1 {
		t.Fatalf("digests = %#v, error = %v", digests, err)
	}
	digest := digests[0]
	if digest.ID != rootID || digest.Source != "cli" || digest.UserMessages != 2 ||
		strings.Join(digest.Users, "|") != "first|second" || strings.Join(digest.Finals, "|") != "done one|done two" {
		t.Fatalf("digest = %#v", digest)
	}
	if got := clipRunes("ab  c\ndé", 4); got != "ab c…" {
		t.Fatalf("clip = %q", got)
	}
}
