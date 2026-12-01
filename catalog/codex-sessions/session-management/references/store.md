# What a Codex home persists

Each fact is marked **observed** (read from one real home, `codex-cli`
0.172.0, macOS) or **assumed** (inferred, never tested). One observation
proves only that home and version. Re-check a fact before relying on it for a
change that cannot be undone.

## History files

- **Observed.** Active threads live at
  `sessions/YYYY/MM/DD/rollout-<local-time>-<thread-id>.jsonl`; archived
  threads live flat in `archived_sessions/` under the same filename.
- **Observed.** A stored file may be `….jsonl.zst`. The database still names
  it `….jsonl`. Almost every file older than about a week was compressed.
- **Assumed.** Codex compresses idle rollouts itself and reads them back
  transparently.
- **Observed.** A thread can have more than one file. Later files are named
  `rollout-<time>-<thread-id>_<segment-id>.jsonl[.zst]`. The database points at
  the newest one, which is the only file of the thread that no other file of
  the thread uses as its base.
- **Observed.** Every record carries a dense `ordinal`, and every thread is
  `history_mode: paginated`, including threads created before that format.
- **Observed.** A few old files have no `session_meta` first record. Codex
  lists them as failed migrations; they belong to no readable thread.

## History base

- **Observed.** `session_meta.history_base` is
  `{thread_id, end_ordinal_exclusive, end_byte_offset}`. The file then holds
  only records from `end_ordinal_exclusive` on.
- **Observed.** `history_base.thread_id` names a history *file*: a thread id
  for that thread's first file, a segment id for a later segment.
  `end_byte_offset` is an offset into that file's own uncompressed bytes and
  falls on a record boundary. Bases chain.
- **Observed.** The base file's own `session_meta` records sit inside the
  prefix, so a based history contains several `session_meta` records.

## Lineage

- **Observed.** A spawned subagent is a separate self-contained thread:
  ordinals from zero, `parent_thread_id`,
  `source.subagent.thread_spawn.parent_thread_id`, usually `forked_from_id`
  equal to the parent, and no `history_base`.
- **Observed.** A fork carries `forked_from_id`. Newer forks also carry
  `forked_from_ordinal_exclusive` and a `history_base` into the source thread,
  and start at that ordinal. Older forks start at ordinal zero with a full
  copy of the history and no base.
- **Observed.** A thread can outlive what it points at: spawn parents and fork
  sources are missing for some threads. A based fork whose source is deleted
  can no longer be read.
- **Observed.** `thread/delete` on a root removes the root and its spawned
  children: their database rows, spawn edges, and history files.

## Records

- **Observed.** A visible message is an `event_msg` of type `item_completed`
  whose `item.type` is `UserMessage` or `AgentMessage`; an agent message has
  `phase` `commentary` or `final_answer`. Older rollouts were rewritten to this
  form. `event_msg.user_message` and `event_msg.agent_message` were not found
  in sampled files.
- **Observed.** Some `function_call_output` records name no `call_id`.
- **Observed.** A function call can stay open across the next `task_started`;
  its output then lands inside the new turn.

## Derived state

- **Observed.** `state_5.sqlite` holds one row per thread, spawn edges,
  user-set names, sections, and worktree and pull-request links.
  `thread_history_1.sqlite` holds a projection of turns and items.
- **Observed.** `state_5.sqlite` also holds the app-server's projects and
  project roots, sidebar sections, read receipts, and remote-control
  enrollment. Whether the desktop app restores projects after the database is
  rebuilt is not observed.
- **Observed.** With the databases absent, listing threads rebuilds one row per
  history file set, including subagents and compressed files, the archived
  flag from the directory, spawn edges, and a title from the first user
  message. Recency and archive time come from the file's modification time.
- **Observed.** A rebuild compared with the database it replaces, for the
  same history files: user-set names, sections, projects, project roots, read
  state, remote-control enrollment, and worktree and pull-request links are
  gone; archive flags follow the directory, so threads archived in the
  database while their file stayed in `sessions/` come back unarchived; model,
  approval, sandbox, and git columns are derived again; and for about a
  quarter of threads the first user message, title, and preview come back
  empty. The default thread list omits a thread whose preview is empty.
- **Observed.** The default `thread/list` omits threads whose `source` is
  `mcp`; generated sessions once carried that origin and were not listed.
- **Observed.** After a swap with a carried database, listing threads makes
  Codex derive the metadata columns again for threads whose history file
  changed path: origin, archive time, title, first message, and agent fields.
  Rows of unchanged files keep every column. Names, sections, projects, and
  the archived flag were unchanged in a full rehearsal on a clone of a real
  home.
- **Observed.** `sqlite3 -readonly` cannot open a WAL database whose `-shm`
  file is absent (error 14).
- **Observed.** The desktop app keeps its own thread catalog in
  `sqlite/codex.db` (`local_thread_catalog`, keyed by host and thread id).
  It syncs threads that change and did not drop threads that disappeared from
  the app-server: after a swap it still listed every removed split source.
- **Observed.** `goals_1.sqlite` keeps one goal per thread id;
  `queue_1.sqlite` keeps per-thread queue revisions. Both keep rows for
  threads that no longer exist.
- **Observed.** `state_5.sqlite` records the parent of an attached thread in
  `attached_thread_parent_id`; the thread's history names it as its fork
  source.
- **Observed.** The desktop app keeps its own project assignment per thread
  id under `thread-project-assignments` in `.codex-global-state.sqlite`.
- **Observed.** The rebuild does not restore user-set names, sections, or
  worktree and pull-request links. `session_index.jsonl` beside the files does
  not bring names back and disagrees with the database for some threads.
- **Observed.** `thread/name/set` names an active thread, including a
  compressed or spawned one, and leaves its history file unchanged. It fails
  on an archived thread. Unarchive, name, archive keeps the name; it sets the
  update and archive times to now and leaves the recency time unchanged.
- **Observed.** `thread/name/set` through a separate app-server on the home
  while the desktop app runs: the sidebar shows the new name at once. The
  desktop's own catalog keeps the old display title.
- **Observed.** `thread/list` with `useStateDbOnly` lists from a state
  database copied into an otherwise empty home. It returns fewer threads than
  the database holds rows, so a few names are out of its reach.
- **Observed.** `thread/resume` with `cwd` on a `notLoaded` root thread
  appends a `thread_settings_applied` record carrying the new working
  directory, updates the row, and keeps it after a restart. The Git branch is
  not changed; `thread/metadata/update` with `gitInfo` changes it.
  `thread/settings/update` refuses a thread that is not loaded. The resume
  rewrote a compressed history file as plain JSONL.
- **Observed.** Each `worktree` attachment payload carries `root` (the
  worktree), `sourceCwd` (the checkout it came from), and `workspaceRoot`.
- **Observed.** Turns are projected when a thread is loaded; a thread that was
  never resumed lists no turns. An archived thread refuses to resume.

## Processes

- **Observed.** The Codex desktop app can run as helpers inside the ChatGPT
  app (`ChatGPT.app/Contents/Frameworks/Codex Framework.framework/.../Codex`),
  not as `Codex.app`. A check for a running Codex must match those helpers
  and the ChatGPT app.

## Beside the sessions

- **Observed.** `attachments/<attachment-id>/` holds pasted text. The id is
  not a thread id; rollouts name the file by absolute path.
- **Observed.** Tool output and subagent transcripts are inside rollouts.
  There is no per-thread directory.
- **Observed.** Many threads record a working directory under
  `worktrees/` that no longer exists.
