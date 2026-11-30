#!/usr/bin/env python3
"""Checks H6 to H11 of references/checks.md: a finished rehome.

Shares no code with the scripts that did the work.

  check_rehome_final.py <receipt.json> <backup-dir>
"""
import glob, hashlib, json, os, re, sys

HOME = os.path.expanduser("~")
PROJECTS = os.path.join(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(HOME, ".claude"), "projects")
r = json.load(open(sys.argv[1])); backup = sys.argv[2]
fail = []
moved = []          # (old id, kind, name, new id)
for c in r["copied"]:
    old = os.path.basename(c["source"].split("/" + c["kind"] + "/")[0])
    new = os.path.basename(c["created"].split("/" + c["kind"] + "/")[0])
    moved.append((old, c["kind"], c["name"], new))
    if os.path.exists(c["source"]): fail.append(("H7 original still present", c["source"]))
    if not os.path.isfile(c["created"]): fail.append(("H7 moved file missing", c["created"]))
APP = os.path.join(HOME, "Library", "Application Support", "Claude", "claude-code-sessions")
recs = {}
for p in glob.glob(os.path.join(APP, "*", "*", "local_*.json")):
    try:
        m = json.load(open(p)); recs[m["sessionId"]] = m
    except Exception:
        pass
up = lambda m: m.get("forkedFromSessionId") or (m.get("spawnedFrom") or {}).get("sessionId")
def root(s):
    seen = set()
    while s in recs and up(recs[s]) in recs and s not in seen:
        seen.add(s); s = up(recs[s])
    return s
want = set()
for s, m in recs.items():
    if root(s) == root(r["family"]):
        want.add(m.get("cliSessionId")); want.update(m.get("priorCliSessionIds") or [])
want.discard(None)
if want != set(r.get("scope", [])): fail.append(("H6 scope is not the family", sorted(want ^ set(r.get("scope", [])))[:3]))
olds = {m[0] for m in moved}
names = {}
for old, kind, name, new in moved:
    names.setdefault((old, kind), []).append(name)
# F3: nothing in the store still names an old location of a moved file
scanned, outside = 0, 0
scope = set(r["scope"])
for p in glob.glob(os.path.join(PROJECTS, "*", "*.jsonl")) + glob.glob(os.path.join(PROJECTS, "*", "*", "subagents", "**", "*.jsonl"), recursive=True):
    if os.path.relpath(p, PROJECTS).split(os.sep)[1].replace(".jsonl", "") not in scope:
        outside += 1; continue          # another family may quote the path; it does not use the file
    data = open(p, errors="replace").read(); scanned += 1
    for old in olds:
        if "/" + old + "/" not in data:
            continue
        for (o, kind), ns in names.items():
            if o != old: continue
            marker, pos = f"/{old}/{kind}/", data.find(f"/{old}/{kind}/")
            while pos >= 0:
                rest = data[pos + len(marker): pos + len(marker) + 400]
                if any(rest.startswith(n) for n in ns):
                    fail.append(("H8 a record still names the old location", p)); break
                pos = data.find(marker, pos + 1)
# H9, H10: each rewritten file is what was written, its backup is the original, and the two differ
# only in which family transcript file id a line names
ids = sorted({x.encode() for x in scope} | {m[0].encode() for m in moved} | {m[3].encode() for m in moved})
one = re.compile(b"|".join(re.escape(x) for x in ids))
for w in r.get("rewritten", []):
    now = open(w["path"], "rb").read()
    if hashlib.sha256(now).hexdigest() != w["sha256_after"]:
        fail.append(("H9 rewritten file is not what was written", w["path"])); continue
    bk = os.path.join(backup, os.path.relpath(w["path"], PROJECTS))
    old_bytes = open(bk, "rb").read()
    if hashlib.sha256(old_bytes).hexdigest() != w["sha256_before"]:
        fail.append(("H9 backup does not match the recorded original", bk)); continue
    a, b = old_bytes.split(b"\n"), now.split(b"\n")
    if len(a) != len(b):
        fail.append(("H10 line count changed", w["path"])); continue
    for x, y in zip(a, b):
        if x != y and one.sub(b"ID", x) != one.sub(b"ID", y):
            fail.append(("H10 a line changed beyond a family id", w["path"])); break
# F5: every reference to a moved file now resolves
for old, kind, name, new in moved:
    hits = glob.glob(os.path.join(PROJECTS, "*", new, kind, name))
    if len(hits) != 1: fail.append(("H11 moved file not found where records now point", f"{new}/{kind}/{name}"))
print(json.dumps({"status": r["status"], "moved": len(moved), "rewritten": len(r.get("rewritten", [])),
                  "references": sum(w["references"] for w in r.get("rewritten", [])), "scanned": scanned,
                  "failures": len(fail), "first": fail[:5]}, ensure_ascii=False))
sys.exit(1 if fail or r["status"] != "moved" else 0)
