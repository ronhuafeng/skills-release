"""Project inputs, ordered audit steps and the evidence passed between roles."""

import os
import re
from pathlib import Path

SEVERITIES = ("blocks-task", "misleads", "costs-effort", "polish")


def _fields(value, names, label, *, allow_extra=False):
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be an object")
    lookup = {key.lower(): key for key in names.split()}
    fields = {}
    for key, item in value.items():
        canonical = lookup.get(key.lower())
        if canonical:
            fields[canonical] = item
        elif not allow_extra:
            raise ValueError(f"{label}: unknown field {key!r}")
    return fields


def _text(value, label):
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError(f"{label} must be a string")
    return value


def _array(value, label):
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError(f"{label} must be an array")
    return value


def _text_array(value, key, *, distinct=False):
    values = [_text(item, key) for item in _array(value, key)]
    if distinct and (not all(s.strip() for s in values) or len(set(values)) != len(values)):
        raise ValueError(f"{key} must contain distinct, nonempty values")
    return values


def _widths(value):
    widths = _array(value, "widths")
    if any(type(w) is not int or not 0 < w < 2**63 for w in widths):
        raise ValueError("invalid width: expected a positive integer")
    if len(set(widths)) != len(widths):
        raise ValueError("duplicate width")
    return widths


def validate_profile(profile):
    fields = _fields(
        profile, "browser widths groups sources rules readPaths writePaths gates network capture", "profile"
    )
    browser = _text(fields.get("browser"), "browser")
    widths = _widths(fields.get("widths"))
    groups = _array(fields.get("groups"), "groups")
    if not browser.strip() or not widths or not groups:
        raise ValueError("profile requires browser instructions, widths and groups")
    out = {"browser": browser, "widths": widths, "groups": []}
    seen = set()
    for value in groups:
        group = _fields(value, "key entries states operations sources owns", "group")
        key = _text(group.get("key"), "group.key")
        entries = _text_array(group.get("entries"), "entries", distinct=True)
        states = _text_array(group.get("states"), "states", distinct=True)
        operations = _text(group.get("operations"), "operations")
        if (
            not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", key)
            or key in seen
            or not entries
            or not states
            or not operations.strip()
        ):
            raise ValueError(
                f"group {key!r} requires a unique key, entries, states and allowed operations"
            )
        seen.add(key)
        sources = _text_array(group.get("sources"), "sources")
        owns = _text_array(group.get("owns"), "owns", distinct=True)
        group = {"key": key, "entries": entries, "states": states, "operations": operations}
        if sources:
            group["sources"] = sources
        if owns:
            # Path or source fragments that route a coverage finding to this group in the next problem list.
            group["owns"] = owns
        out["groups"].append(group)
    for key in ("sources", "rules", "readPaths", "writePaths", "gates"):
        values = _text_array(fields.get(key), key, distinct=key in ("readPaths", "writePaths", "gates"))
        if values:
            out[key] = values
    if fields.get("capture") is not None:
        # Settings for the bundled capture script, used when the project names no browser tool.
        out["capture"] = _fields(
            fields["capture"], "base login submitAllow selectors peers", "capture"
        )
    if "peers" in out.get("capture", {}):
        peers = out["capture"]["peers"]
        if not isinstance(peers, dict) or not peers or any(
            not name.strip() or not isinstance(selector, str) or not selector.strip()
            for name, selector in peers.items()
        ):
            raise ValueError("capture.peers requires named CSS selectors")
    if fields.get("network") is not None:
        network = _fields(fields["network"], "enabled allow_local_binding domains", "network")
        result = {}
        for key in ("enabled", "allow_local_binding"):
            if network.get(key) is not None:
                if not isinstance(network[key], bool):
                    raise ValueError(f"network.{key} must be a boolean")
                result[key] = network[key]
        domains = network.get("domains")
        if domains is not None:
            if not isinstance(domains, dict):
                raise ValueError("network.domains must be an object")
            for host, rule in domains.items():
                if not host.strip() or re.search(r"[/@ \t\n]", host) or rule not in ("allow", "deny"):
                    raise ValueError(
                        f"network.domains requires host patterns with an allow or deny rule: {host!r}"
                    )
            if domains:
                result["domains"] = domains
        if result or domains is not None:
            out["network"] = result
    return out


