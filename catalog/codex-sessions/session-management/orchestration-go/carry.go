package sessionmanagement

import (
	"bytes"
	"encoding/json"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"sort"
	"strings"
)

// CarryRequest prepares the state databases that a swap installs beside a
// staged tree. RebuiltHome is a clone of the staged tree on which Codex has
// already backfilled a database; it supplies the rows of generated parts.
type CarryRequest struct {
	CodexHome   string `json:"codex_home"`
	StagedHome  string `json:"staged_home"`
	RebuiltHome string `json:"rebuilt_home"`
	OutputDir   string `json:"output_dir"`
}

// CarryResult reports the prepared databases and the proof of their rows.
type CarryResult struct {
	OutputDir        string   `json:"output_dir"`
	RemovedThreads   int      `json:"removed_threads"`
	InsertedParts    int      `json:"inserted_parts"`
	UpdatedThreads   int      `json:"updated_threads"`
	ThreadRows       int      `json:"thread_rows"`
	ReassignedDesk   int      `json:"reassigned_desktop_projects"`
	ProjectionsReset int      `json:"projections_reset"`
	Problems         []string `json:"problems"`
}

// carryDatabases are the databases, relative to a Codex home, that a swap
// replaces with prepared copies. A home that lacks one simply has none to
// carry; state_5.sqlite is required.
var carryDatabases = []string{
	"state_5.sqlite", "thread_history_1.sqlite", ".codex-global-state.sqlite",
	"goals_1.sqlite", "queue_1.sqlite", filepath.Join("sqlite", "codex.db"),
}

type carryPlan struct {
	removed     []string
	parts       map[string]string            // part id -> title
	partSources map[string]string            // part id -> split source id
	lastPart    map[string]string            // split source id -> its last part
	rewritten   map[string]map[string]string // thread id -> old lineage id -> part id
}

