import hashlib
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from claude_evidence import inventory, preview, review_session, sessions


class ClaudeEvidenceTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name).resolve()
        self.project = self.directory / "work"
        self.project.mkdir()
        self.sid = str(uuid4())

    def row(
        self,
        content="Use the original.",
        *,
        session=None,
        parent=None,
        kind="user",
        **extra,
    ):
        return {
            "type": kind,
            "sessionId": session or self.sid,
            "uuid": str(uuid4()),
            "parentUuid": parent,
            "cwd": str(self.project),
            "version": "2.1.330",
            "origin": {"kind": "human"},
            "message": {"role": kind, "content": content},
            **extra,
        }

    def write(self, sid, rows, directory=None):
        directory = directory or self.directory
        path = directory / (sid + ".jsonl")
        path.write_bytes(b"".join(json.dumps(row).encode() + b"\n" for row in rows))
        return path

    def test_selected_event_and_compaction(self):
        user = self.row()
        assistant = self.row("Actual claim only", parent=user["uuid"], kind="assistant")
        compact = self.row(
            kind="system",
            subtype="compact_boundary",
            logicalParentUuid=assistant["uuid"],
        )
        summary = self.row("generated", parent=compact["uuid"], isCompactSummary=True)
        newer = self.row("Later", parent=summary["uuid"])
        path = self.write(self.sid, [user, assistant, compact, summary, newer])
        before = path.read_bytes()
        report = preview(self.project, path)
        self.assertEqual(report["coverage"]["status"], "complete")
        self.assertEqual(
            [row["text"] for row in report["events"]],
            ["Use the original.", "Actual claim only", "Later"],
        )
        self.assertEqual(
            [row["independent"] for row in report["events"]], [True, False, True]
        )
        self.assertEqual(report["cli_version"], "2.1.330")
        only = preview(self.project, path, start_line=2, end_line=2)
        event = only["events"][0]
        loc = event["locator"]
        self.assertEqual(event, report["events"][1])
        self.assertEqual(
            hashlib.sha256(before[loc["start"] : loc["end"]]).hexdigest(), loc["sha256"]
        )
        self.assertEqual(path.read_bytes(), before)

    def test_fork_preserves_uuid_one_observation(self):
        root = self.row()
        base = self.write(self.sid, [root])
        sid = str(uuid4())
        link = {
            "type": "derived-from",
            "sessions": [
                {"type": "claude_code_session", "id": self.sid, "via": "fork"}
            ],
        }
        child = self.row("Child owns this", session=sid, parent=root["uuid"])
        derived = self.write(sid, [link, dict(root, sessionId=sid), child])
        unproven = preview(self.project, derived, start_line=3, end_line=3)
        self.assertEqual(unproven["coverage"]["status"], "partial")
        self.assertFalse(unproven["events"][0]["independent"])
        verified = preview(self.project, derived, sources=[base])
        shared, own = verified["events"]
        self.assertEqual(verified["coverage"]["status"], "complete")
        self.assertFalse(shared["independent"])
        self.assertTrue(own["independent"])
        self.assertEqual(shared["id"], preview(self.project, base)["events"][0]["id"])

    def test_no_overlap_rewind_and_project_boundary(self):
        base = self.write(self.sid, [self.row()])
        sid = str(uuid4())
        head = self.write(
            sid,
            [
                {
                    "type": "derived-from",
                    "sessions": [
                        {"type": "claude_code_session", "id": self.sid, "via": "clear"}
                    ],
                },
                self.row("Uncertain", session=sid),
            ],
        )
        result = preview(self.project, head, sources=[base])
        self.assertFalse(result["events"][0]["independent"])
        self.assertEqual(result["coverage"]["status"], "partial")
        self.write(self.sid, [self.row(cwd=str(self.directory))])
        with self.assertRaisesRegex(ValueError, "outside"):
            preview(self.project, head, sources=[base])

    def test_generated_sensitive_and_abandoned_records(self):
        root = self.row("First")
        away = self.row("Old branch", parent=root["uuid"])
        other = self.row(
            [{"type": "tool_result", "content": "external output"}], parent=root["uuid"]
        )
        note = self.row("machine", parent=other["uuid"], origin={"kind": "schedule"})
        private = self.row("password=must_never_appear", parent=note["uuid"])
        old = self.row("Legacy user-like text", origin={}, parent=private["uuid"])
        path = self.write(self.sid, [root, away, other, note, private, old])
        result = preview(self.project, path)
        self.assertEqual(
            [e["text"] for e in result["events"]], ["First", "Legacy user-like text"]
        )
        self.assertFalse(result["events"][1]["independent"])
        self.assertNotIn("must_never_appear", json.dumps(result))
        truncated = preview(self.project, path, max_bytes=1000)
        self.assertEqual(truncated["coverage"]["status"], "partial")
        self.assertFalse(any(e["independent"] for e in truncated["events"]))

    def test_discovery_rejects_directory_encoding_collision(self):
        config = self.directory / "config"
        bucket = config / "projects" / re.sub(r"[^A-Za-z0-9-]", "-", str(self.project))
        bucket.mkdir(parents=True)
        self.write(self.sid, [self.row()], bucket)
        other = str(uuid4())
        self.write(other, [self.row(session=other, cwd=str(self.directory))], bucket)
        rows = sessions(self.project, limit=4, config_dir=config)
        self.assertEqual([row["id"] for row in rows["sessions"]], [self.sid])
        self.assertNotIn("text", json.dumps(rows))

    def corpus(self):
        cfg = self.directory / "home"
        bucket = cfg / "projects" / re.sub(r"[^A-Za-z0-9-]", "-", str(self.project))
        bucket.mkdir(parents=True)
        return cfg, bucket

    def test_corpus_inventory_covers_nested_missing_derived_and_nonattributable(self):
        cfg, bucket = self.corpus()
        self.write(self.sid, [self.row("Human rule")], bucket)
        missing = str(uuid4())
        desktop = self.directory / "app" / "claude-code-sessions" / "a" / "o"
        desktop.mkdir(parents=True)
        (desktop / "local_missing.json").write_text(
            json.dumps(
                {
                    "sessionId": "local_" + missing,
                    "cliSessionId": missing,
                    "originCwd": str(self.project),
                }
            )
        )
        sub = bucket / self.sid / "subagents"
        sub.mkdir(parents=True)
        (sub / "agent-check.jsonl").write_text(
            json.dumps(self.row("delegated", isSidechain=True, agentId="check")) + "\n"
        )
        nested = self.project / "src"
        nested.mkdir()
        child = bucket.with_name(bucket.name + "-src")
        child.mkdir()
        sid = str(uuid4())
        self.write(sid, [self.row("nested", session=sid, cwd=str(nested))], child)
        workflow = sub / "workflows" / "work"
        workflow.mkdir(parents=True)
        (workflow / "journal.jsonl").write_text(
            json.dumps({"type": "result", "result": "private tool output"}) + "\n"
        )
        (bucket / "odd.jsonl").write_text("outside-not-a-transcript")
        listing = inventory(
            self.project, config_dir=cfg, app_data=self.directory / "app"
        )
        self.assertEqual(len(listing["items"]), 6)
        self.assertNotIn("Human rule", json.dumps(listing))
        reviews = {
            i["kind"]: review_session(self.project, i, listing)
            for i in listing["items"]
        }
        self.assertEqual(reviews["missing"]["coverage"]["status"], "partial")
        self.assertEqual(reviews["unattributable"]["events"], [])
        self.assertFalse(reviews["subagent"]["events"][0]["independent"])
        self.assertEqual(
            reviews["subagent"]["events"][0]["branch"], "derived-sidechain"
        )
        self.assertEqual(
            reviews["workflow-journal"]["events"][0]["text"],
            "workflow returned a result",
        )
        self.assertNotIn("private tool output", json.dumps(reviews))

    def test_corpus_review_projects_outcomes_redacts_payloads_and_copied_sidechains(
        self,
    ):
        cfg, bucket = self.corpus()
        human = self.row("Inspect order.")
        call = self.row(
            [
                {"type": "thinking", "thinking": "hidden"},
                {
                    "type": "tool_use",
                    "name": "Bash",
                    "id": "ref",
                    "input": {"cmd": "secret command"},
                },
            ],
            kind="assistant",
            parent=human["uuid"],
        )
        outcome = self.row(
            [
                {
                    "type": "tool_result",
                    "tool_use_id": "ref",
                    "is_error": True,
                    "content": "private stderr",
                }
            ],
            parent=call["uuid"],
            toolUseResult={"exitCode": 2},
        )
        lost = self.row("Previous branch", parent=outcome["uuid"])
        curr = self.row(
            "Now <pasted_content>private attachment</pasted_content>",
            parent=outcome["uuid"],
        )
        self.write(self.sid, [human, call, outcome, lost, curr], bucket)
        copy_parent = str(uuid4())
        self.write(copy_parent, [self.row("different", session=copy_parent)], bucket)
        side = bucket / copy_parent / "subagents"
        side.mkdir(parents=True)
        (side / "agent-abc.jsonl").write_text(
            json.dumps(self.row("derived", isSidechain=True, agentId="abc")) + "\n"
        )
        listing = inventory(
            self.project, config_dir=cfg, app_data=self.directory / "app"
        )
        item = next(r for r in listing["items"] if r["id"] == self.sid)
        result = review_session(self.project, item, listing)
        self.assertEqual(result["coverage"]["records"], 5)
        self.assertEqual(
            [r["text"] for r in result["events"]],
            [
                "Inspect order.",
                "Bash requested",
                "Bash returned an error (exit 2)",
                "Previous branch",
                "Now [attachment omitted]",
            ],
        )
        self.assertEqual(
            [r["independent"] for r in result["events"]],
            [True, False, False, False, True],
        )
        self.assertEqual(result["events"][3]["branch"], "abandoned-branch")
        for private in (
            "private stderr",
            "secret command",
            "hidden",
            "private attachment",
        ):
            self.assertNotIn(private, json.dumps(result["events"]))
        copied = review_session(
            self.project,
            next(r for r in listing["items"] if r["kind"] == "subagent"),
            listing,
        )
        self.assertEqual(copied["events"][0]["branch"], "copied-sidechain")
        self.assertEqual(copied["events"][0]["locator"]["session_id"], self.sid)
        self.assertFalse(copied["events"][0]["independent"])


if __name__ == "__main__":
    unittest.main()
