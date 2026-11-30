from __future__ import annotations

import json

import pytest

from claude_session_management_orchestration import core, install, rebuild, retire
from test_rebuild import ids, plan_for


@pytest.fixture
def installed(build, tmp_path):
    """A root rebuilt into two sessions plus an empty fork, installed and read back."""
    first, second = build.turn("design the schema", "designed"), build.turn("write the docs", "written")
    root = build.session("root", [*first, *second])
    empty = build.session("void", [*first], forkedFromSessionId=root)
    plan = plan_for(build, "root", [("Schema designed", first[0], None),
                                    ("Docs written", second[0], "The schema is designed.")])
    staging = tmp_path / "staging"
    rebuild.build(build.store, {"family": root, "plans": [plan]}, staging, new_id=ids())
    install.install(build.store, staging)
    install.readback(build.store, staging)
    return {"staging": staging, "root": root, "empty": empty}


def app_deletes(build, session: str) -> None:
    """What the app's own delete leaves: no session record, a marker, and the transcript."""
    (build.store.app_sessions / f"{session}.json").unlink()
    (build.store.app_sessions / f"deleted_{session.removeprefix('local_')}").write_text("deleted")


def by_session(listing: dict) -> dict[str, dict]:
    return {source["session"]: source for source in listing["sources"]}


def test_sources_lists_rebuilt_and_dropped_members_with_their_state(build, installed) -> None:
    path = build.store.app_sessions / f"{installed['empty']}.json"
    path.write_text(json.dumps(dict(json.loads(path.read_text()), isArchived=True)))

    found = by_session(retire.sources(build.store, installed["staging"]))

    assert (found[installed["root"]]["kind"], found[installed["root"]]["state"]) == ("rebuilt", "present")
    assert (found[installed["empty"]]["kind"], found[installed["empty"]]["state"]) == ("dropped", "archived")
    assert not any(source["sweepable"] for source in found.values())
    assert found[installed["root"]]["blockers"] == ["the app has not deleted it (present)"]


def test_sweep_removes_only_the_transcripts_of_sources_the_app_deleted(build, installed) -> None:
    app_deletes(build, installed["root"])
    rebuilt_before = {s: m["cliSessionId"] for s, m in build.store.metas().items()
                      if s not in (installed["root"], installed["empty"])}

    result = retire.sweep(build.store, installed["staging"])

    index = build.store.transcripts()
    assert [r["session"] for r in result["removed"]] == [installed["root"]]
    assert "root" not in index and "void" in index
    assert all(cli in index for cli in rebuilt_before.values())
    assert result["kept"] == [{"session": installed["empty"],
                               "blockers": ["the app has not deleted it (present)"]}]
    assert result["bytes_removed"] > 0


def test_sweep_can_run_again_as_more_sources_are_deleted(build, installed) -> None:
    app_deletes(build, installed["root"])
    retire.sweep(build.store, installed["staging"])
    app_deletes(build, installed["empty"])

    result = retire.sweep(build.store, installed["staging"])

    assert [r["session"] for r in result["removed"]] == [installed["empty"]]
    assert result["kept"] == []
    assert len(json.loads((installed["staging"] / retire.SWEEP_RECEIPT).read_text())) == 2


def test_sweep_keeps_a_source_that_changed_after_the_rebuild(build, installed) -> None:
    app_deletes(build, installed["root"])
    with build.store.transcripts()["root"].open("a") as handle:
        handle.write('{"type":"user","uuid":"later","message":{"role":"user","content":"one more thing"}}\n')

    result = retire.sweep(build.store, installed["staging"])

    assert result["removed"] == []
    assert result["kept"][0]["blockers"] == ["a transcript changed after the rebuild read it"]
    assert "root" in build.store.transcripts()


def test_sweep_keeps_a_transcript_another_live_session_uses(build, installed) -> None:
    app_deletes(build, installed["root"])
    build.store.app_sessions.joinpath("local_other.json").write_text(json.dumps(
        {"sessionId": "local_other", "cliSessionId": "othr", "priorCliSessionIds": ["root"],
         "cwd": "/work/alpha", "createdAt": 1}))

    result = retire.sweep(build.store, installed["staging"])

    assert result["removed"] == []
    assert "another live session uses one of its transcript files" in result["kept"][0]["blockers"]


def test_a_source_whose_record_vanished_without_a_marker_is_not_swept(build, installed) -> None:
    (build.store.app_sessions / f"{installed['root']}.json").unlink()

    found = by_session(retire.sources(build.store, installed["staging"]))

    assert found[installed["root"]]["state"] == "unknown" and not found[installed["root"]]["sweepable"]


def test_sweep_refuses_when_a_rebuilt_session_is_no_longer_intact(build, installed) -> None:
    app_deletes(build, installed["root"])
    rebuilt = next(p for p in build.store.app_sessions.glob("local_1111*.json"))
    rebuilt.unlink()

    with pytest.raises(core.SourceError, match="missing or unreadable"):
        retire.sweep(build.store, installed["staging"])
    assert "root" in build.store.transcripts()


def test_sources_needs_a_readback(build, tmp_path) -> None:
    first = build.turn("one", "ok")
    root = build.session("root", first)
    staging = tmp_path / "staging"
    rebuild.build(build.store, {"family": root, "plans": [plan_for(build, "root", [("One", first[0], None)])]},
                  staging, new_id=ids())
    install.install(build.store, staging)

    with pytest.raises(core.SourceError, match="has not been read back"):
        retire.sources(build.store, staging)


def test_side_files_are_installed_and_the_source_copies_swept(build, tmp_path) -> None:
    saved = build.store.projects / "-work-alpha" / "root" / "tool-results" / "shot.png"
    first = build.turn("design the schema", "designed")
    second = [build.human("review the design"), build.calls("toolu_launch1"), build.returns("toolu_launch1"),
              build.says(f"reviewed [Image: source: {saved}]"), build.stop()]
    root = build.session("root", [*first, *second])
    build.subagent("root", "abc123", "toolu_launch1")
    build.side_file("root", "tool-results", "shot.png", "PNG")
    plan = plan_for(build, "root", [("Schema designed", first[0], None),
                                    ("Design reviewed", second[0], "The schema is designed.")])
    staging = tmp_path / "staging"
    manifest = rebuild.build(build.store, {"family": root, "plans": [plan]}, staging, new_id=ids())
    review = next(e for e in manifest["sessions"] if e["title"] == "Design reviewed")

    install.install(build.store, staging)
    live = build.store.projects / "-work-alpha" / review["cli_session"]
    assert (live / "tool-results" / "shot.png").read_text() == "PNG"
    assert (live / "subagents" / "agent-abc123.jsonl").is_file()
    assert install.readback(build.store, staging)["sessions"][1]["side_files"] == 3

    source_dir = build.store.projects / "-work-alpha" / "root"
    (source_dir / "tool-results" / "later.txt").write_text("saved after the rebuild")
    app_deletes(build, root)
    result = retire.sweep(build.store, staging)

    assert result["side_files_removed"] == 3
    assert not saved.exists() and not (source_dir / "subagents").exists()
    assert [(k["session"], k["files"]) for k in result["side_directories_kept"]] == [(root, 1)]
    assert (source_dir / "tool-results" / "later.txt").exists()
    assert (live / "tool-results" / "shot.png").read_text() == "PNG"
