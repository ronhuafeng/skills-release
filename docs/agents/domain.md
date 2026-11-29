# Domain documentation

This repository has multiple contexts. Start with the root
[CONTEXT-MAP.md](../../CONTEXT-MAP.md), then read only the `CONTEXT.md` relevant
to the task.

Use each context as a glossary:

- define project-specific terms in one or two sentences;
- choose one canonical term and name avoided synonyms;
- do not put procedures, command syntax, validation policy, or implementation
  decisions in a glossary;
- use the established term in issues, code, tests, and proposals.

The repository keeps no decision records. Code, tests, and the closest owning
document record a decision. A choice they cannot express lives in a short
`README.md` in the owning Skill's directory, or in
[AGENTS.md](../../AGENTS.md) when it is repository-wide. If a proposal
contradicts one of those, surface the conflict instead of silently overriding
it.

Create a new context only when the domain boundary has actually been resolved.
Missing template files are not work by themselves.
