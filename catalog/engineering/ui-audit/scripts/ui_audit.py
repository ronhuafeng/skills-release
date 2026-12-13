"""Prepare and check a run coordinated by native Codex agents."""

import argparse
import os
import shlex
from pathlib import Path
import sys
import tempfile

import simplejson as json

from results import FIRST_LOOK, SCHEMAS, validate_first_look, validate_result
from workflow import (
    SEVERITIES, build_plan, check_coverage_handoff, coverage_handoff, issue_fields,
    parse_issues, selected_groups, step_key, summarize, validate_profile, writable_dirs,
)

AGENTS = {"review": "ui_audit_reviewer", "coverage": "ui_audit_coverage",
          "fix": "ui_audit_fixer", "verify": "ui_audit_verifier"}
MODES = ("review", "fix", "verify")
USAGE = """ui-audit prepare <review|fix|verify> -profile FILE [-problems FILE] [-groups a,b] [-out NEW_DIR]
ui-audit <review|fix|verify> -profile FILE [-problems FILE] [-groups a,b] -plan
ui-audit packet RUN STEP
ui-audit check RUN STEP [FAILURE_REASON]
ui-audit finish RUN
ui-audit status RUN
ui-audit next RUN -out NEW_FILE [-decisions FILE]"""


def joined_path(base, name):
    if Path(name).is_absolute():
        return Path(name)
    return Path(os.path.normpath(Path(base) / name))


def read_json(path):
    try:
        # Preserve decimal values in original issues and observations across handoffs.
        return json.loads(path.read_bytes(), use_decimal=True, allow_nan=False)
    except ValueError as error:
        raise ValueError(f"{path}: {error}") from error


def pretty(value):
    return json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)


