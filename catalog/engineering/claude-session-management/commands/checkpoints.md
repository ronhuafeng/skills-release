# checkpoints

## Goal

Put back the file checkpoints that transcripts name but do not hold under
their own id, so rewinding code works in those sessions again.

Read the section on file checkpoints in [store.md](../references/store.md)
and [checks.md](../references/checks.md) first. `scripts/checkpoints.py` and
`scripts/check_checkpoints.py` carry this command out.

`rebuild` already carries checkpoints. This command repairs a store where
sessions were rewritten under new ids without them.

## Contract

- Only creates files under `<config>/file-history/<transcript id>/`. It
  changes and removes nothing.
- A backup name alone proves nothing: two sessions can hold different content
  under one name. A backup is restored only on this evidence: a file of that
  name whose modification time is within five seconds of a `backupTime` the
  transcript records for it, and every such file has the same content.
- Everything else is left alone and counted: held nowhere, held elsewhere
  without a file of the recorded time, or held with the recorded time in
  files that differ.

## Steps

1. Count: under own id, to restore, and the three kinds that cannot be.
2. Restore each one create-only, keeping the modification time, and record it
   in a receipt in the scratch directory.
3. Run K1 to K3. Report the counts before and after, and say plainly how many
   cannot be restored and why.

Do not remove a file-history directory in this command. One without a
transcript may still hold the only file some record names.
