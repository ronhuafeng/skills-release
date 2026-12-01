package rollout

import (
	"bufio"
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
	"time"

	"github.com/klauspost/compress/zstd"
	jsonl "github.com/ronhuafeng/skills/harnesses/codex/jsonl-go"
)

const uuidPattern = `[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}`

var historyFilenamePattern = regexp.MustCompile(
	`^rollout-([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}-[0-9]{2}-[0-9]{2})-(` + uuidPattern + `)(?:_(` + uuidPattern + `))?\.jsonl(\.zst)?$`,
)

var leadingOrdinalPattern = regexp.MustCompile(`^(\{"timestamp":"[^"\\]*","ordinal":)[0-9]+(,)`)

// HistoryFile is one physical file of a thread's persisted history. A thread
// has one file per history segment; a stored file may be zstd-compressed.
type HistoryFile struct {
	Path       string
	ThreadID   string
	SegmentID  string
	Timestamp  string
	Compressed bool
	Archived   bool
}

// FileID is the identity a history_base uses to name this file: the segment
// id of a later segment, or the thread id of the thread's first file.
func (file HistoryFile) FileID() string {
	if file.SegmentID != "" {
		return file.SegmentID
	}
	return file.ThreadID
}

// HistoryBase names the byte prefix of another history file that precedes the
// records of the file carrying it.
type HistoryBase struct {
	FileID              string `json:"thread_id"`
	EndOrdinalExclusive uint64 `json:"end_ordinal_exclusive"`
	EndByteOffset       int64  `json:"end_byte_offset"`
}

// MaterializeResult describes one self-contained rollout written by
// Materialize.
type MaterializeResult struct {
	Verbatim           bool     `json:"verbatim"`
	SourceFiles        []string `json:"source_files"`
	Records            int      `json:"records"`
	DroppedSessionMeta int      `json:"dropped_session_meta"`
	Bytes              int64    `json:"bytes"`
	SHA256             string   `json:"sha256"`
}

// ParseHistoryFilename decodes a stored rollout filename, including a later
// segment suffix and a compression suffix.
func ParseHistoryFilename(path string) (HistoryFile, bool) {
	match := historyFilenamePattern.FindStringSubmatch(filepath.Base(path))
	if match == nil {
		return HistoryFile{}, false
	}
	if _, err := time.Parse("2006-01-02T15-04-05", match[1]); err != nil {
		return HistoryFile{}, false
	}
	return HistoryFile{
		Path: path, ThreadID: match[2], SegmentID: match[3], Timestamp: match[1],
		Compressed: match[4] != "",
	}, true
}

// ListHistoryFiles returns every stored history file under the active and
// archived session roots, in path order.
func ListHistoryFiles(codexHome string) ([]HistoryFile, error) {
	if !filepath.IsAbs(codexHome) || codexHome != filepath.Clean(codexHome) {
		return nil, fmt.Errorf("codex home must be an absolute clean path")
	}
	files := []HistoryFile{}
	for _, root := range []struct {
		name     string
		archived bool
	}{{"sessions", false}, {"archived_sessions", true}} {
		directory := filepath.Join(codexHome, root.name)
		if _, err := os.Stat(directory); err != nil {
			if os.IsNotExist(err) {
				continue
			}
			return nil, err
		}
		err := filepath.WalkDir(directory, func(path string, entry fs.DirEntry, walkErr error) error {
			if walkErr != nil {
				return walkErr
			}
			if entry.IsDir() {
				return nil
			}
			if file, ok := ParseHistoryFilename(path); ok {
				file.Archived = root.archived
				files = append(files, file)
			}
			return nil
		})
		if err != nil {
			return nil, err
		}
	}
	sort.Slice(files, func(left, right int) bool { return files[left].Path < files[right].Path })
	return files, nil
}

type historyReader struct {
	io.Reader
	close func() error
}

func (reader historyReader) Close() error { return reader.close() }

// OpenHistoryFile opens one stored history file and returns its uncompressed
// bytes.
func OpenHistoryFile(path string) (io.ReadCloser, error) {
	file, err := os.Open(path)
	if err != nil {
		return nil, err
	}
	if !strings.HasSuffix(path, ".zst") {
		return file, nil
	}
	decoder, err := zstd.NewReader(file, zstd.WithDecoderConcurrency(1))
	if err != nil {
		return nil, errors.Join(err, file.Close())
	}
	return historyReader{Reader: decoder, close: func() error {
		decoder.Close()
		return file.Close()
	}}, nil
}

