# Claude Session Management

This glossary defines the stable language shared by the
claude-session-management commands. Command documents own procedures. The
executable owns mechanics.

## Language

**Source Session**:
An existing session selected for inspection or rebuilding. It is read only.
_Avoid_: working copy, session to edit

**Transcript File**:
One persisted JSONL file of a session. It remains evidence even when a later
file of the same session repeats part of it.
_Avoid_: the session, normalized history

**Rewind Chain**:
The ordered transcript files one session accumulated through rewinds. Each
later file repeats the part of its predecessor that follows the last
compaction, then continues.
_Avoid_: backups, duplicate transcripts

**Joined Timeline**:
A rewind chain read as one sequence: each file up to the point where the next
file starts repeating it. Records abandoned at a rewind point are outside it.
_Avoid_: latest file, concatenation

**Inherited Prefix**:
Records a fork copied from its parent. Identified by a record's uuid being
present in an ancestor's joined timeline, never by the session id stamped on
the record, which a rewind rewrites.
_Avoid_: shared history by session id

**Own Records**:
A session's joined timeline minus its inherited prefix. Only own records are
partitioned and rebuilt.
_Avoid_: full transcript

**Lineage Family**:
The sessions connected by fork, spawn, and rewind relations. It is the unit of
inventory, eligibility, and rebuilding.
_Avoid_: project, folder

**Turn**:
One human message and everything the assistant did in answer to it. The
transcript marks who started a turn and where a turn ended.
_Avoid_: prompt, line

**Legal Anchor**:
The human message that opens a turn while no earlier turn is still active and
no tool call is waiting for its result. Only the executable names anchors.
_Avoid_: any user message, a steer

**Material Objective**:
Independently resumable work with its own intent, consumer-visible outcome,
and completion state.
_Avoid_: topic, time slice, chunk

**Partition Plan**:
The validated chronological mapping from model-authored objective titles and
legal anchors to complete turn ranges of one source session's own records.
_Avoid_: outline, durable segmentation state

**Side File**:
A file kept beside a source transcript that its records refer to: a subagent
transcript with its metadata, a saved tool result, or a workflow run.
_Avoid_: attachment the user uploaded, cache

**Carry Summary**:
Text a plan supplies for a part that continues earlier work. A rebuilt session
opens with it, in the form the transcript already uses after a compaction.
_Avoid_: recap of the part itself, instructions to the reader

**Rebuilt Session**:
A new session generated from one part of a plan. It holds only that part's
records, has its own identity, and names its parent.
_Avoid_: edited session, chapter copy

**Lineage Edge**:
The persisted relation from a rebuilt session to its parent.
_Avoid_: sidebar nesting, group membership

**Staging Root**:
The directory one build publishes: rebuilt transcripts, their session records,
and the manifest. It is outside the live store.
_Avoid_: backup, working copy of the store

**Rebuild Manifest**:
The record of one build: each source and its frozen revision, each rebuilt
session with its origin, parent, and file hashes, and what was dropped.
_Avoid_: log, plan

**Install Receipt**:
The record, kept in the staging root, of every file one install created and
whether it finished. It is the authority for what an install did.
_Avoid_: log, proof of visibility

**Retirement**:
Taking a source session out of the way after its rebuilt sessions were read
back: archived by default, deleted only on request, always through the app.
_Avoid_: cleanup, overwrite, replacing the source