// CarryState copies the live state databases and edits the copies so that
// they describe the staged tree: rows of split sources are removed, rows of
// generated parts are taken from the rebuilt database, and rewritten threads
// receive their new file path, origin, and spawn parent. Every other row and
// table is kept as it is, so names, sections, projects, links, and read state
// survive. Codex must not be running; the live databases are only read.
func CarryState(req CarryRequest) (CarryResult, error) {
	result := CarryResult{OutputDir: req.OutputDir, Problems: []string{}}
	for _, path := range []string{req.CodexHome, req.StagedHome, req.RebuiltHome, req.OutputDir} {
		if !absoluteCleanPath(path) {
			return result, fmt.Errorf("every carry path must be absolute and clean")
		}
	}
	if pathInside(req.CodexHome, req.OutputDir) {
		return result, fmt.Errorf("output dir must lie outside the codex home")
	}
	running, err := codexRunning()
	if err != nil || running {
		return result, fmt.Errorf("Codex must not be running (running=%v, error=%v)", running, err)
	}
	plan, err := readCarryPlan(req.StagedHome)
	if err != nil {
		return result, err
	}
	if err := os.Mkdir(req.OutputDir, 0o700); err != nil {
		return result, err
	}
	if !fileExists(filepath.Join(req.CodexHome, "state_5.sqlite")) {
		return result, fmt.Errorf("the codex home has no state_5.sqlite")
	}
	for _, name := range carryDatabases {
		if !fileExists(filepath.Join(req.CodexHome, name)) {
			continue
		}
		if err := os.MkdirAll(filepath.Dir(filepath.Join(req.OutputDir, name)), 0o700); err != nil {
			return result, err
		}
		if err := sqliteBackup(filepath.Join(req.CodexHome, name), filepath.Join(req.OutputDir, name)); err != nil {
			return result, fmt.Errorf("copy %s: %w", name, err)
		}
	}
	state := filepath.Join(req.OutputDir, "state_5.sqlite")
	rebuilt := filepath.Join(req.RebuiltHome, "state_5.sqlite")
	for _, query := range []string{"select group_concat(version) from (select version from _sqlx_migrations order by version)"} {
		left, err := sqliteQuery(state, query)
		if err != nil {
			return result, err
		}
		right, err := sqliteQuery(rebuilt, query)
		if err != nil {
			return result, err
		}
		if left != right {
			return result, fmt.Errorf("the rebuilt database was made by a different Codex schema")
		}
	}

	script := &strings.Builder{}
	fmt.Fprintf(script, "attach database %s as rebuilt;\nbegin;\n", sqliteQuote(rebuilt))
	script.WriteString("create temp table removed(id text primary key);\n" +
		"create temp table parts(id text primary key, title text not null, source text not null, last integer not null);\n" +
		"create temp table rewritten(id text primary key);\n" +
		"create temp table moved(child text not null, old text not null, new text not null);\n")
	for _, id := range plan.removed {
		fmt.Fprintf(script, "insert into removed values(%s);\n", sqliteQuote(id))
	}
	for id, title := range plan.parts {
		source := plan.partSources[id]
		last := 0
		if plan.lastPart[source] == id {
			last = 1
		}
		fmt.Fprintf(script, "insert into parts values(%s, %s, %s, %d);\n", sqliteQuote(id), sqliteQuote(title), sqliteQuote(source), last)
	}
	for child, moves := range plan.rewritten {
		fmt.Fprintf(script, "insert into rewritten values(%s);\n", sqliteQuote(child))
		for old, target := range moves {
			fmt.Fprintf(script, "insert into moved values(%s, %s, %s);\n", sqliteQuote(child), sqliteQuote(old), sqliteQuote(target))
		}
	}
	rebuiltPrefix := sqliteQuote(req.RebuiltHome + string(filepath.Separator))
	livePrefix := sqliteQuote(req.CodexHome + string(filepath.Separator))
	fmt.Fprintf(script, `
-- Generated parts: the rows Codex built from their files, at their live path,
-- named by their manifest title, in their source's project.
insert into threads select * from rebuilt.threads where id in (select id from parts);
update threads set
  name = (select title from parts where parts.id = threads.id),
  rollout_path = replace(rollout_path, %[1]s, %[2]s),
  project_id = (select s.project_id from threads s join parts p on s.id = p.source where p.id = threads.id)
  where id in (select id from parts);
-- The last part continues the source's place in the sidebar and its links.
update threads set (thread_section_id, section_position, section_entered_at_ms, is_pinned) =
  (select s.thread_section_id, s.section_position, s.section_entered_at_ms, s.is_pinned
     from threads s join parts p on s.id = p.source where p.id = threads.id)
  where id in (select id from parts where last = 1);
update thread_attachments set thread_id = (select p.id from parts p where p.source = thread_attachments.thread_id and p.last = 1)
  where thread_id in (select id from removed);
-- Rewritten threads: new file and origin; every other column is the user's.
update threads set
  rollout_path = replace((select r.rollout_path from rebuilt.threads r where r.id = threads.id), %[1]s, %[2]s),
  source = (select r.source from rebuilt.threads r where r.id = threads.id)
  where id in (select id from rewritten);
update threads set attached_thread_parent_id =
  (select m.new from moved m where m.child = threads.id and m.old = threads.attached_thread_parent_id)
  where exists (select 1 from moved m where m.child = threads.id and m.old = threads.attached_thread_parent_id);
update thread_spawn_edges set parent_thread_id =
  (select m.new from moved m where m.child = thread_spawn_edges.child_thread_id and m.old = thread_spawn_edges.parent_thread_id)
  where exists (select 1 from moved m where m.child = thread_spawn_edges.child_thread_id and m.old = thread_spawn_edges.parent_thread_id);
-- Split sources leave no row behind.
delete from thread_read_receipts where thread_id in (select id from removed);
delete from thread_dynamic_tools where thread_id in (select id from removed);
delete from thread_spawn_edges where child_thread_id in (select id from removed) or parent_thread_id in (select id from removed);
delete from threads where id in (select id from removed);
commit;
`, rebuiltPrefix, livePrefix)
	if err := sqliteRun(state, script.String()); err != nil {
		return result, fmt.Errorf("edit state copy: %w", err)
	}

	reset := append(append([]string{}, plan.removed...), keys(plan.rewritten)...)
	history := &strings.Builder{}
	history.WriteString("begin;\ncreate temp table reset(id text primary key);\n")
	for _, id := range reset {
		fmt.Fprintf(history, "insert or ignore into reset values(%s);\n", sqliteQuote(id))
	}
	for _, table := range []string{"thread_turns", "thread_items", "thread_realtime_items", "thread_history_projection_state"} {
		fmt.Fprintf(history, "delete from %s where thread_id in (select id from reset);\n", table)
	}
	history.WriteString("commit;\n")
	if fileExists(filepath.Join(req.OutputDir, "thread_history_1.sqlite")) {
		if err := sqliteRun(filepath.Join(req.OutputDir, "thread_history_1.sqlite"), history.String()); err != nil {
			return result, fmt.Errorf("edit history copy: %w", err)
		}
	}
	if err := carryThreadKeyedDatabases(req.OutputDir, plan); err != nil {
		return result, err
	}
	result.ProjectionsReset = len(reset)

	reassigned := 0
	if fileExists(filepath.Join(req.OutputDir, ".codex-global-state.sqlite")) {
		reassigned, err = carryDesktopAssignments(filepath.Join(req.OutputDir, ".codex-global-state.sqlite"), plan)
	}
	if err != nil {
		return result, err
	}
	result.ReassignedDesk = reassigned
	result.RemovedThreads, result.InsertedParts, result.UpdatedThreads = len(plan.removed), len(plan.parts), len(plan.rewritten)
	return result, verifyCarry(req, plan, &result)
}

