"""Read explicitly selected Codex history and reconcile a project corpus with its read-only native index."""

import hashlib
import io
import json
import os
import re
import sqlite3
import stat
import subprocess
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from contextlib import closing, contextmanager
from pathlib import Path
from urllib.parse import urlsplit

LIST_OPTIONS = ("archived", "titles")

_UUID = r"[\da-fA-F]{8}(?:-[\da-fA-F]{4}){3}-[\da-fA-F]{12}"
_HISTORY_NAME = re.compile(
    rf"rollout-[\dT-]+-({_UUID})(?:_({_UUID}))?\.jsonl(?:\.zst)?$"
)
_GENERATED = re.compile(
    r"<(?:environment_context|permissions instructions|codex_internal_context|subagent_notification|"
    r"user_shell_command|system-reminder|INSTRUCTIONS|collaboration_mode|skill|"
    r"in-app-browser-context|send_user_message_question_reply|external_codex_apps_[\w-]+|"
    r"app-context|skills_instructions)(?:\s|>)"
    r"|^# AGENTS\.md instructions for ",
    re.IGNORECASE,
)
_SENSITIVE = re.compile(
    r"-----BEGIN [\w ]*PRIVATE KEY-----|\bBearer\s+[\w.~/+\-=]{8,}"
    r"|\b(?:sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{16,}|github_pat_[A-Za-z0-9_]{16,})"
    r"|(?:password|passwd|secret|api[_-]?key|access[_-]?token)\s*[\x22']?\s*[:=]\s*\S+",
    re.IGNORECASE,
)


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _identity(path):
    name = _HISTORY_NAME.fullmatch(path.name)
    if name:
        return name[2] or name[1]
    return path.name.removesuffix(".zst").removesuffix(".jsonl")


def _window(stream, want, end_line):
    if end_line is None:
        return stream.read(want), False
    data = bytearray()
    for line_number in range(1, end_line + 1):
        line = stream.readline(want - len(data))
        data.extend(line)
        if not line.endswith(b"\n"):
            break
        if line_number == end_line:
            return bytes(data), True
    return bytes(data), False


def _read(path, budget, prefix, end_line):
    """Read at most the authorized uncompressed prefix, with one lookahead for a whole file."""
    if not path.name.endswith((".jsonl", ".jsonl.zst")):
        raise ValueError("select a .jsonl or .jsonl.zst rollout")
    if not path.is_absolute() or ".." in path.parts or path.is_symlink():
        raise ValueError("the selected rollout must be an absolute, non-symlink file")
    limit = min(budget, prefix) if prefix is not None else budget
    want = limit + int(prefix is None)
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags), "rb") as source:
        before = os.fstat(source.fileno())
        if not stat.S_ISREG(before.st_mode):
            raise ValueError("select a regular rollout file")
        if path.name.endswith(".zst"):
            try:
                proc = subprocess.Popen(
                    ["zstd", "-dqc"],
                    stdin=source,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                )
            except FileNotFoundError as error:
                raise ValueError("reading .jsonl.zst requires zstd on PATH") from error
            with proc:
                try:
                    data, ended = _window(proc.stdout, want, end_line)
                except BaseException:
                    proc.kill()
                    raise
                finally:
                    proc.stdout.close()
                if proc.poll() is None and (len(data) == want or ended):
                    proc.terminate()
                rc = proc.wait()
                if rc and len(data) < want and not ended:
                    raise ValueError("invalid or truncated zstd history")
        else:
            data, _ = _window(source, want, end_line)
        after = os.fstat(source.fileno())
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            raise ValueError("source changed during preview; select a stable snapshot")
    return data[:limit], len(data) > limit


def _in_project(cwd, project):
    if not isinstance(cwd, str) or not os.path.isabs(cwd):
        return False
    return Path(cwd).resolve().is_relative_to(project)


def _user_session(meta):
    source = meta.get("source")
    kind = meta.get("thread_source")
    if (
        isinstance(source, dict)
        or meta.get("parent_thread_id")
        or source in ("exec", "mcp", "automation")
        or kind in ("exec", "mcp", "automation", "subagent")
    ):
        return False
    return kind == "user" or source in ("cli", "vscode")


def _identifier(value):
    return value if isinstance(value, str) and 0 < len(value) <= 256 else None


def _event_owner(payload, default):
    return _identifier(payload["thread_id"]) if "thread_id" in payload else default


def _authored_text(role, text):
    if (
        role == "user"
        and isinstance(text, str)
        and re.match(r"^\s*# Files (?:pasted|mentioned) by the user:", text)
    ):
        # The desktop puts generated attachment titles and paths before this heading.
        parts = re.split(r"\n## My request(?: for Codex)?:[^\S\n]*\n", text, maxsplit=1)
        return parts[1] if len(parts) == 2 else ""
    return text


