# What Claude Code persists

Facts about the live store that every command relies on, observed on macOS
with Claude Code 2.1.330 and the Claude desktop app 7.37095.0 in November 2026.
Stop when the store no longer matches one of them.

## Where things live

| Thing | Path |
|---|---|
| Transcript | `<config>/projects/<project-dir>/<cli-session-id>.jsonl` |
| Side directory | `<config>/projects/<project-dir>/<cli-session-id>/` |
| App session record | `<app-data>/claude-code-sessions/<account>/<organization>/local_<id>.json` |
| App deletion marker | same folder, `deleted_<id>` (the id without `local_`) |
| File checkpoints | `<config>/file-history/<cli-session-id>/<backup-name>` |
| Live process | `<config>/sessions/<pid>.json` |

`<project-dir>` is the session's working directory with every character that
is not an ASCII letter or digit replaced by `-`. When a `cli-session-id` has a
transcript in more than one project directory, use the one named after the
record's `cwd`; when none is, the session is not eligible.

A transcript that no app session record names is not an orphan. Sessions
started from a terminal or through the SDK have no record, and they may be
the only copy of someone's work. No command of this Skill removes one, and
only `relocate` moves one, on an explicit request. A side directory, file-history directory, or `session-env` directory
whose transcript is gone is a different thing: nothing can open it, though a
family's records may still refer to files in it.

`<config>` is `$CLAUDE_CONFIG_DIR`, else `~/.claude`. `<app-data>` is
`~/Library/Application Support/Claude` on macOS. Stop when there is not exactly
one account and organization folder, unless the user names one.

## App session record

One JSON object. Fields this Skill reads:

| Field | Meaning |
|---|---|
| `sessionId` | `local_<id>`; the session's identity in the app |
| `cliSessionId` | names the current transcript file |
| `priorCliSessionIds` | earlier transcript files of the same session, oldest first |
| `forkedFromSessionId` | parent `sessionId` of a fork; the sidebar nests by it |
| `spawnedFrom.sessionId` | parent `sessionId` of a session another one started |
| `cwd`, `originCwd` | working directory; `originCwd` is the project it belongs to |
| `createdAt`, `lastActivityAt` | epoch milliseconds |
| `title`, `titleSource` | `titleSource: "user"` marks a title the app must not replace |
| `isArchived`, `isStarred` | archived; pinned |
| `permissionMode` | `default`, `acceptEdits`, `plan`, `auto`, `bypassPermissions` |
| `worktreePath` | set while the session holds a worktree |
| `prs[].state` | `OPEN`, `MERGED`, or `CLOSED` |
| `model`, `effort` | carried to a rebuilt session |

A record without `sessionId` and `cliSessionId` is not a session; ignore it.

The session running this Skill is the one whose `cliSessionId` equals the
`CLAUDE_CODE_SESSION_ID` environment variable.

## Transcript

One JSON object per line, in the order written.

- A **chain record** has `uuid` and `parentUuid`. Every other record is a
  **sidecar record** and belongs with the chain records around it.
- `isSidechain: true` marks a chain record of a subagent inside the main file.
- `timestamp` is an ISO time; a copied record keeps the time it was first
  written.
- `sessionId` on a record names the file's session at the time of writing. A
  rewind rewrites it on the records it carries forward, so it never proves
  who owns a record.

Record types that matter:

| `type` | Notes |
|---|---|
| `user` | a human message, a machine message, a tool result, or a compaction summary |
| `assistant` | `message.stop_reason`; `message.content[]` blocks `text`, `tool_use` (`id`), `thinking` |
| `system` | `subtype`: `stop_hook_summary` and `turn_duration` end a turn; `compact_boundary` starts a compacted segment |
| `queue-operation` | `operation: "enqueue"` precedes the message it queued |
| `api-request`, `api-request-blob`, `api-request-shape` | request log; each refers to earlier ones in the same file |
| `pr-link` | `prNumber`, `prUrl`, `prRepository`; the app reads a session's pull requests from these |
| `custom-title`, `agent-name` | the session title as the CLI knows it |
| `derived-from` | `sessions: [{type: "claude_code_session", id, via}]`; where a session came from |
| `attachment` | a chain record holding context the harness attached; no effect on turns |