def issue_fields(row):
    """Access the contracted issue fields while keeping the entire original row for the agent."""
    fields = _fields(row, "id group severity problem decision widths", "problem", allow_extra=True)
    return {k: _widths(v) if k == "widths" else _text(v, k) for k, v in fields.items()}


def parse_issues(rows, profile, fix):
    if not isinstance(rows, list):
        raise ValueError("problems must be an array")
    keys = {group["key"] for group in profile["groups"]}
    seen = set()
    for index, raw in enumerate(rows, 1):
        fields = issue_fields(raw)
        issue_id = fields.get("id", "")
        if (
            not issue_id.strip()
            or issue_id in seen
            or fields.get("group") not in keys
            or not fields.get("problem", "").strip()
        ):
            raise ValueError(
                f"problem {index} ({issue_id!r}): expected unique id, known group and nonempty problem"
            )
        if fix and (fields.get("severity") not in SEVERITIES or not fields.get("decision", "").strip()):
            raise ValueError(
                f"problem {issue_id!r}: fix requires a supported severity and a chosen decision"
            )
        seen.add(issue_id)
    return rows


def selected_groups(groups, selector):
    if not selector:
        return groups
    keys = selector.split(",")
    _text_array(keys, "groups", distinct=True)
    selected = [group for group in groups if group["key"] in keys]
    if len(selected) != len(keys):
        raise ValueError(f"unknown group in {selector!r}")
    return selected


def writable_dirs(repo, paths):
    if not paths:
        raise ValueError("fix requires writePaths naming the application directories")
    repo = Path(repo).resolve(strict=True)
    roots = []
    for path in paths:
        # Normalize lexical '..' as the original project-relative path contract does.
        local = Path(os.path.normpath(path))
        if not path or local.is_absolute() or local.parts[:1] == ("..",):
            raise ValueError(f"writePaths must be relative to repo: {path!r}")
        try:
            target = (repo / local).resolve(strict=True)
        except RuntimeError as error:  # Path.resolve on Python 3.11–3.12 uses RuntimeError for a loop.
            raise ValueError(f"cannot resolve write path: {path!r}") from error
        if not target.is_relative_to(repo):
            raise ValueError(f"write path outside repo: {path!r}")
        if not target.is_dir():
            raise ValueError(f"write path is not a directory: {path}")
        roots.append(str(target))
    return roots


def step_key(step):
    return ".".join(step[k] for k in ("role", "group", "pass") if step.get(k))


def build_plan(mode, groups, issues):
    if mode == "review":
        return [{"role": "review", "group": g["key"]} for g in groups] + [{"role": "coverage"}]
    if mode not in ("fix", "verify"):
        raise ValueError(f"invalid mode {mode!r}")
    fields = [issue_fields(row) for row in issues]
    fixes, verifies = [], []
    for group in groups:
        key = group["key"]
        assigned = [row for row in fields if row["group"] == key]
        if not assigned:
            continue
        if mode == "fix":
            batches = {"main": [], "polish": []}
            for row in assigned:
                batch = "polish" if row["severity"] == "polish" else "main"
                batches[batch].append(row["id"])
            for batch, ids in batches.items():
                if ids:
                    fixes.append({"role": "fix", "group": key, "pass": batch, "ids": ids})
        verifies.append({"role": "verify", "group": key, "ids": [row["id"] for row in assigned]})
    return fixes + verifies


