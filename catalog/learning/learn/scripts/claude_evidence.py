"""Read a selected Claude Code transcript. All byte offsets refer to the original JSONL file."""

import hashlib
import json
import os
import re
import stat
import subprocess
from functools import lru_cache
from pathlib import Path
from uuid import UUID

LIST_OPTIONS = ()

_SENSITIVE = re.compile(
    r"-----BEGIN [\w ]*PRIVATE KEY-----|\bBearer\s+[\w.~/+\-=]{8,}"
    r"|\b(?:sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{16,}|github_pat_[A-Za-z0-9_]{16,})"
    r"|(?:password|passwd|secret|api[_-]?key|access[_-]?token)\s*[\x22']?\s*[:=]\s*\S+",
    re.IGNORECASE,
)
_REMINDER = re.compile(r"<system-reminder>.*?</system-reminder>", re.DOTALL)


def _uuid(value):
    try:
        return str(UUID(value)) if isinstance(value, str) else None
    except ValueError:
        return None


def _safe_path(path):
    path = Path(path)
    if (
        not path.is_absolute()
        or ".." in path.parts
        or path.is_symlink()
        or path.suffix != ".jsonl"
        or _uuid(path.stem) != path.stem
    ):
        raise ValueError(
            "select an absolute, non-symlink Claude CLI session UUID.jsonl file"
        )
    return path


def _open(path):
    file = os.fdopen(
        os.open(
            path,
            os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0),
        ),
        "rb",
    )
    if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
        file.close()
        raise ValueError("select a regular Claude transcript")
    return file


def _scope(row, project):
    cwd = row.get("cwd")
    if not isinstance(cwd, str) or not os.path.isabs(cwd) or "\0" in cwd:
        return False
    try:
        return Path(cwd).resolve().is_relative_to(project)
    except (OSError, RuntimeError, ValueError):
        return False


def _object(raw):
    try:
        value = json.loads(raw)
    except (ValueError, UnicodeError, RecursionError):
        return None
    return value if isinstance(value, dict) else None


def _session_project(path, project):
    # The directory encoding collides for some project names. Confirm from native metadata.
    with _open(path) as stream:
        remaining = 2 * 1024 * 1024
        while remaining:
            raw = stream.readline(remaining)
            remaining -= len(raw)
            if not raw.endswith(b"\n"):
                break
            row = _object(raw)
            if row and row.get("sessionId") == path.stem and row.get("cwd"):
                return _scope(row, project)
    return False


def sessions(project, limit=25, *, config_dir=None, cursor=None):
    project = Path(project).resolve(strict=True)
    if not project.is_dir() or type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("select a project directory and a limit between 1 and 100")
    config_dir = Path(
        config_dir or os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude"
    )
    directory = config_dir / "projects" / re.sub(r"[^A-Za-z0-9-]", "-", str(project))
    if directory.is_symlink():
        raise ValueError("Claude project directory is a symlink")
    candidates = []
    if directory.is_dir():
        for path in directory.glob("*.jsonl"):
            st = path.lstat()
            if stat.S_ISREG(st.st_mode) and _uuid(path.stem) == path.stem:
                candidates.append((st.st_mtime_ns, path))
    candidates.sort(reverse=True)
    selected = []
    try:
        index = int(cursor or 0)
    except (TypeError, ValueError) as error:
        raise ValueError("invalid Claude page cursor") from error
    if index < 0:
        raise ValueError("invalid Claude page cursor")
    while index < len(candidates) and len(selected) < limit:
        modified, path = candidates[index]
        index += 1
        if _session_project(path, project):
            selected.append(
                {"id": path.stem, "rollout": str(path), "updated_at": modified / 1e9}
            )
    return {
        "project": str(project),
        "sessions": selected,
        "next_cursor": str(index) if index < len(candidates) else None,
        "coverage": "Top-level CLI transcripts in the selected project directory with verified cwd. "
        "Listing can change between pages; sidechains and desktop visibility are excluded.",
    }


