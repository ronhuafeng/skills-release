# store

## Goal

Read a whole Codex home as lineage families, make one thread readable by the
other commands, and build a complete replacement session tree in a new home.
Read [`references/store.md`](../references/store.md) first: it states what the
store holds and which of those facts were observed.

## Contract

- The source home is only read. Every command takes it from an explicit
  absolute `CODEX_HOME`; none discovers a home.
- Output goes to a caller-owned path outside the source home. Nothing is
  written into a home that a running Codex uses.
- No command writes a live database or index. `store carry` edits copies of
  the state databases, made while Codex is quit, and `store swap` installs
  them.
- A stored file that no thread can claim is carried, never dropped.
- Attachments are not moved. Rollouts name them by absolute path, and that
  path stays valid while the staged tree is used on the same machine.

## Inventory

```text
CODEX_HOME="<absolute-codex-home>" session-management store inventory
```

Returns every thread with its stored files, kind (`root`, `spawn`,
`subagent`), archived state, spawn parent, fork source, history base, and
lineage family, plus every family and every unreadable file. A thread whose
spawn parent, fork source, or history base is absent lists it under
`missing_lineage`; that gap is a fact about the source, not an error.

Use the inventory to choose work. A family is the unit: never plan a member
without knowing what points at it.

## Materialize

```text
CODEX_HOME="<absolute-codex-home>" \
  session-management store materialize <thread-id> \
  --output-codex-home <absolute-work-home>
```

Writes the thread's complete current history as one plain self-contained
rollout under `<work-home>/sessions/`. `rollout`, `partition`, `journal`, and
`split` read only plain single-file rollouts, so point their `CODEX_HOME` at
the work home. A thread stored as one file is copied byte for byte after
decompression. A thread with later segments or a history base is flattened:
its own `session_meta` comes first without `history_base`, every other
`session_meta` is dropped, and ordinals are dense from zero. An existing output
file is never replaced.

The result reports `verbatim`, the source files read, the record count, and
the SHA-256 of the written file.

## Stage

```text
CODEX_HOME="<absolute-codex-home>" \
  session-management store stage \
  --output-codex-home <absolute-nonexistent-path> \
  [--split-manifest <absolute-manifest-path>]...
```

Builds the replacement tree and publishes it with one no-replace rename. Each
split manifest must come from `split execute` on a work-home rollout that
`materialize` wrote, and must cover the thread's complete current history;
stage rejects a manifest whose source has changed since.

| Source thread | Staged as |
| --- | --- |
| Touched by no split | Every stored file, byte for byte, at the same relative path |
| Split source | Its manifest parts; the source is absent |
| Names a split source as spawn parent or fork source | One plain rollout whose first record names the part it continues from |
| History base lies in a thread that changed | One plain flattened rollout |

Every thread stage writes, parts and rewritten threads alike, is stored
zstd-compressed, as Codex stores idle history, so a swap does not grow the
store. Digests in the stage manifest are of uncompressed content; a copied
file is also compared byte for byte with its source.

A dependent continues from the part that contains its fork ordinal when the
source was stored as one file, otherwise from the last part that began at or
before the dependent was created. A re-pointed fork loses its fork ordinal.
Parts of an archived source are archived. Each part's file time is its last
source record time, which Codex shows as the thread's last activity.

A failure leaves the partial tree at `<output>.building` and publishes
nothing. Inspect it; do not rerun into the same path.

## Check

```text
CODEX_HOME="<absolute-codex-home>" \
  session-management store check-stage --output-codex-home <staged-home>
```

Re-derives the verdict from the source home and the staged tree alone and
exits `3` when `problems` is not empty. It requires that:

- every source thread is carried exactly once and every unreadable file byte
  for byte;
- every copied file equals its source file;
- every replaced thread has a valid split manifest that covers its complete
  history, and every staged part matches its manifest digest;
- every rewritten thread equals its source history after the first record,
  and its first record differs only in the re-pointed lineage fields;
- the staged tree has no lineage gap the source did not already have, and no
  file the stage manifest does not list.

Run it after every stage. A staged tree without a clean check is not shown to
the user.

## View a staged tree

Let Codex rebuild its database from the staged tree instead of writing one:
start an app-server with `CODEX_HOME` set to the staged home, list threads
once, and require the thread count the check reported.

