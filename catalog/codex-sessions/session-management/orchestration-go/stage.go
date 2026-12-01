package sessionmanagement

import (
	"bufio"
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"time"

	"github.com/klauspost/compress/zstd"
	rollout "github.com/ronhuafeng/skills/harnesses/codex/rollout-go"
)

const stageManifestName = "stage-manifest.json"

// StageRequest selects one source home, the split manifests whose sources are
// replaced by their parts, and the new home that receives the complete
// replacement session tree.
type StageRequest struct {
	CodexHome       string   `json:"codex_home"`
	OutputCodexHome string   `json:"output_codex_home"`
	SplitManifests  []string `json:"split_manifests"`
}

// StageFile is one file of the staged tree, relative to the staged home.
type StageFile struct {
	Path   string `json:"path"`
	SHA256 string `json:"sha256"`
}

// StageThread records what the staged tree holds for one source thread.
type StageThread struct {
	SourceThreadID string            `json:"source_thread_id"`
	Action         string            `json:"action"`
	SplitManifest  string            `json:"split_manifest,omitempty"`
	Repointed      map[string]string `json:"repointed,omitempty"`
	Flattened      bool              `json:"flattened,omitempty"`
	Files          []StageFile       `json:"files"`
}

// StageManifest is the record of one staged session tree.
type StageManifest struct {
	SourceCodexHome string        `json:"source_codex_home"`
	Threads         []StageThread `json:"threads"`
	// Unreadable lists stored files that belong to no readable thread. They
	// are carried byte for byte so staging never drops stored history.
	Unreadable []StageFile `json:"unreadable"`
}

// StageResult summarizes a published staged tree.
type StageResult struct {
	OutputCodexHome string         `json:"output_codex_home"`
	ManifestPath    string         `json:"manifest_path"`
	Actions         map[string]int `json:"actions"`
}

type stagePart struct {
	part  splitManifestPart
	path  string
	first time.Time
	last  time.Time
}

type stageSplit struct {
	manifestPath string
	manifest     splitManifest
	verbatim     bool
	parts        []stagePart
}

// partFor returns the part a thread created at the given time, or forked at
// the given source ordinal, continues from.
func (split stageSplit) partFor(created time.Time, ordinal *uint64) string {
	if ordinal != nil && split.verbatim {
		for _, part := range split.parts {
			if uint64(part.part.StartSourceLine) <= *ordinal && *ordinal <= uint64(part.part.EndSourceLine) {
				return part.part.SessionID
			}
		}
	}
	selected := split.parts[0].part.SessionID
	for _, part := range split.parts {
		if !part.first.After(created) {
			selected = part.part.SessionID
		}
	}
	return selected
}

