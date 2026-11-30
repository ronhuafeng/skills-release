from __future__ import annotations

import pytest

from claude_session_management_orchestration import core


def turns(build, session: str):
    metas, index = build.store.metas(), build.store.transcripts()
    source = core.freeze(metas[session], index)
    return core.turns_of(core.joined(source, index), core.inherited_uuids(session, metas, index, {}))


def test_a_steer_inside_an_active_turn_is_not_a_legal_anchor(build) -> None:
    steer = build.human("also check the logs")
    session = build.session("aaaa", [
        *build.turn("fix the build", "fixed"),
        build.human("deploy it"), build.calls("c1"), steer, build.returns("c1"),
        build.says("deployed"), build.stop(),
        *build.turn("write the notes", "written"),
    ])

    found, tail_open = turns(build, session)

    assert [t["legal"] for t in found] == [True, True, False, True]
    assert found[2]["anchor"] == steer["uuid"]
    assert tail_open is False


def test_a_machine_written_message_neither_opens_a_turn_nor_reopens_one(build) -> None:
    session = build.session("aaaa", [
        *build.turn("start the job", "started"),
        build.notification("background job finished"),
    ])

    found, tail_open = turns(build, session)

    assert [t["user"] for t in found] == ["start the job"]
    assert tail_open is False


def test_an_unanswered_tool_call_leaves_the_tail_open(build) -> None:
    session = build.session("aaaa", [build.human("run it"), build.calls("c1")])

    assert turns(build, session)[1] is True


def test_an_interruption_closes_the_turn_it_cut_short(build) -> None:
    session = build.session("aaaa", [
        build.human("run it"), build.calls("c1"), build.human("[Request interrupted by user]"),
        *build.turn("try another way", "done"),
    ])

    found, tail_open = turns(build, session)

    assert [(t["user"], t["legal"]) for t in found] == [("run it", True), ("try another way", True)]
    assert tail_open is False


def test_a_fork_owns_only_what_its_ancestors_do_not_hold(build) -> None:
    shared = build.turn("design the schema", "designed")
    parent = build.session("aaaa", [*shared, *build.turn("ship the schema", "shipped")])
    child = build.session("bbbb", [*shared, *build.turn("try a variant", "tried")],
                          forkedFromSessionId=parent)

    assert [t["user"] for t in turns(build, child)[0]] == ["try a variant"]
    assert [t["user"] for t in turns(build, parent)[0]] == ["design the schema", "ship the schema"]


def test_a_rewind_chain_reads_as_one_timeline_without_the_abandoned_tail(build) -> None:
    early = build.turn("first objective", "done")
    kept = [build.compaction(), *build.turn("second objective", "done")]
    abandoned = build.turn("a wrong turn", "undone")
    build.transcript("old1", [*early, *kept, *abandoned])
    session = build.session("new1", [*kept, *build.turn("third objective", "done")],
                            priorCliSessionIds=["old1"])

    found, _ = turns(build, session)

    assert [t["user"] for t in found] == ["first objective", "second objective", "third objective"]


def test_inventory_resolves_a_project_scope_to_whole_families(build) -> None:
    shared = build.turn("start", "ok")
    parent = build.session("aaaa", shared)
    build.session("bbbb", [*shared, *build.turn("continue elsewhere", "ok")], cwd="/work/beta",
                  project="-work-beta", forkedFromSessionId=parent)
    build.session("cccc", build.turn("unrelated", "ok"), cwd="/work/gamma", project="-work-gamma")

    result = core.inventory(build.store, project="/work/beta")

    assert [sorted(m["session"] for m in f["members"]) for f in result["families"]] == [
        ["local_aaaa", "local_bbbb"]]
    assert result["families"][0]["projects"] == ["/work/alpha", "/work/beta"]
    by_id = {m["session"]: m for m in result["families"][0]["members"]}
    assert by_id["local_aaaa"]["structurally_clean"] is True
    assert by_id["local_bbbb"]["structurally_clean"] is False
    assert by_id["local_bbbb"]["inherited_records"] == 3


def test_one_ineligible_member_makes_its_family_ineligible(build) -> None:
    shared = build.turn("start", "ok")
    parent = build.session("aaaa", shared)
    build.session("bbbb", [*shared, *build.turn("open a change", "opened")],
                  forkedFromSessionId=parent, prs=[{"prNumber": 1, "state": "OPEN"}])
    build.session("cccc", build.turn("merged work", "ok"), prs=[{"prNumber": 2, "state": "MERGED"}])

    families = {f["family"]: f for f in core.inventory(build.store)["families"]}

    assert families["local_aaaa"]["eligible"] is False
    assert families["local_aaaa"]["not_eligible"] == ["has an open pull request"]
    assert families["local_cccc"]["eligible"] is True


