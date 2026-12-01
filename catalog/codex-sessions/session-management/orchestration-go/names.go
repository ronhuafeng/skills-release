package sessionmanagement

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"time"

	"github.com/ronhuafeng/llm-go/codexsdk"
	"github.com/ronhuafeng/llm-go/codexsdk/protocolv2"
	rollout "github.com/ronhuafeng/skills/harnesses/codex/rollout-go"
)

// NamesExport is the user-set thread names of one home, plus the manifest
// titles of generated split parts.
type NamesExport struct {
	ThreadsListed int               `json:"threads_listed"`
	Names         map[string]string `json:"names"`
}

// NamesApplyResult reports the names set in one home.
type NamesApplyResult struct {
	Applied  int      `json:"applied"`
	Archived int      `json:"archived"`
	Absent   []string `json:"absent"`
	Mismatch []string `json:"mismatch"`
}

var allThreadSourceKinds = []protocolv2.ThreadSourceKind{
	"cli", "vscode", "exec", "appServer", "subAgent", "subAgentReview",
	"subAgentCompact", "subAgentThreadSpawn", "subAgentOther", "unknown",
}

func homeAppServer(codexHome string, name string) (*codexsdk.Client, error) {
	return newAppServerClientForCommand(codexHome, name, name,
		[]string{"env", "CODEX_HOME=" + codexHome, "codex", "app-server", "--stdio"})
}

func listThreadNames(ctx context.Context, client *codexsdk.Client, stateOnly bool) (map[string]string, int, error) {
	names := map[string]string{}
	listed := 0
	limit := uint32(200)
	for _, archived := range []bool{false, true} {
		var cursor *protocolv2.Nullable[string]
		for {
			page, err := client.Threads().List(ctx, protocolv2.ThreadListParams{
				Archived: protocolv2.Value(archived), Cursor: cursor, Limit: protocolv2.Value(limit),
				SourceKinds: protocolv2.Value(allThreadSourceKinds), UseStateDbOnly: &stateOnly,
			})
			if err != nil {
				return nil, 0, err
			}
			listed += len(page.Data)
			for _, thread := range page.Data {
				if name, ok := nullableValue(thread.Name); ok && name != "" {
					names[thread.ID] = name
				}
			}
			next, ok := nullableValue(page.NextCursor)
			if !ok || next == "" {
				break
			}
			cursor = protocolv2.Value(next)
		}
	}
	return names, listed, nil
}

// ExportNames reads user-set thread names without starting Codex on the
// source home: it copies the source state database into a new scratch home
// and lists threads there from the database alone. Split sources are replaced
// by their parts' manifest titles.
func ExportNames(ctx context.Context, codexHome string, scratchHome string, splitManifests []string) (NamesExport, error) {
	if !absoluteCleanPath(codexHome) || !absoluteCleanPath(scratchHome) || pathInside(codexHome, scratchHome) {
		return NamesExport{}, fmt.Errorf("scratch home must be an absolute clean path outside the source home")
	}
	if err := os.Mkdir(scratchHome, 0o700); err != nil {
		return NamesExport{}, err
	}
	copied := 0
	for _, name := range []string{"state_5.sqlite", "state_5.sqlite-wal"} {
		err := copyFileContents(filepath.Join(codexHome, name), filepath.Join(scratchHome, name))
		if err == nil {
			copied++
		} else if !os.IsNotExist(err) {
			return NamesExport{}, err
		}
	}
	if copied == 0 {
		return NamesExport{}, fmt.Errorf("source home has no state database to read names from")
	}
	client, err := homeAppServer(scratchHome, "session-management-names-export")
	if err != nil {
		return NamesExport{}, err
	}
	names, listed, err := listThreadNames(ctx, client, true)
	if closeErr := client.Close(); err == nil {
		err = closeErr
	}
	if err != nil {
		return NamesExport{}, err
	}
	for _, path := range splitManifests {
		manifest, err := validatePublishedSplitManifest(path)
		if err != nil {
			return NamesExport{}, fmt.Errorf("%s: %w", path, err)
		}
		delete(names, manifest.SourceSessionID)
		for _, part := range manifest.Parts {
			names[part.SessionID] = part.Title
		}
	}
	return NamesExport{ThreadsListed: listed, Names: names}, nil
}

// ApplyNames sets thread names in a home whose database Codex has already
// rebuilt. An archived thread cannot be named, so it is unarchived, named,
// and archived again, and its history file time is restored afterwards. Each
// mutation is issued once; the result lists every name that did not read
// back.
func ApplyNames(ctx context.Context, codexHome string, names map[string]string) (NamesApplyResult, error) {
	result := NamesApplyResult{Absent: []string{}, Mismatch: []string{}}
	files, err := rollout.ListHistoryFiles(codexHome)
	if err != nil {
		return result, err
	}
	archived := map[string]bool{}
	present := map[string]bool{}
	modified := map[string]time.Time{}
	for _, file := range files {
		present[file.ThreadID] = true
		archived[file.ThreadID] = file.Archived
		if info, err := os.Stat(file.Path); err == nil {
			modified[filepath.Base(file.Path)] = info.ModTime()
		}
	}
	ids := make([]string, 0, len(names))
	for id := range names {
		ids = append(ids, id)
	}
	sort.Strings(ids)
	client, err := homeAppServer(codexHome, "session-management-names-apply")
	if err != nil {
		return result, err
	}
	defer client.Close()
	threads := client.Threads()
	for _, id := range ids {
		if !present[id] {
			result.Absent = append(result.Absent, id)
			continue
		}
		if archived[id] {
			if _, err := threads.Unarchive(ctx, protocolv2.ThreadUnarchiveParams{ThreadID: id}); err != nil {
				return result, fmt.Errorf("unarchive %s: %w", id, err)
			}
		}
		_, err := threads.NameSet(ctx, protocolv2.ThreadSetNameParams{ThreadID: id, Name: names[id]})
		if archived[id] {
			if _, archiveErr := threads.Archive(ctx, protocolv2.ThreadArchiveParams{ThreadID: id}); archiveErr != nil {
				return result, fmt.Errorf("archive %s again: %w", id, archiveErr)
			}
			result.Archived++
		}
		if err != nil {
			return result, fmt.Errorf("name %s: %w", id, err)
		}
		result.Applied++
	}
	after, err := rollout.ListHistoryFiles(codexHome)
	if err != nil {
		return result, err
	}
	for _, file := range after {
		if stamp, known := modified[filepath.Base(file.Path)]; known {
			if info, err := os.Stat(file.Path); err == nil && !info.ModTime().Equal(stamp) {
				if err := os.Chtimes(file.Path, stamp, stamp); err != nil {
					return result, err
				}
			}
		}
	}
	// Read each name back by id: a thread list may omit some threads.
	for _, id := range ids {
		if !present[id] {
			continue
		}
		read, err := threads.Read(ctx, protocolv2.ThreadReadParams{ThreadID: id})
		name, _ := nullableValue(read.Thread.Name)
		if err != nil || name != names[id] {
			result.Mismatch = append(result.Mismatch, id)
		}
	}
	return result, nil
}

// ReadNames decodes a names export file.
func ReadNames(path string) (map[string]string, error) {
	raw, err := os.ReadFile(path)
	if err != nil {
		return nil, err
	}
	var export NamesExport
	if err := json.Unmarshal(raw, &export); err != nil {
		return nil, err
	}
	if export.Names == nil {
		return nil, fmt.Errorf("names file has no names object")
	}
	return export.Names, nil
}