Other sidecar types exist (`data-flow-records`, `file-history-snapshot`,
`last-prompt`, `mode`, `tools-used`, `cost-state`, and more). A type not
listed here has no effect on structure and is carried unchanged.

The text of a `user` record is its string content, or its `text` blocks
joined, with every `<system-reminder>…</system-reminder>` removed and the
result trimmed. A `user` record is the first of these that applies, in this
order:

- a **tool result** when `toolUseResult` is present or a content block has
  `type: "tool_result"` (`tool_use_id` names the call);
- a **compaction summary** when `isCompactSummary` is true;
- ignorable when `isMeta` is true;
- an **interruption** when its text starts with `[Request interrupted`;
- a **human message** when `origin.kind`, else `turnOrigin`, is `"human"`. A
  human message may hold no text at all, for example only an image; it still
  opens a turn. Records written before those marks existed have both absent or
  `null`; only then, treat non-empty text that does not start with `<` or
  `Caveat:` as human;
- otherwise a **machine message**: every other origin, such as a task
  notification, a continuation, a peer, or a schedule.

## Derived structure

These rules have one correct result. Apply them exactly.

**Rewind chain.** The files of a session are `priorCliSessionIds` in order,
then `cliSessionId`. Each later file repeats the chain records of its
predecessor from the last compaction up to the rewind point, then continues. A
rewind to the first message repeats nothing.

**Joined timeline.** For each file but the last, keep its records up to the
first chain record whose `uuid` also appears in the next file, and move that
cut back over any sidecar records directly before it. A file that shares no
`uuid` with the next is kept whole. Then append the last file whole. Chain records of a file that are
in no kept part were abandoned at a rewind.

Observed on app rewinds, where the joined timeline equals the conversation the
app shows:

- Two rewinds in a row, no compaction. Each later file repeats its
  predecessor's chain records from the first one up to the rewind point, with
  the same `uuid`s and its own `sessionId`. It repeats no sidecar record except
  the predecessor's `file-history-snapshot` records. Nothing of an earlier file
  is kept.
- A rewind to a message after a compaction. The later file starts at the
  predecessor's last `compact_boundary` record. The predecessor's records
  before the compaction are kept.
- A later file holds a `derived-from` record naming each earlier file of the
  chain with `via: "fork"`. This record alone does not tell a rewind from a
  fork; `priorCliSessionIds` does. A compaction adds one naming the file itself
  with `via: "compact"`.

Observed, and the joined timeline is wrong for it: a rewind to the first
message of a session. The later file shares no `uuid` with the earlier files,
carries none of their snapshot records, and names them with `via: "clear"`.
The rule keeps the earlier files whole, though the rewind abandoned all of
them. Nothing observed in the transcript tells this from a cleared
conversation, so when the last file of a chain shares no `uuid` with the one
before it, report that the earlier files may be abandoned and ask.

Unknown: a rewind to a message before a compaction that is not the first
message, and what a cleared conversation writes.

**Inherited prefix.** A chain record is inherited when its `uuid` appears in
the joined timeline of an ancestor (the parent, its parent, and so on).

Observed on a CLI fork (`--resume <id> --fork-session`): the fork's file
repeats the parent's chain records with their `uuid`s and its own `sessionId`,
holds nothing the parent wrote after the fork, and has no `derived-from`
record.

**Enqueue rule.** A position that starts at a human message moves back to the
nearest `enqueue` record among the five records before it in the sequence
being cut, stopping at the first chain record met. Other sidecar records may
sit between the two.

**Own records.** Start at the first chain record of the joined timeline that
is not inherited, moved back by the enqueue rule. From there keep everything
except inherited chain records. Sidecar records before that start are neither
inherited nor own and are left behind. A session with no ancestor owns its
whole joined timeline.

**Turns and legal anchors.** Walk the own chain records that are not sidechain,
keeping two facts: whether a turn is active, and the set of tool calls without
a result.

| Record | Effect |
|---|---|
| `system` with a turn-ending subtype or `compact_boundary` | not active; clear the open calls |
| `assistant` | add its `tool_use` ids; not active only when `stop_reason` is `end_turn` and it made no call, else active; its text belongs to the current turn |
| tool result | remove the calls it answers; active |
| interruption | not active; clear the open calls |
| human message | opens a turn. It is a **legal anchor** when it is the first turn, or no turn is active and no call is open. Then active |
| machine message, compaction summary, ignorable record | no effect |
| any other chain record | no effect |

