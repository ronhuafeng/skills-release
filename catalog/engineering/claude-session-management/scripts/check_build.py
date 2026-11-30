#!/usr/bin/env python3
"""Checks P1 to P5 and S1 to S13 of references/checks.md for one request and its staging root.

Shares no code with store.py or build.py: it reads the store and the artifacts afresh.

  check_build.py <request.json> <staging-root>
"""
import glob, hashlib, json, os, re, sys

HOME = os.path.expanduser("~")
CONFIG = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(HOME, ".claude")
(APP,) = glob.glob(os.path.join(HOME, "Library", "Application Support", "Claude", "claude-code-sessions", "*", "*"))
KINDS = ("subagents", "tool-results", "workflows")
LOG = {"api-request", "api-request-blob", "api-request-shape"}
req, root = json.load(open(sys.argv[1])), sys.argv[2]
man = json.load(open(os.path.join(root, "manifest.json")))
fail = []
bad = lambda check, *what: fail.append((check,) + what)
digest = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()

live = {}
for p in glob.glob(os.path.join(APP, "local_*.json")):
    try:
        m = json.load(open(p)); live[m["sessionId"]] = m
    except Exception:
        pass
up = lambda m: m.get("forkedFromSessionId") or (m.get("spawnedFrom") or {}).get("sessionId")


def path_of(m, cli):
    want = re.sub(r"[^A-Za-z0-9]", "-", m.get("originCwd") or m["cwd"])
    hits = glob.glob(os.path.join(CONFIG, "projects", "*", cli + ".jsonl"))
    named = [h for h in hits if os.path.basename(os.path.dirname(h)) == want]
    return (named or hits)[0]


def lines_of(m, cli, limit=None):
    data = open(path_of(m, cli), "rb").read()
    out = []
    for line in (data if limit is None else data[:limit]).decode("utf8", "replace").split("\n"):
        if line.strip():
            try:
                o = json.loads(line)
            except Exception:
                continue
            if isinstance(o, dict):
                out.append((line, o))
    return out


def timeline(session, revision=None):
    m = live[session]
    ids = [*(m.get("priorCliSessionIds") or []), m["cliSessionId"]]
    sizes = {f["id"]: f["bytes"] for f in revision["files"]} if revision else {}
    files = [lines_of(m, c, sizes.get(c)) for c in ids]
    out = []
    for cur, nxt in zip(files, files[1:]):
        later = {o.get("uuid") for _, o in nxt if o.get("uuid")}
        cut = next((i for i, (_, o) in enumerate(cur) if o.get("uuid") in later), len(cur))
        while 0 < cut < len(cur) and not cur[cut - 1][1].get("uuid"):
            cut -= 1
        out += cur[:cut]
    return out + files[-1]


def back_to_enqueue(seq, i):
    for j in range(i - 1, max(i - 6, -1), -1):
        o = seq[j][1]
        if o.get("uuid"):
            break
        if o.get("type") == "queue-operation" and o.get("operation") == "enqueue":
            return j
    return i


def own_records(session, revision=None):
    tl, inherited, p = timeline(session, revision), set(), up(live[session])
    while p in live:
        inherited |= {o["uuid"] for _, o in timeline(p) if o.get("uuid")}
        p = up(live[p])
    if not inherited:
        return tl, False
    start = next((i for i, (_, o) in enumerate(tl) if o.get("uuid") and o["uuid"] not in inherited), len(tl))
    had = any(o.get("uuid") in inherited for _, o in tl)
    if start < len(tl):
        start = back_to_enqueue(tl, start)
    return [(l, o) for l, o in tl[start:] if not (o.get("uuid") and o["uuid"] in inherited)], had


def text(o):
    c = (o.get("message") or {}).get("content")
    t = c if isinstance(c, str) else "\n".join(b.get("text", "") for b in c or [] if isinstance(b, dict) and b.get("type") == "text")
    return re.sub(r"<system-reminder>.*?</system-reminder>", "", t, flags=re.S).strip()


