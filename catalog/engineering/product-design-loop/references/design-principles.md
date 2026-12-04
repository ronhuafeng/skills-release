# Design principles

These principles judge wording, controls, layout and adaptation. Project
authorities take precedence over them; within those, a user-designated design
owns layout and hierarchy, and the design system owns tokens and shared
components.
For control choice (link, button, switch, tabs, dialog, table, card), use the
`ui-component-selection` Skill when available.

When principles conflict, protect state truth, task completion, accessibility
and recovery first, then visual simplicity. Fewer clicks, fewer containers or a
sparser page does not by itself prove a better experience. Every addition or
removal must improve understanding, decision or operation. Do not redo a good
existing design for the sake of change.

## Information, wording and interaction

- **Task first**: each page has one clear main task; content and actions are
  organized around it.
- **True state**: loading, empty, failed to load, permission denied and unknown
  are different states. Never show unknown as zero, a dash or blank.
- **Progressive disclosure**: show what the current task needs first, details
  on demand. Do not hide the conditions or consequences needed to decide.
- **Discoverable actions**: frequent actions are visible; infrequent ones may
  be grouped. Keep text on icons whose meaning is not obvious.
- **User language**: name objects and actions in the user's words. Remove
  generic headings, obvious instructions, and implementation language. Text
  that reads like a code comment does not belong on the page.
- **Consequence once**: state a necessary impact or limit briefly, once, at the
  decision point. Do not repeat it and do not drop it for brevity.
- **Actionable help**: help gives short setup or recovery steps, not internal
  design rules or a list of every possible failure.
- **Timely feedback**: show in progress, success or failure next to the object
  it concerns. A sent request is not a successful operation; an unsaved edit is
  not saved.
- **Proportionate confirmation**: confirm according to impact and
  reversibility. Keep low-risk actions direct; name the object and consequence
  for significant ones.
- **Recovery**: offer a real edit, retry or undo path; keep valid input after a
  failure.
- **Continuous context**: complete operations in place where possible; keep
  selection, filters, input and position.
- **Checkable result**: the user can see what changed, what it affects and what
  remains undone.

## Layout and visual

- **Proximity**: labels, inputs, feedback and their action form a group; space
  inside a group is smaller than space between groups.
- **Contrast**: emphasize the current task and the primary action; subdue
  secondary actions and supporting information.
- **Repetition**: controls of one kind share size, type, spacing and behavior.
- **Alignment**: toolbars, tables and forms follow clear, stable alignment
  lines.
- **Proportion**: size follows content and available space. Do not wrap little
  content in a large container, and do not shrink text to fit.
- **Useful density**: whitespace groups; density supports comparison. Not every
  datum needs a card.
- **Restrained surfaces**: backgrounds, borders, shadows and decorative
  textures only separate necessary levels.
- **Containers have a job**: each container or collapsible region provides
  grouping, interaction, semantics or responsive behavior. Remove duplicate
  cards, empty wrappers and stacked padding.

## Adaptation and quality

- **Responsive reflow**: rearrange by available space and priority instead of
  scaling down. Each device keeps the same task capability and meaning unless
  a project contract limits a device; a desktop page is not a stretched phone
  layout.
- **Content tolerance**: long names, other languages, large text and real data
  volumes fit, not only the ideal sample.
- **Input modes**: mouse, keyboard and touch all reach every required action;
  nothing essential depends on hover.
- **Accessibility**: keyboard operable, visible focus, clear labels, readable
  text; color is never the only carrier of state.
- **Performance is experience**: responses are prompt, layout is stable, input
  is smooth. Motion must aid understanding and never slow an operation.
- **Long tasks**: show real stages, partial results and an available stop or
  recovery path; no fake progress or completion.
