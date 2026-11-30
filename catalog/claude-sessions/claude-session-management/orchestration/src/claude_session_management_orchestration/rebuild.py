"""Build rebuilt sessions for one lineage family into a staging root, and verify a staging root.

`build` reads the live store and writes only under the staging root. A rebuilt
session holds one part of one source session's own records, opens with the
carry summary its plan supplied, and names its parent.
"""

from __future__ import annotations

import collections
import datetime
import hashlib
import json
import os
import re
import shutil
import uuid
from pathlib import Path
from typing import Callable

from . import core

REQUEST_LOG_KINDS = {"api-request", "api-request-blob", "api-request-shape"}
ENVIRONMENT_FIELDS = ("userType", "entrypoint", "cwd", "version", "gitBranch", "slug")
CARRIED_SESSION_FIELDS = ("cwd", "originCwd", "model", "effort")
ATTACHMENT_KINDS = ("subagents", "tool-results", "workflows")
_TOOL_USE = re.compile(rb"toolu_[A-Za-z0-9_]+")
_AGENT = re.compile(rb'"agentId":\s*"([A-Za-z0-9]+)"')
_SIDE_PATH = re.compile(rb"/(?:subagents|tool-results|workflows)/([A-Za-z0-9._-]+)")
CARRY_PREAMBLE = ("This session was rebuilt from part of a longer session. The summary below was "
                  "written when it was rebuilt and covers what came before it.\n\n")


def _ms(timestamp: str) -> int:
    return int(datetime.datetime.fromisoformat(timestamp.replace("Z", "+00:00")).timestamp() * 1000)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _depth(session: str, metas: dict[str, dict]) -> int:
    depth, parent = 0, core.parent_of(metas[session])
    while parent in metas:
        depth, parent = depth + 1, core.parent_of(metas[parent])
    return depth


def _own_region(records: list[core.Record], inherited: set[str]) -> tuple[int, str | None]:
    """Index where a session's own records begin, and the uuid of the record it forked at."""
    if not inherited:
        return 0, None
    start = next((i for i, r in enumerate(records) if r.uuid and r.uuid not in inherited), len(records))
    fork_point = next((r.uuid for r in reversed(records[:start]) if r.uuid), None)
    return _before_enqueue(records, start), fork_point


def _before_enqueue(records: list[core.Record], index: int) -> int:
    """A turn's queue record precedes its message; a cut takes the queue record along."""
    for back in range(index - 1, max(index - 6, -1), -1):
        if records[back].uuid:
            break
        if records[back].enqueue:
            return back
    return index


def _side_files(index: dict[str, Path], source: dict) -> list[dict]:
    """Files kept beside a source's transcripts: subagent transcripts, saved tool results, workflow runs."""
    found = []
    for entry in source["files"]:
        base = index[entry["id"]].with_suffix("")
        for kind in ATTACHMENT_KINDS:
            for path in sorted((base / kind).glob("*")) if (base / kind).is_dir() else []:
                if path.is_file():
                    found.append({"from": entry["id"], "kind": kind, "name": path.name, "path": path})
    return found


def _references(nodes: list[dict]) -> dict[tuple[str, str], dict]:
    """The first part, in order, whose records name each tool call, subagent, or side file."""
    first_seen: dict[tuple[str, str], dict] = {}
    for node in nodes:
        for record in node["records"]:
            for token in _TOOL_USE.findall(record.raw):
                first_seen.setdefault(("tool", token.decode()), node)
            for token in _AGENT.findall(record.raw):
                first_seen.setdefault(("agent", token.decode()), node)
            for token in _SIDE_PATH.findall(record.raw):
                first_seen.setdefault(("file", token.decode()), node)
    return first_seen