def turns_of(own):
    """[(anchor uuid, legal, index)], tail_open — the walk of store.md, written again."""
    out, active, calls = [], False, set()
    for i, (_, o) in enumerate(own):
        if not o.get("uuid") or o.get("isSidechain"):
            continue
        t = o.get("type")
        if t == "system" and o.get("subtype") in ("stop_hook_summary", "turn_duration", "compact_boundary"):
            active = False; calls.clear()
        elif t == "assistant":
            c = (o.get("message") or {}).get("content")
            made = [b.get("id") for b in c if isinstance(b, dict) and b.get("type") == "tool_use"] if isinstance(c, list) else []
            calls.update(made)
            active = not ((o.get("message") or {}).get("stop_reason") == "end_turn" and not made)
        elif t == "user":
            c = (o.get("message") or {}).get("content")
            blocks = [b for b in c if isinstance(b, dict)] if isinstance(c, list) else []
            if "toolUseResult" in o or any(b.get("type") == "tool_result" for b in blocks):
                for b in blocks:
                    if b.get("type") == "tool_result":
                        calls.discard(b.get("tool_use_id"))
                active = True
            elif o.get("isCompactSummary") or o.get("isMeta"):
                pass
            elif text(o).startswith("[Request interrupted"):
                active = False; calls.clear()
            else:
                origin = (o.get("origin") or {}).get("kind") if isinstance(o.get("origin"), dict) else o.get("origin")
                origin = origin or o.get("turnOrigin")
                if origin == "human" or (origin is None and text(o) and not text(o).startswith(("<", "Caveat:"))):
                    out.append((o["uuid"], not out or (not active and not calls), i))
                    active = True
    return out, active or bool(calls)


def revision_holds(rev):
    m = live.get(rev["session"])
    if not m or [f["id"] for f in rev["files"]] != [*(m.get("priorCliSessionIds") or []), m["cliSessionId"]]:
        return False
    for f in rev["files"]:
        p = path_of(m, f["id"])
        if os.path.getsize(p) != f["bytes"]:
            return False
        data = open(p, "rb").read()
        if hashlib.sha256(data[max(0, len(data) - 65536):]).hexdigest() != f["tail_sha256"]:
            return False
    return True


# ---------------------------------------------------------------- plans
own_of, turns_at = {}, {}
for plan in req["plans"]:
    rc = plan["receipt"]; s = rc["source"]["session"]
    if not revision_holds(rc["source"]):
        bad("P1 source revision no longer holds", s); continue
    own_of[s], _ = own_records(s, rc["source"])
    turns, tail = turns_of(own_of[s])
    turns_at[s] = turns
    if (rc["turns"], rc["tail_open"]) != (len(turns), tail):
        bad("P2 receipt differs from a fresh walk", s, (rc["turns"], rc["tail_open"]), (len(turns), tail))
    legal = {u: n for n, (u, ok, _) in enumerate(turns, 1) if ok}
    at = [legal.get(p["anchor"]) for p in plan["parts"]]
    if None in at:
        bad("P3 an anchor is not a legal anchor", s)
    elif at[0] != 1 or any(b <= a for a, b in zip(at, at[1:])):
        bad("P4 parts are not in order from turn 1", s, at)
    if any(not p["title"].strip() or "\n" in p["title"] for p in plan["parts"]):
        bad("P5 a title is empty or has more than one line", s)

# ---------------------------------------------------------------- staging root
by_id = {e["session"]: e for e in man["sessions"]}
kept = {k["session"]: k for k in man.get("kept", [])}
recs = {}
for e in man["sessions"]:
    tp, rp = os.path.join(root, e["transcript"]), os.path.join(root, e["session_record"])
    if not (os.path.isfile(tp) and digest(tp) == e["transcript_sha256"]): bad("S1 transcript", e["session"])
    if not (os.path.isfile(rp) and digest(rp) == e["session_record_sha256"]): bad("S1 session record", e["session"])
    for a in e["attachments"] + e.get("checkpoints", []):
        if not (os.path.isfile(os.path.join(root, a["path"])) and digest(os.path.join(root, a["path"])) == a["sha256"]):
            bad("S1 file", a["path"])
    recs[e["session"]] = [json.loads(l) for l in open(tp) if l.strip()]

