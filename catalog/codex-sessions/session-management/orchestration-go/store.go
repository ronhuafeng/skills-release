package sessionmanagement

import (
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"sort"

	rollout "github.com/ronhuafeng/skills/harnesses/codex/rollout-go"
)

// StoreFile is one stored history file of a thread.
type StoreFile struct {
	Path       string `json:"path"`
	FileID     string `json:"file_id"`
	Compressed bool   `json:"compressed"`
	Bytes      int64  `json:"bytes"`
	BaseFileID string `json:"base_file_id,omitempty"`
	Head       bool   `json:"head"`
}

// StoreThread is the persisted identity and lineage of one thread.
type StoreThread struct {
	ID             string      `json:"id"`
	Kind           string      `json:"kind"`
	Archived       bool        `json:"archived"`
	CWD            string      `json:"cwd"`
	Family         string      `json:"family"`
	ParentThreadID string      `json:"parent_thread_id,omitempty"`
	ForkedFromID   string      `json:"forked_from_id,omitempty"`
	BaseThreadID   string      `json:"base_thread_id,omitempty"`
	MissingLineage []string    `json:"missing_lineage,omitempty"`
	SelfContained  bool        `json:"self_contained"`
	StoredBytes    int64       `json:"stored_bytes"`
	Files          []StoreFile `json:"files"`
}

// StoreFamily is one set of threads joined by spawn, fork, or history-base
// lineage.
type StoreFamily struct {
	ID          string   `json:"id"`
	Roots       []string `json:"roots"`
	Members     []string `json:"members"`
	StoredBytes int64    `json:"stored_bytes"`
}

// StoreUnreadable is a stored file that could not be placed in the inventory.
type StoreUnreadable struct {
	Path   string `json:"path"`
	Reason string `json:"reason"`
}

// StoreInventory is the read-only lineage inventory of one Codex home.
type StoreInventory struct {
	CodexHome  string            `json:"codex_home"`
	Threads    []StoreThread     `json:"threads"`
	Families   []StoreFamily     `json:"families"`
	Unreadable []StoreUnreadable `json:"unreadable"`
}

// StoreMaterializeResult reports one self-contained rollout written outside
// the source home.
type StoreMaterializeResult struct {
	ThreadID string `json:"thread_id"`
	Path     string `json:"path"`
	rollout.MaterializeResult
}

type storeIndex struct {
	byFileID map[string]rollout.HistoryFile
	byThread map[string][]rollout.HistoryFile
	metas    map[string]rollout.SessionMetaLine
	bad      []StoreUnreadable
}

func readStoreIndex(codexHome string) (storeIndex, error) {
	files, err := rollout.ListHistoryFiles(codexHome)
	if err != nil {
		return storeIndex{}, err
	}
	index := storeIndex{
		byFileID: map[string]rollout.HistoryFile{},
		byThread: map[string][]rollout.HistoryFile{},
		metas:    map[string]rollout.SessionMetaLine{},
	}
	for _, file := range files {
		meta, err := rollout.HistoryFileMeta(file.Path)
		if err != nil {
			index.bad = append(index.bad, StoreUnreadable{Path: file.Path, Reason: err.Error()})
			continue
		}
		if meta.ID != file.ThreadID {
			index.bad = append(index.bad, StoreUnreadable{
				Path: file.Path, Reason: "session_meta id does not match the filename thread id",
			})
			continue
		}
		if previous, exists := index.byFileID[file.FileID()]; exists {
			return storeIndex{}, fmt.Errorf("history file id %s is stored twice: %s and %s",
				file.FileID(), previous.Path, file.Path)
		}
		index.byFileID[file.FileID()] = file
		index.byThread[file.ThreadID] = append(index.byThread[file.ThreadID], file)
		index.metas[file.Path] = meta
	}
	return index, nil
}