// carryThreadKeyedDatabases edits the other per-thread databases: a split
// source's goal passes to its last part, and queue revisions and desktop
// catalog and timeline rows of split sources are removed, so the desktop app
// stops listing threads that no longer exist.
func carryThreadKeyedDatabases(outputDir string, plan carryPlan) error {
	removed := quotedList(plan.removed)
	goals := filepath.Join(outputDir, "goals_1.sqlite")
	if fileExists(goals) {
		script := &strings.Builder{}
		script.WriteString("begin;\n")
		for _, source := range plan.removed {
			fmt.Fprintf(script, "insert or ignore into thread_goals (thread_id, goal_id, objective, status, token_budget, tokens_used, time_used_seconds, created_at_ms, updated_at_ms) "+
				"select %s, goal_id, objective, status, token_budget, tokens_used, time_used_seconds, created_at_ms, updated_at_ms from thread_goals where thread_id = %s;\n",
				sqliteQuote(plan.lastPart[source]), sqliteQuote(source))
		}
		fmt.Fprintf(script, "delete from thread_goal_continuation_deferrals where thread_id in (%[1]s);\ndelete from thread_goals where thread_id in (%[1]s);\ncommit;\n", removed)
		if err := sqliteRun(goals, script.String()); err != nil {
			return fmt.Errorf("edit goals copy: %w", err)
		}
	}
	queue := filepath.Join(outputDir, "queue_1.sqlite")
	if fileExists(queue) {
		if err := sqliteRun(queue, fmt.Sprintf("begin;\ndelete from queued_items where thread_id in (%[1]s);\ndelete from queued_thread_revisions where thread_id in (%[1]s);\ncommit;\n", removed)); err != nil {
			return fmt.Errorf("edit queue copy: %w", err)
		}
	}
	desktop := filepath.Join(outputDir, "sqlite", "codex.db")
	if fileExists(desktop) {
		if err := sqliteRun(desktop, fmt.Sprintf("begin;\ndelete from local_thread_catalog where host_id = 'local' and thread_id in (%[1]s);\ndelete from thread_timeline_ledger where host_id = 'local' and thread_id in (%[1]s);\ncommit;\n", removed)); err != nil {
			return fmt.Errorf("edit desktop catalog copy: %w", err)
		}
	}
	return nil
}

