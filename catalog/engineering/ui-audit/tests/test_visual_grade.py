"""Regression checks for the reviewer evaluation, independent of browser availability."""

import unittest

from visual.grade import CONTROLS, DEFECTS, score


class ScoringTests(unittest.TestCase):
    def test_misses_false_alarms_and_partial_localization_have_distinct_denominators(self):
        answers = dict.fromkeys(DEFECTS, "missed") | dict.fromkeys(CONTROLS, "correct")
        answers.update(files="located", delivery="found", team="false-alarm", toolbar="unverified")
        report = score(answers)
        self.assertEqual(report["detection"]["rate"], 2 / 7)
        self.assertEqual(report["localization"]["rate"], 1 / 2)
        self.assertEqual(report["falseAlarms"]["rate"], 1 / 3)
        self.assertEqual(report["unverifiedControls"], ["toolbar"])

    def test_unknown_is_not_a_perfect_score(self):
        answers = dict.fromkeys(DEFECTS, "missed") | dict.fromkeys(CONTROLS, "unverified")
        report = score(answers)
        self.assertIsNone(report["localization"]["rate"])
        self.assertIsNone(report["falseAlarms"]["rate"])
        with self.assertRaises(ValueError):
            score({**answers, "files": "correct"})
        del answers["device"]
        with self.assertRaises(ValueError):
            score(answers)
