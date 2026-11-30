#!/usr/bin/env python3
"""Checks H1 to H5 of references/checks.md: a rehome receipt after the copy.

Shares no code with the script that copied.

  check_rehome.py <out-dir>
"""
import glob, hashlib, json, os, re, sys

HOME = os.path.expanduser("~")
(APP,) = glob.glob(os.path.join(HOME, "Library", "Application Support", "Claude", "claude-code-sessions", "*", "*"))
PROJECTS = os.path.join(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(HOME, ".claude"), "projects")
receipt = json.load(open(os.path.join(sys.argv[1], "receipt.json")))
records = {}
for p in glob.glob(os.path.join(APP, "local_*.json")):
    m = json.load(open(p))
    if m.get("sessionId"):
        records[m["sessionId"]] = m
digest = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
fail = []
texts = {}


def transcript_text(session):
    if session not in texts:                     # every file of the owner's rewind chain
        m = records[session]
        paths = [p for cli in [*(m.get("priorCliSessionIds") or []), m["cliSessionId"]]
                 for p in glob.glob(os.path.join(PROJECTS, "*", cli + ".jsonl"))]
        assert paths, session
        texts[session] = "".join(open(p, errors="replace").read() for p in paths)
    return texts[session]


by_owner = {}
for c in receipt["copied"]:
    by_owner.setdefault(c["owner"], []).append(c)
checked = 0
for owner, items in by_owner.items():
    cli = records[owner]["cliSessionId"]
    agent_blob = None
    for c in items:
        checked += 1
        src, dst = c["source"], c["created"]
        if not os.path.isfile(dst):
            fail.append(("H1 created file missing", dst)); continue
        if f"/{cli}/{c['kind']}/" not in dst:
            fail.append(("H1 not inside the owner's side directory", dst))
        if digest(src) != c["source_sha256"]:
            fail.append(("H2 source changed", src))
        if c["kind"] == "subagents" and c["name"].endswith(".jsonl"):
            ta, tb = open(src, errors="replace").read(), open(dst, errors="replace").read()
            if c.get("already_there") == "repointed":     # the copy that was there had its side-file references repointed already
                side = re.compile(r"/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/(subagents|tool-results|workflows)/")
                ta, tb = side.sub(r"/ID/\1/", ta), side.sub(r"/ID/\1/", tb)
            a = [json.loads(l) for l in ta.split("\n") if l.strip()]
            b = [json.loads(l) for l in tb.split("\n") if l.strip()]
            if len(a) != len(b) and not (c.get("already_there") == "longer" and len(a) < len(b)):
                fail.append(("H3 record count differs", dst)); continue
            for x, y in zip(a, b):
                if "sessionId" in y and y["sessionId"] != cli:
                    fail.append(("H3 a record names another session", dst)); break
                x2 = dict(x); x2.pop("sessionId", None); y2 = dict(y); y2.pop("sessionId", None)
                if x2 != y2:
                    fail.append(("H3 a record changed beyond its session id", dst)); break
        elif digest(dst) != c["source_sha256"]:
            fail.append(("H3 copy differs from source", dst))
        # the owner really uses it
        main = transcript_text(owner)
        if c["kind"] == "subagents":
            agent = re.match(r"(?:.*/)?agent-([A-Za-z0-9_-]+)\.", c["name"]).group(1)
            meta_path = os.path.join(os.path.dirname(dst), f"agent-{agent}.meta.json")
            meta = json.load(open(meta_path)) if os.path.exists(meta_path) else {}
            used = (meta.get("toolUseId") and meta["toolUseId"] in main) or f'"{agent}"' in main
            if not used and meta.get("parentAgentId"):
                launcher = os.path.join(os.path.dirname(dst), f"agent-{meta['parentAgentId']}.jsonl")
                used = os.path.exists(launcher) and (agent in open(launcher, errors="replace").read()
                                                     or (meta.get("toolUseId") or "\0") in open(launcher, errors="replace").read())
        else:
            needle = f"/{c['kind']}/{c['name']}"
            used = needle in main
            if not used:
                if agent_blob is None:
                    base = os.path.join(os.path.dirname(os.path.dirname(dst)), "subagents")
                    agent_blob = "".join(open(p, errors="replace").read() for p in glob.glob(os.path.join(base, "**", "*.jsonl"), recursive=True))
                used = needle in agent_blob
        if not used:
            fail.append(("H4 the owner does not refer to it", dst))
# every agent the app would list in an owner's directory is complete
for owner in by_owner:
    base = None
    for c in by_owner[owner]:
        if c["kind"] == "subagents":
            base = c["created"].split("/subagents/")[0] + "/subagents"; break
    if base:
        names = set(os.listdir(base))
        for n in names:
            if n.startswith("agent-") and n.endswith(".meta.json") and n[:-10] + ".jsonl" not in names:
                fail.append(("H5 metadata without its transcript", os.path.join(base, n)))
print(json.dumps({"status": receipt["status"], "copied": len(receipt["copied"]), "checked": checked, "owners": len(by_owner),
                  "failures": len(fail), "first": fail[:5]}, ensure_ascii=False))
sys.exit(1 if fail or receipt["status"] != "copied" else 0)
