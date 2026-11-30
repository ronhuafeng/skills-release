"""Read-only transcript mechanics for the claude-session-management Agent Contract.

Nothing here judges meaning. The module joins rewind chains, separates a
session's own records from what it inherited, names the turns where a cut is
legal, projects semantic windows, and validates a plan against that evidence.
"""

from __future__ import annotations

import base64
import collections
import hashlib
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

SCHEMA_VERSION = 1
TAIL_BYTES = 65536
TURN_END_SUBTYPES = ("stop_hook_summary", "turn_duration", "compact_boundary")


class InputError(ValueError):
    """The request is malformed or names something that does not exist."""


class SourceError(RuntimeError):
    """The persisted evidence cannot support the request."""


@dataclass(frozen=True)
class Store:
    """Where transcripts and the app's session records live."""

    projects: Path
    app_sessions: Path

    @classmethod
    def default(cls) -> "Store":
        config = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
        root = Path.home() / "Library" / "Application Support" / "Claude" / "claude-code-sessions"
        tenants = [p for p in root.glob("*/*") if p.is_dir()]
        if len(tenants) != 1:
            raise SourceError(f"expected one account and organization under {root}, found {len(tenants)}")
        return cls(projects=config / "projects", app_sessions=tenants[0])

    def metas(self) -> dict[str, dict]:
        out = {}
        for path in self.app_sessions.glob("local_*.json"):
            try:
                meta = json.loads(path.read_text())
            except (OSError, json.JSONDecodeError):
                continue
            # A record without its identities is not a session this package can reason about.
            if isinstance(meta, dict) and meta.get("sessionId") and meta.get("cliSessionId"):
                out[meta["sessionId"]] = meta
        return out

    def transcripts(self) -> dict[str, Path]:
        return {p.stem: p for p in self.projects.glob("*/*.jsonl")}


def resolve(metas: dict[str, dict], ref: str) -> str:
    bare = ref.removeprefix("local_")
    hits = [sid for sid in metas if sid.removeprefix("local_").startswith(bare)]
    if len(hits) != 1:
        raise InputError(f"{ref!r} names {len(hits)} sessions")
    return hits[0]


def parent_of(meta: dict) -> str | None:
    return meta.get("forkedFromSessionId") or (meta.get("spawnedFrom") or {}).get("sessionId")


def _tail_digest(path: Path, size: int) -> str:
    with path.open("rb") as handle:
        handle.seek(max(0, size - TAIL_BYTES))
        return hashlib.sha256(handle.read(min(TAIL_BYTES, size))).hexdigest()


def freeze(meta: dict, index: dict[str, Path]) -> dict:
    """One source revision: each file's byte high-water mark and a digest of the bytes before it."""
    chain = [c for c in meta.get("priorCliSessionIds", []) if c in index] + [meta["cliSessionId"]]
    if meta["cliSessionId"] not in index:
        raise SourceError(f"session {meta['sessionId']} has no transcript")
    files = []
    for cli_id in chain:
        size = index[cli_id].stat().st_size
        files.append({"id": cli_id, "bytes": size, "tail_sha256": _tail_digest(index[cli_id], size)})
    return {"session": meta["sessionId"], "files": files}


def check_frozen(source: dict, index: dict[str, Path]) -> None:
    for entry in source["files"]:
        path = index.get(entry["id"])
        if path is None or path.stat().st_size < entry["bytes"]:
            raise SourceError(f"source file {entry['id']} is missing or was truncated")
        if _tail_digest(path, entry["bytes"]) != entry["tail_sha256"]:
            raise SourceError(f"source file {entry['id']} changed inside the frozen revision")


