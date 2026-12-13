# Visual review

Use this procedure when judging a screenshot, reviewing a running surface,
accepting a visible change or rechecking a fix. In review mode report findings
without editing. Use the project's preview, inspection tools and evidence limits.

First [challenge the structure](../SKILL.md#challenge-the-structure-before-styling).
Report that decision separately from the geometric and visual results below.
Recheck the primary path and the exception that justified keeping a step.

## Establish coverage

Start at the reported viewport, state and theme. Identify the candidate, role,
goal, affected pages, shared callers and required states. Inspect the whole
page, including the shell, overlays and content below the fold. Verify that
any capture set actually contains the target. Inspect images at original size.

For adaptive layouts cover narrow, intermediate and wide sizes. Check both
sides of affected breakpoints and the actual container width. Vary label
lengths, data volume and themes. Include applicable empty, loading, error,
disabled, focused, expanded, selected and recovery states. Compare initial
and enhanced rendering where applicable. Mark code-only inferences separately.

## Inspect in order

P0–P4 describe inspection order. Judge severity by impact on the task.

1. **P0 · Scan.** Work top to bottom and left to right. Check edges, baselines,
   padding, gaps, icon centering, wrapping, clipping, overlap, scrolling and
   movement during transitions.
2. **P0 · Compare.** Group peers by function and layout. Compare every row
   action, field, label, heading, icon and status within its group. State the
   intended relationship first. A shared action column and an inline toolbar
   can have different sizing rules.
3. **P0 · Measure before deciding.** Measure even groups that look correct.
   Record the count and separate spreads (maximum minus minimum) for left,
   right, width and height in a column. For a row compare top, bottom,
   height and gaps. Use a common coordinate frame and compare like states.
   Inspect styles and baselines as well. On the web use
   `getBoundingClientRect()` and `getComputedStyle()`. Use equivalent
   inspection tools on other surfaces. Keep fractional values until comparison.
   With screenshots alone estimate image pixels and mark layout units,
   hidden content and behavior unverified.
4. **P1 · Style.** Compare resolved type size, weight, line height, mixed
   scripts, icons, contrast, borders, corners, shadows and state feedback.
5. **P2 · Consistency.** Compare row rhythm, alignment across sections, grouping,
   density, unused space and unnecessary surfaces. Inspect shared controls in
   their actual compositions and across adjacent tasks.
6. **P3 · Hierarchy.** Identify the first visible priority, object and next
   action. Check repeated copy, technical detail, status, consequences,
   destructive actions and recovery.
7. **P4 · Composition.** Judge focus, balance, restraint and product identity
   against the designated design and project guidance. Explain what could
   be removed while preserving meaning and capability.

For example, two right-aligned actions can have a right-edge spread of zero
and a left-edge spread of 36 CSS px. In a shared equal-width column this
breaks alignment. Different widths can be intentional when adjacent actions
fit their labels. Check the layout contract, legibility and available space
before prescribing equal widths. Recheck after wrapping or stacking.

## Report and recheck

Report the candidate and observed conditions, then one comparison per group,
including passing groups. Separate measured facts, visual judgments and
unknowns. For each finding give location, expected relationship, observed
difference, user impact and a checkable correction. Give the proposed change
only after describing the defect.

For delivery, collect independent findings before repairing shared causes.
Repeat affected checks with the same data, sizes, themes and states. Include
affected callers. Reuse results while their inputs remain unchanged. Automate
stable, consequential invariants where the project supports them.

Pass only when required states were observed, geometry defects resolved,
style and consistency differences corrected or justified, tasks clear and
composition and rechecks complete. Report observed defects as failures.
Mark missing evidence and waived cases unverified. Preserve the project's
review and approval boundaries.