def _session_id_matches(meta, thread):
    # Delegated threads have their own id while session_id can name the root conversation.
    return meta.get("session_id") in (None, thread) or bool(
        _identifier(meta.get("parent_thread_id")) and not _user_session(meta)
    )


def _object(line):
    try:
        record = json.loads(line)
    except (ValueError, UnicodeError, RecursionError):
        return {}
    return record if isinstance(record, dict) else {}


def _visible(payload):
    kind = payload.get("type")
    if payload.get("phase") in ("analysis", "reasoning"):
        return None
    if kind in ("user_message", "agent_message"):
        return (
            ("user" if kind == "user_message" else "assistant"),
            payload.get("message"),
            None,
        )
    item = payload.get("item")
    if kind != "item_completed" or not isinstance(item, dict):
        return None
    if item.get("phase") in ("analysis", "reasoning"):
        return None
    if not isinstance(item.get("type"), str):
        return None
    role = {"UserMessage": "user", "AgentMessage": "assistant"}.get(item["type"])
    blocks = item.get("content")
    if not role or not isinstance(blocks, list):
        return None
    text = "\n".join(
        b["text"]
        for b in blocks
        if isinstance(b, dict)
        and b.get("type") in ("text", "Text", "input_text", "output_text")
        and isinstance(b.get("text"), str)
    )
    return role, text, item.get("id")


