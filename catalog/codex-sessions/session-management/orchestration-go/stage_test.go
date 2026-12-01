package sessionmanagement

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"

	rollout "github.com/ronhuafeng/skills/harnesses/codex/rollout-go"
)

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
