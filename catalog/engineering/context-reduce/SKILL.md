---
name: context-reduce
description: Reduce the engineering context needed to make and verify safe changes. Use for context reduction, over-design reviews, the shortest correct change path, lower maintenance overhead, or checking whether a new maintainer can act from repository guidance and examples alone. Find unnecessary, missing, or misleading context. Exclude ordinary code review, copy editing, and UI-only design.
---

# Reduce Engineering Context

Help a maintainer with no handoff history make a correct decision, verify it, and recognize when
the evidence is insufficient. Minimize what they must understand at once. Fewer lines, files, or
abstractions alone do not prove improvement.

## Respect the request

- Stay read-only when the user asks only for advice, review, a handoff check, or verification.
  If write intent is unclear, report findings and stop.
- When the user asks for changes, inspect first and apply the smallest supported changes within
  scope. A clear request to optimize a target needs no separate round of finding approvals.
- When asked to apply selected findings, accept descriptions or IDs. Match each to the original
  issue and current evidence. Apply only that selection. Clarify an ambiguous item before editing it.
- A finding grants no permission to change product intent, visible behavior, acceptance criteria,
  public schemas, or external compatibility. Pause the affected change for any unresolved decision.
  Commit, push, open a PR, release, or deploy only with separate authorization for that action.

## Follow a real task

Read the applicable repository instructions. For a local change, stay on its direct path.
For a project-wide review, a change across artifacts, or a handoff check, use the
[review guide](references/review-guide.md). When the user gives only a project, choose a small
sample of frequent or high-consequence tasks from its current entrypoints. State what you sampled.

1. Identify the outcome, the decision a maintainer must make, and the invariant that decides it.
2. Start where that maintainer would start. Follow the first relevant example, the action it
   suggests, and the check used to accept the result. Note where they would need outside knowledge.
3. Check that path against the authority for each claim. Distinguish what is required, what the
   implementation does today, and what the evidence actually proves. Surface conflicts. Preserve
   unresolved decisions for their owner.

Use relevant source, tests, active guidance, schemas, configuration, and metadata. Follow product
or external authorities when the decision depends on them. Skip history, journals, old branches,
closed Issues, and prior agent traces unless explicitly requested or a current authority points
there and current evidence is insufficient. Keep the read narrow.

## Find what changes the decision or its cost

Report a finding only when direct evidence shows needless work or explains how the path could
lead to a wrong decision.

- **Unnecessary.** Show which unrelated concept, duplicate authority, derived state, or indirect
  step the maintainer must understand. Check what, if anything, would break if it were removed.
- **Missing.** Show which decision depends on a fact the maintainer cannot find in time. Locate
  its owner or state what remains unknown.
- **Misleading.** Show how a name, example, default, instruction, or success signal can support
  the wrong conclusion. Check what would happen if someone copied the pattern elsewhere.

When a decision depends on a success signal, try to find two cases with the same signal that
require different actions. Identify the smallest independent check that distinguishes them.
Separate a proposed counterexample from one you reproduced. Never infer that a path is obsolete
from its name, age, location, or complexity.

## Simplify at the source

For each supported finding, target the earliest point that imposes the burden or leads someone
astray. Prefer the highest-level supported interface that owns the state and can prove the result.
For external effects, check when the change takes effect, retries, residual effects, and readback
from the system that owns the state.

- Keep a layer, tool, or gate when it protects a current invariant. Remove needless indirection
  and reliably derived state. Preserve irreplaceable observations and evidence needed for audits.
- Give each fact one authority within its scope. Link to it at the decision point. Point to a
  tested example and specify which property transfers when copying the whole example is unsafe.
- Preserve safety, privacy, destructive-operation boundaries, failure semantics, and consumer
  obligations. When replacing a path, remove superseded code, tests, configuration, documentation,
  and references together. Update direct consumers and verification entrypoints.
- If the underlying behavior is defective and its repair is outside scope, make only authorized
  guidance changes. Report the remaining defect and what would prove a fix.

## Verify and report

Test stable properties at the lowest useful layer. Keep a few end-to-end checks for critical
outcomes. When guidance affects a decision, use the
[handoff checks](references/review-guide.md#check-a-handoff) to test what someone would do,
including when to stop.

Lead with the answer to the user's task. Order findings by impact. For each, connect the evidence
and affected decision to the owning artifact, smallest repair, and verification. Use stable IDs
when useful for follow-up. Keep an ID attached to the same issue across revisions.

For applied changes, give the resulting path, what was removed or clarified, the invariants checked,
and any changed reusable facts. Distinguish a fixed cause from a reduced risk. Name unresolved
conflicts, untested paths, and limits on what the evidence proves.

Finish when the scoped path preserves correctness and requires only relevant knowledge to act
and verify. If a step remains blocked, identify the missing evidence or decision and complete
independent work in scope. Do not expand the review for completeness or invent a context score.
