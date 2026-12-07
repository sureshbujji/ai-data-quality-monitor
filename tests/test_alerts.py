"""Tests for alerts.py."""

import tempfile
import unittest

from dataquality.alerts import (AlertManager, default_alert_rules)
from dataquality.config import Config
from dataquality.errors import ValidationError
from dataquality.store import DataQualityStore
from dataquality.types import AlertRule, CheckResult, Run


def _run(dataset="orders", score=100.0, critical=0, anomalies=0):
    results = [CheckResult(passed=False, severity="critical")
               for _ in range(critical)]
    return Run(dataset=dataset, score=score, results=results,
               anomalies=[{"metric": "row_count"}] * anomalies)


class TestDefaultAlertRules(unittest.TestCase):
    def test_two_defaults(self):
        rules = default_alert_rules("orders")
        self.assertEqual(len(rules), 2)
        metrics = {r.metric for r in rules}
        self.assertEqual(metrics, {"critical_failures", "score_below"})
        channels = {r.channel for r in rules}
        self.assertEqual(channels, {"immediate", "digest"})


class TestAlertManager(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.store = DataQualityStore(Config(data_dir=self.tmpdir.name))
        self.manager = AlertManager(self.store)

    def tearDown(self):
        self.tmpdir.cleanup()

    def _add(self, **kwargs):
        rule = AlertRule(dataset="orders", **kwargs)
        return self.manager.add_rule(rule)

    def test_rejects_unknown_metric(self):
        with self.assertRaises(ValidationError):
            self.manager.add_rule(AlertRule(dataset="orders",
                                            metric="vibes"))

    def test_immediate_fires_on_critical_failure(self):
        self._add(metric="critical_failures", channel="immediate",
                  threshold=0.0, cooldown_seconds=3600.0)
        fired = self.manager.evaluate(_run(critical=1), now=1000.0)
        self.assertEqual(len(fired), 1)
        self.assertEqual(fired[0].channel, "immediate")
        self.assertEqual(fired[0].dataset, "orders")

    def test_no_fire_when_no_critical_failure(self):
        self._add(metric="critical_failures", channel="immediate",
                  threshold=0.0)
        self.assertEqual(self.manager.evaluate(_run(critical=0)), [])

    def test_cooldown_blocks_refire(self):
        self._add(metric="critical_failures", channel="immediate",
                  threshold=0.0, cooldown_seconds=3600.0)
        self.assertEqual(len(self.manager.evaluate(_run(critical=1),
                                                   now=1000.0)), 1)
        self.assertEqual(self.manager.evaluate(_run(critical=1),
                                               now=2000.0), [])
        # After the cooldown elapses it fires again.
        self.assertEqual(len(self.manager.evaluate(_run(critical=1),
                                                   now=5000.0)), 1)

    def test_score_below_fires_on_low_score(self):
        self._add(metric="score_below", channel="digest", threshold=80.0)
        self.assertEqual(len(self.manager.evaluate(_run(score=75.0))), 1)
        self.assertEqual(self.manager.evaluate(_run(score=90.0)), [])

    def test_anomaly_metric_fires(self):
        self._add(metric="anomaly", channel="immediate", threshold=0.0)
        self.assertEqual(len(self.manager.evaluate(_run(anomalies=1))), 1)
        self.assertEqual(self.manager.evaluate(_run(anomalies=0)), [])

    def test_disabled_rule_never_fires(self):
        rule = self._add(metric="critical_failures", channel="immediate",
                         threshold=0.0)
        rule.enabled = False
        self.store.state["alert_rules"] = [rule.to_dict()]
        self.store.save()
        self.assertEqual(self.manager.evaluate(_run(critical=1)), [])

    def test_rules_scoped_to_dataset(self):
        self._add(metric="critical_failures", channel="immediate",
                  threshold=0.0)
        self.assertEqual(
            self.manager.evaluate(_run(dataset="payments", critical=5)),
            [])

    def test_digest_lists_digest_alerts_only(self):
        self._add(metric="critical_failures", channel="immediate",
                  threshold=0.0, cooldown_seconds=0.0)
        self._add(metric="score_below", channel="digest", threshold=80.0,
                  cooldown_seconds=0.0)
        self.manager.evaluate(_run(score=50.0, critical=1), now=1000.0)
        self.assertEqual(len(self.manager.digest()), 1)
        self.assertEqual(self.manager.digest()[0].channel, "digest")
        self.assertEqual(len(self.manager.list_alerts()), 2)

    def test_list_alerts_filters(self):
        self._add(metric="critical_failures", channel="immediate",
                  threshold=0.0)
        self.manager.evaluate(_run(critical=1), now=1000.0)
        self.assertEqual(len(self.manager.list_alerts(dataset="orders")),
                         1)
        self.assertEqual(len(self.manager.list_alerts(dataset="other")),
                         0)

    def test_firing_recorded_in_audit(self):
        self._add(metric="critical_failures", channel="immediate",
                  threshold=0.0)
        self.manager.evaluate(_run(critical=1), now=1000.0)
        actions = [e["action"] for e in self.store.read_audit()]
        self.assertIn("alert.fired", actions)


if __name__ == "__main__":
    unittest.main()
