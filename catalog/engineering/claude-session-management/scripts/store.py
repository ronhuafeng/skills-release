#!/usr/bin/env python3
"""Read the Claude Code store as references/store.md describes it.

A reference implementation: correct it together with store.md when the store
no longer matches. Reads only; `evidence` writes into the directory it is given.

  store.py inventory <session-prefix> [days]   one family: members, cost, eligibility
  store.py evidence  <session-prefix> <out-dir>    per-member turns for `partition`

`inventory` does not know whether a session is running: only the app's session
tools report that. rehome.py imports load_family, family_of, side_files,
agent_of, sha, CONFIG, and PROJECTS.
"""
import collections, glob, hashlib, json, os, re, sys, time

HOME = os.path.expanduser("~")
CONFIG = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(HOME, ".claude")
PROJECTS = os.path.join(CONFIG, "projects")
(APP,) = glob.glob(os.path.join(HOME, "Library", "Application Support", "Claude", "claude-code-sessions", "*", "*"))
KINDS = ("subagents", "tool-results", "workflows")
TAIL = 65536


def metas():
    out = {}
    for p in glob.glob(os.path.join(APP, "local_*.json")):
        try:
            m = json.load(open(p))
        except Exception:
            continue
        if isinstance(m, dict) and m.get("sessionId") and m.get("cliSessionId"):
            out[m["sessionId"]] = m
    return out


def project_dir(cwd):
    return re.sub(r"[^A-Za-z0-9]", "-", cwd)


def transcript(meta, cli):
    hits = glob.glob(os.path.join(PROJECTS, "*", cli + ".jsonl"))
    if len(hits) > 1:
        hits = [h for h in hits if os.path.basename(os.path.dirname(h)) == project_dir(meta["cwd"])]
    return hits[0] if len(hits) == 1 else None


def parent(m):
    return m.get("forkedFromSessionId") or (m.get("spawnedFrom") or {}).get("sessionId")


def family_of(ms, sid):
    link = collections.defaultdict(set)
    for s, m in ms.items():
        if parent(m) in ms:
            link[s].add(parent(m)); link[parent(m)].add(s)
    seen, todo = {sid}, [sid]
    while todo:
        for n in link[todo.pop()]:
            if n not in seen:
                seen.add(n); todo.append(n)
    return sorted(seen, key=lambda s: ms[s]["createdAt"])


def freeze(meta):
    files = []
    for cli in list(meta.get("priorCliSessionIds") or []) + [meta["cliSessionId"]]:
        p = transcript(meta, cli)
        if p is None:
            return None
        size = os.path.getsize(p)
        with open(p, "rb") as f:
            f.seek(max(0, size - TAIL)); digest = hashlib.sha256(f.read(min(TAIL, size))).hexdigest()
        files.append({"id": cli, "bytes": size, "tail_sha256": digest})
    return {"session": meta["sessionId"], "files": files}


class Rec:
    __slots__ = ("raw", "o", "uuid", "type", "file")

    def __init__(self, raw, o, file=None):
        self.raw, self.o, self.uuid, self.type, self.file = raw, o, o.get("uuid"), o.get("type"), file


def read(meta, entry):
    with open(transcript(meta, entry["id"]), "rb") as f:
        data = f.read(entry["bytes"])
    out = []
    for line in data.decode("utf8", "replace").split("\n"):
        if line.strip():
            try:
                o = json.loads(line)
            except Exception:
                continue
            if isinstance(o, dict):
                out.append(Rec(line, o, entry["id"]))
    return out


def joined(meta, source):
    """The joined timeline, and how many files share no chain record with the next."""
    files = [read(meta, e) for e in source["files"]]
    out, unjoined = [], 0
    for cur, nxt in zip(files, files[1:]):
        ids = {r.uuid for r in nxt if r.uuid}
        cut = next((i for i, r in enumerate(cur) if r.uuid in ids), len(cur))
        unjoined += cut == len(cur)
        while cut > 0 and cut < len(cur) and not cur[cut - 1].uuid:
            cut -= 1
        out += cur[:cut]
    return out + files[-1], unjoined


