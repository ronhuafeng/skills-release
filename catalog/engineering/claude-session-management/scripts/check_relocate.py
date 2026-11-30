#!/usr/bin/env python3
"""Checks L1 to L4 of references/checks.md for a relocate receipt.

Shares no code with relocate.py.

  check_relocate.py <receipt.json>
"""
import csv, glob, hashlib, json, os, subprocess, sys

HOME = os.path.expanduser("~")
CONFIG = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(HOME, ".claude")
r = json.load(open(sys.argv[1]))
dest, fail = r["destination"], []
if r["status"] != "moved":
    fail.append(("receipt is not `moved`", r["status"]))
transcripts = []
for m in r["moved"]:
    if os.path.lexists(m["source"]):
        fail.append(("L1 the original is still there", m["source"]))
    if not os.path.isfile(m["created"]) or hashlib.sha256(open(m["created"], "rb").read()).hexdigest() != m["sha256"]:
        fail.append(("L1 the moved file is missing or differs", m["created"])); continue
    if not os.path.abspath(m["created"]).startswith(os.path.abspath(dest) + os.sep):
        fail.append(("L1 moved outside the destination", m["created"]))
    rel = os.path.relpath(m["created"], dest).split(os.sep)
    if rel[0] == "projects" and len(rel) == 3 and rel[2].endswith(".jsonl"):
        transcripts.append(m["created"])
        for line in open(m["created"], errors="replace"):
            if line.strip():
                try:
                    json.loads(line)
                except Exception:
                    fail.append(("L2 a line no longer parses", m["created"])); break
        if glob.glob(os.path.join(CONFIG, "projects", "*", rel[2])):
            fail.append(("L2 the transcript is still in the store", rel[2]))
index = os.path.join(dest, "projects", "INDEX.tsv")
rows = list(csv.DictReader(open(index), delimiter="\t")) if os.path.isfile(index) else []
listed = {os.path.join(dest, row["path"]) for row in rows if row.get("path")}
on_disk = set(glob.glob(os.path.join(dest, "projects", "*", "*.jsonl")))
if listed != on_disk:
    fail.append(("L3 the index does not list exactly the transcripts there", len(listed), len(on_disk)))
root = os.path.dirname(dest)
if subprocess.run(["git", "-C", root, "rev-parse", "--is-inside-work-tree"], capture_output=True).returncode == 0:
    seen = subprocess.run(["git", "-C", root, "status", "--porcelain", "--untracked-files=all", "--", ".claude/projects", ".claude/file-history"],
                          capture_output=True, text=True).stdout.strip()
    if seen:
        fail.append(("L4 git sees the moved files", seen.splitlines()[0]))
print(json.dumps({"transcripts": len(transcripts), "files": len(r["moved"]), "failures": len(fail), "first": fail[:5]}, ensure_ascii=False))
sys.exit(1 if fail else 0)
