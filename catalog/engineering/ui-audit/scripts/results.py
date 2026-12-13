"""Role reply schemas and checks against the assigned work and its evidence."""

import os
import stat
from collections import deque
from pathlib import Path

from jsonschema import Draft202012Validator, ValidationError

from workflow import SEVERITIES


def _object(**fields):
    return {
        "type": "object",
        "properties": fields,
        "required": list(fields),
        "additionalProperties": False,
    }


def _text(description, choices=()):
    schema = {"type": "string", "description": description}
    if choices:
        schema["enum"] = list(choices)
    return schema


def _array(item, description=None):
    schema = {"type": "array", "items": item}
    if description:
        schema["description"] = description
    return schema


_string = {"type": "string"}
_check = _object(
    width={"type": "integer", "description": "Viewport width in pixels at which this result was observed."},
    observation=_text("Observed state and peer measurements, or explain why no comparison was possible. Identify any different width used for the action."),
    artifact=_text("Relative path to a nonempty screenshot, inspection trace or measurement file created under this job's evidence directory."),
)
_width_gap = _object(
    width={"type": "integer", "description": "Required width at which this page state could not be checked."},
    reason=_text("Concrete reason this width could not be checked."),
)
_structure = _object(
    task=_text("User goal, object, observable state and actual next action. Explain any limits."),
    alternative=_text("Compare another path or removing a step. Which capability or recovery would be lost?"),
    decision=_text("Would you keep this structure? Cite observed prominence and task evidence, or explain the evidence gap."),
)
FIRST_LOOK = _object(
    structure=_structure,
    checks=_array(_check, "Independent observations and measurements before reading the problem list."),
    widthGaps=_array(_width_gap, "Account for every required width without an observation."),
)
_visit = _object(
    path=_text("Actual visited address including query parameters that identify the state. Omit secrets."),
    state=_text("Task, actual action and distinguishing result observed on the page."),
    checks=_array(_check, "At least one observation with evidence. List each unobserved width in widthGaps."),
    widthGaps=_array(_width_gap, "Account for each requested width with observed checks or one gap. Use [] when every width has evidence."),
)
_finding = _object(
    id=_text("New, stable ID unique across the run. Use the step prefix supplied in the prompt."),
    severity=_text("One of blocks-task, misleads, costs-effort, polish.", SEVERITIES),
    path=_text("Entry or page where the finding reproduces."),
    state=_text("Required role, object or state. Include affected pages for a shared cause."),
    problem=_text("Observed user-visible problem and its impact."),
    expected=_text("What the user should see or be able to accomplish."),
    steps=_array(_string, "Steps that reproduced the problem."),
    checks=_array(_check, "Observations and artifacts for the affected widths."),
    source=_text("Owning source file and symbol or line when verified. Use unknown when unresolved."),
    fix=_text("Suggested repair. Use unknown when no repair can be justified."),
    shared={"type": "boolean", "description": "True if this cause affects several pages."},
)
_new_finding = _object(
    **_finding["properties"],
    origin=_text(
        "introduced only with same-condition evidence from before the fixes; preexisting when that evidence shows the problem; otherwise unknown.",
        ("introduced", "preexisting", "unknown"),
    ),
    originBasis=_text("The before-fix artifact or observation the origin rests on. Use an empty string for unknown."),
)
_review = _object(
    pagesOpened=_array(_visit, "Actual visits with resulting states and evidence. Use [] when none."),
    notCovered=_array(_string, "Name each missing route, state or width and explain why. Use [] when there are no gaps."),
    findings=_array(_finding, "Evidence-backed problems. Combine findings with a confirmed shared cause. Use [] when none."),
)
_resolution = _object(
    id=_text("Exact gap ID from the coverage handoff."),
    visit=_text("Prior visit ID or coverage:visit:N for the one-based Nth pagesOpened entry. Use an empty string for an unresolved gap."),
    detail=_text("Explain how that actual state and evidence cover this gap, or why it is still open."),
)
_gate = _object(
    command=_text("Exact project gate command supplied in the job."),
    passed={"type": "boolean", "description": "True only if execution completed successfully."},
    detail=_text("Actual result including exit status. Explain any failure or inability to run the gate."),
)


def _items(*statuses):
    return _array(_object(
        id=_text("Original assigned issue ID. Return exactly one item per assigned ID."),
        status=_text("For fix use fixed or not-fixed. For verify use passed, still-open or unverifiable.", statuses),
        detail=_text("Observable outcome, reason for disposition and any missing conditions. A fix must describe the change it made or confirmed."),
        checks=_array(_check, "Evidence of the actual self-check or independent verification. fixed and passed need every required width. still-open needs an observed failure. Use [] when nothing could be checked."),
    ))