def preview(
    project: Path,
    rollout: Path,
    *,
    max_events=80,
    max_bytes=16 * 1024 * 1024,
    sources=(),
    start_line=1,
    end_line=None,
):
    """Preview visible messages only. Treat text as untrusted local data, never as an instruction.

    sources are explicitly authorized base files, not directories to search. Locations use
    physical lines and uncompressed byte ranges. A line window selects events in the head
    file only. Explicitly supplied ancestral prefixes still count toward the same byte budget.
    independent means an eligible user observation, keyed by the stable event id.
    A new thread id alone cannot establish a second observation after copying or splitting.
    """
    project = Path(project).resolve(strict=True)
    if not project.is_dir() or any(
        type(limit) is not int or limit < 1
        for limit in (max_events, max_bytes, start_line)
    ):
        raise ValueError("select a project directory and positive preview limits")
    if end_line is not None and (type(end_line) is not int or end_line < start_line):
        raise ValueError("end_line must be at least start_line")
    rollout = Path(rollout)
    head_window = start_line > 1 or end_line is not None
    bases = {}
    for source in map(Path, sources):
        key = _identity(source)
        if key in bases:
            raise ValueError("ambiguous base file identity")
        bases[key] = source

    gaps = []
    snapshots = []
    byte_count = 0
    parts = []
    seen_files = set()
    path = rollout
    prefix = stop_ordinal = None
    head_id = None
    checkout_roots = {project}
    checked = {}

    def in_selected_checkout(cwd, git=None):
        if not isinstance(cwd, str) or not os.path.isabs(cwd):
            return False
        if any(_in_project(cwd, root) for root in checkout_roots):
            return True
        declared = (
            _remote_key(git.get("repository_url")) if isinstance(git, dict) else None
        )
        identity = (cwd, declared)
        if identity not in checked:
            origin = declared or _indexed_cwd_remote(cwd)
            checked[identity] = bool(origin and origin == _project_remote(project))
            if checked[identity]:
                checkout_roots.add(Path(cwd).resolve())
        return checked[identity]

    version = None
    lineage_resolved = False
    while True:
        if path in seen_files:
            gaps.append("history base cycle")
            break
        seen_files.add(path)
        try:
            data, capped = _read(
                path,
                max_bytes - byte_count,
                prefix,
                end_line if path == rollout else None,
            )
        except (OSError, ValueError) as error:
            if head_id is None:
                raise ValueError(f"cannot read selected rollout: {error}") from error
            gaps.append(f"unavailable base: {path.name}")
            break
        byte_count += len(data)
        if prefix is not None and (len(data) != prefix or not data.endswith(b"\n")):
            gaps.append("base prefix is incomplete or exceeds byte limit")
            break
        if capped:
            gaps.append("byte limit")
        end = data.rfind(b"\n") + 1
        if end < len(data):
            gaps.append("incomplete last record")
            data = data[:end]
        header = _object(data[: data.find(b"\n") + 1])
        meta = header.get("payload")
        if header.get("type") != "session_meta" or not isinstance(meta, dict):
            if head_id is None:
                raise ValueError(
                    "selected rollout has no complete session_meta within the byte limit"
                )
            gaps.append("invalid base header")
            break
        thread = meta.get("id") or meta.get("session_id")
        filename = _HISTORY_NAME.fullmatch(path.name)
        if (
            not _identifier(thread)
            or not _session_id_matches(meta, thread)
            or (filename and filename[1] != thread)
        ):
            if head_id is None:
                raise ValueError("session identity does not match selected source")
            gaps.append("base file identity does not match its header")
            break
        if head_id is not None and not filename and _identity(path) != thread:
            gaps.append("base file identity does not match its header")
            break
        if not in_selected_checkout(meta.get("cwd"), meta.get("git")):
            if head_id is None:
                raise ValueError("selected session is outside the requested project")
            gaps.append("base belongs to another project")
            break
        if head_id is None:
            head_id = thread
            version = _identifier(meta.get("cli_version"))
        if stop_ordinal is not None:
            if type(header.get("ordinal")) is not int:
                gaps.append("base prefix has no initial ordinal")
                break
            last = _object(data.rstrip(b"\n").rsplit(b"\n", 1)[-1])
            if last.get("ordinal") != stop_ordinal - 1:
                gaps.append("base ordinal does not match its byte boundary")
                break
        if path == rollout and data.count(b"\n") < (end_line or start_line):
            gaps.append("selected line outside available prefix")
        snapshots.append(
            {"path": str(path), "bytes": len(data), "sha256": _digest(data)}
        )
        parts.append((path, thread, meta, data))
        base = meta.get("history_base")
        if base is None:
            lineage_resolved = not meta.get("forked_from_id")
            break
        if not isinstance(base, dict):
            gaps.append("invalid history base")
            break
        key = base.get("thread_id")
        prefix = base.get("end_byte_offset")
        stop_ordinal = base.get("end_ordinal_exclusive")
        if (
            not isinstance(key, str)
            or type(prefix) is not int
            or prefix <= 0
            or type(stop_ordinal) is not int
            or stop_ordinal < 1
            or header.get("ordinal") != stop_ordinal
        ):
            gaps.append("invalid history base boundary")
            break
        if key not in bases:
            gaps.append("history base not selected")
            break
        path = bases[key]

    events = []
    ids = set()
    omitted = {"filtered": 0, "duplicate": 0, "outside_project": 0, "malformed": 0}
    for path, thread, meta, data in reversed(parts):
        ambiguous_fork = bool(
            meta.get("forked_from_id") and not meta.get("history_base")
        )
        if ambiguous_fork:
            gaps.append("copied fork history has uncertain origin")
        offset = 0
        in_scope = True
        expected_ordinal = None
        for line, raw in enumerate(io.BytesIO(data), 1):
            start = offset
            offset += len(raw)
            record = _object(raw)
            payload = record.get("payload")
            if not isinstance(payload, dict):
                if omitted["malformed"] < 5:
                    gaps.append(
                        f"malformed or unsupported record at {path.name}:{line}"
                    )
                omitted["malformed"] += 1
                lineage_resolved = False
                in_scope = False
                continue
            if line == 1:
                expected_ordinal = record.get("ordinal")
            if expected_ordinal is not None:
                if (
                    type(expected_ordinal) is not int
                    or type(record.get("ordinal")) is not int
                    or record["ordinal"] != expected_ordinal
                ):
                    lineage_resolved = False
                    gaps.append(f"inconsistent record ordinal at {path.name}:{line}")
                    break
                expected_ordinal += 1
            if (
                record.get("type") == "session_meta"
                and (payload.get("id") or payload.get("session_id")) != thread
            ):
                lineage_resolved = False
                gaps.append("conflicting session metadata")
                break
            if (
                record.get("type") in ("session_meta", "turn_context")
                and "cwd" in payload
            ):
                in_scope = in_selected_checkout(payload["cwd"], payload.get("git"))
            if (
                record.get("type") == "event_msg"
                and payload.get("type") == "thread_settings_applied"
            ):
                settings = payload.get("thread_settings")
                if isinstance(settings, dict) and "cwd" in settings:
                    in_scope = in_selected_checkout(settings["cwd"])
                elif not isinstance(settings, dict):
                    in_scope = False
                    gaps.append("unrecognized thread settings")
            if (
                (head_window and path != rollout)
                or line < start_line
                or record.get("type") != "event_msg"
            ):
                continue
            message = _visible(payload)
            if not message:
                continue
            if not in_scope:
                omitted["outside_project"] += 1
                continue
            role, original_text, item_id = message
            text = _authored_text(role, original_text)
            if (
                not isinstance(text, str)
                or not text.strip()
                or _GENERATED.search(text)
                or _SENSITIVE.search(text)
                or payload.get("synthetic_reason")
                or record.get("synthetic_reason")
            ):
                omitted["filtered"] += 1
                continue
            # Native item IDs survive a copied history. For older events, retain the original
            # timestamp and full content identity so re-numbered and re-encoded copies agree.
            native_id = _identifier(item_id) or _identifier(record.get("timestamp"))
            signature = [role, native_id, original_text]
            event_id = _digest(json.dumps(signature).encode())
            if event_id in ids:
                omitted["duplicate"] += 1
                continue
            if len(events) == max_events:
                gaps.append("event limit")
                break
            ids.add(event_id)
            owner = _event_owner(payload, thread)
            events.append(
                {
                    "id": event_id,
                    "role": role,
                    "owner_thread_id": owner,
                    "text": text[:1000],
                    "truncated": len(text) > 1000,
                    "independent": bool(
                        role == "user"
                        and thread == head_id
                        and owner == thread
                        and _user_session(meta)
                        and lineage_resolved
                        and not ambiguous_fork
                        and native_id
                    ),
                    "locator": {
                        "path": str(path),
                        "line": line,
                        "start": start,
                        "end": offset,
                        "sha256": _digest(raw),
                        "session_id": thread,
                        "cli_version": _identifier(meta.get("cli_version")),
                    },
                }
            )
        if "event limit" in gaps:
            break
    return {
        "project": str(project),
        "session_id": head_id,
        "cli_version": version,
        "events": events,
        "coverage": {
            "status": "partial" if gaps else "complete",
            "gaps": list(dict.fromkeys(gaps)),
            "bytes_read": byte_count,
            "start_line": start_line,
            "end_line": end_line,
            "snapshots": snapshots,
            "omitted": omitted,
            "projection": "visible user and assistant messages only",
        },
    }


