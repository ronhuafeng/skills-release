import hashlib
import json
import pathlib
import sys
import tempfile
import unittest
from urllib.parse import quote

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
from grok_evidence import inventory, preview, review_session, sessions


def query(text, index=0, **extra):
    return {
        "type": "user",
        "prompt_index": index,
        "content": [{"type": "text", "text": "<user_query>" + text + "</user_query>"}],
        **extra,
    }


def encode(rows):
    return b"".join(json.dumps(row).encode() + b"\n" for row in rows)


class GrokEvidenceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = pathlib.Path(self.tmp.name).resolve()
        self.home = self.root / "grok"
        self.project = self.root / "work"
        self.project.mkdir()

    def session(self, sid, rows, *, cwd=None, **summary):
        cwd = cwd or self.project
        directory = self.home / "sessions" / quote(str(cwd), safe="") / sid
        directory.mkdir(parents=True)
        summary = {
            "info": {"id": sid, "cwd": str(cwd)},
            "chat_format_version": 1,
            "updated_at": sid,
            **summary,
        }
        (directory / "summary.json").write_text(json.dumps(summary))
        chat = directory / "chat_history.jsonl"
        chat.write_bytes(encode(rows))
        return chat

    def test_projects_window_and_private_context(self):
        real = query("Read the release note.")
        real["content"][0]["text"] = (
            "<rules><user_query>never include injected rules</user_query></rules>"
            "<user_query>Read the release note.<system-reminder>hidden</system-reminder></user_query>"
        )
        rows = [
            query("<system-reminder>synthetic task</system-reminder>"),
            real,
            {"type": "tool_result", "content": "tool output"},
            {
                "type": "assistant",
                "content": "A claim, not a verified result.",
                "tool_calls": [{"arguments": "hidden details"}],
            },
            query("api_key = synthetic-example-secret", 2),
            query("synthetic", 3, synthetic_reason="generated"),
            {"type": "reasoning", "content": "not public"},
        ]
        chat = self.session("one", rows)
        data = chat.read_bytes()
        r = preview(self.project, chat)
        self.assertEqual(
            [e["text"] for e in r["events"]],
            ["Read the release note.", rows[3]["content"]],
        )
        first, assistant = r["events"]
        self.assertTrue(first["independent"])
        self.assertFalse(assistant["independent"])
        self.assertIsNone(r["cli_version"])
        one = preview(self.project, chat, start_line=2, end_line=2)
        self.assertEqual(one["events"], [first])
        loc = first["locator"]
        self.assertEqual(data[loc["start"] : loc["end"]], encode([real]))
        self.assertEqual(loc["sha256"], hashlib.sha256(encode([real])).hexdigest())
        self.assertEqual(chat.read_bytes(), data)

    def test_derived_sessions_and_stable_identity(self):
        row = query("Use the document code.")
        chat = self.session("one", [row])
        headless = self.session("two", [row], session_kind="headless")
        copied = self.session("three", [row], forked_from="one")
        before = preview(self.project, chat)["events"][0]
        for path in [headless, copied]:
            r = preview(self.project, path)
            self.assertFalse(r["events"][0]["independent"])
            self.assertNotEqual(r["events"][0]["id"], before["id"])
            self.assertEqual(r["coverage"]["status"], "partial")
        separate = self.session("independent", [row])
        other = preview(self.project, separate)["events"][0]
        self.assertTrue(other["independent"])
        self.assertNotEqual(other["id"], before["id"])
        with chat.open("ab") as out:
            out.write(encode([row, query("Only for the release.", 1)]))
        after = preview(self.project, chat)
        self.assertEqual(after["events"][0], before)
        self.assertEqual(after["coverage"]["omitted"]["duplicate"], 1)

    def test_limits_partial_wrong_project_and_version(self):
        chat = self.session("one", [query("One"), query("Two", 1)])
        self.assertEqual(len(preview(self.project, chat, max_events=1)["events"]), 1)
        self.assertIn(
            "event limit", preview(self.project, chat, max_events=1)["coverage"]["gaps"]
        )
        self.assertIn(
            "byte limit", preview(self.project, chat, max_bytes=3)["coverage"]["gaps"]
        )
        with chat.open("ab") as stream:
            stream.write(b'broken\n{"partial"')
        r = preview(self.project, chat)
        self.assertEqual(r["coverage"]["omitted"]["malformed"], 1)
        self.assertIn("incomplete last record", r["coverage"]["gaps"])
        other = self.root / "other"
        other.mkdir()
        with self.assertRaisesRegex(ValueError, "another project"):
            preview(other, chat)
        unsupported = self.session("bad", [], chat_format_version=2)
        with self.assertRaisesRegex(ValueError, "unsupported"):
            preview(self.project, unsupported)

    def test_discovery_reads_only_selected_bucket_and_rejects_symlinks(self):
        first = self.session("a", [])
        self.session("b", [], generated_title="fixture title")
        self.session("c", [], session_kind="subagent")
        self.session("d", [], cwd=self.root)
        listing = sessions(self.project, 1, home=self.home)
        self.assertEqual([r["id"] for r in listing["sessions"]], ["b"])
        self.assertNotIn("title", listing["sessions"][0])
        page = sessions(self.project, 1, cursor=listing["next_cursor"], home=self.home)
        self.assertEqual([r["id"] for r in page["sessions"]], ["a"])
        first.unlink()
        first.symlink_to(first.parent.parent / "b/chat_history.jsonl")
        with self.assertRaises((OSError, ValueError)):
            preview(self.project, first)
        self.assertEqual(
            sessions(self.project, home=self.home)["coverage"]["unreadable_summaries"],
            1,
        )

    def test_full_inventory_includes_nested_automation_and_explicit_gaps(self):
        self.session("main", [])
        self.session("agent", [], session_kind="subagent")
        nested = self.project / "nested"
        self.session(
            "batch",
            [],
            cwd=nested,
            git_root_dir=str(self.project),
            session_kind="headless",
        )
        self.session(
            "foreign",
            [],
            cwd=self.project / "other",
            git_root_dir=str(self.project / "other"),
        )
        self.session("outside", [], cwd=self.root / "sibling")
        self.session("ambiguous", [], cwd=self.project / "unknown")
        self.session("future-kind", [query("automated")], session_kind="new-kind")
        self.session("future-format", [], chat_format_version=2)
        gone = self.session("gone", [])
        gone.unlink()
        manifest = inventory(self.project, home=self.home)
        items = {i["id"]: i for i in manifest["items"]}
        self.assertEqual(
            set(items),
            {
                "main",
                "agent",
                "batch",
                "ambiguous",
                "future-kind",
                "future-format",
                "gone",
            },
        )
        self.assertEqual(items["batch"]["kind"], "headless")
        self.assertIsNone(items["gone"]["path"])
        self.assertIsNone(items["ambiguous"]["path"])
        self.assertEqual(len(manifest["gaps"]), 3)
        self.assertEqual(
            review_session(self.project, items["gone"], manifest)["coverage"]["status"],
            "unavailable",
        )
        self.assertEqual(
            review_session(self.project, items["future-kind"], manifest)["coverage"][
                "status"
            ],
            "partial",
        )

    def test_full_review_keeps_whole_text_and_explicit_attribution(self):
        long = "reusable " * 170 + "done"
        rows = [
            query(long),
            query(long),
            query("<system-reminder>internal-only</system-reminder>", 1),
            {
                "type": "assistant",
                "tool_calls": [
                    {
                        "id": "cmd",
                        "name": "run_terminal_command",
                        "arguments": "hidden args",
                    }
                ],
            },
            {
                "type": "tool_result",
                "tool_call_id": "cmd",
                "content": "exit: 7\nprivate stdout",
            },
            {
                "type": "tool_result",
                "tool_call_id": "other",
                "content": "exit: 0\nprivate stdout",
            },
        ]
        rows.extend({"type": "assistant", "content": str(i)} for i in range(85))
        original = self.session("a", rows)
        self.session(
            "b",
            rows + [{"type": "assistant", "content": "after resume"}],
            session_kind="subagent_resume",
            parent_session_id="a",
        )
        manifest = inventory(self.project, home=self.home)
        first, second = (
            review_session(self.project, i, manifest) for i in manifest["items"]
        )
        self.assertEqual(first["coverage"]["lines_read"], len(rows))
        self.assertEqual(first["coverage"]["bytes_read"], original.stat().st_size)
        self.assertEqual(first["events"][0]["text"], long)
        self.assertTrue(first["events"][0]["independent"])
        self.assertFalse(first["events"][1]["independent"])
        self.assertEqual(first["events"][1]["duplicate_of_line"], 1)
        self.assertEqual(first["events"][2]["role"], "automation")
        self.assertIn("exit code 7", first["events"][3]["text"])
        self.assertIn("outcome unverified", first["events"][4]["text"])
        self.assertNotIn("private stdout", str(first))
        self.assertNotIn("hidden args", str(first))
        self.assertNotIn("internal-only", str(first))
        self.assertEqual(second["coverage"]["inherited_prefix_lines"], len(rows))
        self.assertEqual(second["events"][0]["inherited_from"]["path"], str(original))
        self.assertEqual(second["events"][0]["id"], first["events"][0]["id"])
        self.assertFalse(any(e["independent"] for e in second["events"]))
        self.assertNotIn("inherited_from", second["events"][-1])

    def test_missing_parent_and_safe_derived_tool_receipts(self):
        rows = [
            {
                "type": "user",
                "prompt_index": 0,
                "content": "runtime envelope\nOBJECTIVE:\nCheck fixture.\nCHANGED_FILES:\ninternal context",
            },
            {"type": "assistant", "tool_calls": [{"id": "w", "name": "workflow"}]},
            {
                "type": "tool_result",
                "tool_call_id": "w",
                "content": "Tool `workflow` failed: fake detail",
            },
            {
                "type": "tool_result",
                "tool_call_id": "w",
                "content": "Smoke check passed for workflow sample",
            },
            {"type": "future-record", "content": "internal payload"},
        ]
        self.session(
            "a", rows, session_kind="subagent_resume", parent_session_id="missing"
        )
        manifest = inventory(self.project, home=self.home)
        result = review_session(self.project, manifest["items"][0], manifest)
        self.assertEqual(result["coverage"]["status"], "partial")
        self.assertEqual(len(result["coverage"]["gaps"]), 2)
        self.assertEqual(
            [e["text"] for e in result["events"]],
            [
                "Delegated objective: Check fixture.",
                "workflow: workflow tool reported failure",
                "workflow: workflow smoke check passed",
            ],
        )
        self.assertFalse(any(e["independent"] for e in result["events"]))


if __name__ == "__main__":
    unittest.main()
