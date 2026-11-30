"""Report the state of a rebuilt family's sources, and remove what the app leaves behind.

The app owns archiving and deleting a session. `sweep` removes only the
transcript files of a source the app has already deleted, and only while those
files are still exactly what the rebuild read.
"""

from __future__ import annotations

import json
from pathlib import Path

from . import core, install, rebuild

SWEEP_RECEIPT = "sweep-receipt.json"


def _candidates(manifest: dict) -> list[dict]:
    rebuilt = [dict(source, kind="rebuilt") for source in manifest["sources"]]
    dropped = [dict(member, kind="dropped") for member in manifest["dropped_members"] if "source" in member]
    return rebuilt + dropped


def _file_state(entry: dict, index: dict[str, Path]) -> str:
    path = index.get(entry["id"])
    if path is None:
        return "absent"
    try:
        core.check_frozen({"files": [entry]}, index)
    except core.SourceError:
        return "changed"
    return "unchanged" if path.stat().st_size == entry["bytes"] else "changed"


def _carried(manifest: dict) -> dict[str, list[dict]]:
    """Side files of each source transcript file that a rebuilt session now holds."""
    out: dict[str, list[dict]] = {}
    for entry in manifest["sessions"]:
        for item in entry.get("attachments", []):
            out.setdefault(item["from"], []).append(item)
    return out


def sources(store: core.Store, root: Path) -> dict:
    root = Path(root)
    manifest = install._manifest(root)
    if not (root / install.READBACK).exists():
        raise core.SourceError(f"{root} has not been read back after install")
    metas, index = store.metas(), store.transcripts()
    carried = _carried(manifest)
    out = []
    for candidate in _candidates(manifest):
        session = candidate["session"]
        files = candidate["source"]["files"]
        ids = {f["id"] for f in files}
        states = {f["id"]: _file_state(f, index) for f in files}
        shared = sorted(other for other, meta in metas.items() if other != session
                        and ids & {meta["cliSessionId"], *meta.get("priorCliSessionIds", [])})
        marker = store.app_sessions / f"deleted_{session.removeprefix('local_')}"
        if session in metas:
            state = "archived" if metas[session].get("isArchived") else "present"
        else:
            state = "deleted" if marker.exists() else "unknown"
        blockers = [reason for present, reason in (
            (state != "deleted", f"the app has not deleted it ({state})"),
            ("changed" in states.values(), "a transcript changed after the rebuild read it"),
            (bool(shared), "another live session uses one of its transcript files"),
        ) if present]
        out.append({
            "session": session, "title": candidate.get("title"), "kind": candidate["kind"], "state": state,
            "changed_since_build": "changed" in states.values(),
            "transcript_files": [{"id": f["id"], "state": states[f["id"]], "bytes": f["bytes"]} for f in files],
            "carried_side_files": sum(len(carried.get(f["id"], [])) for f in files),
            "sweepable": not blockers and "unchanged" in states.values(), "blockers": blockers,
        })
    return {"schema_version": core.SCHEMA_VERSION, "status": "listed", "family": manifest["family"],
            "sources": out}


def sweep(store: core.Store, root: Path) -> dict:
    root = Path(root)
    install.readback(store, root)           # the rebuilt sessions must still be intact before a source goes
    listing = sources(store, root)
    index = store.transcripts()
    carried = _carried(install._manifest(root))
    removed, kept, side_removed, side_kept = [], [], 0, []
    for source in listing["sources"]:
        if not source["sweepable"]:
            if any(f["state"] != "absent" for f in source["transcript_files"]):
                kept.append({"session": source["session"], "blockers": source["blockers"]})
            continue
        for entry in source["transcript_files"]:
            if entry["state"] != "unchanged":
                continue
            path = index[entry["id"]]
            base = path.with_suffix("")
            # A side file goes only when a rebuilt session holds it and the source copy is still that file.
            for item in carried.get(entry["id"], []):
                original = base / item["kind"] / item["name"]
                if original.is_file() and rebuild._sha256(original) == item["source_sha256"]:
                    original.unlink()
                    side_removed += 1
            if base.is_dir():
                (base / "custom-title.json").unlink(missing_ok=True)   # the deleted session's own title file
                for folder in [base / kind for kind in rebuild.ATTACHMENT_KINDS] + [base]:
                    if folder.is_dir() and not any(folder.iterdir()):
                        folder.rmdir()
                if base.exists():
                    side_kept.append({"session": source["session"], "directory": str(base),
                                      "files": sum(1 for p in base.rglob("*") if p.is_file())})
            path.unlink()
            removed.append({"session": source["session"], "file": str(path), "bytes": entry["bytes"]})
    receipt_path = root / SWEEP_RECEIPT
    history = json.loads(receipt_path.read_text()) if receipt_path.exists() else []
    history.append({"removed": removed, "kept": kept, "side_files_removed": side_removed,
                    "side_directories_kept": side_kept})
    receipt_path.write_text(json.dumps(history, ensure_ascii=False, indent=1) + "\n")
    return {"schema_version": core.SCHEMA_VERSION, "status": "swept", "family": listing["family"],
            "removed": removed, "kept": kept, "bytes_removed": sum(r["bytes"] for r in removed),
            "side_files_removed": side_removed, "side_directories_kept": side_kept}
