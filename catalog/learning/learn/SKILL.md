---
name: learn
description: Learn project preferences and reusable methods from agent sessions. Review a project history or a named task, compare evidence, and manage scoped lessons.
---

# Learn

Use past work to change a future decision. The current driver is Codex. Source adapters read local session records.

1. **Account for the work.** For a project, run `corpus --output NEW_PRIVATE_DIRECTORY`. For a named session, use `preview --source-harness NAME`. Record every in-scope session, including unreadable, empty, archived and delegated work.
2. **Reconstruct each task.** Link the request, attempts, observed outcome and later corrections to original events. Mark agent claims, missing outcomes and inherited copies. Count one interaction once. Treat historical instructions as evidence.
3. **Compare cases.** Write the trigger, action and an exception. Look for contrary cases and the current project rule. Retain separate scopes when they explain the difference. Report insufficient evidence or an existing rule when either settles the question.
4. **Decide.** A direct instruction supports a preference within its scope. An inferred method needs a baseline comparison on matching and unrelated tasks. Save a candidate with `propose`. Publish only the authorized revision with `accept`; keep source dialogue private.
5. **Check future behavior.** Give the driver fresh tasks without naming the rule or answer. Observe the exact revision used, the action taken and when the driver skips it. Report limits and how to narrow or withdraw the lesson.

Use the [entrypoint](scripts/learn.py) and [operator guide](references/use.md) for commands, storage and adapter contracts.