def _assign(attachments: list[dict], nodes: list[dict], own: dict, family: dict) -> None:
    """Give each side file to the part that refers to it: one of its own session's first, else any in the family.

    A file nothing refers to stays with the first part of its session.
    """
    launches: dict[str, str | None] = {}
    for item in attachments:
        keys = [("file", item["name"])]
        if item["kind"] == "subagents" and item["name"].startswith("agent-"):
            agent = item["name"].removeprefix("agent-").split(".")[0]
            if agent not in launches:
                meta = item["path"].with_name(f"agent-{agent}.meta.json")
                try:
                    launches[agent] = json.loads(meta.read_text()).get("toolUseId")
                except (OSError, json.JSONDecodeError, AttributeError):
                    launches[agent] = None
            keys = [("tool", launches[agent] or ""), ("agent", agent)] + keys
        owner = next((seen[key] for seen in (own, family) for key in keys if key in seen), None)
        item["referenced"] = owner is not None
        item["owner"] = owner or nodes[0]


def _load_family(store: core.Store, request: dict, current_cli_session: str | None) -> tuple[dict, dict, dict]:
    listing = core.inventory(store, session=request["family"], current_cli_session=current_cli_session)
    family = listing["families"][0]
    if not family["eligible"]:
        raise core.SourceError("family is not eligible: " + "; ".join(family["not_eligible"]))
    plans = {}
    for submitted in request["plans"]:
        checked = core.plan(store, submitted)
        session = checked["receipt"]["source"]["session"]
        if session in plans:
            raise core.InputError(f"two plans name session {session}")
        if checked["receipt"]["tail_open"]:
            raise core.SourceError(f"session {session} has an open tail")
        plans[session] = checked
    members = {m["session"] for m in family["members"]}
    strangers = sorted(set(plans) - members)
    if strangers:
        raise core.InputError(f"plans name sessions outside the family: {', '.join(strangers)}")
    detach = set(request.get("detach") or [])
    if detach - members:
        raise core.InputError("detach names sessions outside the family")
    return family, plans, {"detach": detach}


