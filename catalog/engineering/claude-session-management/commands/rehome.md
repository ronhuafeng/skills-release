# rehome

## Goal

Move every side file of one lineage family beside the member whose records
use it, so the app opens a subagent transcript or a saved tool result from the
session that shows it. No session gets a new identity and the app is not
restarted.

Read [store.md](../references/store.md),
[artifacts.md](../references/artifacts.md), and
[checks.md](../references/checks.md) first. `scripts/rehome.py`,
`scripts/check_rehome.py`, and `scripts/check_rehome_final.py` carry this
command out.

## Contract

- The unit is a whole lineage family. A family is left alone when a member is
  reported as running by the app, has a live process, or is the current
  session.
- A side file is moved, not duplicated: when the command ends, the file exists
  once, beside its owner, and no record of the family names its old place.
- This is the only command that changes a source transcript, and the only
  change is the session id inside a reference to a moved side file. Record
  count, record order, and every other byte stay as they were.
- A subagent transcript bears its owner's `sessionId`; nothing else in a moved
  file changes.
- Only transcripts of the family and their subagent transcripts are rewritten.
  A session outside the family that quotes such a path does not use the file
  and is left as it is.
- Session records, indexes, and caches are not touched.
- Keep the receipt and the backups in the scratch directory.

## Decide each file's owner

List the side files of every member, from the side directory of every file in
its rewind chain. List also the files of every side directory in the members'
project directories that has no transcript: an earlier reorganization may
have left the family's files there. The owner of a side file is the first
that applies, trying the member that holds it before the rest of the family:

1. the member whose own records launched the subagent (`toolUseId`, else
   `agentId`), for the subagent's three files;
2. the owner of the launching subagent (`parentAgentId`), for a subagent
   launched by another subagent;
3. the member whose own records name the file, for a tool result or workflow
   file;
4. the owner of the subagent whose transcript names the file;
5. the member that holds it now.

Files whose owner is the member that holds them stay where they are. So does
a file in a directory without a transcript that no member uses: it may belong
to another family. Report how many there are; this command never removes
them.

## Before the mutation

Require an explicit request to rehome this family. Ask the app's session
tools which members are running, map each to its `cliSessionId` and
`priorCliSessionIds`, and give that list to both the copy and the repoint.
Write nothing when a member is running, has a live process, or is the current
session.

## Move

1. **Copy.** Create each misplaced file beside its owner, in the side
   directory of the owner's current transcript file, create-only, and
   record it in the receipt. When the place is taken, the family held the
   file twice. Keep the one file and record `already_there`: `same` when the
   content is equal, `longer` when the owner's subagent transcript begins with
   every record of this one and goes on, `repointed` when the two differ only
   in the session id of side-file references, which an earlier run already
   repointed in the owner's copy. Anything else is a different file: stop.
2. **Check the copies**: H1 to H5.
3. **Repoint.** In each transcript in scope, replace
   `/<old-id>/<kind>/<name>` with `/<owner-id>/<kind>/<name>` for every moved
   file, names matched longest first. Before replacing a transcript, keep a
   backup clone and confirm its size and modification time have not changed
   since it was read; write a temporary file beside it and rename it into
   place, keeping mode and times.
4. **Remove the originals**, each only while its digest still equals
   `source_sha256`, then remove directories left empty below the project
   directory.
5. **Final check**: H6 to H11. After it passes, the backups may be removed.

A receipt left `partial` by a failed copy is continued by running the copy
again. One left `started` is not continued: report it. Repointing has begun
when the receipt holds `rewritten`; from then on the repoint is never run
again. Report the receipt's `status` and what the final check finds.

## Report

The family, files moved, files that were held twice, transcripts rewritten and
references replaced, bytes no longer duplicated, and the result of both
checks. Ask the user to open one subagent transcript from a moved-to session.