def _message(row, *, side=False):
    role = row.get("type")
    message = row.get("message")
    if (
        role not in ("user", "assistant")
        or not isinstance(message, dict)
        or (row.get("isSidechain") and not side)
    ):
        return None
    if (
        row.get("isMeta")
        or row.get("isCompactSummary")
        or "toolUseResult" in row
        or message.get("role", role) != role
    ):
        return None
    blocks = message.get("content")
    if isinstance(blocks, str):
        text = blocks
    elif isinstance(blocks, list):
        if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in blocks):
            return None
        text = "\n".join(
            b["text"]
            for b in blocks
            if isinstance(b, dict)
            and b.get("type") == "text"
            and isinstance(b.get("text"), str)
        )
    else:
        return None
    text = _REMINDER.sub("", text).strip()
    if (
        not text
        or text.startswith(("<", "Caveat:", "[Request interrupted"))
        or "<system-reminder" in text
        or _SENSITIVE.search(text)
    ):
        return None
    native_origin = row.get("origin")
    origin = native_origin.get("kind") if isinstance(native_origin, dict) else None
    origin = origin or row.get("turnOrigin")
    if role == "user" and origin not in ("human", None):
        return None
    return role, text, role == "user" and origin == "human"


def _inspect(
    path,
    project,
    budget,
    *,
    start=1,
    end=None,
    collect=False,
    review=False,
    owner=None,
    roots=(),
    physical_side=False,
    linked_ids=(),
):
    owner = owner or path.stem
    calls = {}
    side_nodes = set()
    records = 0
    withheld = 0
    parents = {}
    ancestry = {}
    events = []
    gaps = set()
    versions = set()
    uuid_leaf = None
    outside = False
    bound = False
    used = 0
    digest = hashlib.sha256()
    with _open(path) as stream:
        before = os.fstat(stream.fileno())
        boundary = min(before.st_size, budget)
        for index in range(1, boundary + 1):
            if used == boundary:
                break
            raw = stream.readline(boundary - used)
            offset = used
            used += len(raw)
            digest.update(raw)
            if not raw.endswith(b"\n"):
                gaps.add("incomplete JSONL record")
                break
            records = index
            row = _object(raw)
            if not row:
                gaps.add("malformed record")
                continue
            if row.get("type") == "derived-from":
                for source in row.get("sessions") or []:
                    if isinstance(source, dict):
                        sid = _uuid(source.get("id"))
                        if sid != path.stem:
                            ancestry[sid] = source.get("via")
                continue
            uid = _uuid(row.get("uuid"))
            side = bool(row.get("isSidechain") or physical_side)
            if not uid or "parentUuid" not in row or (side and not review):
                continue
            row_sid = row.get("sessionId")
            copied_side = (
                physical_side
                and row.get("isSidechain") is True
                and row.get("agentId") == path.stem.removeprefix("agent-")
                and isinstance(row_sid, str)
                and row_sid in linked_ids
            )
            if row_sid != owner and not copied_side:
                gaps.add("conflicting or unknown native session identity")
                continue
            if not any(_scope(row, root) for root in roots or (project,)):
                outside = True
                continue
            bound = True
            version = row.get("version")
            if isinstance(version, str) and len(version) <= 80:
                versions.add(version)
            else:
                version = None
            if uid in parents:
                gaps.add("duplicate native UUID in transcript")
                continue
            parent = row.get("parentUuid")
            if (
                parent is None
                and row.get("type") == "system"
                and row.get("subtype") == "compact_boundary"
            ):
                parent = row.get("logicalParentUuid")
            parents[uid] = _uuid(parent) if parent else None
            if side:
                side_nodes.add(uid)
            if not side or physical_side:
                uuid_leaf = uid
            if not collect or index < start or (end is not None and index > end):
                continue
            if review:
                observations, omitted = _observations(row, calls, side)
                withheld += omitted
                for key, role, text, human, clipped in observations:
                    events.append(
                        {
                            "id": hashlib.sha256(
                                ("claude:" + uid + key).encode()
                            ).hexdigest(),
                            "role": role,
                            "text": text,
                            "independent": human and not side,
                            "truncated": clipped,
                            "_uuid": uid,
                            "sidechain": side,
                            "locator": {
                                "path": str(path),
                                "line": index,
                                "start": offset,
                                "end": used,
                                "sha256": hashlib.sha256(raw).hexdigest(),
                                "session_id": row_sid,
                                "physical_owner": owner,
                                "cli_version": version,
                                "uuid": uid,
                            },
                        }
                    )
                continue
            msg = _message(row)
            if not msg:
                continue
            role, text, human = msg
            events.append(
                {
                    "id": hashlib.sha256(("claude:" + uid).encode("ascii")).hexdigest(),
                    "role": role,
                    "text": text[:1000],
                    "truncated": len(text) > 1000,
                    "independent": human,
                    "_uuid": uid,
                    "locator": {
                        "path": str(path),
                        "line": index,
                        "start": offset,
                        "end": used,
                        "sha256": hashlib.sha256(raw).hexdigest(),
                        "session_id": path.stem,
                        "cli_version": version,
                    },
                }
            )
        after = os.fstat(stream.fileno())
        if (after.st_size, after.st_mtime_ns) != (before.st_size, before.st_mtime_ns):
            raise ValueError("Claude transcript changed during preview")
        if used != before.st_size:
            gaps.add("byte limit")
    if not bound and outside and not review:
        raise ValueError("selected Claude transcript is outside the requested project")
    if not bound:
        gaps.add("no verified project and session identity in available prefix")
    if outside:
        gaps.add("record outside selected project")
    active = set()
    node = uuid_leaf
    while node:
        if node in active:
            gaps.add("cyclic parent chain")
            break
        active.add(node)
        if node not in parents:
            gaps.add("unresolved parent UUID")
            break
        node = parents[node]
    return {
        "present": set(parents),
        "parents": parents,
        "side": side_nodes,
        "records": records,
        "withheld": withheld,
        "active": active,
        "events": events,
        "gaps": gaps,
        "versions": versions,
        "ancestry": ancestry,
        "snapshot": {"path": str(path), "bytes": used, "sha256": digest.hexdigest()},
    }