def test_windows_cover_every_turn_once_and_only_the_last_carries_a_receipt(build) -> None:
    records = [r for n in range(6) for r in build.turn(f"question {n}", "answer " * 40)]
    build.session("aaaa", records)

    window = core.inspect(build.store, session="aaaa", window_bytes=600)
    seen, cuts, windows = [], [], 1
    while True:
        seen += [r["turn"] for r in window["records"] if r["role"] == "user"]
        cuts += window["cut_candidates"]
        if "receipt" in window:
            break
        assert "receipt" not in window
        window = core.inspect(build.store, continuation=window["continuation"])
        windows += 1

    assert windows > 1
    assert seen == [1, 2, 3, 4, 5, 6]
    assert window["receipt"]["turns"] == 6
    assert window["receipt"]["cut_candidate_count"] == len(cuts) == 6
    assert window["receipt"]["semantic_record_count"] == 12


def test_an_oversized_record_is_truncated_and_marked(build) -> None:
    build.session("aaaa", build.turn("q", "x" * 50))

    window = core.inspect(build.store, session="aaaa", max_chars=10)

    assert window["records"][1] == {"turn": 1, "role": "assistant", "text": "x" * 10, "truncated": True}


def test_appends_keep_a_chain_valid_but_a_change_inside_the_revision_does_not(build) -> None:
    records = [r for n in range(4) for r in build.turn(f"question {n}", "answer " * 40)]
    build.session("aaaa", records)
    first = core.inspect(build.store, session="aaaa", window_bytes=600)
    path = build.store.transcripts()["aaaa"]

    with path.open("a") as handle:
        handle.write('{"type":"system","subtype":"stop_hook_summary","uuid":"later"}\n')
    assert core.inspect(build.store, continuation=first["continuation"])["window"]["sequence"] == 2

    path.write_text(path.read_text().replace("question 3", "QUESTION 3"))
    with pytest.raises(core.SourceError, match="changed inside the frozen revision"):
        core.inspect(build.store, continuation=first["continuation"])


def plan_request(build, session: str, anchors: list[str]) -> dict:
    receipt = core.inspect(build.store, session=session)["receipt"]
    return {"receipt": receipt, "parts": [{"title": f"objective {n}", "anchor": a}
                                          for n, a in enumerate(anchors, start=1)]}


def test_a_plan_yields_complete_chronological_turn_ranges(build) -> None:
    a, b, c = build.turn("one", "ok"), build.turn("two", "ok"), build.turn("three", "ok")
    build.session("aaaa", [*a, *b, *c])

    result = core.plan(build.store, plan_request(build, "aaaa", [a[0]["uuid"], c[0]["uuid"]]))

    assert [(p["part"], p["first_turn"], p["last_turn"], p["turns"]) for p in result["parts"]] == [
        ("P001", 1, 2, 2), ("P002", 3, 3, 1)]


def test_a_plan_is_refused_at_each_illegal_boundary(build) -> None:
    steer = build.human("also this")
    a, c = build.turn("one", "ok"), build.turn("three", "ok")
    build.session("aaaa", [*a, build.human("two"), build.calls("c1"), steer, build.returns("c1"),
                           build.says("ok"), build.stop(), *c])
    first, last = a[0]["uuid"], c[0]["uuid"]

    for anchors, reason in [
        ([last], "must anchor the first turn"),
        ([first, steer["uuid"]], "is a steer inside an active turn"),
        ([first, "not-an-anchor"], "is not an inspected human message"),
        ([first, last, last], "does not follow the part before it"),
        ([], "needs at least one part"),
    ]:
        with pytest.raises(core.SourceError, match=reason):
            core.plan(build.store, plan_request(build, "aaaa", anchors))


def test_a_plan_is_refused_when_its_receipt_does_not_describe_the_source(build) -> None:
    a = build.turn("one", "ok")
    build.session("aaaa", a)
    request = plan_request(build, "aaaa", [a[0]["uuid"]])
    request["receipt"]["turns"] = 9

    with pytest.raises(core.SourceError, match="does not describe the frozen source"):
        core.plan(build.store, request)
