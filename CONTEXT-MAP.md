# Context Map

## Contexts

- [Personal Skills](./CONTEXT.md) — shared language for reusable skills,
  harness primitives, and skill-owned orchestration.
- [Session Management](./catalog/codex-sessions/session-management/CONTEXT.md)
  — session, rollout, journal, split, rename, mark, rehome, rebind, and store
  language.
- [Claude Session Management](./catalog/engineering/claude-session-management/CONTEXT.md)
  — Claude Code transcript, rewind chain, lineage family, turn, and partition
  language.

## Relationships

- Session Management specializes the repository-wide Agent Contract and
  orchestration vocabulary; it owns all session-specific terms.
- Claude Session Management follows the same partition contract as Session
  Management for a different transcript format; the two share no terms for
  persisted records.
- Runtime behavior is owned by the selected skill and command documents, not
  by any glossary.
