# codex/rollout-go

The sole Go package that owns Codex rollout semantics.

## Ordered scan

`Scan` visits each non-empty Raw Rollout Line in source order, reading a
`.jsonl.zst` file through decompression. `ScanRange`
resumes at an exact byte and physical-line cursor through a fixed byte boundary
and exposes the current record cursor for bounded deferral. The package owns
file open, decode, source location, and close. It never retains the complete
rollout.

Each `Record` keeps the original JSON bytes, source line, optional common
`Envelope`, and line-local structural error. Unknown fields and variants remain
available in the raw record.

## Projections

Path-level functions scan incrementally and retain only their result or current
validation state:

- `SessionMeta` decodes the initial upstream `session_meta` payload;
- `ExecutionSettings` projects the latest model and provider authorities;
- `VisibleMessages` and `GoalUpdates` select persisted facts;
- `InspectCoverage` counts variants and field shapes;
- `ThreadID` and `ValidateThreadIdentity` verify persisted identity;
- `RebindResumeAndIndexedCWD` reads one file snapshot and produces the complete
  transport body required by rehome;
- `RebindResumeAndIndexedCWDBytes` applies the same projection to caller-bound
  bytes when a manifest or another authority must prove the exact input.

`Record.Content`, `Record.TurnRecord`, and `Record.ToolRecord` provide narrow
incremental facts. `TurnRecord` preserves the upstream optional Turn id on
`turn_aborted`. Command-owned state decides projected lifecycle completion,
unresolved call boundaries, and legal cuts. `Record.ProjectGeneratedSession`
projects one source record into a standalone generated split rollout.

`Record.Content` and `Record.TurnRecord` read a visible message from an
`item_completed` event as well as from the earlier `user_message` and
`agent_message` events. A tool output that names no call is not a tool record.

`Record.Content` is the model-facing semantic projection. It excludes reasoning
records and every tool payload. `Record.ToolRecord` exposes only call type and
identity for private lifecycle validation; it does not expose arguments,
outputs, or reasoning content.

`ResolveSessionFile` accepts native
`rollout-<timestamp>-<uuid>.jsonl` filenames, searches active sessions first,
and optionally searches archived sessions second. It does not find compressed
or segmented history.

## Stored history

`ListHistoryFiles` returns every stored history file of a home, including
`.jsonl.zst` files and later `<thread>_<segment>` segments.
`OpenHistoryFile` returns uncompressed bytes, `HistoryFileMeta` decodes a
file's first record, and `SessionMetaLine.Base` its history base.
`HeadHistoryFile` selects the file that carries a thread's current history.
`Materialize` writes that history as one plain self-contained rollout: a
byte-for-byte copy when the thread is one file with no base, otherwise the
flattened chain with the head's `session_meta` first, every other
`session_meta` dropped, and dense ordinals. `ResolveThreadHistory` returns
the one stored file of a thread that has no segments and no base, compressed
or not, and `ReadHistoryContent` its uncompressed bytes.

## Selection

`Select` streams matching raw records to its caller. With no filters it passes
through every non-empty line, including malformed evidence. With filters it
first validates the complete source and emits nothing on structural failure;
its second scan applies recursive partial-object matching.

The package performs no file mutation, semantic aliases, command-specific
rendering, fallback, or persistent scan state.

## Validation

```bash
GOWORK=off go test ./... -count=1
```