def preview(
    project,
    rollout,
    *,
    max_events=80,
    max_bytes=16 * 1024 * 1024,
    sources=(),
    start_line=1,
    end_line=None,
):
    """Select physical lines in a head transcript. Validate lineage against explicit ancestors.

    Unmarked older user messages can be inspected but cannot confirm an explicit preference.
    Prefixes inherited by a fork keep their native UUID. A second CLI session ID adds no support.
    """
    project = Path(project).resolve(strict=True)
    if (
        not project.is_dir()
        or any(type(n) is not int or n < 1 for n in (max_events, max_bytes, start_line))
        or (
            end_line is not None
            and (type(end_line) is not int or end_line < start_line)
        )
    ):
        raise ValueError(
            "select a project, positive limits and a valid physical line window"
        )
    path = _safe_path(rollout)
    head = _inspect(
        path, project, max_bytes, start=start_line, end=end_line, collect=True
    )
    gaps = head["gaps"]
    snapshots = [head["snapshot"]]
    remaining = max_bytes - head["snapshot"]["bytes"]
    inherited = set()
    supplied = set()
    for filename in sources:
        ancestor = _safe_path(filename)
        if ancestor.stem == path.stem or ancestor.stem in supplied:
            raise ValueError("an ancestor must name a distinct Claude session")
        supplied.add(ancestor.stem)
        earlier = _inspect(ancestor, project, remaining)
        remaining -= earlier["snapshot"]["bytes"]
        snapshots.append(earlier["snapshot"])
        gaps.update(earlier["gaps"])
        shared = head["present"] & earlier["present"]
        if not shared:
            gaps.add(
                "no shared UUID with supplied history; rewind or ancestry is ambiguous"
            )
        inherited.update(shared)
    if set(head["ancestry"]) - supplied:
        gaps.add("derived history has unverified source transcripts")
    complete_origin = not gaps
    retained = []
    for event in head["events"]:
        uid = event.pop("_uuid")
        if uid not in head["active"]:
            continue
        event["independent"] = (
            event["independent"] and complete_origin and uid not in inherited
        )
        if len(retained) == max_events:
            gaps.add("event limit")
            break
        retained.append(event)
    versions = head["versions"]
    return {
        "project": str(project),
        "session_id": path.stem,
        "cli_version": next(iter(versions)) if len(versions) == 1 else None,
        "events": retained,
        "coverage": {
            "status": "partial" if gaps else "complete",
            "gaps": sorted(gaps),
            "bytes_read": max_bytes - remaining,
            "snapshots": snapshots,
            "start_line": start_line,
            "end_line": end_line,
            "projection": "visible main-branch text, native user origin required for independent support",
        },
    }


