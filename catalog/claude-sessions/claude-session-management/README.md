# claude-session-management

Why this Skill is shaped the way it is. Behavior lives in `SKILL.md`, the
command documents, and the orchestration package.

- **A lineage family is the unit.** What a fork owns can only be told apart
  from what it inherited by reading its ancestors, so scope and eligibility are
  resolved for whole families and never for part of one.
- **Ownership is decided by record identity.** A rewind rewrites the session id
  stamped on the records it carries forward, so a record is inherited when its
  uuid appears in an ancestor's timeline, whatever session id it bears.
- **Turn structure is read from the transcript's own marks.** Each human
  message records who started the turn, and each turn records where it ended.
  Text heuristics apply only to records written before those marks existed.
- **A source is never modified and never reused.** Every rebuilt session has
  a new identity and is written to a staging root, so a build can be checked
  and discarded without touching the live store.
- **A carry summary pays for the context a cut removes.** A rebuilt part opens
  with what came before it, in the compaction form the transcript already
  uses, so resuming it looks like resuming any compacted session.
- **Side files travel with the records that use them.** A rebuilt session
  keeps its subagent transcripts and saved tool results in its own directory,
  and its records point there, so retiring the source breaks no reference.
  The launching tool call, not a guess, decides which part a subagent belongs
  to.
- **Presentation uses the app's own tools.** Titles, sidebar groups, and
  ordering are app state with app tools; this Skill adds no command for them.
- **Install adds; it never edits.** The app keeps existing session records in
  memory and writes them back, so only files it does not know yet can be
  written beside it safely. That is why rebuilt sessions get new identities
  and the sources stay until they are retired.
- **Lineage is written by this Skill and loaded at start.** The app has no
  runtime entry for a fork's parent and does not read a new session record
  while running, so one ordinary restart is part of install.
- **The app deletes sessions; this Skill only removes what it orphans.** The
  app's delete leaves the transcript file. Removing that file is safe only
  once the app's own marker shows the session is gone, the file is still what
  the rebuild read, and no live session uses it.
- **Permission mode is reset, not carried.** Writing a session record must not
  grant a mode the user did not choose for that session in the app.
- **The executable names anchors; Claude names objectives.** No command cuts a
  session by size, count, elapsed time, or compaction.
- **The partition contract follows the Codex `session-management` Skill.** The
  two share the definition of a material objective and the window, ledger, and
  plan protocol. They share no code: the transcript formats differ.
- **macOS only.** The app's session records are read from its macOS data
  folder. Pass `--projects-dir` and `--app-sessions-dir` to point elsewhere.
