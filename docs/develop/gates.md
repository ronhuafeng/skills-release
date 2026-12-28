# Verification gates

This page owns repository-wide validation routing. Exact package commands may
remain in the closest package README; they do not redefine what each gate
proves.

## Gates

| Gate | Evidence | Proves |
|------|----------|--------|
| **Structure** | `git diff --check`, changed links resolve, no generated or local-only artifact becomes Git-visible | Patch and documentation integrity |
| **Contract** | Focused tests for every changed primitive or orchestration boundary | The changed implementation invariants |
| **Integration** | Tests at the closest consumer boundary when an API or structured result changes | Callers still consume the changed contract |
| **Live** | One real user path on the affected host, app, registry, or session | The deployed/local environment actually completes the claimed outcome |

## Scope routing

| Change | Required validation |
|--------|---------------------|
| Documentation only | Structure; do not run unrelated code suites |
| Python primitive workspace | From `harnesses/`: `uv run pytest` |
| `skill-manager` orchestration | From the repository root, run the exact locked test command in the closest package README |
| Go primitive | In the changed module: `GOWORK=off go test ./... -count=1` |
| Plugin distribution contracts | Separate `verify` job **Plugin distribution contracts**. From the repository root: `uv run --locked --project harnesses pytest release/plugin_build/tests/test_marketplace.py`. This verifies root manifest identity, semantic Claude parity and all tracked canonical resources in a committed checkout, independent of ZIP metadata or `dist/`. |
| Plugin activation evaluation | Separate `verify` job **Plugin activation evaluation**. Report live activation as unavailable when no supported surface result is supplied. Package success is not activation success. |
| Plugin release ladder | Separate `verify` job **Plugin release ladder**. From the repository root: `uv run --locked --project harnesses pytest release/plugin_build/tests/test_build.py release/plugin_build/tests/test_release.py`. These optional ZIP contracts do not prove marketplace installation. |
| Visual review judgment | Follow the [blind visual evaluation](../../catalog/engineering/ui-audit/tests/visual/README.md) for changes to peer comparison or visual review in `product-design-loop` and `ui-audit`. Report detection, false alarms, localization and evidence limits. |
| UI audit orchestration | From `catalog/engineering/ui-audit/` run `uv run --no-project --isolated --with-requirements scripts/requirements.txt python -B -m unittest discover -s tests`. Covers plans, role handoffs, checked results, evidence readback and the next-round list. The Claude Code workflow script has no suite: a Workflow run is its only meaningful input. |
| Page to Stitch scripts | From `catalog/engineering/page-to-stitch-screen/`: `python3 -B -m unittest discover -s tests` for the upload against a local stand-in, and `node --test tests/export.test.mjs` (Node 22+ and Chromium) for the export of made-up pages. Neither proves the real Stitch service. |
| Session-management orchestration | From `catalog/codex-sessions/session-management/orchestration-go`: `GOWORK=off go test ./... -count=1`, `go vet ./...`, and build the command when executable wiring changes |
| Claude session-management reference scripts | Live: run the changed script on one real lineage family and require the check scripts of its command to exit 0. The scripts have no test suite; a transcript format this repository does not control makes the live store the only meaningful input. |
| Skill metadata or routing | The closest metadata validator plus a real Codex discovery check when invocation behavior is claimed |
| Host, registry, snapshot, session, or app mutation | Relevant Contract/Integration gates plus a scoped Live proof and post-mutation state readback |
| Runtime installation | Build with `install-runtime` into an isolated directory; run the installed executable on bounded synthetic input outside the checkout; verify the user-visible result |
| Standalone Skills release | Require CI for the exact public commit; list and install from the public URL with one recorded `skills` CLI version; verify the tag target and release metadata |
| Engineering Plugin marketplace | Verify the committed GitHub source and canonical Skills without `dist/`; live installation, enablement, and activation need separate supported-client evidence for the exact candidate SHA. A rolling marketplace ref or snapshot refresh does not prove the installed cache commit. Previous-revision activation must not be reused. When candidate client evidence cannot be obtained, record `not_evaluated` and keep acceptance pending. |

Use `uv run python ...` for repository Python execution. A one-off command that
needs a missing dependency uses a temporary uv dependency environment; it does
not add a project dependency or become a reusable helper by accident.

## Evidence boundaries

- Passing unit tests does not prove Codex/Grok discovery, app visibility, SSH
  environment behavior, or a host mutation.
- A successful command exit does not prove convergence; inspect the owning
  state or re-plan to no pending actions.
- A smoke check does not prove the complete user journey.
- One live observation proves only its recorded host, version, inputs, and
  time. Promote it to a broader contract only with stronger evidence.
- Do not add low-value tests for document wording or duplicated internal data.
  Mechanize only stable invariants whose regression would be costly or unsafe.
