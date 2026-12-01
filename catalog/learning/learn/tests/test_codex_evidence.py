import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from codex_evidence import _remote_key, inventory, preview, review_session

A = "11111111-1111-4111-8111-111111111111"
B = "22222222-2222-4222-8222-222222222222"
SEGMENT = "33333333-3333-4333-8333-333333333333"


def record(kind, payload, ordinal):
    return (
        json.dumps(
            {
                "timestamp": f"2026-01-01T12:00:{ordinal:02d}Z",
                "ordinal": ordinal,
                "type": kind,
                "payload": payload,
            },
            separators=(",", ":"),
        ).encode()
        + b"\n"
    )


def message(text, ordinal, role="UserMessage"):
    item = {"type": role, "content": [{"type": "text", "text": text}]}
    return record("event_msg", {"type": "item_completed", "item": item}, ordinal)


class EvidenceTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.project = self.root / "project"
        self.project.mkdir()

    def meta(self, thread=A, ordinal=0, **fields):
        return record(
            "session_meta",
            {
                "id": thread,
                "cwd": str(self.project),
                "source": "cli",
                "cli_version": "test",
                **fields,
            },
            ordinal,
        )

    def source(self, data, thread=A, segment="", compressed=False):
        suffix = "_" + segment if segment else ""
        path = self.root / f"rollout-2026-01-01T12-00-00-{thread}{suffix}.jsonl"
        if compressed:
            path = path.with_suffix(".jsonl.zst")
            data = subprocess.check_output(["zstd", "-qc"], input=data)
        path.write_bytes(data)
        return path

    def test_readback_old_and_new_events_and_window(self):
        old_user = record(
            "event_msg", {"type": "user_message", "message": "Human preference"}, 1
        )
        new_user = message("Newer instruction", 2)
        assistant = message("Claim with no proof", 3, "AgentMessage")
        data = self.meta() + old_user + new_user + assistant
        path = self.source(data)
        result = preview(self.project, path)
        events = result["events"]
        self.assertEqual([e["role"] for e in events], ["user", "user", "assistant"])
        self.assertEqual([e["independent"] for e in events], [True, True, False])
        event = events[1]
        loc = event["locator"]
        self.assertEqual(data[loc["start"] : loc["end"]], new_user)
        self.assertEqual(loc["sha256"], hashlib.sha256(new_user).hexdigest())
        selected = preview(self.project, path, start_line=3, end_line=3)
        self.assertEqual(selected["events"], [event])
        self.assertEqual(selected["coverage"]["bytes_read"], loc["end"])
        self.assertEqual(result["coverage"]["status"], "complete")
        # An append keeps old event identities and does not overwrite the user's source.
        path.write_bytes(data + message("Later", 4))
        self.assertEqual(preview(self.project, path)["events"][:3], events)
        self.assertEqual(path.read_bytes(), data + message("Later", 4))

    @unittest.skipUnless(shutil.which("zstd"), "zstd unavailable")
    def test_segmented_compressed_fork_preserves_original_locator(self):
        parent_prefix = self.meta() + message("Original", 1)
        original = self.source(
            parent_prefix + message("After fork", 2), compressed=True
        )
        reference = {
            "thread_id": A,
            "end_ordinal_exclusive": 2,
            "end_byte_offset": len(parent_prefix),
        }
        segment_prefix = self.meta(ordinal=2, history_base=reference) + message(
            "Segment event", 3
        )
        segment = self.source(segment_prefix, segment=SEGMENT, compressed=True)
        fork_base = {
            "thread_id": SEGMENT,
            "end_ordinal_exclusive": 4,
            "end_byte_offset": len(segment_prefix),
        }
        fork = self.source(
            self.meta(B, 4, history_base=fork_base, forked_from_id=A)
            + message("Fork owns", 5),
            B,
        )
        inherited, middle, own = preview(
            self.project, fork, sources=(segment, original)
        )["events"]
        self.assertEqual(
            [inherited["text"], middle["text"], own["text"]],
            ["Original", "Segment event", "Fork owns"],
        )
        parent = preview(self.project, original)["events"][0]
        self.assertEqual(
            (inherited["id"], inherited["locator"]), (parent["id"], parent["locator"])
        )
        self.assertFalse(inherited["independent"])
        self.assertFalse(middle["independent"])
        selected = preview(self.project, fork, start_line=2, end_line=2)
        self.assertFalse(selected["events"][0]["independent"])
        self.assertEqual(selected["cli_version"], own["locator"]["cli_version"])
        self.assertTrue(own["independent"])
        missing = preview(self.project, fork)
        self.assertEqual(missing["coverage"]["status"], "partial")
        self.assertEqual([e["text"] for e in missing["events"]], ["Fork owns"])
        self.assertEqual(
            preview(self.project, original, start_line=2, end_line=2)["events"],
            [parent],
        )

    def test_exact_segment_line_validates_only_supplied_ancestral_prefix(self):
        base = (
            self.meta()
            + message("First", 1)
            + message("Second", 2)
            + message("Third", 3)
        )
        original = self.source(base + message("Outside the inherited range", 4))
        ref = {"thread_id": A, "end_ordinal_exclusive": 4, "end_byte_offset": len(base)}
        head_prefix = self.meta(B, 4, history_base=ref, forked_from_id=A) + message(
            "New preference", 5
        )
        head = self.source(head_prefix + message("Later", 6), B)
        selection = {"sources": (original,), "start_line": 2, "end_line": 2}
        budget = len(base) + len(head_prefix)

        result = preview(self.project, head, max_bytes=budget, **selection)
        self.assertEqual(result["coverage"]["status"], "complete")
        self.assertEqual(result["coverage"]["bytes_read"], budget)
        self.assertEqual([e["text"] for e in result["events"]], ["New preference"])
        self.assertTrue(result["events"][0]["independent"])
        self.assertEqual(result["events"][0]["locator"]["line"], 2)
        self.assertEqual(result["events"][0]["locator"]["path"], str(head))

        limited = preview(self.project, head, max_bytes=budget - 1, **selection)
        self.assertEqual(limited["coverage"]["status"], "partial")
        self.assertFalse(limited["events"][0]["independent"])
        original.write_bytes(base.replace(b'"ordinal":2', b'"ordinal":0'))
        invalid = preview(self.project, head, **selection)
        self.assertEqual(invalid["coverage"]["status"], "partial")
        self.assertFalse(invalid["events"][0]["independent"])

    def test_partial_boundaries_do_not_consume_damaged_prefix(self):
        base = self.meta() + message("Not inherited", 1)
        source = self.source(base)
        ref = {"thread_id": A, "end_ordinal_exclusive": 9, "end_byte_offset": len(base)}
        fork = self.source(self.meta(B, 9, history_base=ref) + message("own", 10), B)
        partial = preview(self.project, fork, sources=(source,))
        self.assertIn(
            "base ordinal does not match its byte boundary", partial["coverage"]["gaps"]
        )
        self.assertEqual([e["text"] for e in partial["events"]], ["own"])
        source.write_bytes(base + b'{"type":')
        incomplete = preview(self.project, source)
        self.assertEqual(incomplete["coverage"]["status"], "partial")
        self.assertEqual(len(incomplete["events"]), 1)
        limited = preview(self.project, source, max_bytes=len(self.meta()) + 10)
        self.assertIn("byte limit", limited["coverage"]["gaps"])
        self.assertEqual(limited["events"], [])
        self.assertEqual(preview(self.project, source, start_line=99)["events"], [])

    def test_scopes_filters_and_duplicate_messages(self):
        secret = "api_key=do-not-echo"
        normal = message("An instruction", 2)
        duplicate = record(
            "event_msg",
            {
                "type": "item_completed",
                "item": {
                    "type": "UserMessage",
                    "id": "same",
                    "content": [{"type": "text", "text": "An instruction"}],
                },
            },
            2,
        )
        copied = duplicate.replace(b'"ordinal":2', b'"ordinal":3')
        content = (
            self.meta()
            + message(secret, 1)
            + duplicate
            + copied
            + message("<environment_context>generated", 4)
        )
        content += record("response_item", {"type": "reasoning", "text": "private"}, 5)
        content += record(
            "event_msg",
            {
                "type": "thread_settings_applied",
                "thread_settings": {"cwd": str(self.root)},
            },
            6,
        )
        content += message("Other project", 7)
        result = preview(self.project, self.source(content))
        self.assertEqual([e["text"] for e in result["events"]], ["An instruction"])
        self.assertNotIn(secret, json.dumps(result))
        self.assertNotIn("Other project", json.dumps(result))
        self.assertEqual(result["coverage"]["omitted"]["duplicate"], 1)
        self.assertEqual(result["coverage"]["omitted"]["outside_project"], 1)
        path = self.source(self.meta(cwd=str(self.root)) + normal)
        with self.assertRaisesRegex(ValueError, "outside"):
            preview(self.project, path)
        link = self.root / "copy.jsonl"
        link.symlink_to(path)
        with self.assertRaisesRegex(ValueError, "symlink"):
            preview(self.project, link)

    def test_a_lineage_stripped_copy_has_one_observation_identity(self):
        event = record(
            "event_msg",
            {
                "type": "item_completed",
                "item": {
                    "type": "UserMessage",
                    "id": "native-item-42",
                    "content": [{"type": "text", "text": "Do this when applicable."}],
                },
            },
            2,
        )
        primary = self.source(self.meta() + message("Earlier context", 1) + event)
        split = self.source(
            self.meta(B) + event.replace(b'"ordinal":2', b'"ordinal":1'), B
        )
        first = preview(self.project, primary, start_line=3, end_line=3)["events"][0]
        second = preview(self.project, split, start_line=2, end_line=2)["events"][0]
        self.assertNotEqual(first["locator"], second["locator"])
        self.assertEqual(first["id"], second["id"])

    def test_physical_split_cannot_claim_another_threads_native_event(self):
        home = self.root / "codex"
        folder = home / "sessions"
        folder.mkdir(parents=True)
        original_event = record(
            "event_msg",
            {
                "type": "item_completed",
                "thread_id": A,
                "item": {
                    "type": "UserMessage",
                    "id": "original-42",
                    "content": [{"type": "text", "text": "Human instruction."}],
                },
            },
            1,
        )
        paths = {}
        for thread in (A, B):
            path = self.source(self.meta(thread) + original_event, thread)
            paths[thread] = path.rename(folder / path.name)
        idx = inventory(self.project, home=home)
        rows = {item["id"]: item for item in idx["items"]}
        for thread in (A, B):
            (selected,) = preview(
                self.project, paths[thread], start_line=2, end_line=2
            )["events"]
            (full,) = review_session(self.project, rows[thread], idx)["events"]
            for e in (selected, full):
                self.assertEqual(e["owner_thread_id"], A)
                self.assertEqual(e["independent"], thread == A)
            self.assertEqual(selected["id"], full["id"])

    def test_desktop_attachment_wrapper_exposes_only_the_explicit_request(self):
        home = self.root / "codex"
        folder = home / "sessions"
        folder.mkdir(parents=True)
        text = "# Files pasted by the user:\n\n## private attachment title\n/path/to/attachment\n\n## My request:\nRead the underlying table."
        data = self.meta() + message(text, 1)
        data += record(
            "response_item",
            {
                "type": "message",
                "role": "assistant",
                "phase": "analysis",
                "content": [{"type": "text", "text": "private analysis"}],
            },
            2,
        )
        src = self.source(data)
        path = src.rename(folder / src.name)
        idx = inventory(self.project, home=home)
        for report in (
            preview(self.project, path),
            review_session(self.project, idx["items"][0], idx),
        ):
            (event,) = report["events"]
            self.assertTrue(event["independent"])
            self.assertEqual(event["text"], "Read the underlying table.")
            self.assertNotIn("private attachment", json.dumps(report))
            self.assertNotIn("private analysis", json.dumps(report))

    def test_unusual_json_is_bounded_and_cannot_imply_project_scope(self):
        deep = b"[" * 2000 + b"0" + b"]" * 2000 + b"\n"
        source = self.source(self.meta() + deep + message("After unknown record", 2))
        result = preview(self.project, source)
        self.assertEqual(result["coverage"]["status"], "partial")
        self.assertEqual(result["events"], [])
        big = self.source(self.meta() + message("x" * 65536, 1))
        limited = preview(self.project, big, max_bytes=4096)
        self.assertEqual(limited["coverage"]["bytes_read"], 4096)
        self.assertEqual(limited["events"], [])

    def test_generated_sessions_and_copied_forks_cannot_corroborate(self):
        for fields in (
            {"forked_from_id": B},
            {"source": {"subagent": {"thread_spawn": {}}}},
            {"source": "exec"},
        ):
            with self.subTest(fields=fields):
                result = preview(
                    self.project,
                    self.source(self.meta(**fields) + message("Instruction", 1)),
                )
                self.assertFalse(result["events"][0]["independent"])

    def test_corpus_reconciles_stored_files_index_and_proven_checkout(self):
        home = self.root / "codex"
        active, archived = home / "sessions", home / "archived_sessions"
        active.mkdir(parents=True)
        archived.mkdir()
        old_checkout = self.root / "removed" / "project"
        nested = self.project / "subdir"
        a = self.source(
            self.meta(cwd=str(nested))
            + message("Primary", 1)
            + record("turn_context", {"cwd": str(old_checkout)}, 2)
            + message("Changed checkout", 3)
        )
        a = a.rename(archived / a.name)
        duplicate = active / a.name
        shutil.copy(a, duplicate)
        external = self.source(
            self.meta(B, cwd=str(old_checkout)) + message("Old checkout", 1), B
        )
        wrong_path = self.root / "other" / "project"
        orphan = active / "orphan.jsonl"
        orphan.write_bytes(
            self.meta("orphan", cwd=str(old_checkout)) + message("Unindexed", 1)
        )
        (active / "other.jsonl").write_bytes(
            self.meta(
                "other",
                cwd=str(wrong_path),
                git={"repository_url": "https://wrong.example/org/project.git"},
            )
            + message("Other project private", 1)
        )
        absent_head = active / f"rollout-2026-01-01T12-00-00-{A}_{SEGMENT}.jsonl"
        with closing(sqlite3.connect(home / "state_5.sqlite")) as db, db:
            db.execute(
                "CREATE TABLE threads(id,rollout_path,cwd,source,archived,git_origin_url)"
            )
            db.executemany(
                "INSERT INTO threads VALUES (?,?,?,?,?,?)",
                [
                    (A, str(absent_head), str(nested), "vscode", 1, None),
                    (
                        B,
                        str(external),
                        str(old_checkout),
                        "cli",
                        0,
                        "git@code.example:org/project.git",
                    ),
                    (
                        "other",
                        None,
                        str(wrong_path),
                        "cli",
                        0,
                        "https://wrong.example/org/project.git",
                    ),
                ],
            )
        with patch(
            "codex_evidence._project_remote",
            return_value=_remote_key("https://code.example/org/project"),
        ):
            result = inventory(self.project, home=home)
        self.assertEqual(result["indexed_threads"], 2)
        self.assertEqual(
            {r["path"] for r in result["items"]},
            {str(a), str(duplicate), str(orphan), str(external), None},
        )
        self.assertIn(
            "native thread index", result["checkout_proof"][str(old_checkout)]
        )
        self.assertEqual(len(result["gaps"]), 1)
        output = [review_session(self.project, row, result) for row in result["items"]]
        self.assertNotIn("Other project private", json.dumps(output))
        self.assertEqual(
            {e["text"] for r in output for e in r["events"]},
            {"Primary", "Old checkout", "Unindexed", "Changed checkout"},
        )
        self.assertEqual(
            len(
                {e["id"] for r in output for e in r["events"] if e["text"] == "Primary"}
            ),
            1,
        )
        self.assertEqual(sum(r["coverage"]["reached_eof"] for r in output), 4)
        with (
            patch.dict(os.environ, {"CODEX_HOME": str(home)}),
            patch(
                "codex_evidence._project_remote",
                return_value=_remote_key("https://code.example/org/project"),
            ),
        ):
            (switched,) = preview(self.project, a, start_line=4, end_line=4)["events"]
            self.assertTrue(switched["independent"])
            self.assertEqual(switched["text"], "Changed checkout")
            (event,) = preview(self.project, external, start_line=2, end_line=2)[
                "events"
            ]
            self.assertTrue(event["independent"])
            self.assertEqual(
                event["id"],
                next(
                    e["id"]
                    for r in output
                    for e in r["events"]
                    if e["text"] == "Old checkout"
                ),
            )
            with self.assertRaisesRegex(ValueError, "outside"):
                preview(self.project, active / "other.jsonl", start_line=2, end_line=2)

    def test_full_stream_preserves_terminal_outcome_and_excludes_generated_and_tools(
        self,
    ):
        home = self.root / "home"
        directory = home / "sessions"
        directory.mkdir(parents=True)
        path = directory / "child.jsonl"
        data = self.meta(
            B,
            parent_thread_id=A,
            session_id=A,
            source={"subagent": {}},
            thread_source="subagent",
        )
        data += message("Delegated task", 1)
        data += record(
            "response_item", {"type": "reasoning", "text": "private thought"}, 2
        )
        data += record(
            "response_item",
            {"type": "function_call_output", "output": "private tool result"},
            3,
        )
        data += record(
            "response_item",
            {
                "type": "agent_message",
                "author": "child",
                "recipient": "parent",
                "content": [{"type": "text", "text": "Inspection complete."}],
            },
            4,
        )
        data += record(
            "event_msg",
            {"type": "task_complete", "last_agent_message": "Inspection complete."},
            5,
        )
        data += record(
            "event_msg",
            {"type": "task_complete", "last_agent_message": "Final observed result."},
            6,
        )
        # More than the old preview budget, but all later visible records must be returned.
        with path.open("wb") as f:
            f.write(data)
            for seq in range(7, 25):
                f.write(
                    record(
                        "response_item",
                        {"type": "function_call_output", "output": "x" * (1 << 20)},
                        seq,
                    )
                )
            f.write(
                message(
                    "<in-app-browser-context a='1'>Generated context</in-app-browser-context>",
                    25,
                )
            )
            f.write(
                message(
                    "<send_user_message_question_reply>generated</send_user_message_question_reply>",
                    26,
                )
            )
            f.write(
                message(
                    "<external_codex_apps_open_page>private</external_codex_apps_open_page>",
                    27,
                )
            )
            f.write(record("turn_context", {"cwd": str(self.root)}, 28))
            f.write(message("Other project private", 29))
            f.write(record("turn_context", {"cwd": str(self.project)}, 30))
            f.write(message("Late result", 31, "AgentMessage"))
            f.write(
                record(
                    "event_msg",
                    {"type": "task_started", "turn_id": "untrusted-task"},
                    32,
                )
            )
            f.write(
                record(
                    "event_msg",
                    {
                        "type": "item_completed",
                        "item": {
                            "type": "CommandExecution",
                            "command": "private command",
                            "aggregated_output": "private output",
                            "status": "failed",
                            "exit_code": 17,
                        },
                    },
                    33,
                )
            )
            f.write(
                record(
                    "event_msg",
                    {
                        "type": "item_completed",
                        "item": {
                            "type": "McpToolCall",
                            "arguments": {"private": "private payload"},
                            "status": "completed",
                        },
                    },
                    34,
                )
            )
            f.write(
                record(
                    "event_msg",
                    {"type": "turn_aborted", "turn_id": "untrusted-task"},
                    35,
                )
            )
        idx = inventory(self.project, home=home)
        (item,) = idx["items"]
        self.assertEqual(item["kind"], "subagent")
        result = review_session(self.project, item, idx)
        self.assertEqual(result["coverage"]["status"], "complete")
        self.assertEqual(result["coverage"]["bytes_read"], path.stat().st_size)
        self.assertTrue(result["coverage"]["reached_eof"])
        self.assertEqual(
            [e["text"] for e in result["events"]],
            [
                "Delegated task",
                "Inspection complete.",
                "Final observed result.",
                "Late result",
            ],
        )
        self.assertFalse(any(e["independent"] for e in result["events"]))
        self.assertEqual(result["coverage"]["omitted"]["outside_project"], 1)
        self.assertEqual(
            result["coverage"]["native_status"],
            {
                "tasks": {"task_complete": 2, "task_started": 1, "turn_aborted": 1},
                "items": {"CommandExecution.failed": 1, "McpToolCall.completed": 1},
                "command_exit_codes": {"17": 1},
            },
        )
        self.assertEqual(
            result["coverage"]["turn_status"]["untrusted-task"]["last_line"], 36
        )
        self.assertNotIn("private command", json.dumps(result))
        self.assertNotIn("private payload", json.dumps(result))
        self.assertFalse(
            any(
                preview(
                    self.project, path, start_line=26, end_line=28, max_bytes=32 << 20
                )["events"]
            )
        )

    @unittest.skipUnless(shutil.which("zstd"), "zstd unavailable")
    def test_full_stream_verifies_compressed_segment_with_an_ancestor_prefix(self):
        home = self.root / "home"
        folder = home / "sessions"
        folder.mkdir(parents=True)
        base = self.meta() + message("Root event", 1)
        ancestor = self.source(base + message("Later", 2), compressed=True)
        ancestor.rename(folder / ancestor.name)
        ref = {"thread_id": A, "end_byte_offset": len(base), "end_ordinal_exclusive": 2}
        segment = self.source(
            self.meta(ordinal=2, history_base=ref) + message("Only segment", 3),
            segment=SEGMENT,
            compressed=True,
        )
        segment.rename(folder / segment.name)
        idx = inventory(self.project, home=home)
        item = next(item for item in idx["items"] if item["segment_id"] == SEGMENT)
        projected = review_session(self.project, item, idx)
        self.assertEqual(projected["coverage"]["status"], "complete")
        self.assertEqual([e["text"] for e in projected["events"]], ["Only segment"])
        self.assertTrue(projected["events"][0]["independent"])


if __name__ == "__main__":
    unittest.main()