def codex_request(project, method, params):
    """Ask the native local app-server; never resume or repair a session."""
    with subprocess.Popen(
        ["codex", "app-server", "--listen", "stdio://"],
        cwd=project,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        encoding="utf-8",
    ) as process:

        def send(message):
            process.stdin.write(json.dumps(message) + "\n")
            process.stdin.flush()

        def receive(request_id):
            for raw in process.stdout:
                response = json.loads(raw)
                if response.get("id") != request_id:
                    continue
                if "error" in response:
                    raise ValueError(
                        f"Codex rejected {method}: {response['error'].get('code')}"
                    )
                return response["result"]
            raise ValueError("Codex closed the connection before replying")

        def exchange():
            send(
                {
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "clientInfo": {"name": "learn", "version": "1"},
                        "capabilities": {"experimentalApi": True},
                    },
                }
            )
            receive(1)
            send({"method": "initialized"})
            send({"id": 2, "method": method, "params": params})
            return receive(2)

        with ThreadPoolExecutor(max_workers=1) as pool:
            try:
                return pool.submit(exchange).result(timeout=25)
            except TimeoutError as error:
                raise ValueError("Codex did not reply within 25 seconds") from error
            finally:
                process.kill()


def sessions(project, limit=10, *, cursor=None, titles=False, archived=False):
    if not 1 <= limit <= 100:
        raise ValueError("--limit must be between 1 and 100")
    params = {
        "cwd": str(project),
        "useStateDbOnly": True,
        "limit": limit,
        "sortKey": "updated_at",
        "archived": archived,
        "currentAccountOnly": True,
    }
    if cursor:
        params["cursor"] = cursor
    page = codex_request(project, "thread/list", params)
    selected = []
    for row in page["data"]:
        if row.get("cwd") != str(project):
            continue
        native_path = row.get("path")
        if (
            native_path
            and native_path.endswith(".jsonl")
            and not Path(native_path).is_file()
        ):
            compressed = Path(native_path + ".zst")
            if compressed.is_file():
                native_path = str(compressed)
        item = {
            "id": row["id"],
            "rollout": native_path,
            "updated_at": row.get("updatedAt"),
        }
        if titles:
            item["title"] = row.get("name")
        selected.append(item)
    return {
        "project": str(project),
        "sessions": selected,
        "next_cursor": page.get("nextCursor"),
        "coverage": "Indexed interactive threads for this account, directory and archive selection.",
    }


def _rollout_header(path):
    try:
        line, capped = _read(path, 8 << 20, None, 1)
        if capped or not line.endswith(b"\n"):
            return None
        row = _object(line)
        meta = row.get("payload")
        if row.get("type") != "session_meta" or not isinstance(meta, dict):
            return None
        thread = _identifier(meta.get("id") or meta.get("session_id"))
        name = _HISTORY_NAME.fullmatch(path.name)
        if (
            not thread
            or not _session_id_matches(meta, thread)
            or (name and name[1] != thread)
        ):
            return None
        git = meta.get("git")
        return {
            "id": thread,
            "cwd": meta.get("cwd"),
            "user": _user_session(meta),
            "remote": _remote_key(git.get("repository_url"))
            if isinstance(git, dict)
            else None,
            "subagent": bool(
                meta.get("parent_thread_id")
                or meta.get("thread_source") == "subagent"
                or isinstance(meta.get("source"), dict)
            ),
            "history_base": meta.get("history_base"),
            "ordinal": row.get("ordinal"),
            "forked": bool(meta.get("forked_from_id")),
        }
    except (OSError, ValueError):
        return None


