"""Golden eval for ai-data-quality-monitor.

10 deterministic cases, each with an explicit expected outcome.
Run: ``python3 eval/golden_eval.py`` (or ``python -m dataquality eval``).
Exit code 0 only if every case passes.
"""

from __future__ import annotations

import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from dataquality.alerts import AlertManager, default_alert_rules  # noqa: E402
from dataquality.anomaly import detect_anomaly  # noqa: E402
from dataquality.config import Config  # noqa: E402
from dataquality.engine import run_scan  # noqa: E402
from dataquality.errors import ApprovalError  # noqa: E402
from dataquality.incidents import IncidentManager  # noqa: E402
from dataquality.scoring import compute_score  # noqa: E402
from dataquality.sources import FAKE_NOW, FakeSourceProvider  # noqa: E402
from dataquality.store import DataQualityStore  # noqa: E402
from dataquality.types import Dataset, Rule  # noqa: E402

NOW = FAKE_NOW


def _setup(tmpdir: str):
    config = Config(data_dir=tmpdir)
    store = DataQualityStore(config)
    provider = FakeSourceProvider(now=NOW)
    for name in ("orders", "customers", "payments", "inventory"):
        store.register_dataset(
            Dataset(name=name, source_kind="fake", source_ref=name),
            actor="eval")
    return store, provider


def _add_rule(store, **kwargs):
    rule = Rule(**kwargs)
    store.add_rule(rule, actor="eval")
    return rule


def case_freshness_fires_on_stale() -> str:
    with tempfile.TemporaryDirectory() as tmpdir:
        store, provider = _setup(tmpdir)
        _add_rule(store, dataset="inventory", rule_type="freshness",
                  column="updated_ts", severity="critical",
                  threshold=86400.0)
        provider.set_dataset("inventory", provider.stale_inventory())
        run = run_scan(store, provider, "inventory", now=NOW, actor="eval")
        failed = [r for r in run.results if not r.passed]
        assert len(failed) == 1, f"expected 1 failure, got {len(failed)}"
        assert failed[0].observed == 10 * 86400, \
            f"observed age {failed[0].observed}"
        return f"freshness failed, age {failed[0].observed:.0f}s"


def case_freshness_passes_on_fresh() -> str:
    with tempfile.TemporaryDirectory() as tmpdir:
        store, provider = _setup(tmpdir)
        _add_rule(store, dataset="orders", rule_type="freshness",
                  column="order_ts", severity="critical",
                  threshold=7 * 86400.0)
        run = run_scan(store, provider, "orders", now=NOW, actor="eval")
        assert run.status == "pass", f"status {run.status}"
        return f"freshness passed, score {run.score:.0f}"


def case_uniqueness_catches_duplicates() -> str:
    with tempfile.TemporaryDirectory() as tmpdir:
        store, provider = _setup(tmpdir)
        _add_rule(store, dataset="orders", rule_type="uniqueness",
                  column="order_id", severity="critical", threshold=0.0)
        provider.set_dataset("orders", provider.duplicate_orders(5))
        run = run_scan(store, provider, "orders", now=NOW, actor="eval")
        failed = [r for r in run.results if not r.passed]
        assert len(failed) == 1
        assert abs(failed[0].observed - 5 / 125) < 1e-9, \
            f"dup rate {failed[0].observed}"
        assert len(failed[0].evidence) == 3
        return f"dup rate {failed[0].observed:.4f}, 3 evidence rows"


def case_validity_catches_bad_enum() -> str:
    with tempfile.TemporaryDirectory() as tmpdir:
        store, provider = _setup(tmpdir)
        _add_rule(store, dataset="payments", rule_type="validity",
                  column="method", severity="warning", threshold=0.0,
                  params={"enum": ["card", "bank_transfer", "wallet",
                                   "cod"]})
        rows = provider.get_rows("payments")
        rows[0]["method"] = "barter"
        rows[1]["method"] = "barter"
        provider.set_dataset("payments", rows)
        run = run_scan(store, provider, "payments", now=NOW, actor="eval")
        failed = [r for r in run.results if not r.passed]
        assert len(failed) == 1
        assert abs(failed[0].observed - 2 / 110) < 1e-9
        return f"invalid rate {failed[0].observed:.4f} (2 bad rows)"


def case_referential_catches_orphans() -> str:
    with tempfile.TemporaryDirectory() as tmpdir:
        store, provider = _setup(tmpdir)
        _add_rule(store, dataset="orders",
                  rule_type="referential_integrity", column="customer_id",
                  severity="warning", threshold=1.0,
                  params={"parent_dataset": "customers",
                          "parent_column": "customer_id"})
        rows = provider.get_rows("orders")
        rows[0]["customer_id"] = "CUST-9999"
        rows[1]["customer_id"] = "CUST-9998"
        provider.set_dataset("orders", rows)
        run = run_scan(store, provider, "orders", now=NOW, actor="eval")
        failed = [r for r in run.results if not r.passed]
        assert len(failed) == 1
        assert abs(failed[0].observed - 118 / 120) < 1e-9, \
            f"coverage {failed[0].observed}"
        return f"coverage {failed[0].observed:.4f} (2 orphans)"


