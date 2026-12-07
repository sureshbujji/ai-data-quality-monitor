"""Rule engine: evaluates one rule against a dataset snapshot.

Rule types:

- ``completeness`` — null rate of a column <= threshold.
- ``uniqueness`` — a column's values are all distinct.
- ``validity`` — values match a regex, a numeric range, or an enum.
- ``freshness`` — the newest timestamp in a column is at most
  ``threshold`` seconds old.
- ``volume`` — row count inside the ``expected_min``/``expected_max``
  band in ``params``.
- ``referential_integrity`` — the fraction of non-null foreign keys
  present in the parent dataset's key column >= threshold.
- ``consistency`` — a cross-column invariant holds for a fraction of
  rows >= threshold (``total == qty * price`` style).

Each evaluation returns a :class:`CheckResult` with the observed
value, the threshold, a message, and up to three offending rows as
evidence.
"""

from __future__ import annotations

import re
import time

from .types import CheckResult, ColumnProfile, DatasetProfile, Rule

MAX_EVIDENCE = 3


def _result(rule: Rule, run_id: str, passed: bool,
            observed: float | None, message: str,
            evidence: list[dict] | None = None) -> CheckResult:
    return CheckResult(
        run_id=run_id,
        rule_id=rule.id,
        dataset=rule.dataset,
        rule_type=rule.rule_type,
        severity=rule.severity,
        passed=passed,
        observed=observed,
        threshold=rule.threshold,
        message=message,
        evidence=evidence or [],
        checked_at=time.time(),
    )


def _sample(rows: list[dict], predicate, limit: int = MAX_EVIDENCE):
    return [dict(r) for r in rows if predicate(r)][:limit]


def _eval_completeness(rule, rows, profile, **kw) -> CheckResult:
    column = rule.column
    if profile is None or column not in profile.columns:
        return _result(rule, kw["run_id"], False, None,
                       f"completeness: column '{column}' not found")
    col: ColumnProfile = profile.columns[column]
    threshold = rule.threshold if rule.threshold is not None else 0.05
    passed = col.null_rate <= threshold
    evidence = _sample(rows, lambda r: r.get(column) is None) \
        if not passed else []
    result = _result(
        rule, kw["run_id"], passed, col.null_rate,
        f"completeness: '{column}' null rate {col.null_rate:.4f} "
        f"vs max {threshold:.4f}",
        evidence)
    result.threshold = threshold
    return result


def _eval_uniqueness(rule, rows, profile, **kw) -> CheckResult:
    column = rule.column
    if not rows:
        return _result(rule, kw["run_id"], False, None,
                       f"uniqueness: no rows in '{rule.dataset}'")
    if profile is None or column not in profile.columns:
        return _result(rule, kw["run_id"], False, None,
                       f"uniqueness: column '{column}' not found")
    col: ColumnProfile = profile.columns[column]
    dup_rate = 1.0 - (col.distinct_count / len(rows))
    threshold = rule.threshold if rule.threshold is not None else 0.0
    passed = dup_rate <= threshold
    seen: dict = {}
    evidence = []
    for row in rows:
        key = row.get(column)
        if key in seen and len(evidence) < MAX_EVIDENCE:
            evidence.append(dict(row))
        seen[key] = True
    result = _result(
        rule, kw["run_id"], passed, dup_rate,
        f"uniqueness: '{column}' duplicate rate {dup_rate:.4f} "
        f"vs max {threshold:.4f}",
        evidence)
    result.threshold = threshold
    return result


def _eval_validity(rule, rows, profile, **kw) -> CheckResult:
    column = rule.column
    if not rows:
        return _result(rule, kw["run_id"], False, None,
                       f"validity: no rows in '{rule.dataset}'")
    params = rule.params
    pattern = params.get("regex")
    enum = params.get("enum")
    minimum = params.get("min")
    maximum = params.get("max")
    if pattern is None and enum is None and minimum is None \
            and maximum is None:
        return _result(rule, kw["run_id"], False, None,
                       "validity: no regex, enum, min, or max given")
    compiled = re.compile(pattern) if pattern else None

    def _valid(value) -> bool:
        if value is None:
            return True  # nulls are completeness's job, not validity's
        if compiled is not None and not compiled.search(str(value)):
            return False
        if enum is not None and value not in enum:
            return False
        if minimum is not None:
            try:
                if float(value) < float(minimum):
                    return False
            except (TypeError, ValueError):
                return False
        if maximum is not None:
            try:
                if float(value) > float(maximum):
                    return False
            except (TypeError, ValueError):
                return False
        return True

    invalid = [r for r in rows if not _valid(r.get(column))]
    invalid_rate = len(invalid) / len(rows)
    threshold = rule.threshold if rule.threshold is not None else 0.0
    passed = invalid_rate <= threshold
    result = _result(
        rule, kw["run_id"], passed, invalid_rate,
        f"validity: '{column}' invalid rate {invalid_rate:.4f} "
        f"vs max {threshold:.4f} ({len(invalid)} bad rows)",
        [dict(r) for r in invalid[:MAX_EVIDENCE]])
    result.threshold = threshold
    return result


