package sessionmanagement

import (
	"bufio"
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"hash"
	"io"
	"os"
	"path/filepath"
	"reflect"

	rollout "github.com/ronhuafeng/skills/harnesses/codex/rollout-go"
)

// StageCheck is the independent verdict on one staged session tree. The tree
// is acceptable only when Problems is empty.
type StageCheck struct {
	OutputCodexHome string         `json:"output_codex_home"`
	SourceThreads   int            `json:"source_threads"`
	StagedThreads   int            `json:"staged_threads"`
	Actions         map[string]int `json:"actions"`
	Problems        []string       `json:"problems"`
}

// bodyHasher hashes everything after the first line written to it and keeps
// that first line.
type bodyHasher struct {
	header []byte
	done   bool
	digest hash.Hash
}

func (hasher *bodyHasher) Write(content []byte) (int, error) {
	written := len(content)
	if !hasher.done {
		if index := bytes.IndexByte(content, '\n'); index < 0 {
			hasher.header = append(hasher.header, content...)
			return written, nil
		} else {
			hasher.header = append(hasher.header, content[:index]...)
			hasher.done = true
			content = content[index+1:]
		}
	}
	hasher.digest.Write(content)
	return written, nil
}

func (hasher *bodyHasher) sum() string { return hex.EncodeToString(hasher.digest.Sum(nil)) }