// StageStore builds a complete replacement session tree in a new home. Threads
// no split touches are copied byte for byte. A split source is replaced by its
// manifest parts. A thread that names a split source as spawn parent or fork
// source is re-pointed at the part it continues from, and a thread whose
// history base lies in a changed thread is flattened into a self-contained
// rollout. The source home is only read.
func StageStore(req StageRequest) (StageResult, error) {
	if !absoluteCleanPath(req.CodexHome) || !absoluteCleanPath(req.OutputCodexHome) {
		return StageResult{}, fmt.Errorf("codex_home and output_codex_home must be absolute clean paths")
	}
	if pathInside(req.CodexHome, req.OutputCodexHome) {
		return StageResult{}, fmt.Errorf("output codex home must lie outside the source codex home")
	}
	if _, err := os.Lstat(req.OutputCodexHome); err == nil || !os.IsNotExist(err) {
		return StageResult{}, fmt.Errorf("output codex home must not exist")
	}
	index, err := readStoreIndex(req.CodexHome)
	if err != nil {
		return StageResult{}, err
	}
	inventory, err := InspectStore(req.CodexHome)
	if err != nil {
		return StageResult{}, err
	}
	threads := map[string]StoreThread{}
	for _, thread := range inventory.Threads {
		threads[thread.ID] = thread
	}
	splits, err := loadStageSplits(index, req.SplitManifests)
	if err != nil {
		return StageResult{}, err
	}
	for id := range splits {
		if _, exists := threads[id]; !exists {
			return StageResult{}, fmt.Errorf("split source %s is not in the source home", id)
		}
	}
	changed := stageChangedThreads(threads, splits)

	building := req.OutputCodexHome + ".building"
	if err := os.Mkdir(building, 0o700); err != nil {
		return StageResult{}, err
	}
	manifest := StageManifest{SourceCodexHome: req.CodexHome}
	actions := map[string]int{}
	ids := make([]string, 0, len(threads))
	for id := range threads {
		ids = append(ids, id)
	}
	sort.Strings(ids)
	for _, id := range ids {
		staged, err := stageThread(req.CodexHome, building, index, threads[id], splits, changed)
		if err != nil {
			return StageResult{}, fmt.Errorf("stage %s: %w (partial tree left at %s)", id, err, building)
		}
		actions[staged.Action]++
		manifest.Threads = append(manifest.Threads, staged)
	}
	manifest.Unreadable = []StageFile{}
	for _, unreadable := range index.bad {
		relative, err := filepath.Rel(req.CodexHome, unreadable.Path)
		if err != nil {
			return StageResult{}, err
		}
		info, err := os.Stat(unreadable.Path)
		if err != nil {
			return StageResult{}, err
		}
		file, err := stageCopy(unreadable.Path, building, relative, info.ModTime())
		if err != nil {
			return StageResult{}, fmt.Errorf("stage %s: %w (partial tree left at %s)", relative, err, building)
		}
		manifest.Unreadable = append(manifest.Unreadable, file)
	}
	actions["unreadable_copied"] = len(manifest.Unreadable)
	encoded, err := json.MarshalIndent(manifest, "", "  ")
	if err != nil {
		return StageResult{}, err
	}
	if err := os.WriteFile(filepath.Join(building, stageManifestName), append(encoded, '\n'), 0o600); err != nil {
		return StageResult{}, err
	}
	if err := renameNoReplace(building, req.OutputCodexHome); err != nil {
		return StageResult{}, err
	}
	return StageResult{
		OutputCodexHome: req.OutputCodexHome,
		ManifestPath:    filepath.Join(req.OutputCodexHome, stageManifestName),
		Actions:         actions,
	}, nil
}

func loadStageSplits(index storeIndex, paths []string) (map[string]stageSplit, error) {
	splits := map[string]stageSplit{}
	for _, path := range paths {
		manifest, err := validatePublishedSplitManifest(path)
		if err != nil {
			return nil, fmt.Errorf("%s: %w", path, err)
		}
		if _, repeated := splits[manifest.SourceSessionID]; repeated {
			return nil, fmt.Errorf("%s: source %s has more than one split manifest", path, manifest.SourceSessionID)
		}
		files := index.byThread[manifest.SourceSessionID]
		if len(files) == 0 {
			return nil, fmt.Errorf("%s: source %s is not in the source home", path, manifest.SourceSessionID)
		}
		head, err := rollout.HeadHistoryFile(files)
		if err != nil {
			return nil, err
		}
		current, err := rollout.Materialize(index.byFileID, head, io.Discard)
		if err != nil {
			return nil, err
		}
		if current.SHA256 != manifest.SourcePrefixSHA256 || current.Records != manifest.ThroughSourceLine {
			return nil, fmt.Errorf("%s: the split does not cover the current complete history of %s",
				path, manifest.SourceSessionID)
		}
		split := stageSplit{manifestPath: path, manifest: manifest, verbatim: current.Verbatim}
		root := filepath.Dir(path)
		for _, part := range manifest.Parts {
			actual, err := manifestActualPath(root, root, part.RolloutPath)
			if err != nil {
				return nil, err
			}
			first, last, err := bodyTimeRange(actual)
			if err != nil {
				return nil, err
			}
			split.parts = append(split.parts, stagePart{part: part, path: actual, first: first, last: last})
		}
		splits[manifest.SourceSessionID] = split
	}
	return splits, nil
}

