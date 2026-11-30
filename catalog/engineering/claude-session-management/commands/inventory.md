# inventory

## Goal

Tell the user which lineage families a request covers, which are eligible
now, and what reading them will cost, before anything is read in depth.

Read [store.md](../references/store.md) first.

## Contract

- Inventory only reads. It creates nothing but scratch files.
- A scope always resolves to whole lineage families: every family, every
  family with a member whose `originCwd` is inside a project directory, or the
  family of one named session. A family that spans projects is one family.
- Eligibility is decided per family. One ineligible member makes the family
  ineligible. Never override it; report it with its reasons.

## Report each member

For every member, from its session record and a walk of its own records:

```text
session, title, project, parent, archived
files                 transcript files in its rewind chain
inherited_records     chain records an ancestor holds
turns
evidence_bytes        bytes of each turn's human message plus the assistant's closing text
not_eligible          reasons
```

## Eligibility

A member is not eligible when any of these holds:

- `open tail`;
- `rewind chain may hold abandoned files`: a file of its rewind chain shares
  no chain record with the next, so the joined timeline may keep what a rewind
  to the first message abandoned;
- `active in the last <n> days`: `lastActivityAt` is that recent. Use 3 days
  unless the user asks to include sessions they are still using;
- `holds a worktree`;
- `has an open pull request`;
- `pinned`;
- `missing transcript`, or a transcript that cannot be told apart from a copy
  in another project directory;
- `this session`: the session running this Skill, and with it its family;
- running, as the app's session tools report it, or holding a live process,
  which is how an open session shows on disk.

## Report the reading cost

Sum `evidence_bytes` over the members the user wants partitioned. When the
total exceeds 1 MB, ask before reading. Reading cost never changes where a
session is cut.

## Output

```markdown
Inventory

| Scope | Families | Sessions | Turns | Evidence |
| --- | --- | --- | --- | --- |
| <all, project, or session> | <eligible>/<total> | <n> | <n> | <size> |

Not eligible this run:
- <family title>: <reasons>
```

List the eligible families by their root title. Do not print member evidence.