def coverage_handoff(out, reviews):
    groups = []
    for review in reviews:
        group = {"group": review["group"], "visits": [], "gaps": []}
        groups.append(group)
        if review.get("error") or not isinstance(review.get("result"), dict):
            group["unavailable"] = review.get("error") or "missing review result"
            continue
        result = review["result"]
        key = step_key(review)
        for i, reason in enumerate(result.get("notCovered", []), 1):
            group["gaps"].append({"id": f"{key}:gap:{i}", "reason": reason})
        for i, page in enumerate(result.get("pagesOpened", []), 1):
            visit = f"{key}:visit:{i}"
            checks = [
                dict(check, artifact=str(Path(out) / review["evidenceDir"] / check["artifact"]))
                for check in page["checks"]
            ]
            group["visits"].append(
                {"id": visit, "path": page["path"], "state": page["state"], "checks": checks}
            )
            for gap in page.get("widthGaps", []):
                group["gaps"].append({"id": f"{visit}:width:{gap['width']}", "visit": visit, **gap})
    return groups


def check_coverage_handoff(reviews, coverage, require_resolved=True):
    result = coverage["result"]
    if not isinstance(result.get("gapResolutions"), list):
        raise ValueError("gapResolutions must be an array")
    handoff = coverage_handoff("", reviews)
    visits = {visit["id"]: visit["checks"] for group in handoff for visit in group["visits"]}
    for i, visit in enumerate(result.get("pagesOpened", []), 1):
        visits[f"coverage:visit:{i}"] = visit["checks"]
    errors = []
    rows = {}
    for row in result["gapResolutions"]:
        if row["id"] in rows:
            errors.append(f"duplicate resolution for gap {row['id']!r}")
        rows[row["id"]] = row
    for group in handoff:
        for gap in group["gaps"]:
            key = gap["id"]
            row = rows.pop(key, None)
            if row is None:
                errors.append(f"missing disposition for coverage gap {key!r} ({gap['reason']})")
            elif not row["detail"].strip():
                errors.append(f"coverage gap {key!r} lacks an observed outcome or explanation")
            elif not row["visit"]:
                if require_resolved:
                    errors.append(f"coverage gap {key!r} unresolved: {row['detail']}")
            elif not visits.get(row["visit"]):
                errors.append(f"coverage gap {key!r} cites unknown or unobserved visit {row['visit']!r}")
            elif "width" in gap and not any(c["width"] == gap["width"] for c in visits[row["visit"]]):
                errors.append(
                    f"coverage gap {key!r} cites visit {row['visit']!r} without evidence at {gap['width']} px"
                )
    errors.extend(f"resolution for unknown coverage gap {key!r}" for key in rows)
    if errors:
        raise ValueError("\n".join(errors))


def summarize(report):
    counts = dict.fromkeys(("findings", "passed", "stillOpen", "unverifiable", "notFixed"), 0)
    report["counts"] = counts
    seen = {
        issue_id: "original problem list" for step in report["steps"] for issue_id in step.get("ids", [])
    }
    statuses = {
        "passed": "passed",
        "still-open": "stillOpen",
        "unverifiable": "unverifiable",
        "not-fixed": "notFixed",
    }
    for step in report["steps"]:
        if step.get("error"):
            report["status"] = "incomplete"
            if step["role"] == "verify":
                counts["unverifiable"] += len(step.get("ids", []))
            continue
        result = step["result"]
        for finding in result.get("findings", []) + result.get("newFindings", []):
            key = finding["id"]
            if key in seen:
                report.setdefault("errors", []).append(
                    f"duplicate finding id {key!r} in {seen[key]} and {step_key(step)}"
                )
            seen[key] = step_key(step)
            counts["findings"] += 1
        if step["role"] == "coverage" and (
            result["notCovered"] or any(p["widthGaps"] for p in result["pagesOpened"])
        ):
            report["status"] = "incomplete"
        for item in result.get("items", []):
            status = item["status"]
            if status in statuses:
                counts[statuses[status]] += 1
            if status == "unverifiable":
                report["status"] = "incomplete"
    if report.get("errors"):
        report["status"] = "incomplete"
