"""Tests for store.py."""

import json
import os
import tempfile
import unittest

from dataquality.config import Config
from dataquality.errors import NotFoundError
from dataquality.store import DataQualityStore
from dataquality.types import (Alert, AlertRule, Dataset, Incident, Rule,
                              Run)


def _store(tmpdir):
    return DataQualityStore(Config(data_dir=tmpdir))


class TestStorePersistence(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_starts_empty(self):
        store = _store(self.tmpdir.name)
        self.assertEqual(store.list_datasets(), [])
        self.assertEqual(store.list_rules(), [])
        self.assertEqual(store.stats()["datasets"], 0)

    def test_save_is_atomic_json(self):
        store = _store(self.tmpdir.name)
        store.register_dataset(Dataset(name="orders"))
        path = os.path.join(self.tmpdir.name, "state.json")
        with open(path) as fh:
            data = json.load(fh)
        self.assertIn("orders", data["datasets"])
        self.assertFalse(os.path.exists(path + ".tmp"))

    def test_reload_restores_state(self):
        store = _store(self.tmpdir.name)
        store.register_dataset(Dataset(name="orders"))
        store.add_rule(Rule(dataset="orders", rule_type="volume",
                            params={"expected_min": 1}))
        reloaded = _store(self.tmpdir.name)
        self.assertEqual(len(reloaded.list_datasets()), 1)
        self.assertEqual(len(reloaded.list_rules()), 1)

    def test_audit_log_appends(self):
        store = _store(self.tmpdir.name)
        store.register_dataset(Dataset(name="orders"), actor="alice")
        entries = store.read_audit()
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["action"], "dataset.registered")
        self.assertEqual(entries[0]["actor"], "alice")

    def test_audit_empty_when_no_file(self):
        store = _store(self.tmpdir.name)
        self.assertEqual(store.read_audit(), [])


class TestStoreDatasetsAndRules(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.store = _store(self.tmpdir.name)

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_register_and_get_dataset(self):
        self.store.register_dataset(Dataset(name="orders", owner="dq"))
        got = self.store.get_dataset("orders")
        self.assertEqual(got.owner, "dq")
        self.assertIsNone(self.store.get_dataset("missing"))

    def test_re_register_overwrites(self):
        self.store.register_dataset(Dataset(name="orders", owner="a"))
        self.store.register_dataset(Dataset(name="orders", owner="b"))
        self.assertEqual(self.store.get_dataset("orders").owner, "b")
        self.assertEqual(len(self.store.list_datasets()), 1)

    def test_add_and_list_rules(self):
        self.store.add_rule(Rule(dataset="orders", rule_type="volume",
                                 params={"expected_min": 1}))
        self.store.add_rule(Rule(dataset="orders", rule_type="freshness",
                                 column="ts", enabled=False))
        self.store.add_rule(Rule(dataset="payments", rule_type="volume",
                                 params={"expected_min": 1}))
        self.assertEqual(len(self.store.list_rules()), 3)
        self.assertEqual(len(self.store.list_rules(dataset="orders")), 2)
        self.assertEqual(
            len(self.store.list_rules(dataset="orders",
                                      enabled_only=True)), 1)

    def test_get_rule(self):
        rule = self.store.add_rule(Rule(dataset="orders",
                                        rule_type="volume",
                                        params={"expected_min": 1}))
        self.assertEqual(self.store.get_rule(rule.id).id, rule.id)
        self.assertIsNone(self.store.get_rule("missing"))


class TestStoreRunsAndMetrics(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.store = _store(self.tmpdir.name)

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_record_and_list_runs(self):
        self.store.record_run(Run(dataset="orders", score=90.0,
                                  started_at=100.0))
        self.store.record_run(Run(dataset="orders", score=80.0,
                                  started_at=200.0))
        self.store.record_run(Run(dataset="payments", score=100.0,
                                  started_at=150.0))
        runs = self.store.list_runs(dataset="orders")
        self.assertEqual([r.score for r in runs], [90.0, 80.0])
        self.assertEqual(len(self.store.list_runs()), 3)

    def test_metric_history(self):
        self.store.append_metric("orders", "row_count", 120.0)
        self.store.append_metric("orders", "row_count", 121.0)
        history = self.store.get_metric_history("orders", "row_count")
        self.assertEqual(history, [120.0, 121.0])
        full = self.store.get_metric_history("orders")
        self.assertEqual(full, {"row_count": [120.0, 121.0]})
        self.assertEqual(self.store.get_metric_history("nope"), {})


class TestStoreIncidentsAndAlerts(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.store = _store(self.tmpdir.name)

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_incident_crud(self):
        incident = self.store.add_incident(
            Incident(dataset="orders", rule_id="r1", title="bad"))
        got = self.store.get_incident(incident.id)
        self.assertEqual(got.title, "bad")
        found = self.store.find_incident(dataset="orders", rule_id="r1")
        self.assertEqual(found.id, incident.id)
        incident.status = "resolved"
        self.store.update_incident(incident)
        self.assertIsNone(
            self.store.find_incident(dataset="orders", rule_id="r1"))
        self.assertEqual(
            len(self.store.list_incidents(status="resolved")), 1)

    def test_update_unknown_incident_raises(self):
        with self.assertRaises(NotFoundError):
            self.store.update_incident(
                Incident(id="missing", dataset="x", rule_id="r"))

    def test_alert_rules_and_cooldown_state(self):
        rule = self.store.add_alert_rule(
            AlertRule(dataset="orders", metric="critical_failures"))
        self.assertEqual(len(self.store.list_alert_rules()), 1)
        self.assertIsNone(self.store.alert_last_fired(rule.id))
        self.store.set_alert_last_fired(rule.id, 1234.5)
        self.assertEqual(self.store.alert_last_fired(rule.id), 1234.5)
        self.store.add_alert(Alert(dataset="orders", message="fired"))
        self.assertEqual(len(self.store.list_alerts()), 1)

    def test_stats(self):
        self.store.register_dataset(Dataset(name="orders"))
        self.store.add_rule(Rule(dataset="orders", rule_type="volume",
                                 params={"expected_min": 1}))
        self.store.record_run(Run(dataset="orders", score=90.0))
        self.store.add_incident(Incident(dataset="orders", rule_id="r"))
        stats = self.store.stats()
        self.assertEqual(stats["datasets"], 1)
        self.assertEqual(stats["rules"], 1)
        self.assertEqual(stats["runs"], 1)
        self.assertEqual(stats["incidents_open"], 1)
        self.assertEqual(stats["latest_scores"], {"orders": 90.0})


if __name__ == "__main__":
    unittest.main()
