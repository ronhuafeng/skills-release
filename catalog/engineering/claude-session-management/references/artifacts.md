# What the commands produce

The shape of every artifact a command hands to the next. Write whatever script
produces them; the shapes and the rules here are the contract. Field names are
exact.

## Source revision

Freezes what one session's evidence is. Later appends are outside it.

```json
{ "session": "local_<id>",
  "files": [ { "id": "<cli-session-id>", "bytes": 12345, "tail_sha256": "<hex>" } ] }
```

`files` is the rewind chain in order. `bytes` is the file size when frozen.
`tail_sha256` covers the last 65536 bytes before that mark, or the whole prefix
when shorter. Read only the first `bytes` of each file from then on. The
revision is broken when a file is missing, shorter than `bytes`, or its tail
digest differs.

## Receipt

Proves a whole source revision was walked.

```json
{ "source": { "…": "source revision" }, "turns": 93, "tail_open": false }
```

## Partition plan

```json
{ "receipt": { "…": "receipt" },
  "parts": [ { "title": "…", "anchor": "<uuid of a legal anchor>" },
             { "title": "…", "anchor": "<uuid of a legal anchor>", "carry": "…" } ] }
```

Parts are in order and are named `P001`, `P002`, … by position. A part covers
the turns from its anchor up to the next part's anchor. `title` is one line.
`carry` is text or absent.

## Staging root

```text
<staging>/manifest.json
<staging>/projects/<project-dir>/<new-cli-session-id>.jsonl
<staging>/projects/<project-dir>/<new-cli-session-id>/<kind>/<side-file>
<staging>/file-history/<new-cli-session-id>/<backup-name>
<staging>/app-sessions/local_<new-id>.json
<staging>/install-receipt.json        after install
<staging>/readback-receipt.json       after readback
<staging>/sweep-receipt.json          after each sweep
```

Build it under a temporary name beside the final path and publish it with one
rename. It never lives inside `<config>`, `<app-data>`, or a repository.

## Rebuilt transcript

A new `cli-session-id` is a random UUID. A new `sessionId` is `local_` followed
by a random UUID.

For one part, in this order:

1. When the session has a parent: a `derived-from` record naming the parent's
   new `cli-session-id`.

   ```json
   {"type":"derived-from","v":1,"sessionId":"<new-cli-session-id>",
    "sessions":[{"type":"claude_code_session","id":"<parent new-cli-session-id>","via":"fork"}]}
   ```
2. When the part has a `carry`: the two records of the compaction form.

   ```json
   {"type":"system","subtype":"compact_boundary","content":"Conversation compacted","level":"info",
    "isSidechain":false,"parentUuid":null,"logicalParentUuid":null,
    "compactMetadata":{"trigger":"manual","preTokens":0},
    "uuid":"<new>","timestamp":"<earliest timestamp in the part>","sessionId":"<new-cli-session-id>"}
   {"type":"user","isSidechain":false,"parentUuid":"<boundary uuid>","isCompactSummary":true,
    "message":{"role":"user","content":"<summary text>"},
    "uuid":"<new>","timestamp":"<same>","sessionId":"<new-cli-session-id>"}
   ```

   Copy `userType`, `entrypoint`, `cwd`, `version`, `gitBranch`, and `slug`
   from the part's first chain record onto both, where it has them. The
   summary text is exactly:

   ```text
   This session was rebuilt from part of a longer session. The summary below was written when it was rebuilt and covers what came before it.

   <carry>

   Earlier sessions from the same rebuild:
   - <title> (<sessionId>)
   ```

   The list holds the earlier parts of the same source in order, or, for a
   session's first part, its parent. `<sessionId>` is the rebuilt `local_` id.
   Leave the heading and list out when there is nothing to list.
3. The part's own records in their original order. Each keeps every value it
   had; its JSON may be written afresh. Change only this:
   - drop request-log records and any `derived-from` record of the source;
   - set a top-level `sessionId` or `session_id`, where present, to the new
     `cli-session-id`;
   - set the first chain record's `parentUuid` to the summary's `uuid`, or
     `null` without a carry;
   - set any other `parentUuid` that names a record outside the part to
     `null`;
   - repoint a reference to a carried side file at the session that now holds
     it: in the text `/<cli-session-id>/<kind>/<name>`, replace the source
     `cli-session-id` only when `<name>` is a carried file of that source,
     matching the longest name first. Leave every other occurrence of a
     source id alone.
4. The part's title, twice:

   ```json
   {"type":"custom-title","customTitle":"<title>","sessionId":"<new-cli-session-id>"}
   {"type":"agent-name","agentName":"<title>","sessionId":"<new-cli-session-id>"}
   ```

A copied subagent transcript gets the same two changes: its records'
`sessionId` becomes the receiving session's, and references to carried side
files are repointed. Every other side file is copied byte for byte.

The first part starts at the session's first own record. Every later part
starts at its anchor moved back by the enqueue rule of
[store.md](store.md). A part ends where the next one starts.

## Rebuilt session record

Exactly these fields:

```json
{ "sessionId": "local_<new-id>", "cliSessionId": "<new-cli-session-id>",
  "cwd": "…", "originCwd": "…", "model": "…", "effort": "…",
  "title": "…", "titleSource": "user",
  "createdAt": 0, "lastActivityAt": 0, "completedTurns": 0,
  "isArchived": false, "permissionMode": "default",
  "interruptedAwaitingPerson": null, "steeredByRemoteClient": false,
  "sessionPermissionUpdates": [], "alwaysAllowedReasons": [],
  "lastAssistantUuid": "…", "lastAssistantCliSessionId": "<new-cli-session-id>",
  "forkedFromSessionId": "local_<parent-id>" }
```

Write no other field. `cwd`, `originCwd`, `model`, `effort` come from the
source record; omit one the source lacks. `createdAt` and `lastActivityAt` are
the earliest and latest timestamp in the part in epoch milliseconds.
`completedTurns` is the number of turns in the part. `lastAssistantUuid` is the
part's last assistant record that is not sidechain. Omit
`forkedFromSessionId` for a root and the two `lastAssistant…` fields for a part
with no such record. `permissionMode` is always `default`.

## Rebuild manifest

```json
{ "family": "local_<id>",
  "sources": [ { "session": "local_<id>", "title": "…", "source": { "…": "source revision" },
                 "permission_mode": "…", "parts": ["local_<new-id>"] } ],
  "dropped_members": [ { "session": "local_<id>", "title": "…", "reason": "…",
                         "source": { "…": "source revision" } } ],
  "kept": [ { "session": "local_<id>", "title": "…", "source": { "…": "source revision" } } ],
  "sessions": [ { "session": "local_<new-id>", "cli_session": "<new-cli-session-id>", "title": "…",
                  "parent": "local_<new-id> or null", "from": { "session": "local_<id>", "part": "P001" },
                  "generated_uuids": [],
                  "transcript": "projects/…", "transcript_sha256": "<hex>",
                  "session_record": "app-sessions/…", "session_record_sha256": "<hex>",
                  "attachments": [ { "kind": "subagents", "name": "…", "from": "<source cli-session-id>",
                                     "referenced": true, "path": "projects/…", "sha256": "<hex>",
                                     "source_sha256": "<hex>", "bytes": 0 } ],
                  "checkpoints": [ { "name": "<backup-name>", "from": "<source cli-session-id>",
                                     "path": "file-history/…", "sha256": "<hex>" } ] } ] }
```

`checkpoints` are the backups named by the snapshot records in the rebuilt
transcript, each copied unchanged from the file-history directory of the
source transcript file that held the record. `checkpoints_missing` on a
session counts the names held nowhere; leave it out when zero.

`family` is the family's name. `kept` lists the members left as they are; a
rebuilt session's `parent` may name one, and its `derived-from` record then
names that member's `cliSessionId`. `permission_mode` is the mode the source used. `generated_uuids` are the
boundary and summary of a part with a carry, else empty. For an attachment,
`name` is the path below `<kind>/`, `sha256` and `bytes` describe the staged
copy, and `source_sha256` the source file; they differ for a subagent
transcript, whose `sessionId` was rewritten.
Paths are relative to the staging root.

## Receipts

`install-receipt.json`, written before the first file and again after each
file:

```json
{ "status": "started | partial | installed", "family": "local_<id>",
  "created": ["<absolute path>"], "error": "only when partial" }
```

`readback-receipt.json` is written when the readback checks hold and says only
that they did. `sweep-receipt.json` is a list; each sweep appends what it
removed and what it kept with the reason.

The rehome receipt, `receipt.json` in a scratch directory of its own, one per
family, written before the first copy and again after each file:

```json
{ "status": "started | partial | copied | repointed | moved",
  "family": "local_<id>",
  "copied": [ { "source": "<absolute path>", "source_sha256": "...",
                "created": "<absolute path>", "owner": "local_<id>",
                "holder": "local_<id>", "kind": "subagents", "name": "...",
                "why": "launched in its records", "already_there": "same" } ],
  "scope": ["<cli-session-id>"],
  "rewritten": [ { "path": "<absolute path>", "references": 3,
                   "sha256_before": "...", "sha256_after": "..." } ],
  "error": "only when partial" }
```

`already_there` is present only when the owner's place already held the file:
`same` content, a `longer` subagent transcript that begins with this one, or
a copy whose side-file references were already `repointed`. `holder` is
`null` for a file found in a side directory without a transcript. `scope` is every transcript file id of the family, rewind chains
included. `rewritten` lists the transcripts whose references were repointed.

The checkpoint receipt lists what was restored:

```json
{ "created": [ { "source": "<absolute path>", "created": "<absolute path>", "sha256": "..." } ] }
```

The relocate receipt, written before the first file and after each transcript:

```json
{ "status": "started | partial | moved", "destination": "<project>/.claude",
  "moved": [ { "source": "<absolute path>", "created": "<absolute path>", "sha256": "..." } ],
  "error": "only when partial" }
```

## Stage of a staging root

| Stage | Evidence | Next |
|---|---|---|
| `built` | no install receipt | install, or discard |
| `install interrupted` | install receipt not `installed` | report the files it lists; never install again |
| `installed` | install receipt `installed`, no readback receipt | user restarts Claude, then read back |
| `read back` | readback receipt | retire the sources, or discard and keep them |
| `retired` | every source is archived, or deleted with no transcript file left | discard |
