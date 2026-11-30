# Checks that must hold

Each command ends on the checks listed for it. A check is a comparison with
one right answer; run it as code, not by reading.

Write the check as its own script, separate from the script that produced the
thing it checks, and have it read the store and the artifacts afresh. A check
that cannot be run blocks the command. A failed check stops the command: report
the check, the session, and the two values that differ. Never weaken a check
to pass.

## Plan

- P1. The source revision still holds.
- P2. `turns` and `tail_open` in the receipt equal a fresh walk of the source.
- P3. Every part's `anchor` is a legal anchor of that walk.
- P4. The first part anchors turn 1, and each later part starts after the one
  before it.
- P5. Every title is non-empty and one line.

## Staging root

- S1. Every file the manifest lists exists and has the listed digest.
- S2. For each source, the chain `uuid`s of its parts, without
  `generated_uuids`, equal its own chain records from a fresh walk: same set,
  each exactly once.
- S3. In every rebuilt transcript, each `parentUuid` is `null` or names a
  record in the same transcript.
- S4. In every rebuilt transcript, every record that has a `sessionId` or
  `session_id` bears the transcript's own.
- S5. No tool result is in a different rebuilt transcript from its call. A
  result whose call is in no rebuilt transcript passes.
- S6. When a session's `generated_uuids` is not empty, each of the two occurs
  once in its transcript: a boundary directly followed by a summary whose
  `parentUuid` is the boundary. A compaction the source went through is an own
  record and does not count.
- S7. Each session record carries the `sessionId`, `cliSessionId`,
  `forkedFromSessionId`, and `title` the manifest gives, and
  `permissionMode: "default"`.
- S8. Every `parent` is a session in the manifest or a kept member, and no
  lineage is circular.
- S9. Each source's side files, listed afresh from the side directory of
  every file in its rewind chain, are carried exactly once.
  `custom-title.json` is not a side file.
- S10. No record in a rebuilt transcript or a carried subagent transcript
  refers to a source copy of a carried side file, and every reference into a
  rebuilt session's side directory names a file the manifest holds. Find
  references by known name, longest first.
- S11. Every part that continues earlier work has `generated_uuids`: each part
  after a session's first, and the first part of a session that inherited
  records.

- S12. Each session's `checkpoints` are exactly the backup names its rebuilt
  transcript's snapshot records name, less those the source directory does
  not hold, and each staged copy has the digest of its source.

- S13. Each kept member still matches its source revision, has one
  transcript file and no inherited records, and its parent, when it has one
  in the family, is kept. No kept member is a source.

## Before install

- I1. S1 to S13 hold now.
- I2. No install receipt exists.
- I3. None of the paths to create exists, no rebuilt `cli-session-id` or
  `sessionId` is in the live store, and each target project directory exists.

## After install and restart

- R1. Each live transcript begins with the staged bytes.
- R2. Each live session record still carries the manifest's `sessionId`,
  `cliSessionId`, `forkedFromSessionId`, and `title`.
- R3. Each installed side file exists with the listed size, and each
  installed checkpoint with the listed digest.
- R4. Through the app's session tools: each rebuilt session is found, is not
  archived, and shows the exact title and working directory.

## Before removing any file of a source

All of these, for that source, checked immediately before the removal:

- W1. R1 to R3 hold now for every rebuilt session.
- W2. The source has no session record and its deletion marker exists.
- W3. Every transcript file of the source still matches its source revision
  and has not grown.
- W4. No live session record names one of its transcript files in
  `cliSessionId` or `priorCliSessionIds`.
- W5. No live session other than a source or a dropped member names the
  source as its parent. A kept member counts as live.
- W6. A side file is removed only when the manifest lists it as carried and
  its digest still equals `source_sha256`. A source's file-history directory
  is removed only when every backup in it that a rebuilt transcript names is
  installed under the rebuilt id with the same digest.

## Rehome

After the copy, before any transcript is rewritten:

- H1. Every `created` file exists inside its owner's side directory.
- H2. Every `source` still has `source_sha256`.
- H3. A created subagent transcript equals its source record for record,
  apart from `sessionId`, which is the owner's; with `already_there: longer`
  it may hold further records after them, and with `already_there: repointed`
  the two are compared with the session id in every side-file reference
  replaced by one token. Any other created file is
  byte-identical to its source.
- H4. The owner uses the file: a file of its rewind chain holds the launching
  `toolUseId` or the agent id, or names the tool result or workflow file; or
  a subagent transcript in the owner's side directory does.
- H5. In each owner's `subagents/`, every `.meta.json` has its `.jsonl`.

After the originals are removed:

- H6. `scope` equals the family's transcript file ids, taken afresh from the
  app's session records.
- H7. No `source` exists and every `created` file does.
- H8. No transcript in scope, and no subagent transcript beside one, names
  the old place of a moved file.
- H9. Each rewritten transcript has `sha256_after` and its backup has
  `sha256_before`.
- H10. Each rewritten transcript has the line count of its backup, and every
  line that differs is equal to its backup line once each transcript file id
  of the family is replaced by one token.
- H11. Each moved file exists where the records now point.

## Checkpoints

- K1. Every restored file exists and has the digest of its source, which is
  still there.
- K2. Every restored file is under the id of exactly one transcript, and that
  transcript names it.
- K3. Every restored file's modification time is within five seconds of a
  `backupTime` that transcript records for it.

## Relocate

- L1. Every moved file exists inside the destination with the recorded
  digest, and its original is gone.
- L2. Every line of every moved transcript parses, and no transcript of that
  id remains in `<config>/projects/`.
- L3. The index lists exactly the transcripts under the destination's
  `projects/`.
- L4. When the destination is in a git repository, git reports nothing under
  its `.claude/projects/` or `.claude/file-history/`.
