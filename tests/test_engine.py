"""Tests for engine.py."""

import tempfile
import unittest

from dataquality.config import Config
from dataquality.engine import (current_metrics, latest_score,
                                profile_dataset, run_scan)
from dataquality.errors import NotFoundError
from dataquality.sources import FAKE_NOW, FakeSourceProvider
from dataquality.store import DataQualityStore
from dataquality.types import Dataset, Rule

NOW = FAKE_NOW


def _setup(tmpdir, rules=None):
    config = Config(data_dir=tmpdir)
    store = DataQualityStore(config)
    provider = FakeSourceProvider(now=NOW)
    for name in ("orders", "customers", "payments", "inventory"):
        store.register_dataset(Dataset(name=name, source_kind="fake",
                                       source_ref=name), actor="test")
    for rule in (rules or []):
        store.add_rule(rule, actor="test")
    return store, provider


class TestRunScan(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_clean_scan_passes_with_100(self):
        store, provider = _setup(self.tmpdir.name, rules=[
            Rule(dataset="orders", rule_type="uniqueness",
                 column="order_id", severity="critical", threshold=0.0),
            Rule(dataset="orders", rule_type="freshness",
                 column="order_ts", severity="critical",
                 threshold=7 * 86400.0),
        ])
        run = run_scan(store, provider, "orders", now=NOW, actor="test")
        self.assertEqual(run.status, "pass")
        self.assertEqual(run.score, 100.0)
        self.assertEqual(run.row_count, 120)
        self.assertEqual(len(run.results), 2)
        self.assertEqual(len(store.list_runs(dataset="orders")), 1)

    def test_critical_failure_opens_incident(self):
        store, provider = _setup(self.tmpdir.name, rules=[
            Rule(dataset="inventory", rule_type="freshness",
                 column="updated_ts", severity="critical",
                 threshold=86400.0),
        ])
        provider.set_dataset("inventory", provider.stale_inventory())
        run = run_scan(store, provider, "inventory", now=NOW, actor="test")
        self.assertEqual(run.status, "fail")
        self.assertEqual(run.score, 75.0)
        incidents = store.list_incidents(status="open")
        self.assertEqual(len(incidents), 1)
        self.assertEqual(incidents[0].dataset, "inventory")

    def test_warning_failure_sets_warning_status(self):
        store, provider = _setup(self.tmpdir.name, rules=[
            Rule(dataset="orders", rule_type="volume", severity="warning",
                 params={"expected_min": 500, "expected_max": 600}),
        ])
        run = run_scan(store, provider, "orders", now=NOW, actor="test")
        self.assertEqual(run.status, "warning")
        self.assertEqual(run.score, 90.0)
        self.assertEqual(store.list_incidents(), [])

    def test_referential_rule_uses_parent_dataset(self):
        store, provider = _setup(self.tmpdir.name, rules=[
            Rule(dataset="orders", rule_type="referential_integrity",
                 column="customer_id", severity="warning", threshold=1.0,
                 params={"parent_dataset": "customers",
                         "parent_column": "customer_id"}),
        ])
        run = run_scan(store, provider, "orders", now=NOW, actor="test")
        self.assertTrue(run.results[0].passed)

    def test_unregistered_dataset_raises(self):
        store, provider = _setup(self.tmpdir.name)
        with self.assertRaises(NotFoundError):
            run_scan(store, provider, "nope", now=NOW)

    def test_second_scan_does_not_duplicate_incident(self):
        store, provider = _setup(self.tmpdir.name, rules=[
            Rule(dataset="inventory", rule_type="freshness",
                 column="updated_ts", severity="critical",
                 threshold=86400.0),
        ])
        provider.set_dataset("inventory", provider.stale_inventory())
        run_scan(store, provider, "inventory", now=NOW, actor="test")
        run_scan(store, provider, "inventory", now=NOW, actor="test")
        self.assertEqual(len(store.list_incidents()), 1)

    def test_metric_history_grows_across_scans(self):
        store, provider = _setup(self.tmpdir.name)
        run_scan(store, provider, "orders", now=NOW, actor="test")
        run_scan(store, provider, "orders", now=NOW, actor="test")
        history = store.get_metric_history("orders", "row_count")
        self.assertEqual(history, [120.0, 120.0])

    def test_anomaly_fires_after_baseline(self):
        store, provider = _setup(self.tmpdir.name)
        for _ in range(8):
            run_scan(store, provider, "orders", now=NOW, actor="test")
        provider.set_dataset("orders", provider.shrunken_orders(12))
        run = run_scan(store, provider, "orders", now=NOW, actor="test")
        self.assertTrue(any(a.metric == "row_count"
                            for a in run.anomalies))

    def test_alerts_fire_on_critical_scan(self):
        from dataquality.alerts import default_alert_rules
        store, provider = _setup(self.tmpdir.name, rules=[
            Rule(dataset="inventory", rule_type="freshness",
                 column="updated_ts", severity="critical",
                 threshold=86400.0),
        ])
        for rule in default_alert_rules("inventory"):
            store.add_alert_rule(rule)
        provider.set_dataset("inventory", provider.stale_inventory())
        run_scan(store, provider, "inventory", now=NOW, actor="test")
        alerts = store.list_alerts(dataset="inventory")
        self.assertGreaterEqual(len(alerts), 1)
        self.assertEqual(alerts[0].channel, "immediate")


class TestLatestScoreAndProfile(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_latest_score_none_without_runs(self):
        store, provider = _setup(self.tmpdir.name)
        self.assertIsNone(latest_score(store, "orders"))

    def test_latest_score_with_trend(self):
        store, provider = _setup(self.tmpdir.name)
        run_scan(store, provider, "orders", now=NOW, actor="test")
        run_scan(store, provider, "orders", now=NOW, actor="test")
        score = latest_score(store, "orders")
        self.assertEqual(score.score, 100.0)
        self.assertEqual(len(score.trend), 2)

    def test_profile_dataset(self):
        store, provider = _setup(self.tmpdir.name)
        profile = profile_dataset(store, provider, "orders", now=NOW)
        self.assertEqual(profile.row_count, 120)
        self.assertIn("order_id", profile.columns)

    def test_current_metrics(self):
        store, provider = _setup(self.tmpdir.name)
        profile = profile_dataset(store, provider, "orders", now=NOW)
        metrics = current_metrics(profile)
        self.assertEqual(metrics["row_count"], 120.0)
        self.assertIn("null_rate:order_id", metrics)


if __name__ == "__main__":
    unittest.main()