// InspectStore reads every stored history file's first record and returns
// threads, their files, and their lineage families. It changes nothing.
func InspectStore(codexHome string) (StoreInventory, error) {
	index, err := readStoreIndex(codexHome)
	if err != nil {
		return StoreInventory{}, err
	}
	inventory := StoreInventory{CodexHome: codexHome, Unreadable: index.bad}
	if inventory.Unreadable == nil {
		inventory.Unreadable = []StoreUnreadable{}
	}
	threads := map[string]*StoreThread{}
	for id, files := range index.byThread {
		head, err := rollout.HeadHistoryFile(files)
		if err != nil {
			return StoreInventory{}, err
		}
		meta := index.metas[head.Path]
		thread := &StoreThread{
			ID: id, Kind: threadKind(meta), Archived: head.Archived, CWD: meta.CWD, SelfContained: true,
		}
		if meta.ParentThreadID != nil {
			thread.ParentThreadID = *meta.ParentThreadID
		} else if parent := spawnParent(meta.Source); parent != "" {
			thread.ParentThreadID = parent
		}
		if meta.ForkedFromID != nil {
			thread.ForkedFromID = *meta.ForkedFromID
		}
		for _, file := range files {
			info, err := os.Stat(file.Path)
			if err != nil {
				return StoreInventory{}, err
			}
			stored := StoreFile{
				Path: file.Path, FileID: file.FileID(), Compressed: file.Compressed,
				Bytes: info.Size(), Head: file.Path == head.Path,
			}
			base, err := index.metas[file.Path].Base()
			if err != nil {
				return StoreInventory{}, fmt.Errorf("%s: %w", file.Path, err)
			}
			if base != nil {
				stored.BaseFileID = base.FileID
				thread.SelfContained = false
				owner, found := index.byFileID[base.FileID]
				if !found {
					thread.MissingLineage = append(thread.MissingLineage, "history_base:"+base.FileID)
				} else if owner.ThreadID != id {
					thread.BaseThreadID = owner.ThreadID
				}
			}
			thread.StoredBytes += info.Size()
			thread.Files = append(thread.Files, stored)
		}
		threads[id] = thread
	}

	parent := map[string]string{}
	var find func(string) string
	find = func(id string) string {
		if parent[id] == id {
			return id
		}
		parent[id] = find(parent[id])
		return parent[id]
	}
	for id := range threads {
		parent[id] = id
	}
	for id, thread := range threads {
		for label, other := range map[string]string{
			"parent_thread_id": thread.ParentThreadID,
			"forked_from_id":   thread.ForkedFromID,
			"base_thread_id":   thread.BaseThreadID,
		} {
			if other == "" {
				continue
			}
			if _, exists := threads[other]; !exists {
				thread.MissingLineage = append(thread.MissingLineage, label+":"+other)
				continue
			}
			left, right := find(id), find(other)
			if left != right {
				if left < right {
					parent[right] = left
				} else {
					parent[left] = right
				}
			}
		}
		sort.Strings(thread.MissingLineage)
	}
	families := map[string]*StoreFamily{}
	for id, thread := range threads {
		root := find(id)
		thread.Family = root
		family := families[root]
		if family == nil {
			family = &StoreFamily{ID: root, Roots: []string{}}
			families[root] = family
		}
		family.Members = append(family.Members, id)
		family.StoredBytes += thread.StoredBytes
		if thread.Kind == "root" {
			family.Roots = append(family.Roots, id)
		}
		inventory.Threads = append(inventory.Threads, *thread)
	}
	sort.Slice(inventory.Threads, func(left, right int) bool {
		return inventory.Threads[left].ID < inventory.Threads[right].ID
	})
	for _, family := range families {
		sort.Strings(family.Members)
		sort.Strings(family.Roots)
		inventory.Families = append(inventory.Families, *family)
	}
	sort.Slice(inventory.Families, func(left, right int) bool {
		return inventory.Families[left].ID < inventory.Families[right].ID
	})
	return inventory, nil
}

// MaterializeThread writes one thread's complete history as a self-contained
// plain rollout under outputCodexHome, which must lie outside codexHome. The
// source home is only read. An existing output file is never replaced.
func MaterializeThread(codexHome string, threadID string, outputCodexHome string) (StoreMaterializeResult, error) {
	if !filepath.IsAbs(outputCodexHome) || outputCodexHome != filepath.Clean(outputCodexHome) {
		return StoreMaterializeResult{}, fmt.Errorf("output codex home must be an absolute clean path")
	}
	if pathInside(codexHome, outputCodexHome) {
		return StoreMaterializeResult{}, fmt.Errorf("output codex home must lie outside the source codex home")
	}
	index, err := readStoreIndex(codexHome)
	if err != nil {
		return StoreMaterializeResult{}, err
	}
	files := index.byThread[threadID]
	if len(files) == 0 {
		return StoreMaterializeResult{}, fmt.Errorf("thread has no readable history file: %s", threadID)
	}
	head, err := rollout.HeadHistoryFile(files)
	if err != nil {
		return StoreMaterializeResult{}, err
	}
	first := files[0]
	for _, file := range files {
		if file.SegmentID == "" {
			first = file
		}
	}
	directory := filepath.Join(outputCodexHome, "sessions", first.Timestamp[0:4], first.Timestamp[5:7], first.Timestamp[8:10])
	if err := os.MkdirAll(directory, 0o700); err != nil {
		return StoreMaterializeResult{}, err
	}
	path := filepath.Join(directory, "rollout-"+first.Timestamp+"-"+threadID+".jsonl")
	output, err := os.OpenFile(path, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0o600)
	if err != nil {
		return StoreMaterializeResult{}, err
	}
	result, err := rollout.Materialize(index.byFileID, head, output)
	if closeErr := output.Close(); err == nil {
		err = closeErr
	}
	if err != nil {
		return StoreMaterializeResult{}, errors.Join(err, os.Remove(path))
	}
	return StoreMaterializeResult{ThreadID: threadID, Path: path, MaterializeResult: result}, nil
}

func threadKind(meta rollout.SessionMetaLine) string {
	var source map[string]json.RawMessage
	if json.Unmarshal(meta.Source, &source) != nil || source["subagent"] == nil {
		return "root"
	}
	var subagent map[string]json.RawMessage
	if json.Unmarshal(source["subagent"], &subagent) == nil && subagent["thread_spawn"] != nil {
		return "spawn"
	}
	return "subagent"
}

func spawnParent(source json.RawMessage) string {
	var decoded struct {
		Subagent struct {
			ThreadSpawn struct {
				ParentThreadID string `json:"parent_thread_id"`
			} `json:"thread_spawn"`
		} `json:"subagent"`
	}
	if json.Unmarshal(source, &decoded) != nil {
		return ""
	}
	return decoded.Subagent.ThreadSpawn.ParentThreadID
}