// CheckStage re-derives, from the source home and the staged tree alone, that
// every source thread is carried exactly once, that copied files are
// byte-identical, that replaced threads are covered by a valid split
// manifest, that rewritten threads differ from their source history only in
// lineage fields of the first record, and that the staged tree has no lineage
// gap the source did not already have. It changes nothing.
func CheckStage(codexHome string, outputCodexHome string) (StageCheck, error) {
	check := StageCheck{OutputCodexHome: outputCodexHome, Actions: map[string]int{}, Problems: []string{}}
	problem := func(format string, arguments ...any) {
		check.Problems = append(check.Problems, fmt.Sprintf(format, arguments...))
	}
	raw, err := os.ReadFile(filepath.Join(outputCodexHome, stageManifestName))
	if err != nil {
		return check, err
	}
	var manifest StageManifest
	if err := json.Unmarshal(raw, &manifest); err != nil {
		return check, err
	}
	if manifest.SourceCodexHome != codexHome {
		return check, fmt.Errorf("the staged tree was built from %s", manifest.SourceCodexHome)
	}
	index, err := readStoreIndex(codexHome)
	if err != nil {
		return check, err
	}
	source, err := InspectStore(codexHome)
	if err != nil {
		return check, err
	}
	staged, err := InspectStore(outputCodexHome)
	if err != nil {
		return check, err
	}
	sourceThreads := map[string]StoreThread{}
	for _, thread := range source.Threads {
		sourceThreads[thread.ID] = thread
	}
	check.SourceThreads, check.StagedThreads = len(source.Threads), len(staged.Threads)

	listed := map[string]string{}
	seen := map[string]bool{}
	partOwner := map[string]string{}
	expectedThreads := 0
	for _, thread := range manifest.Threads {
		check.Actions[thread.Action]++
		original, exists := sourceThreads[thread.SourceThreadID]
		if !exists || seen[thread.SourceThreadID] {
			problem("%s: listed but not a distinct source thread", thread.SourceThreadID)
			continue
		}
		seen[thread.SourceThreadID] = true
		for _, file := range thread.Files {
			if _, repeated := listed[file.Path]; repeated {
				problem("%s: staged path listed twice", file.Path)
			}
			listed[file.Path] = file.SHA256
			digest, err := contentSHA256(filepath.Join(outputCodexHome, file.Path))
			if err != nil || digest != file.SHA256 {
				problem("%s: staged file is missing or differs from its listed digest", file.Path)
			}
		}
		switch thread.Action {
		case "copied":
			expectedThreads++
			if len(thread.Files) != len(original.Files) {
				problem("%s: copied %d of %d files", thread.SourceThreadID, len(thread.Files), len(original.Files))
			}
			for _, file := range thread.Files {
				sourceDigest, sourceErr := fileSHA256(filepath.Join(codexHome, file.Path))
				stagedDigest, stagedErr := fileSHA256(filepath.Join(outputCodexHome, file.Path))
				if sourceErr != nil || stagedErr != nil || sourceDigest != stagedDigest {
					problem("%s: copy differs from the source file", file.Path)
				}
			}
		case "replaced":
			split, err := validatePublishedSplitManifest(thread.SplitManifest)
			if err != nil {
				problem("%s: split manifest is not valid: %v", thread.SourceThreadID, err)
				continue
			}
			hasher := &bodyHasher{digest: sha256.New()}
			full := sha256.New()
			current, err := materializeSource(index, thread.SourceThreadID, io.MultiWriter(hasher, full))
			if err != nil || split.SourceSessionID != thread.SourceThreadID ||
				current.SHA256 != split.SourcePrefixSHA256 || current.Records != split.ThroughSourceLine {
				problem("%s: split manifest does not cover the complete source history", thread.SourceThreadID)
			}
			if len(split.Parts) != len(thread.Files) {
				problem("%s: %d parts but %d staged files", thread.SourceThreadID, len(split.Parts), len(thread.Files))
				continue
			}
			for position, part := range split.Parts {
				expectedThreads++
				partOwner[part.SessionID] = thread.SourceThreadID
				if thread.Files[position].SHA256 != part.OutputSHA256 {
					problem("%s: staged part %s differs from its manifest digest", thread.SourceThreadID, part.PartID)
				}
			}
		case "rewritten":
			expectedThreads++
			if len(thread.Files) != 1 {
				problem("%s: a rewritten thread must be one file", thread.SourceThreadID)
				continue
			}
			want := &bodyHasher{digest: sha256.New()}
			if _, err := materializeSource(index, thread.SourceThreadID, want); err != nil {
				problem("%s: source history cannot be read: %v", thread.SourceThreadID, err)
				continue
			}
			got := &bodyHasher{digest: sha256.New()}
			file, err := rollout.OpenHistoryFile(filepath.Join(outputCodexHome, thread.Files[0].Path))
			if err == nil {
				_, err = io.Copy(got, bufio.NewReaderSize(file, 1<<20))
				file.Close()
			}
			if err != nil || got.sum() != want.sum() {
				problem("%s: rewritten body differs from the source history", thread.SourceThreadID)
			}
			if message := compareStageHeaders(want.header, got.header, thread.Repointed); message != "" {
				problem("%s: %s", thread.SourceThreadID, message)
			}
		default:
			problem("%s: unknown action %q", thread.SourceThreadID, thread.Action)
		}
	}
	for id := range sourceThreads {
		if !seen[id] {
			problem("%s: source thread is not carried by the staged tree", id)
		}
	}
	for _, thread := range manifest.Threads {
		for old, target := range thread.Repointed {
			if partOwner[target] != old {
				problem("%s: re-pointed from %s to %s, which is not one of its parts", thread.SourceThreadID, old, target)
			}
		}
	}

	carried := map[string]string{}
	for _, file := range manifest.Unreadable {
		carried[file.Path] = file.SHA256
	}
	for _, unreadable := range source.Unreadable {
		relative, _ := filepath.Rel(codexHome, unreadable.Path)
		sourceDigest, sourceErr := fileSHA256(unreadable.Path)
		stagedDigest, stagedErr := fileSHA256(filepath.Join(outputCodexHome, relative))
		contentDigest, contentErr := contentSHA256(unreadable.Path)
		if sourceErr != nil || stagedErr != nil || contentErr != nil || sourceDigest != stagedDigest || carried[relative] != contentDigest {
			problem("%s: unreadable source file is not carried byte for byte", relative)
		}
	}
	if len(staged.Unreadable) != len(source.Unreadable) || len(manifest.Unreadable) != len(source.Unreadable) {
		problem("staged tree has %d unreadable files, source has %d", len(staged.Unreadable), len(source.Unreadable))
	}
	if len(staged.Threads) != expectedThreads {
		problem("staged tree holds %d threads, expected %d", len(staged.Threads), expectedThreads)
	}
	for _, thread := range staged.Threads {
		for _, file := range thread.Files {
			relative, err := filepath.Rel(outputCodexHome, file.Path)
			if _, known := listed[relative]; err != nil || !known {
				problem("%s: staged file is not listed in the stage manifest", file.Path)
			}
		}
		if _, isPart := partOwner[thread.ID]; isPart {
			if len(thread.MissingLineage) > 0 || !thread.SelfContained {
				problem("%s: generated part carries lineage %v", thread.ID, thread.MissingLineage)
			}
			continue
		}
		original, exists := sourceThreads[thread.ID]
		if !exists {
			problem("%s: staged thread has no source thread", thread.ID)
			continue
		}
		known := map[string]bool{}
		for _, missing := range original.MissingLineage {
			known[missing] = true
		}
		for _, missing := range thread.MissingLineage {
			if !known[missing] {
				problem("%s: staged thread has a new lineage gap %s", thread.ID, missing)
			}
		}
	}
	return check, nil
}

