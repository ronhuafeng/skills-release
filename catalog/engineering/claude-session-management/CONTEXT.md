# Claude Session Management

The stable words shared by the claude-session-management commands. Command
documents own procedures. `references/store.md` defines how each structure is
derived, and `references/artifacts.md` the shape of each artifact.

## Language

**Source Session**: an existing session selected for inspection or rebuilding.
_Avoid_: working copy, session to edit

**Transcript File**: one persisted JSONL file of a session.
_Avoid_: the session, normalized history

**Rewind Chain**: the ordered transcript files one session accumulated through
rewinds.
_Avoid_: backups, duplicate transcripts

**Joined Timeline**: a rewind chain read as one sequence.
_Avoid_: latest file, concatenation

**Inherited Prefix**: records a fork holds that belong to an ancestor.
_Avoid_: shared history by session id

**Own Records**: what a session holds that no ancestor does.
_Avoid_: full transcript

**Lineage Family**: the sessions connected by fork and spawn relations.
_Avoid_: project, folder

**Turn**: one human message and everything the assistant did in answer to it.
_Avoid_: prompt, line

**Legal Anchor**: a human message at which a session may be cut.
_Avoid_: any user message, a steer

**Material Objective**: independently resumable work with its own intent,
consumer-visible outcome, and completion state.
_Avoid_: topic, time slice, chunk

**Partition Plan**: the validated mapping from objective titles and legal
anchors to parts of one source session.
_Avoid_: outline, durable segmentation state

**Side File**: a subagent transcript, saved tool result, or workflow run kept
beside a transcript.
_Avoid_: attachment the user uploaded, cache

**Owner**: the family member whose records use a side file.
_Avoid_: the session the file happens to sit beside

**Carry Summary**: text a plan supplies for a part that continues earlier
work; the rebuilt session opens with it.
_Avoid_: recap of the part itself, instructions to the reader

**Rebuilt Session**: a new session generated from one part of a plan.
_Avoid_: edited session, chapter copy

**Lineage Edge**: the persisted relation from a rebuilt session to its parent.
_Avoid_: sidebar nesting, group membership

**Staging Root**: the directory one build publishes, outside the live store.
_Avoid_: backup, working copy of the store

**Rebuild Manifest**: the record of one build.
_Avoid_: log, plan

**Install Receipt**: the record of what one install created and whether it
finished.
_Avoid_: log, proof of visibility

**Retirement**: taking a source session out of the way after its rebuilt
sessions were read back, always through the app.
_Avoid_: cleanup, overwrite, replacing the source