The **tail is open** when the walk ends active or with an open call.

**Lineage family.** Sessions connected through `forkedFromSessionId` and
`spawnedFrom.sessionId`. A session with both is a fork. A family is named by
the `sessionId` of its earliest-created member.

## Side directory

| Path under the side directory | Linked to the transcript by |
|---|---|
| `subagents/agent-<agent>.jsonl`, `.meta.json`, `.prefix.json` | `toolUseId` in the `.meta.json` is the `tool_use` id that launched it; else the `agentId` value in a record |
| `tool-results/<name>` | its absolute path, or at least `/tool-results/<name>`, in a record |
| `workflows/<name>` | its name in a record |

A **side file** is any file under `subagents/`, `tool-results/`, or
`workflows/`, at any depth; its `name` is its path below that directory.
`custom-title.json` in the side directory holds the session's title; it is
derived and is not a side file.

A record refers to a side file by the literal text
`/<cli-session-id>/<kind>/<name>`, or at least `/<kind>/<name>`. The name may
be followed directly by punctuation, so look for each known name, longest
first, rather than splitting the text into paths. A subagent transcript refers
to side files the same way, and a subagent may launch another: then the
launching `tool_use` is in the launcher's transcript. Records in a subagent
transcript carry the owning `sessionId`.

Observed: two members of a family may hold the same side file. A fork's side
directory can hold a subagent transcript its parent also holds, and the
parent's copy may have gone on after the fork's was taken.

## Other state kept by session id

| State | What it holds | On rebuild |
|---|---|---|
| File checkpoints | The copies of edited files that rewinding code restores. A `file-history-snapshot` record names each as `backupFileName` under `snapshot.trackedFileBackups`. | Carried: see below |
| `<config>/session-env/<cli-session-id>/` | Observed empty | Not carried |
| `<config>/history.jsonl` | The user's prompt history, each line with a `sessionId` | Left as it is; it does not belong to one session's content |
| Live process | `sessionId`, `pid`, `status` (`idle` or `busy`), `cwd` of a running CLI process | Never written |

A backup name is unique only under one id: two sessions can hold different
content under the same name. So a backup is taken only from the directory of
the transcript file whose snapshot record names it, never found by name
elsewhere. A snapshot record may name a backup that is held nowhere; report
the count and go on. Observed: a backup file's modification time equals the
`backupTime` of the record that names it, within seconds, which tells the
right file from a namesake.

A session has a **live process** when a file in `<config>/sessions/` names its
transcript file id and that `pid` is alive. The app keeps one for a session
that is merely open, with `status: "idle"`, while its session tools report the
session as not running. Treat a live process as open on screen.

Unknown: whether a fork can restore a checkpoint its parent took.

## How the app and the CLI behave

- The running app does not read a session record created beside it, archived
  or not. After a full quit and reopen it lists the session with the record's
  title, working directory, and times, and leaves the record file unchanged.
- A session record with only the fields in [artifacts.md](artifacts.md) is
  enough for that, and the sidebar nests it under `forkedFromSessionId`. The
  parent may be a session the app created itself. Siblings are shown most
  recently active first, not in creation order.
- The app's session tools report whether a session exists, its title, working
  directory, archived state, and whether it is running. They do not report a
  fork's parent.
- Deleting a session through the app removes its session record and leaves the
  deletion marker and the transcript file. Observed for an archived session
  whose transcript this Skill had written; the app's tool reports the
  transcript as removed all the same.
- A `derived-from` record with `via: "fork"` is accepted by the CLI and the
  app. A transcript may hold several, with `via` values such as `fork`,
  `resume`, `launch`, `clear`, and `compact`.
- The request log is not needed to resume a transcript.
- The CLI resumes a transcript that opens with a `compact_boundary` record and
  a compaction summary, in the shape [artifacts.md](artifacts.md) gives, with
  the summary in context. The app does the same when such a session is
  continued: the first request it logs lists the summary as the first message.
  A model asked what came before may still answer from the live system rather
  than from the summary, so read the request log, not the answer, to confirm.
- A session waiting on a background task shows a closed tail on disk. Only the
  app's session tools reveal that it is running.

Unknown: whether the app's delete removes a side directory; whether it removes
the transcript of a session it created itself.
