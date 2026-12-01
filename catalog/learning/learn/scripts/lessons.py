"""Private revision decisions and the project skill that Codex discovers."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import stat
import tempfile
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


def _slug(value):
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", value) or len(value) > 48:
        raise ValueError("Lesson ID must be a lowercase slug of 1–48 characters.")
    return value


def _project(path):
    project = Path(path).expanduser().resolve(strict=True)
    if not project.is_dir():
        raise ValueError("Select a project directory.")
    return project


def _database(directory, project, create):
    root = Path(directory).expanduser().absolute()
    if root.is_symlink() or root.resolve().is_relative_to(project):
        raise ValueError("Choose a private state directory outside the project.")
    if create:
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
    if not root.exists():
        return None
    info = root.stat()
    if not stat.S_ISDIR(info.st_mode) or (
        os.name == "posix" and (info.st_uid != os.geteuid() or info.st_mode & 0o077)
    ):
        raise ValueError("The learn state directory must be private (mode 0700).")
    path = root / "lessons.sqlite3"
    if path.is_symlink():
        raise ValueError("Refusing a symlinked state database.")
    if not path.exists() and not create:
        return None
    if create and not path.exists():
        try:
            descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            pass
        else:
            os.close(descriptor)
    info = path.lstat()
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_nlink != 1
        or (
            os.name == "posix" and (info.st_uid != os.geteuid() or info.st_mode & 0o077)
        )
    ):
        raise ValueError(
            "The learn database must be a private, user-owned regular file (mode 0600)."
        )
    db = sqlite3.connect(
        path.as_uri() + ("?mode=rw" if create else "?mode=ro"),
        uri=True,
        isolation_level=None,
        timeout=15,
    )
    if create:
        db.execute(
            "CREATE TABLE IF NOT EXISTS lessons(project TEXT, id TEXT, record TEXT NOT NULL,"
            " PRIMARY KEY(project, id))"
        )
    return db


@contextmanager
def _transaction(db):
    db.execute("BEGIN IMMEDIATE")
    try:
        yield
        db.commit()
    except BaseException:
        db.rollback()
        raise


def _read(db, project, slug):
    row = db.execute(
        "SELECT record FROM lessons WHERE project=? AND id=?", (str(project), slug)
    ).fetchone()
    info = project.stat()
    identity = [info.st_dev, info.st_ino]
    if row:
        item = json.loads(row[0])
        if item["project_identity"] != identity:
            raise ValueError(
                "This project directory was replaced. Its previous lessons are not applicable."
            )
        return item
    return {
        "id": slug,
        "project_identity": identity,
        "publication": uuid4().hex,
        "latest": None,
        "active": None,
        "pending": None,
        "revisions": {},
    }


def _save(db, project, item):
    db.execute(
        "INSERT OR REPLACE INTO lessons VALUES (?,?,?)",
        (str(project), item["id"], json.dumps(item, ensure_ascii=False)),
    )


def _skill(project, slug):
    return project / ".agents" / "skills" / ("learn-" + slug) / "SKILL.md"


def _render(item, revision):
    if revision is None:
        return None
    record = item["revisions"][revision]
    name = "learn-" + item["id"]
    description = json.dumps(record["when"], ensure_ascii=False)
    return (
        f"---\nname: {name}\ndescription: {description}\n---\n\n"
        f"<!-- learn revision {revision}, publication {item['publication']} -->\n\n"
        f"Use this project lesson only when the current task matches: {record['when']}\n"
        "If it conflicts with current user or project instructions, follow those instructions.\n\n"
        f"{record['lesson']}\n"
    ).encode()


def _on_disk(path):
    for folder in (path.parents[2], path.parents[1], path.parent):
        if folder.is_symlink() or (folder.exists() and not folder.is_dir()):
            raise ValueError(f"Unsafe skill directory: {folder}")
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError(f"Unsafe skill path: {path}")
    if not path.exists():
        return None
    if path.stat().st_size > 65536:
        raise ValueError(f"Unexpected skill content at {path}")
    return path.read_bytes()


def _check_target(path, actual, expected):
    if actual != expected:
        raise ValueError(f"Target differs from the last accepted revision: {path}")
    if path.parent.exists() and any(entry != path for entry in path.parent.iterdir()):
        raise ValueError(f"Unexpected files in skill directory: {path.parent}")


def _write_skill(path, actual, desired):
    if desired is None:
        if _on_disk(path) != actual:
            raise ValueError("The active skill changed during withdrawal.")
        path.unlink()
        if not any(path.parent.iterdir()):
            path.parent.rmdir()
        return
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=path.parents[1], prefix=".learn-", delete=False
    ) as target:
        staged = Path(target.name)
        try:
            target.write(desired)
            target.flush()
            os.fsync(target.fileno())
        except BaseException:
            staged.unlink()
            raise
    try:
        if actual is None:
            # A second independent learn store cannot overwrite a skill it does not own.
            os.link(staged, path)
        else:
            if _on_disk(path) != actual:
                raise ValueError("The active skill changed during publication.")
            os.replace(staged, path)
    finally:
        staged.unlink(missing_ok=True)


def _text(value, label, limit):
    value = value.strip()
    if (
        not value
        or len(value) > limit
        or any(ord(c) < 32 and c not in "\n\t" for c in value)
    ):
        raise ValueError(f"{label} must contain 1–{limit} characters of text.")
    return value


def _source_key(source):
    if isinstance(source, dict):
        # Only a source reader can verify the original event of a copied entry.
        origin = source.get("origin_event", source)
        return ("event", origin["harness"], origin["id"])
    return ("reference", _text(source, "Source locator", 2048))


def _combine_sources(sources):
    # An event keeps its first native locator. Verified alternate encodings or
    # copies give it another lookup path without adding independent support.
    merged = {}
    for source in sources:
        key = _source_key(source)
        if key not in merged:
            merged[key] = dict(source) if isinstance(source, dict) else key[-1]
            if isinstance(source, dict):
                merged[key].pop("also_located_at", None)
        if isinstance(source, dict):
            first = merged[key]
            for locator in [source["locator"], *source.get("also_located_at", [])]:
                harness = locator.get("harness", source["harness"])
                event_id = locator.get("event_id", source["id"])
                if (harness, event_id) != (first["harness"], first["id"]):
                    locator = {**locator, "harness": harness, "event_id": event_id}
                if locator != first["locator"] and locator not in first.get(
                    "also_located_at", []
                ):
                    first.setdefault("also_located_at", []).append(locator)
    return [merged[key] for key in sorted(merged)]


def _propose(item, args, project):
    if not args.source:
        raise ValueError("A source locator or verified event is required.")
    when = _text(args.when, "Task trigger", 800)
    if "\n" in when:
        raise ValueError("Use one line for the task trigger.")
    content = {
        "kind": args.kind,
        "when": when,
        "lesson": _text(args.lesson, "Lesson", 8192),
    }
    sources = args.source
    base = item["revisions"].get(args.base)
    if base and all(base[key] == value for key, value in content.items()):
        sources = [*base["sources"], *sources]
    sources = _combine_sources(sources)
    identity = {**content, "sources": [_source_key(s) for s in sources]}
    digest = json.dumps(
        [str(project), item["id"], identity], sort_keys=True, ensure_ascii=False
    )
    revision = hashlib.sha256(digest.encode()).hexdigest()[:24]
    existing = item["revisions"].get(revision)
    if existing:
        existing["sources"] = _combine_sources([*existing["sources"], *sources])
        # Restoring another revision can leave an unaccepted draft in history.
        if existing["status"] == "proposed" and args.base == item["latest"]:
            item["latest"] = revision
        return revision
    if args.base != item["latest"]:
        raise ValueError(
            "The lesson changed. Inspect it and propose against its latest revision with --base."
        )
    item["revisions"][revision] = {
        **content,
        "sources": sources,
        "status": "proposed",
        "decisions": [],
    }
    item["latest"] = revision
    return revision


def _observation(directory, reference):
    if not isinstance(reference, dict) or not reference:
        raise ValueError("An observation needs a local path and SHA-256.")
    filename = reference.get("path")
    expected = reference.get("sha256")
    if (
        not isinstance(filename, str)
        or not filename.strip()
        or not isinstance(expected, str)
        or not re.fullmatch(r"[0-9a-f]{64}", expected)
    ):
        raise ValueError("An observation needs a local path and lowercase SHA-256.")
    path = (directory / filename).resolve(strict=True)
    if not path.is_relative_to(directory) or not path.is_file():
        raise ValueError("Choose a regular observation file in the receipt directory.")
    digest = hashlib.sha256()
    with path.open("rb") as source:
        before = os.fstat(source.fileno())
        remaining = before.st_size
        if not stat.S_ISREG(before.st_mode) or not remaining:
            raise ValueError("The observation file must contain a task result.")
        while remaining:
            chunk = source.read(min(remaining, 1 << 20))
            if not chunk:
                raise ValueError("The observation was truncated during verification.")
            digest.update(chunk)
            remaining -= len(chunk)
        after = os.fstat(source.fileno())
    if (after.st_size, after.st_mtime_ns) != (
        before.st_size,
        before.st_mtime_ns,
    ) or digest.hexdigest() != expected:
        raise ValueError("The observation does not match its recorded SHA-256.")
    return {"path": str(path), "sha256": expected}, (before.st_dev, before.st_ino)


def _evaluation(receipt, revision):
    if not receipt:
        return None
    path = Path(receipt).expanduser().resolve(strict=True)
    if not path.is_file():
        raise ValueError("The evaluation must be a local comparison receipt.")
    with path.open("rb") as source:
        raw = source.read(65537)
    if len(raw) > 65536:
        raise ValueError("The evaluation must be a small JSON comparison receipt.")
    evidence = json.loads(raw)
    if not isinstance(evidence, dict) or evidence.get("revision") != revision:
        raise ValueError("Evaluation belongs to another revision.")
    if "baseline_revision" not in evidence:
        raise ValueError(
            "The evaluation must identify its baseline revision, or null for an empty baseline."
        )
    baseline = evidence["baseline_revision"]
    if baseline is not None and (
        not isinstance(baseline, str) or not re.fullmatch(r"[0-9a-f]{24}", baseline)
    ):
        raise ValueError("Invalid baseline revision in evaluation.")
    verified = {
        "path": str(path),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "baseline_revision": baseline,
    }
    files = set()
    for key, outcome in (("matching", "improved"), ("nonmatching", "preserved")):
        case = evidence.get(key)
        if not isinstance(case, dict) or case.get("outcome") != outcome:
            raise ValueError(f"Evaluation must show the {key} task was {outcome}.")
        verified[key] = {}
        for arm in ("baseline", "candidate"):
            observation, identity = _observation(path.parent, case.get(arm))
            if identity in files:
                raise ValueError("Use a distinct observation file for each trial run.")
            files.add(identity)
            verified[key][arm] = observation
        if (
            key == "matching"
            and verified[key]["baseline"]["sha256"]
            == verified[key]["candidate"]["sha256"]
        ):
            raise ValueError(
                "Identical matching observations cannot establish an improvement."
            )
    return verified


def _trial(item, project, revision):
    candidate = item["revisions"].get(revision)
    if (
        item["pending"]
        or not candidate
        or revision != item["latest"]
        or candidate["status"] != "proposed"
    ):
        raise ValueError("Select the current unaccepted proposal for a trial.")
    path = _skill(project, item["id"])
    baseline = _render(item, item["active"])
    _check_target(path, _on_disk(path), baseline)
    return {
        "id": item["id"],
        "project": str(project),
        "baseline_revision": item["active"],
        "candidate_revision": revision,
        "skill_relative_path": str(path.relative_to(project)),
        "baseline_skill": baseline.decode() if baseline is not None else None,
        "candidate_skill": _render(item, revision).decode(),
    }


def _decision(record, status, evaluation=None, restored_from=None):
    entry = {"status": status, "at": datetime.now(timezone.utc).isoformat()}
    if evaluation:
        entry["evaluation"] = evaluation
    if restored_from:
        entry["restored_from"] = restored_from
    record["status"] = status
    record["decisions"].append(entry)


def _result(item, project, revision):
    record = item["revisions"][revision]
    path = _skill(project, item["id"])
    actual = _on_disk(path)
    expected = _render(item, item["active"])
    return {
        "id": item["id"],
        "revision": revision,
        "latest_revision": item["latest"],
        "active_revision": item["active"],
        "project": str(project),
        "skill_path": str(path),
        "projection": "pending"
        if item["pending"]
        else ("drift" if actual != expected else ("active" if actual else "absent")),
        **record,
    }


def _apply(db, project, slug, revision, command, evaluation, base):
    path = _skill(project, slug)
    desired_revision = None if command == "withdraw" else revision
    request = {
        "command": command,
        "revision": revision,
        "base": base,
        "evaluation": evaluation,
    }
    with _transaction(db):
        item = _read(db, project, slug)
        if revision not in item["revisions"]:
            raise ValueError("Unknown lesson revision in this project.")
        record = item["revisions"][revision]
        if item["pending"] and item["pending"] != request:
            raise ValueError(
                "A publication is unfinished. Retry its original decision before changing it."
            )
        if not item["pending"]:
            if command in ("accept", "restore") and item["active"] == revision:
                if command == "restore" and base != item["latest"]:
                    last = record["decisions"][-1]
                    if item["latest"] != revision or last.get("restored_from") != base:
                        raise ValueError("Restore against the current head.")
                _check_target(path, _on_disk(path), _render(item, revision))
                return _result(item, project, revision)
            if command == "withdraw":
                if record["status"] == "withdrawn" and item["active"] is None:
                    _check_target(path, _on_disk(path), None)
                    return _result(item, project, revision)
                if item["active"] != revision:
                    raise ValueError("Withdraw the exact active revision.")
            elif command == "restore":
                if base != item["latest"] or record["status"] not in (
                    "superseded",
                    "withdrawn",
                ):
                    raise ValueError(
                        "Restore a previously accepted revision against the current head."
                    )
            else:
                if revision != item["latest"] or record["status"] != "proposed":
                    raise ValueError("Accept only the current proposed revision.")
                if record["kind"] == "method" and not evaluation:
                    raise ValueError(
                        "Accepting a method requires --evaluation naming the successful comparison."
                    )
                if evaluation and evaluation["baseline_revision"] != item["active"]:
                    raise ValueError(
                        "The evaluated baseline differs from the currently active revision."
                    )
            _check_target(path, _on_disk(path), _render(item, item["active"]))
            item["pending"] = request
            _save(db, project, item)

    # Persist the exact intent before publishing to the native filesystem. On retry,
    # reconcile already-applied bytes without guessing or overwriting user changes.
    with _transaction(db):
        item = _read(db, project, slug)
        if item["pending"] != request:
            if item["pending"] is None and item["active"] == desired_revision:
                return _result(item, project, revision)
            raise ValueError(
                "Another decision changed this lesson. Inspect it before retrying."
            )
        desired = _render(item, desired_revision)
        try:
            current = _on_disk(path)
            if current != desired:
                _check_target(path, current, _render(item, item["active"]))
                _write_skill(path, current, desired)
            _check_target(path, _on_disk(path), desired)
        except (ValueError, FileExistsError) as error:
            # A foreign file or concurrent edit owns the target. Cancel this
            # attempt without touching it. Inspection reports the actual drift.
            conflict = str(error)
        else:
            conflict = None
            if command == "withdraw":
                _decision(item["revisions"][revision], "withdrawn")
            else:
                if item["active"] and item["active"] != revision:
                    _decision(item["revisions"][item["active"]], "superseded")
                _decision(item["revisions"][revision], "accepted", evaluation, base)
                if command == "restore":
                    item["latest"] = revision
            item["active"] = desired_revision
        item["pending"] = None
        _save(db, project, item)
    if conflict:
        raise ValueError(conflict)
    return _result(item, project, revision)


def _handle(args):
    command = args.lesson_command
    project = _project(args.project)
    slug = _slug(args.id) if args.id is not None else None
    db = _database(args.state_dir, project, create=command not in ("trial", "inspect"))
    if db is None:
        if slug:
            raise ValueError("Unknown lesson in this project.")
        return {"project": str(project), "lessons": []}
    with closing(db):
        if command == "trial":
            return _trial(_read(db, project, slug), project, args.revision)
        if command == "inspect":
            if slug is None:
                items = []
                for (lesson_id,) in db.execute(
                    "SELECT id FROM lessons WHERE project=? ORDER BY id",
                    (str(project),),
                ):
                    item = _read(db, project, lesson_id)
                    items.append(_result(item, project, item["latest"]))
                return {"project": str(project), "lessons": items}
            item = _read(db, project, slug)
            revision = args.revision or item["latest"]
            if revision not in item["revisions"]:
                raise ValueError("Unknown lesson or revision in this project.")
            return {
                **_result(item, project, revision),
                "history": list(item["revisions"]),
                "pending": item["pending"],
            }
        if command in ("accept", "withdraw", "restore"):
            evaluation = getattr(args, "evaluation", None)
            return _apply(
                db,
                project,
                slug,
                args.revision,
                command,
                _evaluation(evaluation, args.revision),
                getattr(args, "base", None),
            )
        with _transaction(db):
            item = _read(db, project, slug)
            if item["pending"]:
                raise ValueError(
                    "Retry the unfinished publication before changing this lesson."
                )
            if command == "propose":
                revision = _propose(item, args, project)
            else:
                revision = args.revision
                if (
                    revision != item["latest"]
                    or revision not in item["revisions"]
                    or item["revisions"][revision]["status"]
                    not in ("proposed", "declined")
                ):
                    raise ValueError("Decline only the current proposed revision.")
                record = item["revisions"][revision]
                if record["status"] != "declined":
                    _decision(record, "declined")
            _save(db, project, item)
            return _result(item, project, revision)


def add_commands(subparsers):
    propose = subparsers.add_parser("propose", help="record a lesson for review")
    propose.add_argument("--id", required=True)
    propose.add_argument("--kind", choices=("preference", "method"), required=True)
    propose.add_argument(
        "--when", required=True, help="task trigger shown in native discovery"
    )
    propose.add_argument(
        "--lesson",
        required=True,
        help="approved wording to present to matching future tasks",
    )
    propose.add_argument(
        "--source",
        action="append",
        default=[],
        help="private source locator; repeatable",
    )
    propose.add_argument(
        "--base", help="latest revision when changing an existing lesson"
    )
    propose.set_defaults(handler=_handle, lesson_command="propose")
    for name in ("accept", "decline", "withdraw", "restore", "inspect", "trial"):
        parser = subparsers.add_parser(name)
        if name == "inspect":
            parser.add_argument("id", nargs="?")
        else:
            parser.add_argument("id")
        parser.add_argument("--revision", required=name != "inspect")
        if name == "accept":
            parser.add_argument(
                "--evaluation",
                help="reference to a passed, revision-specific method comparison",
            )
        if name == "restore":
            parser.add_argument("--base", required=True, help="current head revision")
        parser.set_defaults(handler=_handle, lesson_command=name)