// carryDesktopAssignments gives every part of a split source the desktop
// project assignment its source had.
func carryDesktopAssignments(database string, plan carryPlan) (int, error) {
	raw, err := sqliteQuery(database, "select value from settings where scope = 'global' and key = 'thread-project-assignments'")
	if err != nil || strings.TrimSpace(raw) == "" {
		return 0, err
	}
	var assignments map[string]json.RawMessage
	if err := json.Unmarshal([]byte(raw), &assignments); err != nil {
		return 0, fmt.Errorf("desktop project assignments are not an object: %w", err)
	}
	partsOf := map[string][]string{}
	for part, source := range plan.partSources {
		partsOf[source] = append(partsOf[source], part)
	}
	count := 0
	for _, source := range plan.removed {
		assignment, ok := assignments[source]
		if !ok {
			continue
		}
		for _, part := range partsOf[source] {
			assignments[part] = assignment
			count++
		}
		delete(assignments, source)
	}
	if count == 0 {
		return 0, nil
	}
	encoded, err := json.Marshal(assignments)
	if err != nil {
		return 0, err
	}
	return count, sqliteRun(database, fmt.Sprintf(
		"update settings set value = %s where scope = 'global' and key = 'thread-project-assignments';\n", sqliteQuote(string(encoded))))
}

// verifyCarry reads the prepared state database afresh and requires one row
// per staged thread at a path the staged tree holds, no row for a split
// source, and every moved spawn edge under its new parent.
func verifyCarry(req CarryRequest, plan carryPlan, result *CarryResult) error {
	state := filepath.Join(req.OutputDir, "state_5.sqlite")
	staged, err := InspectStore(req.StagedHome)
	if err != nil {
		return err
	}
	want := map[string]bool{}
	for _, thread := range staged.Threads {
		want[thread.ID] = true
	}
	rows, err := sqliteQuery(state, "select id || char(9) || rollout_path from threads")
	if err != nil {
		return err
	}
	got := map[string]bool{}
	for _, line := range strings.Split(rows, "\n") {
		fields := strings.SplitN(line, "\t", 2)
		if len(fields) != 2 {
			continue
		}
		got[fields[0]] = true
		if !want[fields[0]] {
			continue
		}
		relative, err := filepath.Rel(req.CodexHome, fields[1])
		if err != nil || strings.HasPrefix(relative, "..") {
			result.Problems = append(result.Problems, fields[0]+": rollout path is outside the codex home")
			continue
		}
		plain := strings.TrimSuffix(filepath.Join(req.StagedHome, relative), ".zst")
		if !fileExists(plain) && !fileExists(plain+".zst") {
			result.Problems = append(result.Problems, fields[0]+": rollout path names no staged file")
		}
	}
	result.ThreadRows = len(got)
	for id := range want {
		if !got[id] {
			result.Problems = append(result.Problems, id+": staged thread has no row")
		}
	}
	for _, id := range plan.removed {
		if got[id] {
			result.Problems = append(result.Problems, id+": split source row remains")
		}
	}
	edges, err := sqliteQuery(state, "select child_thread_id || char(9) || parent_thread_id from thread_spawn_edges")
	if err != nil {
		return err
	}
	parents := map[string]string{}
	for _, line := range strings.Split(edges, "\n") {
		if fields := strings.SplitN(line, "\t", 2); len(fields) == 2 {
			parents[fields[0]] = fields[1]
		}
	}
	removed := map[string]bool{}
	for _, id := range plan.removed {
		removed[id] = true
	}
	for child, parent := range parents {
		if removed[parent] {
			result.Problems = append(result.Problems, child+": spawn edge still names a split source")
		}
	}
	checks := []struct{ database, query, label string }{
		{"state_5.sqlite", "select count(*) from threads where attached_thread_parent_id in (" + quotedList(plan.removed) + ")", "attached thread parent"},
		{"goals_1.sqlite", "select count(*) from thread_goals where thread_id in (" + quotedList(plan.removed) + ")", "goal"},
		{"queue_1.sqlite", "select count(*) from queued_thread_revisions where thread_id in (" + quotedList(plan.removed) + ")", "queue revision"},
		{filepath.Join("sqlite", "codex.db"), "select count(*) from local_thread_catalog where host_id = 'local' and thread_id in (" + quotedList(plan.removed) + ")", "desktop catalog entry"},
	}
	for _, check := range checks {
		path := filepath.Join(req.OutputDir, check.database)
		if !fileExists(path) {
			continue
		}
		count, err := sqliteQuery(path, check.query)
		if err != nil {
			return err
		}
		if strings.TrimSpace(count) != "0" {
			result.Problems = append(result.Problems, fmt.Sprintf("%s %s still names a split source", count, check.label))
		}
	}
	for child, moves := range plan.rewritten {
		for old, target := range moves {
			if parent, ok := parents[child]; ok && parent == old {
				result.Problems = append(result.Problems, fmt.Sprintf("%s: spawn edge was not moved to %s", child, target))
			}
		}
	}
	return nil
}

