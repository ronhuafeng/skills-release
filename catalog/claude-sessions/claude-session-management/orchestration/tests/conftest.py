from __future__ import annotations

import itertools
import json
from pathlib import Path

import pytest

from claude_session_management_orchestration.core import Store


class Builder:
    """Writes synthetic transcripts and app session records into a temporary store."""

    def __init__(self, root: Path) -> None:
        self.store = Store(projects=root / "projects", app_sessions=root / "app")
        self.store.app_sessions.mkdir(parents=True)
        self._ids = itertools.count(1)
        self._clock = itertools.count(1000)
        self._minutes = itertools.count(0)

    def _uuid(self) -> str:
        return f"00000000-0000-4000-8000-{next(self._ids):012d}"

    def human(self, text: str) -> dict:
        return {"type": "user", "uuid": self._uuid(), "origin": {"kind": "human"},
                "message": {"role": "user", "content": text}}

    def notification(self, text: str) -> dict:
        return {"type": "user", "uuid": self._uuid(), "origin": {"kind": "task-notification"},
                "message": {"role": "user", "content": text}}

    def says(self, text: str, *, ends: bool = True) -> dict:
        return {"type": "assistant", "uuid": self._uuid(),
                "message": {"role": "assistant", "stop_reason": "end_turn" if ends else None,
                            "content": [{"type": "text", "text": text}]}}

    def calls(self, call: str) -> dict:
        return {"type": "assistant", "uuid": self._uuid(),
                "message": {"role": "assistant", "stop_reason": "tool_use",
                            "content": [{"type": "tool_use", "id": call, "name": "Bash", "input": {}}]}}

    def returns(self, call: str) -> dict:
        return {"type": "user", "uuid": self._uuid(), "toolUseResult": {"stdout": "ok"},
                "message": {"role": "user",
                            "content": [{"type": "tool_result", "tool_use_id": call, "content": "ok"}]}}

    def stop(self) -> dict:
        return {"type": "system", "subtype": "stop_hook_summary", "uuid": self._uuid()}

    def compaction(self) -> dict:
        return {"type": "system", "subtype": "compact_boundary", "uuid": self._uuid()}

    def turn(self, question: str, answer: str) -> list[dict]:
        return [self.human(question), self.says(answer), self.stop()]

    def request_log(self) -> dict:
        return {"type": "api-request", "id": self._uuid(), "params": {"model": "m"}}

    def transcript(self, cli_id: str, records: list[dict], *, project: str = "-work-alpha") -> Path:
        path = self.store.projects / project / f"{cli_id}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        lines = [{"type": "queue-operation", "operation": "enqueue", "sessionId": cli_id}]
        for record in records:
            # A record keeps the time it was first written, as a fork or rewind copy does.
            record.setdefault("timestamp", f"2026-01-01T00:{next(self._minutes):02d}:00.000Z")
            lines.append(dict(record, sessionId=cli_id))
        path.write_text("".join(json.dumps(line) + "\n" for line in lines))
        return path

    def side_file(self, cli_id: str, kind: str, name: str, content: str, *, project: str = "-work-alpha") -> Path:
        path = self.store.projects / project / cli_id / kind / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        return path

    def subagent(self, cli_id: str, agent: str, tool_use: str, *, project: str = "-work-alpha") -> None:
        record = {"type": "user", "uuid": self._uuid(), "isSidechain": True, "agentId": agent,
                  "sessionId": cli_id, "message": {"role": "user", "content": "do the sub task"}}
        self.side_file(cli_id, "subagents", f"agent-{agent}.jsonl", json.dumps(record) + "\n", project=project)
        self.side_file(cli_id, "subagents", f"agent-{agent}.meta.json",
                       json.dumps({"agentType": "general", "toolUseId": tool_use}), project=project)

    def session(self, cli_id: str, records: list[dict], *, cwd: str = "/work/alpha",
                project: str = "-work-alpha", **meta: object) -> str:
        self.transcript(cli_id, records, project=project)
        session = f"local_{cli_id}"
        record = {"sessionId": session, "cliSessionId": cli_id, "cwd": cwd, "originCwd": cwd,
                  "createdAt": next(self._clock), "title": cli_id, **meta}
        (self.store.app_sessions / f"{session}.json").write_text(json.dumps(record))
        return session


@pytest.fixture
def build(tmp_path: Path) -> Builder:
    return Builder(tmp_path)