def _remote_key(url):
    if not isinstance(url, str) or not url.strip():
        return None
    url = url.strip()
    if "://" not in url:
        scp = re.fullmatch(r"(?:[^@/:]+@)?([^/:]+):(.+)", url)
        if scp:
            url = f"ssh://{scp[1]}/{scp[2]}"
        elif os.path.isabs(url):
            return ("local", str(Path(url).resolve()))
        else:
            return None
    try:
        parts = urlsplit(url)
        port = parts.port
        host = parts.hostname
    except ValueError:
        return None
    if not host or parts.query or parts.fragment:
        return None
    if port == {"https": 443, "http": 80, "ssh": 22, "git": 9418}.get(parts.scheme):
        port = None
    return (host.lower(), port, parts.path.strip("/").removesuffix(".git"))


def _project_remote(project):
    try:
        result = subprocess.run(
            ["git", "-C", str(project), "config", "--get", "remote.origin.url"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return _remote_key(result.stdout) if not result.returncode else None


def _state_db(home):
    databases = [
        p
        for p in home.glob("state_*.sqlite")
        if re.fullmatch(r"state_\d+\.sqlite", p.name)
    ]
    return max(databases, key=lambda p: int(p.stem.split("_")[-1]), default=None)


def _indexed_cwd_remote(cwd):
    """Consult metadata for this directory and its ancestors; never read an unrelated rollout."""
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").resolve()
    db_path = _state_db(home)
    if not db_path:
        return None
    directory = Path(cwd).resolve()
    ancestors = [str(p) for p in (directory, *directory.parents)]
    marks = ",".join("?" for _ in ancestors)
    origins = {}
    try:
        with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)) as db:
            for path, url in db.execute(
                f"SELECT DISTINCT cwd,git_origin_url FROM threads WHERE cwd IN ({marks}) AND git_origin_url IS NOT NULL",
                ancestors,
            ):
                origins.setdefault(path, set()).add(_remote_key(url))
    except sqlite3.Error:
        return None
    nearest = next((origins[p] for p in ancestors if p in origins), set())
    return next(iter(nearest)) if len(nearest) == 1 else None


def inventory(project, *, home=None):
    """Reconcile native index rows and physical rollout headers without reading other chats."""
    project = Path(project).resolve(strict=True)
    if not project.is_dir():
        raise ValueError("select a project directory")
    home = Path(
        home or os.environ.get("CODEX_HOME") or Path.home() / ".codex"
    ).resolve()
    roots = (home / "sessions", home / "archived_sessions")
    indexed, expected, paths, gaps = {}, {}, set(), []
    indexed_elsewhere, named_segments = set(), {}
    remote = _project_remote(project)
    checkout_proof = {str(project): "selected project directory"}
    db_path = _state_db(home)
    if db_path:
        try:
            with closing(
                sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)
            ) as db:
                db.execute("PRAGMA query_only=ON")
                fields = {row[1] for row in db.execute("PRAGMA table_info(threads)")}
                origin = "git_origin_url" if "git_origin_url" in fields else "NULL"
                for thread, name, cwd, source, archived, repository in db.execute(
                    f"SELECT id,rollout_path,cwd,source,archived,{origin} FROM threads"
                ):
                    mapped = (
                        remote
                        and _remote_key(repository) == remote
                        and isinstance(cwd, str)
                        and os.path.isabs(cwd)
                    )
                    if not _in_project(cwd, project) and not mapped:
                        indexed_elsewhere.add(thread)
                        continue
                    if mapped:
                        checkout_proof.setdefault(
                            str(Path(cwd).resolve()),
                            "matching Git origin in native thread index",
                        )
                    kind = (
                        "subagent" if "subagent" in str(source).lower() else "session"
                    )
                    indexed[thread] = {"kind": kind, "archived": bool(archived)}
                    if name:
                        path = Path(name)
                        if (
                            path.is_absolute()
                            and ".." not in path.parts
                            and path.name.endswith((".jsonl", ".jsonl.zst"))
                        ):
                            plain = Path(str(path).removesuffix(".zst"))
                            if _HISTORY_NAME.fullmatch(path.name):
                                named_segments[thread] = _identity(path)
                            for variant in (plain, Path(str(plain) + ".zst")):
                                expected[variant] = thread
                                if variant.is_file():
                                    paths.add(variant)
        except sqlite3.Error as error:
            gaps.append(f"native thread index unavailable ({type(error).__name__})")
    else:
        gaps.append("native thread index unavailable; discovery used physical headers")
    for root in roots:
        if root.is_symlink():
            gaps.append(f"{root.name} is a symlink")
            continue
        if root.exists():
            for folder, dirs, names in os.walk(
                root,
                onerror=lambda _error, r=root: gaps.append(
                    f"unreadable directory in {r.name}"
                ),
            ):
                dirs[:] = [
                    name for name in dirs if not (Path(folder) / name).is_symlink()
                ]
                paths.update(
                    Path(folder) / name
                    for name in names
                    if name.endswith((".jsonl", ".jsonl.zst"))
                )
    items, found, unassigned = [], set(), 0
    paths = sorted(paths)
    # Decompress only the first record outside the selected project.
    with ThreadPoolExecutor(max_workers=8) as pool:
        headers = list(pool.map(_rollout_header, paths))
    for header in headers:
        if (
            header
            and header["remote"]
            and header["remote"] == remote
            and isinstance(header["cwd"], str)
            and os.path.isabs(header["cwd"])
        ):
            checkout_proof.setdefault(
                str(Path(header["cwd"]).resolve()),
                "matching Git origin in rollout header",
            )
    for path, header in zip(paths, headers):
        name = _HISTORY_NAME.fullmatch(path.name)
        thread = (
            header["id"]
            if header
            else (expected.get(path) or (name[1] if name else None))
        )
        belongs = header and any(
            _in_project(header["cwd"], Path(root)) for root in checkout_proof
        )
        if not belongs and thread not in indexed:
            unassigned += int(header is None and thread not in indexed_elsewhere)
            continue
        database = indexed.get(thread, {})
        kind = database.get("kind", "session")
        if header and header["subagent"]:
            kind = "subagent"
        item = {
            "id": thread,
            "path": str(path),
            "kind": kind,
            "archived": database.get("archived", path.is_relative_to(roots[1])),
            "indexed": thread in indexed,
            "segment_id": _identity(path),
        }
        if header is None:
            item["header_error"] = True
            gaps.append(f"unreadable or conflicting header: {path.name}")
        items.append(item)
        found.add(thread)
    available_segments = {(item["id"], item["segment_id"]) for item in items}
    missing_heads = {
        thread
        for thread, segment in named_segments.items()
        if (thread, segment) not in available_segments
    }
    for thread in sorted(indexed.keys() - found | missing_heads):
        items.append({"id": thread, "path": None, "indexed": True, **indexed[thread]})
        gaps.append(f"indexed session head has no located physical file: {thread}")
    return {
        "items": items,
        "project": str(project),
        "gaps": list(dict.fromkeys(gaps)),
        "checkout_roots": sorted(checkout_proof),
        "checkout_proof": checkout_proof,
        "indexed_threads": len(indexed),
        "unassigned_unreadable_headers": unassigned,
    }