func materializeSource(index storeIndex, threadID string, output io.Writer) (rollout.MaterializeResult, error) {
	files := index.byThread[threadID]
	if len(files) == 0 {
		return rollout.MaterializeResult{}, fmt.Errorf("thread has no readable history file")
	}
	head, err := rollout.HeadHistoryFile(files)
	if err != nil {
		return rollout.MaterializeResult{}, err
	}
	return rollout.Materialize(index.byFileID, head, output)
}

// compareStageHeaders returns a description of the first disallowed
// difference between a source session_meta and its staged form.
func compareStageHeaders(source []byte, staged []byte, repointed map[string]string) string {
	decode := func(raw []byte) (map[string]any, map[string]any) {
		var envelope map[string]any
		if json.Unmarshal(raw, &envelope) != nil {
			return nil, nil
		}
		payload, _ := envelope["payload"].(map[string]any)
		delete(envelope, "payload")
		return envelope, payload
	}
	sourceEnvelope, sourcePayload := decode(source)
	stagedEnvelope, stagedPayload := decode(staged)
	if sourcePayload == nil || stagedPayload == nil {
		return "session_meta cannot be decoded"
	}
	if !reflect.DeepEqual(sourceEnvelope, stagedEnvelope) {
		return "session_meta envelope changed"
	}
	if _, present := stagedPayload["history_base"]; present {
		return "staged session_meta still names a history base"
	}
	mapped := func(value any) any {
		if id, ok := value.(string); ok {
			if target, ok := repointed[id]; ok {
				return target
			}
		}
		return value
	}
	forkMoved := false
	if id, ok := sourcePayload["forked_from_id"].(string); ok {
		_, forkMoved = repointed[id]
	}
	for key, value := range sourcePayload {
		want := value
		switch key {
		case "parent_thread_id", "forked_from_id":
			want = mapped(value)
		case "forked_from_ordinal_exclusive":
			if forkMoved {
				continue
			}
		case "source":
			if source, ok := value.(map[string]any); ok {
				if subagent, ok := source["subagent"].(map[string]any); ok {
					if spawn, ok := subagent["thread_spawn"].(map[string]any); ok {
						spawn["parent_thread_id"] = mapped(spawn["parent_thread_id"])
					}
				}
			}
		}
		if !reflect.DeepEqual(want, stagedPayload[key]) {
			return fmt.Sprintf("session_meta field %s changed outside the allowed lineage rewrite", key)
		}
	}
	for key := range stagedPayload {
		if _, present := sourcePayload[key]; !present {
			return fmt.Sprintf("session_meta gained field %s", key)
		}
	}
	if forkMoved {
		if _, present := stagedPayload["forked_from_ordinal_exclusive"]; present {
			return "a re-pointed fork still carries its old fork ordinal"
		}
	}
	return ""
}
