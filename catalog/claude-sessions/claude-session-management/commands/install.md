# install

## Goal

Add one verified staging root to the live store so its rebuilt sessions appear
in the Claude app with their lineage, and prove that they did.

## Contract

- Install only from a staging root whose `verify` returned exit `0`. Read
  [rebuild.md](rebuild.md) first when the root was not built in this run.
- Install only creates files. It never replaces, rewrites, or removes a
  transcript or a session record, and it leaves every source session as it is.
- One staging root is installed at most once. Its receipt is the authority for
  what happened; never repeat an install, including after an error.
- The running Claude app does not notice a session record written beside it.
  The rebuilt sessions become visible only after the user restarts Claude.
- The app's session tools report whether a session is visible. They do not
  report a fork's parent, so the persisted lineage edge is read back from the
  session record.

## Before the mutation

Installing adds sessions the user will see. Require an explicit request to
install this staging root. Show the rebuilt sessions as a tree of exact titles
and state that the sources stay in place beside them until they are retired.

## Execute

```text
"<skill-directory>/.tools/claude-sessions" install <staging>
```

The executable verifies the root again, then requires that no target file and
no rebuilt identity exists in the live store. Any failure there exits `3`
before a file is written and leaves no receipt.

It then writes `<staging>/install-receipt.json`, copies every transcript with
its side files, and then every session record, parents before children,
recording each file in the receipt as it is created. A session record is never
written before its transcript and side files.

If a file cannot be created part way, the executable stops, marks the receipt
`partial`, and exits `3`. Report the files the receipt lists and stop. Do not
roll back, delete, or continue by hand.

## Restart

Ask the user to quit Claude completely and open it again. Closing the window
is not enough. Say that this conversation is interrupted by the restart and
that they should return to it afterwards.

Do not quit the app yourself, and do not start anything meant to act while it
is closed.

When the conversation resumes, read `<staging>/install-receipt.json` before
anything else. Continue only when its status is `installed`.

## Final gate

```text
"<skill-directory>/.tools/claude-sessions" readback <staging>
```

`status: "read back"` proves that each live transcript still begins with what
was installed, that each live session record still carries the installed
identity, title, and parent, and that every installed side file is present. `transcript_grew` marks a transcript the app has
appended to since.

Then read every listed session through the app's session tools and require
that it is found, not archived, and shows the exact title and working
directory. This app readback is the visibility authority. It may repeat within
one short bound while the app settles.

Finish only when both hold for every session. Report the rebuilt sessions as a
tree, and state that the sources are still present.

If the executable reads back correctly but the app does not show a session,
report `Installed; not visible in the app` with the exact sessions. Do not
reinstall and do not edit a session record.