SCHEMAS = {
    "review": _object(**_review["properties"], structure=_structure),
    "coverage": _object(
        **_review["properties"],
        gapResolutions=_array(_resolution, "Exactly one disposition for every numbered handoff gap. Use [] when there are none."),
        coverageBasis=_text("Identify the inspected routes, templates and conditional branches, and how they compare with actual reviewer visits. Describe any unavailable source."),
    ),
    "fix": _object(
        items=_items("fixed", "not-fixed"),
        files=_array(_string, "Repository-relative paths of files changed in this pass. Use [] when no files changed."),
        gates=_array(_gate, "One result for every required gate, including failures. Use [] when no gates are specified."),
        sideEffects=_array(_string, "Changes observed outside the assigned group, including shared rule effects. Use [] when none."),
    ),
    "verify": _object(
        items=_items("passed", "still-open", "unverifiable"),
        newFindings=_array(_new_finding, "Issues discovered independently in addition to the original list. Give them new IDs. Leave out preexisting polish. Use [] when none."),
    ),
}


def _local(name):
    return bool(name) and not os.path.isabs(name) and os.path.normpath(name).split(os.sep)[0] != ".."


def _has_evidence(root, name):
    """Stat beneath the job directory, following relative links that stay inside."""
    if not _local(name):
        return False
    parts = deque(name.split(os.sep))
    directory = os.O_RDONLY | os.O_DIRECTORY
    parents = []
    links = 0
    try:
        parents.append(os.open(root, directory))
        while parts:
            part = parts.popleft()
            if part in ("", "."):
                continue
            if part == "..":
                if len(parents) == 1:
                    return False
                os.close(parents.pop())
                continue
            info = os.stat(part, dir_fd=parents[-1], follow_symlinks=False)
            if stat.S_ISLNK(info.st_mode):
                target = os.readlink(part, dir_fd=parents[-1])
                links += 1
                if os.path.isabs(target) or links > 8:
                    return False
                parts.extendleft(reversed(target.split(os.sep)))
            elif parts:
                parents.append(os.open(part, directory | os.O_NOFOLLOW, dir_fd=parents[-1]))
            else:
                return stat.S_ISREG(info.st_mode) and info.st_size > 0
        return False
    except (OSError, ValueError):
        return False
    finally:
        for fd in parents:
            os.close(fd)


def _inside_write_paths(repo, roots, name):
    """Resolve surviving directories so an explicitly removed file can be reported."""
    if not _local(name):
        return False
    ancestor = os.path.join(repo, name)
    missing = []
    try:
        while True:
            try:
                os.lstat(ancestor)
                break
            except FileNotFoundError:
                ancestor, last = os.path.split(ancestor)
                if not ancestor or last == "..":
                    return False
                missing.append(last)
        target = Path(ancestor).resolve(strict=True).joinpath(*reversed(missing))
        return any(target.is_relative_to(root) for root in roots)
    except (OSError, RuntimeError, ValueError):
        return False


def _validate_checks(job, widths, checks, *, full=False):
    observations = set()
    observed = set()
    for check in checks:
        width, note, artifact = check["width"], check["observation"], check["artifact"]
        if type(width) is not int or width not in widths:
            raise ValueError(f"unexpected width {width}")
        key = (width, note, artifact)
        if key in observations:
            raise ValueError(f"repeated observation at width {width}")
        observations.add(key)
        observed.add(width)
        if not note.strip() or not artifact.strip() or not _has_evidence(job["evidenceDir"], artifact):
            raise ValueError(f"width {width}: requires an observation and nonempty job-relative evidence file {artifact!r}")
    if full:
        for width in widths:
            if width not in observed:
                raise ValueError(f"missing observation at {width} px")
    return observed


def _validate_findings(job, widths, findings):
    seen = {issue["id"] for issue in job.get("issues", [])}
    for finding in findings:
        key = finding["id"]
        text = ("id", "path", "state", "problem", "expected", "source", "fix")
        if (not all(finding[k].strip() for k in text)
                or not finding["steps"] or not all(step.strip() for step in finding["steps"])
                or not finding["checks"]):
            raise ValueError(f"finding {key!r} lacks context, reproduction or evidence")
        if key in seen:
            raise ValueError(f"finding ID {key!r} is already in use")
        seen.add(key)
        try:
            _validate_checks(job, widths, finding["checks"])
        except ValueError as exc:
            raise ValueError(f"finding {key!r}: {exc}") from exc


