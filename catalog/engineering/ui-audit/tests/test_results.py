"""Contracts for role reports, original issues and evidence files."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from results import validate_result


class ResultTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.evidence = self.root / "evidence"
        self.evidence.mkdir()
        (self.evidence / "trace.txt").write_text("Observed persisted account A.")
        self.web = self.root / "web"
        self.web.mkdir()
        self.job = {
            "role": "verify", "repo": str(self.root), "evidenceDir": str(self.evidence),
            "widths": [375, 900], "issues": [{"id": "task-4"}],
            "writePaths": [str(self.web)], "gates": [],
        }
        self.narrow = {"width": 375, "observation": "Account A persisted", "artifact": "trace.txt"}
        self.wide = dict(self.narrow, width=900)
        self.item = {"id": "task-4", "status": "passed", "detail": "Reopened A", "checks": [self.narrow, self.wide]}

    def verify(self, items, error=None):
        self.check({"items": items, "newFindings": []}, error)

    def check(self, result, error=None):
        if error is None:
            validate_result(self.job, result)
        else:
            with self.assertRaisesRegex(ValueError, error):
                validate_result(self.job, result)

    def test_dispositions_require_original_ids_and_evidence(self):
        self.verify([self.item])
        self.verify([], "missing disposition")
        self.verify([self.item, self.item], "repeated issue")
        self.verify([dict(self.item, id="other")], "unexpected")
        self.verify([dict(self.item, checks=[self.narrow, self.narrow])], "repeated observation")
        self.verify([dict(self.item, checks=[self.narrow])], "900")
        self.verify([dict(self.item, status="still-open", checks=[self.narrow])])
        self.verify([dict(self.item, status="still-open", checks=[])], "evidence of failure")
        self.verify([dict(self.item, status="unverifiable", checks=[])])
        self.verify([dict(self.item, status="fixed")], "invalid verify result")

    def test_widths_can_have_distinct_checks_and_include_original_breakpoints(self):
        extra_state = dict(self.narrow, observation="Search submitted, no matches")
        self.verify([dict(self.item, checks=[self.narrow, extra_state, self.wide])])
        self.job["issues"][0]["widths"] = None
        self.verify([self.item])
        self.job["issues"][0]["widths"] = [320]
        self.verify([self.item], "320")
        self.verify([dict(self.item, checks=[self.narrow, self.wide, dict(self.narrow, width=320)])])

    def test_evidence_stays_in_its_job_directory(self):
        outside = self.root / "elsewhere"
        outside.mkdir()
        (outside / "foreign.txt").write_text("another job")
        (self.evidence / "outside").symlink_to(outside)
        (self.evidence / "old").symlink_to("../elsewhere")
        (self.evidence / "absolute").symlink_to(self.evidence / "trace.txt")
        (self.evidence / "empty").touch()
        (self.evidence / "sub").mkdir()
        (self.evidence / "sub" / "current").symlink_to("../trace.txt")
        for artifact in ("../elsewhere/foreign.txt", "outside/foreign.txt", "old/foreign.txt", "absolute",
                         "empty", ".", "missing", "trace.txt/", str(outside / "foreign.txt")):
            with self.subTest(artifact=artifact):
                self.verify([dict(self.item, checks=[dict(self.narrow, artifact=artifact), self.wide])], "evidence")
        self.verify([dict(self.item, checks=[dict(self.narrow, artifact="sub/current"), self.wide])])

    def test_gates_require_each_successful_command(self):
        self.job.update(role="fix", gates=["make lint", "make test"])
        result = {
            "items": [dict(self.item, status="not-fixed", checks=[])],
            "files": [], "sideEffects": [],
            "gates": [{"command": "make test", "passed": True, "detail": "exit 0"}],
        }
        self.check(result, "missing gate")
        result["gates"].append({"command": "make lint", "passed": False, "detail": "exit 2"})
        self.check(result, "exit 2")
        result["gates"][1].update(passed=True, detail="exit 0")
        self.check(result)
        result["gates"].append(result["gates"][0])
        self.check(result, "repeated gate")

    def test_changed_files_use_resolved_scope_and_allow_deleted_files(self):
        self.job["role"] = "fix"
        other = self.root / "private" / "sub"
        other.mkdir(parents=True)
        for directory in (self.web, other):
            (directory / "login.ts").write_text("observed")
        (self.root / "ui").symlink_to(self.web)
        (self.web / "external").symlink_to(other)
        (self.web / "dangling").symlink_to(other / "missing")
        result = {"items": [dict(self.item, status="fixed")], "files": [], "sideEffects": [], "gates": []}
        for name in ("ui/login.ts", "web/login.ts", "ui/removed/tree/login.ts"):
            with self.subTest(name=name):
                self.check(dict(result, files=[name]))
        for name in ("website/theme.css", "web/login.ts/", "web/login.ts/.",
                     "ui/external/login.ts", "ui/external/deleted/file.ts",
                     "ui/dangling", "ui/dangling/file", "ui/external/../sub/login.ts"):
            with self.subTest(name=name):
                self.check(dict(result, files=[name]), "outside")

    def test_coverage_needs_observed_pages_or_explained_gaps(self):
        self.job["role"] = "review"
        result = {"pagesOpened": [], "notCovered": [], "findings": []}
        self.check(result, "structure")
        result["structure"] = dict.fromkeys(("task", "alternative", "decision"), "Preview role unavailable")
        self.check(result, "neither observed pages")
        result["notCovered"] = ["Preview role unavailable"]
        self.check(result)
        self.job["role"] = "coverage"
        coverage = dict(result, gapResolutions=[], coverageBasis=" ")
        del coverage["structure"]
        self.check(coverage, "coverage comparison")
        self.check(dict(coverage, coverageBasis="Compared template role branch against account visits"))
        self.job["role"] = "review"
        page = {"path": "/accounts", "state": "Account A", "checks": [self.narrow], "widthGaps": []}
        result["pagesOpened"].append(page)
        result["structure"] = {"task": "Switch accounts", "alternative": "Removing the picker hides B", "decision": "Keep it"}
        self.check(dict(result, structure=dict(result["structure"], alternative="  ")), "structure.alternative")
        self.check(result, "900")
        page["widthGaps"].append({"width": 900, "reason": "Viewport unavailable"})
        self.check(result)
        page["widthGaps"].append({"width": 375, "reason": "Already checked"})
        self.check(result, "repeated width")

    def test_schema_rejects_wrong_types_and_extra_or_missing_fields(self):
        self.job["role"] = "review"
        valid = {"pagesOpened": [], "notCovered": ["preview offline"], "findings": []}
        valid["structure"] = dict.fromkeys(("task", "alternative", "decision"), "preview offline")
        for result in ({"pagesOpened": [], "findings": []}, dict(valid, approved=True), dict(valid, pagesOpened=None)):
            with self.subTest(result=result):
                self.check(result, "invalid review result")

    def test_independent_findings_keep_original_widths_and_distinct_ids(self):
        self.job["issues"][0]["widths"] = [320]
        finding = {
            "id": "new", "severity": "misleads", "path": "/", "state": "Account A",
            "problem": "Blank name", "expected": "Show name", "steps": ["Open account"],
            "checks": [dict(self.narrow, width=320)], "source": "account.js", "fix": "unknown", "shared": False,
            "origin": "unknown", "originBasis": "",
        }
        result = {"items": [dict(self.item, status="still-open")], "newFindings": [finding]}
        self.check(result)
        self.check(dict(result, newFindings=[dict(finding, id="task-4")]), "already in use")
        self.check(dict(result, newFindings=[finding, finding]), "already in use")
        self.check(dict(result, newFindings=[dict(finding, severity="other")]), "invalid verify result")
        self.check(dict(result, newFindings=[dict(finding, steps=[])]), "lacks context")
        self.check(dict(result, newFindings=[dict(finding, checks=[dict(self.narrow, width=123)])]), "unexpected width")
        # Introduced or preexisting rests on before-fix evidence; old polish is left out so rounds converge.
        self.check(dict(result, newFindings=[dict(finding, origin="introduced")]), "before-fix evidence")
        self.check(dict(result, newFindings=[dict(finding, origin="introduced", originBasis="before/320.png")]))
        self.check(dict(result, newFindings=[dict(finding, origin="preexisting", originBasis="before/320.png",
                                                  severity="polish")]), "leave preexisting polish out")
