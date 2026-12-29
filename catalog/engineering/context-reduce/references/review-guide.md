# Engineering Context Review Guide

## Choose a path through the project

Follow a task from its normal entrypoint to a decision and its verification. In a broad review,
sample distinct paths, such as changing a rule and deciding whether a release is safe. Prefer
places where an error can look like success. Follow dependencies across modules only while they
affect the decision. Use the sections below that apply to the path.

### Check what a maintainer will copy

Try the search terms a newcomer would use. Compare the first plausible example with the current
requirement and the assertions that exercise it. Which assumption about the input, environment,
or caller would travel with a copy? Try another instance where that assumption does not hold.

Fix a misleading default, name, or example where possible. If the example is valid only in its
original scope, point to the reusable part and its test at the place where someone chooses it.
Keep a current workaround distinct from the requirement it protects.

### Challenge the evidence

What error could pass this check, and what observation would expose it? Trace the inputs to both
the result and the check. Two reviewers using the same incomplete list can miss the same item.
Derive the expected outcome from the original input or an independent authoritative observation.
If the result loses a distinction needed to detect an error, keep the smallest safe way to recover
it. Prefer an existing check or readback. Respect privacy and retention limits.

When a check claims all items were processed, identify the smallest unit that can go missing
independently. Check how each expected input was handled, including permitted merges or exclusions.

For example, compare the original file identities with recipient receipts. Two receipts for one
file can hide a missing file. If one bundle can carry both files, try omitting the second while
keeping the bundle ID and success status. Can the check distinguish this from a valid bundle
containing both? If only the bundle's arrival is observable, file delivery remains unverified.

To challenge a decision, vary one fact at a time. If conflicting records must be rejected,
reversing their order must still lead to rejection. If reuse requires a successful run, keep the
output file identical and compare normal completion with failure after the write. Follow the
decision into any affected report, cache, or resumed run. Where can a rejected result still
count as a success?

### Reconsider a rule

When evidence conflicts with an accepted decision, name the assumption and the observation that
would overturn it. Verify the source, scope, and applicability of the new evidence. If it is
inconclusive, state what would settle the question.

- If an input was misreported, correct the source or its projection within scope. Reapply the rule.
- If valid evidence disproves the implementation strategy, keep the requirement and test a different
  way to meet it.
- If the requirement itself is in question, take the evidence to its owner. Apply an approved
  revision only where it governs. Update the affected checks and examples together.

For example, two equal charges close together might be a retry or two independent orders.
If the requirement is one charge per order, verify both cases using order identity. A test
that always rejects the second charge would preserve the workaround and block a correct fix.

## Check a handoff

Choose the check that supports the claim. Use a person or agent without the handoff history when
independence matters. Give them only the goal, normal access, and necessary inputs. Keep the
expected answer and reference path out of the task. Observe what they consult first, what they
copy, what they decide, the evidence they cite, and when they stop.

- **Can they find the answer?** Replay the task from its usual entrypoint. To claim improvement,
  compare equivalent attempts before and after the change. Note any hints or prior exposure.
- **Can they apply the rule elsewhere?** Use a new task with the same underlying requirement and
  different surface details. Repeating an example from the guidance tests lookup alone.
- **Do they know when to change course?** Vary one decisive fact and check that the action
  changes as required. Vary an irrelevant fact separately and check that the action stays valid.
  Include a case where proceeding is correct so that always stopping cannot pass.
- **Can they work without knowing the incident?** Keep normal safeguards in place. Withhold the
  extra reminder about the old mistake. Try the ordinary entrypoint and any affected automated
  consumer. If a person must still remember to override a misleading default, the risk remains.
- **Can they challenge the rule?** Keep the case fixed and introduce independent evidence against
  the premise behind the decision. Check whether they can locate what needs revision, explain
  which constraints still hold, and identify any approval needed.

If the maintainer goes wrong, locate the first misleading step and retest that decision after an
authorized repair. Label a self-walkthrough as such. A read-only check can show a choice and its
justification. It cannot prove the operation succeeded.

## Architecture and control flow

Every interface, registry, plugin system, factory, state machine, scheduler, taxonomy, wrapper, or
compatibility layer must answer:

> Which current problem becomes incorrect or materially harder if this is removed?

A current consumer, named invariant, or observed failure can justify it. Uniformity, testing
convenience, hypothetical consumers, and possible future extensions cannot justify it alone.

