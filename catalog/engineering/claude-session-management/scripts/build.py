#!/usr/bin/env python3
"""Build one family's staging root as references/artifacts.md specifies.

Reference implementation of the build step of commands/rebuild.md. It writes a
temporary root beside <staging> and prints its path; publishing it (one rename)
is done after check_build.py passes.

  build.py <request.json> <staging>

request.json: {"family": "local_…", "keep": ["local_…"], "detach": ["local_…"],
               "plans": [ <partition plan as in artifacts.md> ]}
`keep` and `detach` (members that become roots) may be left out.
One plan for every member that has a turn of its own and is not kept.
"""
import collections, datetime, json, os, re, shutil, sys, uuid
from store import CONFIG, agent_of, enqueue_rule, load_family, parent, sha, side_files

REQUEST_LOG = {"api-request", "api-request-blob", "api-request-shape"}
BACKUP = re.compile(r'"backupFileName":"([^"/\\]+)"')


def ms_of(ts):
    return int(datetime.datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp() * 1000)


def build(request_path, staging):
    req = json.load(open(request_path))
    assert not os.path.exists(staging), "staging root exists"
    ms, fam, members = load_family(req["family"])
    plans = {p["receipt"]["source"]["session"]: p for p in req["plans"]}
    keep, detach = set(req.get("keep") or []), set(req.get("detach") or [])
    nodes, dropped, kept = {}, [], {}
    for s in fam:
        mem = members[s]
        if not mem.turns:
            dropped.append({"session": s, "title": mem.meta.get("title"), "reason": "no human turn of its own", "source": mem.source})
            continue
        if s in keep:
            p = parent(ms[s])
            assert len(mem.source["files"]) == 1 and not any(r.uuid in mem.inherited for r in mem.timeline if r.uuid), f"{s} cannot be kept"
            assert p not in ms or p in kept, f"{s} cannot be kept: its parent is not kept"
            kept[s] = {"session": s, "cli": ms[s]["cliSessionId"], "title": mem.meta.get("title"), "member": s, "kept": True}
            continue
        plan = plans[s]
        assert plan["receipt"]["source"] == mem.source, f"{s}: source changed since its plan"
        index = {t["anchor"]: t for t in mem.turns}
        cuts = [0] + [enqueue_rule(mem.own, index[p["anchor"]]["index"]) for p in plan["parts"][1:]]
        tcut = [index[p["anchor"]]["turn"] for p in plan["parts"]] + [len(mem.turns) + 1]
        nodes[s] = [{"session": "local_" + str(uuid.uuid4()), "cli": str(uuid.uuid4()), "member": s, "part": f"P{i + 1:03d}",
                     "title": p["title"], "carry": p.get("carry"), "records": mem.own[a:b], "parent": None,
                     "turns": tcut[i + 1] - tcut[i], "project": mem.project, "attachments": []}
                    for i, (p, a, b) in enumerate(zip(plan["parts"], cuts, cuts[1:] + [len(mem.own)]))]
    holder = {r.uuid: n for ns in nodes.values() for n in ns for r in n["records"] if r.uuid}

    def nearest(s):
        while s in ms:
            if s in kept:
                return kept[s]
            if s in nodes:
                return nodes[s][0]
            s = parent(ms[s])
        return None

    def fork_point(mem):
        start = next((i for i, r in enumerate(mem.timeline) if r.uuid and r.uuid not in mem.inherited), len(mem.timeline))
        return next((r.uuid for r in reversed(mem.timeline[:start]) if r.uuid), None) if mem.inherited else None

    for s, ns in nodes.items():
        for n in ns[1:]:
            n["parent"] = ns[0]
        p = parent(ms[s])
        if s in detach or p not in ms:
            continue
        mem, target = members[s], None
        if p in kept:
            target = kept[p]
        elif ms[s].get("forkedFromSessionId"):
            fp = fork_point(mem)
            at = holder.get(fp) if fp else None
            target = at if at is not None and at["member"] == p else None
        elif p in nodes:
            needles = (s, ms[s]["cliSessionId"])
            target = next((n for n in nodes[p] if any(k in r.raw for r in n["records"] for k in needles)), None)
        ns[0]["parent"] = target or nearest(p)

    # side files: own member's parts first, then the family; subagents by launch call, then by launcher
    def tokens(recs):
        seen = {}
        for n, r in recs:
            for m in re.finditer(r'toolu_[A-Za-z0-9_]+|"agentId":\s*"([A-Za-z0-9_-]+)"', r):
                seen.setdefault(m.group(1) and ("agent", m.group(1)) or ("tool", m.group(0)), n)
        return seen
    main = {s: tokens([(n, r.raw) for n in ns for r in n["records"]]) for s, ns in nodes.items()}
    fam_tok = {}
    for s in nodes:
        for k, n in main[s].items():
            fam_tok.setdefault(k, n)
    files = {s: side_files(members[s]) for s in nodes}
    dropped_side = sum(len(side_files(members[d["session"]])) for d in dropped)
    owner = {}                                   # (from, kind, name) -> node
    agents = collections.defaultdict(list)       # (member, from, agent id) -> items
    for s, items in files.items():
        for it in items:
            a = agent_of(it["name"]) if it["kind"] == "subagents" else None
            if a:
                agents[(s, it["from"], a)].append(it)
    launch = {}
    for key, items in agents.items():
        meta = next((i for i in items if i["name"].endswith(".meta.json")), None)
        try:
            launch[key] = json.load(open(meta["path"])).get("toolUseId") if meta else None
        except Exception:
            launch[key] = None
    agent_node, pending = {}, set(agents)
    for key in list(pending):
        s, _, a = key
        for seen in (main[s], fam_tok):
            n = seen.get(("tool", launch[key] or "")) or seen.get(("agent", a))
            if n:
                agent_node[key] = n; pending.discard(key); break
    texts = {}

    def agent_text(key):
        if key not in texts:
            texts[key] = "".join(open(i["path"], errors="replace").read() for i in agents[key] if i["name"].endswith(".jsonl"))
        return texts[key]
    changed = True
    while pending and changed:                   # a subagent launched by a subagent goes with its launcher
        changed = False
        for key in list(pending):
            tid, a = launch[key], key[2]
            for other, n in list(agent_node.items()):
                t = agent_text(other)
                if (tid and tid in t) or f'"agentId":"{a}"' in t or f'"agentId": "{a}"' in t:
                    agent_node[key] = n; pending.discard(key); changed = True; break
    for key, items in agents.items():
        n = agent_node.get(key)
        for it in items:
            it["referenced"], owner[(it["from"], it["kind"], it["name"])] = n is not None, n or nodes[key[0]][0]
    names = collections.defaultdict(lambda: collections.defaultdict(list))   # kind -> name -> [(member, item)]
    for s, items in files.items():
        for it in items:
            if (it["from"], it["kind"], it["name"]) not in owner:
                names[it["kind"]][it["name"]].append((s, it))
    found = {}                                   # id(item) -> node

    def scan(text, node, only=None):
        for kind, table in names.items():
            marker, pos = f"/{kind}/", 0
            while True:
                pos = text.find(marker, pos)
                if pos < 0:
                    break
                rest = text[pos + len(marker): pos + len(marker) + 400]
                for name in sorted((n for n in table if rest.startswith(n)), key=len, reverse=True)[:1]:
                    for s, it in table[name]:
                        if only is None or s == only:
                            found.setdefault(id(it), node)
                pos += len(marker)
    for s, ns in nodes.items():                  # own session first
        for n in ns:
            for r in n["records"]:
                if "/tool-results/" in r.raw or "/workflows/" in r.raw or "/subagents/" in r.raw:
                    scan(r.raw, n, only=s)
    for s, ns in nodes.items():                  # then the family
        for n in ns:
            for r in n["records"]:
                if "/tool-results/" in r.raw or "/workflows/" in r.raw or "/subagents/" in r.raw:
                    scan(r.raw, n)
    for key, n in agent_node.items():            # then named only by a carried subagent transcript
        scan(agent_text(key), n)
    for kind, table in names.items():
        for name, lst in table.items():
            for s, it in lst:
                n = found.get(id(it))
                it["referenced"], owner[(it["from"], it["kind"], it["name"])] = n is not None, n or nodes[s][0]

    moved = {k: n["cli"] for k, n in owner.items()}
    by_old = collections.defaultdict(lambda: collections.defaultdict(list))
    for (old, kind, name) in moved:
        by_old[old][kind].append(name)
    for old in by_old:
        for kind in by_old[old]:
            by_old[old][kind].sort(key=len, reverse=True)

    def relink(text):
        for old, kinds in by_old.items():
            if old not in text:
                continue
            for kind, ns_ in kinds.items():
                marker, pos, out = f"/{old}/{kind}/", 0, []
                while True:
                    j = text.find(marker, pos)
                    if j < 0:
                        out.append(text[pos:]); break
                    rest = text[j + len(marker): j + len(marker) + 400]
                    name = next((n for n in ns_ if rest.startswith(n)), None)
                    out.append(text[pos:j] + (f"/{moved[(old, kind, name)]}/{kind}/" if name else marker))
                    pos = j + len(marker)
                text = "".join(out)
        return text

    tmp = staging + f".partial-{os.getpid()}"
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(os.path.join(tmp, "app-sessions"))
    sessions, sources, report = [], [], {}
    for s, ns in nodes.items():
        mem, dropped_log = members[s], 0
        for k, n in enumerate(ns):
            cli, chain = n["cli"], [r for r in n["records"] if r.uuid]
            stamps = sorted(r.o["timestamp"] for r in n["records"] if isinstance(r.o.get("timestamp"), str))
            first, lines, gen, head = chain[0].o, [], [], None
            if n["parent"] is not None:
                lines.append({"type": "derived-from", "v": 1, "sessionId": cli, "sessions": [
                    {"type": "claude_code_session", "id": n["parent"]["cli"], "via": "fork"}]})
            if n["carry"]:
                related = ns[:k] if k else ([n["parent"]] if n["parent"] else [])
                text = ("This session was rebuilt from part of a longer session. The summary below was written when "
                        "it was rebuilt and covers what came before it.\n\n" + n["carry"])
                if related:
                    text += "\n\nEarlier sessions from the same rebuild:\n" + "\n".join(f"- {x['title']} ({x['session']})" for x in related)
                env = {f: first[f] for f in ("userType", "entrypoint", "cwd", "version", "gitBranch", "slug") if f in first}
                b, sm_ = str(uuid.uuid4()), str(uuid.uuid4()); gen = [b, sm_]; head = sm_
                lines.append({"type": "system", "subtype": "compact_boundary", "content": "Conversation compacted", "level": "info",
                              "isSidechain": False, "parentUuid": None, "logicalParentUuid": None,
                              "compactMetadata": {"trigger": "manual", "preTokens": 0},
                              "uuid": b, "timestamp": stamps[0], "sessionId": cli, **env})
                lines.append({"type": "user", "isSidechain": False, "parentUuid": b, "isCompactSummary": True,
                              "message": {"role": "user", "content": text}, "uuid": sm_, "timestamp": stamps[0], "sessionId": cli, **env})
            in_part, first_chain = {r.uuid for r in chain}, True
            for r in n["records"]:
                if r.type in REQUEST_LOG:
                    dropped_log += 1; continue
                if r.type == "derived-from":
                    continue
                o = dict(r.o)
                for f in ("sessionId", "session_id"):
                    if f in o: o[f] = cli
                if r.uuid:
                    if first_chain:
                        o["parentUuid"], first_chain = head, False
                    elif o.get("parentUuid") and o["parentUuid"] not in in_part:
                        o["parentUuid"] = None
                lines.append(o)
            lines += [{"type": "custom-title", "customTitle": n["title"], "sessionId": cli},
                      {"type": "agent-name", "agentName": n["title"], "sessionId": cli}]
            tp = os.path.join(tmp, "projects", n["project"], cli + ".jsonl")
            os.makedirs(os.path.dirname(tp), exist_ok=True)
            with open(tp, "w") as f:
                for o in lines:
                    f.write(relink(json.dumps(o, ensure_ascii=False, separators=(",", ":"))) + "\n")
            os.chmod(tp, 0o600)
            assist = [r.uuid for r in chain if r.type == "assistant" and not r.o.get("isSidechain")]
            rec = {f: mem.meta[f] for f in ("cwd", "originCwd", "model", "effort") if f in mem.meta}
            rec.update(sessionId=n["session"], cliSessionId=cli, title=n["title"], titleSource="user",
                       createdAt=ms_of(stamps[0]), lastActivityAt=ms_of(stamps[-1]), completedTurns=n["turns"],
                       isArchived=False, permissionMode="default", interruptedAwaitingPerson=None,
                       steeredByRemoteClient=False, sessionPermissionUpdates=[], alwaysAllowedReasons=[])
            if assist:
                rec.update(lastAssistantUuid=assist[-1], lastAssistantCliSessionId=cli)
            if n["parent"] is not None:
                rec["forkedFromSessionId"] = n["parent"]["session"]
            rp = os.path.join(tmp, "app-sessions", n["session"] + ".json")
            json.dump(rec, open(rp, "w"), ensure_ascii=False); os.chmod(rp, 0o600)
            n["entry"] = {"session": n["session"], "cli_session": cli, "title": n["title"],
                          "parent": n["parent"]["session"] if n["parent"] else None, "from": {"session": s, "part": n["part"]},
                          "generated_uuids": gen, "transcript": os.path.relpath(tp, tmp), "transcript_sha256": sha(tp),
                          "session_record": os.path.relpath(rp, tmp), "session_record_sha256": sha(rp), "attachments": [],
                          "checkpoints": []}
            missing = 0
            wanted = {}                              # backup name -> the transcript file whose snapshot record names it
            for r in n["records"]:
                if r.type == "file-history-snapshot":
                    for name in BACKUP.findall(r.raw):
                        wanted.setdefault(name, r.file)
            for name, origin in sorted(wanted.items()):
                src = os.path.join(CONFIG, "file-history", origin, name)
                if not os.path.isfile(src):
                    missing += 1; continue
                dst = os.path.join(tmp, "file-history", cli, name)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copyfile(src, dst); os.chmod(dst, 0o600)
                n["entry"]["checkpoints"].append({"name": name, "from": origin, "path": os.path.relpath(dst, tmp), "sha256": sha(dst)})
            if missing:
                n["entry"]["checkpoints_missing"] = missing
            sessions.append(n["entry"])
        sources.append({"session": s, "title": mem.meta.get("title"), "source": mem.source,
                        "permission_mode": mem.meta.get("permissionMode"), "parts": [n["session"] for n in ns]})
        report[s] = {"dropped_request_log": dropped_log}
    for s, items in files.items():
        for it in items:
            n = owner[(it["from"], it["kind"], it["name"])]
            tp = os.path.join(tmp, "projects", n["project"], n["cli"], it["kind"], it["name"])
            os.makedirs(os.path.dirname(tp), exist_ok=True)
            if it["kind"] == "subagents" and it["name"].endswith(".jsonl"):
                with open(tp, "w") as f:
                    for line in open(it["path"], errors="replace").read().split("\n"):
                        if not line.strip():
                            continue
                        try:
                            o = json.loads(line)
                            if isinstance(o, dict) and "sessionId" in o: o["sessionId"] = n["cli"]
                            line = json.dumps(o, ensure_ascii=False, separators=(",", ":"))
                        except Exception:
                            pass
                        f.write(relink(line) + "\n")
            else:
                shutil.copyfile(it["path"], tp)
            os.chmod(tp, 0o600)
            n["entry"]["attachments"].append({"kind": it["kind"], "name": it["name"], "from": it["from"], "referenced": it["referenced"],
                                              "path": os.path.relpath(tp, tmp), "sha256": sha(tp), "source_sha256": sha(it["path"]),
                                              "bytes": os.path.getsize(tp)})
    manifest = {"family": fam[0], "sources": sources, "dropped_members": dropped,
                "kept": [{"session": s, "title": k["title"], "source": members[s].source} for s, k in kept.items()],
                "sessions": sessions}
    json.dump(manifest, open(os.path.join(tmp, "manifest.json"), "w"), ensure_ascii=False, indent=1)
    json.dump({"per_source": report, "dropped_member_side_files": dropped_side,
               "unreferenced": sum(1 for e in sessions for a in e["attachments"] if not a["referenced"]),
               "checkpoints": sum(len(e["checkpoints"]) for e in sessions),
               "checkpoints_missing": sum(e.get("checkpoints_missing", 0) for e in sessions)},
              open(tmp + ".report.json", "w"))
    print(tmp)


if __name__ == "__main__":
    build(*sys.argv[1:])