# Full review keeps observable actions but never tool arguments, result bodies, thinking or request logs.
_TOOL_NAMES = {
    "Agent",
    "Task",
    "Bash",
    "Shell",
    "Read",
    "Write",
    "Edit",
    "MultiEdit",
    "Grep",
    "Glob",
    "WebFetch",
    "WebSearch",
    "ToolSearch",
    "TodoWrite",
    "Skill",
    "TaskCreate",
    "TaskUpdate",
    "TaskList",
    "TaskGet",
    "SendMessage",
    "NotebookEdit",
}
_EMBEDDED = re.compile(
    r"<(pasted_content|tool_result|task-notification|local-command-stdout|system-reminder|attachment|untrusted_text)\b[^>]*>.*?(?:</\1>|$)",
    re.DOTALL | re.IGNORECASE,
)
_PAYLOAD = re.compile(
    r"```.*?(?:```|$)|https?://[^\s)>]+|\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}"
    r"|\b[A-Za-z0-9_+/-]{60,}={0,2}\b|\beyJ[\w-]+\.[\w-]+\.[\w-]+",
    re.DOTALL,
)


def _observations(row, calls, side):
    observations = []
    msg = _message(row, side=side)
    omitted = 0
    if msg:
        role, text, human = msg
        text, embeds = _EMBEDDED.subn("[attachment omitted]", text)
        text, substitutions = _PAYLOAD.subn("[redacted]", text)
        clipped = len(text) > 4000
        observations.append(("", role, text[:4000], human, clipped))
        omitted = int(bool(embeds or substitutions) or clipped)
    message = row.get("message")
    blocks = message.get("content") if isinstance(message, dict) else None
    if not isinstance(blocks, list):
        blocks = []
    if (
        not msg
        and row.get("type") in ("user", "assistant")
        and (
            isinstance(
                (message or {}).get("content") if isinstance(message, dict) else None,
                str,
            )
            or any(isinstance(b, dict) and b.get("type") == "text" for b in blocks)
        )
    ):
        omitted = 1
    for index, b in enumerate(blocks):
        if not isinstance(b, dict):
            continue
        if row.get("type") == "assistant" and b.get("type") == "tool_use":
            native_name = b.get("name")
            name = (
                native_name
                if isinstance(native_name, str) and native_name in _TOOL_NAMES
                else "external tool"
            )
            if isinstance(b.get("id"), str):
                calls[b["id"]] = name
            text = f"{name} requested"
        elif row.get("type") == "user" and b.get("type") == "tool_result":
            ref = b.get("tool_use_id")
            name = (
                calls.get(ref, "unresolved tool")
                if isinstance(ref, str)
                else "unresolved tool"
            )
            text = name + (
                " returned an error"
                if b.get("is_error") is True
                else " returned a result"
            )
            result = row.get("toolUseResult")
            if isinstance(result, dict) and type(result.get("exitCode")) is int:
                text += f" (exit {result['exitCode']})"
        else:
            continue
        observations.append((f"/tool/{index}", "tool", text, False, False))
    return observations, omitted


def _project_roots(project):
    roots = {project}
    try:

        def git(*args):
            return subprocess.check_output(
                ["git", "-C", str(project), *args], stderr=subprocess.DEVNULL, timeout=5
            )

        if (
            Path(
                os.fsdecode(git("rev-parse", "--show-toplevel").rstrip(b"\n"))
            ).resolve()
            == project
        ):
            for field in git("worktree", "list", "--porcelain", "-z").split(b"\0"):
                if field.startswith(b"worktree "):
                    roots.add(Path(os.fsdecode(field[9:])).resolve())
    except (OSError, subprocess.SubprocessError):
        pass
    return sorted(roots)