Backfill restores thread rows, archived state, spawn edges, and a title taken
from the first user message. It does not restore user-set names, sidebar
sections, or worktree and pull-request links. A swap keeps them through
[Carry](#carry); the next section serves a home rebuilt without it.

A thread's turns are not listed until it has been loaded once; an empty turn
list from a thread that was never resumed proves nothing. Resume changes the
rollout, so prove loading on a throwaway copy of the staged tree.

## Names

```text
CODEX_HOME="<absolute-source-home>" \
  session-management store names export \
  --scratch-home <absolute-nonexistent-path> \
  [--split-manifest <absolute-manifest-path>]... > <names-file>

CODEX_HOME="<staged-home>" \
  session-management store names apply --names <names-file>
```

`export` never starts Codex on the source home. It copies the source state
database into the scratch home and lists threads there from the database
alone. Pass the same split manifests as `stage`: a split source's name is
dropped and each part receives its manifest title. Threads that Codex does not
list keep no name.

`apply` runs after Codex has rebuilt the staged home's database. It sets each
name once through the staged home's app-server. An archived thread cannot be
named, so it is unarchived, named, and archived again; its file time is then
restored, and its place in the recency order is unchanged. Each name is read
back by thread id; the command exits `3` and lists every thread whose name did
not read back. Names for threads
absent from the staged home are listed under `absent` and skipped.

Apply changes only the staged home's database and index. Run it after the
check, never before.

## Confirm the result

Before any swap, show the user every replaced thread as a tree: the source's
current name, then each part's exact title in order. List the threads left
whole and why (program-started, open tail, source changed after its scan).
State that the swap needs Codex quit, and that the state database moves aside
with the old tree, so projects, sections, and worktree links must be read back
after Codex starts. Swap only on an explicit request that answers this list.

## Carry

Make a rebuilt home first: clone the staged tree's `sessions/` and
`archived_sessions/` into a new directory and list threads once through an
app-server started on it, so Codex writes the rows of the generated parts.

Then quit Codex and run:

```text
CODEX_HOME="<absolute-codex-home>" \
  session-management store carry \
  --staged-home <staged-home> --rebuilt-home <rebuilt-home> \
  --output-dir <absolute-nonexistent-path>
```

It refuses while Codex runs and when the rebuilt database has another schema
version. It copies every per-thread database the home has, `state_5.sqlite`,
`thread_history_1.sqlite`, `.codex-global-state.sqlite`, `goals_1.sqlite`,
`queue_1.sqlite`, and the desktop app's `sqlite/codex.db`, into the output
directory at the same relative path, and edits only the copies, in one
transaction each:

| Rows of | Become |
| --- | --- |
| A split source | Removed, with its read state and spawn edges |
| A generated part | The rebuilt row at its live path, named by its manifest title, in the source's project |
| The last part | Also the source's section, pin, and worktree and pull-request links |
| A rewritten thread | Its rebuilt file path and origin; every other column kept |
| A moved spawn edge | Its new parent; its status kept |
| An attached thread of a split source | Attached to the part it continues from |
| A split source's goal | Moved to its last part |
| A split source's queue revisions | Removed |
| A split source's desktop catalog and timeline entries on this host | Removed, so the desktop app stops listing it |
| Every other thread and table | Unchanged |

History projections of split sources and rewritten threads are dropped;
Codex projects them again when they are loaded. The desktop project
assignment of a split source passes to each of its parts.

It then reads the copies afresh and exits `3` with `problems` unless every
staged thread has one row at a path the staged tree holds, no split source
has a row, every moved spawn edge names its new parent, and no attached
parent, goal, queue revision, or desktop catalog entry names a split source.

Search every database of the home for the split source ids after a swap.
Mentions inside message text are content, not references.

## Swap

```text
CODEX_HOME="<absolute-codex-home>" \
  session-management store swap \
  --staged-home <staged-home> --receipt <absolute-path-outside-both-homes> \
  --state-dir <carry-output-dir>
```

Quit Codex first, including the ChatGPT app when it hosts Codex. The command
refuses while a Codex app, the ChatGPT app, or an app-server runs.
Without `--state-dir` the databases move aside and Codex rebuilds them,
losing what the carry keeps; use it only for a home with no state worth
keeping.

Immediately before its first move it runs the full stage check against the
live home and refuses on any problem. A thread written to since staging, or
created since, is a problem: restage, and leave a root whose source changed
whole rather than replan it in the same run.

The receipt is created before the first move and rewritten after every move.
It lists every planned rename and whether it was done. The swap moves the
home's `sessions/`, `archived_sessions/`, and every carried database into a
new `session-swap-<time>/` directory inside the home, keeping relative paths,
then moves the staged trees and the carried databases in. The swap refuses
when the home and the carried directory disagree on which databases exist. Nothing is deleted. On an
error the receipt says `partial` and names the failing rename; do not run the
swap again or move anything by hand. A receipt that exists is the only record
of what happened, and its presence refuses another swap.

After the swap, start Codex, list threads, and require the checked thread
count and the generated parts in the default list. Read projects, sections,
and names back; anything missing is still in the aside directory.

## Retire the old tree

Do not retire by archiving: an archived thread keeps its history file in
`archived_sessions/` and takes the same space. Retiring means deleting the
aside directory. It is the only copy of the replaced sessions, so delete it
only on a second explicit request after the user has used the swapped tree,
and state that deletion cannot be undone and how much space it frees.

## Done

Report the inventory counts, or the materialized path and digest, or the
staged home with its action counts and the check verdict. Report any step that
was not run.