def build(store: core.Store, request: object, out: Path, *, current_cli_session: str | None = None,
          new_id: Callable[[], str] = lambda: str(uuid.uuid4())) -> dict:
    if not isinstance(request, dict) or not isinstance(request.get("family"), str) \
            or not isinstance(request.get("plans"), list):
        raise core.InputError("the request must be one object with a family and a list of plans")
    out = Path(out)
    if not out.is_absolute():
        raise core.InputError("the staging root must be an absolute path")
    if out.exists():
        raise core.InputError(f"the staging root already exists: {out}")
    if not out.parent.is_dir():
        raise core.InputError(f"the parent of the staging root does not exist: {out.parent}")

    family, plans, options = _load_family(store, request, current_cli_session)
    metas, index = store.metas(), store.transcripts()
    cache: dict[str, set[str]] = {}
    members: dict[str, dict] = {}
    dropped_members = []

    for session in sorted((m["session"] for m in family["members"]),
                          key=lambda s: (_depth(s, metas), metas[s]["createdAt"])):
        meta = metas[session]
        source = plans[session]["receipt"]["source"] if session in plans else core.freeze(meta, index)
        inherited = core.inherited_uuids(session, metas, index, cache)
        records = core.joined(source, index)
        turns, _ = core.turns_of(records, inherited)
        if not turns:
            if session in plans:
                raise core.SourceError(f"session {session} has a plan but no turn of its own")
            dropped_members.append({"session": session, "title": meta.get("title"),
                                    "reason": "no human turn of its own", "source": source})
            continue
        if session not in plans:
            raise core.SourceError(f"session {session} has turns of its own but no plan")
        start, fork_point = _own_region(records, inherited)
        own = [r for r in records[start:] if not (r.uuid and r.uuid in inherited)]
        position = {r.uuid: i for i, r in enumerate(own) if r.uuid}
        cuts = [0] + [_before_enqueue(own, position[part["anchor"]]) for part in plans[session]["parts"][1:]]
        every = {r.uuid for f in source["files"] for r in core.read_frozen(index[f["id"]], f["bytes"]) if r.uuid}
        members[session] = {
            "meta": meta, "source": source, "attachments": _side_files(index, source),
            "fork_point": fork_point, "project_dir": index[meta["cliSessionId"]].parent.name,
            "inherited": sum(1 for r in records if r.uuid and r.uuid in inherited),
            "abandoned": len(every - {r.uuid for r in records if r.uuid}),
            "nodes": [{"session": "local_" + (cli := new_id()), "cli": cli, "member": session,
                       "project_dir": index[meta["cliSessionId"]].parent.name,
                       "part": part["part"], "title": part["title"], "carry": part.get("carry"),
                       "turns": part["turns"], "records": own[begin:end], "parent": None}
                      for part, begin, end in zip(plans[session]["parts"], cuts, cuts[1:] + [len(own)])],
        }

    holder = {r.uuid: node for member in members.values() for node in member["nodes"]
              for r in node["records"] if r.uuid}
    seen = {session: _references(member["nodes"]) for session, member in members.items()}
    family_seen: dict[tuple[str, str], dict] = {}
    for references in seen.values():
        for key, node in references.items():
            family_seen.setdefault(key, node)
    for session, member in members.items():
        _assign(member["attachments"], member["nodes"], seen[session], family_seen)

    def nearest(session: str | None) -> dict | None:
        while session in metas:
            if session in members:
                return members[session]["nodes"][0]
            session = core.parent_of(metas[session])
        return None

    for session, member in members.items():
        representative = member["nodes"][0]
        for node in member["nodes"][1:]:
            node["parent"] = representative
        original = core.parent_of(member["meta"])
        if session in options["detach"] or original not in metas:
            continue
        at_fork = holder.get(member["fork_point"]) if member["fork_point"] else None
        if at_fork is None and original in members:        # a spawn: find where the parent mentions it
            needles = [session.encode(), member["meta"]["cliSessionId"].encode()]
            at_fork = next((node for node in members[original]["nodes"]
                            if any(n in r.raw for r in node["records"] for n in needles)), None)
        if at_fork is not None and at_fork["member"] == original:
            representative["parent"] = at_fork
        else:
            representative["parent"] = nearest(original) or at_fork

    for member in members.values():
        for number, node in enumerate(member["nodes"]):
            needs = number > 0 or member["inherited"] > 0
            if needs and not node["carry"]:
                raise core.SourceError(
                    f"{node['member']} {node['part']} continues earlier work and needs a carry summary")

    partial = out.with_name(f"{out.name}.partial-{os.getpid()}")
    shutil.rmtree(partial, ignore_errors=True)
    try:
        manifest = _write(partial, family["family"], members, dropped_members)
        verify(store, partial)
        os.rename(partial, out)
    except BaseException:
        shutil.rmtree(partial, ignore_errors=True)
        raise
    return manifest