// HistoryFileMeta decodes the session_meta that must be the first record of a
// stored history file.
func HistoryFileMeta(path string) (SessionMetaLine, error) {
	reader, err := OpenHistoryFile(path)
	if err != nil {
		return SessionMetaLine{}, err
	}
	raw, readErr := bufio.NewReaderSize(reader, 1<<16).ReadBytes('\n')
	closeErr := reader.Close()
	if readErr != nil && readErr != io.EOF {
		return SessionMetaLine{}, readErr
	}
	if closeErr != nil {
		return SessionMetaLine{}, closeErr
	}
	raw = bytes.TrimRight(raw, "\n")
	if len(bytes.TrimSpace(raw)) == 0 {
		return SessionMetaLine{}, fmt.Errorf("%s: history file is empty", path)
	}
	meta, err := DecodeSessionMeta(recordFromLine(jsonl.Line{Path: path, Number: 1, Raw: raw}))
	if err != nil {
		return SessionMetaLine{}, fmt.Errorf("%s:1: %w", path, err)
	}
	return meta, nil
}

// Base returns the history base this session metadata names, or nil when the
// file is self-contained.
func (meta SessionMetaLine) Base() (*HistoryBase, error) {
	if len(meta.HistoryBase) == 0 || bytes.Equal(bytes.TrimSpace(meta.HistoryBase), []byte("null")) {
		return nil, nil
	}
	var base HistoryBase
	if err := json.Unmarshal(meta.HistoryBase, &base); err != nil {
		return nil, fmt.Errorf("history_base is not the expected object: %w", err)
	}
	if base.FileID == "" || base.EndByteOffset <= 0 {
		return nil, fmt.Errorf("history_base names no usable prefix")
	}
	return &base, nil
}

// HeadHistoryFile selects the file that carries a thread's current history:
// the one no other file of the same thread uses as its base.
func HeadHistoryFile(files []HistoryFile) (HistoryFile, error) {
	if len(files) == 0 {
		return HistoryFile{}, fmt.Errorf("thread has no history file")
	}
	based := map[string]bool{}
	for _, file := range files {
		meta, err := HistoryFileMeta(file.Path)
		if err != nil {
			return HistoryFile{}, err
		}
		base, err := meta.Base()
		if err != nil {
			return HistoryFile{}, fmt.Errorf("%s: %w", file.Path, err)
		}
		if base != nil {
			based[base.FileID] = true
		}
	}
	heads := []HistoryFile{}
	for _, file := range files {
		if !based[file.FileID()] {
			heads = append(heads, file)
		}
	}
	if len(heads) != 1 {
		return HistoryFile{}, fmt.Errorf("thread %s has %d head history files", files[0].ThreadID, len(heads))
	}
	return heads[0], nil
}

type historyPart struct {
	file    HistoryFile
	through int64
}

