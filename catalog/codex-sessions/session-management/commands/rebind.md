# rebind

## Goal

Bind one local root thread to another working directory on the same machine,
most often to move a thread off a Codex worktree, possibly already removed,
back to the main checkout of the repository it came from.

Rebind moves session state only. It does not merge the worktree's branch,
commits, or uncommitted changes; the user does that in Git. To move a thread
to another host, use [`rehome`](rehome.md).

## Input

One thread id and one absolute target directory. The target must be the top
of a repository's main working tree, not a linked worktree or a directory
below the top.

When the user names no target, propose the `sourceCwd` of the thread's
`worktree` attachment, read once from `state_5.sqlite` with
`sqlite3 -readonly`, and ask the user to confirm it. Never write that row.

## Preconditions

- The thread is a root, not a subagent.
- Codex is not running: no Codex app and no app-server. The command's own
  app-server must be the only writer of the thread's history.
- The thread reads back `notLoaded` and is not already bound to the target.

## Execute

```text
CODEX_HOME="<absolute-codex-home>" \
  session-management rebind <thread-id> --cwd <absolute-main-checkout>
```

The command resumes the thread once with the target as its working directory.
Codex persists that as a `thread_settings_applied` record appended to the
thread's own history and updates its row. It then sets the thread's Git
branch, commit, and origin to the target's current checkout, and reads the
thread back through a fresh app-server.

Never run it again for a thread after its resume was issued. A failure after
the resume reports that the working directory is already rebound.

## Not covered

The desktop app may still show a worktree badge from the thread's `worktree`
attachment row. No app-server call removes it; leave it, or delete that one row
with Codex quit on an explicit request.

Codex rewrites a compressed history file as plain JSONL when it resumes the
thread. That is Codex's behavior, not the command's.

## Done

Report the thread, the old and new working directory, and the old and new
branch, as read back.
