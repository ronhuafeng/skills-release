from __future__ import annotations

import hashlib
import itertools
import json
from pathlib import Path

import pytest

from claude_session_management_orchestration import core, rebuild


def plan_for(build, session: str, parts: list[tuple[str, dict, str | None]]) -> dict:
    receipt = core.inspect(build.store, session=session)["receipt"]
    request = {"receipt": receipt, "parts": [
        {"title": title, "anchor": first["uuid"], **({"carry": carry} if carry else {})}
        for title, first, carry in parts]}
    return core.plan(build.store, request)


def ids():
    counter = itertools.count(1)
    return lambda: f"11111111-1111-4111-8111-{next(counter):012d}"


def lines_of(staging: Path, entry: dict) -> list[dict]:
    return [json.loads(line) for line in (staging / entry["transcript"]).read_text().splitlines()]


@pytest.fixture
def family(build):
    """A root with three turns, a fork taken after the third, a spawn named in the second, an empty fork."""
    a, c = build.turn("design the schema", "designed"), build.turn("write the docs", "written")
    b = [build.human("migrate the data"), build.request_log(),
         build.says("migrated; started local_spwn to watch it"), build.stop()]
    root = build.session("root", [*a, *b, *c])
    d = build.turn("try a variant", "tried")
    fork = build.session("fork", [*a, *b, *c, *d], forkedFromSessionId=root)
    e = build.turn("watch the migration", "watched")
    spawn = build.session("spwn", e, spawnedFrom={"sessionId": root})
    empty = build.session("void", [*a], forkedFromSessionId=root)
    plans = [
        plan_for(build, "root", [("Schema designed and migrated", a[0], None),
                                 ("Docs written", c[0], "The schema is designed and the data migrated.")]),
        plan_for(build, "fork", [("Variant tried", d[0], "The schema, migration and docs are done.")]),
        plan_for(build, "spwn", [("Migration watched", e[0], None)]),
    ]
    return {"root": root, "fork": fork, "spawn": spawn, "empty": empty, "plans": plans,
            "request": {"family": root, "plans": plans}, "turns": {"a": a, "b": b, "c": c, "d": d, "e": e}}


def test_build_writes_one_session_per_part_with_lineage_and_leaves_sources_untouched(build, family, tmp_path) -> None:
    before = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in build.store.projects.glob("*/*.jsonl")}
    staging = tmp_path / "staging"

    manifest = rebuild.build(build.store, family["request"], staging, new_id=ids())

    by_title = {entry["title"]: entry for entry in manifest["sessions"]}
    first, docs = by_title["Schema designed and migrated"], by_title["Docs written"]
    assert first["parent"] is None
    assert docs["parent"] == first["session"]
    assert by_title["Variant tried"]["parent"] == docs["session"]          # forked after the docs turn
    assert by_title["Migration watched"]["parent"] == first["session"]     # named in the migration turn
    assert [(d["session"], d["title"], d["reason"]) for d in manifest["dropped_members"]] == [
        (family["empty"], "void", "no human turn of its own")]
    assert [f["id"] for f in manifest["dropped_members"][0]["source"]["files"]] == ["void"]
    assert {p: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in build.store.projects.glob("*/*.jsonl")} == before
    assert rebuild.verify(build.store, staging)["sessions"] == 4


def test_a_part_with_earlier_context_opens_with_its_carry_summary(build, family, tmp_path) -> None:
    staging = tmp_path / "staging"
    manifest = rebuild.build(build.store, family["request"], staging, new_id=ids())
    docs = next(e for e in manifest["sessions"] if e["title"] == "Docs written")
    first = next(e for e in manifest["sessions"] if e["title"] == "Schema designed and migrated")

    lines = lines_of(staging, docs)

    assert [line["type"] for line in lines[:3]] == ["derived-from", "system", "user"]
    assert lines[0]["sessions"][0]["id"] == first["cli_session"]
    assert lines[1]["subtype"] == "compact_boundary" and lines[2]["isCompactSummary"] is True
    summary = lines[2]["message"]["content"]
    assert "The schema is designed and the data migrated." in summary
    assert f"- Schema designed and migrated ({first['session']})" in summary
    opening = next(line for line in lines[3:] if "uuid" in line)
    assert opening["uuid"] == family["turns"]["c"][0]["uuid"] and opening["parentUuid"] == lines[2]["uuid"]
    assert {line.get("sessionId") for line in lines} == {docs["cli_session"]}
    assert lines[-2:] == [
        {"type": "custom-title", "customTitle": "Docs written", "sessionId": docs["cli_session"]},
        {"type": "agent-name", "agentName": "Docs written", "sessionId": docs["cli_session"]}]
    assert not any(line.get("isCompactSummary") for line in lines_of(staging, first))