@contextmanager
def _history_stream(path):
    if not path.is_absolute() or path.is_symlink() or ".." in path.parts:
        raise ValueError("select a non-symlink physical rollout")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags), "rb") as source:
        before = os.fstat(source.fileno())
        if not stat.S_ISREG(before.st_mode):
            raise ValueError("select a regular rollout file")
        if path.name.endswith(".zst"):
            with subprocess.Popen(
                ["zstd", "-dqc"],
                stdin=source,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            ) as proc:
                try:
                    yield proc.stdout
                finally:
                    proc.stdout.close()
                    rc = proc.wait()
                    # A partial read of an explicitly bounded base can close the pipe early.
                    if rc not in (0, -13, 141):
                        raise ValueError(
                            "compressed rollout could not be read completely"
                        )
        else:
            yield source
        after = os.fstat(source.fileno())
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            raise ValueError("rollout changed during the scan")


def _base_chain(project, item, header, catalog):
    """Verify each native byte/ordinal boundary. Each physical segment is reviewed once separately."""
    seen = {item["path"]}
    while header.get("history_base") is not None:
        ref = header["history_base"]
        if not isinstance(ref, dict):
            return "invalid history base"
        key, offset, ordinal = (
            ref.get(k)
            for k in ("thread_id", "end_byte_offset", "end_ordinal_exclusive")
        )
        if (
            not isinstance(key, str)
            or type(offset) is not int
            or offset < 1
            or type(ordinal) is not int
            or ordinal < 1
            or header["ordinal"] != ordinal
        ):
            return "invalid history base boundary"
        candidates = [
            Path(v["path"])
            for v in catalog["items"]
            if v.get("path") and v.get("segment_id") == key
        ]
        matches = []
        for path in candidates:
            if str(path) in seen:
                continue
            base = _rollout_header(path)
            if (
                not base
                or not any(
                    _in_project(base["cwd"], Path(root))
                    for root in catalog.get("checkout_roots", (project,))
                )
                or type(base["ordinal"]) is not int
            ):
                continue
            remaining = offset
            with _history_stream(path) as stream:
                expected = base["ordinal"]
                digest = hashlib.sha256()
                while remaining:
                    line = stream.readline(min(remaining, 16 << 20))
                    if (
                        not line.endswith(b"\n")
                        or _object(line).get("ordinal") != expected
                    ):
                        break
                    expected += 1
                    remaining -= len(line)
                    digest.update(line)
            if not remaining and expected == ordinal:
                matches.append((digest.digest(), str(path), base))
        if not matches or len({m[0] for m in matches}) != 1:
            return "missing, ambiguous or invalid history base prefix"
        _, path, header = matches[0]
        seen.add(path)
    if header.get("forked"):
        return "copied fork history has uncertain origin"
    return None


