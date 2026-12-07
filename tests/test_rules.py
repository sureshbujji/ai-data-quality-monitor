"""Tests for rules.py."""

import unittest

from dataquality.profiler import profile_rows
from dataquality.rules import evaluate_rule
from dataquality.sources import FAKE_NOW, FakeSourceProvider
from dataquality.types import Rule

NOW = FAKE_NOW


def _eval(rule, rows, parents=None):
    profile = profile_rows(rule.dataset, rows, now=NOW)
    return evaluate_rule(rule, rows, profile, run_id="run1", now=NOW,
                         parents=parents)


class TestCompleteness(unittest.TestCase):
    def test_passes_when_null_rate_under_threshold(self):
        rule = Rule(dataset="t", rule_type="completeness", column="email",
                    threshold=0.05)
        rows = [{"email": "a@b.c"}] * 24 + [{"email": None}]
        result = _eval(rule, rows)
        self.assertTrue(result.passed)
        self.assertAlmostEqual(result.observed, 1 / 25, places=4)

    def test_fails_when_null_rate_over_threshold(self):
        rule = Rule(dataset="t", rule_type="completeness", column="email",
                    threshold=0.05)
        result = _eval(rule, [{"email": None}, {"email": None},
                              {"email": "c@d.e"}])
        self.assertFalse(result.passed)
        self.assertEqual(len(result.evidence), 2)

    def test_default_threshold_is_5_percent(self):
        rule = Rule(dataset="t", rule_type="completeness", column="email")
        result = _eval(rule, [{"email": None}] * 1 + [{"email": "a"}] * 19)
        self.assertTrue(result.passed)

    def test_missing_column_fails_with_message(self):
        rule = Rule(dataset="t", rule_type="completeness", column="nope")
        result = _eval(rule, [{"a": 1}])
        self.assertFalse(result.passed)
        self.assertIn("not found", result.message)


class TestUniqueness(unittest.TestCase):
    def test_passes_on_unique(self):
        rule = Rule(dataset="t", rule_type="uniqueness", column="id",
                    threshold=0.0)
        result = _eval(rule, [{"id": 1}, {"id": 2}])
        self.assertTrue(result.passed)
        self.assertEqual(result.observed, 0.0)

    def test_fails_on_duplicates_with_evidence(self):
        rule = Rule(dataset="t", rule_type="uniqueness", column="id",
                    threshold=0.0, severity="critical")
        result = _eval(rule, [{"id": 1}, {"id": 1}, {"id": 2}])
        self.assertFalse(result.passed)
        self.assertAlmostEqual(result.observed, 1 / 3, places=4)
        self.assertEqual(len(result.evidence), 1)
        self.assertEqual(result.evidence[0]["id"], 1)

    def test_empty_rows_fail(self):
        rule = Rule(dataset="t", rule_type="uniqueness", column="id")
        result = _eval(rule, [])
        self.assertFalse(result.passed)


class TestValidity(unittest.TestCase):
    def test_regex_pass_and_fail(self):
        rule = Rule(dataset="t", rule_type="validity", column="email",
                    params={"regex": r"^[^@]+@[^@]+\.[^@]+$"})
        self.assertTrue(_eval(rule, [{"email": "a@b.c"}]).passed)
        result = _eval(rule, [{"email": "not-an-email"},
                              {"email": "a@b.c"}])
        self.assertFalse(result.passed)
        self.assertAlmostEqual(result.observed, 0.5)

    def test_enum(self):
        rule = Rule(dataset="t", rule_type="validity", column="method",
                    params={"enum": ["card", "cash"]})
        self.assertTrue(_eval(rule, [{"method": "card"}]).passed)
        self.assertFalse(_eval(rule, [{"method": "barter"}]).passed)

    def test_range(self):
        rule = Rule(dataset="t", rule_type="validity", column="qty",
                    params={"min": 1, "max": 10})
        self.assertTrue(_eval(rule, [{"qty": 5}]).passed)
        self.assertFalse(_eval(rule, [{"qty": 0}]).passed)
        self.assertFalse(_eval(rule, [{"qty": 11}]).passed)

    def test_nulls_do_not_count_as_invalid(self):
        rule = Rule(dataset="t", rule_type="validity", column="email",
                    params={"regex": r"^[^@]+@[^@]+$"})
        self.assertTrue(_eval(rule, [{"email": None}]).passed)

    def test_no_params_fails_with_message(self):
        rule = Rule(dataset="t", rule_type="validity", column="email")
        result = _eval(rule, [{"email": "a@b.c"}])
        self.assertFalse(result.passed)
        self.assertIn("no regex", result.message)

    def test_threshold_allows_some_invalid(self):
        rule = Rule(dataset="t", rule_type="validity", column="email",
                    threshold=0.5,
                    params={"regex": r"^[^@]+@[^@]+$"})
        result = _eval(rule, [{"email": "bad"}, {"email": "a@b.c"}])
        self.assertTrue(result.passed)


class TestFreshness(unittest.TestCase):
    def test_fresh_passes(self):
        rule = Rule(dataset="t", rule_type="freshness", column="ts",
                    threshold=86400.0)
        result = _eval(rule, [{"ts": NOW - 100}, {"ts": NOW - 5000}])
        self.assertTrue(result.passed)
        self.assertAlmostEqual(result.observed, 100.0)

    def test_stale_fails(self):
        rule = Rule(dataset="t", rule_type="freshness", column="ts",
                    threshold=86400.0)
        result = _eval(rule, [{"ts": NOW - 10 * 86400}])
        self.assertFalse(result.passed)
        self.assertAlmostEqual(result.observed, 10 * 86400)

    def test_max_age_from_params(self):
        rule = Rule(dataset="t", rule_type="freshness", column="ts",
                    params={"max_age_seconds": 60})
        result = _eval(rule, [{"ts": NOW - 120}])
        self.assertFalse(result.passed)
        self.assertEqual(result.threshold, 60.0)

    def test_empty_rows_fail(self):
        rule = Rule(dataset="t", rule_type="freshness", column="ts")
        result = _eval(rule, [])
        self.assertFalse(result.passed)