def _write(root: Path, family: str, members: dict[str, dict], dropped_members: list[dict]) -> dict:
    (root / "app-sessions").mkdir(parents=True)
    sessions, sources = [], []
    moved = {(item["from"], item["kind"], item["name"]): item["owner"]["cli"]
             for member in members.values() for item in member["attachments"]}
    old_ids = sorted({key[0] for key in moved})
    side_path = re.compile("/(" + "|".join(map(re.escape, old_ids)) + ")/("
                           + "|".join(ATTACHMENT_KINDS) + ")/([A-Za-z0-9._-]+)") if old_ids else None

    def relink(text: str) -> str:
        """Point a reference to a carried side file at the session that now holds it."""
        if side_path is None:
            return text
        return side_path.sub(lambda m: f"/{moved.get((m[1], m[2], m[3]), m[1])}/{m[2]}/{m[3]}", text)

    entries: dict[str, dict] = {}
    for session, member in members.items():
        request_log = 0
        for number, node in enumerate(member["nodes"]):
            cli = node["cli"]
            chain = [r for r in node["records"] if r.uuid]
            first = json.loads(chain[0].raw)
            stamps = [r.timestamp for r in node["records"] if r.timestamp]
            opened = min(stamps) if stamps else None
            lines, generated = [], []
            if node["parent"] is not None:
                lines.append({"type": "derived-from", "v": 1, "sessionId": cli, "sessions": [
                    {"type": "claude_code_session", "id": node["parent"]["cli"], "via": "fork"}]})
            head = None
            if node["carry"]:
                related = member["nodes"][:number] + ([node["parent"]] if number == 0 and node["parent"] else [])
                text = CARRY_PREAMBLE + node["carry"]
                if related:
                    text += "\n\nEarlier sessions from the same rebuild:\n" + "\n".join(
                        f"- {n['title']} ({n['session']})" for n in related)
                environment = {k: first[k] for k in ENVIRONMENT_FIELDS if k in first}
                boundary, summary = str(uuid.uuid4()), str(uuid.uuid4())
                generated = [boundary, summary]
                lines.append({"type": "system", "subtype": "compact_boundary", "content": "Conversation compacted",
                              "level": "info", "isSidechain": False, "parentUuid": None,
                              "logicalParentUuid": None, "compactMetadata": {"trigger": "manual", "preTokens": 0},
                              "uuid": boundary, "timestamp": opened, "sessionId": cli, **environment})
                lines.append({"type": "user", "isSidechain": False, "parentUuid": boundary,
                              "isCompactSummary": True, "message": {"role": "user", "content": text},
                              "uuid": summary, "timestamp": opened, "sessionId": cli, **environment})
                head = summary
            kept = {r.uuid for r in chain}
            first_chain = True
            for record in node["records"]:
                if record.kind in REQUEST_LOG_KINDS:
                    request_log += 1
                    continue
                data = json.loads(record.raw)
                for key in ("sessionId", "session_id"):     # every record of a part belongs to it
                    if key in data:
                        data[key] = cli
                if record.uuid:
                    if first_chain:
                        data["parentUuid"] = head
                        first_chain = False
                    elif data.get("parentUuid") and data["parentUuid"] not in kept:
                        data["parentUuid"] = None
                lines.append(data)
            lines.append({"type": "custom-title", "customTitle": node["title"], "sessionId": cli})
            lines.append({"type": "agent-name", "agentName": node["title"], "sessionId": cli})

            transcript = root / "projects" / member["project_dir"] / f"{cli}.jsonl"
            transcript.parent.mkdir(parents=True, exist_ok=True)
            transcript.write_text("".join(
                relink(json.dumps(line, ensure_ascii=False, separators=(",", ":"))) + "\n" for line in lines))
            os.chmod(transcript, 0o600)

            meta = member["meta"]
            assistants = [r.uuid for r in chain if r.kind == "assistant" and not r.sidechain]
            record = {k: meta[k] for k in CARRIED_SESSION_FIELDS if k in meta}
            record.update(
                sessionId=node["session"], cliSessionId=cli, title=node["title"], titleSource="user",
                createdAt=_ms(opened) if opened else meta["createdAt"],
                lastActivityAt=_ms(max(stamps)) if stamps else meta.get("lastActivityAt", meta["createdAt"]),
                isArchived=False, permissionMode="default", completedTurns=node["turns"],
                interruptedAwaitingPerson=None, steeredByRemoteClient=False,
                sessionPermissionUpdates=[], alwaysAllowedReasons=[])
            if assistants:
                record.update(lastAssistantUuid=assistants[-1], lastAssistantCliSessionId=cli)
            if node["parent"] is not None:
                record["forkedFromSessionId"] = node["parent"]["session"]
            record_path = root / "app-sessions" / f"{node['session']}.json"
            record_path.write_text(json.dumps(record, ensure_ascii=False))
            os.chmod(record_path, 0o600)

            entries[node["session"]] = entry = {
                "session": node["session"], "cli_session": cli, "title": node["title"],
                "parent": node["parent"]["session"] if node["parent"] else None,
                "from": {"session": session, "part": node["part"]}, "turns": node["turns"],
                "has_carry": bool(node["carry"]), "generated_uuids": generated,
                "transcript": str(transcript.relative_to(root)), "transcript_sha256": _sha256(transcript),
                "session_record": str(record_path.relative_to(root)),
                "session_record_sha256": _sha256(record_path), "attachments": [],
            }
            sessions.append(entry)
        own = [r for node in member["nodes"] for r in node["records"]]
        sources.append({
            "session": session, "title": member["meta"].get("title"), "source": member["source"],
            "permission_mode": member["meta"].get("permissionMode"),
            "own_chain_records": sum(1 for r in own if r.uuid),
            "own_other_records": sum(1 for r in own if not r.uuid),
            "dropped_request_log_records": request_log,
            "inherited_chain_records": member["inherited"],
            "abandoned_chain_records": member["abandoned"],
            "side_files": len(member["attachments"]),
            "parts": [node["session"] for node in member["nodes"]],
        })
    for member in members.values():
        for item in member["attachments"]:
            owner = item["owner"]
            target = root / "projects" / owner["project_dir"] / owner["cli"] / item["kind"] / item["name"]
            target.parent.mkdir(parents=True, exist_ok=True)
            if item["kind"] == "subagents" and item["name"].endswith(".jsonl"):
                out_lines = []
                for line in item["path"].read_text(errors="replace").splitlines():
                    try:
                        data = json.loads(line)
                    except json.JSONDecodeError:
                        out_lines.append(line)
                        continue
                    if isinstance(data, dict) and "sessionId" in data:
                        data["sessionId"] = owner["cli"]      # a subagent record names the session it serves
                    out_lines.append(relink(json.dumps(data, ensure_ascii=False, separators=(",", ":"))))
                target.write_text("".join(line + "\n" for line in out_lines))
            else:
                shutil.copyfile(item["path"], target)
            os.chmod(target, 0o600)
            entries[owner["session"]]["attachments"].append({
                "kind": item["kind"], "name": item["name"], "from": item["from"],
                "referenced": item["referenced"], "path": str(target.relative_to(root)),
                "sha256": _sha256(target), "source_sha256": _sha256(item["path"]),
                "bytes": target.stat().st_size})
    manifest = {"schema_version": core.SCHEMA_VERSION, "family": family, "sources": sources,
                "dropped_members": dropped_members, "sessions": sessions}
    (root / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1) + "\n")
    return manifest


