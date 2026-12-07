"""Tests for api.py + console.py (real HTTP round trips)."""

import http.client
import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer

from dataquality.api import DataQualityHandler
from dataquality.config import Config
from dataquality.console import render_console
from dataquality.engine import run_scan
from dataquality.sources import FAKE_NOW, FakeSourceProvider
from dataquality.store import DataQualityStore
from dataquality.types import Dataset, Rule

NOW = FAKE_NOW


class ApiTestCase(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.store = DataQualityStore(Config(data_dir=self.tmpdir.name))
        self.provider = FakeSourceProvider(now=NOW)
        self.store.register_dataset(
            Dataset(name="orders", source_kind="fake", source_ref="orders"),
            actor="test")
        self.store.add_rule(Rule(dataset="orders", rule_type="uniqueness",
                                 column="order_id", severity="critical",
                                 threshold=0.0), actor="test")
        handler = type("BoundHandler", (DataQualityHandler,), {
            "store": self.store, "provider": self.provider})
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever,
                                       daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        self.tmpdir.cleanup()

    def _request(self, method, path, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port,
                                          timeout=5)
        headers = {}
        payload = None
        if body is not None:
            payload = json.dumps(body)
            headers["Content-Type"] = "application/json"
        conn.request(method, path, body=payload, headers=headers)
        response = conn.getresponse()
        raw = response.read()
        conn.close()
        return response.status, raw

    def _get_json(self, path):
        status, raw = self._request("GET", path)
        self.assertEqual(status, 200, raw)
        return json.loads(raw)

    def test_console_page(self):
        status, raw = self._request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b"Data Quality Monitor", raw)
        self.assertIn(b"#ffffff", raw)  # light theme

    def test_render_console_contains_api_links(self):
        html = render_console()
        self.assertIn("/api/datasets", html)
        self.assertIn("background: #ffffff", html)

    def test_list_datasets(self):
        datasets = self._get_json("/api/datasets")
        self.assertEqual([d["name"] for d in datasets], ["orders"])

    def test_get_dataset(self):
        dataset = self._get_json("/api/datasets/orders")
        self.assertEqual(dataset["name"], "orders")

    def test_get_missing_dataset_404(self):
        status, _ = self._request("GET", "/api/datasets/nope")
        self.assertEqual(status, 404)

    def test_profile_endpoint(self):
        profile = self._get_json("/api/datasets/orders/profile")
        self.assertEqual(profile["row_count"], 120)
        self.assertIn("order_id", profile["columns"])

    def test_scan_endpoint(self):
        status, raw = self._request("POST", "/api/datasets/orders/scan")
        self.assertEqual(status, 200)
        run = json.loads(raw)
        self.assertEqual(run["status"], "pass")
        self.assertEqual(run["score"], 100.0)

    def test_scores_endpoint(self):
        run_scan(self.store, self.provider, "orders", now=NOW,
                 actor="test")
        scores = self._get_json("/api/scores")
        self.assertEqual(len(scores), 1)
        self.assertEqual(scores[0]["score"], 100.0)
        self.assertEqual(scores[0]["status"], "pass")

    def test_runs_endpoint(self):
        run_scan(self.store, self.provider, "orders", now=NOW,
                 actor="test")
        runs = self._get_json("/api/runs?dataset=orders")
        self.assertEqual(len(runs), 1)

    def test_stats_endpoint(self):
        stats = self._get_json("/api/stats")
        self.assertEqual(stats["datasets"], 1)
        self.assertEqual(stats["rules"], 1)

    def test_audit_endpoint(self):
        audit = self._get_json("/api/audit")
        self.assertTrue(any(e["action"] == "dataset.registered"
                            for e in audit))

    def test_incident_acknowledge_and_resolve(self):
        # Force a critical failure to open an incident.
        self.provider.set_dataset(
            "orders", self.provider.duplicate_orders(3))
        run_scan(self.store, self.provider, "orders", now=NOW,
                 actor="test")
        incidents = self._get_json("/api/incidents")
        self.assertEqual(len(incidents), 1)
        incident_id = incidents[0]["id"]
        status, raw = self._request(
            "POST", f"/api/incidents/{incident_id}/acknowledge")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(raw)["status"], "acknowledged")
        # Resolve without a note is refused.
        status, raw = self._request(
            "POST", f"/api/incidents/{incident_id}/resolve", body={})
        self.assertEqual(status, 400)
        status, raw = self._request(
            "POST", f"/api/incidents/{incident_id}/resolve",
            body={"note": "deduped upstream"})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(raw)["status"], "resolved")

    def test_unknown_route_404(self):
        status, _ = self._request("GET", "/api/nope")
        self.assertEqual(status, 404)


if __name__ == "__main__":
    unittest.main()
