"""Tests for incidents.py."""

import tempfile
import unittest

from dataquality.config import Config
from dataquality.errors import ApprovalError, NotFoundError, ValidationError
from dataquality.incidents import IncidentManager, remediation_for
from dataquality.store import DataQualityStore
from dataquality.types import CheckResult, Run


def _make_store(tmpdir):
    return DataQualityStore(Config(data_dir=tmpdir))


def _failed_result(rule_type="freshness", severity="critical",
                   dataset="inventory"):
    return CheckResult(rule_id="r1", dataset=dataset,
                       rule_type=rule_type, severity=severity,
                       passed=False, message="stale data")


class TestRemediation(unittest.TestCase):
    def test_known_rule_type_has_suggestions(self):
        suggestions = remediation_for("freshness")
        self.assertGreaterEqual(len(suggestions), 2)
        self.assertTrue(any("pipeline" in s.lower() for s in suggestions))

    def test_unknown_rule_type_has_fallback(self):
        self.assertGreaterEqual(len(remediation_for("telepathy")), 1)

    def test_every_known_type_covered(self):
        from dataquality.types import RULE_TYPES
        for rule_type in RULE_TYPES:
            self.assertGreaterEqual(len(remediation_for(rule_type)), 1)


class TestIncidentLifecycle(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.store = _make_store(self.tmpdir.name)
        self.manager = IncidentManager(self.store)
        self.run = Run(dataset="inventory")

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_open_for_critical_failure(self):
        incident = self.manager.open_for_failure(
            self.run, _failed_result(), actor="engine")
        self.assertIsNotNone(incident)
        self.assertEqual(incident.status, "open")
        self.assertEqual(incident.dataset, "inventory")
        self.assertTrue(incident.remediation)
        self.assertEqual(len(self.manager.list_incidents()), 1)

    def test_non_critical_does_not_open(self):
        incident = self.manager.open_for_failure(
            self.run, _failed_result(severity="warning"))
        self.assertIsNone(incident)
        self.assertEqual(self.manager.list_incidents(), [])

    def test_duplicate_open_returns_existing(self):
        first = self.manager.open_for_failure(self.run, _failed_result())
        second = self.manager.open_for_failure(self.run, _failed_result())
        self.assertEqual(first.id, second.id)
        self.assertEqual(len(self.manager.list_incidents()), 1)

    def test_acknowledge(self):
        incident = self.manager.open_for_failure(self.run, _failed_result())
        acked = self.manager.acknowledge(incident.id, actor="alice")
        self.assertEqual(acked.status, "acknowledged")
        self.assertEqual(acked.acknowledged_by, "alice")
        self.assertIsNotNone(acked.acknowledged_at)

    def test_acknowledge_twice_is_idempotent(self):
        incident = self.manager.open_for_failure(self.run, _failed_result())
        self.manager.acknowledge(incident.id, actor="alice")
        again = self.manager.acknowledge(incident.id, actor="bob")
        self.assertEqual(again.status, "acknowledged")
        self.assertEqual(again.acknowledged_by, "alice")

    def test_resolve_requires_note(self):
        incident = self.manager.open_for_failure(self.run, _failed_result())
        with self.assertRaises(ApprovalError):
            self.manager.resolve(incident.id, actor="alice", note="")
        with self.assertRaises(ApprovalError):
            self.manager.resolve(incident.id, actor="alice", note="   ")
        with self.assertRaises(ApprovalError):
            self.manager.resolve(incident.id, actor="alice", note=None)

    def test_resolve_records_note_and_actor(self):
        incident = self.manager.open_for_failure(self.run, _failed_result())
        resolved = self.manager.resolve(
            incident.id, actor="alice", note="Reran the pipeline.")
        self.assertEqual(resolved.status, "resolved")
        self.assertEqual(resolved.resolved_by, "alice")
        self.assertEqual(resolved.resolution_note, "Reran the pipeline.")
        self.assertIsNotNone(resolved.resolved_at)

    def test_resolve_after_acknowledge(self):
        incident = self.manager.open_for_failure(self.run, _failed_result())
        self.manager.acknowledge(incident.id, actor="alice")
        resolved = self.manager.resolve(incident.id, actor="alice",
                                        note="fixed")
        self.assertEqual(resolved.status, "resolved")

    def test_cannot_acknowledge_resolved(self):
        incident = self.manager.open_for_failure(self.run, _failed_result())
        self.manager.resolve(incident.id, actor="alice", note="fixed")
        with self.assertRaises(ValidationError):
            self.manager.acknowledge(incident.id, actor="alice")

    def test_cannot_resolve_twice(self):
        incident = self.manager.open_for_failure(self.run, _failed_result())
        self.manager.resolve(incident.id, actor="alice", note="fixed")
        with self.assertRaises(ValidationError):
            self.manager.resolve(incident.id, actor="alice",
                                 note="again")

    def test_unknown_incident_raises(self):
        with self.assertRaises(NotFoundError):
            self.manager.acknowledge("missing", actor="alice")
        with self.assertRaises(NotFoundError):
            self.manager.resolve("missing", actor="alice", note="x")

    def test_list_filters(self):
        self.manager.open_for_failure(self.run, _failed_result())
        other_run = Run(dataset="orders")
        self.manager.open_for_failure(
            other_run,
            _failed_result(rule_type="uniqueness", dataset="orders"))
        self.assertEqual(len(self.manager.list_incidents()), 2)
        self.assertEqual(
            len(self.manager.list_incidents(dataset="orders")), 1)
        self.assertEqual(
            len(self.manager.list_incidents(status="resolved")), 0)

    def test_resolution_written_to_audit(self):
        incident = self.manager.open_for_failure(self.run, _failed_result())
        self.manager.resolve(incident.id, actor="alice", note="fixed")
        actions = [e["action"] for e in self.store.read_audit()]
        self.assertIn("incident.opened", actions)
        self.assertIn("incident.resolved", actions)


if __name__ == "__main__":
    unittest.main()