class Record:
    """The facts one persisted line contributes to turn structure."""

    __slots__ = ("raw", "uuid", "kind", "subtype", "sidechain", "human", "interrupt", "tool_result",
                 "stop", "texts", "calls", "results", "text", "timestamp", "enqueue")

    def __init__(self, raw: bytes) -> None:
        data = json.loads(raw)
        self.raw = raw
        self.timestamp = data.get("timestamp") if isinstance(data.get("timestamp"), str) else None
        self.enqueue = data.get("type") == "queue-operation" and data.get("operation") == "enqueue"
        self.uuid = data.get("uuid")
        self.kind = data.get("type")
        self.subtype = data.get("subtype")
        self.sidechain = bool(data.get("isSidechain"))
        self.human = self.interrupt = self.tool_result = False
        self.stop = None
        self.texts: list[str] = []
        self.calls: list[str] = []
        self.results: list[str] = []
        self.text = ""
        message = data.get("message") if isinstance(data.get("message"), dict) else {}
        content = message.get("content")
        blocks = [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []
        if self.kind == "assistant":
            self.stop = message.get("stop_reason")
            self.texts = [b["text"] for b in blocks if b.get("type") == "text" and b.get("text", "").strip()]
            self.calls = [b.get("id") for b in blocks if b.get("type") == "tool_use"]
        elif self.kind == "user":
            self.results = [b.get("tool_use_id") for b in blocks if b.get("type") == "tool_result"]
            self.tool_result = bool(self.results) or data.get("toolUseResult") is not None
            if self.tool_result or data.get("isMeta") or data.get("isCompactSummary"):
                return
            text = content if isinstance(content, str) else " ".join(
                b.get("text", "") for b in blocks if b.get("type") == "text")
            text = re.sub(r"<system-reminder>.*?</system-reminder>", "", text or "", flags=re.S).strip()
            self.interrupt = text.startswith("[Request interrupted")
            origin = (data.get("origin") or {}).get("kind") or data.get("turnOrigin")
            # The transcript says who started a turn. Records written before that mark existed
            # carry none, so only then does the text decide.
            self.human = bool(text) and not self.interrupt and (
                origin == "human" if origin else not text.startswith(("<", "Caveat:")))
            self.text = text


def read_frozen(path: Path, limit: int) -> list[Record]:
    with path.open("rb") as handle:
        data = handle.read(limit)
    out = []
    for raw in data.split(b"\n"):
        if raw.strip():
            try:
                out.append(Record(raw))
            except (json.JSONDecodeError, UnicodeDecodeError):
                continue
    return out


def joined(source: dict, index: dict[str, Path]) -> list[Record]:
    """A rewind chain as one timeline: each file up to where the next one starts repeating it."""
    files = [read_frozen(index[f["id"]], f["bytes"]) for f in source["files"]]
    out: list[Record] = []
    for current, following in zip(files, files[1:]):
        repeated = {r.uuid for r in following if r.uuid}
        cut = next((i for i, r in enumerate(current) if r.uuid in repeated), len(current))
        while cut > 0 and not current[cut - 1].uuid:
            cut -= 1
        out += current[:cut]
    return out + files[-1]


def inherited_uuids(session: str, metas: dict[str, dict], index: dict[str, Path],
                    cache: dict[str, set[str]]) -> set[str]:
    """Record uuids held by a session's ancestors. Its own records are the rest of its timeline."""
    inherited: set[str] = set()
    parent = parent_of(metas[session])
    while parent in metas:
        if parent not in cache:
            cache[parent] = {r.uuid for r in joined(freeze(metas[parent], index), index) if r.uuid} \
                if metas[parent]["cliSessionId"] in index else set()
        inherited |= cache[parent]
        parent = parent_of(metas[parent])
    return inherited


def turns_of(records: list[Record], inherited: set[str]) -> tuple[list[dict], bool]:
    """Human turns of the own records, and whether the timeline ends inside an active turn."""
    turns: list[dict] = []
    active = False
    open_calls: set[str] = set()
    for record in records:
        if not record.uuid or record.sidechain or record.uuid in inherited:
            continue
        if record.kind == "system" and record.subtype in TURN_END_SUBTYPES:
            active = False
            open_calls.clear()
        elif record.kind == "assistant":
            open_calls.update(record.calls)
            active = not (record.stop == "end_turn" and not record.calls)
            if turns:
                turns[-1]["assistant"] += record.texts
        elif record.kind == "user":
            open_calls.difference_update(record.results)
            if record.interrupt:
                active = False
                open_calls.clear()
            elif record.human:
                legal = not turns or (not active and not open_calls)
                turns.append({"turn": len(turns) + 1, "anchor": record.uuid, "legal": legal,
                              "user": record.text, "assistant": []})
                active = True
            elif record.tool_result:
                active = True
            # Any other user record is machine-written. It waits for the next turn and does
            # not reopen the one that ended.
    return turns, active or bool(open_calls)


def _evidence(store: Store, source: dict) -> tuple[list[dict], bool]:
    metas, index = store.metas(), store.transcripts()
    check_frozen(source, index)
    if source["session"] not in metas:
        raise SourceError(f"session {source['session']} is no longer known to the app")
    return turns_of(joined(source, index), inherited_uuids(source["session"], metas, index, {}))


def inventory(store: Store, *, session: str | None = None, project: Path | None = None,
              current_cli_session: str | None = None) -> dict:
    metas, index = store.metas(), store.transcripts()
    root_of = {sid: sid for sid in metas}

    def find(sid: str) -> str:
        while root_of[sid] != sid:
            root_of[sid] = root_of[root_of[sid]]
            sid = root_of[sid]
        return sid

    for sid, meta in metas.items():
        if parent_of(meta) in metas:
            root_of[find(sid)] = find(parent_of(meta))
    families: dict[str, list[str]] = collections.defaultdict(list)
    for sid in metas:
        families[find(sid)].append(sid)

    def home(meta: dict) -> str:
        return meta.get("originCwd") or meta["cwd"]

    if session is not None:
        wanted = {find(resolve(metas, session))}
    elif project is not None:
        base = os.path.realpath(project)
        wanted = {find(sid) for sid, meta in metas.items()
                  if os.path.commonpath([base, os.path.realpath(home(meta))]) == base}
    else:
        wanted = set(families)

    cache: dict[str, set[str]] = {}
    out = []
    for root in sorted(wanted, key=lambda r: min(metas[s]["createdAt"] for s in families[r])):
        members, blocked = [], set()
        for sid in sorted(families[root], key=lambda s: metas[s]["createdAt"]):
            meta = metas[sid]
            parent = parent_of(meta) if parent_of(meta) in metas else None
            if meta["cliSessionId"] not in index:
                members.append({"session": sid, "title": meta.get("title"), "project": home(meta),
                                "parent": parent, "not_eligible": ["missing transcript"]})
                blocked.add("missing transcript")
                continue
            source = freeze(meta, index)
            inherited = inherited_uuids(sid, metas, index, cache)
            records = joined(source, index)
            turns, tail_open = turns_of(records, inherited)
            inherited_count = sum(1 for r in records if r.uuid and r.uuid in inherited)
            evidence = sum(len(t["user"].encode()) + sum(len(x.encode()) for x in t["assistant"][-1:])
                           for t in turns)
            open_pr = any(str(pr.get("state", "")).upper() == "OPEN"
                          for pr in meta.get("prs", []) if isinstance(pr, dict))
            reasons = [reason for present, reason in (
                (tail_open, "open tail"),
                (bool(meta.get("worktreePath")), "holds a worktree"),
                (open_pr, "has an open pull request"),
                (bool(meta.get("isStarred")), "pinned"),
                (meta["cliSessionId"] == current_cli_session, "this session"),
            ) if present]
            blocked.update(reasons)
            members.append({
                "session": sid, "title": meta.get("title"), "project": home(meta), "parent": parent,
                "archived": bool(meta.get("isArchived")), "files": len(source["files"]),
                "inherited_records": inherited_count, "turns": len(turns),
                "legal_anchors": sum(t["legal"] for t in turns), "evidence_bytes": evidence,
                "structurally_clean": len(source["files"]) == 1 and inherited_count == 0,
                "not_eligible": reasons,
            })
        out.append({
            "family": root, "eligible": not blocked, "not_eligible": sorted(blocked),
            "projects": sorted({m["project"] for m in members}),
            "turns": sum(m.get("turns", 0) for m in members),
            "evidence_bytes": sum(m.get("evidence_bytes", 0) for m in members),
            "members": members,
        })
    return {"schema_version": SCHEMA_VERSION, "families": out}


def _encode(state: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(state, sort_keys=True).encode()).decode()


def inspect(store: Store, *, session: str | None = None, continuation: str | None = None,
            window_bytes: int = 262144, assistant: str = "final", max_chars: int = 4000) -> dict:
    if continuation is not None:
        try:
            state = json.loads(base64.urlsafe_b64decode(continuation))
            source = state["source"]
        except Exception as exc:  # noqa: BLE001 - any malformed token is the caller's input error
            raise InputError("continuation is not one this command issued") from exc
    elif session is not None:
        if window_bytes < 1 or max_chars < 1 or assistant not in ("final", "all"):
            raise InputError("window bytes and max chars must be positive; assistant is final or all")
        metas, index = store.metas(), store.transcripts()
        source = freeze(metas[resolve(metas, session)], index)
        state = {"source": source, "next": 0, "sequence": 0, "records": 0, "cuts": 0,
                 "window_bytes": window_bytes, "assistant": assistant, "max_chars": max_chars}
    else:
        raise InputError("name a session or pass a continuation")

    turns, tail_open = _evidence(store, source)
    if not turns:
        raise SourceError("the session has no persisted human message of its own")
    records, cuts, used, position = [], [], 0, state["next"]
    while position < len(turns):
        turn = turns[position]
        replies = turn["assistant"][-1:] if state["assistant"] == "final" else turn["assistant"]
        entries = []
        for role, text in [("user", turn["user"])] + [("assistant", t) for t in replies]:
            entry = {"turn": turn["turn"], "role": role, "text": text[:state["max_chars"]]}
            if len(text) > state["max_chars"]:
                entry["truncated"] = True
            entries.append(entry)
        size = sum(len(e["text"].encode()) for e in entries)
        if records and used + size > state["window_bytes"]:
            break
        records += entries
        if turn["legal"]:
            cuts.append({"turn": turn["turn"], "anchor": turn["anchor"]})
        used += size
        position += 1

    state = dict(state, next=position, sequence=state["sequence"] + 1,
                 records=state["records"] + len(records), cuts=state["cuts"] + len(cuts))
    out = {
        "schema_version": SCHEMA_VERSION, "source": source,
        "window": {"sequence": state["sequence"], "first_turn": records[0]["turn"],
                   "last_turn": turns[position - 1]["turn"], "of_turns": len(turns)},
        "semantic_bytes": used, "records": records, "cut_candidates": cuts,
    }
    if position < len(turns):
        out["continuation"] = _encode(state)
    else:
        out["receipt"] = {"source": source, "turns": len(turns),
                          "semantic_record_count": state["records"],
                          "cut_candidate_count": state["cuts"], "tail_open": tail_open}
    return out


def plan(store: Store, request: object) -> dict:
    if not isinstance(request, dict) or not isinstance(request.get("receipt"), dict) \
            or not isinstance(request.get("parts"), list):
        raise InputError("the request must be one object with a receipt and a list of parts")
    receipt, parts = request["receipt"], request["parts"]
    try:
        turns, tail_open = _evidence(store, receipt["source"])
    except (KeyError, TypeError) as exc:
        raise InputError("the receipt has no usable source") from exc
    if (len(turns), tail_open) != (receipt.get("turns"), receipt.get("tail_open")):
        raise SourceError("the receipt does not describe the frozen source")
    if not parts:
        raise SourceError("a plan needs at least one part")

    by_anchor = {turn["anchor"]: turn for turn in turns}
    out, last = [], 0
    for number, part in enumerate(parts, start=1):
        if not isinstance(part, dict):
            raise InputError(f"part {number} must be an object")
        title = str(part.get("title") or "").strip()
        if not title or "\n" in title:
            raise SourceError(f"part {number} needs a one-line title")
        turn = by_anchor.get(part.get("anchor"))
        if turn is None:
            raise SourceError(f"part {number}: anchor {part.get('anchor')!r} is not an inspected human message")
        if number == 1 and turn["turn"] != 1:
            raise SourceError("the first part must anchor the first turn")
        if not turn["legal"]:
            raise SourceError(f"part {number}: turn {turn['turn']} is a steer inside an active turn")
        if turn["turn"] <= last:
            raise SourceError(f"part {number} does not follow the part before it")
        last = turn["turn"]
        carry = part.get("carry")
        if carry is not None and not isinstance(carry, str):
            raise InputError(f"part {number}: carry must be text")
        entry = {"part": f"P{number:03d}", "title": title, "anchor": turn["anchor"],
                 "first_turn": turn["turn"]}
        if carry and carry.strip():
            entry["carry"] = carry.strip()
        out.append(entry)
    for current, following in zip(out, out[1:] + [None]):
        current["last_turn"] = following["first_turn"] - 1 if following else len(turns)
        current["turns"] = current["last_turn"] - current["first_turn"] + 1
    return {"schema_version": SCHEMA_VERSION, "receipt": receipt, "parts": out}