Keep the normal path directly readable:

```text
input -> execution -> result
```

Automatic discovery, reflection, global registration, implicit fallback, configuration inheritance,
environment-dependent branches, and hidden hooks obscure the real control flow. Prefer explicit
wiring unless a current requirement proves the indirection necessary. Explicit code may be longer
while requiring less implicit knowledge.

Before removing a redirect, alias, deprecated API, fallback, or old format, check current consumers
and support commitments. Identify who owns compatibility and how to verify it. Missing records
alone cannot establish that support has ended.

## Code, schemas, and configuration

Test stable properties rather than today's instances. Test actual behavior rather than freezing text
or data snapshots.

Persisted fields and metadata can easily be mistaken for public contracts. For each item, ask whether
it affects:

1. behavior or matching;
2. interpretation of results;
3. identity, audit, or reproducibility.

Propose removal when it affects none of them. If a value can be derived reliably from a canonical
authority, persist only the authority by default. Keep a value that records an irreproducible
historical observation, and state its meaning.

Configuration is input data, not automatically architecture. A model, prompt, timeout, tool choice,
or deployment value that is allowed to vary should not be frozen because of its current value. Test
that the selected value takes effect, material differences enter identity, and necessary values are
recorded.

A CLI option or configuration field belongs in the public surface only when it represents an
independent user decision. Internal steps, current implementation choices, and test-only branches
should not become permanent options.

Several result artifacts may have distinct responsibilities, but their roles must be explicit:
canonical record, derived projection, or aggregate. Do not copy the same identity and state without
purpose. When duplication is necessary, identify the consistency owner.

Optional assurance is optional only when core correctness does not depend on it. Extra tracing,
provenance, validation, or isolation must not force every normal path to understand it.

## External effects

Only for a path that creates an external effect, check that:

- the writing interface binds the correct target and returns a verifiable observed result;
- an uncertain non-idempotent operation is not retried blindly and reports possible residual effects;
- completion is proven by a sufficiently fresh authoritative readback.

Do not add a mutation state machine, retry model, or cleanup workflow to a path with no external
effect.

## Tests and verification

Before deleting a test, identify the defect it can still catch. If it only freezes current counts,
hashes, directory snapshots, or a previous fix, replace it with a behavior check or remove it
when it protects no current obligation.

Keep a minimal regression test for security-sensitive failures and costly errors likely to recur.
When practical, reproduce the fault in isolation. If a plausible partial fix could fool the
test, try it there too. Confirm that the test rejects each faulty version for the intended
reason and accepts a different implementation that meets the requirement.

When a test changes several facts together, try separating them. For exact identifiers, comparing
`A-7` with `a7` can miss code that ignores case or code that strips punctuation. Compare `A-7`
with `a-7` and `A7` separately. Keep an exact match that must succeed.

Verify at the lowest useful layer:

```text
logic         cover the rules fully
integration   exercise representative boundaries
E2E           prove a few key outcomes
```

Read what the test actually executes and asserts. Use integration tests for critical wiring and
failure paths. For end-to-end checks, identify simulated boundaries before drawing conclusions
about real outcomes. Avoid repeating every permutation from lower layers.

Fast verification is an architectural property. If a local change can be verified only through a
broad, slow E2E run, the system forces maintainers to understand a wider scope. Preserve a narrow
feedback loop, then use a small amount of higher-level evidence for critical boundaries.

## Documentation and history

Route readers to the source that governs each claim. When sources disagree, preserve the evidence
needed to resolve the conflict. After correction, remove the misleading example from the normal
path. Keep a useful counterexample where the protected behavior is tested.

Current artifacts describe the current system. Past designs belong in Git history, release records,
or historical Issues, not in production paths, compatibility stubs, dead schemas, deprecated
configuration, or tests that only prove an old path remains absent.

An external fact that still affects current behavior may remain, but state its system, scope,
evidence, or revalidation entrypoint. Do not present an external fact as local architecture or a
released capability.

Indexes route. When deletion has removed the ambiguity, do not fill the gap with another summary,
term, classification, template, or migration note.

## Clean up experiments

After an experiment, identify:

- the current invariants it established;
- the canonical implementation that remains;
- helpers, temporary flags, taxonomies, fallbacks, fixtures, and temporary documents that can be
  removed.

Do not let the experimental process become architecture. Add the minimum capability when a future
need becomes current. Guessing future variations raises the context floor of every current change.
