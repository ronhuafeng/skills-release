#!/usr/bin/env python3
"""Add one checked staging root to the live store. Creates files only, each exclusively.

Reference implementation of the write step of commands/install.md. Run
check_install.py before it (`before`) and after the user restarted Claude (`after`).

  install.py <staging-root>
"""
import glob, json, os, shutil, sys

HOME = os.path.expanduser("~")
CONFIG = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(HOME, ".claude")
(APP,) = glob.glob(os.path.join(HOME, "Library", "Application Support", "Claude", "claude-code-sessions", "*", "*"))


def install(staging):
    man = json.load(open(os.path.join(staging, "manifest.json")))
    rp = os.path.join(staging, "install-receipt.json")
    assert not os.path.exists(rp), "an install receipt exists; never install again"
    receipt = {"status": "started", "family": man["family"], "created": []}
    save = lambda: json.dump(receipt, open(rp, "w"), ensure_ascii=False, indent=1)

    def create(src, dst):
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        fd = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f, open(src, "rb") as g:
            shutil.copyfileobj(g, f)
        receipt["created"].append(dst); save()
    save()
    by = {e["session"]: e for e in man["sessions"]}

    def depth(e):
        d = 0
        while e["parent"] in by:
            e, d = by[e["parent"]], d + 1
        return d
    try:
        for e in man["sessions"]:
            create(os.path.join(staging, e["transcript"]), os.path.join(CONFIG, e["transcript"]))
            for a in e["attachments"] + e.get("checkpoints", []):
                create(os.path.join(staging, a["path"]), os.path.join(CONFIG, a["path"]))
        for e in sorted(man["sessions"], key=depth):          # a parent before its children
            create(os.path.join(staging, e["session_record"]), os.path.join(APP, e["session"] + ".json"))
    except BaseException as exc:
        receipt["status"], receipt["error"] = "partial", str(exc); save(); raise
    receipt["status"] = "installed"; save()
    print("installed", len(man["sessions"]), "sessions,", len(receipt["created"]), "files")


if __name__ == "__main__":
    install(*sys.argv[1:])
