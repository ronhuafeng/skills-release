import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from corpus import review


class CorpusReviewTest(unittest.TestCase):
    def test_snapshot_accounts_for_empty_unavailable_changed_and_derived_sessions(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            changed = project / "changing"
            empty = project / "empty"
            derived = project / "derived"
            for path in [changed, empty, derived]:
                path.write_text("original")

            class Reader:
                def inventory(self, project):
                    return {
                        "items": [
                            {
                                "id": id_,
                                "path": str(path) if path else None,
                                "kind": kind,
                            }
                            for id_, path, kind in [
                                ("empty", empty, "interactive"),
                                ("missing", None, "archived"),
                                ("derived", derived, "subagent"),
                                ("changed", changed, "interactive"),
                            ]
                        ],
                        "gaps": [],
                    }

                def review_session(self, project, item, inventory):
                    self.found = {row["id"] for row in inventory["items"]}
                    if item["id"] == "empty":
                        changed.write_text("grew after inventory")
                        events = []
                    else:
                        events = [
                            {
                                "role": "assistant",
                                "text": "reported outcome",
                                "independent": False,
                            }
                        ]
                    return {
                        "events": events,
                        "coverage": {"status": "complete", "gaps": []},
                    }

            class Unreadable:
                def inventory(self, project):
                    raise OSError("index unavailable")

            reader = Reader()
            out = project / "run"
            result = review(
                project, out, {"reader": reader, "unavailable": Unreadable()}
            )
            got = result["sources"]["reader"]
            self.assertEqual(reader.found, {"empty", "missing", "derived", "changed"})
            self.assertEqual(got["listed"], got["recorded"])
            self.assertEqual(got["session_status"], {"complete": 2, "unavailable": 2})
            self.assertEqual(got["event_roles"], {"assistant": 1})
            self.assertEqual(
                result["sources"]["unavailable"]["inventory_gaps"],
                ["index unavailable"],
            )
            inventory = json.loads((out / "inventory.json").read_text())
            records = {
                row["id"]: json.loads((out / row["result_file"]).read_text())
                for row in inventory["sources"]["reader"]["items"]
            }
            self.assertIn("changed", records["changed"]["coverage"]["gaps"][0])
            self.assertFalse(records["derived"]["events"][0]["independent"])
            self.assertEqual(out.stat().st_mode & 0o777, 0o700)
            self.assertEqual((out / "summary.json").stat().st_mode & 0o777, 0o600)
            with self.assertRaises(FileExistsError):
                review(project, out, {"example": reader})