def inventory(project, *, config_dir=None, app_data=None):
    """Find physical Claude transcripts, project-local relocated copies and missing desktop records.

    Directory names only select candidates. Native cwd gates every review event. A derived source
    stays in inventory even when its owner or a readable transcript is unavailable.
    """
    project = Path(project).resolve(strict=True)
    if not project.is_dir():
        raise ValueError("select a project directory")
    roots = _project_roots(project)
    config = Path(
        config_dir or os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude"
    )
    desktop = (
        Path(app_data or Path.home() / "Library/Application Support/Claude")
        / "claude-code-sessions"
    )
    gaps = set()
    app = {}
    for path in sorted(desktop.glob("*/*/local_*.json")):
        try:
            if not path.is_file() or path.is_symlink():
                continue
            row = _object(path.read_bytes())
        except OSError:
            gaps.add("unreadable desktop metadata")
            continue
        if not row or not any(
            _scope({"cwd": row.get(k)}, rt)
            for k in ("originCwd", "cwd", "worktreePath")
            for rt in roots
        ):
            continue
        historic_worktree = row.get("worktreePath")
        if (
            isinstance(historic_worktree, str)
            and os.path.isabs(historic_worktree)
            and _scope({"cwd": row.get("originCwd")}, project)
        ):
            rt = Path(historic_worktree).resolve()
            if rt not in roots:
                roots.append(rt)
        sid = _uuid(row.get("cliSessionId"))
        key = row.get("sessionId")
        if not sid or not isinstance(key, str):
            gaps.add("project desktop record has incomplete identity")
            continue
        prior = row.get("priorCliSessionIds")
        spawned = row.get("spawnedFrom")
        parent = row.get("forkedFromSessionId") or (
            spawned.get("sessionId") if isinstance(spawned, dict) else None
        )
        app[key] = (
            sid,
            [_uuid(x) for x in prior if _uuid(x)] if isinstance(prior, list) else [],
            parent,
        )
    wanted = set()
    edges = {}
    aliases = {}
    for key, (sid, prior, parent) in app.items():
        chain = [*prior, sid]
        wanted.update(chain)
        aid = _uuid(key.removeprefix("local_"))
        if aid:
            aliases[aid] = sid
        for idx, current in enumerate(chain):
            if idx:
                edges.setdefault(current, set()).add(chain[idx - 1])
            elif parent:
                edges.setdefault(current, set()).add(
                    app[parent][0]
                    if parent in app
                    else str(parent).removeprefix("local_")
                )
    items = []
    prefixes = {re.sub(r"[^A-Za-z0-9-]", "-", str(rt)) for rt in roots}
    stores = {config / "projects"} | {rt / ".claude/projects" for rt in roots}
    for store in sorted(stores):
        if not store.exists():
            continue
        if store.is_symlink():
            gaps.add("skipped symlink Claude store " + str(store))
            continue
        try:
            buckets = sorted(store.iterdir())
        except OSError:
            gaps.add("unreadable Claude store " + str(store))
            continue
        for bucket in buckets:
            if not any(
                bucket.name == k or bucket.name.startswith(k + "-") for k in prefixes
            ):
                continue
            if bucket.is_symlink():
                gaps.add("skipped symlink project bucket " + str(bucket))
                continue
            if not bucket.is_dir():
                continue

            def traversal_error(error):
                gaps.add("unreadable transcript directory " + str(error.filename))

            for current, dirs, files in os.walk(bucket, onerror=traversal_error):
                directory = Path(current)
                parts = directory.relative_to(bucket).parts
                eligible = []
                for sub in sorted(dirs):
                    if (not parts and not _uuid(sub)) or (
                        len(parts) == 1 and sub != "subagents"
                    ):
                        continue
                    subdir = directory / sub
                    if subdir.is_symlink():
                        gaps.add("skipped symlink transcript directory " + str(subdir))
                    else:
                        eligible.append(sub)
                dirs[:] = eligible
                for filename in sorted(files):
                    path = directory / filename
                    if path.suffix != ".jsonl":
                        continue
                    owner = _uuid(parts[0]) if parts else _uuid(path.stem)
                    sub = (
                        len(parts) >= 2
                        and parts[1] == "subagents"
                        and path.stem.startswith("agent-")
                    )
                    journal = (
                        len(parts) >= 3
                        and parts[1:3] == ("subagents", "workflows")
                        and path.name == "journal.jsonl"
                    )
                    kind = (
                        "workflow-journal"
                        if journal
                        else "subagent"
                        if sub
                        else "session"
                        if not parts and owner
                        else "unattributable"
                    )
                    identity = (
                        owner if kind == "session" else "/".join((*parts, path.stem))
                    )
                    entry = {
                        "id": identity,
                        "session_id": owner,
                        "path": str(path),
                        "kind": kind,
                        "ancestry": sorted(edges.get(owner, ())),
                    }
                    if (
                        kind == "unattributable"
                        or path.is_symlink()
                        or not path.is_file()
                    ):
                        entry["gap"] = (
                            "unrecognized or inaccessible transcript candidate"
                        )
                    if kind == "session" and "gap" not in entry:
                        try:
                            entry["attribution"] = (
                                "native-cwd"
                                if any(_session_project(path, rt) for rt in roots)
                                else "unverified"
                            )
                        except (OSError, ValueError):
                            entry["attribution"] = "unverified"
                            entry["gap"] = "unreadable transcript metadata"
                    else:
                        entry["attribution"] = (
                            "derived" if sub or journal else "unverified"
                        )
                    items.append(entry)
    found = {i["session_id"] for i in items if i["kind"] == "session"}
    for sid in sorted(wanted - found):
        items.append(
            {
                "id": sid,
                "session_id": sid,
                "path": None,
                "kind": "missing",
                "gap": "desktop session has no located transcript",
                "ancestry": sorted(edges.get(sid, ())),
            }
        )
    repeated = {}
    for row in items:
        repeated.setdefault(row["id"], []).append(row)
    for copies in repeated.values():
        if len(copies) > 1:
            for row in copies:
                row["duplicate_location"] = True
                row["id"] += (
                    "@" + hashlib.sha256(str(row["path"]).encode()).hexdigest()[:12]
                )
    return {
        "project": str(project),
        "roots": [str(rt) for rt in roots],
        "items": items,
        "aliases": aliases,
        "gaps": sorted(gaps),
    }


