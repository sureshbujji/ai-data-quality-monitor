"""Tests for scoring.py."""

import unittest

from dataquality.scoring import compute_score, score_run, score_trend
from dataquality.types import CheckResult, Run


def _result(passed, severity="warning"):
    return CheckResult(passed=passed, severity=severity)


class TestComputeScore(unittest.TestCase):
    def test_all_pass_is_100(self):
        score, breakdown = compute_score([_result(True), _result(True)])
        self.assertEqual(score, 100.0)
        self.assertEqual(breakdown["passed"], 2)
        self.assertEqual(breakdown["failed"], 0)

    def test_empty_results_is_100(self):
        score, _ = compute_score([])
        self.assertEqual(score, 100.0)

    def test_critical_costs_25(self):
        score, _ = compute_score([_result(False, "critical")])
        self.assertEqual(score, 75.0)

    def test_warning_costs_10(self):
        score, _ = compute_score([_result(False, "warning")])
        self.assertEqual(score, 90.0)

    def test_info_costs_3(self):
        score, _ = compute_score([_result(False, "info")])
        self.assertEqual(score, 97.0)

    def test_mixed_deductions(self):
        results = [_result(False, "critical"), _result(False, "warning"),
                   _result(False, "info"), _result(True)]
        score, breakdown = compute_score(results)
        self.assertEqual(score, 62.0)
        self.assertEqual(breakdown["by_severity"],
                         {"critical": 1, "warning": 1, "info": 1})

    def test_floor_at_zero(self):
        results = [_result(False, "critical")] * 10
        score, _ = compute_score(results)
        self.assertEqual(score, 0.0)

    def test_custom_penalties(self):
        score, _ = compute_score([_result(False, "critical")],
                                 penalties={"critical": 5.0})
        self.assertEqual(score, 95.0)


class TestScoreRunAndTrend(unittest.TestCase):
    def test_score_run(self):
        run = Run(dataset="orders",
                  results=[_result(False, "critical"), _result(True)])
        quality = score_run(run)
        self.assertEqual(quality.dataset, "orders")
        self.assertEqual(quality.score, 75.0)
        self.assertEqual(quality.run_id, run.id)

    def test_score_trend_orders_chronologically(self):
        runs = [Run(dataset="orders", started_at=300.0, score=90.0),
                Run(dataset="orders", started_at=100.0, score=100.0),
                Run(dataset="orders", started_at=200.0, score=80.0)]
        trend = score_trend(runs)
        self.assertEqual([t["score"] for t in trend], [100.0, 80.0, 90.0])

    def test_score_trend_empty(self):
        self.assertEqual(score_trend([]), [])


if __name__ == "__main__":
    unittest.main()