class TestVolume(unittest.TestCase):
    def test_in_band_passes(self):
        rule = Rule(dataset="t", rule_type="volume",
                    params={"expected_min": 5, "expected_max": 10})
        rows = [{"a": i} for i in range(7)]
        self.assertTrue(_eval(rule, rows).passed)

    def test_below_min_fails(self):
        rule = Rule(dataset="t", rule_type="volume",
                    params={"expected_min": 5, "expected_max": 10})
        result = _eval(rule, [{"a": 1}])
        self.assertFalse(result.passed)
        self.assertEqual(result.observed, 1.0)

    def test_above_max_fails(self):
        rule = Rule(dataset="t", rule_type="volume",
                    params={"expected_min": 5, "expected_max": 10})
        rows = [{"a": i} for i in range(11)]
        self.assertFalse(_eval(rule, rows).passed)

    def test_no_band_fails_with_message(self):
        rule = Rule(dataset="t", rule_type="volume")
        result = _eval(rule, [{"a": 1}])
        self.assertFalse(result.passed)
        self.assertIn("no expected_min", result.message)


class TestReferentialIntegrity(unittest.TestCase):
    def _rule(self):
        return Rule(dataset="orders", rule_type="referential_integrity",
                    column="customer_id", threshold=1.0,
                    params={"parent_dataset": "customers",
                            "parent_column": "customer_id"})

    def test_full_coverage_passes(self):
        parents = {"customers": [{"customer_id": "C1"},
                                 {"customer_id": "C2"}]}
        result = _eval(self._rule(), [{"customer_id": "C1"},
                                      {"customer_id": "C2"}],
                       parents=parents)
        self.assertTrue(result.passed)
        self.assertEqual(result.observed, 1.0)

    def test_orphans_fail_with_evidence(self):
        parents = {"customers": [{"customer_id": "C1"}]}
        result = _eval(self._rule(), [{"customer_id": "C1"},
                                      {"customer_id": "C9"}],
                       parents=parents)
        self.assertFalse(result.passed)
        self.assertAlmostEqual(result.observed, 0.5)
        self.assertEqual(result.evidence[0]["customer_id"], "C9")

    def test_missing_parent_dataset_fails(self):
        result = _eval(self._rule(), [{"customer_id": "C1"}], parents={})
        self.assertFalse(result.passed)
        self.assertIn("not available", result.message)

    def test_missing_parent_params_fails(self):
        rule = Rule(dataset="orders", rule_type="referential_integrity",
                    column="customer_id")
        result = _eval(rule, [{"customer_id": "C1"}])
        self.assertFalse(result.passed)

    def test_null_keys_ignored(self):
        parents = {"customers": [{"customer_id": "C1"}]}
        result = _eval(self._rule(), [{"customer_id": None}],
                       parents=parents)
        self.assertTrue(result.passed)


class TestConsistency(unittest.TestCase):
    def _rule(self):
        return Rule(dataset="orders", rule_type="consistency",
                    threshold=1.0,
                    params={"left": "total", "op": "product",
                            "right_a": "qty", "right_b": "unit_price",
                            "tolerance": 0.01})

    def test_product_holds(self):
        result = _eval(self._rule(), [{"qty": 2, "unit_price": 10.0,
                                       "total": 20.0}])
        self.assertTrue(result.passed)

    def test_product_violation_fails(self):
        result = _eval(self._rule(), [{"qty": 2, "unit_price": 10.0,
                                       "total": 999.0}])
        self.assertFalse(result.passed)
        self.assertEqual(result.observed, 0.0)

    def test_sum_op(self):
        rule = Rule(dataset="t", rule_type="consistency",
                    params={"left": "sum", "op": "sum", "right_a": "a",
                            "right_b": "b", "tolerance": 0.01})
        self.assertTrue(_eval(rule, [{"sum": 5, "a": 2, "b": 3}]).passed)

    def test_missing_params_fails(self):
        rule = Rule(dataset="orders", rule_type="consistency")
        result = _eval(rule, [{"qty": 1}])
        self.assertFalse(result.passed)

    def test_unknown_rule_type_fails(self):
        rule = Rule(dataset="t", rule_type="completeness", column="a")
        rule.rule_type = "telepathy"  # bypass __post_init__ validation
        result = _eval(rule, [{"a": 1}])
        self.assertFalse(result.passed)
        self.assertIn("unknown rule type", result.message)


class TestRulesOnFakeData(unittest.TestCase):
    def setUp(self):
        self.provider = FakeSourceProvider()

    def test_all_default_rules_pass_on_clean_data(self):
        orders = self.provider.get_rows("orders")
        rules = [
            Rule(dataset="orders", rule_type="uniqueness",
                 column="order_id", threshold=0.0),
            Rule(dataset="orders", rule_type="freshness",
                 column="order_ts", threshold=7 * 86400.0),
            Rule(dataset="orders", rule_type="consistency",
                 params={"left": "total", "op": "product",
                         "right_a": "qty", "right_b": "unit_price",
                         "tolerance": 0.01}),
        ]
        for rule in rules:
            self.assertTrue(_eval(rule, orders).passed,
                            f"{rule.rule_type} should pass on clean data")


if __name__ == "__main__":
    unittest.main()
