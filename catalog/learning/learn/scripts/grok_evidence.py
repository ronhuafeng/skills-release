"""Local, read-only discovery and evidence preview for Grok Build chat format 1."""

import hashlib
import json
import os
import re
import stat
from pathlib import Path
from urllib.parse import quote, unquote

LIST_OPTIONS = ("titles",)

_SUMMARY_LIMIT = 1024 * 1024
_QUERY = re.compile(r"<user_query>(.*?)</user_query>", re.DOTALL)
_CONTEXT = re.compile(
    r"<(system-reminder|user_info|rules)(?:\s[^>]*)?>.*?</\1>", re.DOTALL
)
_SENSITIVE = re.compile(
    r"-----BEGIN [\w ]*PRIVATE KEY-----|\bBearer\s+[\w.~/+\-=]{8,}"
    r"|\b(?:sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{16,}|github_pat_[A-Za-z0-9_]{16,})"
    r"|(?:password|passwd|secret|api[_-]?key|access[_-]?token)\s*[\x22']?\s*[:=]\s*\S+",
    re.IGNORECASE,
)


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _regular(path):
    if not path.is_absolute() or ".." in path.parts or path.is_symlink():
        raise ValueError("select an absolute non-symlink Grok source")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    fd = os.open(path, flags)
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        raise ValueError("select a regular Grok source file")
    return os.fdopen(fd, "rb")


def _fingerprint(st):
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)


class _OtherProject(ValueError):
    pass


def _summary(directory, project):
    if directory.is_symlink() or directory.parent.is_symlink():
        raise ValueError("Grok session directories must not be symlinks")
    path = directory / "summary.json"
    with _regular(path) as stream:
        before = _fingerprint(os.fstat(stream.fileno()))
        data = stream.read(_SUMMARY_LIMIT + 1)
        if _fingerprint(os.fstat(stream.fileno())) != before:
            raise ValueError("Grok session metadata changed during preview")
    if len(data) > _SUMMARY_LIMIT:
        raise ValueError("Grok summary exceeds the metadata limit")
    try:
        summary = json.loads(data)
    except (ValueError, UnicodeError, RecursionError):
        raise ValueError("malformed Grok session summary") from None
    info = summary.get("info") if isinstance(summary, dict) else None
    if not isinstance(info, dict) or info.get("id") != directory.name:
        raise ValueError("Grok session directory and native session identity disagree")
    cwd = info.get("cwd")
    if not isinstance(cwd, str) or not Path(cwd).is_absolute():
        raise ValueError("Grok session has no absolute working directory")
    native_cwd = Path(cwd).resolve()
    if Path(unquote(directory.parent.name)) != Path(cwd):
        raise ValueError("Grok session bucket and native working directory disagree")
    if native_cwd != project:
        owner = summary.get("git_root_dir")
        if not native_cwd.is_relative_to(project):
            raise _OtherProject("Grok session belongs to another project")
        if not isinstance(owner, str) or not Path(owner).is_absolute():
            raise ValueError("cannot attribute nested Grok session to this project")
        if Path(owner).resolve() != project:
            raise _OtherProject("Grok session belongs to another project")
    return summary, before


def _derived(summary):
    kind = summary.get("session_kind")
    return kind not in (None, "interactive", "tui") or any(
        summary.get(key) or summary["info"].get(key)
        for key in (
            "parent_session_id",
            "forked_from",
            "forked_from_session_id",
            "parent_agent_id",
        )
    )


def inventory(project, *, home=None):
    """Inventory local native metadata for all session kinds, including nested CWDs."""
    project = Path(project).resolve(strict=True)
    if not project.is_dir():
        raise ValueError("select a Grok project directory")
    root = Path(home or os.environ.get("GROK_HOME") or Path.home() / ".grok").resolve()
    buckets = root / "sessions"
    items, gaps = [], []
    if not buckets.exists() or buckets.is_symlink():
        return {"items": [], "gaps": ["native Grok session store unavailable"]}
    for bucket in sorted(buckets.iterdir()):
        cwd = Path(unquote(bucket.name))
        if not cwd.is_relative_to(project) or ".." in cwd.parts:
            continue
        if not cwd.resolve().is_relative_to(project):
            continue
        if bucket.is_symlink() or not bucket.is_dir():
            gaps.append(f"unavailable Grok session bucket: {bucket.name}")
            continue
        try:
            directories = sorted(bucket.iterdir())
        except OSError as exc:
            gaps.append(f"cannot enumerate Grok bucket {bucket.name}: {exc}")
            continue
        for directory in directories:
            if not directory.is_symlink() and not directory.is_dir():
                continue
            row = {
                "id": directory.name,
                "kind": "unknown",
                "path": None,
                "cwd": str(cwd),
            }
            try:
                s, _ = _summary(directory, project)
                kind = s.get("session_kind") or "interactive"
                row["kind"] = kind if isinstance(kind, str) else "unknown"
                row["derived"] = _derived(s)
                row["parent_id"] = s.get("parent_session_id") or s["info"].get(
                    "parent_session_id"
                )
                chat = directory / "chat_history.jsonl"
                if not stat.S_ISREG(chat.lstat().st_mode):
                    raise ValueError("not a regular Grok chat file")
                row["path"] = str(chat)
                if (
                    type(s.get("chat_format_version")) is not int
                    or s["chat_format_version"] != 1
                ):
                    raise ValueError("unsupported Grok chat format")
            except _OtherProject:
                continue
            except (ValueError, OSError) as exc:
                row["gap"] = str(exc)
                gaps.append(f"{directory.name}: {exc}")
            items.append(row)
    return {"items": items, "gaps": gaps}


