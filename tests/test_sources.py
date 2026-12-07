"""Tests for sources.py."""

import csv
import json
import os
import tempfile
import unittest

from dataquality.errors import NotFoundError
from dataquality.sources import (CsvFileProvider, FakeSourceProvider,
                                 FileSourceProvider, JsonFileProvider,
                                 _coerce_value)


class TestFakeSourceProvider(unittest.TestCase):
    def setUp(self):
        self.provider = FakeSourceProvider()

    def test_lists_four_datasets(self):
        self.assertEqual(self.provider.list_datasets(),
                         ["customers", "inventory", "orders", "payments"])

    def test_orders_shape(self):
        rows = self.provider.get_rows("orders")
        self.assertEqual(len(rows), 120)
        self.assertEqual(set(rows[0]),
                         {"order_id", "customer_id", "order_ts", "qty",
                          "unit_price", "total", "status", "region"})
        self.assertTrue(all(r["total"] == round(r["qty"] * r["unit_price"], 2)
                            for r in rows))

    def test_customers_shape(self):
        rows = self.provider.get_rows("customers")
        self.assertEqual(len(rows), 60)
        ids = {r["customer_id"] for r in rows}
        self.assertEqual(len(ids), 60)

    def test_payments_shape(self):
        rows = self.provider.get_rows("payments")
        self.assertEqual(len(rows), 110)
        self.assertTrue(all(r["method"] in
                            ("card", "bank_transfer", "wallet", "cod")
                            for r in rows))

    def test_inventory_shape(self):
        rows = self.provider.get_rows("inventory")
        self.assertEqual(len(rows), 40)

    def test_deterministic_across_instances(self):
        other = FakeSourceProvider()
        self.assertEqual(self.provider.get_rows("orders"),
                         other.get_rows("orders"))

    def test_different_seed_differs(self):
        other = FakeSourceProvider(seed=7)
        self.assertNotEqual(self.provider.get_rows("orders"),
                            other.get_rows("orders"))

    def test_unknown_dataset_raises(self):
        with self.assertRaises(NotFoundError):
            self.provider.get_rows("nope")

    def test_get_rows_returns_copies(self):
        rows = self.provider.get_rows("orders")
        rows[0]["qty"] = 99999
        self.assertNotEqual(self.provider.get_rows("orders")[0]["qty"],
                            99999)

    def test_stale_inventory(self):
        rows = self.provider.stale_inventory()
        self.assertTrue(all(r["updated_ts"] == self.provider.now - 10 * 86400
                            for r in rows))

    def test_duplicate_orders(self):
        rows = self.provider.duplicate_orders(5)
        self.assertEqual(len(rows), 125)
        ids = [r["order_id"] for r in rows]
        self.assertEqual(len(set(ids)), 120)

    def test_shrunken_orders(self):
        rows = self.provider.shrunken_orders(12)
        self.assertEqual(len(rows), 12)
        # Most recent rows first: newest timestamp is the max.
        self.assertEqual(rows[0]["order_ts"],
                         max(r["order_ts"]
                             for r in self.provider.get_rows("orders")))

    def test_set_dataset_overrides(self):
        self.provider.set_dataset("orders", [{"order_id": "X"}])
        self.assertEqual(self.provider.get_rows("orders"),
                         [{"order_id": "X"}])


class TestCoerceValue(unittest.TestCase):
    def test_int_float_bool(self):
        self.assertEqual(_coerce_value("42"), 42)
        self.assertEqual(_coerce_value("3.5"), 3.5)
        self.assertIs(_coerce_value("true"), True)
        self.assertIs(_coerce_value("FALSE"), False)

    def test_empty_is_none(self):
        self.assertIsNone(_coerce_value(""))
        self.assertIsNone(_coerce_value(None))

    def test_plain_string_unchanged(self):
        self.assertEqual(_coerce_value("hello"), "hello")


class TestFileProviders(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.dir = self.tmpdir.name
        with open(os.path.join(self.dir, "orders.csv"), "w",
                  newline="") as fh:
            writer = csv.writer(fh)
            writer.writerow(["order_id", "qty"])
            writer.writerow(["ORD-1", "3"])
            writer.writerow(["ORD-2", ""])
        with open(os.path.join(self.dir, "customers.json"), "w") as fh:
            json.dump({"rows": [{"customer_id": "C1", "tier": "gold"}]}, fh)

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_csv_provider(self):
        provider = CsvFileProvider(self.dir)
        self.assertEqual(provider.list_datasets(), ["orders"])
        rows = provider.get_rows("orders")
        self.assertEqual(rows[0], {"order_id": "ORD-1", "qty": 3})
        self.assertIsNone(rows[1]["qty"])

    def test_csv_unknown_raises(self):
        with self.assertRaises(NotFoundError):
            CsvFileProvider(self.dir).get_rows("missing")

    def test_json_provider(self):
        provider = JsonFileProvider(self.dir)
        self.assertEqual(provider.list_datasets(), ["customers"])
        rows = provider.get_rows("customers")
        self.assertEqual(rows, [{"customer_id": "C1", "tier": "gold"}])

    def test_json_plain_list(self):
        with open(os.path.join(self.dir, "extra.json"), "w") as fh:
            json.dump([{"a": 1}], fh)
        provider = JsonFileProvider(self.dir)
        self.assertEqual(provider.get_rows("extra"), [{"a": 1}])

    def test_combined_provider(self):
        provider = FileSourceProvider(self.dir)
        self.assertEqual(provider.list_datasets(),
                         ["customers", "orders"])
        self.assertEqual(len(provider.get_rows("orders")), 2)
        with self.assertRaises(NotFoundError):
            provider.get_rows("missing")


if __name__ == "__main__":
    unittest.main()
