#!/usr/bin/env python3
"""Checks I2, I3 (before install) and R1 to R3 (after install and restart) of references/checks.md.

I1 is check_build.py run again. R4 is asked of the app's session tools, not of files.
Shares no code with install.py.

  check_install.py before <staging-root>
  check_install.py after  <staging-root>
"""
import glob, hashlib, json, os, sys

HOME = os.path.expanduser("~")
CONFIG = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(HOME, ".claude")
(APP,) = glob.glob(os.path.join(HOME, "Library", "Application Support", "Claude", "claude-code-sessions", "*", "*"))
mode, root = sys.argv[1], sys.argv[2]
man = json.load(open(os.path.join(root, "manifest.json")))
fail = []
digest = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
targets = []
for e in man["sessions"]:
    targets.append((e["transcript"], os.path.join(CONFIG, e["transcript"])))
    targets += [(a["path"], os.path.join(CONFIG, a["path"])) for a in e["attachments"] + e.get("checkpoints", [])]
    targets.append((e["session_record"], os.path.join(APP, e["session"] + ".json")))

if mode == "before":
    if os.path.exists(os.path.join(root, "install-receipt.json")):
        fail.append(("I2 an install receipt exists",))
    for _, dst in targets:
        if os.path.lexists(dst): fail.append(("I3 a path to create exists", dst))
    live_cli = {os.path.basename(p)[:-6] for p in glob.glob(os.path.join(CONFIG, "projects", "*", "*.jsonl"))}
    live_ids = set()
    for p in glob.glob(os.path.join(APP, "local_*.json")):
        try:
            m = json.load(open(p)); live_ids.add(m.get("sessionId")); live_cli.add(m.get("cliSessionId"))
            live_cli.update(m.get("priorCliSessionIds") or [])
        except Exception:
            pass
    for e in man["sessions"]:
        if e["cli_session"] in live_cli or e["session"] in live_ids:
            fail.append(("I3 a rebuilt id is already in the live store", e["session"]))
        if not os.path.isdir(os.path.dirname(os.path.join(CONFIG, e["transcript"]))):
            fail.append(("I3 target project directory is missing", e["transcript"]))
else:
    rc = json.load(open(os.path.join(root, "install-receipt.json")))
    if rc["status"] != "installed": fail.append(("install receipt is not `installed`", rc["status"]))
    for e in man["sessions"]:
        staged = open(os.path.join(root, e["transcript"]), "rb").read()
        livep = os.path.join(CONFIG, e["transcript"])
        if not os.path.isfile(livep) or open(livep, "rb").read(len(staged)) != staged:
            fail.append(("R1 live transcript does not begin with the staged bytes", e["session"]))
        try:
            m = json.load(open(os.path.join(APP, e["session"] + ".json")))
        except Exception:
            fail.append(("R2 session record is missing or unreadable", e["session"])); continue
        if (m.get("sessionId"), m.get("cliSessionId"), m.get("forkedFromSessionId"), m.get("title")) != \
                (e["session"], e["cli_session"], e["parent"], e["title"]):
            fail.append(("R2 session record no longer carries the manifest's values", e["session"],
                         {k: m.get(k) for k in ("cliSessionId", "forkedFromSessionId", "title")}))
        for a in e["attachments"]:
            p = os.path.join(CONFIG, a["path"])
            if not os.path.isfile(p) or os.path.getsize(p) != a["bytes"]: fail.append(("R3 side file", a["path"]))
        for c in e.get("checkpoints", []):
            p = os.path.join(CONFIG, c["path"])
            if not os.path.isfile(p) or digest(p) != c["sha256"]: fail.append(("R3 checkpoint", c["path"]))
print(json.dumps({"mode": mode, "sessions": len(man["sessions"]), "files": len(targets), "failures": len(fail), "first": fail[:6]}, ensure_ascii=False))
sys.exit(1 if fail else 0)