def enqueue_rule(seq, i):
    for j in range(i - 1, max(i - 6, -1), -1):
        if seq[j].uuid:
            break
        if seq[j].type == "queue-operation" and seq[j].o.get("operation") == "enqueue":
            return j
    return i


def text_of(o):
    c = (o.get("message") or {}).get("content") if isinstance(o.get("message"), dict) else None
    if isinstance(c, list):
        c = " ".join(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text")
    return re.sub(r"<system-reminder>.*?</system-reminder>", "", c or "", flags=re.S).strip()


def user_kind(o):
    c = (o.get("message") or {}).get("content") if isinstance(o.get("message"), dict) else None
    blocks = [b for b in c if isinstance(b, dict)] if isinstance(c, list) else []
    if o.get("toolUseResult") is not None or any(b.get("type") == "tool_result" for b in blocks):
        return "tool_result"
    if o.get("isCompactSummary"):
        return "summary"
    if o.get("isMeta"):
        return "meta"
    text = text_of(o)
    if text.startswith("[Request interrupted"):
        return "interruption"
    origin = (o.get("origin") or {}).get("kind") if isinstance(o.get("origin"), dict) else None
    origin = origin or o.get("turnOrigin")
    if origin == "human":
        return "human"
    if origin is None and text and not text.startswith(("<", "Caveat:")):
        return "human"
    return "machine"


def walk(own):
    """Turns of the own records, each with index, anchor, legality, texts; and whether the tail is open."""
    turns, active, calls = [], False, set()
    for i, r in enumerate(own):
        if not r.uuid or r.o.get("isSidechain"):
            continue
        o = r.o
        if r.type == "system" and o.get("subtype") in ("stop_hook_summary", "turn_duration", "compact_boundary"):
            active = False; calls.clear()
        elif r.type == "assistant":
            content = (o.get("message") or {}).get("content") or []
            blocks = [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []
            made = [b.get("id") for b in blocks if b.get("type") == "tool_use"]
            calls.update(made)
            active = not ((o.get("message") or {}).get("stop_reason") == "end_turn" and not made)
            texts = [b["text"] for b in blocks if b.get("type") == "text" and b.get("text", "").strip()]
            if turns and texts:
                turns[-1]["closing"] = texts[-1]
        elif r.type == "user":
            kind = user_kind(o)
            if kind == "tool_result":
                c = (o.get("message") or {}).get("content")
                for b in c if isinstance(c, list) else []:
                    if isinstance(b, dict) and b.get("type") == "tool_result":
                        calls.discard(b.get("tool_use_id"))
                active = True
            elif kind == "interruption":
                active = False; calls.clear()
            elif kind == "human":
                legal = not turns or (not active and not calls)
                c = (o.get("message") or {}).get("content")
                held = [b.get("type") for b in c if isinstance(b, dict) and b.get("type") != "text"] if isinstance(c, list) else []
                turns.append({"turn": len(turns) + 1, "anchor": r.uuid, "legal": legal, "index": i,
                              "user": text_of(o) or "[" + ", ".join(held or ["empty"]) + "]", "closing": ""})
                active = True
    return turns, active or bool(calls)


class Member:
    def __init__(self, ms, sid, cache):
        self.sid, self.meta = sid, ms[sid]
        self.source = freeze(self.meta)
        self.timeline, self.unjoined = joined(self.meta, self.source) if self.source else ([], 0)
        cache[sid] = {r.uuid for r in self.timeline if r.uuid}
        inherited, p = set(), parent(self.meta)
        while p in ms:
            if p not in cache:
                Member(ms, p, cache)
            inherited |= cache[p]; p = parent(ms[p])
        self.inherited = inherited
        start = next((i for i, r in enumerate(self.timeline) if r.uuid and r.uuid not in inherited), len(self.timeline))
        start = enqueue_rule(self.timeline, start) if inherited and start < len(self.timeline) else (start if inherited else 0)
        self.own = [r for r in self.timeline[start:] if not (r.uuid and r.uuid in inherited)]
        self.turns, self.tail_open = walk(self.own)
        self.project = os.path.basename(os.path.dirname(transcript(self.meta, self.meta["cliSessionId"]))) if self.source else None


def eligibility(m, mem, days, now):
    reasons = []
    if mem.source is None:
        return ["missing transcript"]
    if mem.tail_open: reasons.append("open tail")
    if mem.unjoined: reasons.append("rewind chain may hold abandoned files")
    if days > 0 and m.get("lastActivityAt", m["createdAt"]) >= now - days * 86_400_000:
        reasons.append(f"active in the last {days:g} days")
    if m.get("worktreePath"): reasons.append("holds a worktree")
    if any(str(p.get("state", "")).upper() == "OPEN" for p in m.get("prs") or [] if isinstance(p, dict)):
        reasons.append("has an open pull request")
    if m.get("isStarred"): reasons.append("pinned")
    if m["cliSessionId"] == os.environ.get("CLAUDE_CODE_SESSION_ID"): reasons.append("this session")
    for f in glob.glob(os.path.join(CONFIG, "sessions", "*.json")):
        try:
            live = json.load(open(f))
            os.kill(int(live["pid"]), 0)
            if live["sessionId"] in [m["cliSessionId"], *(m.get("priorCliSessionIds") or [])]:
                reasons.append("live process")
        except (OSError, ValueError, KeyError):
            pass
    return reasons


def load_family(prefix):
    ms = metas()
    hits = [s for s in ms if s.replace("local_", "").startswith(prefix.replace("local_", ""))]
    assert len(hits) == 1, f"{prefix} names {len(hits)} sessions"
    fam, cache = family_of(ms, hits[0]), {}
    return ms, fam, {s: Member(ms, s, cache) for s in fam}


def cmd_inventory(prefix, days=3):
    ms, fam, members = load_family(prefix)
    now = int(time.time() * 1000)
    for s in fam:
        mem, m = members[s], ms[s]
        ev = sum(len(t["user"].encode()) + len(t["closing"].encode()) for t in mem.turns)
        print(json.dumps({"session": s, "title": m.get("title"), "project": m.get("originCwd") or m["cwd"],
                          "parent": parent(m) if parent(m) in ms else None, "archived": bool(m.get("isArchived")),
                          "files": len(mem.source["files"]) if mem.source else 0,
                          "inherited_records": sum(1 for r in mem.timeline if r.uuid and r.uuid in mem.inherited),
                          "turns": len(mem.turns), "evidence_bytes": ev,
                          "not_eligible": eligibility(m, mem, float(days), now)}, ensure_ascii=False))


def cmd_evidence(prefix, out):
    ms, fam, members = load_family(prefix)
    os.makedirs(out, exist_ok=True)
    for s in fam:
        mem = members[s]
        if not mem.turns:
            continue
        with open(os.path.join(out, s + ".txt"), "w") as f:
            f.write(f"# session {s} | current title: {ms[s].get('title')} | turns: {len(mem.turns)} | "
                    f"inherited records: {sum(1 for r in mem.timeline if r.uuid and r.uuid in mem.inherited)}\n")
            for t in mem.turns:
                f.write(f"\n[turn {t['turn']} | {'LEGAL ANCHOR' if t['legal'] else 'steer, not an anchor'} | {t['anchor']}]\n"
                        f"human: {t['user'][:3000]}\nassistant closing: {t['closing'][:2500]}\n")
        json.dump({"source": mem.source, "turns": len(mem.turns), "tail_open": mem.tail_open},
                  open(os.path.join(out, s + ".receipt.json"), "w"))
    print("evidence for", sum(1 for s in fam if members[s].turns), "members in", out)


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def side_files(mem):
    out = []
    for e in mem.source["files"]:
        base = transcript(mem.meta, e["id"])[:-6]
        for kind in KINDS:
            for root, _, files in os.walk(os.path.join(base, kind)):
                for fn in files:
                    full = os.path.join(root, fn)
                    out.append({"from": e["id"], "kind": kind, "name": os.path.relpath(full, os.path.join(base, kind)), "path": full})
    return out


def agent_of(name):
    m = re.match(r"(?:.*/)?agent-([A-Za-z0-9_-]+?)\.", name)
    return m.group(1) if m else None


if __name__ == "__main__":
    globals()["cmd_" + sys.argv[1]](*sys.argv[2:])
