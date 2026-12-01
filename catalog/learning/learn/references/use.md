# Using learn

Install the complete `learn` directory at `.agents/skills/learn` in a trusted project. From a local distribution on macOS or Linux, run the following in the target project. Select an empty destination so the copy preserves any existing installation.

```sh
mkdir -p .agents/skills
test ! -e .agents/skills/learn && test ! -L .agents/skills/learn && cp -R /path/to/distribution/learn .agents/skills/
```

Open a fresh Codex task and invoke `$learn`. The command examples below use `python3 .agents/skills/learn/scripts/learn.py` from the project root. Python 3.10+ provides the local reader and lesson store. The current driver is Codex. Only listing the Codex index requires the Codex CLI. Reading a compressed Codex rollout requires `zstd` on PATH. Claude Code and Grok Build sessions are local inputs and can be read with their clients offline.

## Review a whole project

Run from the project root. Choose a new directory in a private location.

```sh
python3 .agents/skills/learn/scripts/learn.py corpus --output /private/reviews/run-1
```

Omit the source selector to include all available adapters. Repeat `--source-harness NAME` to request a subset. `inventory.json` fixes the denominator for this run. It lists each physical record, its native identity, and the filename of its result. `sessions/` contains one result per entry with local event locators and coverage. `summary.json` reports counts only after processing the inventory. If a file changed or disappeared, its result gives the reason. New sessions belong to a new run. Keep this directory private as it contains visible dialogue. The count of readable sessions measures input coverage. A project learning report also needs task-level observations, contrary evidence and a disposition for each inventoried session.

Keep a private index from each task to its decision groups or its reason for exclusion. A task can support several decisions. Attach original event locators to the evidence, and link copies to their origin. Merge groups across sources when the trigger and action agree. Compare each group, including active lessons, with the current instruction that owns the decision. Record the remaining difference, the counterexample or evidence gap, and the disposition. Before reporting full review, reconcile the index with the inventory and list any unfinished groups. On a repeat run, reuse observations only after checking their source identity and content; review decisions against current guidance again.

## Find and review individual records

```sh
python3 .agents/skills/learn/scripts/learn.py sessions --source-harness codex --limit 5
python3 .agents/skills/learn/scripts/learn.py sessions --source-harness claude --limit 5
python3 .agents/skills/learn/scripts/learn.py sessions --source-harness grok --limit 5
python3 .agents/skills/learn/scripts/learn.py preview /absolute/rollout.jsonl --max-events 8
python3 .agents/skills/learn/scripts/learn.py preview /absolute/rollout.jsonl --start-line 12 --end-line 12 --show-text
```

Use the cursor returned by the selected source to page through sessions. Codex lists the native current-account index for the exact directory and supports `--archived`. Claude Code lists project transcripts under `$CLAUDE_CONFIG_DIR/projects` (default `~/.claude/projects`) and checks the recorded working directory. Grok Build lists interactive sessions under `$GROK_HOME/sessions` (default `~/.grok/sessions`) and checks native project metadata. You can also pass a known absolute transcript path directly to `preview --source-harness NAME`. The default source is Codex. For example, to review line 12 of a Claude transcript while running Codex, use `preview --source-harness claude /absolute/SESSION-UUID.jsonl --start-line 12 --end-line 12`. Use `--base-file` for each explicitly selected source of a segmented history. A missing base, uncertain ancestry, an incomplete record or an exhausted budget limits what can be inferred.

Preview reads local files without modifying them. By default it returns locators, coverage and digests. `--show-text` exposes bounded visible dialogue on local stdout. Review privacy before passing text to a model. Tool payloads and hidden reasoning are outside the projection. An assistant's report of a successful action needs independent verification.

## Propose and decide

```sh
python3 .agents/skills/learn/scripts/learn.py propose --id release-version --kind preference \
  --when "Checking a desktop client after a release." \
  --lesson "Read the version actually loaded by the client." \
  --from-event /absolute/rollout.jsonl 12 SHA256_FROM_PREVIEW
python3 .agents/skills/learn/scripts/learn.py accept release-version --revision REV
python3 .agents/skills/learn/scripts/learn.py inspect release-version
```

