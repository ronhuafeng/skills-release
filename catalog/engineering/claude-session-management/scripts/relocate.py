#!/usr/bin/env python3
"""List the transcripts the desktop app does not manage, and move chosen ones into a project.

Reference implementation of commands/relocate.md.

  relocate.py list
  relocate.py move <project-root> <receipt.json> <running.json> <min-age-hours> <cwd-part> [<cwd-part> ...]

`list` groups the unmanaged transcripts by working directory. `move` takes
those whose working directory contains one of the <cwd-part> strings, and puts
each with its side directory and file checkpoints under <project-root>/.claude/.
<running.json> is the list of transcript file ids the app reports as running.
"""
import collections, glob, hashlib, json, os, re, shutil, subprocess, sys, time

HOME = os.path.expanduser("~")
CONFIG = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(HOME, ".claude")
(APP,) = glob.glob(os.path.join(HOME, "Library", "Application Support", "Claude", "claude-code-sessions", "*", "*"))
digest = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()


def managed():
    ids = set()
    for p in glob.glob(os.path.join(APP, "local_*.json")):
        try:
            m = json.load(open(p))
        except Exception:
            continue
        ids.add(m.get("cliSessionId")); ids.update(m.get("priorCliSessionIds") or [])
    return ids


def describe(path):
    """working directory, first message, start time of a transcript"""
    cwd = first = started = None
    for line in open(path, errors="replace"):
        try:
            o = json.loads(line)
        except Exception:
            continue
        cwd, started = cwd or o.get("cwd"), started or o.get("timestamp")
        if first is None and o.get("type") == "user":
            c = (o.get("message") or {}).get("content")
            t = c if isinstance(c, str) else " ".join(b.get("text", "") for b in c or [] if isinstance(b, dict))
            m = re.search(r"<command-name>(.*?)</command-name>.*?<command-args>(.*?)</command-args>", t, re.S)
            first = re.sub(r"\s+", " ", (m.group(1) + " " + m.group(2)) if m else t).strip()[:100]
        if cwd and first is not None and started:
            break
    return cwd or "", first or "", (started or "")[:19]


def unmanaged():
    known = managed()
    for p in sorted(glob.glob(os.path.join(CONFIG, "projects", "*", "*.jsonl"))):
        if os.path.basename(p)[:-6] not in known:
            yield p


def cmd_list():
    groups = collections.defaultdict(lambda: [0, 0, 1e18, 0.0])
    for p in unmanaged():
        cwd = describe(p)[0]
        g = groups[re.sub(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", "<id>", cwd)]
        age = (time.time() - os.path.getmtime(p)) / 86400
        g[0] += 1; g[1] += os.path.getsize(p); g[2] = min(g[2], age); g[3] = max(g[3], age)
    for cwd, (n, size, new, old) in sorted(groups.items(), key=lambda kv: -kv[1][0]):
        print(json.dumps({"cwd": cwd, "transcripts": n, "bytes": size, "age_days": [round(new, 1), round(old, 1)]}, ensure_ascii=False))
    print(json.dumps({"unmanaged": sum(g[0] for g in groups.values())}))


def move_file(src, dst, moved):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if os.path.lexists(dst):
        raise SystemExit(f"{dst} exists; nothing was replaced")
    shutil.copy2(src, dst)
    d = digest(src)
    if digest(dst) != d:
        raise SystemExit(f"copy of {src} differs; the original is kept")
    os.remove(src)
    moved.append({"source": src, "created": dst, "sha256": d})


def move_tree(src, dst, moved):
    for d, _, names in os.walk(src):
        for n in names:
            full = os.path.join(d, n)
            move_file(full, os.path.join(dst, os.path.relpath(full, src)), moved)
    for d, _, _ in os.walk(src, topdown=False):
        if not os.listdir(d):
            os.rmdir(d)


def write_index(dest):
    rows = []
    for p in glob.glob(os.path.join(dest, "projects", "*", "*.jsonl")):
        cwd, first, started = describe(p)
        side = p[:-6]
        extra = sum(len(f) for _, _, f in os.walk(side)) if os.path.isdir(side) else 0
        rows.append((started, os.path.basename(p)[:-6], first, cwd, str(os.path.getsize(p)), str(extra), os.path.relpath(p, dest)))
    with open(os.path.join(dest, "projects", "INDEX.tsv"), "w") as f:
        f.write("started\tsession_id\tfirst_message\tcwd\tbytes\textra_files\tpath\n")
        for r in sorted(rows):
            f.write("\t".join(r) + "\n")


def cmd_move(root, receipt_path, running_file, min_age_hours, *parts):
    assert parts, "name at least one working-directory part"
    dest = os.path.join(os.path.abspath(root), ".claude")
    inside = subprocess.run(["git", "-C", root, "rev-parse", "--is-inside-work-tree"], capture_output=True).returncode == 0
    if inside and subprocess.run(["git", "-C", root, "check-ignore", "-q", ".claude/projects/x"]).returncode != 0:
        raise SystemExit(f"{root} is a git repository that does not ignore .claude/projects/; nothing was moved")
    busy = set(json.load(open(running_file)))
    busy.add(os.environ.get("CLAUDE_CODE_SESSION_ID") or "")
    for f in glob.glob(os.path.join(CONFIG, "sessions", "*.json")):
        try:
            live = json.load(open(f)); os.kill(int(live["pid"]), 0); busy.add(live["sessionId"])
        except (OSError, ValueError, KeyError):
            pass
    chosen = []
    for p in unmanaged():
        sid = os.path.basename(p)[:-6]
        if not any(part in describe(p)[0] for part in parts):
            continue
        if sid in busy:
            raise SystemExit(f"{sid} is running or open; nothing was moved")
        if time.time() - os.path.getmtime(p) < float(min_age_hours) * 3600:
            raise SystemExit(f"{sid} changed in the last {min_age_hours} hours; nothing was moved")
        chosen.append(p)
    receipt = {"status": "started", "destination": dest, "moved": []}
    save = lambda: json.dump(receipt, open(receipt_path, "w"), ensure_ascii=False, indent=1)
    save()
    try:
        for p in chosen:
            sid, project = os.path.basename(p)[:-6], os.path.basename(os.path.dirname(p))
            move_file(p, os.path.join(dest, "projects", project, sid + ".jsonl"), receipt["moved"])
            if os.path.isdir(p[:-6]):
                move_tree(p[:-6], os.path.join(dest, "projects", project, sid), receipt["moved"])
            history = os.path.join(CONFIG, "file-history", sid)
            if os.path.isdir(history):
                move_tree(history, os.path.join(dest, "file-history", sid), receipt["moved"])
            env = os.path.join(CONFIG, "session-env", sid)
            if os.path.isdir(env) and not os.listdir(env):
                os.rmdir(env)
            folder = os.path.dirname(p)                    # leave no project folder that holds nothing
            if all(x == "memory" and not os.listdir(os.path.join(folder, x)) for x in os.listdir(folder)):
                for x in os.listdir(folder):
                    os.rmdir(os.path.join(folder, x))
                os.rmdir(folder)
            save()
        write_index(dest)
        receipt["status"] = "moved"
    except BaseException as exc:
        receipt["status"], receipt["error"] = "partial", str(exc)
        raise
    finally:
        save()
    print("moved", len(chosen), "transcripts,", len(receipt["moved"]), "files to", dest)


if __name__ == "__main__":
    {"list": cmd_list, "move": cmd_move}[sys.argv[1]](*sys.argv[2:])
