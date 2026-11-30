# Agent instructions

## Repository boundary

This repository contains reusable Agent Skills maintained by ronhuafeng.
Committed content must be reusable across projects and must not be a
third-party mirror, upstream documentation copy, repo-bound runbook, or local
workspace wiring. The sole project-specific exception is
[`grok-codex-carry-forward`](catalog/codex-skills/grok-codex-carry-forward/):
this explicitly invoked skill owns the development process for
`Harness-X-Harness/codex`, not its product source, Stories or CI.

## Read route

Read the smallest authoritative path for the task:

| Task | Read |
|------|------|
| Ordinary skill execution | The selected `SKILL.md` and the command or reference it routes to; do not load repository authoring docs |
| Any repository change | [CONTEXT-MAP.md](./CONTEXT-MAP.md) and [docs/README.md](./docs/README.md) |
| Code or executable behavior change | [docs/develop/gates.md](./docs/develop/gates.md) plus the closest package README |
| Why a Skill boundary exists | That Skill's own `README.md`, when present |
| Create a skill | System `skill-creator`, then `catalog/codex-skills/improve-skill/SKILL.md` |
| Review or refactor a skill | `catalog/codex-skills/improve-skill/SKILL.md`; use `mattpocock-skills:grill-with-docs` when genuine design choices remain |
| Architecture simplification, interface selection, or over-design review | `catalog/engineering/context-reduce/SKILL.md` |
| Codex session work | `catalog/codex-sessions/session-management/SKILL.md` and its selected command |
| Claude Code session work | `catalog/claude-sessions/claude-session-management/SKILL.md` and its selected command |
| Issues or PRDs | [docs/agents/issue-tracker.md](./docs/agents/issue-tracker.md) |
| Installation or release | [README.md](./README.md) and [release/README.md](./release/README.md) |

`catalog/` and each skill's metadata are the current catalog inventory. Do not
maintain a duplicate skill list in this file.

## Never by default

- private `codex_journal.md` and `codex_journal.d/`, when present in a
  development checkout, unless the user requests history;
- `.tmp/`, caches, virtual environments, generated schemas, and test artifacts;
- unrelated skill references or package READMEs;
- copied or vendored upstream material outside the task's explicit scope.

These sources may contain useful evidence, but they are not default product or
architecture authority.

## Working rules

- Use the vocabulary from the relevant `CONTEXT.md`. Keep glossaries free of
  procedures, validation commands, and implementation decisions.
- Keep no decision records. Code, tests, and the closest owning document are
  the record of a decision. A choice they cannot express goes in a short
  `README.md` in the owning Skill's directory, or in this file when it is
  repository-wide.
- Use the highest-level supported interface that owns the target state and can
  prove the required post-condition. Add lower-level mechanization only for an
  explicit, verifiable, high-value deterministic invariant that interface
  lacks.
- Session Management's `learn` and `doctor` are removed. Do not restore them as
  a hidden command, alias, or fallback.
- Private session and deployment data stays outside this repository.
- Keep runtime skills thin: `SKILL.md` routes, command documents own semantic
  contracts, primitive packages expose mechanical APIs, and stable executable
  composition remains skill-owned orchestration.
- When a run yields a reusable verified fact, update the closest owning
  document if the task authorizes it. Preserve its scope and evidence level;
  do not promote a one-off observation into a repository-wide rule.
- Remove superseded instructions and references in the same change. Historical
  evidence remains historical and must not create a fallback path.
- Original repositories may keep local absolute links under
  `.agents/skills/`; those links are workspace wiring and are not committed.