plans = {p["receipt"]["source"]["session"]: p for p in req["plans"]}
for src in man["sources"]:
    s = src["session"]
    want = [o["uuid"] for _, o in own_of.get(s, []) if o.get("uuid")]
    got = [o["uuid"] for part in src["parts"] for o in recs[part] if o.get("uuid") and o["uuid"] not in by_id[part]["generated_uuids"]]
    if sorted(want) != sorted(got) or len(set(got)) != len(got):
        bad("S2 parts do not hold the own chain records exactly once", s, len(want), len(got))
    inherited = own_records(s, src["source"])[1] if s in plans else False
    for k, part in enumerate(src["parts"]):
        if (k > 0 or inherited) != bool(by_id[part]["generated_uuids"]):
            bad("S11 carry present exactly where a part continues earlier work", part)

calls, results = {}, {}
for sid, rs in recs.items():
    e, ids = by_id[sid], {o["uuid"] for o in rs if o.get("uuid")}
    for o in rs:
        if o.get("uuid") and o.get("parentUuid") is not None and o["parentUuid"] not in ids:
            bad("S3 parentUuid names a record outside the transcript", sid, o["uuid"]); break
    if any(o.get(f, e["cli_session"]) != e["cli_session"] for o in rs for f in ("sessionId", "session_id")):
        bad("S4 a record bears another session id", sid)
    if any(o.get("type") in LOG for o in rs):
        bad("S2 a request-log record was carried", sid)
    for o in rs:
        c = (o.get("message") or {}).get("content")
        for b in c if isinstance(c, list) else []:
            if isinstance(b, dict) and b.get("type") == "tool_use": calls[b.get("id")] = sid
            if isinstance(b, dict) and b.get("type") == "tool_result": results[b.get("tool_use_id")] = sid
    g = e["generated_uuids"]
    if g:
        pos = [i for i, o in enumerate(rs) if o.get("uuid") in g]
        ok = (len(pos) == 2 and pos[1] == pos[0] + 1 and rs[pos[0]].get("subtype") == "compact_boundary"
              and rs[pos[1]].get("isCompactSummary") is True and rs[pos[1]].get("parentUuid") == rs[pos[0]]["uuid"])
        if not ok: bad("S6 carry is not one boundary directly followed by its summary", sid)
    rec = json.load(open(os.path.join(root, e["session_record"])))
    if (rec.get("sessionId"), rec.get("cliSessionId"), rec.get("forkedFromSessionId"), rec.get("title"), rec.get("permissionMode")) != \
            (e["session"], e["cli_session"], e["parent"], e["title"], "default"):
        bad("S7 session record differs from the manifest", sid)
    if e["parent"] is not None and e["parent"] not in by_id and e["parent"] not in kept:
        bad("S8 parent is neither rebuilt nor kept", sid)
    seen, p = set(), e["parent"]
    while p in by_id:
        if p in seen or p == sid:
            bad("S8 lineage is circular", sid); break
        seen.add(p); p = by_id[p]["parent"]
    # S12
    named = set()
    for line in open(os.path.join(root, e["transcript"])):
        if '"file-history-snapshot"' in line:
            named.update(re.findall(r'"backupFileName":"([^"/\\]+)"', line))
    held = {c["name"]: c for c in e.get("checkpoints", [])}
    for name in named:
        srcs = [p for f in next(x for x in man["sources"] if sid in x["parts"])["source"]["files"]
                for p in [os.path.join(CONFIG, "file-history", f["id"], name)] if os.path.isfile(p)]
        if bool(srcs) != (name in held):
            bad("S12 checkpoints are not exactly the named backups the source holds", sid, name)
        elif srcs and held[name]["sha256"] not in {digest(p) for p in srcs}:
            bad("S12 staged checkpoint differs from its source", sid, name)
    if set(held) - named:
        bad("S12 a checkpoint no record names", sid)
    if len(named) - len(held) != e.get("checkpoints_missing", 0):
        bad("S12 checkpoints_missing is wrong", sid)