def test_request_log_records_are_dropped_and_counted(build, family, tmp_path) -> None:
    staging = tmp_path / "staging"
    manifest = rebuild.build(build.store, family["request"], staging, new_id=ids())

    source = next(s for s in manifest["sources"] if s["session"] == family["root"])
    assert source["dropped_request_log_records"] == 1
    assert all(line["type"] != "api-request" for e in manifest["sessions"] for line in lines_of(staging, e))


def test_a_rebuilt_session_record_starts_from_the_default_permission_mode(build, family, tmp_path) -> None:
    path = build.store.app_sessions / f"{family['root']}.json"
    path.write_text(json.dumps(dict(json.loads(path.read_text()), permissionMode="bypassPermissions",
                                    model="m-1", prs=[{"prNumber": 9, "state": "MERGED"}])))
    staging = tmp_path / "staging"
    manifest = rebuild.build(build.store, family["request"], staging, new_id=ids())

    docs = next(e for e in manifest["sessions"] if e["title"] == "Docs written")
    record = json.loads((staging / docs["session_record"]).read_text())

    assert record["permissionMode"] == "default" and "prs" not in record
    assert (record["model"], record["cwd"], record["completedTurns"]) == ("m-1", "/work/alpha", 1)
    assert record["forkedFromSessionId"] == docs["parent"]
    assert next(s for s in manifest["sources"] if s["session"] == family["root"])["permission_mode"] \
        == "bypassPermissions"


def test_a_staging_root_reads_back_as_clean_single_objective_sessions(build, family, tmp_path) -> None:
    staging = tmp_path / "staging"
    rebuild.build(build.store, family["request"], staging, new_id=ids())
    rebuilt = core.Store(projects=staging / "projects", app_sessions=staging / "app-sessions")

    listing = core.inventory(rebuilt)

    assert len(listing["families"]) == 1 and listing["families"][0]["eligible"]
    members = listing["families"][0]["members"]
    assert sorted(m["turns"] for m in members) == [1, 1, 1, 2]
    assert all(m["structurally_clean"] and m["legal_anchors"] == m["turns"] for m in members)


def test_a_detached_member_becomes_a_root(build, family, tmp_path) -> None:
    request = dict(family["request"], detach=[family["fork"]])

    manifest = rebuild.build(build.store, request, tmp_path / "staging", new_id=ids())

    assert next(e for e in manifest["sessions"] if e["title"] == "Variant tried")["parent"] is None


def test_a_rewound_member_is_rebuilt_from_its_joined_timeline(build, tmp_path) -> None:
    early = build.turn("first objective", "done")
    kept = [build.compaction(), *build.turn("second objective", "done")]
    abandoned = build.turn("a wrong turn", "undone")
    build.transcript("old1", [*early, *kept, *abandoned])
    late = build.turn("third objective", "done")
    session = build.session("new1", [*kept, *late], priorCliSessionIds=["old1"])
    plan = plan_for(build, "new1", [("First", early[0], None), ("Second and third", kept[1], "First is done.")])
    staging = tmp_path / "staging"

    manifest = rebuild.build(build.store, {"family": session, "plans": [plan]}, staging, new_id=ids())

    source = manifest["sources"][0]
    assert (source["own_chain_records"], source["abandoned_chain_records"]) == (10, 3)
    second = next(e for e in manifest["sessions"] if e["title"] == "Second and third")
    texts = [line["message"]["content"] for line in lines_of(staging, second)
             if line.get("type") == "user" and not line.get("isCompactSummary")]
    assert texts == ["second objective", "third objective"]


def refuse(build, request, tmp_path, match: str, error=core.SourceError) -> None:
    with pytest.raises(error, match=match):
        rebuild.build(build.store, request, tmp_path / "staging", new_id=ids())
    assert not (tmp_path / "staging").exists()
    assert not list(tmp_path.glob("staging.partial-*"))


def test_build_refuses_a_member_with_turns_and_no_plan(build, family, tmp_path) -> None:
    refuse(build, {"family": family["root"], "plans": family["plans"][:2]}, tmp_path,
           "has turns of its own but no plan")