// bodyTimeRange returns the timestamps of the first and last records after
// the session_meta, which keep their source times in a generated part.
func bodyTimeRange(path string) (time.Time, time.Time, error) {
	var first, last time.Time
	err := rollout.Scan(path, func(record rollout.Record) error {
		if record.Envelope == nil || record.Envelope.Type == "session_meta" {
			return nil
		}
		stamp, ok := rollout.ParseTimestamp(record.Envelope.Timestamp)
		if !ok {
			return nil
		}
		if first.IsZero() {
			first = stamp
		}
		last = stamp
		return nil
	})
	if err == nil && first.IsZero() {
		err = fmt.Errorf("%s: generated part has no timestamped body record", path)
	}
	return first, last, err
}

// stageChangedThreads returns every thread whose staged bytes differ from its
// stored bytes: split sources, threads that point at one, and threads whose
// history base lies in another changed thread.
func stageChangedThreads(threads map[string]StoreThread, splits map[string]stageSplit) map[string]bool {
	changed := map[string]bool{}
	for id := range splits {
		changed[id] = true
	}
	for progressed := true; progressed; {
		progressed = false
		for id, thread := range threads {
			if changed[id] {
				continue
			}
			_, parentSplit := splits[thread.ParentThreadID]
			_, forkSplit := splits[thread.ForkedFromID]
			if parentSplit || forkSplit || (thread.BaseThreadID != "" && changed[thread.BaseThreadID]) {
				changed[id] = true
				progressed = true
			}
		}
	}
	return changed
}

func stageThread(
	codexHome string,
	building string,
	index storeIndex,
	thread StoreThread,
	splits map[string]stageSplit,
	changed map[string]bool,
) (StageThread, error) {
	staged := StageThread{SourceThreadID: thread.ID}
	sessionRoot := func(relative string) string {
		if thread.Archived {
			return filepath.Join("archived_sessions", filepath.Base(relative))
		}
		return relative
	}
	if split, isSplit := splits[thread.ID]; isSplit {
		staged.Action, staged.SplitManifest = "replaced", split.manifestPath
		for _, part := range split.parts {
			relative, err := filepath.Rel(filepath.Dir(split.manifestPath), part.path)
			if err != nil {
				return StageThread{}, err
			}
			file, err := stageCompressed(part.path, building, sessionRoot(relative)+".zst", part.last)
			if err != nil {
				return StageThread{}, err
			}
			if file.SHA256 != part.part.OutputSHA256 {
				return StageThread{}, fmt.Errorf("part %s does not match its manifest digest", part.part.PartID)
			}
			staged.Files = append(staged.Files, file)
		}
		return staged, nil
	}
	if !changed[thread.ID] {
		staged.Action = "copied"
		for _, stored := range thread.Files {
			relative, err := filepath.Rel(codexHome, stored.Path)
			if err != nil {
				return StageThread{}, err
			}
			info, err := os.Stat(stored.Path)
			if err != nil {
				return StageThread{}, err
			}
			file, err := stageCopy(stored.Path, building, relative, info.ModTime())
			if err != nil {
				return StageThread{}, err
			}
			staged.Files = append(staged.Files, file)
		}
		return staged, nil
	}

	files := index.byThread[thread.ID]
	head, err := rollout.HeadHistoryFile(files)
	if err != nil {
		return StageThread{}, err
	}
	first := files[0]
	for _, file := range files {
		if file.SegmentID == "" {
			first = file
		}
	}
	relative, err := filepath.Rel(codexHome, strings.TrimSuffix(first.Path, ".zst"))
	if err != nil {
		return StageThread{}, err
	}
	meta := index.metas[head.Path]
	created, _ := rollout.ParseTimestamp(meta.Timestamp)
	repointed := map[string]string{}
	if split, ok := splits[thread.ParentThreadID]; ok {
		repointed[thread.ParentThreadID] = split.partFor(created, nil)
	}
	if split, ok := splits[thread.ForkedFromID]; ok {
		repointed[thread.ForkedFromID] = split.partFor(created, meta.ForkedFromOrdinal)
	}
	target := filepath.Join(building, relative)
	if err := os.MkdirAll(filepath.Dir(target), 0o700); err != nil {
		return StageThread{}, err
	}
	scratch := target + ".materialized"
	output, err := os.OpenFile(scratch, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0o600)
	if err != nil {
		return StageThread{}, err
	}
	result, err := rollout.Materialize(index.byFileID, head, output)
	if closeErr := output.Close(); err == nil {
		err = closeErr
	}
	if err != nil {
		return StageThread{}, err
	}
	target += ".zst"
	digest, err := rewriteStageHeader(scratch, target, repointed)
	if err != nil {
		return StageThread{}, err
	}
	if err := os.Remove(scratch); err != nil {
		return StageThread{}, err
	}
	info, err := os.Stat(head.Path)
	if err != nil {
		return StageThread{}, err
	}
	if err := os.Chtimes(target, info.ModTime(), info.ModTime()); err != nil {
		return StageThread{}, err
	}
	staged.Action, staged.Flattened, staged.Repointed = "rewritten", !result.Verbatim, repointed
	staged.Files = []StageFile{{Path: relative + ".zst", SHA256: digest}}
	return staged, nil
}