// Materialize writes the complete history of the thread whose current file is
// head as one self-contained plain rollout. byFileID must hold every history
// file of the store. A file with no history base is copied byte for byte. A
// based history is flattened: the head's session_meta comes first without its
// history_base, every other session_meta is dropped, and ordinals are made
// dense from zero.
func Materialize(byFileID map[string]HistoryFile, head HistoryFile, output io.Writer) (MaterializeResult, error) {
	headMeta, err := HistoryFileMeta(head.Path)
	if err != nil {
		return MaterializeResult{}, err
	}
	chain := []historyPart{{file: head, through: -1}}
	seen := map[string]bool{head.FileID(): true}
	meta := headMeta
	for {
		base, err := meta.Base()
		if err != nil {
			return MaterializeResult{}, fmt.Errorf("%s: %w", chain[0].file.Path, err)
		}
		if base == nil {
			break
		}
		file, found := byFileID[base.FileID]
		if !found {
			return MaterializeResult{}, fmt.Errorf("%s: history base file %s is not in the store", chain[0].file.Path, base.FileID)
		}
		if seen[base.FileID] {
			return MaterializeResult{}, fmt.Errorf("%s: history base chain repeats %s", head.Path, base.FileID)
		}
		seen[base.FileID] = true
		chain = append([]historyPart{{file: file, through: base.EndByteOffset}}, chain...)
		if meta, err = HistoryFileMeta(file.Path); err != nil {
			return MaterializeResult{}, err
		}
	}

	digest := sha256.New()
	counting := &countingWriter{writer: io.MultiWriter(output, digest)}
	result := MaterializeResult{Verbatim: len(chain) == 1}
	for _, part := range chain {
		result.SourceFiles = append(result.SourceFiles, part.file.Path)
	}
	if result.Verbatim {
		reader, err := OpenHistoryFile(head.Path)
		if err != nil {
			return MaterializeResult{}, err
		}
		buffered := bufio.NewReaderSize(reader, 1<<20)
		for {
			line, readErr := buffered.ReadBytes('\n')
			if len(bytes.TrimSpace(line)) > 0 {
				result.Records++
			}
			if _, err := counting.Write(line); err != nil {
				return MaterializeResult{}, errors.Join(err, reader.Close())
			}
			if readErr == io.EOF {
				break
			}
			if readErr != nil {
				return MaterializeResult{}, errors.Join(readErr, reader.Close())
			}
		}
		if err := reader.Close(); err != nil {
			return MaterializeResult{}, err
		}
		result.Bytes, result.SHA256 = counting.count, hex.EncodeToString(digest.Sum(nil))
		return result, nil
	}

	header, err := flattenedHeader(head.Path)
	if err != nil {
		return MaterializeResult{}, err
	}
	if _, err := counting.Write(append(header, '\n')); err != nil {
		return MaterializeResult{}, err
	}
	next := uint64(1)
	expected := uint64(0)
	for _, part := range chain {
		reader, err := OpenHistoryFile(part.file.Path)
		if err != nil {
			return MaterializeResult{}, err
		}
		var source io.Reader = reader
		if part.through >= 0 {
			source = io.LimitReader(reader, part.through)
		}
		buffered := bufio.NewReaderSize(source, 1<<20)
		var read int64
		for lineNumber := 1; ; lineNumber++ {
			line, readErr := buffered.ReadBytes('\n')
			read += int64(len(line))
			if readErr != nil && readErr != io.EOF {
				return MaterializeResult{}, errors.Join(readErr, reader.Close())
			}
			terminated := len(line) > 0 && line[len(line)-1] == '\n'
			line = bytes.TrimRight(line, "\n")
			if len(bytes.TrimSpace(line)) > 0 {
				if part.through >= 0 && !terminated {
					return MaterializeResult{}, errors.Join(
						fmt.Errorf("%s: history base offset %d is not a record boundary", part.file.Path, part.through),
						reader.Close(),
					)
				}
				record := recordFromLine(jsonl.Line{Path: part.file.Path, Number: lineNumber, Raw: line})
				if record.Envelope == nil {
					return MaterializeResult{}, errors.Join(
						fmt.Errorf("%s:%d: %w", part.file.Path, lineNumber, record.Err), reader.Close())
				}
				ordinal, present, err := record.Ordinal()
				if err != nil || !present || ordinal != expected {
					return MaterializeResult{}, errors.Join(
						fmt.Errorf("%s:%d: source ordinal is not the expected %d", part.file.Path, lineNumber, expected),
						reader.Close(),
					)
				}
				expected++
				if record.Envelope.Type == "session_meta" {
					result.DroppedSessionMeta++
				} else {
					rewritten, err := withOrdinal(line, next)
					if err != nil {
						return MaterializeResult{}, errors.Join(
							fmt.Errorf("%s:%d: %w", part.file.Path, lineNumber, err), reader.Close())
					}
					next++
					if _, err := counting.Write(append(rewritten, '\n')); err != nil {
						return MaterializeResult{}, errors.Join(err, reader.Close())
					}
				}
			}
			if readErr == io.EOF {
				break
			}
		}
		if err := reader.Close(); err != nil {
			return MaterializeResult{}, err
		}
		if part.through >= 0 && read != part.through {
			return MaterializeResult{}, fmt.Errorf(
				"%s: history base needs %d bytes, file holds %d", part.file.Path, part.through, read)
		}
	}
	// The head's own session_meta was dropped and re-emitted first.
	result.DroppedSessionMeta--
	result.Records = int(next)
	result.Bytes, result.SHA256 = counting.count, hex.EncodeToString(digest.Sum(nil))
	return result, nil
}

func flattenedHeader(path string) ([]byte, error) {
	reader, err := OpenHistoryFile(path)
	if err != nil {
		return nil, err
	}
	raw, readErr := bufio.NewReaderSize(reader, 1<<16).ReadBytes('\n')
	if err := reader.Close(); err != nil {
		return nil, err
	}
	if readErr != nil && readErr != io.EOF {
		return nil, readErr
	}
	var envelope map[string]json.RawMessage
	if err := json.Unmarshal(raw, &envelope); err != nil || envelope == nil {
		return nil, fmt.Errorf("%s:1: session_meta must be a JSON object", path)
	}
	var payload map[string]json.RawMessage
	if err := json.Unmarshal(envelope["payload"], &payload); err != nil || payload == nil {
		return nil, fmt.Errorf("%s:1: session_meta payload must be an object", path)
	}
	delete(payload, "history_base")
	encodedPayload, err := json.Marshal(payload)
	if err != nil {
		return nil, err
	}
	envelope["payload"] = encodedPayload
	envelope["ordinal"] = json.RawMessage("0")
	return json.Marshal(envelope)
}

