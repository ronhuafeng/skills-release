# retire

## Goal

Take the sources of an installed and read-back staging root out of the user's
way: archive them, delete them only when the user asks for deletion, and
remove the transcript files the app leaves behind.

## Contract

- Retire only the sources of a staging root whose `readback` succeeded. Read
  [install.md](install.md) first when that did not happen in this run.
- The Claude app owns archiving and deleting a session. Use its session tools
  for both. Never remove or edit a session record, and never write the app's
  deletion marker.
- Archiving is reversible and is the default. Deleting cannot be undone and
  needs its own explicit request naming these sources.
- A source that changed after the rebuild read it is not retired. Its rebuilt
  sessions no longer hold everything it holds.
- The executable removes only what belongs to a source the app has already
  deleted: its transcript files, while they are still exactly what the rebuild
  read and no live session uses them, and the side files a rebuilt session now
  holds, while each is still the file that was carried.
- A side file written after the rebuild is never removed. Its directory stays
  and is reported.

## List the sources

```text
"<skill-directory>/.tools/claude-sessions" sources <staging>
```

Each source is a rebuilt member or a member dropped for having no turn of its
own. It reports `state` (`present`, `archived`, `deleted`, or `unknown`),
`changed_since_build`, its transcript files, `sweepable`, and the `blockers`
that keep it from being swept.

Stop for every source with `changed_since_build: true`. Report it and leave it
alone; it needs a new rebuild.

Persisted state cannot show a session that is running or open. Read each
remaining source through the app's session tools and leave out any that is.

## Archive

Require an explicit request to archive these sources. Show their exact titles.

Archive each one through the app's archive tool, one call per session, and
follow its approval. Then read each back through the app and require that it
is archived. A source the app declines to archive stays as it is; report it.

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

The app's delete removes the session record and leaves the transcript files.
After the app readback:

```text
"<skill-directory>/.tools/claude-sessions" sweep <staging>
```

Sweep first reads the rebuilt sessions back again and stops if any is no
longer intact. For every `sweepable` source it then removes the carried side
files, the source's own `custom-title.json`, any directory that left empty,
and the transcript files, and appends what it removed and what it kept, with
reasons, to `<staging>/sweep-receipt.json`. It may run again after more sources are
deleted.

## Final gate

Run `sources` once more. Finish only when every source the user asked to
retire is `archived`, or is `deleted` with every transcript file `absent`.

Report each source with its exact title and final state, the bytes and side
files removed, every source that was kept and why, and every side directory
that remains with the number of files in it. Do not print completion for a source that is still
`present` or `unknown`.
