#!/usr/bin/env python3
"""Move each side file of a lineage family beside the member whose records use it.

Reference implementation of commands/rehome.md. Run the two check scripts
between and after the steps; they share no code with this one.

  rehome.py plan   <session-prefix>                       show what would move
  rehome.py apply  <session-prefix> <out-dir> <running>   copy; writes <out-dir>/receipt.json
  rehome.py finish <receipt.json> <backup-dir> <running>  repoint references, remove originals

<running> is a JSON file: the list of transcript file ids (`cliSessionId` and
`priorCliSessionIds`, not `local_…` ids) of the sessions the app's session tools
report as running. Only the app knows that, so it is required; `[]` when none.
Keep <out-dir> and <backup-dir> in a temporary directory.
"""
import collections, glob, hashlib, json, os, re, subprocess, sys
import store as sm

SIDE_PATH = re.compile(rb"/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/(subagents|tool-results|workflows)/")
TOKEN = re.compile(r'toolu_[A-Za-z0-9_]+|"agentId":\s*"([A-Za-z0-9_-]+)"')


def assign(prefix):
    ms, fam, members = sm.load_family(prefix)
    live = [s for s in fam if members[s].source]
    tools, agents_seen, rests = {}, {}, {}
    for s in live:
        t, a, r = set(), set(), collections.defaultdict(list)
        for rec in members[s].own:
            raw = rec.raw
            if "toolu_" in raw or '"agentId"' in raw:
                for m in TOKEN.finditer(raw):
                    (a if m.group(1) else t).add(m.group(1) or m.group(0))
            for kind in ("tool-results", "workflows"):
                marker, pos = f"/{kind}/", raw.find(f"/{kind}/")
                while pos >= 0:
                    r[kind].append(raw[pos + len(marker): pos + len(marker) + 300])
                    pos = raw.find(marker, pos + 1)
        tools[s], agents_seen[s], rests[s] = t, a, r
    files = {s: sm.side_files(members[s]) for s in live}
    # a side directory whose transcript is gone holds files too; they have no holder among the members
    known = {f["id"] for s in live for f in members[s].source["files"]}
    for project in sorted({members[s].project for s in live}):
        for d in sorted(glob.glob(os.path.join(sm.PROJECTS, project, "*", ""))):
            cli = os.path.basename(d.rstrip(os.sep))
            if cli in known or cli == "memory" or os.path.exists(d.rstrip(os.sep) + ".jsonl"):
                continue
            items = []
            for kind in sm.KINDS:
                for root, _, names in os.walk(os.path.join(d, kind)):
                    for fn in names:
                        full = os.path.join(root, fn)
                        items.append({"from": cli, "kind": kind, "name": os.path.relpath(full, os.path.join(d, kind)), "path": full})
            if items:
                files["no transcript:" + cli] = items
    order = lambda holder: ([holder] if holder in live else []) + [s for s in live if s != holder]
    here = lambda holder: holder if holder in live else None

    groups = collections.defaultdict(list)             # (holder, from, agent) -> files
    for s, items in files.items():
        for it in items:
            it["holder"] = s
            a = sm.agent_of(it["name"]) if it["kind"] == "subagents" else None
            if a:
                groups[(s, it["from"], a)].append(it)
    meta = {}
    for key, items in groups.items():
        m = next((i for i in items if i["name"].endswith(".meta.json")), None)
        try:
            meta[key] = json.load(open(m["path"])) if m else {}
        except Exception:
            meta[key] = {}
    owner_of_agent, why = {}, {}
    for key in groups:                                 # launched from a main transcript
        holder, _, agent = key
        tid = meta[key].get("toolUseId")
        for s in order(holder):
            if (tid and tid in tools[s]) or agent in agents_seen[s]:
                owner_of_agent[key], why[key] = s, "launched in its records"; break
    by_agent = {(k[0], k[2]): k for k in groups}
    progress = True
    while progress:                                    # launched by another subagent
        progress = False
        for key in groups:
            if key in owner_of_agent:
                continue
            pa = meta[key].get("parentAgentId")
            pk = by_agent.get((key[0], pa)) or next((k for k in owner_of_agent if k[2] == pa), None)
            if pk in owner_of_agent:
                owner_of_agent[key], why[key], progress = owner_of_agent[pk], "launched by a subagent it holds", True
    out = []
    for key, items in groups.items():
        for it in items:
            it["owner"], it["why"] = owner_of_agent.get(key, here(key[0])), why.get(key, "no reference found")
            out.append(it)
    agent_text = {}

    def text(key):
        if key not in agent_text:
            agent_text[key] = "".join(open(i["path"], errors="replace").read() for i in groups[key] if i["name"].endswith(".jsonl"))
        return agent_text[key]
    for s, items in files.items():
        for it in items:
            if "owner" in it:
                continue
            name, kind = it["name"], it["kind"]
            hit = next((m for m in order(s) if any(r.startswith(name) for r in rests[m].get(kind, ()))), None)
            if hit:
                it["owner"], it["why"] = hit, "named in its records"
            else:
                needle = f"/{kind}/{name}"
                via = next((k for k in groups if k in owner_of_agent and needle in text(k)), None)
                it["owner"], it["why"] = (owner_of_agent[via], "named by a subagent it holds") if via else (here(s), "no reference found")
            out.append(it)
    return ms, members, out


