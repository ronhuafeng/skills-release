from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from claude_session_management_orchestration import core, install, rebuild
from test_rebuild import ids, plan_for


@pytest.fixture
def staged(build, tmp_path):
    first, second = build.turn("design the schema", "designed"), build.turn("write the docs", "written")
    session = build.session("root", [*first, *second])
    plan = plan_for(build, "root", [("Schema designed", first[0], None),
                                    ("Docs written", second[0], "The schema is designed.")])
    staging = tmp_path / "staging"
    manifest = rebuild.build(build.store, {"family": session, "plans": [plan]}, staging, new_id=ids())
    return staging, manifest


def snapshot(store: core.Store) -> dict[str, str]:
    files = list(store.projects.glob("*/*")) + list(store.app_sessions.glob("*"))
    return {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in files if p.is_file()}


def test_install_only_adds_files_and_makes_each_session_readable(build, staged) -> None:
    staging, manifest = staged
    before = snapshot(build.store)

    result = install.install(build.store, staging)

    after = snapshot(build.store)
    assert {k: after[k] for k in before} == before
    assert len(after) == len(before) + 4
    assert result["restart_required"] is True
    assert result["sessions"] == [e["session"] for e in manifest["sessions"]]
    metas = build.store.metas()
    child = next(e for e in manifest["sessions"] if e["parent"])
    assert metas[child["session"]]["forkedFromSessionId"] == child["parent"]
    assert json.loads((staging / install.RECEIPT).read_text())["status"] == "installed"

    listing = core.inventory(build.store, session=child["session"])
    assert [m["turns"] for m in listing["families"][0]["members"]] == [1, 1]


def test_install_is_never_repeated(build, staged) -> None:
    staging, _ = staged
    install.install(build.store, staging)
    before = snapshot(build.store)

    with pytest.raises(core.SourceError, match="never repeated"):
        install.install(build.store, staging)
    assert snapshot(build.store) == before


def test_install_refuses_to_touch_anything_that_exists(build, staged) -> None:
    staging, manifest = staged
    entry = manifest["sessions"][1]
    target = build.store.app_sessions / f"{entry['session']}.json"
    target.write_text("{}")
    before = snapshot(build.store)

    with pytest.raises(core.SourceError, match="already exists in the live store"):
        install.install(build.store, staging)

    assert snapshot(build.store) == before
    assert not (staging / install.RECEIPT).exists()


def test_install_refuses_a_staging_root_that_fails_verification(build, staged) -> None:
    staging, manifest = staged
    transcript = staging / manifest["sessions"][0]["transcript"]
    transcript.write_text(transcript.read_text() + "\n")
    before = snapshot(build.store)

    with pytest.raises(core.SourceError, match="does not match the manifest"):
        install.install(build.store, staging)
    assert snapshot(build.store) == before


def test_a_failure_part_way_is_recorded_and_not_rolled_back(build, staged, monkeypatch) -> None:
    staging, manifest = staged
    real, calls = install._create, []

    def failing(path: Path, data: bytes) -> None:
        calls.append(path)
        if len(calls) == 3:
            raise OSError("disk full")
        real(path, data)

    monkeypatch.setattr(install, "_create", failing)

    with pytest.raises(core.SourceError, match="stopped part way"):
        install.install(build.store, staging)

    receipt = json.loads((staging / install.RECEIPT).read_text())
    assert receipt["status"] == "partial" and len(receipt["transcripts"]) == 2
    assert receipt["session_records"] == []
    assert all(Path(p).exists() for p in receipt["transcripts"])


def test_readback_accepts_appends_and_reports_them(build, staged) -> None:
    staging, manifest = staged
    install.install(build.store, staging)
    entry = manifest["sessions"][0]
    live = build.store.transcripts()[entry["cli_session"]]
    with live.open("a") as handle:
        handle.write('{"type":"custom-title","customTitle":"x"}\n')

    result = install.readback(build.store, staging)

    assert result["status"] == "read back"
    assert [s["transcript_grew"] for s in result["sessions"]] == [True, False]
    assert (staging / install.READBACK).exists()


@pytest.mark.parametrize(("field", "value", "reason"), [
    ("forkedFromSessionId", None, "the live session record reads"),
    ("title", "renamed by something", "the live session record reads"),
])
def test_readback_refuses_a_session_record_that_lost_what_was_installed(build, staged, field, value, reason) -> None:
    staging, manifest = staged
    install.install(build.store, staging)
    child = next(e for e in manifest["sessions"] if e["parent"])
    path = build.store.app_sessions / f"{child['session']}.json"
    path.write_text(json.dumps(dict(json.loads(path.read_text()), **{field: value})))

    with pytest.raises(core.SourceError, match=reason):
        install.readback(build.store, staging)


def test_readback_needs_a_completed_install(build, staged) -> None:
    staging, _ = staged

    with pytest.raises(core.SourceError, match="has no install receipt"):
        install.readback(build.store, staging)
