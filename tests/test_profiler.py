"""Tests for profiler.py."""

import unittest

from dataquality.profiler import profile_rows
from dataquality.sources import FakeSourceProvider

NOW = 1794567420.0


class TestProfilerBasics(unittest.TestCase):
    def test_empty_rows(self):
        profile = profile_rows("orders", [], now=NOW)
        self.assertEqual(profile.row_count, 0)
        self.assertEqual(profile.columns, {})
        self.assertEqual(profile.duplicate_row_rate, 0.0)

    def test_numeric_column_stats(self):
        rows = [{"qty": 1}, {"qty": 3}, {"qty": 5}, {"qty": None}]
        profile = profile_rows("t", rows, now=NOW)
        col = profile.columns["qty"]
        self.assertEqual(col.dtype, "numeric")
        self.assertEqual(col.row_count, 4)
        self.assertEqual(col.null_count, 1)
        self.assertAlmostEqual(col.null_rate, 0.25)
        self.assertEqual(col.distinct_count, 3)
        self.assertEqual(col.min_value, 1.0)
        self.assertEqual(col.max_value, 5.0)
        self.assertAlmostEqual(col.mean, 3.0)

    def test_timestamp_detection(self):
        rows = [{"order_ts": NOW - 10}, {"order_ts": NOW - 5}]
        profile = profile_rows("t", rows, now=NOW)
        self.assertEqual(profile.columns["order_ts"].dtype, "timestamp")
        self.assertEqual(profile.columns["order_ts"].max_value, NOW - 5)

    def test_string_top_values(self):
        rows = [{"region": "north"}, {"region": "north"},
                {"region": "south"}, {"region": "east"}]
        profile = profile_rows("t", rows, now=NOW)
        col = profile.columns["region"]
        self.assertEqual(col.dtype, "string")
        self.assertEqual(col.top_values[0], {"value": "north", "count": 2})
        self.assertEqual(col.distinct_count, 3)

    def test_boolean_dtype(self):
        rows = [{"flag": True}, {"flag": False}, {"flag": True}]
        profile = profile_rows("t", rows, now=NOW)
        self.assertEqual(profile.columns["flag"].dtype, "boolean")

    def test_mixed_dtype(self):
        rows = [{"v": 1}, {"v": "x"}]
        profile = profile_rows("t", rows, now=NOW)
        self.assertEqual(profile.columns["v"].dtype, "mixed")

    def test_missing_key_counts_as_null(self):
        rows = [{"a": 1}, {"b": 2}]
        profile = profile_rows("t", rows, now=NOW)
        self.assertEqual(profile.columns["a"].null_count, 1)
        self.assertEqual(profile.columns["b"].null_count, 1)

    def test_duplicate_row_rate(self):
        rows = [{"a": 1}, {"a": 1}, {"a": 2}]
        profile = profile_rows("t", rows, now=NOW)
        self.assertAlmostEqual(profile.duplicate_row_rate, 1 / 3)

    def test_no_duplicates_rate_zero(self):
        rows = [{"a": 1}, {"a": 2}]
        profile = profile_rows("t", rows, now=NOW)
        self.assertEqual(profile.duplicate_row_rate, 0.0)

    def test_generated_at_uses_given_now(self):
        profile = profile_rows("t", [{"a": 1}], now=NOW)
        self.assertEqual(profile.generated_at, NOW)


class TestProfilerOnFakeData(unittest.TestCase):
    def setUp(self):
        self.provider = FakeSourceProvider()

    def test_orders_profile(self):
        profile = profile_rows("orders",
                               self.provider.get_rows("orders"), now=NOW)
        self.assertEqual(profile.row_count, 120)
        self.assertEqual(profile.columns["order_id"].distinct_count, 120)
        self.assertEqual(profile.columns["qty"].dtype, "numeric")
        self.assertEqual(profile.columns["status"].dtype, "string")
        self.assertEqual(profile.columns["order_ts"].dtype, "timestamp")
        self.assertEqual(profile.duplicate_row_rate, 0.0)

    def test_customers_email_no_nulls(self):
        profile = profile_rows("customers",
                               self.provider.get_rows("customers"), now=NOW)
        self.assertEqual(profile.columns["email"].null_rate, 0.0)

    def test_profile_round_trip(self):
        profile = profile_rows("orders",
                               self.provider.get_rows("orders"), now=NOW)
        from dataquality.types import DatasetProfile
        back = DatasetProfile.from_dict(profile.to_dict())
        self.assertEqual(back.row_count, 120)
        self.assertEqual(back.columns["qty"].mean,
                         profile.columns["qty"].mean)


if __name__ == "__main__":
    unittest.main()