func withOrdinal(line []byte, ordinal uint64) ([]byte, error) {
	if location := leadingOrdinalPattern.FindSubmatchIndex(line); location != nil {
		rewritten := make([]byte, 0, len(line)+8)
		rewritten = append(rewritten, line[location[2]:location[3]]...)
		rewritten = append(rewritten, fmt.Sprintf("%d", ordinal)...)
		return append(rewritten, line[location[4]:]...), nil
	}
	var envelope map[string]json.RawMessage
	if err := json.Unmarshal(line, &envelope); err != nil || envelope == nil {
		return nil, fmt.Errorf("record must be a JSON object")
	}
	envelope["ordinal"] = json.RawMessage(fmt.Sprintf("%d", ordinal))
	return json.Marshal(envelope)
}

type countingWriter struct {
	writer io.Writer
	count  int64
}

func (writer *countingWriter) Write(content []byte) (int, error) {
	written, err := writer.writer.Write(content)
	writer.count += int64(written)
	return written, err
}

// ReadHistoryContent returns the complete uncompressed bytes of one stored
// history file.
func ReadHistoryContent(path string) ([]byte, error) {
	reader, err := OpenHistoryFile(path)
	if err != nil {
		return nil, err
	}
	content, readErr := io.ReadAll(reader)
	return content, errors.Join(readErr, reader.Close())
}

// ResolveThreadHistory returns the one stored history file of a thread whose
// history is a single file with no history base, compressed or not. Active
// sessions win over archived ones. A thread stored in several segments or on
// a history base must be materialized instead.
func ResolveThreadHistory(codexHome string, threadID string, includeArchived bool) (HistoryFile, error) {
	files, err := ListHistoryFiles(codexHome)
	if err != nil {
		return HistoryFile{}, err
	}
	for _, archived := range []bool{false, true} {
		if archived && !includeArchived {
			break
		}
		matches := []HistoryFile{}
		for _, file := range files {
			if file.ThreadID == threadID && file.Archived == archived {
				matches = append(matches, file)
			}
		}
		if len(matches) == 0 {
			continue
		}
		if len(matches) > 1 {
			return HistoryFile{}, fmt.Errorf("thread %s is stored in %d history files; write it out with store materialize", threadID, len(matches))
		}
		meta, err := HistoryFileMeta(matches[0].Path)
		if err != nil {
			return HistoryFile{}, err
		}
		base, err := meta.Base()
		if err != nil {
			return HistoryFile{}, fmt.Errorf("%s: %w", matches[0].Path, err)
		}
		if base != nil {
			return HistoryFile{}, fmt.Errorf("thread %s depends on history file %s; write it out with store materialize", threadID, base.FileID)
		}
		return matches[0], nil
	}
	return HistoryFile{}, fmt.Errorf("rollout session not found: %s", threadID)
}

// SameHistoryFile reports whether two paths name the same stored history file,
// allowing one of them to have been compressed since.
func SameHistoryFile(left string, right string) bool {
	return strings.TrimSuffix(left, ".zst") == strings.TrimSuffix(right, ".zst")
}

// ScanThreadHistory visits every record of a thread's complete current
// history, as Materialize would write it, without writing a file.
func ScanThreadHistory(byFileID map[string]HistoryFile, head HistoryFile, visit func(Record) error) error {
	reader, writer := io.Pipe()
	done := make(chan error, 1)
	go func() {
		_, err := Materialize(byFileID, head, writer)
		writer.CloseWithError(err)
		done <- err
	}()
	buffered := bufio.NewReaderSize(reader, 1<<20)
	var visitErr error
	for lineNumber := 1; visitErr == nil; lineNumber++ {
		raw, readErr := buffered.ReadBytes('\n')
		raw = bytes.TrimRight(raw, "\n")
		if len(bytes.TrimSpace(raw)) > 0 {
			visitErr = visit(recordFromLine(jsonl.Line{Path: head.Path, Number: lineNumber, Raw: raw}))
		}
		if readErr == io.EOF {
			break
		}
		if readErr != nil {
			visitErr = readErr
		}
	}
	reader.CloseWithError(io.ErrClosedPipe)
	materializeErr := <-done
	if visitErr != nil {
		return visitErr
	}
	if materializeErr != nil && !errors.Is(materializeErr, io.ErrClosedPipe) {
		return materializeErr
	}
	return nil
}
