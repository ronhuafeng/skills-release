# session-management

[SKILL.md](SKILL.md) and the command documents own runtime behavior. The
[orchestration README](orchestration-go/README.md) owns executable mechanics.
This file records only the choices that code cannot show: what was left out
and why.

## Key decisions

- **Nine jobs.** `rehome`, `rebind`, `rollout`, `rename`, `mark`,
  `delete`, `journal`, `split`, and `store`. `learn` and `doctor` are removed, with the SQLite inventory and the
  `sqlite-go` module. No retained workflow consumed the inventory or owns
  storage repair. Keep no hidden command, alias, or fallback; a rare storage
  investigation is a one-off read-only diagnosis.
- **Go only.** The Codex Rust rollout crates are coupled to the whole Codex
  workspace, so depending on them would add a second toolchain. The installed
  CLI's generated `RolloutLine.json` and the upstream Rust definitions are
  development-time references. They are not committed and do not validate at
  runtime.
- **No mirror of the rollout type tree.** The reader keeps every raw line and
  decodes a small common envelope. Each consumer owns a narrow view of the
  fields it uses, so schema drift stays observable without coupling every
  command to every field.
- **One decoder for this Skill.** `jsonl-go` reads syntax only. `rollout-go`
  owns Codex rollout semantics. Commands here do not decode rollout maps
  locally.
- **Visible messages come from event records.** The projection uses
  `event_msg.item_completed` user and agent message items, and the earlier
  `event_msg.user_message` and `event_msg.agent_message`, and does not merge
  `response_item.message`.
  Evidence identity is session ID plus source line; repeated text is not
  deduplicated. Only an explicit `final_answer` phase is final.
- **One streaming partition path.** Rejected alternatives:
  - offsets on inspection only: planning and execution stay eager, and
    caller-authored offsets can mix revisions;
  - eager and streaming paths together: duplicate authority and validation;
  - a persisted scan service or index: lifecycle and stale-state ownership
    with no change in result;
  - automatic objective classification: executable code does not own user
    intent;
  - the complete timeline in the plan: repeats reviewed evidence and defeats
    bounded exchange.
- **`store inventory` is not the removed inventory.** It reads history files,
  never SQLite, and exists because `store stage` and family planning consume
  it. It repairs nothing.
- **Materialize instead of teaching every command the store.** Partition and
  split bind a byte prefix of one plain file. Stored history is compressed,
  segmented, and based on byte prefixes of other files, so `store materialize`
  writes one plain self-contained rollout and the byte-bound commands stay
  unchanged. Rejected: random access into compressed files, and following a
  history base inside every scan.
- **Reorganize by staging a whole tree, not by installing threads one at a
  time.** A split source has spawn children and forks that name it; replacing
  it means rewriting them in the same step, and threads keep their ids only
  when the old tree is replaced as a whole. `split install` remains the path
  for adding parts to a live home.
- **Carry the state database instead of letting Codex rebuild it.** A rebuild
  from the history files was observed to drop names, sections, projects,
  links, read state, and archive flags, and to blank the preview of threads
  whose first message it cannot find, which hides them from the list. No
  app-server call preserves a project id, and the desktop app keys its own
  project assignments by thread id. So `store carry` edits copies of the
  databases with `sqlite3` while Codex is quit: only rows of split sources,
  generated parts, and rewritten threads change, and a fresh read of the copy
  proves the result before `store swap` installs it. This is the Skill's only
  SQLite write.
- **Swap keeps a receipt; names do not.** The swap crosses a quit of Codex
  and cannot be redone safely, so its receipt is the authority after an
  interruption. Setting a name again is harmless, so `names apply` keeps none.
- **Stage and its check are separate code.** The check reads only the source
  home and the staged tree and shares no decision with the builder.
- **Attachments stay in place.** Rollouts name them by absolute path;
  copying them would create a second copy that nothing references.
- **A mark is a name prefix.** The sidebar shows only the name, and search
  matches it; sections hold one session in one place and projects mean a
  repository, so neither can carry a kind. The vocabulary is fixed so that
  filtering by kind means something. `store digest` exists because a kind
  judged from the first message alone is often wrong.
- **Rebind is not rehome.** Rehome transports a rollout to another host and
  archives the source. Moving a thread between directories on one machine
  needs neither: the native resume override persists the new working
  directory in the thread's own history. Codex replaced worktree handoff with
  nothing that moves a thread back, so this fills that gap without editing
  files or the database.
- **Rehome is a Skill-owned workflow, not one executable transaction.** The
  running source Codex App owns the archive mutation. A second local
  app-server is not the state authority, because a live task can have an
  active writer. The executable exposes only `rehome establish` and read-only
  `rehome verify-archive`.
