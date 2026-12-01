import argparse
import concurrent.futures
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import lessons


class LessonTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.project = self.base / "repo"
        self.project.mkdir()
        self.store = self.base / "private"
        self.parser = argparse.ArgumentParser()
        lessons.add_commands(self.parser.add_subparsers(required=True))

    def command(self, *flags, project=None, state=None):
        args = self.parser.parse_args(flags)
        args.project = project or self.project
        args.state_dir = state or self.store
        return args.handler(args)

    def propose(
        self,
        text="Check the displayed build.",
        *,
        kind="preference",
        revision=None,
        source="source:private",
    ):
        extra = ["--base", revision] if revision else []
        return self.command(
            "propose",
            "--id",
            "release",
            "--kind",
            kind,
            "--when",
            "Review a desktop release.",
            "--lesson",
            text,
            "--source",
            source,
            *extra,
        )

    def test_edit_decline_withdraw_and_restore_are_revision_specific(self):
        first = self.propose()
        a = first["revision"]
        path = Path(first["skill_path"])
        self.assertFalse(path.exists())
        self.command("accept", "release", "--revision", a)
        self.assertIn(a, path.read_text())
        self.assertNotIn("source:private", path.read_text())
        self.assertEqual(
            self.command("accept", "release", "--revision", a)["status"], "accepted"
        )
        with self.assertRaisesRegex(ValueError, "latest revision"):
            self.propose("Changed wording.")
        b = self.propose("Changed wording.", revision=a)["revision"]
        self.command("decline", "release", "--revision", b)
        self.assertEqual(
            self.propose("Changed wording.", revision=a)["status"], "declined"
        )
        self.assertEqual(self.command("inspect", "release")["active_revision"], a)
        with self.assertRaisesRegex(ValueError, "current proposed"):
            self.command("accept", "release", "--revision", b)
        c = self.propose("Only inspect release candidates.", revision=b)["revision"]
        self.command("accept", "release", "--revision", c)
        self.assertIn(c, path.read_text())
        with self.assertRaisesRegex(ValueError, "exact active"):
            self.command("withdraw", "release", "--revision", a)
        self.command("withdraw", "release", "--revision", c)
        self.assertFalse(path.exists())
        self.assertEqual(
            self.command("inspect", "release", "--revision", a)["status"], "superseded"
        )
        self.command("restore", "release", "--revision", a, "--base", c)
        self.assertIn(a, path.read_text())
        self.assertEqual(self.command("inspect", "release")["history"], [a, b, c])

    def receipt(self, revision, baseline):
        path = self.base / "comparison.json"
        case = {"revision": revision, "baseline_revision": baseline}
        for key, outcome in (("matching", "improved"), ("nonmatching", "preserved")):
            case[key] = {"outcome": outcome}
            for arm in ("baseline", "candidate"):
                observation = self.base / f"{key}-{arm}.json"
                data = json.dumps(
                    {"task": key, "arm": arm, "private": "fixture-only content"}
                ).encode()
                observation.write_bytes(data)
                case[key][arm] = {
                    "path": observation.name,
                    "sha256": hashlib.sha256(data).hexdigest(),
                }
        return case, path

    def test_method_needs_verified_observations_and_passed_comparison(self):
        row = self.propose(kind="method")
        r = row["revision"]
        with self.assertRaisesRegex(ValueError, "evaluation"):
            self.command("accept", "release", "--revision", r)
        case, path = self.receipt(r, None)

        def accept():
            path.write_text(json.dumps(case))
            return self.command(
                "accept", "release", "--revision", r, "--evaluation", str(path)
            )

        case["revision"] = "wrong"
        with self.assertRaisesRegex(ValueError, "another revision"):
            accept()
        case["revision"] = r
        case["nonmatching"]["outcome"] = "regression"
        with self.assertRaisesRegex(ValueError, "preserved"):
            accept()
        case["nonmatching"]["outcome"] = "preserved"
        target = case["matching"]["candidate"]
        case["matching"]["candidate"] = "placeholder"
        with self.assertRaisesRegex(ValueError, "path and SHA"):
            accept()
        case["matching"]["candidate"] = {"path": "missing.json", "sha256": "0" * 64}
        with self.assertRaises(FileNotFoundError):
            accept()
        case["matching"]["candidate"] = {**target, "sha256": "0" * 64}
        with self.assertRaisesRegex(ValueError, "recorded SHA"):
            accept()
        case["matching"]["candidate"] = case["matching"]["baseline"]
        with self.assertRaisesRegex(ValueError, "distinct"):
            accept()
        case["matching"]["candidate"] = target
        observed = path.parent / target["path"]
        original = observed.read_bytes()
        baseline_ref = case["matching"]["baseline"]
        observed.write_bytes((path.parent / baseline_ref["path"]).read_bytes())
        case["matching"]["candidate"] = {**target, "sha256": baseline_ref["sha256"]}
        with self.assertRaisesRegex(ValueError, "Identical matching observations"):
            accept()
        case["matching"]["candidate"] = target
        observed.write_bytes(original + b"late change")
        with self.assertRaisesRegex(ValueError, "recorded SHA"):
            accept()
        self.assertFalse(Path(row["skill_path"]).exists())
        observed.write_bytes(original)
        accepted = accept()
        evidence = accepted["decisions"][-1]["evaluation"]
        self.assertEqual(
            evidence["sha256"], hashlib.sha256(path.read_bytes()).hexdigest()
        )
        self.assertEqual(evidence["matching"]["candidate"]["sha256"], target["sha256"])
        self.assertNotIn("fixture-only content", json.dumps(evidence))

    def test_isolated_trial_uses_exact_revisions_and_rejects_stale_baseline(self):
        with self.assertRaisesRegex(ValueError, "Unknown"):
            self.command("trial", "release", "--revision", "unseen")
        self.assertFalse(self.store.exists())
        prior = self.propose()
        a = prior["revision"]
        native_skill = Path(prior["skill_path"])
        empty_trial = self.command("trial", "release", "--revision", a)
        self.assertIsNone(empty_trial["baseline_skill"])
        self.assertFalse(native_skill.exists())
        self.command("accept", "release", "--revision", a)
        self.assertEqual(native_skill.read_text(), empty_trial["candidate_skill"])

        b = self.propose("Try a verified alternative.", kind="method", revision=a)[
            "revision"
        ]
        original_state = (self.store / "lessons.sqlite3").read_bytes()
        trial = self.command("trial", "release", "--revision", b)
        self.assertEqual((self.store / "lessons.sqlite3").read_bytes(), original_state)
        self.assertEqual(trial["baseline_revision"], a)
        self.assertEqual(trial["baseline_skill"], native_skill.read_text())
        self.assertEqual(trial["candidate_revision"], b)
        self.assertEqual(
            trial["skill_relative_path"],
            str(native_skill.relative_to(self.project.resolve())),
        )
        case, receipt = self.receipt(b, None)
        receipt.write_text(json.dumps(case))
        with self.assertRaisesRegex(ValueError, "evaluated baseline"):
            self.command(
                "accept", "release", "--revision", b, "--evaluation", str(receipt)
            )
        self.assertEqual(trial["baseline_skill"], native_skill.read_text())
        case.pop("baseline_revision")
        receipt.write_text(json.dumps(case))
        with self.assertRaisesRegex(ValueError, "baseline revision"):
            self.command(
                "accept", "release", "--revision", b, "--evaluation", str(receipt)
            )
        case["baseline_revision"] = a
        receipt.write_text(json.dumps(case))
        self.command("accept", "release", "--revision", b, "--evaluation", str(receipt))
        self.assertEqual(trial["candidate_skill"], native_skill.read_text())

    def test_read_only_empty_view_project_isolation_and_distinct_directory_same_path(
        self,
    ):
        self.assertEqual(self.command("inspect")["lessons"], [])
        self.assertFalse(self.store.exists())
        row = self.propose()
        self.command("accept", "release", "--revision", row["revision"])
        other = self.base / "other"
        other.mkdir()
        self.assertEqual(self.command("inspect", project=other)["lessons"], [])
        self.project.rename(self.base / "moved")
        self.project.mkdir()
        with self.assertRaisesRegex(ValueError, "directory was replaced"):
            self.command("inspect")

    def test_private_state_and_filesystem_ownership(self):
        args = [
            "propose",
            "--id",
            "release",
            "--kind",
            "preference",
            "--when",
            "on builds",
            "--lesson",
            "Check",
            "--source",
            "user",
        ]
        with self.assertRaisesRegex(ValueError, "outside"):
            self.command(*args, state=self.project / ".private")
        self.assertFalse((self.project / ".private").exists())
        row = self.propose()
        path = Path(row["skill_path"])
        path.parent.mkdir(parents=True)
        path.write_text("user-owned")
        with self.assertRaisesRegex(ValueError, "differs"):
            self.command("accept", "release", "--revision", row["revision"])
        self.assertEqual(path.read_text(), "user-owned")
        path.unlink()
        path.symlink_to(self.base / "outside")
        with self.assertRaisesRegex(ValueError, "Unsafe"):
            self.command("accept", "release", "--revision", row["revision"])
        self.assertFalse((self.base / "outside").exists())

    def test_publication_interruption_reuses_recorded_intent_and_preserves_drift(self):
        a = self.propose()["revision"]
        self.command("accept", "release", "--revision", a)
        replacement = self.propose("Narrower method.", revision=a)
        b = replacement["revision"]
        path = Path(replacement["skill_path"])
        plan = ("accept", "release", "--revision", b)
        with (
            patch.object(lessons, "_write_skill", side_effect=OSError("full disk")),
            self.assertRaisesRegex(OSError, "full disk"),
        ):
            self.command(*plan)
        self.assertIn(a, path.read_text())
        self.assertEqual(self.command("inspect", "release")["projection"], "pending")
        write = lessons._write_skill

        def interrupt(*args):
            write(*args)
            raise OSError("power loss")

        with (
            patch.object(lessons, "_write_skill", side_effect=interrupt),
            self.assertRaisesRegex(OSError, "power loss"),
        ):
            self.command(*plan)
        self.assertIn(b, path.read_text())
        with patch.object(
            lessons, "_write_skill", side_effect=AssertionError("duplicate publication")
        ):
            self.assertEqual(self.command(*plan)["active_revision"], b)
        path.write_text("manual change")
        self.assertEqual(self.command("inspect", "release")["projection"], "drift")
        with self.assertRaisesRegex(ValueError, "differs"):
            self.command("withdraw", "release", "--revision", b)
        self.assertEqual(path.read_text(), "manual change")

    def test_overlapping_decisions_publish_one_current_revision(self):
        a = self.propose()["revision"]

        def approve(_):
            return self.command("accept", "release", "--revision", a)

        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
            actions = list(pool.map(approve, range(3)))
        for item in actions:
            self.assertEqual(item["active_revision"], a)
        self.assertEqual(len(self.command("inspect", "release")["decisions"]), 1)

    def test_restore_order_and_stale_confirmation(self):
        a = self.propose()["revision"]
        self.command("accept", "release", "--revision", a)
        b = self.propose("A second rule.", revision=a)["revision"]
        self.command("accept", "release", "--revision", b)
        self.command("restore", "release", "--revision", a, "--base", b)
        self.assertEqual(
            self.propose("A second rule.", revision=a)["status"], "superseded"
        )
        with self.assertRaisesRegex(ValueError, "current head"):
            self.command("restore", "release", "--revision", a, "--base", "unrelated")
        # A retried successful restoration is harmless.
        self.command("restore", "release", "--revision", a, "--base", b)
        self.command("restore", "release", "--revision", b, "--base", a)
        self.command("withdraw", "release", "--revision", b)
        restored = self.command("restore", "release", "--revision", a, "--base", b)
        self.assertEqual(restored["active_revision"], a)

    def test_same_event_in_another_encoding_is_one_observation(self):
        flags = [
            "propose",
            "--id",
            "release",
            "--kind",
            "preference",
            "--when",
            "release reviews",
            "--lesson",
            "Inspect the result.",
        ]

        def record(sources, base=None):
            args = self.parser.parse_args(flags + (["--base", base] if base else []))
            args.project, args.state_dir, args.source = (
                self.project,
                self.store,
                sources,
            )
            return args.handler(args)

        first = {
            "harness": "codex",
            "id": "identical",
            "role": "user",
            "locator": {"path": "old.jsonl", "sha256": "native", "line": 20},
        }
        moved = {
            **first,
            "locator": {"path": "new.jsonl.zst", "sha256": "native", "line": 20},
        }
        a = record([first])
        self.command("decline", "release", "--revision", a["revision"])
        replay = record([moved])
        self.assertEqual(replay["revision"], a["revision"])
        self.assertEqual(replay["status"], "declined")
        self.assertEqual(len(replay["sources"]), 1)
        self.assertEqual(replay["sources"][0]["locator"], first["locator"])
        self.assertEqual(replay["sources"][0]["also_located_at"], [moved["locator"]])
        new = {**first, "id": "independent", "locator": {"path": "main", "line": 1}}
        b = record([new], a["revision"])
        self.assertNotEqual(b["revision"], a["revision"])
        self.assertEqual(len(b["sources"]), 2)
        self.assertEqual(b["status"], "proposed")

    def test_verified_copy_across_harnesses_preserves_native_locators(self):
        original = {
            "harness": "claude",
            "id": "event-1",
            "role": "user",
            "locator": {"path": "claude.jsonl", "line": 1},
        }
        codex = {**original, "harness": "codex", "locator": {"path": "codex.jsonl"}}
        grok = {**original, "harness": "grok", "locator": {"path": "grok.json"}}
        # Even the same local event ID is independent without verified lineage.
        self.assertEqual(len(lessons._combine_sources([original, codex, grok])), 3)
        copy = {**grok, "origin_event": {"harness": "claude", "id": "event-1"}}
        for first, second in ((original, copy), (copy, original)):
            observed = lessons._combine_sources([first, second])
            self.assertEqual(len(observed), 1)
            self.assertEqual(
                lessons._source_key(observed[0]), ("event", "claude", "event-1")
            )
            self.assertEqual(observed[0]["locator"], first["locator"])
            self.assertEqual(
                observed[0]["also_located_at"],
                [
                    {
                        **second["locator"],
                        "harness": second["harness"],
                        "event_id": second["id"],
                    }
                ],
            )
            self.assertEqual(
                lessons._combine_sources([*observed, first, second]), observed
            )

    def test_foreign_publication_after_an_interruption_remains_untouched(self):
        row = self.propose()
        target = Path(row["skill_path"])
        approve = ("accept", "release", "--revision", row["revision"])
        with (
            patch.object(lessons, "_write_skill", side_effect=OSError("interrupted")),
            self.assertRaises(OSError),
        ):
            self.command(*approve)
        target.parent.mkdir(parents=True)
        target.write_text("Another writer takes this name.")
        with self.assertRaisesRegex(ValueError, "differs"):
            self.command(*approve)
        inspected = self.command("inspect", "release")
        self.assertIsNone(inspected["pending"])
        self.assertIsNone(inspected["active_revision"])
        self.assertEqual(inspected["projection"], "drift")
        self.assertEqual(target.read_text(), "Another writer takes this name.")
        self.command("decline", "release", "--revision", row["revision"])
