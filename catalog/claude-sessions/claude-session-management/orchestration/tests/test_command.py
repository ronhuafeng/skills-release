from __future__ import annotations

import io
import json

import pytest

from claude_session_management_orchestration.__main__ import main


def run(build, capsys, *args: str) -> tuple[int, dict]:
    code = main(["--projects-dir", str(build.store.projects),
                 "--app-sessions-dir", str(build.store.app_sessions), *args])
    return code, json.loads(capsys.readouterr().out)


def test_inspect_then_plan_round_trips_through_the_command(build, capsys, monkeypatch) -> None:
    first, second = build.turn("one", "ok"), build.turn("two", "ok")
    build.session("aaaa", [*first, *second])

    code, window = run(build, capsys, "inspect", "aaaa")
    assert code == 0 and window["receipt"]["turns"] == 2

    request = {"receipt": window["receipt"],
               "parts": [{"title": "one", "anchor": first[0]["uuid"]},
                         {"title": "two", "anchor": second[0]["uuid"]}]}
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(request)))
    code, result = run(build, capsys, "plan")

    assert code == 0
    assert [p["turns"] for p in result["parts"]] == [1, 1]


@pytest.mark.parametrize(
    ("args", "stdin", "expected_exit", "status"),
    [
        (["inspect", "zzzz"], "", 2, "invalid"),
        (["inspect", "--continue", "not-a-token"], "", 2, "invalid"),
        (["plan"], "not json", 2, "invalid"),
        (["plan"], json.dumps({"receipt": {}, "parts": []}), 2, "invalid"),
    ],
)
def test_malformed_requests_exit_two(build, capsys, monkeypatch, args, stdin, expected_exit, status) -> None:
    build.session("aaaa", build.turn("one", "ok"))
    monkeypatch.setattr("sys.stdin", io.StringIO(stdin))

    code, result = run(build, capsys, *args)

    assert (code, result["status"]) == (expected_exit, status)


def test_a_session_without_a_human_message_exits_three(build, capsys) -> None:
    build.session("aaaa", [build.notification("only a notification")])

    code, result = run(build, capsys, "inspect", "aaaa")

    assert (code, result["status"]) == (3, "blocked")


def test_the_text_listing_marks_members_that_are_not_structurally_clean(build, capsys) -> None:
    shared = build.turn("start", "ok")
    parent = build.session("aaaa", shared)
    build.session("bbbb", [*shared, *build.turn("more", "ok")], forkedFromSessionId=parent)

    code = main(["--projects-dir", str(build.store.projects),
                 "--app-sessions-dir", str(build.store.app_sessions),
                 "inventory", "--all", "--format", "text"])
    listing = capsys.readouterr().out

    assert code == 0
    assert "bbbb *" in listing and "aaaa  " in listing
    assert "1 families, 2 sessions, 2 turns" in listing
