package sessionmanagement

import (
	"encoding/json"
	"sort"
	"strings"

	rollout "github.com/ronhuafeng/skills/harnesses/codex/rollout-go"
)

const (
	digestFirstUsers = 8
	digestLastUsers  = 3
	digestFinals     = 2
	digestUserRunes  = 300
	digestFinalRunes = 400
)

// DigestThread is a bounded view of one root thread's visible conversation:
// enough to judge what kind of work it did, never the whole history.
type DigestThread struct {
	ID           string   `json:"id"`
	Created      string   `json:"created"`
	Archived     bool     `json:"archived"`
	CWD          string   `json:"cwd"`
	Source       string   `json:"source"`
	ThreadSource string   `json:"thread_source,omitempty"`
	UserMessages int      `json:"user_messages"`
	Users        []string `json:"users"`
	Finals       []string `json:"finals"`
}

// DigestStore returns a digest of every root thread in a home, oldest first:
// its first and last user messages and its last final answers, each clipped.
// Archived threads are included only on request. It changes nothing.
func DigestStore(codexHome string, includeArchived bool) ([]DigestThread, error) {
	index, err := readStoreIndex(codexHome)
	if err != nil {
		return nil, err
	}
	digests := []DigestThread{}
	for id, files := range index.byThread {
		head, err := rollout.HeadHistoryFile(files)
		if err != nil {
			return nil, err
		}
		meta := index.metas[head.Path]
		if threadKind(meta) != "root" || (head.Archived && !includeArchived) {
			continue
		}
		digest := DigestThread{ID: id, Created: meta.Timestamp, Archived: head.Archived, CWD: meta.CWD,
			Users: []string{}, Finals: []string{}}
		if json.Unmarshal(meta.Source, &digest.Source) != nil {
			digest.Source = string(meta.Source)
		}
		if meta.ThreadSource != nil {
			digest.ThreadSource = *meta.ThreadSource
		}
		users, finals := []string{}, []string{}
		err = rollout.ScanThreadHistory(index.byFileID, head, func(record rollout.Record) error {
			content, err := record.Content()
			if err != nil || content == nil || strings.TrimSpace(content.Text) == "" {
				return nil
			}
			switch content.Kind {
			case rollout.ContentUser:
				users = append(users, content.Text)
			case rollout.ContentFinal:
				finals = append(finals, content.Text)
			}
			return nil
		})
		if err != nil {
			return nil, err
		}
		digest.UserMessages = len(users)
		for position, text := range users {
			if position < digestFirstUsers || position >= len(users)-digestLastUsers {
				digest.Users = append(digest.Users, clipRunes(text, digestUserRunes))
			}
		}
		if len(finals) > digestFinals {
			finals = finals[len(finals)-digestFinals:]
		}
		for _, text := range finals {
			digest.Finals = append(digest.Finals, clipRunes(text, digestFinalRunes))
		}
		digests = append(digests, digest)
	}
	sort.Slice(digests, func(left, right int) bool {
		if digests[left].Created != digests[right].Created {
			return digests[left].Created < digests[right].Created
		}
		return digests[left].ID < digests[right].ID
	})
	return digests, nil
}

func clipRunes(text string, limit int) string {
	text = strings.Join(strings.Fields(text), " ")
	runes := []rune(text)
	if len(runes) <= limit {
		return text
	}
	return string(runes[:limit]) + "…"
}
