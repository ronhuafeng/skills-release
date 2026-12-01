package sessionmanagement

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
)

const carrySchema = `
create table _sqlx_migrations(version integer);
insert into _sqlx_migrations values (1), (2);
create table threads(id text primary key, name text, rollout_path text, project_id text,
  thread_section_id text, section_position integer, section_entered_at_ms integer,
  is_pinned integer not null default 0, source text, title text, attached_thread_parent_id text);
create table thread_attachments(id text primary key, thread_id text, attachment_type text, identity_key text, payload text);
create table thread_spawn_edges(parent_thread_id text, child_thread_id text primary key, status text);
create table thread_read_receipts(thread_id text primary key, revision text);
create table thread_dynamic_tools(thread_id text, position integer);
`

func sqliteExec(t *testing.T, database string, script string) {
	t.Helper()
	command := exec.Command("sqlite3", "-bail", database)
	command.Stdin = strings.NewReader(script)
	if output, err := command.CombinedOutput(); err != nil {
		t.Fatalf("sqlite3 %s: %v: %s", database, err, output)
	}
}

func sqliteValue(t *testing.T, database string, query string) string {
	t.Helper()
	value, err := sqliteQuery(database, query)
	if err != nil {
		t.Fatalf("%s: %v", query, err)
	}
	return value
}

