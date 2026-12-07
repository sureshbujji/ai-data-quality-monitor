"""Tests for anomaly.py."""

import unittest

from dataquality.anomaly import (detect_anomaly, detect_level_shift,
                                 detect_metric_anomalies)

HISTORY = [120.0, 121.0, 119.0, 120.0, 122.0, 118.0, 120.0, 121.0]


class TestZScore(unittest.TestCase):
    def test_quiet_on_stable_value(self):
        result = detect_anomaly(HISTORY, 120.0, metric="rows")
        self.assertFalse(result.is_anomaly)
        self.assertLess(abs(result.z_score), 0.5)

    def test_fires_on_large_drop(self):
        result = detect_anomaly(HISTORY, 12.0, metric="rows")
        self.assertTrue(result.is_anomaly)
        self.assertLess(result.z_score, -3.0)

    def test_fires_on_large_spike(self):
        result = detect_anomaly(HISTORY, 300.0, metric="rows")
        self.assertTrue(result.is_anomaly)
        self.assertGreater(result.z_score, 3.0)

    def test_custom_threshold(self):
        result = detect_anomaly(HISTORY, 124.0, metric="rows",
                                z_threshold=1.0)
        self.assertTrue(result.is_anomaly)
        result = detect_anomaly(HISTORY, 124.0, metric="rows",
                                z_threshold=10.0)
        self.assertFalse(result.is_anomaly)

    def test_insufficient_history_is_quiet(self):
        result = detect_anomaly([1.0, 2.0], 999.0, metric="rows")
        self.assertFalse(result.is_anomaly)
        self.assertIn("insufficient history", result.message)

    def test_min_history_boundary(self):
        result = detect_anomaly([100.0] * 6, 200.0, metric="rows",
                                min_history=7)
        self.assertFalse(result.is_anomaly)
        result = detect_anomaly([100.0] * 7, 200.0, metric="rows",
                                min_history=7)
        self.assertTrue(result.is_anomaly)

    def test_flat_series_no_division_by_zero(self):
        result = detect_anomaly([100.0] * 8, 100.0, metric="rows")
        self.assertFalse(result.is_anomaly)
        self.assertEqual(result.z_score, 0.0)

    def test_flat_series_big_jump_fires(self):
        result = detect_anomaly([100.0] * 8, 200.0, metric="rows")
        self.assertTrue(result.is_anomaly)

    def test_flat_series_tiny_noise_quiet(self):
        result = detect_anomaly([100.0] * 8, 100.5, metric="rows")
        self.assertFalse(result.is_anomaly)

    def test_zero_mean_series(self):
        result = detect_anomaly([0.0] * 8, 0.0, metric="rows")
        self.assertFalse(result.is_anomaly)

    def test_result_carries_stats(self):
        result = detect_anomaly(HISTORY, 120.0, metric="rows")
        self.assertAlmostEqual(result.mean, 120.125, places=2)
        self.assertEqual(result.method, "zscore")
        self.assertEqual(result.metric, "rows")


class TestLevelShift(unittest.TestCase):
    def test_fires_on_sustained_step(self):
        history = [100.0, 101.0, 99.0, 100.0, 101.0, 99.0, 100.0,
                   150.0, 151.0, 149.0]
        result = detect_level_shift(history, 150.0, metric="rows")
        self.assertTrue(result.is_anomaly)
        self.assertEqual(result.method, "level_shift")

    def test_quiet_on_stable(self):
        result = detect_level_shift(HISTORY, 120.0, metric="rows")
        self.assertFalse(result.is_anomaly)

    def test_insufficient_history_is_quiet(self):
        result = detect_level_shift([1.0], 999.0, metric="rows")
        self.assertFalse(result.is_anomaly)


class TestDetectMetricAnomalies(unittest.TestCase):
    def test_returns_only_anomalies(self):
        history = {"row_count": HISTORY, "null_rate:email": [0.0] * 8}
        current = {"row_count": 12.0, "null_rate:email": 0.0}
        found = detect_metric_anomalies(history, current)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].metric, "row_count")

    def test_empty_when_all_quiet(self):
        history = {"row_count": HISTORY}
        found = detect_metric_anomalies(history, {"row_count": 120.0})
        self.assertEqual(found, [])

    def test_metric_without_history_is_quiet(self):
        found = detect_metric_anomalies({}, {"row_count": 5.0})
        self.assertEqual(found, [])


if __name__ == "__main__":
    unittest.main()
