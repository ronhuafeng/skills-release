# session-management

[SKILL.md](SKILL.md) and the command documents own runtime behavior. The
[orchestration README](orchestration-go/README.md) owns executable mechanics.
This file records only the choices that code cannot show: what was left out
and why.

## Key decisions

- **Six jobs.** `rehome`, `rollout`, `rename`, `delete`, `journal`, and
  `split`. `learn` and `doctor` are removed, with the SQLite inventory and the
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
  `event_msg.user_message` and `event_msg.agent_message`, as Codex's
  `ThreadHistoryBuilder` does, and does not merge `response_item.message`.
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
- **Rehome is a Skill-owned workflow, not one executable transaction.** The
  running source Codex App owns the archive mutation. A second local
  app-server is not the state authority, because a live task can have an
  active writer. The executable exposes only `rehome establish` and read-only
  `rehome verify-archive`.
