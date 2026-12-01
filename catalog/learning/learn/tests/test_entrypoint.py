import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from urllib.parse import quote
from uuid import uuid4


class InstalledLearnTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.project = self.root / "project"
        install = self.project / ".agents" / "skills" / "learn"
        shutil.copytree(
            Path(__file__).resolve().parents[1],
            install,
            ignore=shutil.ignore_patterns("tests", "__pycache__"),
        )
        self.state = self.root / "state"
        self.entry = [
            sys.executable,
            str(install / "scripts" / "learn.py"),
            "--state-dir",
            str(self.state),
            "--project",
            str(self.project),
        ]

    def run_cli(self, *arguments, succeeds=True):
        result = subprocess.run(
            [*self.entry, *arguments],
            capture_output=True,
            text=True,
            cwd=self.root,
            env={"HOME": str(self.root), "PATH": ""},
            check=False,
        )
        self.assertEqual(result.returncode, 0 if succeeds else 1, result.stderr)
        return json.loads(result.stdout if succeeds else result.stderr)

    def test_selected_native_source_to_project_skill_and_withdrawal(self):
        head = {
            "type": "session_meta",
            "payload": {
                "id": "demo",
                "cwd": str(self.project),
                "source": "cli",
                "thread_source": "user",
            },
        }
        event = {
            "timestamp": "2026-01-01T10:00:00Z",
            "type": "event_msg",
            "payload": {
                "type": "user_message",
                "message": "Please use the delivery docket for a dispatch count.",
            },
        }
        rollout = self.root / "demo.jsonl"
        original = "".join(json.dumps(obj) + "\n" for obj in (head, event)).encode()
        rollout.write_bytes(original)
        preview = self.run_cli(
            "preview", str(rollout), "--start-line", "2", "--end-line", "2"
        )
        self.assertNotIn("text", preview["events"][0])
        digest = hashlib.sha256(original.splitlines(keepends=True)[1]).hexdigest()
        self.assertEqual(preview["events"][0]["locator"]["sha256"], digest)
        self.assertEqual(self.run_cli("inspect")["lessons"], [])
        self.assertFalse(self.state.exists())

        proposal = [
            "propose",
            "--id",
            "dispatch",
            "--kind",
            "preference",
            "--when",
            "Counting a completed dispatch.",
            "--lesson",
            "Read the delivery docket.",
            "--from-event",
            str(rollout),
            "2",
        ]
        self.assertIn("error", self.run_cli(*proposal, "0" * 64, succeeds=False))
        self.assertFalse(self.state.exists())
        record = self.run_cli(*proposal, digest)
        rev = record["revision"]
        skill = Path(record["skill_path"])
        self.assertFalse(skill.exists())
        self.assertEqual(
            self.run_cli("accept", "dispatch", "--revision", rev)["projection"],
            "active",
        )
        self.assertIn(rev, skill.read_text())
        self.assertNotIn(str(rollout), skill.read_text())
        self.assertEqual(self.run_cli(*proposal, digest)["revision"], rev)
        self.run_cli("withdraw", "dispatch", "--revision", rev)
        self.assertFalse(skill.exists())
        self.assertEqual(rollout.read_bytes(), original)

        claim = dict(
            event,
            payload={"type": "agent_message", "message": "The dispatch check worked."},
        )
        line = (json.dumps(claim) + "\n").encode()
        rollout.write_bytes(original + line)
        hypothesis = [*proposal]
        hypothesis[hypothesis.index("dispatch")] = "dispatch-check"
        hypothesis[-1] = "3"
        hypothesis.append(hashlib.sha256(line).hexdigest())
        self.run_cli(*hypothesis, succeeds=False)
        hypothesis[hypothesis.index("preference")] = "method"
        candidate = self.run_cli(*hypothesis)
        self.assertEqual(candidate["sources"][0]["support"], "context_only")
        self.assertEqual(candidate["sources"][0]["role"], "assistant")
        self.run_cli(
            "accept",
            "dispatch-check",
            "--revision",
            candidate["revision"],
            succeeds=False,
        )
        self.assertFalse(Path(candidate["skill_path"]).exists())

    def test_claude_and_grok_sessions_support_one_project_lesson(self):
        sid = str(uuid4())
        bucket = re.sub(r"[^A-Za-z0-9-]", "-", str(self.project))
        claude_dir = self.root / ".claude" / "projects" / bucket
        claude_dir.mkdir(parents=True)
        grok_dir = (
            self.root / ".grok" / "sessions" / quote(str(self.project), safe="") / sid
        )
        grok_dir.mkdir(parents=True)
        (grok_dir / "summary.json").write_text(
            json.dumps(
                {
                    "info": {"id": sid, "cwd": str(self.project)},
                    "chat_format_version": 1,
                }
            )
        )
        paths = {
            "claude": claude_dir / f"{sid}.jsonl",
            "grok": grok_dir / "chat_history.jsonl",
        }
        private_text = "Please confirm the order from the printed dispatch docket."
        rows = {
            "claude": {
                "type": "user",
                "sessionId": sid,
                "uuid": str(uuid4()),
                "parentUuid": None,
                "cwd": str(self.project),
                "version": "2.1.330",
                "origin": {"kind": "human"},
                "message": {"role": "user", "content": private_text},
            },
            "grok": {
                "type": "user",
                "prompt_index": 0,
                "content": [
                    {"type": "text", "text": f"<user_query>{private_text}</user_query>"}
                ],
            },
        }
        evidence = {}
        for harness, path in paths.items():
            with self.subTest(harness=harness):
                data = (json.dumps(rows[harness]) + "\n").encode()
                path.write_bytes(data)
                page = self.run_cli("sessions", "--source-harness", harness)
                self.assertEqual(page["source_harness"], harness)
                self.assertEqual([s["rollout"] for s in page["sessions"]], [str(path)])
                report = self.run_cli("preview", "--source-harness", harness, str(path))
                self.assertNotIn(private_text, json.dumps(report))
                (event,) = report["events"]
                self.assertTrue(event["independent"])
                self.assertEqual(
                    event["locator"]["sha256"], hashlib.sha256(data).hexdigest()
                )
                evidence[harness] = [
                    str(path),
                    str(event["locator"]["line"]),
                    event["locator"]["sha256"],
                ]

        output = self.root / "whole-project"
        captured = self.run_cli("corpus", "--output", str(output))
        inventory = json.loads((output / "inventory.json").read_text())["sources"]
        self.assertEqual(set(inventory), {"codex", "claude", "grok"})
        self.assertEqual(captured["sources"]["codex"]["listed"], 0)
        for harness in ("claude", "grok"):
            (source,) = inventory[harness]["items"]
            result = json.loads((output / source["result_file"]).read_text())
            direct = [event for event in result["events"] if event["independent"]]
            self.assertEqual(len(direct), 1)
            self.assertEqual(direct[0]["locator"]["sha256"], evidence[harness][2])
            self.assertEqual(captured["sources"][harness]["recorded"], 1)
        self.assertFalse(self.state.exists())
        proposal = [
            "propose",
            "--id",
            "dispatch",
            "--kind",
            "preference",
            "--when",
            "Checking a dispatch.",
            "--lesson",
        ]
        a = self.run_cli(
            *proposal,
            "Read the dispatch docket.",
            "--source-harness",
            "claude",
            "--from-event",
            *evidence["claude"],
        )
        self.assertEqual([s["harness"] for s in a["sources"]], ["claude"])
        b = self.run_cli(
            *proposal,
            "Read the printed docket.",
            "--source-harness",
            "grok",
            "--from-event",
            *evidence["grok"],
            "--base",
            a["revision"],
        )
        self.assertEqual([s["harness"] for s in b["sources"]], ["grok"])
        flags = [
            *proposal,
            "Confirm the count on the printed docket.",
            "--base",
            b["revision"],
            "--source-harness",
            "grok",
            "--from-event",
            *evidence["grok"],
            "--also-from",
            "claude",
        ]
        self.run_cli(*flags, *evidence["claude"][:2], "0" * 64, succeeds=False)
        self.assertEqual(
            self.run_cli("inspect", "dispatch")["latest_revision"], b["revision"]
        )
        combined = self.run_cli(*flags, *evidence["claude"])
        rev = combined["revision"]
        self.assertNotEqual(rev, b["revision"])
        self.assertEqual(len(combined["sources"]), 2)
        self.assertEqual(
            {s["harness"]: s["locator"]["path"] for s in combined["sources"]},
            {h: str(p) for h, p in paths.items()},
        )
        (lesson,) = self.run_cli("inspect")["lessons"]
        self.assertEqual((lesson["id"], lesson["revision"]), ("dispatch", rev))
        activated = self.run_cli("accept", "dispatch", "--revision", rev)
        skill = self.project / ".agents" / "skills" / "learn-dispatch" / "SKILL.md"
        self.assertEqual(activated["skill_path"], str(skill))
        self.assertIn(rev, skill.read_text())
        self.assertNotIn(private_text, skill.read_text())
        self.assertFalse((self.project / ".claude").exists())
        self.assertFalse((self.project / ".grok").exists())
        self.run_cli("withdraw", "dispatch", "--revision", rev)
        self.assertFalse(skill.exists())
        self.assertEqual(self.run_cli("inspect", "dispatch")["status"], "withdrawn")
        for harness, path in paths.items():
            self.assertEqual(path.read_text(), json.dumps(rows[harness]) + "\n")


if __name__ == "__main__":
    unittest.main()
