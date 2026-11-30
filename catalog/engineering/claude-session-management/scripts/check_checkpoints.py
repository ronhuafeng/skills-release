#!/usr/bin/env python3
"""Checks K1 to K3 of references/checks.md for a checkpoint-restore receipt.

Shares no code with checkpoints.py.

  check_checkpoints.py <receipt.json>
"""
import calendar, glob, hashlib, json, os, sys, time

HOME = os.path.expanduser("~")
CONFIG = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(HOME, ".claude")
fail = []
sha = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
for c in json.load(open(sys.argv[1]))["created"]:
    src, dst = c["source"], c["created"]
    own, name = os.path.basename(os.path.dirname(dst)), os.path.basename(dst)
    if not (os.path.isfile(src) and os.path.isfile(dst) and sha(src) == sha(dst) == c["sha256"]):
        fail.append(("K1 restored file is not its source", dst)); continue
    hits = glob.glob(os.path.join(CONFIG, "projects", "*", own + ".jsonl"))
    if len(hits) != 1 or os.path.dirname(dst) != os.path.join(CONFIG, "file-history", own):
        fail.append(("K2 not under the id of exactly one transcript", dst)); continue
    times = []
    for line in open(hits[0], errors="replace"):
        if '"file-history-snapshot"' not in line:
            continue
        key = '"backupFileName":"' + name + '"'
        pos = line.find(key)
        while pos >= 0:
            t = line.find('"backupTime":"', pos)
            stamp = line[t + 14: line.find('"', t + 14)]
            whole, _, frac = stamp.rstrip("Z").partition(".")
            times.append(calendar.timegm(time.strptime(whole, "%Y-%m-%dT%H:%M:%S")) + float("0." + (frac or "0")))
            pos = line.find(key, pos + 1)
    if not times:
        fail.append(("K2 the transcript does not name this backup", dst))
    elif min(abs(os.path.getmtime(dst) - t) for t in times) >= 5:
        fail.append(("K3 file time is not the recorded backup time", dst))
print(json.dumps({"restored": len(json.load(open(sys.argv[1]))["created"]), "failures": len(fail), "first": fail[:5]}))
sys.exit(1 if fail else 0)