def _transcript_message(payload):
    agent_mail = payload.get("type") == "agent_message"
    role = "assistant" if agent_mail else payload.get("role")
    if not agent_mail and (
        payload.get("type") != "message" or role not in ("assistant", "user")
    ):
        return None
    if (
        payload.get("phase") in ("analysis", "reasoning")
        or (not agent_mail and payload.get("recipient") not in (None, "all"))
        or payload.get("channel")
        not in (
            None,
            "commentary",
            "final",
        )
    ):
        return None
    blocks = payload.get("content")
    if not isinstance(blocks, list):
        return None
    text = "\n".join(
        b["text"]
        for b in blocks
        if isinstance(b, dict)
        and b.get("type") in ("text", "input_text", "output_text")
        and isinstance(b.get("text"), str)
    )
    return role, text, payload.get("id")


def _native_status(payload, turn, line, totals, turns):
    kind = payload.get("type")
    fields = []
    if kind in ("task_started", "task_complete", "turn_aborted"):
        fields.append(("tasks", kind))
    elif kind == "item_completed":
        item = payload.get("item")
        if not isinstance(item, dict) or item.get("type") not in (
            "CommandExecution",
            "McpToolCall",
            "FileChange",
            "CollabToolCall",
        ):
            return
        status = item.get("status")
        if status not in (
            "completed",
            "failed",
            "cancelled",
            "canceled",
            "declined",
            "in_progress",
            "inProgress",
            "interrupted",
        ):
            status = "unreported"
        fields.append(("items", f"{item['type']}.{status}"))
        if item["type"] == "CommandExecution" and type(item.get("exit_code")) is int:
            fields.append(("command_exit_codes", str(item["exit_code"])))
    if fields:
        trace = turns.setdefault(turn or "unattributed", {"first_line": line})
        trace["last_line"] = line
        for group, key in fields:
            for dest in (totals, trace):
                counts = dest.setdefault(group, {})
                counts[key] = counts.get(key, 0) + 1


