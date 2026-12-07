"""Tests for demo.py and the package surface."""

import io
import unittest
from contextlib import redirect_stdout

import dataquality
from dataquality.demo import run_demo


class TestDemo(unittest.TestCase):
    def test_demo_runs_and_reports(self):
        out = io.StringIO()
        with redirect_stdout(out):
            code = run_demo()
        self.assertEqual(code, 0)
        text = out.getvalue()
        self.assertIn("[1] orders (clean)", text)
        self.assertIn("[2] inventory (stale)", text)
        self.assertIn("[3] orders (duplicates)", text)
        self.assertIn("[4] orders (volume drop)", text)
        self.assertIn("score 100", text)
        self.assertIn("resolve without a note refused", text)
        self.assertIn("resolved", text)
        self.assertIn("Nothing was written outside the temp dir.", text)

    def test_demo_shows_failures(self):
        out = io.StringIO()
        with redirect_stdout(out):
            run_demo()
        text = out.getvalue()
        self.assertIn("freshness(critical)", text)
        self.assertIn("uniqueness(critical)", text)
        self.assertIn("anomalies:", text)
        self.assertIn("open incidents: 2", text)


class TestPackageSurface(unittest.TestCase):
    def test_version(self):
        self.assertEqual(dataquality.__version__, "1.0.0")

    def test_main_module_importable(self):
        import dataquality.__main__  # noqa: F401
        import dataquality.cli  # noqa: F401


if __name__ == "__main__":
    unittest.main()
