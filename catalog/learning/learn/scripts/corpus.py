"""Read every entry in a fixed, project-local session inventory."""

import hashlib
import json
import os
import tempfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path


def _save(path, value):
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, delete=False
    ) as handle:
        temporary = Path(handle.name)
        try:
            json.dump(value, handle, ensure_ascii=False, separators=(",", ":"))
            handle.write("\n")
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise
    os.replace(temporary, path)


def _snapshot(path):
    if path is None:
        return None
    try:
        st = Path(path).lstat()
    except FileNotFoundError:
        return None
    return [st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns]


def _stamp():
    return datetime.now(timezone.utc).isoformat()


def review(project, output, adapters):
    """Inventory once, then publish an observation or an explicit gap for each item."""
    project = Path(project).resolve(strict=True)
    output = Path(output).expanduser().absolute()
    output.mkdir(mode=0o700, exist_ok=False)
    records = output / "sessions"
    records.mkdir(mode=0o700)
    started = _stamp()
    inventory = {}
    for name, adapter in adapters.items():
        try:
            manifest = adapter.inventory(project)
        except (OSError, ValueError, RuntimeError) as exc:
            manifest = {"items": [], "gaps": [str(exc)], "unavailable": True}
        seen = set()
        for item in manifest["items"]:
            key = [name, item["id"], item["path"]]
            token = hashlib.sha256(json.dumps(key).encode()).hexdigest()
            if token in seen:
                raise ValueError(
                    f"{name} returned the same physical inventory entry twice"
                )
            seen.add(token)
            item["result_file"] = f"sessions/{token}.json"
            try:
                item["fingerprint"] = _snapshot(item["path"])
            except OSError as exc:
                item["fingerprint"] = None
                item["stat_error"] = str(exc)
        inventory[name] = manifest
    _save(
        output / "inventory.json",
        {
            "project": str(project),
            "started_at": started,
            "inventoried_at": _stamp(),
            "sources": inventory,
        },
    )

    totals = {}
    for name, manifest in inventory.items():
        counts = Counter()
        roles = Counter()
        for item in manifest["items"]:
            try:
                if not item["fingerprint"]:
                    raise ValueError(
                        item.get("stat_error")
                        or "no readable physical session at inventory"
                    )
                if _snapshot(item["path"]) != item["fingerprint"]:
                    raise ValueError("session changed after inventory")
                result = adapters[name].review_session(project, item, manifest)
                if _snapshot(item["path"]) != item["fingerprint"]:
                    raise ValueError("session changed during review")
                if not isinstance(result["events"], list) or not result["coverage"].get(
                    "status"
                ):
                    raise ValueError("reader did not return session coverage")
            except (OSError, ValueError, RuntimeError) as exc:
                result = {
                    "events": [],
                    "coverage": {"status": "unavailable", "gaps": [str(exc)]},
                }
            _save(
                output / item["result_file"],
                {"source_harness": name, "item": item, **result},
            )
            counts[result["coverage"]["status"]] += 1
            roles.update(event["role"] for event in result["events"])
        totals[name] = {
            "listed": len(manifest["items"]),
            "recorded": sum(counts.values()),
            "session_status": dict(counts),
            "event_roles": dict(roles),
            "inventory_gaps": manifest["gaps"],
        }
    summary = {
        "project": str(project),
        "output": str(output),
        "started_at": started,
        "finished_at": _stamp(),
        "sources": totals,
    }
    _save(output / "summary.json", summary)
    return summary