@lru_cache(maxsize=64)
def _ancestor_ids(path, owner, roots, size, mtime):
    result = _inspect(path, roots[0], size, owner=owner, roots=roots)
    return result["present"], result["ancestry"], result["gaps"]


def _review_journal(item, project, inventory):
    path = Path(item["path"])
    events = []
    gaps = set()
    parents = [
        r
        for r in inventory["items"]
        if r["kind"] == "session"
        and r["session_id"] == item["session_id"]
        and r.get("attribution") == "native-cwd"
        and r["path"]
        and path.is_relative_to(Path(r["path"]).with_suffix(""))
    ]
    records = used = 0
    digest = hashlib.sha256()
    if not parents:
        gaps.add("workflow journal has no verified physical owner")
    else:
        try:
            with _open(path) as stream:
                before = os.fstat(stream.fileno())
                for records, raw in enumerate(stream, 1):
                    offset = used
                    used += len(raw)
                    digest.update(raw)
                    row = _object(raw)
                    if not raw.endswith(b"\n") or row is None:
                        gaps.add("malformed workflow record")
                        continue
                    kind = row.get("type")
                    if kind not in ("launched", "started", "result"):
                        gaps.add("unknown workflow record type")
                        continue
                    checksum = hashlib.sha256(raw).hexdigest()
                    events.append(
                        {
                            "id": hashlib.sha256(
                                ("claude-workflow:" + checksum).encode()
                            ).hexdigest(),
                            "role": "tool",
                            "text": "workflow "
                            + ("returned a result" if kind == "result" else kind),
                            "independent": False,
                            "branch": "derived-sidechain",
                            "sidechain": True,
                            "truncated": False,
                            "locator": {
                                "path": str(path),
                                "line": records,
                                "start": offset,
                                "end": used,
                                "sha256": checksum,
                                "session_id": item["session_id"],
                            },
                        }
                    )
                after = os.fstat(stream.fileno())
                if (before.st_size, before.st_mtime_ns) != (
                    after.st_size,
                    after.st_mtime_ns,
                ):
                    gaps.add("workflow journal changed during review")
        except (OSError, ValueError) as error:
            gaps.add(str(error))
    return {
        "project": str(project),
        "session_id": item["session_id"],
        "events": events,
        "coverage": {
            "status": "partial" if gaps else "complete",
            "gaps": sorted(gaps),
            "records": records,
            "withheld_or_shortened_messages": 0,
            "snapshots": [
                {"path": str(path), "bytes": used, "sha256": digest.hexdigest()}
            ]
            if records
            else [],
            "projection": "workflow status only; result bodies and task payloads omitted",
        },
    }