func readCarryPlan(stagedHome string) (carryPlan, error) {
	raw, err := os.ReadFile(filepath.Join(stagedHome, stageManifestName))
	if err != nil {
		return carryPlan{}, err
	}
	var manifest StageManifest
	if err := json.Unmarshal(raw, &manifest); err != nil {
		return carryPlan{}, err
	}
	plan := carryPlan{parts: map[string]string{}, lastPart: map[string]string{}, rewritten: map[string]map[string]string{}, partSources: map[string]string{}}
	for _, thread := range manifest.Threads {
		switch thread.Action {
		case "replaced":
			split, err := readSplitManifest(thread.SplitManifest)
			if err != nil {
				return carryPlan{}, err
			}
			plan.removed = append(plan.removed, thread.SourceThreadID)
			for _, part := range split.Parts {
				plan.parts[part.SessionID] = part.Title
				plan.partSources[part.SessionID] = thread.SourceThreadID
			}
			plan.lastPart[thread.SourceThreadID] = split.Parts[len(split.Parts)-1].SessionID
		case "rewritten":
			plan.rewritten[thread.SourceThreadID] = thread.Repointed
		}
	}
	sort.Strings(plan.removed)
	return plan, nil
}

func sqliteRun(database string, script string) error {
	command := exec.Command("sqlite3", "-bail", database)
	command.Stdin = strings.NewReader(script)
	var stderr bytes.Buffer
	command.Stderr = &stderr
	if err := command.Run(); err != nil {
		return fmt.Errorf("%w: %s", err, strings.TrimSpace(stderr.String()))
	}
	return nil
}

// sqliteBackup copies a live database through a read-only connection, so the
// source is never written, not even by a checkpoint on close.
//
// A read-only connection cannot open a WAL database whose -shm file is absent,
// and Codex leaves some databases that way. When the database has no WAL
// content, it is opened as immutable, which creates no file and reads every
// committed page; with WAL content the -shm file exists and a plain read-only
// connection reads the WAL too.
func sqliteBackup(source string, target string) error {
	open := []string{"-readonly", source}
	if info, err := os.Stat(source + "-wal"); err != nil || info.Size() == 0 {
		open = []string{"file:" + source + "?immutable=1"}
	}
	command := exec.Command("sqlite3", append(append([]string{"-bail"}, open...), ".backup "+sqliteQuote(target))...)
	var stderr bytes.Buffer
	command.Stderr = &stderr
	if err := command.Run(); err != nil {
		return fmt.Errorf("%w: %s", err, strings.TrimSpace(stderr.String()))
	}
	return nil
}

// sqliteQuery reads a database this command owns: a prepared copy or a
// rebuilt scratch database.
func sqliteQuery(database string, query string) (string, error) {
	command := exec.Command("sqlite3", database, query)
	var stderr bytes.Buffer
	command.Stderr = &stderr
	output, err := command.Output()
	if err != nil {
		return "", fmt.Errorf("query %s: %w: %s", filepath.Base(database), err, strings.TrimSpace(stderr.String()))
	}
	return strings.TrimRight(string(output), "\n"), nil
}

func sqliteQuote(value string) string {
	return "'" + strings.ReplaceAll(value, "'", "''") + "'"
}

func quotedList(values []string) string {
	if len(values) == 0 {
		return "''"
	}
	quoted := make([]string, len(values))
	for index, value := range values {
		quoted[index] = sqliteQuote(value)
	}
	return strings.Join(quoted, ",")
}

func keys(values map[string]map[string]string) []string {
	result := make([]string, 0, len(values))
	for key := range values {
		result = append(result, key)
	}
	sort.Strings(result)
	return result
}

func fileExists(path string) bool {
	_, err := os.Stat(path)
	return err == nil
}