Use the returned revision in place of `REV`. For a currently taught preference, `--source 'direct instruction in the current task'` can replace the native locator. A source label records an attribution supplied by the caller. `--from-event` checks the actual bytes, project, role and provenance at the requested line. If the line lies beyond the default budget, increase `--max-bytes` deliberately. Repeat the option for additional evidence. Select Claude or Grok with `propose --source-harness claude|grok`. Add an original record from a different harness to the same proposal with `--also-from HARNESS PATH LINE SHA256`. A project has one lesson history across these sources. Inspect each locator before combining observations. Record unresolved copies or conflicts in the review.

For an inferred method use `--kind method`. A visible assistant report may motivate a hypothesis. Its locator is marked `context_only`; adoption still requires a comparison on fresh tasks. Run `trial ID --revision REV` to read the exact baseline and candidate Skill text and their project-relative location. The active project stays unchanged. In two disposable copies of the task inputs, place each version at that location. An empty baseline has no published lesson. Start a fresh Codex task in each copy with the same prompt and conditions, then repeat with an unrelated control. Record the four observed outputs in a private comparison directory. Judge the task results independently of the agent’s own claims and account for failures, uncertainty and material cost.

If the observations support adoption, use `accept ID --revision REV --evaluation /private/comparison.json`. Each observation below needs the SHA-256 of its actual file inside the receipt directory. Use the baseline revision returned by `trial`, including `null` for an empty baseline.

```json
{
  "revision": "candidate revision",
  "baseline_revision": null,
  "matching": {
    "baseline": {"path": "old-match.txt", "sha256": "file digest"},
    "candidate": {"path": "new-match.txt", "sha256": "file digest"},
    "outcome": "improved"
  },
  "nonmatching": {
    "baseline": {"path": "old-control.txt", "sha256": "file digest"},
    "candidate": {"path": "new-control.txt", "sha256": "file digest"},
    "outcome": "preserved"
  }
}
```

The command checks the receipt and binds its digest. The reviewer judges what the observations establish. A failing or inconclusive comparison leaves the method unpublished.

## Use, narrow or withdraw

Accepting publishes the trigger and instruction in `.agents/skills/learn-<id>/SKILL.md`. A matching fresh Codex task can discover this Skill normally. Keep private source paths, quotes and credentials out of the text you choose to publish. This directory is visible to Git unless the project excludes it. Review before sharing.

Use `decline ID --revision REV` to record a rejection. To replace or narrow a rule, propose new wording with the same ID and `--base LATEST_REV`, then accept the new revision. The previous revision stays active until acceptance succeeds. Use `withdraw ID --revision ACTIVE_REV` to remove the published instruction. Use `restore ID --revision PRIOR_ACCEPTED_REV --base LATEST_REV` for an explicit rollback. If publication was interrupted, inspect the pending decision and retry that exact decision.

Decisions and source references live in a private database under `$XDG_STATE_HOME/agent-learn`, defaulting to `~/.local/state/agent-learn`. Use `--state-dir PATH` before the command to select another private directory outside the project. The database binds lessons to the selected project directory. A native task can use an accepted project Skill without access to the database or its source conversation.


## Add a session source

Use the [Grok reader](../scripts/grok_evidence.py) and its [native-format fixture](../tests/test_grok_evidence.py) as a worked example. For another source, add one reader module and register it in `ADAPTERS` in the entrypoint. Set `LIST_OPTIONS` to the supported optional listing flags (an empty tuple is sufficient). Implement `sessions(project, limit, *, cursor=None)` for project-bound listings and `preview(project, path, *, sources, start_line, end_line, max_bytes, max_events)` for selected evidence. Also implement `inventory(project)` for the complete project scope and `review_session(project, item, inventory)` for a full physical record. Return the same listings, events, locators and coverage fields as the existing readers. An event includes its stable identity, role, bounded visible text, original line digest, and whether it can support an independent observation. Report gaps when the native format cannot establish provenance. Test against a native-format fixture, including an inherited or generated event. Lesson decisions and publication are shared across all sources.