def sessions(project, limit=10, *, cursor=None, titles=False, home=None):
    """List metadata for interactive sessions in the selected directory's native bucket."""
    project = Path(project).resolve(strict=True)
    if not project.is_dir() or type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("select a project directory and a limit between 1 and 100")
    root = Path(home or os.environ.get("GROK_HOME") or Path.home() / ".grok").resolve()
    bucket = root / "sessions" / quote(str(project), safe="")
    if bucket.is_symlink() or bucket.parent.is_symlink():
        raise ValueError("the native Grok project bucket must not be a symlink")
    rows = []
    gaps = 0
    for directory in bucket.iterdir() if bucket.exists() else ():
        if directory.is_symlink() or not directory.is_dir():
            continue
        try:
            summary, _ = _summary(directory, project)
            chat = directory / "chat_history.jsonl"
            if not stat.S_ISREG(chat.lstat().st_mode):
                raise ValueError("invalid Grok transcript")
            if _derived(summary):
                continue
            updated = summary.get("updated_at")
            row = {
                "id": directory.name,
                "rollout": str(chat),
                "updated_at": updated if isinstance(updated, str) else None,
            }
            if titles and isinstance(summary.get("generated_title"), str):
                row["title"] = summary["generated_title"]
            rows.append(row)
        except (OSError, ValueError):
            gaps += 1
    rows.sort(key=lambda row: (row["updated_at"] or "", row["id"]), reverse=True)
    if cursor is not None:
        offset = next(
            (i + 1 for i, row in enumerate(rows) if row["id"] == cursor), None
        )
        if offset is None:
            raise ValueError("the Grok session cursor is missing in this project")
        rows = rows[offset:]
    return {
        "project": str(project),
        "sessions": rows[:limit],
        "next_cursor": rows[limit - 1]["id"] if len(rows) > limit else None,
        "coverage": {
            "scope": "interactive sessions in the exact working directory",
            "unreadable_summaries": gaps,
        },
    }


def _text(record):
    content = record.get("content")
    if isinstance(content, list):
        content = "\n".join(
            block["text"]
            for block in content
            if isinstance(block, dict)
            and block.get("type") == "text"
            and isinstance(block.get("text"), str)
        )
    return content if isinstance(content, str) else ""


def _visible(record):
    role = record.get("type")
    if role not in ("user", "assistant") or record.get("synthetic_reason") is not None:
        return None
    content = _text(record)
    if role == "user":
        index = record.get("prompt_index")
        if type(index) is not int or index < 0:
            return None
        # Native messages can carry resource rules outside the query and generated
        # reminders within it. Neither is a user's teaching.
        cleaned = _CONTEXT.sub("", content)
        queries = _QUERY.findall(cleaned)
        if len(queries) != 1 or re.search(
            r"</?(?:system-reminder|user_info|rules)(?:\s|>)", cleaned
        ):
            return None
        content = queries[0]
    content = content.strip()
    if not content or _SENSITIVE.search(content):
        return None
    return role, content


