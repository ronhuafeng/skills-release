---
name: product-design-loop
description: Design, prototype, review, implement, and validate user-facing product pages and flows through an evidence-driven repair loop across UI stacks. Use for visible changes, screenshot critiques, visual acceptance and rechecks. Not for backend-only, test-only, CI, deployment, or infrastructure work, even when the repository's UI guidance mentions this Skill.
---

# Product design loop

Deliver a usable product outcome, not a plausible screen or a green test run.
Keep the user's requested scope, accepted authorities and required evidence
fixed; choose the implementation freely inside them.

This Skill defines procedure. The project owns its layout, design system,
runtime, verification stack and product facts.

## Establish the task

Read the repository instructions and the authorities for the changed boundary.
Current source and runtime show what is implemented; accepted project documents
own the contracts they declare.

Select the mode from the request:

- **Delivery**: the user asked to implement or apply. Edit.
- **Review**: the user asked for a proposal, critique or draft. Stay read-only
  unless the user asks to apply it.
- **Probe**: the user asked an exploratory question. State the decision
  question and the observation that would support, weaken or leave it
  unresolved. Build the smallest real scenario that can answer it. Probe
  evidence is not production acceptance.

Before editing, write the scope list: the pages, flows, states and devices the
request covers. The request sets the scope. "Smallest change" limits the means,
never the scope: a request to redesign every page is not satisfied by fixing
one. When the scope is unclear, ask once with a recommended reading. Ordinary
implementation choices inside the scope need no confirmation.

For each main task in scope, answer five questions before choosing steps,
information, controls and layout:

- What result does the user want?
- What object and constraints apply?
- What may the system change, and whom does it affect?
- When does the change take effect?
- How does the user know it is done, or recover from failure?

Ask what users would lose without each surface or step. Reuse existing
capabilities, remove unnecessary steps and automate only work the system
can reliably perform without taking decisions away from users.

## Challenge the structure before styling

Before prescribing a layout, and again in independent review, record a short
decision for each main task. For a narrow fix, limit this to the affected path.

1. Start from the user's question. Identify the object, the state the user
   must distinguish and the next useful action. Follow the primary label to
   its destination. Separate what is permitted, configured and actually known.
2. Compare adjacent paths to the same result. Try removing the page, a
   section or an intermediate step. Identify duplicate decisions, internal
   fields and details that can wait. Test the shortcut against an exception
   such as lost access, identical names or an interrupted operation. Keep a
   second path when it preserves a distinct task or recovery.
3. Compare space and emphasis with task frequency and consequence. Check what
   dominates the first screen, what requires scrolling and whether a rare
   destructive action competes with the usual next step.
4. Starting from the goal alone, would you choose this structure again?
   Explain what to keep, combine, move or remove and cite the observed path
   or state. Mark assumptions and inaccessible destinations as unverified.

When the structure misleads or forces avoidable work, address it before
polish. In review mode or outside the authorized scope, report the problem
and the smallest viable alternative. Still inspect visual details, including
groups that look aligned. A screenshot can show prominence and wording
but cannot establish what a control does.

## Resolve the necessary context

Resolve only the facts needed to make and verify this change: target surface,
interaction and layout model, shared UI owner, token or style owner, design
context, preview path, native checks and data. Finding facts is the agent's
job. Ask the user only for a material decision whose prerequisite facts are
known, and give a recommended answer.

Keep four classes distinct: what an accepted authority declares, what source or
tooling shows, what is inferred, and what is unresolved. An unknown fact blocks
only the actions and claims that depend on it.

### Check the authority before following it

When an issue, PRD or contract prescribes a mechanism (a page, a flow, an
operator screen), check whether an existing, shorter path reaches the same
user result. If one does, present both with a recommendation before building.
Until the user chooses, follow the prescribed mechanism.

### Treat a designated design as the acceptance target

When the user designates a design (a confirmed draft, an external design tool's
screen, a reference product), that design is the acceptance target for layout,
hierarchy and visual treatment. Do not dilute it into a suggestion. The
project's design system still owns tokens and shared components; project
authorities still own product behavior.

Filter the design only for product truth: remove content the product does not
support, such as invented features, metrics, consequences, optional fields or
permissions, and report each removal. Before reporting completion, compare the
implementation with the design element by element. A deviation other than a
product-truth removal counts as done only after the user accepts it; otherwise
mark the item partly observed.

When asking an external design tool for a new direction, give it the user task,
the raw content elements, real data meanings, available actions and
constraints. Do not give it the current DOM or a screenshot as structure to
inherit. Send only project-authorized or synthetic material.

### Keep one owner for each design fact

Use the project's accepted agent-facing design context when one exists. When
the same design fact appears in several places, find the canonical owner and
treat the others as generated projections or guidance. Validate a declared
structured design contract with the project's own tooling; an invalid or stale
contract is a finding. Do not hand-edit a generated projection.

### Carry accepted decisions forward

Add every direction the user approves and every correction the user gives to
the scope list as a constraint. Before each new repair pass, re-read those
constraints and check the candidate against them.

## Design and implement at the owner

Inspect the real current experience when a preview or inspection path exists.
Trace each affected control through the chain **user intent → control
expression → code behavior → state change → result feedback**. A correctly
named control whose behavior differs is a design defect.

