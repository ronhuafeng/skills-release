"""Add one verified staging root to the live store, and read the result back.

`install` only creates files that do not exist. It never replaces, rewrites,
or removes anything, and it runs at most once per staging root.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from . import core, rebuild

RECEIPT = "install-receipt.json"
READBACK = "readback-receipt.json"


def _manifest(root: Path) -> dict:
    try:
        return json.loads((root / "manifest.json").read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise core.InputError(f"{root} has no readable manifest") from exc


def _targets(store: core.Store, entry: dict) -> tuple[Path, Path]:
    relative = Path(entry["transcript"]).relative_to("projects")
    return store.projects / relative, store.app_sessions / f"{entry['session']}.json"


def _create(path: Path, data: bytes) -> None:
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(data)


def install(store: core.Store, root: Path) -> dict:
    root = Path(root)
    manifest = _manifest(root)
    receipt_path = root / RECEIPT
    if receipt_path.exists():
        raise core.SourceError(f"{root} was already installed or attempted; an install is never repeated")
    rebuild.verify(store, root)

    live_cli = set(store.transcripts())
    live_sessions = set(store.metas())
    for entry in manifest["sessions"]:
        transcript, record = _targets(store, entry)
        if not transcript.parent.is_dir():
            raise core.SourceError(f"project directory {transcript.parent.name} is not in the live store")
        if transcript.exists() or record.exists() or transcript.with_suffix("").exists() \
                or entry["cli_session"] in live_cli or entry["session"] in live_sessions:
            raise core.SourceError(f"{entry['session']} already exists in the live store")

    def depth(entry: dict) -> int:
        by_id = {e["session"]: e for e in manifest["sessions"]}
        count, parent = 0, entry["parent"]
        while parent is not None:
            count, parent = count + 1, by_id[parent]["parent"]
        return count

    receipt = {"schema_version": core.SCHEMA_VERSION, "status": "started", "family": manifest["family"],
               "transcripts": [], "side_files": [], "session_records": []}

    def record_progress() -> None:
        receipt_path.write_text(json.dumps(receipt, ensure_ascii=False, indent=1) + "\n")

    record_progress()
    try:
        # Transcripts and their side files first: a session record must never precede what it describes.
        for entry in manifest["sessions"]:
            transcript, _ = _targets(store, entry)
            _create(transcript, (root / entry["transcript"]).read_bytes())
            receipt["transcripts"].append(str(transcript))
            for item in entry.get("attachments", []):
                target = store.projects / Path(item["path"]).relative_to("projects")
                target.parent.mkdir(parents=True, exist_ok=True)
                _create(target, (root / item["path"]).read_bytes())
                receipt["side_files"].append(str(target))
            record_progress()
        for entry in sorted(manifest["sessions"], key=depth):
            _, record = _targets(store, entry)
            _create(record, (root / entry["session_record"]).read_bytes())
            receipt["session_records"].append(str(record))
            record_progress()
    except OSError as exc:
        receipt["status"] = "partial"
        receipt["error"] = str(exc)
        record_progress()
        raise core.SourceError(f"install stopped part way: {exc}; see {receipt_path}") from exc
    receipt["status"] = "installed"
    record_progress()
    return {"schema_version": core.SCHEMA_VERSION, "status": "installed", "family": manifest["family"],
            "sessions": [entry["session"] for entry in manifest["sessions"]],
            "restart_required": True, "receipt": str(receipt_path)}


def readback(store: core.Store, root: Path) -> dict:
    """Check the installed files after the app has had its chance to load and rewrite them."""
    root = Path(root)
    manifest = _manifest(root)
    try:
        receipt = json.loads((root / RECEIPT).read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise core.SourceError(f"{root} has no install receipt") from exc
    if receipt.get("status") != "installed":
        raise core.SourceError(f"the install of {root} is {receipt.get('status')!r}, not installed")

    sessions = []
    for entry in manifest["sessions"]:
        transcript, record_path = _targets(store, entry)
        staged = (root / entry["transcript"]).read_bytes()
        try:
            live = transcript.read_bytes()
            record = json.loads(record_path.read_text())
        except (OSError, json.JSONDecodeError) as exc:
            raise core.SourceError(f"{entry['session']}: an installed file is missing or unreadable") from exc
        if live[:len(staged)] != staged:
            raise core.SourceError(f"{entry['session']}: the live transcript no longer begins with what was installed")
        expected = {"sessionId": entry["session"], "cliSessionId": entry["cli_session"],
                    "forkedFromSessionId": entry["parent"], "title": entry["title"]}
        found = {key: record.get(key) for key in expected}
        if found != expected:
            raise core.SourceError(f"{entry['session']}: the live session record reads {found}, expected {expected}")
        for item in entry.get("attachments", []):
            target = store.projects / Path(item["path"]).relative_to("projects")
            if not target.is_file() or target.stat().st_size != item["bytes"]:
                raise core.SourceError(f"{entry['session']}: installed side file {item['name']} is missing or changed")
        sessions.append({"session": entry["session"], "title": entry["title"], "parent": entry["parent"],
                         "transcript_grew": len(live) > len(staged),
                         "side_files": len(entry.get("attachments", []))})
    result = {"schema_version": core.SCHEMA_VERSION, "status": "read back", "family": manifest["family"],
              "sessions": sessions}
    (root / READBACK).write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n")
    return result
