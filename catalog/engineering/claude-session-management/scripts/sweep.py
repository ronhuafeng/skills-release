#!/usr/bin/env python3
"""Remove what the app left of the sources it deleted, under checks W1 to W6.

Reference implementation of the sweep step of commands/retire.md. A source is
touched only when the app has deleted it: no session record, deletion marker
present. Appends to <staging-root>/sweep-receipt.json.

  sweep.py <staging-root>            show what would be removed
  sweep.py <staging-root> --remove   remove it
"""
import glob, hashlib, json, os, subprocess, sys

HOME = os.path.expanduser("~")
CONFIG = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(HOME, ".claude")
(APP,) = glob.glob(os.path.join(HOME, "Library", "Application Support", "Claude", "claude-code-sessions", "*", "*"))
digest = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()


def main(root, flag=None):
    man = json.load(open(os.path.join(root, "manifest.json")))
    here = os.path.dirname(os.path.abspath(__file__))
    if subprocess.run([sys.executable, os.path.join(here, "check_install.py"), "after", root], capture_output=True).returncode:
        raise SystemExit("W1 fails: the rebuilt sessions are not all as installed")
    live = {}
    for p in glob.glob(os.path.join(APP, "local_*.json")):
        try:
            m = json.load(open(p)); live[m["sessionId"]] = m
        except Exception:
            pass
    by = {e["session"]: e for e in man["sessions"]}
    retiring = {x["session"] for x in man["sources"] + man["dropped_members"]}
    log = []
    for src in man["sources"] + man["dropped_members"]:
        s, entry = src["session"], {"session": src["session"], "removed": [], "kept": []}
        log.append(entry)
        if s in live or not os.path.exists(os.path.join(APP, "deleted_" + s[len("local_"):])):
            entry["kept"].append("W2: the app has not deleted this source"); continue
        files, ok = [], True
        for f in (src.get("source") or {}).get("files", []):
            hits = glob.glob(os.path.join(CONFIG, "projects", "*", f["id"] + ".jsonl"))
            for p in hits:
                data = open(p, "rb").read()
                if len(data) != f["bytes"] or hashlib.sha256(data[max(0, len(data) - 65536):]).hexdigest() != f["tail_sha256"]:
                    entry["kept"].append(f"W3: {p} changed since the rebuild"); ok = False
                files.append((f["id"], p))
            named = [x for x, m in live.items() if f["id"] in [m.get("cliSessionId"), *(m.get("priorCliSessionIds") or [])]]
            if named:
                entry["kept"].append(f"W4: a live session record names {f['id']}"); ok = False
        kids = [x for x, m in live.items() if x not in retiring and
                s in (m.get("forkedFromSessionId"), (m.get("spawnedFrom") or {}).get("sessionId"))]
        if kids:
            entry["kept"].append(f"W5: live sessions name it as their parent: {kids}"); ok = False
        if not ok:
            continue
        carried = {(a["from"], a["kind"], a["name"]): a for part in src.get("parts", []) for a in by[part]["attachments"]}
        named_backups = {(c["from"], c["name"]): c for part in src.get("parts", []) for c in by[part].get("checkpoints", [])}
        doomed = []
        for cli, tp in files:
            base = tp[:-6]
            for kind in ("subagents", "tool-results", "workflows"):
                for d, _, names in os.walk(os.path.join(base, kind)):
                    for n in names:
                        p = os.path.join(d, n)
                        a = carried.get((cli, kind, os.path.relpath(p, os.path.join(base, kind))))
                        if a and digest(p) == a["source_sha256"]:
                            doomed.append(p)
                        else:
                            entry["kept"].append(f"W6: {p} is not a carried side file, or changed")
            if os.path.isfile(os.path.join(base, "custom-title.json")):
                doomed.append(os.path.join(base, "custom-title.json"))
            hist = os.path.join(CONFIG, "file-history", cli)
            if os.path.isdir(hist):
                names = os.listdir(hist)
                wanted = [n for n in names if (cli, n) in named_backups]
                if all(digest(os.path.join(hist, n)) == named_backups[(cli, n)]["sha256"] and
                       os.path.isfile(os.path.join(CONFIG, named_backups[(cli, n)]["path"])) for n in wanted):
                    doomed += [os.path.join(hist, n) for n in names]
                else:
                    entry["kept"].append(f"W6: {hist} holds a named backup that is not installed")
            doomed.append(tp)
        if flag == "--remove":
            for p in doomed:
                os.remove(p); entry["removed"].append(p)
            for p in sorted({os.path.dirname(p) for p in doomed}, key=len, reverse=True):
                while os.path.isdir(p) and not os.listdir(p) and os.path.basename(os.path.dirname(p)) != "projects" \
                        and os.path.basename(p) != "file-history":
                    os.rmdir(p); p = os.path.dirname(p)
        else:
            entry["would_remove"] = doomed
    if flag == "--remove":
        rp = os.path.join(root, "sweep-receipt.json")
        old = json.load(open(rp)) if os.path.exists(rp) else []
        json.dump(old + [log], open(rp, "w"), ensure_ascii=False, indent=1)
    print(json.dumps(log, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main(*sys.argv[1:])