def _review_visible(record, derived, calls):
    """Return attributable text or a typed receipt without tool arguments or stdout."""
    role = record["type"]
    if role == "assistant" and isinstance(record.get("tool_calls"), list):
        for call in record["tool_calls"]:
            if isinstance(call, dict) and isinstance(call.get("id"), str):
                name = call.get("name")
                if isinstance(name, str) and re.fullmatch(
                    r"[A-Za-z0-9_.-]{1,96}", name
                ):
                    calls[call["id"]] = name
    if role == "tool_result":
        call_id = record.get("tool_call_id")
        name = calls.get(call_id) if isinstance(call_id, str) else None
        output = record.get("content")
        status = "result recorded; outcome unverified"
        if isinstance(output, str):
            if name == "run_terminal_command":
                match = re.match(r"^exit: (-?[0-9]{1,10})(?:\r?\n|$)", output)
                if match:
                    status = f"process exit code {match[1]}"
            elif name == "workflow":
                if output.startswith("Smoke check passed for workflow "):
                    status = "workflow smoke check passed"
                elif output.startswith("Tool `workflow` failed:"):
                    status = "workflow tool reported failure"
            elif name == "get_command_or_subagent_output" and output.startswith(
                "=== Task "
            ):
                header = output.split("\nOutput:", 1)[0].splitlines()[:8]
                for field in header:
                    match = re.fullmatch(
                        r"Status: (failed|completed|running|cancelled)", field
                    )
                    if match:
                        status = f"reported task status {match[1]}"
                        break
        return "tool", f"{name or 'uncorrelated tool'}: {status}"
    if role == "user" and record.get("synthetic_reason") is not None:
        return "automation", "Native synthetic context or reminder."
    visible = _visible(record)
    if visible is not None:
        role, text = visible
        return ("automation" if role == "user" and derived else role), text
    if role == "user" and type(record.get("prompt_index")) is int:
        content = _text(record)
        queries = _QUERY.findall(content)
        if len(queries) == 1 and not _CONTEXT.sub("", queries[0]).strip():
            return "automation", "Query contains only injected context."
        if derived and not queries:
            # A delegated prompt may embed instructions, diffs and earlier conversation.
            # Keep its explicitly delimited objective separate from that runtime material.
            objective = re.search(
                r"(?ms)^OBJECTIVE:[ \t]*\n(.+?)(?=\n(?:[A-Z_]{3,}:[ \t]*\n|<background_context>|---[ \t]*\n)|\Z)",
                content,
            )
            if objective and not _SENSITIVE.search(objective[1]):
                return "automation", "Delegated objective: " + objective[1].strip()
        return (
            "automation" if derived else "unattributed",
            "Input has no safely attributable user text.",
        )
    return None


def _shared_prefix(chat, project, parent_id, manifest):
    parents = [p for p in manifest["items"] if p["id"] == parent_id and p["path"]]
    if len(parents) != 1:
        raise ValueError("Grok parent session unavailable or ambiguous")
    parent = Path(parents[0]["path"])
    if parent == chat or parent.name != "chat_history.jsonl":
        raise ValueError("invalid Grok parent session")
    s, metadata = _summary(parent.parent, project)
    if s["info"]["id"] != parent_id or s.get("chat_format_version") != 1:
        raise ValueError("unverified Grok parent session identity or format")
    count = 0
    with _regular(chat) as child, _regular(parent) as original:
        before = _fingerprint(os.fstat(original.fileno()))
        for left, right in zip(child, original):
            if left != right:
                break
            count += 1
        if (
            _fingerprint(parent.lstat()) != before
            or _fingerprint((parent.parent / "summary.json").lstat()) != metadata
        ):
            raise ValueError("Grok parent changed during comparison")
    return count, str(parent)


def review_session(project, item, inventory):
    """Read every physical record and retain each safe observation with native provenance."""
    if item not in inventory["items"]:
        raise ValueError("select an item from this inventory")
    if item.get("gap") or not item.get("path"):
        return {
            "events": [],
            "coverage": {
                "status": "unavailable",
                "gaps": [item.get("gap") or "missing Grok chat"],
            },
        }
    chat = Path(item["path"])
    if chat.parent.name != item["id"]:
        raise ValueError("Grok inventory identity disagrees with the selected chat")
    return _read(project, chat, full=True, manifest=inventory)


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
    """Preview original physical lines; omit tools, reasoning and injected prompt context."""
    return _read(
        project,
        rollout,
        max_events=max_events,
        max_bytes=max_bytes,
        sources=sources,
        start_line=start_line,
        end_line=end_line,
    )