// rewriteStageHeader copies a self-contained rollout, replacing in its first
// record every lineage id listed in repointed.
func rewriteStageHeader(source string, target string, repointed map[string]string) (string, error) {
	input, err := os.Open(source)
	if err != nil {
		return "", err
	}
	defer input.Close()
	reader := bufio.NewReaderSize(input, 1<<20)
	header, err := reader.ReadBytes('\n')
	if err != nil && err != io.EOF {
		return "", err
	}
	rewritten, err := RepointSessionMeta(bytes.TrimRight(header, "\n"), repointed)
	if err != nil {
		return "", err
	}
	output, err := os.OpenFile(target, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0o600)
	if err != nil {
		return "", err
	}
	encoder, err := zstd.NewWriter(output)
	if err != nil {
		return "", errors.Join(err, output.Close())
	}
	digest := sha256.New()
	writer := io.MultiWriter(encoder, digest)
	_, err = writer.Write(append(rewritten, '\n'))
	if err == nil {
		_, err = io.Copy(writer, reader)
	}
	if closeErr := encoder.Close(); err == nil {
		err = closeErr
	}
	if closeErr := output.Close(); err == nil {
		err = closeErr
	}
	return hex.EncodeToString(digest.Sum(nil)), err
}

// RepointSessionMeta returns a session_meta record whose spawn parent and
// fork source ids are replaced as repointed maps them. A replaced fork source
// loses its fork ordinal, which named a record of the replaced thread.
func RepointSessionMeta(header []byte, repointed map[string]string) ([]byte, error) {
	if len(repointed) == 0 {
		return header, nil
	}
	var envelope map[string]json.RawMessage
	if err := json.Unmarshal(header, &envelope); err != nil || envelope == nil {
		return nil, fmt.Errorf("session_meta must be a JSON object")
	}
	var payload map[string]json.RawMessage
	if err := json.Unmarshal(envelope["payload"], &payload); err != nil || payload == nil {
		return nil, fmt.Errorf("session_meta payload must be an object")
	}
	replace := func(raw json.RawMessage) (json.RawMessage, bool) {
		var id string
		if json.Unmarshal(raw, &id) != nil {
			return raw, false
		}
		target, ok := repointed[id]
		if !ok {
			return raw, false
		}
		encoded, _ := json.Marshal(target)
		return encoded, true
	}
	if raw, present := payload["parent_thread_id"]; present {
		payload["parent_thread_id"], _ = replace(raw)
	}
	if raw, present := payload["forked_from_id"]; present {
		replaced, did := replace(raw)
		payload["forked_from_id"] = replaced
		if did {
			delete(payload, "forked_from_ordinal_exclusive")
		}
	}
	var source map[string]map[string]map[string]json.RawMessage
	if json.Unmarshal(payload["source"], &source) == nil {
		if spawn := source["subagent"]["thread_spawn"]; spawn != nil {
			if replaced, did := replace(spawn["parent_thread_id"]); did {
				spawn["parent_thread_id"] = replaced
				encoded, err := json.Marshal(source)
				if err != nil {
					return nil, err
				}
				payload["source"] = encoded
			}
		}
	}
	encodedPayload, err := json.Marshal(payload)
	if err != nil {
		return nil, err
	}
	envelope["payload"] = encodedPayload
	buffer := &bytes.Buffer{}
	encoder := json.NewEncoder(buffer)
	encoder.SetEscapeHTML(false)
	if err := encoder.Encode(envelope); err != nil {
		return nil, err
	}
	return bytes.TrimRight(buffer.Bytes(), "\n"), nil
}

