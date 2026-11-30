#!/usr/bin/env python3
"""Restore file checkpoints that transcripts name but do not hold under their own id.

Reference implementation of commands/checkpoints.md. Only creates files.

  checkpoints.py plan                    count what can be restored
  checkpoints.py apply <receipt.json>    restore, and write the receipt
"""
import collections, datetime, glob, hashlib, json, os, re, shutil, sys

CONFIG = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
HISTORY = os.path.join(CONFIG, "file-history")
NAMED = re.compile(r'"backupFileName":"([^"/\\]+)","version":\d+,"backupTime":"([^"]+)"')
WITHIN = 5.0          # seconds between a backup file's modification time and the recorded backupTime


def digest(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def named(transcript):
    """backup name -> the times this transcript records for it"""
    out = collections.defaultdict(set)
    for line in open(transcript, errors="replace"):
        if '"file-history-snapshot"' in line:
            for name, t in NAMED.findall(line):
                out[name].add(datetime.datetime.fromisoformat(t.replace("Z", "+00:00")).timestamp())
    return out


def plan():
    holders = collections.defaultdict(list)
    for d in os.listdir(HISTORY):
        if os.path.isdir(os.path.join(HISTORY, d)):
            for name in os.listdir(os.path.join(HISTORY, d)):
                holders[name].append(d)
    todo, count = [], collections.Counter()
    for transcript in sorted(glob.glob(os.path.join(CONFIG, "projects", "*", "*.jsonl"))):
        own = os.path.basename(transcript)[:-6]
        for name, times in sorted(named(transcript).items()):
            if own in holders.get(name, ()):
                count["under own id"] += 1; continue
            if not holders.get(name):
                count["held nowhere"] += 1; continue
            match = [d for d in holders[name]
                     if any(abs(os.path.getmtime(os.path.join(HISTORY, d, name)) - t) < WITHIN for t in times)]
            if not match:
                count["held elsewhere, no file with the recorded time"] += 1
            elif len({digest(os.path.join(HISTORY, d, name)) for d in match}) > 1:
                count["held elsewhere, files with the recorded time differ"] += 1
            else:
                count["to restore"] += 1
                todo.append((os.path.join(HISTORY, sorted(match)[0], name), os.path.join(HISTORY, own, name)))
    print(json.dumps(count))
    return todo


def apply(receipt_path):
    created = []
    try:
        for src, dst in plan():
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with open(src, "rb") as a, os.fdopen(os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as b:
                shutil.copyfileobj(a, b)
            shutil.copystat(src, dst)
            created.append({"source": src, "created": dst, "sha256": digest(dst)})
    finally:
        json.dump({"created": created}, open(receipt_path, "w"), indent=1)
    print("restored", len(created))


if __name__ == "__main__":
    {"plan": plan, "apply": apply}[sys.argv[1]](*sys.argv[2:])