def _read(
    project,
    rollout,
    *,
    max_events=None,
    max_bytes=None,
    sources=(),
    start_line=1,
    end_line=None,
    full=False,
    manifest=None,
):
    project = Path(project).resolve(strict=True)
    chat = Path(rollout)
    if (
        not project.is_dir()
        or chat.name != "chat_history.jsonl"
        or not chat.is_absolute()
        or ".." in chat.parts
        or sources
    ):
        raise ValueError(
            "select one absolute native Grok chat_history.jsonl and one project"
        )
    if not full and (
        any(type(n) is not int or n < 1 for n in (max_events, max_bytes, start_line))
        or (
            end_line is not None
            and (type(end_line) is not int or end_line < start_line)
        )
    ):
        raise ValueError("invalid Grok preview bounds")
    summary, metadata = _summary(chat.parent, project)
    if (
        type(summary.get("chat_format_version")) is not int
        or summary["chat_format_version"] != 1
    ):
        raise ValueError("unsupported Grok chat format; expected version 1")
    sid = summary["info"]["id"]
    version = summary.get("cli_version") or summary.get("grok_version")
    if not isinstance(version, str):
        version = None
    derived = _derived(summary)
    gaps = (
        ["session is derived, automated or of unknown origin"]
        if derived and not full
        else []
    )
    if full and summary.get("session_kind") not in (
        None,
        "interactive",
        "tui",
        "subagent",
        "subagent_resume",
        "headless",
    ):
        gaps.append("unknown Grok session kind; origin not established")
    omitted = {"filtered": 0, "malformed": 0, "duplicate": 0}
    events = []
    seen = {}
    prefix = hashlib.sha256()
    consumed = 0
    number = 0
    calls = {}
    record_types = {}
    inherited = 0
    parent_path = None
    parent_id = summary.get("parent_session_id") or summary["info"].get(
        "parent_session_id"
    )
    with _regular(chat) as stream:
        before = _fingerprint(os.fstat(stream.fileno()))
        if full and parent_id:
            try:
                inherited, parent_path = _shared_prefix(
                    chat, project, parent_id, manifest
                )
                if not inherited:
                    gaps.append("declared Grok parent has no verified shared prefix")
            except (OSError, ValueError) as exc:
                gaps.append(str(exc))
        while end_line is None or number < end_line:
            left = -1 if full else max_bytes - consumed
            if left == 0:
                if before[2] > consumed:
                    gaps.append("byte limit")
                break
            raw = stream.readline(left)
            if not raw:
                break
            number += 1
            start = consumed
            consumed += len(raw)
            prefix.update(raw)
            if not raw.endswith(b"\n"):
                gaps.append(
                    "byte limit" if consumed < before[2] else "incomplete last record"
                )
                break
            if number < start_line:
                continue
            try:
                record = json.loads(raw)
            except (ValueError, UnicodeError, RecursionError):
                record = None
            if not isinstance(record, dict) or not isinstance(record.get("type"), str):
                omitted["malformed"] += 1
                if omitted["malformed"] <= 3:
                    gaps.append(f"malformed Grok record at line {number}")
                continue
            record_type = record["type"]
            record_types[record_type] = record_types.get(record_type, 0) + 1
            if (
                full
                and record_type
                not in ("user", "assistant", "tool_result", "reasoning", "system")
                and record_types[record_type] == 1
            ):
                gaps.append(f"unsupported Grok record type at line {number}")
            visible = (
                _review_visible(record, derived, calls) if full else _visible(record)
            )
            if visible is None:
                omitted["filtered"] += 1
                continue
            role, text = visible
            identity_role = role
            if full and role == "automation" and _visible(record) is not None:
                identity_role = "user"
            # A prompt index belongs to its native session. Derived sessions
            # stay ineligible even when their local records look identical.
            event_id = _digest(
                json.dumps(
                    [
                        "grok",
                        parent_id if number <= inherited else sid,
                        identity_role,
                        record.get("prompt_index"),
                        text,
                    ]
                    + ([number] if full and identity_role != "user" else [])
                ).encode()
            )
            duplicate = event_id in seen
            if duplicate:
                omitted["duplicate"] += 1
                if not full:
                    continue
            if not full and len(events) >= max_events:
                gaps.append("event limit")
                break
            original_line = seen.setdefault(event_id, number)
            events.append(
                {
                    "id": event_id,
                    "role": role,
                    "text": text if full else text[:1000],
                    "truncated": not full and len(text) > 1000,
                    "independent": not derived and role == "user" and not duplicate,
                    "locator": {
                        "path": str(chat),
                        "line": number,
                        "start": start,
                        "end": consumed,
                        "sha256": _digest(raw),
                        "session_id": sid,
                        "cli_version": version,
                    },
                }
            )
            if duplicate:
                events[-1]["duplicate_of_line"] = original_line
            if number <= inherited:
                events[-1]["inherited_from"] = {
                    "path": parent_path,
                    "line": number,
                    "session_id": parent_id,
                }
        if (
            _fingerprint(os.fstat(stream.fileno())) != before
            or _fingerprint(chat.lstat()) != before
            or _fingerprint((chat.parent / "summary.json").lstat()) != metadata
        ):
            raise ValueError("Grok source changed during preview")
    if not full and number < (end_line or start_line):
        gaps.append("selected line outside available prefix")
    return {
        "project": str(project),
        "session_id": sid,
        "cli_version": version,
        "chat_format_version": 1,
        "events": events,
        "coverage": {
            "status": "partial" if gaps else "complete",
            "gaps": gaps,
            "bytes_read": consumed,
            "start_line": start_line,
            "end_line": end_line,
            "snapshots": [
                {"path": str(chat), "bytes": consumed, "sha256": prefix.hexdigest()}
            ],
            "omitted": omitted,
            "projection": "visible text and tool receipts, excluding runtime instructions, reasoning and raw tool payloads"
            if full
            else "native user queries and visible assistant text only",
            "records": record_types,
            "lines_read": number,
            "inherited_prefix_lines": inherited,
        },
    }