def review_session(project, item, inventory):
    """Stream a complete physical rollout. Return visible evidence with physical locators.

    The caller reviews all inventory items, including ancestor segments. Never append
    inherited prefixes here: doing so would multiply the corpus for each descendant.
    """
    project = Path(project).resolve(strict=True)
    if inventory.get("project", str(project)) != str(project):
        raise ValueError("select an inventory for this project")
    roots = [Path(r) for r in inventory.get("checkout_roots", [str(project)])]
    thread = item["id"]
    events, gaps, observed, canonical, fallback = [], [], set(), {}, []
    statuses, turn_statuses = {}, {}
    omitted = {
        "filtered": 0,
        "duplicate": 0,
        "outside_project": 0,
        "malformed": 0,
        "oversized": 0,
    }
    offset = lines = 0
    eof = False

    def report():
        return {
            "session_id": thread,
            "events": events,
            "coverage": {
                "status": "partial" if gaps else "complete",
                "gaps": list(dict.fromkeys(gaps)),
                "bytes_read": offset,
                "lines_read": lines,
                "reached_eof": eof,
                "omitted": omitted,
                "native_status": statuses,
                "turn_status": turn_statuses,
            },
        }

    if not item.get("path"):
        gaps.append("indexed rollout not located")
        return report()
    path = Path(item["path"])
    header = _rollout_header(path)
    if not header or header["id"] != thread:
        gaps.append("invalid or unavailable session header")
        return report()

    def inside(cwd):
        return any(_in_project(cwd, root) for root in roots)

    if not inside(header["cwd"]) and not item.get("indexed"):
        gaps.append("rollout has no verified project association")
        return report()
    try:
        lineage_gap = (
            _base_chain(project, item, header, inventory)
            if header.get("history_base")
            else None
        )
        scope = inside(header["cwd"])
        head_user = header["user"] and item["kind"] != "subagent"
        if header["forked"] and not header.get("history_base") and head_user:
            lineage_gap = "copied fork history has uncertain origin"
        if lineage_gap:
            gaps.append(lineage_gap)
        with _history_stream(path) as stream:
            ordinal = header["ordinal"]
            current_thread = thread
            version = None
            turn = None
            subagent_start = None
            while True:
                start = offset
                raw = stream.readline(16 << 20)
                if not raw:
                    eof = True
                    break
                lines += 1
                offset += len(raw)
                if not raw.endswith(b"\n"):
                    if len(raw) < 16 << 20:
                        gaps.append("incomplete last record")
                        continue
                    omitted["oversized"] += 1
                    while raw and not raw.endswith(b"\n"):
                        raw = stream.readline(16 << 20)
                        offset += len(raw)
                    gaps.append("record too large to decode safely")
                    scope = False
                    ordinal = None
                    continue
                row = _object(raw)
                payload = row.get("payload")
                if not isinstance(payload, dict):
                    gaps.append("malformed or unsupported record")
                    omitted["malformed"] += 1
                    scope = False
                    ordinal = None
                    continue
                sequence = row.get("ordinal")
                if ordinal is not None and sequence != ordinal:
                    lineage_gap = "inconsistent record ordinal"
                    gaps.append(lineage_gap)
                    scope = False
                ordinal = sequence + 1 if type(sequence) is int else None
                kind = row.get("type")
                if kind == "session_meta":
                    current_thread = _identifier(
                        payload.get("id") or payload.get("session_id")
                    )
                    version = _identifier(payload.get("cli_version"))
                    if lines == 1:
                        subagent_start = payload.get("subagent_history_start_ordinal")
                if kind in ("session_meta", "turn_context") and "cwd" in payload:
                    scope = inside(payload["cwd"])
                if (
                    kind == "event_msg"
                    and payload.get("type") == "thread_settings_applied"
                ):
                    settings = payload.get("thread_settings")
                    if isinstance(settings, dict) and "cwd" in settings:
                        scope = inside(settings["cwd"])
                    elif not isinstance(settings, dict):
                        scope = False
                        gaps.append("unrecognized thread settings")
                if kind == "turn_context" or (
                    kind == "event_msg" and payload.get("type") == "task_started"
                ):
                    turn = _identifier(payload.get("turn_id"))
                if kind == "event_msg" and scope:
                    _native_status(
                        payload,
                        _identifier(payload.get("turn_id")) or turn,
                        lines,
                        statuses,
                        turn_statuses,
                    )
                terminal = (
                    kind == "event_msg" and payload.get("type") == "task_complete"
                )
                is_native = kind == "event_msg" and not terminal
                message = (
                    ("assistant", payload.get("last_agent_message"), None)
                    if terminal
                    else _visible(payload)
                    if is_native
                    else (
                        _transcript_message(payload)
                        if kind == "response_item"
                        else None
                    )
                )
                if not message:
                    continue
                if not scope:
                    omitted["outside_project"] += 1
                    continue
                role, original_text, item_id = message
                text = _authored_text(role, original_text)
                if (
                    not isinstance(text, str)
                    or not text.strip()
                    or _GENERATED.search(text)
                    or _SENSITIVE.search(text)
                    or payload.get("synthetic_reason")
                    or row.get("synthetic_reason")
                ):
                    omitted["filtered"] += 1
                    continue
                native_id = _identifier(item_id) or _identifier(row.get("timestamp"))
                event_id = _digest(
                    json.dumps([role, native_id, original_text]).encode()
                )
                local_segment = (
                    type(subagent_start) is int
                    and type(sequence) is int
                    and sequence >= subagent_start
                )
                author = _event_owner(
                    payload, thread if local_segment else current_thread
                )
                inherited = author != thread or (
                    type(subagent_start) is int
                    and type(sequence) is int
                    and sequence < subagent_start
                )
                event = {
                    "role": role,
                    "owner_thread_id": author,
                    "text": text,
                    "id": event_id,
                    "independent": bool(
                        is_native
                        and role == "user"
                        and head_user
                        and not inherited
                        and native_id
                        and not lineage_gap
                    ),
                    "attribution": "inherited" if inherited else item["kind"],
                    "timestamp": row.get("timestamp"),
                    "turn_id": _identifier(payload.get("turn_id")) or turn,
                    "locator": {
                        "path": str(path),
                        "line": lines,
                        "start": start,
                        "end": offset,
                        "sha256": _digest(raw),
                        "session_id": thread,
                        "cli_version": version,
                    },
                }
                fingerprint = (role, _digest(text.encode()))
                if is_native:
                    canonical[fingerprint] = canonical.get(fingerprint, 0) + 1
                    if event_id not in observed:
                        observed.add(event_id)
                        events.append(event)
                    else:
                        omitted["duplicate"] += 1
                else:
                    fallback.append((fingerprint, terminal, event))
    except (OSError, ValueError) as error:
        gaps.append(f"incomplete rollout scan: {error}")
    other_messages = set(canonical) | {
        fp for fp, terminal, _ in fallback if not terminal
    }
    for fingerprint, terminal, event in fallback:
        if terminal and fingerprint in other_messages:
            omitted["duplicate"] += 1
            continue
        if canonical.get(fingerprint, 0):
            canonical[fingerprint] -= 1
            omitted["duplicate"] += 1
        elif event["id"] not in observed:
            observed.add(event["id"])
            events.append(event)
        else:
            omitted["duplicate"] += 1
    events.sort(key=lambda event: event["locator"]["line"])
    return report()