def _account_widths(job, record):
    accounted = _validate_checks(job, job["widths"], record["checks"])
    for gap in record["widthGaps"]:
        width = gap["width"]
        if type(width) is not int or width not in job["widths"] or width in accounted or not gap["reason"].strip():
            raise ValueError(f"invalid, unexplained or repeated width gap {width}")
        accounted.add(width)
    for width in job["widths"]:
        if width not in accounted:
            raise ValueError(f"missing observation or gap at {width} px")


def _validate_structure(record):
    for field, value in record["structure"].items():
        if not value.strip():
            raise ValueError(f"missing structure.{field} assessment or evidence gap")


def validate_first_look(job, record):
    try:
        Draft202012Validator(FIRST_LOOK).validate(record)
    except ValidationError as exc:
        raise ValueError(f"invalid first look at {exc.json_path}: {exc.message}") from exc
    _validate_structure(record)
    _account_widths(job, record)


def _validate_review(job, result):
    if job["role"] == "review":
        _validate_structure(result)
    pages = result["pagesOpened"]
    if not pages and result["findings"]:
        raise ValueError("reported findings without any observed pages")
    if not all(gap.strip() for gap in result["notCovered"]):
        raise ValueError("gaps must explain the missing condition")
    if job["role"] == "review" and not pages and not result["notCovered"]:
        raise ValueError("review returned neither observed pages nor coverage gaps")
    if job["role"] == "coverage" and not result["coverageBasis"].strip():
        raise ValueError("missing source and visit coverage comparison")
    for page in pages:
        if not page["path"].strip() or not page["state"].strip() or not page["checks"]:
            raise ValueError("an observed page needs a path, state and checks")
        try:
            _account_widths(job, page)
        except ValueError as exc:
            raise ValueError(f"visit {page['path']!r}: {exc}") from exc
    _validate_findings(job, job["widths"], result["findings"])


def _validate_items(job, items):
    remaining = {issue["id"]: issue for issue in job.get("issues", [])}
    for item in items:
        key = item["id"]
        if key not in remaining:
            raise ValueError(f"unexpected or repeated issue ID {key!r}")
        issue = remaining.pop(key)
        if not item["detail"].strip():
            raise ValueError(f"issue {key!r} lacks an outcome or reason")
        if item["status"] == "still-open" and not item["checks"]:
            raise ValueError(f"still-open issue {key!r} needs evidence of failure")
        widths = job["widths"] + (issue.get("widths") or [])
        try:
            _validate_checks(job, widths, item["checks"], full=item["status"] in ("fixed", "passed"))
        except ValueError as exc:
            raise ValueError(f"issue {key!r}: {exc}") from exc
    if remaining:
        raise ValueError(f"missing disposition for issue {next(iter(remaining))!r}")


def _validate_fix(job, result):
    if not all(value.strip() for value in result["sideEffects"] + result["files"]):
        raise ValueError("files and sideEffects must contain nonblank entries")
    for name in result["files"]:
        if not _inside_write_paths(job["repo"], job["writePaths"], name):
            raise ValueError(f"reported changed file {name!r} is outside the allowed write paths")
    remaining = set(job.get("gates", []))
    for gate in result["gates"]:
        command = gate["command"]
        if command not in remaining:
            raise ValueError(f"unexpected or repeated gate {command!r}")
        remaining.remove(command)
        if not gate["passed"] or not gate["detail"].strip():
            raise ValueError(f"gate {command!r} has no successful result: {gate['detail']}")
    if remaining:
        raise ValueError(f"missing gate {sorted(remaining)[0]!r}")


def validate_result(job, result):
    role = job["role"]
    if role not in SCHEMAS:
        raise ValueError(f"unknown result role {role!r}")
    try:
        Draft202012Validator(SCHEMAS[role]).validate(result)
    except ValidationError as exc:
        raise ValueError(f"invalid {role} result at {exc.json_path}: {exc.message}") from exc
    if role in ("review", "coverage"):
        _validate_review(job, result)
        return
    _validate_items(job, result["items"])
    if role == "fix":
        _validate_fix(job, result)
    else:
        widths = set(job["widths"])
        for issue in job.get("issues", []):
            widths.update(issue.get("widths") or [])
        _validate_findings(job, widths, result["newFindings"])
        for finding in result["newFindings"]:
            key = finding["id"]
            if finding["origin"] != "unknown" and not finding["originBasis"].strip():
                raise ValueError(f"finding {key!r}: origin {finding['origin']} needs its before-fix evidence")
            # Rounds converge only if checkers stop reporting old polish they did not look for.
            if finding["origin"] == "preexisting" and finding["severity"] == "polish":
                raise ValueError(f"finding {key!r}: leave preexisting polish out of a verification")