def save_json(path, value, *, replace=True):
    # The first complete checked reply wins, including when two check calls race.
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as staged:
        temporary = Path(staged.name)
        try:
            staged.write((pretty(value) + "\n").encode("utf-8"))
            staged.close()
            if replace:
                temporary.replace(path)
            else:
                os.link(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def gate_failure(gates, reply):
    if not gates or not isinstance(reply, dict):
        return ""
    fields = {k.lower(): v for k, v in reply.items()}
    rows = fields.get("gates")
    if not isinstance(rows, list):
        return ""
    failure = ""
    for value in rows:
        if value is None:
            continue
        if not isinstance(value, dict):
            return ""
        row = {k.lower(): v for k, v in value.items()}
        command, detail, passed = (row.get(k) for k in ("command", "detail", "passed"))
        if ((command is not None and not isinstance(command, str))
                or (detail is not None and not isinstance(detail, str))
                or (passed is not None and not isinstance(passed, bool))):
            return ""
        if not failure and passed is False and command in gates:
            failure = f'gate "{command}" failed: {detail or ""}'
    return failure


class Run:
    def __init__(self, state, directory=None):
        if not isinstance(state, dict) or state.keys() - {"mode", "repo", "skill", "profile", "groups", "problems", "writeRoots"}:
            raise ValueError("invalid run metadata")
        self.mode = state.get("mode")
        if self.mode not in MODES:
            raise ValueError(f"invalid mode {self.mode!r}")
        if not all(isinstance(state.get(key), str) for key in ("repo", "skill")):
            raise ValueError("run requires repo and skill paths")
        self.repo = state["repo"]
        self.skill = state["skill"]
        self.profile = validate_profile(state.get("profile"))
        # Steps cover the groups chosen at prepare; ownership of new findings still sees every group.
        chosen = state.get("groups", [])
        if not isinstance(chosen, list) or not all(isinstance(k, str) for k in chosen):
            raise ValueError("groups must contain group keys")
        self.groups = selected_groups(self.profile["groups"], ",".join(chosen))
        self.roots = state.get("writeRoots", [])
        if not isinstance(self.roots, list) or not all(isinstance(p, str) for p in self.roots):
            raise ValueError("writeRoots must contain paths")
        problems = parse_issues(state.get("problems"), self.profile, self.mode == "fix")
        self.problems = {issue_fields(row)["id"]: row for row in problems}
        self.steps = build_plan(self.mode, self.groups, problems)
        self.dir = directory

    def plan(self):
        return [{**s, "key": step_key(s), "agentType": AGENTS[s["role"]]} for s in self.steps]

    def job(self, step):
        fix = step["role"] == "fix"
        return {"role": step["role"], "repo": self.repo,
                "evidenceDir": str(self.dir / "evidence" / step_key(step)),
                "widths": self.profile["widths"], "writePaths": self.roots if fix else [],
                "gates": self.profile.get("gates", []) if fix else [],
                "issues": [issue_fields(self.problems[i]) for i in step.get("ids", [])]}

    def result_path(self, step):
        return self.dir / "results" / (step_key(step) + ".json")

    def first_look_path(self, step):
        return self.dir / "results" / (step_key(step) + ".first-look.json")

    def first_look_widths(self, step):
        return list(dict.fromkeys(self.profile["widths"] + [
            width for row in self.job(step)["issues"] for width in row.get("widths", [])
        ]))

    def check_first_look(self, step):
        if step["role"] != "verify":
            return
        path = self.first_look_path(step)
        if not path.is_file():
            raise ValueError("missing independent first-look observations")
        job = {**self.job(step), "widths": self.first_look_widths(step)}
        validate_first_look(job, read_json(path))

    def outcome_path(self, step):
        return self.dir / (step_key(step) + ".json")

    def observed(self, step):
        outcome = {**step, "evidenceDir": "evidence/" + step_key(step)}
        try:
            saved = read_json(self.outcome_path(step))
        except FileNotFoundError:
            return {**outcome, "error": "missing checked step result"}, False
        except (ValueError, OSError) as error:
            return {**outcome, "error": str(error)}, True
        try:
            if not isinstance(saved, dict) or saved.keys() - {"role", "group", "pass", "ids", "evidenceDir", "error", "result"}:
                raise ValueError("invalid checked step result")
            for key in ("role", "group", "pass", "evidenceDir", "error"):
                if saved.get(key) is not None and not isinstance(saved[key], str):
                    raise ValueError(f"invalid checked step {key}")
            ids = saved.get("ids")
            if ids is not None and (not isinstance(ids, list) or not all(isinstance(i, str) for i in ids)):
                raise ValueError("invalid checked step IDs")
            if "result" in saved:
                outcome["result"] = saved["result"]
            if saved.get("error"):
                outcome["error"] = saved["error"]
            else:
                self.check_first_look(step)
                validate_result(self.job(step), saved.get("result"))
        except (ValueError, OSError) as error:
            outcome["error"] = str(error)
        return outcome, True

    def prerequisites(self, step):
        reviews = []
        for prior in self.steps:
            if prior == step:
                break
            if prior["role"] == "review" and step["role"] == "coverage":
                outcome, checked = self.observed(prior)
                if not checked:
                    raise ValueError(f"waiting for {step_key(prior)}")
                reviews.append(outcome)
            if prior["role"] == "fix" and step["role"] in {"fix", "verify"}:
                outcome, checked = self.observed(prior)
                if not checked:
                    raise ValueError(f"waiting for {step_key(prior)}")
                if outcome.get("error"):
                    if step["role"] == "fix":
                        raise ValueError(f'writes stopped after {step_key(prior)}: {outcome["error"]}')
                    break
        return reviews

    def assignment(self, role, issue_id):
        row = self.problems[issue_id]
        if role == "fix":
            return row
        # Keep exact reproduction data, but leave recommendations and prior verdicts with the coordinator.
        withheld = {"decision", "previous", "fix", "origin", "originbasis"}
        return {k: v for k, v in row.items() if k.lower() not in withheld}

    def packet(self, step):
        if self.observed(step)[1]:
            raise ValueError(f"step {step_key(step)} already checked")
        reviews = self.prerequisites(step)
        role = step["role"]
        cfg = {**self.profile, "groups": [g for g in self.groups
                                          if role == "coverage" or g["key"] == step.get("group")]}
        prompt = [
            f"Skill: {self.skill}",
            f"Read SKILL.md and references/steps/{role}.md under this skill. Execute only this assigned step.",
            f"Project: {self.repo}", f"Step: {step_key(step)}", f'Evidence: {self.job(step)["evidenceDir"]}',
            "Save your own evidence in this directory. Use relative artifact paths in the result. "
            "Use the accompanying schema and save one JSON document at resultPath. "
            f"Prefix new finding IDs with {step_key(step)}-.",
        ]
        if role != "fix":
            cfg.pop("writePaths", None)
            cfg.pop("gates", None)
            prompt.append("Keep application source and tests read-only.")
        if cfg.get("network") or cfg.get("readPaths"):
            prompt.append("Legacy network and readPaths describe project needs. Native subagents inherit "
                          "the parent session's permissions; these fields do not grant access or change its sandbox.")
        if role == "verify":
            first = self.first_look_path(step)
            if not first.exists():
                cfg["widths"] = self.first_look_widths(step)
                command = shlex.join([str(Path(self.skill) / "scripts/ui-audit"), "packet",
                                      str(self.dir), step_key(step)])
                prompt.extend([
                    "Independent first look. Inspect the task before reading any issue or repair report. "
                    "Challenge the structure, then record peer measurements, counterexamples and gaps. Avoid repeating limited actions. "
                    "Save the first-look JSON at resultPath. Then, in this same role, fetch the final "
                    "packet with the command below. Follow its prompt, schema and new resultPath. "
                    "Only check the final result.",
                    command, "Project profile:", pretty(cfg),
                ])
                return {"agentType": AGENTS[role], "phase": "first-look",
                        "prompt": "\n".join(prompt), "schema": FIRST_LOOK, "resultPath": str(first)}
            self.check_first_look(step)
            prompt.append(f"Reconcile your saved observations in {first} with each original issue.")
        prompt.extend(["Project profile:", pretty(cfg)])
        if step.get("ids"):
            prompt.extend(["Original assigned problems and reproduction conditions. Cover the profile widths "
                           "and each problem's additional widths:",
                           pretty([self.assignment(role, i) for i in step["ids"]])])
        if role == "coverage":
            prompt.extend(["Reconcile the following actual visits and numbered gaps against source:",
                           pretty(coverage_handoff(str(self.dir), reviews))])
        return {"agentType": AGENTS[role], "prompt": "\n".join(prompt) + "\n",
                "schema": SCHEMAS[role], "resultPath": str(self.result_path(step))}

    def check(self, step, failure):
        existing, checked = self.observed(step)
        if checked:
            self.checked_status(step, existing, failure)
            return
        explicit_failure = failure
        reviews = self.prerequisites(step)
        outcome = {**step, "evidenceDir": "evidence/" + step_key(step)}
        try:
            outcome["result"] = read_json(self.result_path(step))
        except (OSError, ValueError):
            if not failure:
                raise
        if not failure:
            job = self.job(step)
            failure = gate_failure(job["gates"], outcome["result"])
            if not failure:
                self.check_first_look(step)
                validate_result(job, outcome["result"])
                if step["role"] == "coverage":
                    check_coverage_handoff(reviews, outcome, require_resolved=False)
        if failure:
            outcome["error"] = failure
        try:
            save_json(self.outcome_path(step), outcome, replace=False)
        except FileExistsError:
            # Re-read the winner, including its current evidence, before reporting success.
            existing, checked = self.observed(step)
            if not checked:
                raise
            self.checked_status(step, existing, explicit_failure)
            return
        if failure:
            raise ValueError(failure)

    @staticmethod
    def checked_status(step, outcome, failure):
        if outcome.get("error"):
            raise ValueError(outcome["error"])
        if failure:
            raise ValueError(f"{step_key(step)} already checked successfully")

    def finish(self):
        report = {"mode": self.mode, "repo": self.repo, "status": "complete", "steps": []}
        reviews = []
        stopped = ""
        for step in self.steps:
            outcome, checked = self.observed(step)
            role = step["role"]
            if role == "fix" and stopped and not checked:
                outcome["error"] = "skipped: earlier fix failed: " + stopped
            if role == "fix" and outcome.get("error") and checked and not stopped:
                stopped = step_key(step)
            if role == "review":
                reviews.append(outcome)
            if role == "coverage" and not outcome.get("error"):
                try:
                    check_coverage_handoff(reviews, outcome)
                except ValueError as error:
                    report.setdefault("errors", []).append(str(error))
            report["steps"].append(outcome)
        summarize(report)
        path = self.dir / "report.json"
        save_json(path, report)
        c = report["counts"]
        print(f'{report["status"]} {path} (findings={c["findings"]} passed={c["passed"]} '
              f'still-open={c["stillOpen"]} unverifiable={c["unverifiable"]})')
        if report["status"] != "complete":
            raise ValueError(f"audit incomplete: see {path}")


def status(run):
    """Each step's state, read from the run directory: nothing here changes it."""
    stopped = ""
    for step in run.steps:
        key = step_key(step)
        outcome, checked = run.observed(step)
        if checked:
            state = "failed: " + outcome["error"] if outcome.get("error") else "checked"
            if step["role"] == "fix" and outcome.get("error") and not stopped:
                stopped = key
        elif step["role"] == "fix" and stopped:
            state = "blocked: writes stopped after " + stopped
        elif run.result_path(step).exists():
            state = "result saved, not checked"
        else:
            state = "not started"
        print(f"{key}\t{state}")


def _owner(groups, finding):
    text = " ".join(str(finding.get(k, "")) for k in ("path", "state", "source"))
    for group in groups:
        if any(part in text for part in group.get("owns", [])):
            return group["key"]
    return ""


def _finding_row(finding, group):
    fix = finding["fix"].strip()
    row = {"id": finding["id"], "group": group, "severity": finding["severity"], "problem": finding["problem"],
           "decision": "" if fix.lower() in ("", "unknown") else fix,
           "widths": sorted({c["width"] for c in finding["checks"]}),
           **{k: finding[k] for k in ("path", "state", "steps", "expected", "source")}}
    for key in ("origin", "originBasis"):
        if key in finding:
            row[key] = finding[key]
    return row


def next_list(run, args):
    """The problem list of the next round: what is still open, what was found new, and the decisions."""
    parser = argparse.ArgumentParser(usage=USAGE, allow_abbrev=False)
    parser.add_argument("-out", "--out", required=True)
    parser.add_argument("-decisions", "--decisions", default=None)
    options = parser.parse_args(args)
    rows, notes = [], {"stillOpen": 0, "unverifiable": 0, "introduced": 0, "preexisting": 0, "unknownOrigin": 0}
    for step in run.steps:
        outcome, checked = run.observed(step)
        role = step["role"]
        if role == "fix":
            continue
        if outcome.get("error") or not checked:
            if role == "verify":
                # A step without a checked result proves nothing: its problems stay as they were.
                for issue_id in step["ids"]:
                    rows.append({**run.problems[issue_id], "previous": {"status": "unverifiable",
                                 "detail": outcome.get("error", "not checked")}})
                    notes["unverifiable"] += 1
            else:
                print(f"{step_key(step)} has no checked result: {outcome.get('error', 'not checked')}", file=sys.stderr)
            continue
        result = outcome["result"]
        for item in result.get("items", []):
            if item["status"] in ("still-open", "unverifiable"):
                rows.append({**run.problems[item["id"]], "previous": {"status": item["status"], "detail": item["detail"]}})
                notes["stillOpen" if item["status"] == "still-open" else "unverifiable"] += 1
        for finding in result.get("findings", []) + result.get("newFindings", []):
            group = step.get("group") or _owner(run.profile["groups"], finding)
            rows.append(_finding_row(finding, group))
            if "origin" in finding:
                notes[{"introduced": "introduced", "preexisting": "preexisting"}.get(finding["origin"], "unknownOrigin")] += 1
    if options.decisions:
        rows = decide(rows, read_json(joined_path(Path.cwd(), options.decisions)))
    keys = {g["key"] for g in run.profile["groups"]}
    undecided = [r["id"] for r in rows if not str(r.get("decision", "")).strip()]
    ungrouped = [r["id"] for r in rows if r.get("group") not in keys]
    path = joined_path(Path.cwd(), options.out)
    with path.open("x") as stream:
        stream.write(pretty(rows) + "\n")
    print(pretty({"problems": len(rows), "path": str(path), **notes,
                  "bySeverity": {s: sum(r.get("severity") == s for r in rows) for s in SEVERITIES},
                  "undecided": undecided, "ungrouped": ungrouped}))


def decide(rows, decisions):
    """Apply a person's decisions: a chosen fix per ID (optionally its severity or group), drops and additions."""
    if not isinstance(decisions, dict) or decisions.keys() - {"decide", "drop", "add"}:
        raise ValueError("decisions must be an object with decide, drop and add")
    by_id = {row["id"]: row for row in rows}
    unknown = [i for i in list(decisions.get("decide", {})) + list(decisions.get("drop", [])) if i not in by_id]
    if unknown:
        raise ValueError(f"decisions name IDs that are not in this list: {unknown}")
    for issue_id, chosen in decisions.get("decide", {}).items():
        if isinstance(chosen, str):
            chosen = {"decision": chosen}
        if not isinstance(chosen, dict) or chosen.keys() - {"decision", "severity", "group"}:
            raise ValueError(f"decision for {issue_id!r} must be a text or an object with decision, severity, group")
        by_id[issue_id].update(chosen)
    dropped = set(decisions.get("drop", []))
    added = decisions.get("add", [])
    if not isinstance(added, list) or not all(isinstance(r, dict) and str(r.get("id", "")).strip()
                                              and str(r.get("problem", "")).strip() for r in added):
        raise ValueError("each added problem needs an id and a problem")
    out = [row for row in rows if row["id"] not in dropped] + added
    ids = [row["id"] for row in out]
    if len(set(ids)) != len(ids):
        raise ValueError("decisions add an ID that is already in the list")
    return out


def prepare(args, create):
    parser = argparse.ArgumentParser(usage=USAGE, allow_abbrev=False)
    parser.add_argument("mode", choices=MODES)
    for name, default in (("repo", "."), ("skill", str(Path(__file__).resolve().parents[1])),
                          ("profile", None), ("problems", None), ("groups", ""), ("out", None)):
        parser.add_argument("-" + name, "--" + name, default=default, required=name == "profile")
    def boolean(text):
        if text.lower() in ("true", "t", "1"):
            return True
        if text.lower() in ("false", "f", "0"):
            return False
        raise argparse.ArgumentTypeError(f"invalid boolean: {text}")

    parser.add_argument("-plan", "--plan", type=boolean, default=False)
    options = parser.parse_args(arg + "=true" if arg in ("-plan", "--plan") else arg for arg in args)
    if not create and not options.plan:
        raise ValueError("use the ui-audit skill to dispatch the role agents; use prepare to create a run")
    if (options.mode == "review") == bool(options.problems):
        raise ValueError("expected a profile and a problem list only for fix/verify")
    repo = joined_path(Path.cwd(), options.repo).resolve(strict=True)
    profile = validate_profile(read_json(joined_path(repo, options.profile)))
    groups = selected_groups(profile["groups"], options.groups)
    keys = {g["key"] for g in groups}
    problems = []
    if options.problems:
        rows = parse_issues(read_json(joined_path(repo, options.problems)), profile, options.mode == "fix")
        problems = [row for row in rows if issue_fields(row)["group"] in keys]
    skill = joined_path(Path.cwd(), options.skill).absolute()
    state = {"mode": options.mode, "repo": str(repo), "skill": str(skill), "profile": profile,
             "groups": [g["key"] for g in groups], "problems": problems}
    if options.mode == "fix":
        state["writeRoots"] = writable_dirs(repo, profile.get("writePaths", []))
    run = Run(state)
    if options.plan:
        print(pretty(run.plan()))
        return
    instructions = {skill / "references" / "steps" / (s["role"] + ".md") for s in run.steps}
    for path in [skill / "SKILL.md", skill / "references/visual-review.md", *instructions]:
        if not path.is_file():
            raise ValueError(f"missing skill instructions: {path}")
    if options.out:
        directory = joined_path(repo, options.out)
        directory.mkdir(mode=0o700)
    else:
        directory = Path(tempfile.mkdtemp(prefix="ui-audit-"))
    run.dir = directory.resolve(strict=True)
    (run.dir / "results").mkdir(mode=0o700)
    for s in run.steps:
        (run.dir / "evidence" / step_key(s)).mkdir(mode=0o700, parents=True)
    save_json(run.dir / "plan.json", run.plan())
    save_json(run.dir / "run.json", state)
    print(run.dir)


def main(args):
    if not args or args[0] in {"--help", "-h"}:
        print(USAGE)
        return
    command = args[0]
    if command in MODES or command == "prepare":
        prepare(args[1:] if command == "prepare" else args, command == "prepare")
        return
    counts = {"finish": (2,), "status": (2,), "packet": (3,), "check": (3, 4)}
    if command != "next" and len(args) not in counts.get(command, ()):
        raise ValueError(USAGE)
    if len(args) < 2:
        raise ValueError(USAGE)
    directory = joined_path(Path.cwd(), args[1]).resolve(strict=True)
    run = Run(read_json(directory / "run.json"), directory)
    if command == "finish":
        run.finish()
        return
    if command == "status":
        status(run)
        return
    if command == "next":
        next_list(run, args[2:])
        return
    step = next((s for s in run.steps if step_key(s) == args[2]), None)
    if step is None:
        raise ValueError(f"unknown step {args[2]!r} in this run")
    if command == "packet":
        print(pretty(run.packet(step)))
        return
    failure = args[3].strip() if len(args) == 4 else ""
    if len(args) == 4 and not failure:
        raise ValueError("an explicit failure needs a reason")
    run.check(step, failure)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except (OSError, ValueError) as error:
        sys.exit(str(error))