Organize information around users' questions and decisions. Do not mirror
backend endpoints or database schemas. Show what matters now and whether
action is needed without making users infer or calculate the current state.
Compare existing surfaces at the same decision point. Remove repetition
while preserving capabilities, decision-critical facts and access to details.
Do not add unrequested features, members, settings or states.

Apply the [design principles](references/design-principles.md) to wording,
controls, layout and adaptation. Exercise constrained layouts according to the
surface's actual layout model instead of assuming browser, mobile or desktop
conventions.

Implement shared decisions at their canonical owner. Repair shared defects in
the shared layer rather than page-local overrides, and do not add a parallel
token, theme or component authority. Keep measured runtime geometry with its
real owner. Preserve permissions, state truth, write outcomes, sensitive-data
handling, focus, consequences and recovery.

Necessary domain fixes use their owning contract and tests. Do not expand into
unrelated backend work or repository-wide cleanup, and do not reformat
unrelated files. Update an owning document only when an accepted reusable
contract changes, not to narrate the run.

## Obtain representative data and accounts

The states in scope need data that produces them. Use the project's fixtures,
seed or journey data first; in a local or test environment, create the data or
switch the account when needed. Confirm that the account in use has the role
the page needs before concluding that a page is empty.

When the only representative data lives in a shared or customer environment:

- browse read-only and do not trigger writes;
- keep request volume low, and stop on errors or slowing responses;
- record whether the local frontend and the remote backend versions match;
- when a feature is disabled or has no data there, report which states stayed
  unobserved and what substituted for them.

Do not record secrets or private data in screenshots, captures, logs or review
material.

## Visual review

For every visual review, visible change and recheck, read and apply
[Visual review](references/visual-review.md). After the structure review, start the visual pass with geometry and compare
repeated elements even when they look correct. Report group measurements
before judging the composition. For a screenshot critique, limit conclusions
to visible evidence. For delivery, inspect the running candidate.

## Verify, challenge and repair

Finish edits, formatting and generation before the evidence pass. Identify the
candidate, including uncommitted files. Do not let parallel writers change the
candidate during verification or review.

Run the project's native checks for the changed boundary. Select tests by
callers, including indirect callers of a changed shared module. Search the
tests for every visible string you changed or removed. Tests protect the
changed contract, not today's palette, prose or layout instance.

When the scope includes a visible change, visit the real UI. Operate the
changed flows, and inspect state transitions, focus, widths, themes and
recovery. Test-run screenshots, end-to-end artifacts, overflow counts,
byte-identical exports and other mechanical metrics support the judgment; they
do not replace looking at the page. For transient states such as loading, read
the code instead of reloading to capture them.

Keep machine results, observed behavior and design judgment distinct. A
missing tool, a failed or cancelled check, or unavailable evidence is never a
pass. When the user waives part of the verification, follow the waiver and
record what was not verified.

### Review independently by default

Before reporting delivery, dispatch one fresh reviewer when the client can run
one and neither the project nor the user forbids it. Give the reviewer the
goal, the scope list with its constraints, the designated design, the
candidate, and either access to the running UI or screenshots of every changed
state. Use fresh context. Give the reviewer the same visual review procedure,
constraints and permitted actions. Withhold your findings, proposed fixes and
verdict. Have the reviewer first record their own structure decision,
measurements, counterexamples and gaps. Then give the same reviewer the
original issues to reconcile by ID.
Keep the repair report until after their verdict. Reuse observations for
limited actions. Check for missing scope, unclear consequences, lost recovery,
accessibility failures, shared defects and unsupported claims. A read-only
prompt cannot isolate a reviewer. Use an isolated checkout or read-only tools
when available. State any limits on independence.

If no reviewer runs, write "self-review only" and the reason in the report.
Never call a self-review independent.

For each finding that blocks the outcome, connect it to the violated outcome or
contract, repair it within scope and repeat the affected evidence. Do not
weaken acceptance or rerun unchanged failures until green.

## Delegate with this Skill

When delegating UI work to another agent, name this Skill and pass the scope
list with its constraints, the designated design and the project's acceptance
environment.

## Stop and report

- **Delivery**: stop when every scope item is observed on the current candidate
  and no blocking finding remains.
- **Probe**: stop when the decision question has discriminating evidence.
- **Review**: finish after reporting comparisons, findings and coverage gaps.
  Keep the reviewed surface unchanged.

Evidence the session can still obtain is not unavailable: create the data,
switch the account, run the existing check or visit the page before reporting.
Stop blocked only when the authority, tooling, isolation or evidence cannot be
obtained, or no meaningful progress remains; report the last proven boundary.

Report:

- the scope list with each item marked observed, partly observed or not done;
  only observed items count as covered;
- product-truth removals and user-accepted deviations from a designated design;
- the candidate and the evidence that actually ran;
- the structure decision and the user capability the chosen path preserves;
- review findings and their disposition, or "self-review only" with the reason;
- unverified limits, including user-waived checks.

For a probe, separate observed facts, interpretation for the decision and
untested conditions.

Use the user's words. Apart from the candidate identity, do not show internal
identifiers or terms the user did not use. Keep local verification, CI, merge
and deployment distinct. Approval to implement is not approval to publish,
merge, deploy or revise an authority.
