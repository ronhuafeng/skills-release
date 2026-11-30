# retire

## Goal

Take the sources of an installed and read-back staging root out of the user's
way: archive them, delete them only when the user asks for deletion, and
remove the files the app leaves behind.

Read [store.md](../references/store.md),
[artifacts.md](../references/artifacts.md), and
[checks.md](../references/checks.md) first.

## Contract

- Retire only the sources of a staging root at stage `read back`.
- The sources are the manifest's `sources` and `dropped_members`.
- The Claude app owns archiving and deleting a session. Use its session tools
  for both. Never remove or edit a session record, and never write a deletion
  marker.
- Archiving is reversible and is the default. Deleting cannot be undone and
  needs its own explicit request naming these sources.
- Remove a file of a source only under checks W1 to W6.

## List the sources

For each source report: `present`, `archived`, `deleted` (no session record,
deletion marker present), or `unknown` (no record, no marker); whether a
transcript file changed since its source revision; and any live session
outside the manifest that names it as its parent.

Leave these sources alone and report them:

- one that changed since the rebuild: its rebuilt sessions no longer hold
  everything it holds;
- one with a child outside the manifest: someone forked or spawned from it
  after the build;
- one the app reports as running or open.

Each needs a new rebuild of the family.

## Archive

Require an explicit request to archive these sources. Show their exact titles.

Archive each through the app's archive tool, one call per session. Read each
back through the app and require that it is archived. A source the app
declines to archive stays as it is; report it.

Archiving is the end of retire unless the user asked for deletion.

## Delete

Only when the user explicitly asked to delete these sources. State, in your
own message, the exact titles, that deletion cannot be undone, and that the
rebuilt sessions are the only remaining copy of their content.

Delete through the app's delete tool, at most 25 sessions per call. The app
shows the user an approval card in every permission mode. Never call it again
for a session after its call was issued. A session the app skips stays; report
the reason it gave.

Read each one back through the app and require that it is no longer found.

## Sweep

`scripts/sweep.py` lists what it would remove, and removes it with `--remove`.

The app's delete leaves the transcript files. For each `deleted` source, run
W1 to W6 and then remove, in this order: the carried side files, the source's
own `custom-title.json`, any directory left empty, the transcript files, and
then the source's file-history directories that W6 allows. Never remove a side file written after the rebuild; keep its directory
and report it.

Append what was removed and what was kept, with reasons, to
`sweep-receipt.json`. Sweep may run again after more sources are deleted.

## Final gate

List the sources once more. Finish only when every source the user asked to
retire is `archived`, or is `deleted` with no transcript file left.

When every source is retired, or the user decides to keep the rest, remove the
staging root. Never remove one at stage `installed` or `install interrupted`:
its receipt is the only record of what was written.

Report each source with its exact title and final state, the bytes and side
files removed, every source that was kept and why, and every side directory
that remains with the number of files in it. Do not print completion for a
source that is still `present` or `unknown`.