def target(members, it):
    owner = members[it["owner"]]
    return os.path.join(sm.PROJECTS, owner.project, owner.meta["cliSessionId"], it["kind"], it["name"])


def cmd_plan(prefix):
    ms, members, items = assign(prefix)
    moves = [i for i in items if i["owner"] and i["owner"] != i["holder"]]
    nobody = [i for i in items if not i["owner"]]          # in a directory without a transcript, used by no member
    print("side files", len(items), "| with their user", len(items) - len(moves) - len(nobody),
          "| to move", len(moves), "| bytes", sum(os.path.getsize(i["path"]) for i in moves),
          "| without a transcript and used by no member", len(nobody))
    print("reasons", dict(collections.Counter(i["why"] for i in items)))
    per = collections.Counter(i["owner"] for i in moves)
    for s, n in per.most_common():
        print(f"  {n:5} -> {s[6:14]} {ms[s].get('title')}")
    return ms, members, items, moves


def payload(it, owner_cli):
    """The bytes the file has beside its owner: a subagent transcript bears the owner's session id."""
    data = open(it["path"], "rb").read()
    if not (it["kind"] == "subagents" and it["name"].endswith(".jsonl")):
        return data
    out = []
    for line in data.split(b"\n"):
        if not line.strip():
            continue
        try:
            o = json.loads(line)
            if isinstance(o, dict) and "sessionId" in o:
                o["sessionId"] = owner_cli
            line = json.dumps(o, ensure_ascii=False, separators=(",", ":")).encode()
        except Exception:
            pass
        out.append(line + b"\n")
    return b"".join(out)


def guard(ms, fam, running_file):
    """The family's transcript file ids. Stops when a member is running, open, or the current session."""
    busy = set(json.load(open(running_file)))
    assert not any(str(b).startswith("local_") for b in busy), "<running> takes transcript file ids, not local_ ids"
    busy.add(os.environ.get("CLAUDE_CODE_SESSION_ID") or "")
    for f in glob.glob(os.path.join(sm.CONFIG, "sessions", "*.json")):      # an open session keeps a live process
        try:
            live = json.load(open(f))
            os.kill(int(live["pid"]), 0)
            busy.add(live["sessionId"])
        except (OSError, ValueError, KeyError):
            pass
    scope = set()
    for s in fam:
        scope.add(ms[s].get("cliSessionId")); scope.update(ms[s].get("priorCliSessionIds") or [])
    scope.discard(None)
    if scope & busy:
        raise SystemExit(f"a family member is running, open, or this session: {sorted(scope & busy)}")
    return scope


def cmd_apply(prefix, out, running_file):
    """Copy every misplaced side file beside its owner. Continues a receipt left `partial`."""
    ms, members, items, moves = cmd_plan(prefix)
    if not moves:
        print("nothing to move"); return
    guard(ms, sm.family_of(ms, moves[0]["owner"]), running_file)
    rp = os.path.join(out, "receipt.json")
    if os.path.exists(rp):
        receipt = json.load(open(rp))
        assert receipt["status"] == "partial", receipt["status"]
        receipt.pop("error", None)
    else:
        os.makedirs(out, exist_ok=False)
        receipt = {"status": "started", "family": sm.family_of(ms, moves[0]["owner"])[0], "copied": []}
    recorded = {c["source"] for c in receipt["copied"]}
    save = lambda: json.dump(receipt, open(rp, "w"), ensure_ascii=False, indent=1)
    save()
    try:
        for it in moves:
            if it["path"] in recorded:
                continue
            dst, owner_cli = target(members, it), members[it["owner"]].meta["cliSessionId"]
            data, entry = payload(it, owner_cli), {}
            if os.path.exists(dst):
                # the same file held twice in the family (or copied by an earlier run) is one file
                there = open(dst, "rb").read()
                if there == data:
                    entry["already_there"] = "same"
                elif it["name"].endswith(".jsonl") and data.endswith(b"\n") and there.startswith(data):
                    entry["already_there"] = "longer"      # the owner's copy went on after this one was taken
                elif it["name"].endswith(".jsonl") and SIDE_PATH.sub(rb"/ID/\1/", there) == SIDE_PATH.sub(rb"/ID/\1/", data):
                    entry["already_there"] = "repointed"   # the owner's copy already had its references repointed
                else:
                    raise SystemExit(f"a different file already has this place: {dst}")
            else:
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                fd = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "wb") as f:
                    f.write(data)
            receipt["copied"].append({"source": it["path"], "source_sha256": sm.sha(it["path"]), "created": dst,
                                      "owner": it["owner"], "holder": it["holder"] if it["holder"] in members else None, "kind": it["kind"], "name": it["name"],
                                      "why": it["why"], **entry})
            save()
        receipt["status"] = "copied"
    except BaseException as exc:
        receipt["status"], receipt["error"] = "partial", str(exc)
        raise
    finally:
        save()
    print("copied", len(receipt["copied"]), "files; receipt", rp)


