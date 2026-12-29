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

Check the inputs and assertions behind the signal. A test, a report, and a reviewer can all agree
because they rely on the same incomplete source. Derive the expected outcome separately from a
contract, original input, or authoritative observation. If none is available, state the gap.

For example, a queue reports two accepted files whether one or both have reached the recipient.
If the decision is whether to confirm delivery, check each expected file against recipient receipts.
Point the operator to that check before confirmation. If the system never records receipts, a
warning can limit the claim but cannot establish delivery.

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

Tests should protect current invariants, not preserve design history. Before deleting a test, ask:

> Which current defect could enter if this test were removed?

If there is no answer, tests that freeze counts, hashes, current service lists, directory snapshots,
or the continued absence of a removed feature should usually be deleted. Keep a negative regression
test when the behavior is security-sensitive or likely to recur with high cost.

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

Identify which source governs each claim. A product rule can define what must happen while the
code shows what happens today. A test establishes only what its assertions cover. If they disagree,
retain the evidence of the difference until it is resolved. Route readers to each source from the
relevant entrypoint without copying the contract.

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
