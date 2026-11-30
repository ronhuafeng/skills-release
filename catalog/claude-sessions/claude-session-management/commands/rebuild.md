# rebuild

## Goal

Generate, for one lineage family, a staging root of rebuilt sessions: each
holds one part of one source session's own records, opens with the carry
summary its plan supplied, and names its parent.

## Contract

- Read [inventory.md](inventory.md) and [partition.md](partition.md) first.
  Rebuild needs one validated `PartitionPlan` for every member of the family
  that has a turn of its own.
- Rebuild reads the live store and writes only under the staging root. It
  never modifies a source session, an app session record, an index, or a cache.
- Every rebuilt session has a new identity. No source identity is reused.
- Every own record of every source belongs to exactly one rebuilt session,
  except request-log records, which are dropped and counted.
- Every side file of every source (a subagent transcript and its metadata, a
  saved tool result, a workflow run) is carried by exactly one rebuilt
  session, and every record that points at it is repointed to where it now
  lives.
- A rebuilt session record starts in the default permission mode whatever mode
  its source used. Pull-request bindings travel only as the transcript's own
  pull-request records. Worktree, remote-control, and pending state are not
  carried.
- Rebuild does not make anything visible in the Claude app and does not retire
  a source.

## Prepare the plans

Run `inventory` for the family and stop if it is not eligible. Read each
member through the app's session tools and stop if one is running or open.

Partition every member that has a turn of its own, in creation order. A member
without one is dropped by rebuild and needs no plan.

Give a part a `carry` whenever it continues earlier work:

- every part after the first part of a session;
- the first part of a session that inherited records from its parent.

A `carry` is what a reader resuming this part must know from what came before
and cannot see in it: the objective already reached, decisions that still
bind, the state things were left in, and work that remains open. Write it from
the Objective Ledger. State facts the evidence supports; do not narrate the
conversation, and do not instruct the reader. The first part of a root or
spawned session takes no `carry`.

A `carry` does not move a boundary. Do not merge two objectives to avoid
writing one.

## Decide the lineage

The executable derives every lineage edge:

- parts after the first hang under the first part of their session;
- a fork hangs under the part that holds the record it forked at;
- a spawn hangs under the part of its parent that names it, else under the
  parent's first part;
- a member whose parent was dropped hangs under the nearest surviving
  ancestor.

Name a member in `detach` only when its objective is unrelated to its
parent's. A detached member becomes a root. This is the one lineage judgment
Claude makes.

## Side files

The executable assigns side files; Claude makes no judgment here.

- A subagent's files go to the part that holds the tool call which launched
  it.
- A saved tool result or workflow run goes to the first part that names it.
- A reference is looked for in the file's own session first, then in the rest
  of the family. A session that was cut apart earlier may keep its side files
  beside one member while another member holds the records that use them.
- A file nothing refers to stays with the first part of its session and is
  marked `referenced: false`.

A session's `custom-title.json` is not carried; the title lives in the
transcript and the session record.

## Execute

Pass the family and the exact returned plans on stdin:

```json
{
  "family": "<any member session id>",
  "plans": [ { "...": "each PartitionPlan exactly as plan returned it" } ],
  "detach": [ "<member session id>" ]
}
```

```text
"<skill-directory>/.tools/claude-sessions" build --out <absolute-nonexistent-path>
```

The staging root must not exist and its parent must. The caller owns its
location; keep it outside the Claude configuration directory and any
repository.

Build revalidates every plan against its frozen revision, then refuses with
exit `3` and `status: "blocked"` when the family is not eligible, a member
with turns has no plan, a part that continues earlier work has no `carry`, or
its own verification fails. Exit `2` with `status: "invalid"` means a malformed
request, a plan for a session outside the family, or an unusable staging path.

A refused build publishes nothing. A successful build publishes the complete
staging root with one rename:

```text
<staging>/manifest.json
<staging>/projects/<project-directory>/<new-session>.jsonl
<staging>/projects/<project-directory>/<new-session>/<kind>/<side-file>
<staging>/app-sessions/local_<new-session>.json
```

## Final gate

Run the independent check on the published root:

```text
"<skill-directory>/.tools/claude-sessions" verify <staging>
```

`status: "verified"` proves that every staged file matches the manifest, every
transcript is closed over its own records, no tool result is separated from
its call, every carry summary is present exactly where the manifest says, the
lineage is acyclic, the staged sessions cover each source's own records
exactly once against its frozen revision, each source side file is carried
exactly once, and no staged record still points at a source copy of one.

Finish only when `verify` returned exit `0`. Report the staging root, the
rebuilt sessions as a tree of exact titles, the members that were dropped with
their reasons, the request-log records dropped per source, the side files
carried and how many nothing refers to, and each source's previous permission
mode. State that nothing is visible in the Claude app yet.

Verification does not prove that the Claude app will load the sessions.