def verify(store: core.Store, root: Path) -> dict:
    """Prove a staging root is what its manifest says and covers its sources exactly once."""
    root = Path(root)
    try:
        manifest = json.loads((root / "manifest.json").read_text())
        staged = {entry["session"]: entry for entry in manifest["sessions"]}
    except (OSError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise core.InputError(f"{root} has no readable manifest") from exc

    chains: dict[str, list[str]] = {}
    for session, entry in staged.items():
        transcript, record_path = root / entry["transcript"], root / entry["session_record"]
        if _sha256(transcript) != entry["transcript_sha256"] or \
                _sha256(record_path) != entry["session_record_sha256"]:
            raise core.SourceError(f"{session}: a staged file does not match the manifest")
        lines = [json.loads(line) for line in transcript.read_text().splitlines() if line.strip()]
        uuids = [line["uuid"] for line in lines if "uuid" in line]
        known = set(uuids)
        if not known - set(entry["generated_uuids"]):
            raise core.SourceError(f"{session}: the transcript holds no source record")
        calls, results = set(), set()
        for line in lines:
            if line.get("sessionId", entry["cli_session"]) != entry["cli_session"]:
                raise core.SourceError(f"{session}: a record still bears another session id")
            if line.get("parentUuid") and line["parentUuid"] not in known:
                raise core.SourceError(f"{session}: record {line['uuid']} points outside the transcript")
            content = (line.get("message") or {}).get("content") if isinstance(line.get("message"), dict) else None
            for block in content if isinstance(content, list) else []:
                if isinstance(block, dict) and block.get("type") == "tool_use":
                    calls.add(block.get("id"))
                if isinstance(block, dict) and block.get("type") == "tool_result":
                    results.add(block.get("tool_use_id"))
        if results - calls:
            raise core.SourceError(f"{session}: a tool result is separated from its call")
        carried = [line for line in lines if line.get("uuid") in entry["generated_uuids"]]
        if entry["has_carry"] != (len(carried) == 2 and bool(carried[1].get("isCompactSummary"))):
            raise core.SourceError(f"{session}: the carry summary does not match the manifest")
        record = json.loads(record_path.read_text())
        if (record.get("sessionId"), record.get("cliSessionId"), record.get("forkedFromSessionId"),
                record.get("title")) != (session, entry["cli_session"], entry["parent"], entry["title"]):
            raise core.SourceError(f"{session}: the session record does not match the manifest")
        chains[session] = [u for u in uuids if u not in entry["generated_uuids"]]
        for item in entry["attachments"]:
            path = root / item["path"]
            if not path.is_file() or _sha256(path) != item["sha256"]:
                raise core.SourceError(f"{session}: side file {item['name']} does not match the manifest")

    for session, entry in staged.items():
        seen, parent = {session}, entry["parent"]
        while parent is not None:
            if parent not in staged or parent in seen:
                raise core.SourceError(f"{session}: its lineage is broken or circular")
            seen.add(parent)
            parent = staged[parent]["parent"]

    metas, index = store.metas(), store.transcripts()
    carried = collections.Counter((item["from"], item["kind"], item["name"])
                                  for entry in staged.values() for item in entry["attachments"])
    held = {(entry["cli_session"], item["kind"], item["name"])
            for entry in staged.values() for item in entry["attachments"]}
    ids = sorted({key[0] for key in carried} | {entry["cli_session"] for entry in staged.values()})
    if carried:
        side_path = re.compile("/(" + "|".join(map(re.escape, ids)) + ")/(" + "|".join(ATTACHMENT_KINDS)
                               + ")/([A-Za-z0-9._-]+)")
        for session, entry in staged.items():
            for owner, kind, name in side_path.findall((root / entry["transcript"]).read_text()):
                if (owner, kind, name) in carried:
                    raise core.SourceError(f"{session}: a record still points at the source copy of {name}")
                if owner in {e["cli_session"] for e in staged.values()} and (owner, kind, name) not in held:
                    raise core.SourceError(f"{session}: a record points at {name}, which no session holds")
    cache: dict[str, set[str]] = {}
    for source in manifest["sources"]:
        core.check_frozen(source["source"], index)
        present = {(item["from"], item["kind"], item["name"]) for item in _side_files(index, source["source"])}
        mine = {key: n for key, n in carried.items() if key[0] in {f["id"] for f in source["source"]["files"]}}
        if set(mine) != present or any(n != 1 for n in mine.values()):
            raise core.SourceError(f"{source['session']}: its side files are not each carried exactly once")
        inherited = core.inherited_uuids(source["session"], metas, index, cache)
        expected = [r.uuid for r in core.joined(source["source"], index) if r.uuid and r.uuid not in inherited]
        found = [u for part in source["parts"] for u in chains[part]]
        if sorted(found) != sorted(expected):
            raise core.SourceError(
                f"{source['session']}: staged records do not cover its own records exactly once")
        if len(expected) != source["own_chain_records"]:
            raise core.SourceError(f"{source['session']}: the manifest miscounts its own records")
    return {"schema_version": core.SCHEMA_VERSION, "status": "verified", "family": manifest["family"],
            "sources": len(manifest["sources"]), "sessions": len(staged),
            "chain_records": sum(len(c) for c in chains.values()), "side_files": sum(carried.values())}