# ---------------------------------------------------------------- move: repoint references, then remove the originals

def _moved(receipt):
    """old side-directory id -> kind -> [(name, new id)], longest name first."""
    table = {}
    for c in receipt["copied"]:
        old = os.path.basename(c["source"].split(f"/{c['kind']}/")[0])
        new = os.path.basename(c["created"].split(f"/{c['kind']}/")[0])
        table.setdefault(old.encode(), {}).setdefault(c["kind"].encode(), []).append((c["name"].encode(), new.encode()))
    for kinds in table.values():
        for names in kinds.values():
            names.sort(key=lambda x: len(x[0]), reverse=True)
    return table


def _repoint(data, table):
    count = 0
    for old, kinds in table.items():
        if old not in data:
            continue
        for kind, names in kinds.items():
            marker, pos, out = b"/" + old + b"/" + kind + b"/", 0, []
            while True:
                j = data.find(marker, pos)
                if j < 0:
                    out.append(data[pos:]); break
                rest = data[j + len(marker): j + len(marker) + 400]
                hit = next((new for name, new in names if rest.startswith(name)), None)
                out.append(data[pos:j] + (b"/" + hit + b"/" + kind + b"/" if hit else marker))
                count += hit is not None
                pos = j + len(marker)
            data = b"".join(out)
    return data, count


def cmd_finish(receipt_path, backup_dir, running_file):
    receipt = json.load(open(receipt_path))
    # a receipt that holds `rewritten` was already begun: run the final check, never this again
    assert receipt["status"] == "copied" and "rewritten" not in receipt, "repointing already began; run the final check"
    table = _moved(receipt)
    sources = {c["source"] for c in receipt["copied"]}
    # only the family's own transcripts and their subagent transcripts use these files;
    # another session that merely quotes such a path is left as it is
    ms, fam, members = sm.load_family(receipt["family"])
    scope = guard(ms, fam, running_file)
    receipt["scope"] = sorted(scope)
    candidates = []
    for cli in sorted(scope):
        candidates += glob.glob(os.path.join(sm.PROJECTS, "*", cli + ".jsonl"))
        candidates += glob.glob(os.path.join(sm.PROJECTS, "*", cli, "subagents", "**", "*.jsonl"), recursive=True)
    plan = []
    for p in candidates:
        if p in sources:
            continue                               # an original that is about to be removed
        st = os.stat(p)                            # before the read, so a later change is noticed
        data = open(p, "rb").read()
        if not any(b"/" + old + b"/" in data for old in table):
            continue
        new, n = _repoint(data, table)
        if n:
            plan.append((p, new, n, hashlib.sha256(data).hexdigest(), st))
    for c in receipt["copied"]:                    # nothing is removed unless every original still is what was copied
        assert os.path.isfile(c["created"]), c["created"]
        assert sm.sha(c["source"]) == c["source_sha256"], c["source"]
    receipt["rewritten"] = []
    for p, new, n, before, st in plan:
        bk = os.path.join(backup_dir, os.path.relpath(p, sm.PROJECTS))
        os.makedirs(os.path.dirname(bk), exist_ok=True)
        subprocess.run(["cp", "-c", p, bk], check=True)
        now = os.stat(p)
        if (now.st_size, now.st_mtime_ns) != (st.st_size, st.st_mtime_ns):
            raise SystemExit(f"{p} changed while it was being rewritten; nothing was replaced for it")
        tmp = p + ".rehome-tmp"
        with open(tmp, "wb") as f:
            f.write(new)
        os.chmod(tmp, st.st_mode & 0o777)
        os.utime(tmp, ns=(st.st_atime_ns, st.st_mtime_ns))
        os.replace(tmp, p)
        receipt["rewritten"].append({"path": p, "references": n, "sha256_before": before,
                                     "sha256_after": hashlib.sha256(new).hexdigest()})
        json.dump(receipt, open(receipt_path, "w"), ensure_ascii=False, indent=1)
    receipt["status"] = "repointed"
    json.dump(receipt, open(receipt_path, "w"), ensure_ascii=False, indent=1)
    removed = 0
    for c in receipt["copied"]:
        if sm.sha(c["source"]) != c["source_sha256"]:
            raise SystemExit(f"{c['source']} changed after it was copied; it and the originals after it are kept")
        os.remove(c["source"]); removed += 1
    for c in receipt["copied"]:                    # leave no empty directory behind
        d = os.path.dirname(c["source"])
        while os.path.isdir(d) and not os.listdir(d) and os.path.basename(d) != os.path.basename(os.path.dirname(sm.PROJECTS)):
            os.rmdir(d); d = os.path.dirname(d)
            if os.path.dirname(d) == sm.PROJECTS:
                break
    receipt["status"] = "moved"
    json.dump(receipt, open(receipt_path, "w"), ensure_ascii=False, indent=1)
    print("rewrote", len(plan), "files,", sum(x[2] for x in plan), "references; removed", removed, "originals")


if __name__ == "__main__":
    {"plan": cmd_plan, "apply": cmd_apply, "finish": cmd_finish}[sys.argv[1]](*sys.argv[2:])