func stageCopy(source string, building string, relative string, modified time.Time) (StageFile, error) {
	target := filepath.Join(building, relative)
	if err := os.MkdirAll(filepath.Dir(target), 0o700); err != nil {
		return StageFile{}, err
	}
	if _, err := os.Lstat(target); err == nil {
		return StageFile{}, fmt.Errorf("staged path is already taken: %s", relative)
	}
	if err := cloneFile(source, target); err != nil {
		return StageFile{}, err
	}
	if err := os.Chtimes(target, modified, modified); err != nil {
		return StageFile{}, err
	}
	digest, err := contentSHA256(target)
	return StageFile{Path: relative, SHA256: digest}, err
}

// stageCompressed writes a plain source rollout as a zstd-compressed staged
// file, as Codex stores idle history, and returns the digest of its content.
func stageCompressed(source string, building string, relative string, modified time.Time) (StageFile, error) {
	target := filepath.Join(building, relative)
	if err := os.MkdirAll(filepath.Dir(target), 0o700); err != nil {
		return StageFile{}, err
	}
	input, err := os.Open(source)
	if err != nil {
		return StageFile{}, err
	}
	defer input.Close()
	output, err := os.OpenFile(target, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0o600)
	if err != nil {
		return StageFile{}, err
	}
	encoder, err := zstd.NewWriter(output)
	if err != nil {
		return StageFile{}, errors.Join(err, output.Close())
	}
	digest := sha256.New()
	_, err = io.Copy(io.MultiWriter(encoder, digest), bufio.NewReaderSize(input, 1<<20))
	err = errors.Join(err, encoder.Close(), output.Close())
	if err == nil {
		err = os.Chtimes(target, modified, modified)
	}
	return StageFile{Path: relative, SHA256: hex.EncodeToString(digest.Sum(nil))}, err
}

// contentSHA256 is the digest of a stored file's uncompressed content.
func contentSHA256(path string) (string, error) {
	reader, err := rollout.OpenHistoryFile(path)
	if err != nil {
		return "", err
	}
	digest := sha256.New()
	_, err = io.Copy(digest, reader)
	return hex.EncodeToString(digest.Sum(nil)), errors.Join(err, reader.Close())
}

func copyFileContents(source string, target string) (err error) {
	input, err := os.Open(source)
	if err != nil {
		return err
	}
	defer func() { err = errors.Join(err, input.Close()) }()
	output, err := os.OpenFile(target, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0o600)
	if err != nil {
		return err
	}
	_, err = io.Copy(output, input)
	return errors.Join(err, output.Close())
}

func fileSHA256(path string) (string, error) {
	file, err := os.Open(path)
	if err != nil {
		return "", err
	}
	digest := sha256.New()
	_, err = io.Copy(digest, file)
	return hex.EncodeToString(digest.Sum(nil)), errors.Join(err, file.Close())
}