func TestCarryKeepsUserStateAndDescribesStagedTree(t *testing.T) {
	if _, err := exec.LookPath("sqlite3"); err != nil {
		t.Skip("sqlite3 is not installed")
	}
	previous := codexRunning
	codexRunning = func() (bool, error) { return false, nil }
	t.Cleanup(func() { codexRunning = previous })

	base, err := filepath.EvalSymlinks(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	home := filepath.Join(base, "home")
	rootID := "019f5eb8-06b5-7813-84a2-f5ec6b85a473"
	childID := "019f5eb8-06b5-7813-84a2-f5ec6b85a474"
	otherID := "019f5eb8-06b5-7813-84a2-f5ec6b85a476"
	rootPath := writeSplitSource(t, home, t.TempDir(), rootID)
	day := filepath.Dir(rootPath)
	child := fmt.Sprintf(`{"timestamp":"2026-01-01T00:00:10Z","ordinal":0,"type":"session_meta","payload":{"id":%q,"session_id":%q,"timestamp":"2026-01-01T00:00:10Z","cwd":"/work","originator":"codex_cli_rs","cli_version":"0.144.1","history_mode":"paginated","parent_thread_id":%q,"source":{"subagent":{"thread_spawn":{"parent_thread_id":%q,"depth":1}}}}}`+"\n", childID, childID, rootID, rootID)
	other := fmt.Sprintf(`{"timestamp":"2026-01-03T00:00:00Z","ordinal":0,"type":"session_meta","payload":{"id":%q,"session_id":%q,"timestamp":"2026-01-03T00:00:00Z","cwd":"/work","originator":"codex_cli_rs","cli_version":"0.144.1","history_mode":"paginated","source":"cli"}}`+"\n", otherID, otherID)
	for name, content := range map[string]string{
		"rollout-2026-01-01T00-00-10-" + childID + ".jsonl": child,
		"rollout-2026-01-03T00-00-00-" + otherID + ".jsonl": other,
	} {
		if err := os.WriteFile(filepath.Join(day, name), []byte(content), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	_, receipt, err := inspectAll(t, PartitionInspectRequest{CodexHome: home, SessionID: rootID})
	if err != nil {
		t.Fatal(err)
	}
	plan, err := PlanPartition(context.Background(), PartitionPlanRequest{Receipt: receipt, Parts: standardSplitIntent()})
	if err != nil {
		t.Fatal(err)
	}
	split, err := ExecuteSplit(context.Background(), SplitExecuteRequest{Plan: plan, OutputCodexHome: filepath.Join(base, "bundle")})
	if err != nil {
		t.Fatal(err)
	}
	manifest, err := readSplitManifest(split.ManifestPath)
	if err != nil {
		t.Fatal(err)
	}
	first, last := manifest.Parts[0].SessionID, manifest.Parts[1].SessionID
	staged := filepath.Join(base, "staged")
	if _, err := StageStore(StageRequest{CodexHome: home, OutputCodexHome: staged, SplitManifests: []string{split.ManifestPath}}); err != nil {
		t.Fatal(err)
	}

	live := filepath.Join(home, "state_5.sqlite")
	sqliteExec(t, live, carrySchema+fmt.Sprintf(`
insert into threads values (%[1]q, 'old root', %[4]q, 'p1', 's1', 7, 9, 1, 'cli', 't', null);
insert into threads values (%[2]q, null, %[5]q, null, null, null, null, 0, 'unknown', 't', %[1]q);
insert into threads values (%[3]q, 'kept', %[6]q, null, null, null, null, 0, 'cli', 't', null);
insert into thread_attachments values ('a1', %[1]q, 'pull_request', 'k', '{}');
insert into thread_spawn_edges values (%[1]q, %[2]q, 'closed');
insert into thread_read_receipts values (%[1]q, 'r'), (%[3]q, 'r');
`, rootID, childID, otherID, rootPath, filepath.Join(day, "rollout-2026-01-01T00-00-10-"+childID+".jsonl"), filepath.Join(day, "rollout-2026-01-03T00-00-00-"+otherID+".jsonl")))
	history := filepath.Join(home, "thread_history_1.sqlite")
	sqliteExec(t, history, fmt.Sprintf(`
create table thread_turns(thread_id text); create table thread_items(thread_id text);
create table thread_realtime_items(thread_id text); create table thread_history_projection_state(thread_id text);
insert into thread_turns values (%q), (%q), (%q);
pragma journal_mode = wal;`, rootID, childID, otherID))
	// Codex leaves WAL databases with no -shm file; a read-only open fails on them.
	sqliteExec(t, live, "pragma journal_mode = wal;")
	for _, database := range []string{live, history} {
		for _, suffix := range []string{"-wal", "-shm"} {
			if _, err := os.Stat(database + suffix); err == nil {
				t.Fatalf("%s%s must be absent for this case", database, suffix)
			}
		}
	}
	assignments, _ := json.Marshal(map[string]any{rootID: map[string]string{"projectId": "local-1"}, otherID: map[string]string{"projectId": "local-2"}})
	sqliteExec(t, filepath.Join(home, ".codex-global-state.sqlite"), fmt.Sprintf(
		"create table settings(scope text, key text, value text); insert into settings values ('global', 'thread-project-assignments', %s);", sqliteQuote(string(assignments))))

	sqliteExec(t, filepath.Join(home, "goals_1.sqlite"), fmt.Sprintf(`
create table thread_goals(thread_id text primary key, goal_id text, objective text, status text, token_budget integer,
  tokens_used integer, time_used_seconds integer, created_at_ms integer, updated_at_ms integer);
create table thread_goal_continuation_deferrals(thread_id text primary key);
insert into thread_goals values (%[1]q, 'g1', 'ship it', 'paused', null, 1, 2, 3, 4);
insert into thread_goal_continuation_deferrals values (%[1]q);`, rootID))
	sqliteExec(t, filepath.Join(home, "queue_1.sqlite"), fmt.Sprintf(`
create table queued_items(id text primary key, thread_id text, payload_json text, queue_order integer, created_at_ms integer, updated_at_ms integer);
create table queued_thread_revisions(revision integer primary key autoincrement, thread_id text unique);
insert into queued_thread_revisions(thread_id) values (%q), (%q);`, rootID, otherID))
	if err := os.Mkdir(filepath.Join(home, "sqlite"), 0o700); err != nil {
		t.Fatal(err)
	}
	sqliteExec(t, filepath.Join(home, "sqlite", "codex.db"), fmt.Sprintf(`
create table local_thread_catalog(host_id text, thread_id text, display_title text, primary key (host_id, thread_id));
create table thread_timeline_ledger(host_id text, thread_id text, sequence integer, record_id text, payload_json text);
insert into local_thread_catalog values ('local', %[1]q, 'old root'), ('local', %[2]q, 'kept'), ('remote', %[1]q, 'other host');
insert into thread_timeline_ledger values ('local', %[1]q, 1, 'r', '{}');
pragma journal_mode = wal;`, rootID, otherID))

	rebuilt := filepath.Join(base, "rebuilt")
	inventory, err := InspectStore(staged)
	if err != nil {
		t.Fatal(err)
	}
	rows := &strings.Builder{}
	rows.WriteString(carrySchema)
	for _, thread := range inventory.Threads {
		relative, _ := filepath.Rel(staged, thread.Files[0].Path)
		source := "cli"
		if thread.ID == childID {
			source = `{"subagent":{"thread_spawn":{"parent_thread_id":"` + last + `"}}}`
		}
		fmt.Fprintf(rows, "insert into threads values (%s, null, %s, null, null, null, null, 0, %s, 'rebuilt', null);\n",
			sqliteQuote(thread.ID), sqliteQuote(filepath.Join(rebuilt, relative)), sqliteQuote(source))
	}
	if err := os.Mkdir(rebuilt, 0o700); err != nil {
		t.Fatal(err)
	}
	sqliteExec(t, filepath.Join(rebuilt, "state_5.sqlite"), rows.String())

	output := filepath.Join(base, "carried")
	result, err := CarryState(CarryRequest{CodexHome: home, StagedHome: staged, RebuiltHome: rebuilt, OutputDir: output})
	if err != nil || len(result.Problems) != 0 {
		t.Fatalf("carry = %#v, error = %v", result, err)
	}
	state := filepath.Join(output, "state_5.sqlite")
	expect := func(query string, want string) {
		t.Helper()
		if got := sqliteValue(t, state, query); got != want {
			t.Fatalf("%s = %q, want %q", query, got, want)
		}
	}
	expect("select count(*) from threads where id = '"+rootID+"'", "0")
	expect("select name || '|' || project_id || '|' || ifnull(thread_section_id, '-') from threads where id = '"+first+"'", "First objective|p1|-")
	expect("select name || '|' || project_id || '|' || thread_section_id || '|' || is_pinned from threads where id = '"+last+"'", "Second objective|p1|s1|1")
	expect("select count(*) from threads where id in ('"+first+"', '"+last+"') and rollout_path like '"+home+"/%'", "2")
	expect("select thread_id from thread_attachments", last)
	expect("select parent_thread_id from thread_spawn_edges where child_thread_id = '"+childID+"'", last)
	expect("select status from thread_spawn_edges where child_thread_id = '"+childID+"'", "closed")
	expect("select name || '|' || source from threads where id = '"+otherID+"'", "kept|cli")
	expect("select count(*) from thread_read_receipts", "1")
	expect("select attached_thread_parent_id from threads where id = '"+childID+"'", last)
	goals := filepath.Join(output, "goals_1.sqlite")
	if got := sqliteValue(t, goals, "select thread_id || '|' || status from thread_goals"); got != last+"|paused" {
		t.Fatalf("goals = %q", got)
	}
	if got := sqliteValue(t, goals, "select count(*) from thread_goal_continuation_deferrals"); got != "0" {
		t.Fatalf("deferrals = %q", got)
	}
	if got := sqliteValue(t, filepath.Join(output, "queue_1.sqlite"), "select group_concat(thread_id) from queued_thread_revisions"); got != otherID {
		t.Fatalf("queue = %q", got)
	}
	desktop := filepath.Join(output, "sqlite", "codex.db")
	if got := sqliteValue(t, desktop, "select group_concat(host_id || ':' || display_title) from local_thread_catalog order by 1"); got != "local:kept,remote:other host" {
		t.Fatalf("desktop catalog = %q", got)
	}
	if got := sqliteValue(t, desktop, "select count(*) from thread_timeline_ledger"); got != "0" {
		t.Fatalf("timeline = %q", got)
	}
	if got := sqliteValue(t, filepath.Join(output, "thread_history_1.sqlite"), "select group_concat(thread_id) from thread_turns"); got != otherID {
		t.Fatalf("history kept = %q", got)
	}
	var carried map[string]json.RawMessage
	if err := json.Unmarshal([]byte(sqliteValue(t, filepath.Join(output, ".codex-global-state.sqlite"),
		"select value from settings where key = 'thread-project-assignments'")), &carried); err != nil {
		t.Fatal(err)
	}
	if _, ok := carried[rootID]; ok || carried[first] == nil || carried[last] == nil || carried[otherID] == nil {
		t.Fatalf("desktop assignments = %v", carried)
	}
	if sqliteValue(t, live, "select count(*) from threads") != "3" {
		t.Fatal("the live database must be left as it was")
	}

	swapped, err := SwapStore(home, staged, filepath.Join(base, "swap-receipt.json"), output)
	if err != nil || swapped.Status != "swapped" {
		t.Fatalf("swap = %#v, error = %v", swapped, err)
	}
	if got := sqliteValue(t, live, "select count(*) from threads where id = '"+last+"'"); got != "1" {
		t.Fatal("the swap must install the carried state database")
	}
	if got := sqliteValue(t, filepath.Join(swapped.AsideDir, "state_5.sqlite"), "select count(*) from threads where id = '"+rootID+"'"); got != "1" {
		t.Fatal("the old state database must be kept aside")
	}
	if got := sqliteValue(t, filepath.Join(home, "sqlite", "codex.db"), "select count(*) from local_thread_catalog"); got != "2" {
		t.Fatal("the swap must install the carried desktop catalog")
	}
	if !fileExists(filepath.Join(swapped.AsideDir, "sqlite", "codex.db")) {
		t.Fatal("the old desktop catalog must be kept aside")
	}
	if inventory, err := InspectStore(home); err != nil || len(inventory.Threads) != 4 {
		t.Fatalf("live tree after swap = %v, %v", inventory, err)
	}
}
