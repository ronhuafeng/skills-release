# claude-session-management orchestration

This package owns the stable `claude-sessions` command used by the
`claude-session-management` Agent Contract. Every subcommand returns one JSON
object. `build` writes only under the staging root it is given. `install`
creates the files of one staging root in the live store and replaces nothing.
`sweep` removes transcript files of sources the app has already deleted.

The command owns only deterministic transcript mechanics:

- joining a rewind chain into one timeline;
- separating a session's own records from those its ancestors hold;
- grouping sessions into lineage families and reporting persisted eligibility
  facts;
- naming the turns where a cut is legal;
- freezing a source revision and projecting it through bounded windows;
- validating a plan's receipt, anchors, order, and titles;
- generating one family's rebuilt sessions, carry summaries, lineage edges,
  side files with repointed references, and manifest into a staging root,
  published with one rename;
- verifying a staging root against its manifest and its frozen sources;
- installing a verified staging root with create-only writes and a receipt,
  and reading the installed files back;
- reporting the state of a rebuilt family's sources and removing, for those
  the app deleted and nothing else uses, the transcript files and the side
  files a rebuilt session now holds.

It does not decide where an objective begins, what a part is called, what a
carry summary says, or whether a family should be processed.

## Command

Runtime callers use the stable Skill-owned entrypoint:

```bash
"<skill-directory>/.tools/claude-sessions" inventory --project /absolute/project
"<skill-directory>/.tools/claude-sessions" inspect <session-id-or-prefix>
"<skill-directory>/.tools/claude-sessions" inspect --continue <continuation>
"<skill-directory>/.tools/claude-sessions" plan < request.json
"<skill-directory>/.tools/claude-sessions" build --out /absolute/staging < family.json
"<skill-directory>/.tools/claude-sessions" verify /absolute/staging
"<skill-directory>/.tools/claude-sessions" install /absolute/staging
"<skill-directory>/.tools/claude-sessions" readback /absolute/staging
"<skill-directory>/.tools/claude-sessions" sources /absolute/staging
"<skill-directory>/.tools/claude-sessions" sweep /absolute/staging
```

The default store is `$CLAUDE_CONFIG_DIR/projects` (or `~/.claude/projects`)
and the single account and organization folder under the Claude app's
`claude-code-sessions`. Pass both `--projects-dir` and `--app-sessions-dir`
before the subcommand to read another store.

Exit `0` returns the result. Exit `2` returns `status: "invalid"` for a
malformed request. Exit `3` returns `status: "blocked"` when the persisted
evidence cannot support the request.

A source revision is the byte high-water mark of every file in a rewind chain
plus a digest of the bytes just before it. Appends after that mark are
ignored. A truncated file or a change inside the revision blocks every
continuation and plan bound to it.

## Validation

```bash
uv run --locked pytest
```

Any Python 3.11 or later that uv finds will do; the package pins none.

The tests build synthetic transcripts. They read no real session.

## Verified facts

Observed on macOS with Claude Code 2.1.330, November 2026:

- A transcript that opens with a `compact_boundary` system record followed by
  a user record marked `isCompactSummary` is resumed by the CLI with that
  summary in context. `build` writes only the fields shown in `rebuild.py`.
- A `derived-from` record naming the parent with `via: "fork"` is accepted by
  the CLI and the desktop app.

- The running desktop app does not read a session record created beside it,
  whether or not the record is marked archived. Its session tools do not
  report a fork's parent.

Observed for one family of nine sessions with 525 side files: a subagent's
metadata names the tool call that launched it, and that call located 126 of
135 subagent files in a part; 312 saved tool results were named by no record.

Observed on macOS with the Claude desktop app 7.37095.0, November 2026, for
one family of two rebuilt sessions:

- After the app was quit and reopened, it listed both installed sessions with
  their exact titles, working directory, and the creation and activity times
  from the session records, and left both record files byte-for-byte unchanged,
  including `forkedFromSessionId`.
- A session record holding only the fields `build` writes is enough for that.
- Deleting such a session through the app removed its session record and left
  a `deleted_<session>` marker in the same folder. The transcript file stayed.
- The sidebar showed a session installed with `forkedFromSessionId` nested
  under its parent.
- For one installed session used as a source: `sources` reported `present`,
  then `archived` after the app archived it, then `deleted` and sweepable after
  the app deleted it; `sweep` removed its transcript file and a second `sweep`
  removed nothing.