def case_consistency_catches_bad_total() -> str:
    with tempfile.TemporaryDirectory() as tmpdir:
        store, provider = _setup(tmpdir)
        _add_rule(store, dataset="orders", rule_type="consistency",
                  severity="critical", threshold=1.0,
                  params={"left": "total", "op": "product",
                          "right_a": "qty", "right_b": "unit_price",
                          "tolerance": 0.01})
        rows = provider.get_rows("orders")
        rows[0]["total"] = 99999.99
        provider.set_dataset("orders", rows)
        run = run_scan(store, provider, "orders", now=NOW, actor="eval")
        failed = [r for r in run.results if not r.passed]
        assert len(failed) == 1
        assert abs(failed[0].observed - 119 / 120) < 1e-9
        return f"hold rate {failed[0].observed:.4f} (1 violation)"


def case_anomaly_fires_on_volume_drop() -> str:
    history = [120.0, 121.0, 119.0, 120.0, 122.0, 118.0, 120.0, 121.0]
    result = detect_anomaly(history, 12.0, metric="row_count:orders")
    assert result.is_anomaly, f"expected anomaly, z={result.z_score}"
    assert abs(result.z_score) > 3.0
    return f"volume drop fired, z={result.z_score:.2f}"


def case_anomaly_quiet_on_stable_series() -> str:
    history = [120.0, 121.0, 119.0, 120.0, 122.0, 118.0, 120.0, 121.0]
    result = detect_anomaly(history, 120.0, metric="row_count:orders")
    assert not result.is_anomaly, f"unexpected anomaly, z={result.z_score}"
    # Flat series must not divide by zero or fire spuriously.
    flat = detect_anomaly([100.0] * 8, 100.0, metric="row_count:flat")
    assert not flat.is_anomaly
    flat_jump = detect_anomaly([100.0] * 8, 200.0, metric="row_count:flat")
    assert flat_jump.is_anomaly, "flat series + 2x jump should fire"
    return f"stable quiet (z={result.z_score:.2f}); flat-series guards ok"


def case_score_math() -> str:
    from dataquality.types import CheckResult
    clean, _ = compute_score([CheckResult(passed=True),
                              CheckResult(passed=True)])
    assert clean == 100.0, f"clean score {clean}"
    mixed, breakdown = compute_score([
        CheckResult(passed=False, severity="critical"),
        CheckResult(passed=False, severity="warning"),
        CheckResult(passed=False, severity="info"),
        CheckResult(passed=True),
    ])
    assert mixed == 100 - 25 - 10 - 3, f"mixed score {mixed}"
    assert breakdown["by_severity"] == {"critical": 1, "warning": 1,
                                        "info": 1}
    return f"clean 100.0, mixed {mixed:.1f} (25+10+3 deducted)"


def case_incident_resolution_gate() -> str:
    with tempfile.TemporaryDirectory() as tmpdir:
        store, provider = _setup(tmpdir)
        _add_rule(store, dataset="inventory", rule_type="freshness",
                  column="updated_ts", severity="critical",
                  threshold=86400.0)
        for rule in default_alert_rules("inventory"):
            store.add_alert_rule(rule)
        provider.set_dataset("inventory", provider.stale_inventory())
        run = run_scan(store, provider, "inventory", now=NOW, actor="eval")
        assert run.critical_failures, "expected a critical failure"
        manager = IncidentManager(store)
        incidents = manager.list_incidents(status="open")
        assert len(incidents) == 1, f"{len(incidents)} open incidents"
        incident = incidents[0]
        try:
            manager.resolve(incident.id, actor="eval", note="")
            raise AssertionError("resolve without a note must fail")
        except ApprovalError:
            pass
        try:
            manager.resolve(incident.id, actor="eval", note=None)
            raise AssertionError("resolve with None note must fail")
        except ApprovalError:
            pass
        manager.acknowledge(incident.id, actor="eval")
        resolved = manager.resolve(incident.id, actor="eval",
                                   note="Pipeline rerun fixed freshness.")
        assert resolved.status == "resolved"
        assert resolved.resolution_note.startswith("Pipeline rerun")
        audit = store.read_audit()
        actions = [e["action"] for e in audit]
        assert "incident.resolved" in actions
        assert "incident.opened" in actions
        # Re-scanning the same stale data must not open a duplicate
        # while one is open — but this one is resolved, so a new run
        # opens exactly one fresh incident.
        run_scan(store, provider, "inventory", now=NOW, actor="eval")
        assert len(manager.list_incidents(status="open")) == 1
        return ("gate held (empty/None note refused), resolution "
                "recorded in audit, no duplicate incident")


CASES = [
    ("Freshness fires on stale data", case_freshness_fires_on_stale),
    ("Freshness passes on fresh data", case_freshness_passes_on_fresh),
    ("Uniqueness catches duplicate keys",
     case_uniqueness_catches_duplicates),
    ("Validity catches bad enum value", case_validity_catches_bad_enum),
    ("Referential integrity catches orphan FKs",
     case_referential_catches_orphans),
    ("Consistency catches total != qty*price",
     case_consistency_catches_bad_total),
    ("Anomaly fires on volume drop", case_anomaly_fires_on_volume_drop),
    ("Anomaly quiet on stable series", case_anomaly_quiet_on_stable_series),
    ("Score math (100 clean, drops with failures)", case_score_math),
    ("Incident gate (note required, recorded in audit)",
     case_incident_resolution_gate),
]


def main() -> int:
    print("ai-data-quality-monitor golden eval")
    passed = 0
    for name, fn in CASES:
        try:
            detail = fn()
        except Exception as exc:  # noqa: BLE001 - eval must report, not crash
            print(f"FAIL  {name}: {exc}")
            continue
        passed += 1
        print(f"PASS  {name} — {detail}")
    print(f"\n{passed}/{len(CASES)} cases passed")
    return 0 if passed == len(CASES) else 1


if __name__ == "__main__":
    sys.exit(main())
