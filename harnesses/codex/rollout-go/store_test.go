package rollout

import (
	"bytes"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/klauspost/compress/zstd"
	jsonl "github.com/ronhuafeng/skills/harnesses/codex/jsonl-go"
)

const (
	storeThreadA  = "019f5eb8-06b5-7813-84a2-f5ec6b85a473"
	storeSegmentS = "019f5eb8-06b5-7813-84a2-f5ec6b85a474"
	storeThreadB  = "019f5eb8-06b5-7813-84a2-f5ec6b85a475"
)

func storeMeta(ordinal int, id string, extra string) string {
	return fmt.Sprintf(`{"timestamp":"2026-01-02T03:04:05Z","ordinal":%d,"type":"session_meta","payload":{"id":%q,"session_id":%q,"timestamp":"2026-01-02T03:04:05Z","cwd":"/work","originator":"test","cli_version":"1","source":"cli","history_mode":"paginated"%s}}`,
		ordinal, id, id, extra)
}

func storeBody(ordinal int, label string) string {
	return fmt.Sprintf(`{"timestamp":"2026-01-02T03:04:06Z","ordinal":%d,"type":"turn_context","payload":{"label":%q}}`, ordinal, label)
}

func writeStoreFile(t *testing.T, path string, lines []string) {
	t.Helper()
	if err := os.MkdirAll(filepath.Dir(path), 0o700); err != nil {
		t.Fatal(err)
	}
	content := []byte(strings.Join(lines, "\n") + "\n")
	if strings.HasSuffix(path, ".zst") {
		encoder, err := zstd.NewWriter(nil)
		if err != nil {
			t.Fatal(err)
		}
		content = encoder.EncodeAll(content, nil)
	}
	if err := os.WriteFile(path, content, 0o600); err != nil {
		t.Fatal(err)
	}
}

func prefixBytes(lines []string, count int) int {
	return len(strings.Join(lines[:count], "\n")) + 1
}

func TestMaterializeFlattensSegmentAndForkChain(t *testing.T) {
	home := t.TempDir()
	day := filepath.Join(home, "sessions", "2026", "01", "02")
	first := []string{storeMeta(0, storeThreadA, ""), storeBody(1, "a1"), storeBody(2, "a2"), storeBody(3, "abandoned")}
	segment := []string{
		storeMeta(3, storeThreadA, fmt.Sprintf(`,"history_base":{"thread_id":%q,"end_ordinal_exclusive":3,"end_byte_offset":%d}`,
			storeThreadA, prefixBytes(first, 3))),
		storeBody(4, "s4"), storeBody(5, "s5"),
	}
	fork := []string{
		storeMeta(5, storeThreadB, fmt.Sprintf(`,"forked_from_id":%q,"forked_from_ordinal_exclusive":5,"history_base":{"thread_id":%q,"end_ordinal_exclusive":5,"end_byte_offset":%d}`,
			storeThreadA, storeSegmentS, prefixBytes(segment, 2))),
		storeBody(6, "b6"),
	}
	writeStoreFile(t, filepath.Join(day, "rollout-2026-01-02T03-04-05-"+storeThreadA+".jsonl.zst"), first)
	writeStoreFile(t, filepath.Join(day, "rollout-2026-01-02T04-04-05-"+storeThreadA+"_"+storeSegmentS+".jsonl.zst"), segment)
	writeStoreFile(t, filepath.Join(home, "archived_sessions", "rollout-2026-01-02T05-04-05-"+storeThreadB+".jsonl"), fork)

	files, err := ListHistoryFiles(home)
	if err != nil || len(files) != 3 {
		t.Fatalf("files = %v, error = %v", files, err)
	}
	byFileID := map[string]HistoryFile{}
	byThread := map[string][]HistoryFile{}
	for _, file := range files {
		byFileID[file.FileID()] = file
		byThread[file.ThreadID] = append(byThread[file.ThreadID], file)
	}
	head, err := HeadHistoryFile(byThread[storeThreadA])
	if err != nil || head.SegmentID != storeSegmentS {
		t.Fatalf("head = %#v, error = %v", head, err)
	}
	if !byFileID[storeThreadB].Archived || byFileID[storeThreadB].Compressed {
		t.Fatalf("fork file = %#v", byFileID[storeThreadB])
	}

	var output bytes.Buffer
	result, err := Materialize(byFileID, byFileID[storeThreadB], &output)
	if err != nil {
		t.Fatal(err)
	}
	if result.Verbatim || result.Records != 5 || result.DroppedSessionMeta != 2 || len(result.SourceFiles) != 3 {
		t.Fatalf("result = %#v", result)
	}
	labels := []string{}
	for index, line := range strings.Split(strings.TrimSpace(output.String()), "\n") {
		record := recordFromLine(jsonl.Line{Path: "out", Number: index + 1, Raw: []byte(line)})
		ordinal, present, err := record.Ordinal()
		if err != nil || !present || ordinal != uint64(index) {
			t.Fatalf("line %d ordinal = %d, %v, %v", index+1, ordinal, present, err)
		}
		if index == 0 {
			meta, err := DecodeSessionMeta(record)
			if err != nil || meta.ID != storeThreadB || meta.ForkedFromID == nil || len(meta.HistoryBase) != 0 {
				t.Fatalf("header = %#v, error = %v", meta, err)
			}
			continue
		}
		var payload struct {
			Label string `json:"label"`
		}
		if err := json.Unmarshal(record.Envelope.Payload, &payload); err != nil {
			t.Fatal(err)
		}
		labels = append(labels, payload.Label)
	}
	if strings.Join(labels, ",") != "a1,a2,s4,b6" {
		t.Fatalf("labels = %v", labels)
	}

	scanned := []string{}
	if err := ScanThreadHistory(byFileID, byFileID[storeThreadB], func(record Record) error {
		var payload struct {
			Label string `json:"label"`
		}
		if record.Envelope.Type != "session_meta" && json.Unmarshal(record.Envelope.Payload, &payload) == nil {
			scanned = append(scanned, payload.Label)
		}
		return nil
	}); err != nil || strings.Join(scanned, ",") != "a1,a2,s4,b6" {
		t.Fatalf("scanned = %v, error = %v", scanned, err)
	}

	output.Reset()
	result, err = Materialize(byFileID, byFileID[storeThreadA], &output)
	if err != nil || !result.Verbatim || output.String() != strings.Join(first, "\n")+"\n" {
		t.Fatalf("verbatim result = %#v, error = %v", result, err)
	}

	delete(byFileID, storeSegmentS)
	if _, err := Materialize(byFileID, byFileID[storeThreadB], &output); err == nil {
		t.Fatal("missing history base must fail")
	}
}

