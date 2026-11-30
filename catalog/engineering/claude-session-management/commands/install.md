# install

## Goal

Add one verified staging root to the live store so its rebuilt sessions appear
in the Claude app with their lineage, and prove that they did.

Read [store.md](../references/store.md),
[artifacts.md](../references/artifacts.md), and
[checks.md](../references/checks.md) first.

## Contract

- Install only creates files. It never replaces, rewrites, or removes a
  transcript or a session record, and it leaves every source session as it is.
- One staging root is installed at most once. Its receipt is the authority for
  what happened. Never install again, including after an error.
- The running Claude app does not notice a session record written beside it.
  The rebuilt sessions become visible only after the user restarts Claude.

## Before the mutation

Installing adds sessions the user will see. Require an explicit request to
install this staging root. Show the rebuilt sessions as a tree of exact titles
and state that the sources stay in place beside them until they are retired.

Run checks I1 to I3. Write nothing when one fails.

## Write

`scripts/install.py` writes; `scripts/check_install.py` runs I2 and I3 before
it and R1 to R3 after the restart. R4 is asked of the app's session tools.

Create every file so that the write fails if the path exists.

1. Write `install-receipt.json` with status `started`.
2. For each rebuilt session: its transcript, then its side files, then its
   checkpoints under `<config>/file-history/<new-cli-session-id>/`.
3. Then each session record, a parent before its children.
4. Set the receipt to `installed`.

Update the receipt after each file. A session record is never written before
its transcript, side files, and checkpoints.

When a write fails part way, set the receipt to `partial` with the error and
stop. Report the files it lists as created. Do not roll back, delete, or continue by
hand.

## Restart

Ask the user to quit Claude completely and open it again. Closing the window
is not enough. Say that this conversation is interrupted by the restart and
that they should return to it afterwards.

Do not quit the app yourself, and do not start anything meant to act while it
is closed.

When the conversation resumes, find the stage of the staging root from its
receipts before anything else. Continue only from `installed`.

## Final gate

Run checks R1 to R3 and write `readback-receipt.json`. Then run R4 through the
app's session tools; it may repeat within one short bound while the app
settles.

Finish only when R1 to R4 hold for every rebuilt session. Report the rebuilt
sessions as a tree and state that the sources are still present.

When R1 to R3 hold and the app does not show a session, report
`Installed; not visible in the app` with the exact sessions. Do not install
again and do not edit a session record.