def test_build_refuses_a_part_that_continues_earlier_work_without_a_carry(build, family, tmp_path) -> None:
    turns = family["turns"]
    plans = [plan_for(build, "root", [("One", turns["a"][0], None), ("Two", turns["c"][0], None)]),
             *family["plans"][1:]]
    refuse(build, {"family": family["root"], "plans": plans}, tmp_path, "P002 continues earlier work")

    plans = [family["plans"][0], plan_for(build, "fork", [("Variant", turns["d"][0], None)]), family["plans"][2]]
    refuse(build, {"family": family["root"], "plans": plans}, tmp_path, "P001 continues earlier work")


def test_build_refuses_an_ineligible_family(build, family, tmp_path) -> None:
    path = build.store.app_sessions / f"{family['fork']}.json"
    path.write_text(json.dumps(dict(json.loads(path.read_text()), prs=[{"state": "OPEN"}])))

    refuse(build, family["request"], tmp_path, "not eligible: has an open pull request")


def test_build_refuses_to_replace_an_existing_staging_root(build, family, tmp_path) -> None:
    (tmp_path / "staging").mkdir()

    with pytest.raises(core.InputError, match="already exists"):
        rebuild.build(build.store, family["request"], tmp_path / "staging", new_id=ids())


def test_verify_catches_a_staged_file_that_no_longer_matches(build, family, tmp_path) -> None:
    staging = tmp_path / "staging"
    manifest = rebuild.build(build.store, family["request"], staging, new_id=ids())
    transcript = staging / manifest["sessions"][0]["transcript"]
    transcript.write_text(transcript.read_text() + "\n")

    with pytest.raises(core.SourceError, match="does not match the manifest"):
        rebuild.verify(build.store, staging)


def test_verify_catches_a_source_record_missing_from_every_part(build, family, tmp_path) -> None:
    staging = tmp_path / "staging"
    manifest = rebuild.build(build.store, family["request"], staging, new_id=ids())
    entry = next(e for e in manifest["sessions"] if e["title"] == "Migration watched")
    transcript = staging / entry["transcript"]
    kept = [line for line in transcript.read_text().splitlines()
            if json.loads(line).get("subtype") != "stop_hook_summary"]
    transcript.write_text("\n".join(kept) + "\n")
    entry["transcript_sha256"] = hashlib.sha256(transcript.read_bytes()).hexdigest()
    (staging / "manifest.json").write_text(json.dumps(manifest))

    with pytest.raises(core.SourceError, match="do not cover its own records exactly once"):
        rebuild.verify(build.store, staging)


def test_verify_catches_a_source_changed_after_the_build(build, family, tmp_path) -> None:
    staging = tmp_path / "staging"
    rebuild.build(build.store, family["request"], staging, new_id=ids())
    path = build.store.transcripts()["spwn"]
    path.write_text(path.read_text().replace("watched", "WATCHED"))

    with pytest.raises(core.SourceError, match="changed inside the frozen revision"):
        rebuild.verify(build.store, staging)


def test_a_source_compaction_summary_is_kept_as_an_own_record(build, tmp_path) -> None:
    first = build.turn("first objective", "done")
    native = {"type": "user", "uuid": build._uuid(), "isCompactSummary": True,
              "message": {"role": "user", "content": "native summary of the first objective"}}
    second = build.turn("second objective", "done")
    session = build.session("aaaa", [*first, build.compaction(), native, *second])
    plan = plan_for(build, "aaaa", [("Both objectives", first[0], None)])
    staging = tmp_path / "staging"

    manifest = rebuild.build(build.store, {"family": session, "plans": [plan]}, staging, new_id=ids())

    entry = manifest["sessions"][0]
    assert entry["has_carry"] is False and entry["generated_uuids"] == []
    assert native["uuid"] in [line.get("uuid") for line in lines_of(staging, entry)]