func TestCompletedItemsProjectVisibleContent(t *testing.T) {
	lines := []string{
		`{"timestamp":"2026-01-02T03:04:06Z","type":"event_msg","payload":{"type":"item_completed","item":{"type":"UserMessage","content":[{"type":"text","text":"do it","text_elements":[]}]}}}`,
		`{"timestamp":"2026-01-02T03:04:07Z","type":"event_msg","payload":{"type":"item_completed","item":{"type":"AgentMessage","phase":"final_answer","content":[{"type":"Text","text":"done"}]}}}`,
		`{"timestamp":"2026-01-02T03:04:08Z","type":"event_msg","payload":{"type":"item_completed","item":{"type":"CommandExecution","command":"ls"}}}`,
		`{"timestamp":"2026-01-02T03:04:09Z","type":"response_item","payload":{"type":"function_call_output","name":"open","output":"{}"}}`,
	}
	want := []ContentKind{ContentUser, ContentFinal, "", ""}
	for index, line := range lines {
		record := recordFromLine(jsonl.Line{Path: "rows", Number: index + 1, Raw: []byte(line)})
		content, err := record.Content()
		if err != nil {
			t.Fatal(err)
		}
		if (content == nil) != (want[index] == "") || (content != nil && content.Kind != want[index]) {
			t.Fatalf("line %d content = %#v", index+1, content)
		}
		turn, err := record.TurnRecord()
		if err != nil || (turn != nil) != (index == 0) {
			t.Fatalf("line %d turn = %#v, error = %v", index+1, turn, err)
		}
		tool, err := record.ToolRecord()
		if err != nil || tool != nil {
			t.Fatalf("line %d tool = %#v, error = %v", index+1, tool, err)
		}
	}
}

func TestResolveThreadHistoryReadsCompressedSingleFile(t *testing.T) {
	home := t.TempDir()
	day := filepath.Join(home, "sessions", "2026", "01", "02")
	lines := []string{storeMeta(0, storeThreadA, ""), storeBody(1, "a1")}
	writeStoreFile(t, filepath.Join(day, "rollout-2026-01-02T03-04-05-"+storeThreadA+".jsonl.zst"), lines)
	file, err := ResolveThreadHistory(home, storeThreadA, false)
	if err != nil || !file.Compressed {
		t.Fatalf("file = %#v, error = %v", file, err)
	}
	content, err := ReadHistoryContent(file.Path)
	if err != nil || string(content) != strings.Join(lines, "\n")+"\n" {
		t.Fatalf("content = %q, error = %v", content, err)
	}
	meta, err := SessionMeta(file.Path)
	if err != nil || meta.ID != storeThreadA {
		t.Fatalf("meta = %#v, error = %v", meta, err)
	}
	if _, err := ResolveSessionFile(home, storeThreadA, false); err == nil || !strings.Contains(err.Error(), "materialize") {
		t.Fatalf("plain lookup must point at materialize: %v", err)
	}
	writeStoreFile(t, filepath.Join(day, "rollout-2026-01-02T04-04-05-"+storeThreadA+"_"+storeSegmentS+".jsonl"), []string{
		storeMeta(1, storeThreadA, fmt.Sprintf(`,"history_base":{"thread_id":%q,"end_ordinal_exclusive":1,"end_byte_offset":%d}`, storeThreadA, prefixBytes(lines, 1))),
	})
	if _, err := ResolveThreadHistory(home, storeThreadA, false); err == nil {
		t.Fatal("a segmented thread must not resolve to one file")
	}
	plain := "rollout-2026-01-02T03-04-05-" + storeThreadA + ".jsonl"
	if filenameSessionID(plain) != storeThreadA || filenameSessionID(plain+".zst") != "" ||
		filenameSessionID("rollout-2026-01-02T03-04-05-"+storeThreadA+"_"+storeSegmentS+".jsonl") != "" {
		t.Fatal("byte-bound commands must accept only a plain first history file")
	}
	if !SameHistoryFile("/a/rollout.jsonl", "/a/rollout.jsonl.zst") || SameHistoryFile("/a/x.jsonl", "/a/y.jsonl") {
		t.Fatal("SameHistoryFile")
	}
}