def review_session(project, item, inventory):
    """Review every physical record. Abandoned branches, subagents and inherited copies remain observable."""
    project = Path(project).resolve(strict=True)
    if str(project) != inventory.get("project") or item not in inventory["items"]:
        raise ValueError("select a physical item from this project's inventory")
    if item["kind"] == "workflow-journal" and not item.get("gap"):
        return _review_journal(item, project, inventory)
    roots = tuple(Path(rt) for rt in inventory["roots"])
    gaps = set()
    events = []
    snap = None
    records = withheld = 0
    if item.get("gap"):
        gaps.add(item["gap"])
    else:
        try:
            path = Path(item["path"])
            head = _inspect(
                path,
                project,
                path.stat().st_size,
                collect=True,
                review=True,
                roots=roots,
                owner=item["session_id"],
                physical_side=item["kind"] == "subagent",
                linked_ids={
                    entry["session_id"]
                    for entry in inventory["items"]
                    if entry["kind"] == "session"
                },
            )
            gaps.update(head["gaps"])
            if item.get("duplicate_location"):
                gaps.add("multiple physical sources carry this native identity")
            snap, records, withheld = (
                head["snapshot"],
                head["records"],
                head["withheld"],
            )
            inherited = set()
            if item["kind"] == "session":
                ancestor_sources = {}
                for entry in inventory["items"]:
                    if entry["kind"] == "session":
                        ancestor_sources.setdefault(entry["session_id"], []).append(
                            entry
                        )
                pending = list(set(item["ancestry"]) | set(head["ancestry"]))
                seen = {item["session_id"]}
                while pending:
                    raw_id = pending.pop()
                    sid = (
                        inventory["aliases"].get(raw_id, raw_id)
                        if raw_id not in ancestor_sources
                        else raw_id
                    )
                    if sid in seen:
                        continue
                    seen.add(sid)
                    candidates = ancestor_sources.get(sid, [])
                    if len(candidates) != 1 or candidates[0].get("gap"):
                        gaps.add("unresolved ancestor transcript")
                        continue
                    base = candidates[0]
                    earlier_path = Path(base["path"])
                    st = earlier_path.stat()
                    native, older, issues = _ancestor_ids(
                        earlier_path, sid, roots, st.st_size, st.st_mtime_ns
                    )
                    inherited.update(native)
                    gaps.update(issues)
                    if not (head["present"] & native) and sid in {
                        inventory["aliases"].get(x, x) for x in item["ancestry"]
                    } | set(head["ancestry"]):
                        gaps.add(
                            "declared parent shares no native UUID; independent origin is uncertain"
                        )
                    pending.extend(set(base["ancestry"]) | set(older))
            anchors = {
                e["_uuid"]: e["id"] for e in head["events"] if e["role"] == "user"
            }
            for e in head["events"]:
                uid = e.pop("_uuid")
                node = uid
                followed = set()
                while node and node not in anchors and node not in followed:
                    followed.add(node)
                    node = head["parents"].get(node)
                anchor = anchors.get(node)
                anchors.update(dict.fromkeys(followed, anchor))
                e["task_id"] = anchor
                disposition = (
                    "copied-sidechain"
                    if e["sidechain"]
                    and e["locator"]["session_id"] != item["session_id"]
                    else "derived-sidechain"
                    if e["sidechain"]
                    else "inherited"
                    if uid in inherited
                    else "abandoned-branch"
                    if uid not in head["active"]
                    else "active"
                )
                e["branch"] = disposition
                e["independent"] = (
                    e["independent"] and disposition == "active" and not gaps
                )
                events.append(e)
        except (OSError, ValueError) as error:
            gaps.add(str(error))
    return {
        "project": str(project),
        "session_id": item["session_id"],
        "events": events,
        "coverage": {
            "status": "partial" if gaps else "complete",
            "gaps": sorted(gaps),
            "records": records,
            "snapshots": [snap] if snap else [],
            "withheld_or_shortened_messages": withheld,
            "projection": "physical visible messages and tool statuses; tool payloads, hidden reasoning, request logs and sensitive text omitted",
        },
    }