@pytest.fixture
def with_side_files(build):
    """Two objectives; the second launches a subagent and saves a tool result; one file is referenced nowhere."""
    saved = build.store.projects / "-work-alpha" / "root" / "tool-results" / "shot.png"
    first = build.turn("design the schema", "designed")
    second = [build.human("review the design"), build.calls("toolu_launch1"),
              {**build.returns("toolu_launch1"), "toolUseResult": {"agentId": "abc123"}},
              build.says(f"reviewed [Image: source: {saved}]"), build.stop()]
    session = build.session("root", [*first, *second])
    build.subagent("root", "abc123", "toolu_launch1")
    build.side_file("root", "tool-results", "shot.png", "PNG")
    build.side_file("root", "tool-results", "orphan.txt", "nobody mentions this")
    plan = plan_for(build, "root", [("Schema designed", first[0], None),
                                    ("Design reviewed", second[0], "The schema is designed.")])
    return {"session": session, "request": {"family": session, "plans": [plan]}, "saved": saved}


def test_side_files_follow_the_part_that_refers_to_them(build, with_side_files, tmp_path) -> None:
    staging = tmp_path / "staging"
    manifest = rebuild.build(build.store, with_side_files["request"], staging, new_id=ids())
    first = next(e for e in manifest["sessions"] if e["title"] == "Schema designed")
    review = next(e for e in manifest["sessions"] if e["title"] == "Design reviewed")

    held = {e["title"]: sorted((a["kind"], a["name"], a["referenced"]) for a in e["attachments"])
            for e in manifest["sessions"]}
    assert held["Design reviewed"] == [("subagents", "agent-abc123.jsonl", True),
                                       ("subagents", "agent-abc123.meta.json", True),
                                       ("tool-results", "shot.png", True)]
    assert held["Schema designed"] == [("tool-results", "orphan.txt", False)]

    moved = staging / "projects" / "-work-alpha" / review["cli_session"]
    text = (staging / review["transcript"]).read_text()
    assert str(with_side_files["saved"]) not in text
    assert str(build.store.projects / "-work-alpha" / review["cli_session"] / "tool-results" / "shot.png") in text
    assert (moved / "tool-results" / "shot.png").read_text() == "PNG"
    agent = json.loads((moved / "subagents" / "agent-abc123.jsonl").read_text())
    assert (agent["sessionId"], agent["agentId"]) == (review["cli_session"], "abc123")
    assert manifest["sources"][0]["side_files"] == 4
    assert rebuild.verify(build.store, staging)["side_files"] == 4
    assert with_side_files["saved"].read_text() == "PNG"                    # the source keeps its copy
    assert first["cli_session"] != review["cli_session"]


def test_verify_catches_a_side_file_that_was_not_carried(build, with_side_files, tmp_path) -> None:
    staging = tmp_path / "staging"
    rebuild.build(build.store, with_side_files["request"], staging, new_id=ids())
    build.side_file("root", "tool-results", "late.txt", "written after the build")

    with pytest.raises(core.SourceError, match="side files are not each carried exactly once"):
        rebuild.verify(build.store, staging)


def test_verify_catches_a_changed_staged_side_file(build, with_side_files, tmp_path) -> None:
    staging = tmp_path / "staging"
    manifest = rebuild.build(build.store, with_side_files["request"], staging, new_id=ids())
    item = next(a for e in manifest["sessions"] for a in e["attachments"] if a["name"] == "shot.png")
    (staging / item["path"]).write_text("changed")

    with pytest.raises(core.SourceError, match="side file shot.png does not match the manifest"):
        rebuild.verify(build.store, staging)


def test_a_side_file_follows_a_reference_held_by_another_member(build, tmp_path) -> None:
    """A session cut apart earlier: the launch record lives in the child, the subagent files beside the parent."""
    parent_turn = build.turn("design the schema", "designed")
    child_turn = [build.human("review the design"), build.calls("toolu_launch1"),
                  build.returns("toolu_launch1"), build.says("reviewed"), build.stop()]
    parent = build.session("root", parent_turn)
    child = build.session("kid1", child_turn, forkedFromSessionId=parent)
    build.subagent("root", "abc123", "toolu_launch1")
    plans = [plan_for(build, "root", [("Schema designed", parent_turn[0], None)]),
             plan_for(build, "kid1", [("Design reviewed", child_turn[0], None)])]
    staging = tmp_path / "staging"

    manifest = rebuild.build(build.store, {"family": parent, "plans": plans}, staging, new_id=ids())

    held = {e["title"]: [(a["name"], a["from"]) for a in e["attachments"]] for e in manifest["sessions"]}
    assert held["Schema designed"] == []
    assert sorted(held["Design reviewed"]) == [("agent-abc123.jsonl", "root"), ("agent-abc123.meta.json", "root")]
    assert rebuild.verify(build.store, staging)["side_files"] == 2
    assert child != parent
