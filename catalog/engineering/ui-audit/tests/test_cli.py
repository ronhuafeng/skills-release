"""Exercise the same command and result files used by the coordinator."""

import json
from pathlib import Path
import subprocess
import tempfile
import unittest


AUDIT = Path(__file__).resolve().parents[1] / "scripts/ui-audit"


class RunTests(unittest.TestCase):
    def setUp(self):
        self.repo = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        (self.repo / "web").mkdir()
        self.save("profile.json", {"browser": "open preview", "widths": [375],
                  "groups": [{"key": key, "entries": ["/" + key], "states": ["open"],
                              "operations": "read"} for key in ("shell", "sessions")],
                  "writePaths": ["web"], "gates": ["make check"]})
        # Retain the exact input needed to reproduce a precision-sensitive calculation.
        (self.repo / "problems.json").write_text(
            '[{"id":"M","group":"shell","severity":"misleads","problem":"wrong sum",'
            '"decision":"correct sum","amount":0.100000000000000005},'
            '{"id":"P","group":"shell","severity":"polish","problem":"label","decision":"align"}]'
        )

    def save(self, path, data):
        (self.repo / path).write_text(json.dumps(data))

    def command(self, *args, error=None):
        result = subprocess.run([str(AUDIT), *args], cwd=self.repo, capture_output=True, text=True)
        if error is None:
            self.assertEqual(result.returncode, 0, result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(error, result.stderr)
        return result.stdout.strip()

    def prepare(self, mode):
        args = [] if mode == "review" else ["-problems", "problems.json"]
        return Path(self.command("prepare", mode, "-profile", "profile.json", *args, "-out", "run"))

    def final_packet(self, run):
        first = json.loads(self.command("packet", run, "verify.shell"))
        self.assertEqual(first["phase"], "first-look")
        self.assertNotIn("wrong sum", first["prompt"])
        self.assertNotIn("correct sum", first["prompt"])
        self.assertNotIn('"id": "P"', first["prompt"])
        unavailable = dict.fromkeys(("task", "alternative", "decision"), "Preview offline")
        self.save(first["resultPath"], {"structure": unavailable, "checks": [], "widthGaps": [{"width": 375, "reason": "offline"}]})
        final = json.loads(self.command("packet", run, "verify.shell"))
        self.assertNotEqual(first["resultPath"], final["resultPath"])
        self.assertIn("wrong sum", final["prompt"])
        self.assertNotIn("correct sum", final["prompt"])
        return final

    def test_independent_look_covers_extra_widths_before_disclosure_and_survives_readback(self):
        self.save("problems.json", [{"id": "A", "group": "shell", "problem": "private diagnosis",
                  "widths": [624], "Previous": {"detail": "prior verdict"}, "decision": "private fix"}])
        run = self.prepare("verify")
        first = json.loads(self.command("packet", run, "verify.shell"))
        self.assertIn("624", first["prompt"])
        self.assertNotIn("private diagnosis", first["prompt"])
        trace = run / "evidence/verify.shell/trace"
        check = {"width": 375, "observation": "two controls, left spread 8px", "artifact": "trace"}
        look = {"checks": [check], "widthGaps": []}
        self.save(first["resultPath"], look)
        self.command("packet", run, "verify.shell", error="structure")
        look["structure"] = {"task": "Check the balance", "alternative": "History omits pending transfers", "decision": " "}
        self.save(first["resultPath"], look)
        self.command("packet", run, "verify.shell", error="structure.decision")
        look["structure"]["decision"] = "Keep the balance above history to expose pending transfers"
        self.save(first["resultPath"], look)
        self.command("packet", run, "verify.shell", error="nonempty")
        trace.write_text("controls at 12px and 20px")
        self.command("packet", run, "verify.shell", error="624")
        look["widthGaps"].append({"width": 624, "reason": "viewport unavailable"})
        self.save(first["resultPath"], look)
        final = json.loads(self.command("packet", run, "verify.shell"))
        self.assertIn("private diagnosis", final["prompt"])
        for withheld in ("prior verdict", "private fix"):
            self.assertNotIn(withheld, final["prompt"])
        self.save(final["resultPath"], {"items": [{"id": "A", "status": "unverifiable",
                  "detail": "missing 624px", "checks": []}], "newFindings": []})
        self.command("check", run, "verify.shell")
        trace.unlink()
        self.command("finish", run, error="incomplete")

    def test_review_coverage_and_evidence_readback(self):
        run = self.prepare("review")
        plan = json.loads((run / "plan.json").read_text())
        self.assertEqual([s["key"] for s in plan], ["review.shell", "review.sessions", "coverage"])
        self.command("packet", run, "coverage", error="waiting")
        for s in plan[:2]:
            key = s["key"]
            packet = json.loads(self.command("packet", run, key))
            self.assertEqual(packet["agentType"], "ui_audit_reviewer")
            self.assertNotIn("make check", packet["prompt"])
            structure = dict.fromkeys(("task", "alternative", "decision"), "Expired session unavailable")
            self.save(packet["resultPath"], {"structure": structure, "findings": [], "pagesOpened": []})
            self.command("check", run, key, error="notCovered")
            self.save(packet["resultPath"], {"structure": structure, "findings": [], "pagesOpened": [], "notCovered": ["expired state"]})
            self.command("check", run, key)
        packet = json.loads(self.command("packet", run, "coverage"))
        self.assertIn("review.sessions:gap:1", packet["prompt"])
        visit = {"path": "/expired", "state": "expired", "widthGaps": [],
                 "checks": [{"width": 375, "observation": "expired notice is visible", "artifact": "trace"}]}
        self.save(packet["resultPath"], {"pagesOpened": [visit], "notCovered": [], "findings": [],
                  "coverageBasis": "matched route and controls", "gapResolutions": [
                      {"id": s["key"] + ":gap:1", "visit": "coverage:visit:1", "detail": "expired notice"}
                      for s in plan[:2]]})
        self.command("check", run, "coverage", error="evidence")
        trace = run / "evidence/coverage/trace"
        trace.write_text("observed expired notice")
        self.command("check", run, "coverage")
        self.command("check", run, "coverage")
        self.command("finish", run)
        trace.unlink()
        self.command("finish", run, error="incomplete")

    def test_failed_writer_stops_writes_and_verifier_gets_original_problems(self):
        run = self.prepare("fix")
        (self.repo / "problems.json").unlink()
        packet = json.loads(self.command("packet", run, "fix.shell.main"))
        self.assertIn('0.100000000000000005', packet["prompt"])
        self.assertNotIn('"id": "P"', packet["prompt"])
        self.command("packet", run, "fix.shell.polish", error="waiting")
        self.save(packet["resultPath"], {"Gates": [{"COMMAND": "make check", "PASSED": False,
                                                   "DETAIL": "private failure 42"}]})
        self.command("check", run, "fix.shell.main", error="failure 42")
        self.save(packet["resultPath"], {})
        self.command("check", run, "fix.shell.main", error="failure 42")
        self.command("packet", run, "fix.shell.polish", error="writes stopped")
        packet = self.final_packet(run)
        self.assertIn('"id": "P"', packet["prompt"])
        self.assertIn('0.100000000000000005', packet["prompt"])
        self.assertNotIn("private failure", packet["prompt"])
        self.assertNotIn("make check", packet["prompt"])
        self.command("check", run, "verify.shell", "browser unavailable", error="browser unavailable")
        self.command("finish", run, error="incomplete")
        report = json.loads((run / "report.json").read_text())
        self.assertEqual(report["counts"]["unverifiable"], 2)
        self.assertIn("skipped", report["steps"][1]["error"])

    def test_plan_only_and_missing_result(self):
        self.command("review", "-profile", "profile.json", error="role agents")
        plan = json.loads(self.command("review", "-profile", "none/../profile.json", "-plan=true", "-out", "run"))
        self.assertEqual(plan[-1]["agentType"], "ui_audit_coverage")
        self.assertFalse((self.repo / "run").exists())
        run = self.prepare("verify")
        self.command("finish", run, error="incomplete")
        packet = self.final_packet(run)
        self.save(packet["resultPath"], {"items": [{"id": i, "status": "unverifiable",
                  "detail": "browser offline", "checks": []} for i in ("M", "P")], "newFindings": []})
        checked = run / "verify.shell.json"
        checked.symlink_to(run / "missing")
        self.command("check", run, "verify.shell", error="File exists")
        checked.unlink()
        self.command("check", run, "verify.shell")
        saved = json.loads(checked.read_text())
        self.save(checked, {**saved, "error": False})
        self.command("finish", run, error="incomplete")
        self.assertIn("invalid checked step error", json.loads((run / "report.json").read_text())["steps"][0]["error"])


class RoundTests(unittest.TestCase):
    setUp = RunTests.setUp
    save = RunTests.save
    command = RunTests.command
    prepare = RunTests.prepare
    final_packet = RunTests.final_packet

    def test_status_and_next_round_from_a_verification(self):
        run = self.prepare("verify")
        self.assertEqual(self.command("status", run), "verify.shell\tnot started")
        packet = self.final_packet(run)
        (run / "evidence/verify.shell/trace").write_text("sum still wrong")
        check = {"width": 375, "observation": "sum still wrong", "artifact": "trace"}
        finding = {"id": "verify.shell-1", "severity": "misleads", "path": "/shell", "state": "open",
                   "problem": "total hidden", "expected": "total visible", "steps": ["open"], "checks": [check],
                   "source": "unknown", "fix": "unknown", "shared": False,
                   "origin": "introduced", "originBasis": "earlier round's trace at 375"}
        self.save(packet["resultPath"], {"items": [
            {"id": "M", "status": "still-open", "detail": "sum still wrong", "checks": [check]},
            {"id": "P", "status": "passed", "detail": "aligned", "checks": [check]}], "newFindings": [finding]})
        self.assertEqual(self.command("status", run), "verify.shell\tresult saved, not checked")
        self.command("check", run, "verify.shell")
        self.assertEqual(self.command("status", run), "verify.shell\tchecked")

        summary = json.loads(self.command("next", run, "-out", "round2.json"))
        self.assertEqual((summary["problems"], summary["stillOpen"], summary["introduced"]), (2, 1, 1))
        self.assertEqual(summary["undecided"], ["verify.shell-1"])
        rows = json.loads((self.repo / "round2.json").read_text())
        self.assertEqual(rows[0]["previous"]["status"], "still-open")
        self.assertIn("0.100000000000000005", (self.repo / "round2.json").read_text())
        self.command("next", run, "-out", "round2.json", error="File exists")

        self.save("decisions.json", {"decide": {"verify.shell-1": {"decision": "show the total", "severity": "costs-effort"}},
                                     "drop": ["M"], "add": [{"id": "H", "group": "sessions", "severity": "polish",
                                                             "problem": "found by hand", "decision": "fix it"}]})
        summary = json.loads(self.command("next", run, "-out", "round3.json", "-decisions", "decisions.json"))
        self.assertEqual((summary["problems"], summary["undecided"]), (2, []))
        self.save("bad.json", {"decide": {"nope": "x"}})
        self.command("next", run, "-out", "round4.json", "-decisions", "bad.json", error="not in this list")
        # The next list is accepted as a fix round's input.
        self.command("prepare", "fix", "-profile", "profile.json", "-problems", "round3.json", "-out", "run3")
