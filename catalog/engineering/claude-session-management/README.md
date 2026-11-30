# claude-session-management

Choices the other documents cannot express. Behavior lives in `SKILL.md`, the
command documents, and the references.

- **The scripts are references, not a product.** The references fix what the
  store looks like, what each command must produce, and what must be checked.
  `scripts/` saves an agent from rewriting the same code each run, and has no
  tests of its own: the transcript format is not controlled by this
  repository, so a script is trusted only as far as the checks of the current
  run pass on the real store. The checks, not the scripts, protect the user's
  sessions.
- **`rehome` edits source transcripts in place.** Every other command leaves
  sources untouched and gives rebuilt sessions new identities. Moving a side
  file leaves its old path in the records that use it, and the app opens a
  side file from the directory of the session shown, so the reference has to
  follow the file. The app reads transcripts and side files when a session is
  opened, which is why this needs no restart.
- **A rebuilt session gets a new identity.** The app keeps existing session
  records in memory and writes them back, so only files it does not know yet
  can be written beside it safely. The sources therefore stay until they are
  retired.
- **Permission mode is reset, not carried.** Writing a session record must not
  grant a mode the user did not choose for that session in the app.
- **The partition contract follows the Codex `session-management` Skill.** The
  two share the definition of a material objective and are installed
  separately, so each states it in full.
