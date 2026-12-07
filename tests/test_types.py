"""Tests for types.py."""

import unittest

from dataquality.types import (Alert, AlertRule, CheckResult, ColumnProfile,
                              Dataset, DatasetProfile, Incident,
                              QualityScore, Rule, Run)


class TestDataset(unittest.TestCase):
    def test_round_trip(self):
        ds = Dataset(name="orders", owner="data-platform",
                     source_kind="csv", source_ref="/tmp/o.csv",
                     columns=["a", "b"])
        self.assertEqual(Dataset.from_dict(ds.to_dict()).name, "orders")
        self.assertEqual(Dataset.from_dict(ds.to_dict()).columns, ["a", "b"])

    def test_from_dict_ignores_unknown_keys(self):
        ds = Dataset.from_dict({"name": "x", "surprise": 1})
        self.assertEqual(ds.name, "x")


class TestRule(unittest.TestCase):
    def test_valid_rule(self):
        rule = Rule(dataset="orders", rule_type="uniqueness",
                    column="order_id", severity="critical")
        self.assertEqual(rule.severity, "critical")
        self.assertTrue(rule.enabled)

    def test_unknown_rule_type_rejected(self):
        with self.assertRaises(ValueError):
            Rule(dataset="orders", rule_type="telepathy")

    def test_unknown_severity_rejected(self):
        with self.assertRaises(ValueError):
            Rule(dataset="orders", rule_type="volume", severity="dire")

    def test_round_trip(self):
        rule = Rule(dataset="orders", rule_type="freshness",
                    column="order_ts", threshold=3600.0,
                    params={"max_age_seconds": 3600})
        back = Rule.from_dict(rule.to_dict())
        self.assertEqual(back.threshold, 3600.0)
        self.assertEqual(back.params["max_age_seconds"], 3600)


class TestColumnProfile(unittest.TestCase):
    def test_round_trip(self):
        col = ColumnProfile(column="qty", dtype="numeric", row_count=10,
                            null_count=1, null_rate=0.1, distinct_count=5,
                            min_value=1, max_value=9, mean=4.5, std=2.1)
        back = ColumnProfile.from_dict(col.to_dict())
        self.assertEqual(back.mean, 4.5)
        self.assertEqual(back.distinct_count, 5)


class TestDatasetProfile(unittest.TestCase):
    def test_round_trip_nested(self):
        col = ColumnProfile(column="a", dtype="string", row_count=2,
                            null_count=0, null_rate=0.0, distinct_count=2)
        profile = DatasetProfile(dataset="orders", row_count=2,
                                 duplicate_row_rate=0.0,
                                 columns={"a": col})
        back = DatasetProfile.from_dict(profile.to_dict())
        self.assertIsInstance(back.columns["a"], ColumnProfile)
        self.assertEqual(back.columns["a"].dtype, "string")


class TestRun(unittest.TestCase):
    def test_failures_and_critical_failures(self):
        run = Run(dataset="orders", results=[
            CheckResult(passed=True),
            CheckResult(passed=False, severity="warning"),
            CheckResult(passed=False, severity="critical"),
        ])
        self.assertEqual(len(run.failures), 2)
        self.assertEqual(len(run.critical_failures), 1)

    def test_round_trip_nested(self):
        run = Run(dataset="orders", score=75.0, status="fail",
                  results=[CheckResult(passed=False, severity="critical")])
        back = Run.from_dict(run.to_dict())
        self.assertEqual(back.score, 75.0)
        self.assertEqual(len(back.critical_failures), 1)


class TestIncident(unittest.TestCase):
    def test_defaults(self):
        incident = Incident(dataset="orders", rule_id="r1")
        self.assertEqual(incident.status, "open")
        self.assertIsNone(incident.resolution_note)

    def test_round_trip(self):
        incident = Incident(dataset="orders", rule_id="r1",
                            status="resolved",
                            resolution_note="fixed it")
        back = Incident.from_dict(incident.to_dict())
        self.assertEqual(back.resolution_note, "fixed it")


class TestAlertRule(unittest.TestCase):
    def test_unknown_channel_rejected(self):
        with self.assertRaises(ValueError):
            AlertRule(dataset="orders", channel="smoke_signal")

    def test_round_trip(self):
        rule = AlertRule(dataset="orders", metric="score_below",
                         channel="digest", threshold=80.0)
        self.assertEqual(AlertRule.from_dict(rule.to_dict()).threshold, 80.0)


class TestAlertAndScore(unittest.TestCase):
    def test_alert_round_trip(self):
        alert = Alert(dataset="orders", channel="immediate",
                      message="critical failure")
        self.assertEqual(Alert.from_dict(alert.to_dict()).message,
                         "critical failure")

    def test_quality_score_round_trip(self):
        score = QualityScore(dataset="orders", score=88.5,
                             breakdown={"passed": 3, "failed": 1},
                             trend=[{"run_id": "x", "score": 90.0}])
        back = QualityScore.from_dict(score.to_dict())
        self.assertEqual(back.score, 88.5)
        self.assertEqual(back.trend[0]["score"], 90.0)


if __name__ == "__main__":
    unittest.main()
