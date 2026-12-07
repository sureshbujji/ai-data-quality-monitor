"""Tests for cli.py."""

import csv
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr

from dataquality.cli import main
from dataquality.config import Config
from dataquality.store import DataQualityStore
from dataquality.types import Dataset, Rule


def _run_cli(tmpdir, argv):
    """Run main() with --data-dir injected; capture stdout/stderr."""
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(["--data-dir", tmpdir] + argv)
    return code, out.getvalue(), err.getvalue()


class TestCliBasics(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.dir = self.tmpdir.name

    def tearDown(self):
        self.tmpdir.cleanup()

    def _seed_fake_orders(self):
        store = DataQualityStore(Config(data_dir=self.dir))
        store.register_dataset(
            Dataset(name="orders", source_kind="fake", source_ref="orders"),
            actor="test")
        return store

    def test_stats_empty(self):
        code, out, _ = _run_cli(self.dir, ["stats"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["datasets"], 0)

    def test_scan_unregistered_dataset_fails(self):
        code, _, err = _run_cli(self.dir, ["scan", "nope"])
        self.assertEqual(code, 1)
        self.assertIn("not registered", err)

    def test_data_dir_after_subcommand(self):
        """--data-dir must work after the subcommand too (past bug)."""
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(["stats", "--data-dir", self.dir])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out.getvalue())["datasets"], 0)

    def test_add_rule_and_list_rules(self):
        self._seed_fake_orders()
        code, out, _ = _run_cli(self.dir, [
            "add-rule", "--dataset", "orders", "--type", "volume",
            "--severity", "warning",
            "--params", '{"expected_min": 10, "expected_max": 500}'])
        self.assertEqual(code, 0)
        rule = json.loads(out)
        self.assertEqual(rule["rule_type"], "volume")
        code, out, _ = _run_cli(self.dir, ["list-rules", "--dataset",
                                           "orders"])
        self.assertEqual(code, 0)
        self.assertEqual(len(json.loads(out)), 1)

    def test_add_rule_bad_type_exits_2(self):
        with self.assertRaises(SystemExit) as ctx:
            main(["--data-dir", self.dir, "add-rule", "--dataset",
                  "orders", "--type", "telepathy"])
        self.assertEqual(ctx.exception.code, 2)

    def test_scan_and_score(self):
        self._seed_fake_orders()
        store = DataQualityStore(Config(data_dir=self.dir))
        store.add_rule(Rule(dataset="orders", rule_type="uniqueness",
                            column="order_id", severity="critical",
                            threshold=0.0), actor="test")
        code, out, _ = _run_cli(self.dir, ["scan", "orders"])
        self.assertEqual(code, 0)
        self.assertIn("score 100.0", out)
        code, out, _ = _run_cli(self.dir, ["score", "orders"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["score"], 100.0)

    def test_score_without_runs_fails(self):
        self._seed_fake_orders()
        code, _, err = _run_cli(self.dir, ["score", "orders"])
        self.assertEqual(code, 1)
        self.assertIn("no runs yet", err)

    def test_profile(self):
        self._seed_fake_orders()
        code, out, _ = _run_cli(self.dir, ["profile", "orders"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["row_count"], 120)

    def test_register_source_csv(self):
        csv_path = os.path.join(self.dir, "widgets.csv")
        with open(csv_path, "w", newline="") as fh:
            writer = csv.writer(fh)
            writer.writerow(["sku", "qty"])
            writer.writerow(["W1", "5"])
        code, out, _ = _run_cli(self.dir, [
            "register-source", "--name", "widgets", "--file", csv_path])
        self.assertEqual(code, 0)
        dataset = json.loads(out)
        self.assertEqual(dataset["source_kind"], "csv")
        self.assertEqual(dataset["columns"], ["sku", "qty"])
        code, out, _ = _run_cli(self.dir, ["scan", "widgets"])
        self.assertEqual(code, 0)
        self.assertIn("score 100.0", out)

    def test_register_source_missing_file_fails(self):
        code, _, err = _run_cli(self.dir, [
            "register-source", "--name", "x",
            "--file", os.path.join(self.dir, "nope.csv")])
        self.assertEqual(code, 1)

    def test_incidents_and_resolve_flow(self):
        self._seed_fake_orders()
        store = DataQualityStore(Config(data_dir=self.dir))
        store.add_rule(Rule(dataset="orders", rule_type="uniqueness",
                            column="order_id", severity="critical",
                            threshold=0.0), actor="test")
        # Stage duplicates via a CSV-registered dataset instead: the
        # fake provider is clean, so scan passes; use a file dataset
        # with duplicate keys to force the incident.
        csv_path = os.path.join(self.dir, "dup.csv")
        with open(csv_path, "w", newline="") as fh:
            writer = csv.writer(fh)
            writer.writerow(["order_id"])
            writer.writerow(["D1"])
            writer.writerow(["D1"])
        _run_cli(self.dir, ["register-source", "--name", "dup",
                            "--file", csv_path])
        _run_cli(self.dir, ["add-rule", "--dataset", "dup", "--type",
                            "uniqueness", "--column", "order_id",
                            "--severity", "critical"])
        _run_cli(self.dir, ["scan", "dup"])
        code, out, _ = _run_cli(self.dir, ["incidents", "--status",
                                           "open"])
        incidents = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual(len(incidents), 1)
        incident_id = incidents[0]["id"]
        code, out, _ = _run_cli(self.dir,
                                ["acknowledge", incident_id])
        self.assertEqual(code, 0)
        self.assertIn("acknowledged", out)
        code, out, _ = _run_cli(self.dir, ["resolve", incident_id,
                                           "--note", "deduped"])
        self.assertEqual(code, 0)
        self.assertIn("resolved", out)

    def test_resolve_requires_note_flag(self):
        with self.assertRaises(SystemExit) as ctx:
            main(["--data-dir", self.dir, "resolve", "abc"])
        self.assertEqual(ctx.exception.code, 2)

    def test_alerts_command(self):
        self._seed_fake_orders()
        code, out, _ = _run_cli(self.dir, ["alerts"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), [])

    def test_eval_command_runs(self):
        code, out, _ = _run_cli(self.dir, ["eval"])
        self.assertEqual(code, 0)
        self.assertIn("10/10 cases passed", out)


if __name__ == "__main__":
    unittest.main()
