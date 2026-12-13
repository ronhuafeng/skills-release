"""Tests for the project input, step ordering, coverage and final counts."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from workflow import (
    build_plan,
    check_coverage_handoff,
    coverage_handoff,
    parse_issues,
    selected_groups,
    step_key,
    summarize,
    validate_profile,
    writable_dirs,
)


def group(key):
    return {"key": key, "entries": ["/" + key], "states": ["default"], "operations": "view"}


class InputAndPlanTests(unittest.TestCase):
    def test_profile_type_checks_and_write_roots(self):
        profile = {"browser": "preview", "widths": [375], "groups": [group("orders")]}
        for change in (
            {"widths": [True]},
            {"widths": [375, 375]},
            {"rules": "no submit"},
            {"readPaths": ["pages", "pages"]},
            {"gates": [], "write": ["src"]},
            {"capture": {"peers": {"actions": ""}}},
            {"capture": {"peers": []}},
            {"network": {"enabled": "true"}},
            {"network": {"domains": {"example/a": "deny"}}},
            {"groups": [group("orders"), group("orders")]},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate_profile(dict(profile, **change))
        capture = {"peers": {"rowActions": ".orders button"}}
        self.assertEqual(validate_profile(dict(profile, capture=capture))["capture"], capture)
        network = {"enabled": False, "allow_local_binding": True, "domains": {"example.test": "deny"}}
        self.assertEqual(validate_profile(dict(profile, network=network))["network"], network)
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp).resolve() / "repo"
            ui = repo / "shared"
            ui.mkdir(parents=True)
            (repo / "ui").symlink_to(ui)
            (repo / "outside").symlink_to(repo.parent)
            self.assertEqual(writable_dirs(repo, ["ui"]), [str(ui)])
            for paths in ([], [str(ui)], ["../repo"], ["outside"]):
                with self.subTest(paths=paths), self.assertRaises(ValueError):
                    writable_dirs(repo, paths)

    def test_group_and_issue_order_survives_fix_verification(self):
        profile = {"groups": [group("shell"), group("unused"), group("orders")]}
        groups = selected_groups(profile["groups"], "orders,shell")
        self.assertEqual([g["key"] for g in groups], ["shell", "orders"])
        for selector in ("unknown", "orders,orders", "orders,"):
            with self.subTest(selector=selector), self.assertRaises(ValueError):
                selected_groups(profile["groups"], selector)
        issues = [
            {
                "ID": "p",
                "Group": "shell",
                "severity": "polish",
                "problem": "clipped",
                "decision": "wrap",
                "reproduction": {"role": "admin"},
            },
            {
                "id": "m",
                "group": "shell",
                "severity": "blocks-task",
                "problem": "blank",
                "decision": "show",
            },
            {
                "id": "o",
                "group": "orders",
                "severity": "misleads",
                "problem": "wrong",
                "decision": "fix",
            },
        ]
        self.assertEqual(parse_issues(issues, profile, True), issues)
        self.assertIn("ID", issues[0])
        self.assertEqual(
            [step_key(s) for s in build_plan("review", groups, [])],
            ["review.shell", "review.orders", "coverage"],
        )
        steps = build_plan("fix", groups, issues)
        self.assertEqual(
            [step_key(s) for s in steps],
            ["fix.shell.main", "fix.shell.polish", "fix.orders.main", "verify.shell", "verify.orders"],
        )
        self.assertEqual(steps[-2]["ids"], ["p", "m"])
        self.assertEqual(build_plan("verify", groups, issues), steps[-2:])
        for rows in (
            None,
            [issues[0], issues[0]],
            [dict(issues[1], group="missing")],
            [dict(issues[1], severity="typo")],
            [dict(issues[1], widths=[0])],
        ):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                parse_issues(rows, profile, True)


class CoverageTests(unittest.TestCase):
    def setUp(self):
        def review(key, width, gaps, markers):
            check = {"width": width, "observation": "customer selected", "artifact": "state.png"}
            page = {"path": "/customer", "state": "selected", "checks": [check], "widthGaps": gaps}
            return {
                "role": "review",
                "group": key,
                "evidenceDir": "evidence/review." + key,
                "result": {"pagesOpened": [page], "notCovered": markers},
            }

        desktop = review(
            "detail", 1440, [{"width": 375, "reason": "preview unavailable"}], ["member missing"]
        )
        mobile = review("mobile", 375, [], [])
        failed = review("failed", 375, [], [])
        self.reviews = [desktop, mobile, dict(failed, error="evidence failed")]
        self.state = {
            "id": "review.detail:gap:1",
            "visit": "coverage:visit:1",
            "detail": "opened member",
        }
        self.width = {
            "id": "review.detail:visit:1:width:375",
            "visit": "review.mobile:visit:1",
            "detail": "matched",
        }
        self.coverage = {"role": "coverage", "result": {"pagesOpened": mobile["result"]["pagesOpened"]}}

    def check(self, rows, require_resolved=True):
        self.coverage["result"]["gapResolutions"] = rows
        check_coverage_handoff(self.reviews, self.coverage, require_resolved)

    def test_handoff_preserves_evidence_ownership(self):
        groups = coverage_handoff("/archive", self.reviews)
        self.assertEqual([g["id"] for g in groups[0]["gaps"]], [self.state["id"], self.width["id"]])
        self.assertEqual(
            groups[1]["visits"][0]["checks"][0]["artifact"], "/archive/evidence/review.mobile/state.png"
        )
        self.assertEqual(groups[2]["unavailable"], "evidence failed")
        self.assertEqual(groups[2]["visits"], [])
        self.assertEqual(
            self.reviews[1]["result"]["pagesOpened"][0]["checks"][0]["artifact"], "state.png"
        )

    def test_reconcile_prior_gaps_with_verified_visits_and_widths(self):
        state, width = self.state, self.width
        self.check([state, width])
        unresolved = dict(width, visit="", detail="offline")
        self.check([state, unresolved], require_resolved=False)
        for rows, error in (
            ([width], "missing disposition"),
            ([state, state, width], "duplicate"),
            ([state, unresolved], "offline"),
            ([state, dict(width, visit="review.detail:visit:1")], "without evidence at 375 px"),
            ([state, dict(width, visit="review.failed:visit:1")], "unknown or unobserved"),
            ([state, dict(width, visit="coverage:visit:2")], "unknown or unobserved"),
            ([state, width, dict(width, id="unknown")], "unknown coverage gap"),
            ([state, dict(width, detail="  ")], "lacks an observed outcome"),
            (None, "must be an array"),
        ):
            with self.subTest(rows=rows), self.assertRaisesRegex(ValueError, error):
                self.check(rows)
        check_coverage_handoff([], {"result": {"pagesOpened": [], "gapResolutions": []}})

    def test_final_report_distinguishes_gaps_failures_and_open_issues(self):
        steps = [
            {"role": "fix", "ids": ["a"], "result": {"items": [{"status": "not-fixed"}]}},
            {
                "role": "verify",
                "ids": ["a"],
                "result": {"items": [{"status": "still-open"}], "newFindings": [{"id": "a"}]},
            },
            {"role": "verify", "ids": ["b", "c"], "error": "missing evidence"},
        ]
        report = {"status": "complete", "steps": steps}
        summarize(report)
        self.assertEqual(
            report["counts"],
            {"findings": 1, "passed": 0, "stillOpen": 1, "unverifiable": 2, "notFixed": 1},
        )
        self.assertEqual(report["status"], "incomplete")
        self.assertIn("original problem list", report["errors"][0])
        report = {
            "status": "complete",
            "steps": [
                {
                    "role": "coverage",
                    "result": {
                        "pagesOpened": [{"widthGaps": [{"width": 375, "reason": "unavailable"}]}],
                        "notCovered": [],
                    },
                }
            ],
        }
        summarize(report)
        self.assertEqual(report["status"], "incomplete")


if __name__ == "__main__":
    unittest.main()
