# skill-manager

[SKILL.md](SKILL.md) and the command documents own runtime behavior. The
[orchestration README](orchestration/README.md) owns executable mechanics. This
file records only the choices that code cannot show: what was left out and
why.

## Key decisions

- **The published Fleet revision is the authority.** Linked placements and
  Managed Skill Snapshots stay separate mechanisms, but one exact published
  revision authorizes both inside its declared scope: the complete global user
  registry, and only the configured names in each repository. Everything else
  is preserved. Public plan input cannot assert this authority.
- **The pinned revision is the catalog.** The manifest stores one canonical
  origin and one full revision per source, and the catalog is derived from
  that revision. There is no second catalog table. Name similarity alone does
  not prove a rename.
- **Repo placement is per host.** Enrollment showed the same repository linked
  on one host and vendored on another, so `path`, `include`, and `vendor`
  belong to each host's binding.
- **Checkout path and discovery path are different.** A source can be audited
  at its repository root while its Skills are discovered from a nested
  directory, and some sources enable no discovery at all.
- **Three identities.** `host_id` is the human-facing name, `enrollment_id`
  selects one installation, and hostname plus username stop a copied ID from
  selecting the wrong account. The enrollment ID is a selector, not a
  credential.
- **Apply covers one host, serially.** An error stops later effects and
  triggers readback. There is no blind retry and no cross-host transaction.
  Receipts are evidence, never desired state. Placement checkouts live only
  under `~/.cache/skill-manager/sources/<source_id>`, so a development
  checkout never becomes deployment authority.
- **Upstream content is never edited.** A changed invocation policy or alias
  is rendered into a disposable derived copy; the pinned checkout stays exact
  upstream evidence.
- **Schemas replace, they do not migrate.** Each Fleet Manifest schema
  directly replaced the previous one. Keep no old reader, compatibility path,
  or dual authority.
- **Team repositories use Git, not Fleet.** A repository that must work
  without this manager commits complete Skill files under `.agents/skills/`,
  and its Git workflow owns acceptance. Repositories may accept updates at
  different times; that is deliberate version selection, not a reason for
  continuous synchronization, patch stacks, or another registry.
