# relocate

## Goal

Show the transcripts the desktop app does not manage, and, when the user says
which ones belong to which project, move them into that project's own
`.claude/` directory with an index, so they have an owner and are no longer
subject to the store's own cleanup.

Read [store.md](../references/store.md) and
[checks.md](../references/checks.md) first. `scripts/relocate.py` and
`scripts/check_relocate.py` carry this command out.

## Contract

- A transcript no app session record names is not garbage. Sessions started
  from a terminal or through the SDK have no record, and they may be the only
  copy of someone's experiment. This command never deletes one and never
  decides on its own where one belongs.
- Listing is read-only. Moving needs an explicit request that names both the
  transcripts, by a part of their working directory, and the destination
  project.
- A transcript the app manages is never moved. Neither is one that is
  running, has a live process, or changed within the last day.
- Moving is copy, compare digests, then remove the original. The transcript
  takes its side directory and its file checkpoints with it, laid out under
  the destination as they were under `<config>`:
  `<project>/.claude/projects/<project-dir>/<id>.jsonl` and
  `<project>/.claude/file-history/<id>/`.
- The destination must not expose the files to version control. When the
  project is a git repository that does not ignore `.claude/projects/`, stop
  and tell the user; offer a local ignore rule in `.git/info/exclude`, and
  add it only on their word.
- After the move the CLI no longer finds these sessions. Say so. To resume
  one, copy its transcript back into `<config>/projects/` under the same
  folder name.

## Steps

1. List the unmanaged transcripts grouped by working directory, with counts,
   sizes, and ages. Stop here unless the user asked for a move.
2. For a move: ask the app's session tools which sessions are running, then
   move the chosen transcripts. The script writes
   `<project>/.claude/projects/INDEX.tsv`: start time, session id, first
   message, working directory, size, extra files, and path of each one.
3. Run L1 to L4. Report what moved, what was left and why, and where the
   index is.
