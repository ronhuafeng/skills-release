# rebuild

## Goal

Generate, for one lineage family, a staging root of rebuilt sessions: each
holds one part of one source session's own records, opens with the carry
summary its plan supplied, names its parent, and keeps the side files its
records use.

Read [store.md](../references/store.md),
[artifacts.md](../references/artifacts.md), and
[checks.md](../references/checks.md) first.

## Contract

- Rebuild needs one validated partition plan for every member of the family
  that has a turn of its own. Read [inventory.md](inventory.md) and
  [partition.md](partition.md) for how to obtain them.
- Rebuild reads the live store and writes only scratch files and the staging
  root.
- Every rebuilt session has a new identity. No source identity is reused. A
  kept member is not rebuilt and stays as it is.
- Every own record of every source belongs to exactly one rebuilt session,
  except request-log records, which are dropped and counted.
- Every side file of every source is carried by exactly one rebuilt session,
  and every record that points at it, in a transcript or a subagent
  transcript, is repointed.
- Every file checkpoint a rebuilt transcript names is carried under the
  rebuilt id when its source holds it, so rewinding code still works there.
  Names held nowhere are counted and reported.
- A rebuilt session record starts in the default permission mode whatever
  mode its source used. Pull-request bindings travel only as the transcript's
  own `pr-link` records. Worktree, remote-control, and pending state are not
  carried.
- Rebuild makes nothing visible in the Claude app and retires nothing.

## Prepare the plans

Run `inventory` for the family and stop if it is not eligible.

Partition every member that has a turn of its own, in creation order. A
member without one is a dropped member: it gets no rebuilt session and needs
no plan.

Give a part a `carry` whenever it continues earlier work:

- every part after the first part of a session;
- the first part of a session that inherited records from its parent.

A `carry` is what a reader resuming this part must know from what came before
and cannot see in it: the objective already reached, decisions that still
bind, the state things were left in, and work that remains open. Write it
from the Objective Ledger. State facts the evidence supports. Do not narrate
the conversation and do not instruct the reader. The first part of a root or
spawned session takes no `carry`.

A `carry` does not move a boundary. Do not merge two objectives to avoid
writing one. [examples.md](../references/examples.md) shows carries that meet
this and ones that do not.

## Keep the members that need no rebuild

A member is **kept**, with its identity, transcript, and side files untouched,
when all of these hold:

- its plan is a single part and that part takes no `carry`;
- it has one transcript file and no inherited records;
- every ancestor it has in the family is kept;
- `rehome` finds nothing to move in the family, so no file it holds belongs
  to another member and none of its files is held elsewhere.

Every other member with a turn of its own is a source. When no member is a
source, there is nothing to rebuild: say so and stop.

## Derive the lineage

- Parts after the first hang under the first part of their session.
- A fork hangs under the part of its parent that holds the record it forked
  at: the last chain record before its own records begin. When that record is
  in no part of the parent, or the fork shares no record with it, the fork
  hangs under the parent's first part.
- A spawn hangs under the first part of its parent whose records contain its
  `sessionId` or `cliSessionId` as text, else under the parent's first part.
- A member whose parent was dropped hangs under the nearest ancestor that has
  parts or is kept.
- Where a rule above names a part of a kept parent, the parent is the kept
  session itself.

Make one lineage judgment: a member whose objective is unrelated to its
parent's becomes a root. Say which members you detached and why.

## Assign the side files

- A subagent's files go to the part that holds the `tool_use` which launched
  it. A subagent launched by another subagent goes with its launcher.
- A saved tool result or workflow run goes to the first part that names it. A
  file named only by a subagent transcript goes with that subagent.
- Look for the reference in the file's own session first, then in the rest of
  the family: a session cut apart earlier may keep side files beside one
  member while another member holds the records that use them.
- A file nothing refers to stays with the first part of its session, marked
  `referenced: false`.
- A dropped member's side files are not carried. Report them.

Copy each file into the side directory of the session that receives it, under
the same `<kind>/<name>`.

## Build

Write the rebuilt transcripts, session records, side files, checkpoints, and manifest as
[artifacts.md](../references/artifacts.md) specifies, under a temporary name
beside the staging path the user chose. The staging path must not exist.

`scripts/build.py` does this from one request: the family, the members to
keep, and the plans. It leaves the temporary root for the final gate to
publish.

## Final gate

`scripts/check_build.py` runs P1 to P5 and S1 to S13. Run checks S1 to S13 against the temporary root with a script written apart
from the one that built it. When all hold, publish the root with one rename.
When one fails, remove the temporary root and report the check.

Finish only after the published root passes S1 to S13 again. Report the
staging root, the rebuilt sessions as a tree of exact titles, the dropped
members with their reasons, the request-log records dropped per source as
counted during the build, the side files carried and how many nothing refers
to, the checkpoints carried and how many are named but held nowhere, and each source's previous permission mode. State that nothing is visible in the Claude app yet.

The checks do not prove that the Claude app will load the sessions.

When the user decides not to install a staging root, remove it. It holds
copies of private session content.
