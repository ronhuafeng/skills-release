package sessionmanagement

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"testing"

	rollout "github.com/ronhuafeng/skills/harnesses/codex/rollout-go"
)

var leadingOrdinal = regexp.MustCompile(`"ordinal":[0-9]+,`)

func TestStageReplacesSplitSourceAndRepairsItsFamily(t *testing.T) {
	home, err := filepath.EvalSymlinks(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	rootID := "019f5eb8-06b5-7813-84a2-f5ec6b85a473"
	childID := "019f5eb8-06b5-7813-84a2-f5ec6b85a474"
	forkID := "019f5eb8-06b5-7813-84a2-f5ec6b85a475"
	otherID := "019f5eb8-06b5-7813-84a2-f5ec6b85a476"
	rootPath := writeSplitSource(t, home, t.TempDir(), rootID)
	rootRaw, err := os.ReadFile(rootPath)
	if err != nil {
		t.Fatal(err)
	}
	rootLines := strings.Split(strings.TrimSpace(string(rootRaw)), "\n")
	prefix := len(strings.Join(rootLines[:7], "\n")) + 1
	day := filepath.Dir(rootPath)
	write := func(name string, lines ...string) {
		t.Helper()
		if err := os.WriteFile(filepath.Join(day, name), []byte(strings.Join(lines, "\n")+"\n"), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	meta := func(ordinal int, id string, stamp string, extra string) string {
		return fmt.Sprintf(`{"timestamp":%q,"ordinal":%d,"type":"session_meta","payload":{"id":%q,"session_id":%q,"timestamp":%q,"cwd":"/work","originator":"codex_cli_rs","cli_version":"0.144.1","history_mode":"paginated"%s}}`,
			stamp, ordinal, id, id, stamp, extra)
	}
	write("rollout-2026-01-01T00-00-10-"+childID+".jsonl",
		meta(0, childID, "2026-01-01T00:00:10Z", fmt.Sprintf(`,"parent_thread_id":%q,"forked_from_id":%q,"source":{"subagent":{"thread_spawn":{"parent_thread_id":%q,"depth":1}}}`, rootID, rootID, rootID)),
		`{"timestamp":"2026-01-01T00:00:11Z","ordinal":1,"type":"turn_context","payload":{"model":"gpt-test"}}`)
	write("rollout-2026-01-02T00-00-00-"+forkID+".jsonl",
		meta(7, forkID, "2026-01-02T00:00:00Z", fmt.Sprintf(`,"source":"cli","forked_from_id":%q,"forked_from_ordinal_exclusive":7,"history_base":{"thread_id":%q,"end_ordinal_exclusive":7,"end_byte_offset":%d}`, rootID, rootID, prefix)),
		`{"timestamp":"2026-01-02T00:00:01Z","ordinal":8,"type":"turn_context","payload":{"model":"gpt-test"}}`)
	write("rollout-2026-01-03T00-00-00-"+otherID+".jsonl", meta(0, otherID, "2026-01-03T00:00:00Z", `,"source":"cli"`))

	_, receipt, err := inspectAll(t, PartitionInspectRequest{CodexHome: home, SessionID: rootID})
	if err != nil {
		t.Fatal(err)
	}
	plan, err := PlanPartition(context.Background(), PartitionPlanRequest{Receipt: receipt, Parts: standardSplitIntent()})
	if err != nil {
		t.Fatal(err)
	}
	bundle := filepath.Join(filepath.Dir(home), filepath.Base(home)+"-bundle")
	split, err := ExecuteSplit(context.Background(), SplitExecuteRequest{Plan: plan, OutputCodexHome: bundle})
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { os.RemoveAll(bundle) })
	manifest, err := readSplitManifest(split.ManifestPath)
	if err != nil {
		t.Fatal(err)
	}

	output := filepath.Join(filepath.Dir(home), filepath.Base(home)+"-stage")
	t.Cleanup(func() { os.RemoveAll(output) })
	result, err := StageStore(StageRequest{CodexHome: home, OutputCodexHome: output, SplitManifests: []string{split.ManifestPath}})
	if err != nil {
		t.Fatal(err)
	}
	if result.Actions["copied"] != 1 || result.Actions["replaced"] != 1 || result.Actions["rewritten"] != 2 {
		t.Fatalf("actions = %v", result.Actions)
	}
	check, err := CheckStage(home, output)
	if err != nil || len(check.Problems) != 0 || check.StagedThreads != 5 {
		t.Fatalf("check = %#v, error = %v", check, err)
	}
	staged, err := InspectStore(output)
	if err != nil {
		t.Fatal(err)
	}
	parts := map[string]bool{manifest.Parts[0].SessionID: true, manifest.Parts[1].SessionID: true}
	for _, thread := range staged.Threads {
		switch thread.ID {
		case rootID:
			t.Fatal("the split source must not be staged")
		case childID:
			if thread.ParentThreadID != manifest.Parts[1].SessionID || thread.ForkedFromID != manifest.Parts[1].SessionID {
				t.Fatalf("child lineage = %#v", thread)
			}
		case forkID:
			if thread.ForkedFromID != manifest.Parts[0].SessionID || !thread.SelfContained {
				t.Fatalf("fork lineage = %#v", thread)
			}
		}
		if len(thread.MissingLineage) != 0 {
			t.Fatalf("%s lineage gap %v", thread.ID, thread.MissingLineage)
		}
		if thread.ID != otherID && (len(thread.Files) != 1 || !thread.Files[0].Compressed) {
			t.Fatalf("%s: a written thread must be stored compressed: %#v", thread.ID, thread.Files)
		}
		if parts[thread.ID] {
			meta, err := rollout.HistoryFileMeta(thread.Files[0].Path)
			if err != nil || string(meta.Source) != `"cli"` {
				t.Fatalf("part %s must keep the source origin: %s, %v", thread.ID, meta.Source, err)
			}
		}
		delete(parts, thread.ID)
	}
	if len(parts) != 0 {
		t.Fatalf("parts not staged: %v", parts)
	}

	var stageManifest StageManifest
	raw, err := os.ReadFile(result.ManifestPath)
	if err != nil || json.Unmarshal(raw, &stageManifest) != nil {
		t.Fatal(err)
	}
	for _, thread := range stageManifest.Threads {
		if thread.SourceThreadID == forkID {
			corrupted := filepath.Join(output, thread.Files[0].Path)
			if err := os.WriteFile(corrupted, []byte("{}\n"), 0o600); err != nil {
				t.Fatal(err)
			}
		}
	}
	check, err = CheckStage(home, output)
	if err != nil || len(check.Problems) == 0 {
		t.Fatalf("a corrupted staged file must be reported: %#v, %v", check, err)
	}
	if _, err := StageStore(StageRequest{CodexHome: home, OutputCodexHome: output}); err == nil {
		t.Fatal("an existing output home must be refused")
	}
}

func TestExecuteSplitAcceptsSelfContainedFork(t *testing.T) {
	home := t.TempDir()
	sourceID := "019f5eb8-06b5-7813-84a2-f5ec6b85a473"
	path := writeSplitSource(t, home, t.TempDir(), sourceID)
	raw, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	raw = []byte(strings.Replace(string(raw), `"history_mode":"paginated"`,
		`"history_mode":"paginated","forked_from_id":"019f68b8-f505-78b2-9be4-2722630ce29d","forked_from_ordinal_exclusive":4`, 1))
	if err := os.WriteFile(path, raw, 0o600); err != nil {
		t.Fatal(err)
	}
	_, receipt, err := inspectAll(t, PartitionInspectRequest{CodexHome: home, SessionID: sourceID})
	if err != nil {
		t.Fatal(err)
	}
	plan, err := PlanPartition(context.Background(), PartitionPlanRequest{Receipt: receipt, Parts: standardSplitIntent()})
	if err != nil {
		t.Fatal(err)
	}
	bundle := filepath.Join(t.TempDir(), "bundle")
	if _, err := ExecuteSplit(context.Background(), SplitExecuteRequest{Plan: plan, OutputCodexHome: bundle}); err != nil {
		t.Fatal(err)
	}
	staged, err := InspectStore(bundle)
	if err != nil || len(staged.Threads) != 2 {
		t.Fatalf("staged = %#v, error = %v", staged, err)
	}
	for _, thread := range staged.Threads {
		if thread.ForkedFromID != "" {
			t.Fatalf("generated part kept fork lineage: %#v", thread)
		}
	}
}

func TestPartitionAcceptsCallOutputAfterNextTurnStarts(t *testing.T) {
	home := t.TempDir()
	sourceID := "019f5eb8-06b5-7813-84a2-f5ec6b85a473"
	path := writeSplitSource(t, home, t.TempDir(), sourceID)
	raw, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	lines := strings.Split(strings.TrimSpace(string(raw)), "\n")
	// Leave call-1 open across turn-2's start and deliver its output inside
	// turn-2, as Codex does when a turn is steered while a call runs.
	output := lines[4]
	lines = append(lines[:4], lines[5:]...)
	moved := []string{}
	for index, line := range lines {
		moved = append(moved, line)
		if strings.Contains(line, `"message":"second"`) {
			moved = append(moved, output)
			moved = append(moved, lines[index+1:]...)
			break
		}
	}
	for index := range moved {
		moved[index] = leadingOrdinal.ReplaceAllString(moved[index], fmt.Sprintf(`"ordinal":%d,`, index))
	}
	if err := os.WriteFile(path, []byte(strings.Join(moved, "\n")+"\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	windows, receipt, err := inspectAll(t, PartitionInspectRequest{CodexHome: home, SessionID: sourceID})
	if err != nil {
		t.Fatal(err)
	}
	if receipt.TailOpen {
		t.Fatal("a delivered detached call must not leave the tail open")
	}
	candidates := 0
	for _, window := range windows {
		candidates += len(window.CutCandidates)
	}
	if candidates != 1 {
		t.Fatalf("a turn that started across an open call must not be a cut candidate; got %d candidates", candidates)
	}
}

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

	codexRunning = func() (bool, error) { return true, nil }
	if _, err := SwapStore(home, staged, receiptPath, ""); err == nil {
		t.Fatal("a running Codex must refuse the swap")
	}
	codexRunning = func() (bool, error) { return false, nil }

	receipt, err := SwapStore(home, staged, receiptPath, "")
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
	if _, err := os.Stat(filepath.Join(home, "state_5.sqlite")); !os.IsNotExist(err) {
		t.Fatal("the database must be moved out of the live home")
	}
	if inventory, err := InspectStore(home); err != nil || len(inventory.Threads) != 1 {
		t.Fatalf("live home after swap = %#v, %v", inventory, err)
	}
	if _, err := SwapStore(home, staged, receiptPath, ""); err == nil {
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
	receipt, err := SwapStore(home, staged, filepath.Join(t.TempDir(), "receipt.json"), "")
	if err == nil || receipt.Status != "refused" || len(receipt.Moves) != 0 {
		t.Fatalf("a changed source must refuse before any move: %#v, %v", receipt, err)
	}
}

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