for tid, sid in results.items():
    if tid in calls and calls[tid] != sid:
        bad("S5 a tool result is apart from its call", tid)

# S9, S10: side files
for src in man["sources"]:
    m = live[src["session"]]
    fresh = set()
    for f in src["source"]["files"]:
        base = path_of(m, f["id"])[:-6]
        for kind in KINDS:
            for d, _, names in os.walk(os.path.join(base, kind)):
                for n in names:
                    fresh.add((f["id"], kind, os.path.relpath(os.path.join(d, n), os.path.join(base, kind))))
    carried = [(a["from"], a["kind"], a["name"]) for part in src["parts"] for a in by_id[part]["attachments"]]
    if sorted(fresh) != sorted(carried):
        bad("S9 side files are not carried exactly once", src["session"], len(fresh), len(carried))
    old_ids = [f["id"] for f in src["source"]["files"]]
    names = {}
    for frm, kind, name in carried:
        names.setdefault(kind, []).append(name)
    for part in src["parts"]:
        e = by_id[part]
        here = {(a["kind"], a["name"]) for a in e["attachments"]}
        blobs = [open(os.path.join(root, e["transcript"]), errors="replace").read()] + \
                [open(os.path.join(root, a["path"]), errors="replace").read() for a in e["attachments"]
                 if a["kind"] == "subagents" and a["name"].endswith(".jsonl")]
        for blob in blobs:
            for kind, ns in names.items():
                ns = sorted(ns, key=len, reverse=True)
                for old in old_ids:
                    marker, pos = f"/{old}/{kind}/", blob.find(f"/{old}/{kind}/")
                    while pos >= 0:
                        if any(blob.startswith(n, pos + len(marker)) for n in ns):
                            bad("S10 a record names the source copy of a carried side file", part); break
                        pos = blob.find(marker, pos + 1)
            for other in by_id.values():
                marker = f"/{other['cli_session']}/"
                pos = blob.find(marker)
                while pos >= 0:
                    rest = blob[pos + len(marker): pos + len(marker) + 500]
                    kind = next((k for k in KINDS if rest.startswith(k + "/")), None)
                    if kind:
                        have = [a["name"] for a in other["attachments"] if a["kind"] == kind]
                        if not any(rest[len(kind) + 1:].startswith(n) for n in have):
                            bad("S10 a reference into a rebuilt side directory names no carried file", part, rest[:60])
                    pos = blob.find(marker, pos + 1)

# S13
sources = {x["session"] for x in man["sources"]}
for s, k in kept.items():
    m = live.get(s)
    if not m or not revision_holds(k["source"]): bad("S13 kept member no longer matches its revision", s); continue
    if len(k["source"]["files"]) != 1 or own_records(s)[1]: bad("S13 kept member has a rewind chain or inherited records", s)
    if up(m) in live and up(m) not in kept: bad("S13 kept member's parent is not kept", s)
    if s in sources: bad("S13 kept member is also a source", s)

print(json.dumps({"plans": len(req["plans"]), "sessions": len(man["sessions"]), "kept": len(kept),
                  "side_files": sum(len(e["attachments"]) for e in man["sessions"]),
                  "checkpoints": sum(len(e.get("checkpoints", [])) for e in man["sessions"]),
                  "failures": len(fail), "first": fail[:6]}, ensure_ascii=False))
sys.exit(1 if fail else 0)
