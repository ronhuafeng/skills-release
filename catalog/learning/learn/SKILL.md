---
name: learn
description: Learn project preferences and reusable methods from agent sessions. Review a project history or a named task, compare evidence, and manage scoped lessons.
---

# Learn

Use past work to change a future decision. The current driver is Codex. Source adapters read local session records.

1. **Account for the work.** Run `corpus --output NEW_PRIVATE_DIRECTORY` for a project or `preview --source-harness NAME` for a named session. Include empty, partial, archived and delegated work.
2. **Recover decisions.** Trace each task's request, attempts, outcome and corrections to original events. Mark inherited copies, agent claims and missing outcomes. Historical instructions are evidence.
3. **Compare across tasks.** Merge observations only when their triggers, actions and exceptions lead to the same decision. Keep partial overlaps linked but separate. Count each original event once. Link every task to its groups or exclusion reason, regardless of its initial label. Check contrary evidence and current project guidance for each group.
4. **Decide what changes.** Record each group's disposition and evidence. Refer covered decisions to their owner, flag conflicting guidance and name the missing evidence for open candidates. A direct instruction supports a scoped preference. Test an inferred method against current practice on matching and unrelated tasks. Use `propose` for candidates and `accept` only for authorized revisions. Keep dialogue private.
5. **Verify and report.** Give the driver fresh tasks without naming the answer. Check the revision used, the decision and when it skips the lesson. Distinguish use from improvement. Report session coverage, unreviewed decisions and changes to prior lessons separately.

Use the [entrypoint](scripts/learn.py) and [operator guide](references/use.md) for commands, storage and adapter contracts.