def _eval_freshness(rule, rows, profile, **kw) -> CheckResult:
    column = rule.column
    now = kw.get("now") or time.time()
    if not rows:
        return _result(rule, kw["run_id"], False, None,
                       f"freshness: no rows in '{rule.dataset}'")
    if profile is None or column not in profile.columns:
        return _result(rule, kw["run_id"], False, None,
                       f"freshness: column '{column}' not found")
    col: ColumnProfile = profile.columns[column]
    if col.max_value is None:
        return _result(rule, kw["run_id"], False, None,
                       f"freshness: no timestamps in '{column}'")
    age = now - float(col.max_value)
    threshold = rule.threshold
    if threshold is None:
        threshold = float(rule.params.get("max_age_seconds", 86400.0))
    passed = age <= threshold
    result = _result(
        rule, kw["run_id"], passed, age,
        f"freshness: '{column}' newest data is {age:.0f}s old "
        f"vs max {threshold:.0f}s",
        [])
    result.threshold = threshold
    return result


def _eval_volume(rule, rows, profile, **kw) -> CheckResult:
    count = len(rows)
    params = rule.params
    expected_min = params.get("expected_min")
    expected_max = params.get("expected_max")
    if expected_min is None and expected_max is None:
        return _result(rule, kw["run_id"], False, float(count),
                       "volume: no expected_min or expected_max given")
    lo_ok = expected_min is None or count >= expected_min
    hi_ok = expected_max is None or count <= expected_max
    passed = lo_ok and hi_ok
    band = f"[{expected_min}, {expected_max}]"
    return _result(
        rule, kw["run_id"], passed, float(count),
        f"volume: {count} rows, expected band {band}",
        [])


def _eval_referential(rule, rows, profile, **kw) -> CheckResult:
    column = rule.column
    params = rule.params
    parent_dataset = params.get("parent_dataset")
    parent_column = params.get("parent_column")
    if not parent_dataset or not parent_column:
        return _result(rule, kw["run_id"], False, None,
                       "referential_integrity: parent_dataset and "
                       "parent_column are required")
    parents: dict = kw.get("parents") or {}
    parent_rows = parents.get(parent_dataset)
    if parent_rows is None:
        return _result(rule, kw["run_id"], False, None,
                       f"referential_integrity: parent dataset "
                       f"'{parent_dataset}' not available")
    parent_keys = {r.get(parent_column) for r in parent_rows}
    keys = [r.get(column) for r in rows if r.get(column) is not None]
    if not keys:
        return _result(rule, kw["run_id"], True, 1.0,
                       f"referential_integrity: no non-null keys in "
                       f"'{column}' to check")
    covered = sum(1 for k in keys if k in parent_keys)
    coverage = covered / len(keys)
    threshold = rule.threshold if rule.threshold is not None else 1.0
    passed = coverage >= threshold
    orphans = [r for r in rows
               if r.get(column) is not None
               and r.get(column) not in parent_keys][:MAX_EVIDENCE]
    result = _result(
        rule, kw["run_id"], passed, coverage,
        f"referential_integrity: '{column}' coverage {coverage:.4f} "
        f"vs min {threshold:.4f} ({len(keys) - covered} orphans)",
        [dict(r) for r in orphans])
    result.threshold = threshold
    return result


def _eval_consistency(rule, rows, profile, **kw) -> CheckResult:
    params = rule.params
    left = params.get("left")
    op = params.get("op", "product")
    right_a = params.get("right_a")
    right_b = params.get("right_b")
    tolerance = float(params.get("tolerance", 0.01))
    if not left or not right_a or not right_b:
        return _result(rule, kw["run_id"], False, None,
                       "consistency: left, right_a, and right_b required")
    if not rows:
        return _result(rule, kw["run_id"], False, None,
                       f"consistency: no rows in '{rule.dataset}'")

    def _holds(row) -> bool:
        try:
            actual = float(row.get(left))
            a = float(row.get(right_a))
            b = float(row.get(right_b))
        except (TypeError, ValueError):
            return False
        if op == "product":
            expected = a * b
        elif op == "sum":
            expected = a + b
        elif op == "difference":
            expected = a - b
        else:
            return False
        return abs(actual - expected) <= tolerance + 1e-9

    bad = [r for r in rows if not _holds(r)]
    hold_rate = 1.0 - (len(bad) / len(rows))
    threshold = rule.threshold if rule.threshold is not None else 1.0
    passed = hold_rate >= threshold
    result = _result(
        rule, kw["run_id"], passed, hold_rate,
        f"consistency: '{left} == {right_a} {op} {right_b}' holds for "
        f"{hold_rate:.4f} of rows vs min {threshold:.4f} "
        f"({len(bad)} violations)",
        [dict(r) for r in bad[:MAX_EVIDENCE]])
    result.threshold = threshold
    return result


_EVALUATORS = {
    "completeness": _eval_completeness,
    "uniqueness": _eval_uniqueness,
    "validity": _eval_validity,
    "freshness": _eval_freshness,
    "volume": _eval_volume,
    "referential_integrity": _eval_referential,
    "consistency": _eval_consistency,
}


def evaluate_rule(rule: Rule, rows: list[dict],
                  profile: DatasetProfile | None,
                  run_id: str = "",
                  now: float | None = None,
                  parents: dict[str, list[dict]] | None = None
                  ) -> CheckResult:
    """Evaluate one rule against a snapshot; never raises for bad data.

    A rule with a missing column, missing parent, or missing params
    fails with a clear message instead of crashing the scan.
    """
    evaluator = _EVALUATORS.get(rule.rule_type)
    if evaluator is None:
        return _result(rule, run_id, False, None,
                       f"unknown rule type: {rule.rule_type}")
    return evaluator(rule, rows, profile, run_id=run_id, now=now,
                     parents=parents)
