# inventory

## Goal

Tell the user which lineage families a request covers, which of them are
eligible now, and what reading them will cost, before anything is read in
depth.

## Contract

- Inventory is read only. It creates no identity, staging root, plan, or
  durable state.
- The scope is always resolved to whole lineage families. A family that spans
  projects is reported as one family and never split.
- Eligibility is decided per family. One ineligible member makes the family
  ineligible for this run.

## Resolve the scope

Use exactly one scope:

```text
"<skill-directory>/.tools/claude-sessions" inventory --all
"<skill-directory>/.tools/claude-sessions" inventory --project <absolute-project-dir>
"<skill-directory>/.tools/claude-sessions" inventory --session <session-id-or-prefix>
```

`--project` selects every family with at least one member in that directory.
`--session` selects the family that session belongs to. Add `--format text`
for a human-readable listing; the default is JSON.

Each family reports its members in creation order. Each member reports:

```text
session, title, project, parent, archived
files                 transcript files in its rewind chain
inherited_records     records it holds that belong to an ancestor
turns, legal_anchors
evidence_bytes        size of the text that partition would read
structurally_clean    one file and nothing inherited
not_eligible          reasons found in persisted state
```

## Eligibility

The executable reports what persisted state shows:

- `open tail`: the last turn is still active or a tool call has no result.
- `holds a worktree`.
- `has an open pull request`.
- `pinned`.
- `this session`: the session running this skill.

Persisted state cannot show that a session is running right now or open on
screen. Read each member of an otherwise eligible family through the app's
session tools and report a running or open session as ineligible too.

Do not override an ineligible family. Report it with its reasons.

## Report the reading cost

`structurally_clean` says a member is a single transcript file holding nothing
inherited. It says nothing about how many objectives the member contains; only
`partition` can tell.

Sum `evidence_bytes` over the members the user wants partitioned. Tell the
user the number of families, sessions, and turns, and the total evidence size.
When the total exceeds 1 MB, ask before reading. Reading cost never changes
where a session is cut.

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
