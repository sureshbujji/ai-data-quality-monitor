"""End-to-end demo (fictional Fernwood Retail data, temp dir only).

Seeds the four Fernwood datasets, registers rules, then runs scans
that show the platform working:

1. ``orders`` — clean scan, score 100.
2. ``inventory`` — staged stale (10 days old): freshness fails
   (critical), an incident opens, score drops.
3. ``orders`` — staged with 5 duplicate order ids: uniqueness fails
   (critical), a second incident opens.
4. ``orders`` — after 8 baseline scans, a shrunken 12-row snapshot:
   the volume rule fails and the anomaly detector fires on the
   row-count drop.
5. Incident lifecycle: acknowledge + resolve (with a note) the
   inventory incident; resolving without a note is refused.
"""

from __future__ import annotations

import tempfile

from .alerts import default_alert_rules
from .config import Config
from .engine import latest_score, run_scan
from .errors import ApprovalError
from .incidents import IncidentManager
from .sources import FAKE_NOW, FakeSourceProvider
from .store import DataQualityStore
from .types import Dataset, Rule

NOW = FAKE_NOW


def _register(store: DataQualityStore) -> None:
    datasets = [
        Dataset(name="orders", description="Fernwood Retail orders",
                owner="data-platform", source_kind="fake",
                source_ref="orders"),
        Dataset(name="customers",
                description="Fernwood Retail customers",
                owner="data-platform", source_kind="fake",
                source_ref="customers"),
        Dataset(name="payments",
                description="Fernwood Retail payments",
                owner="data-platform", source_kind="fake",
                source_ref="payments"),
        Dataset(name="inventory",
                description="Fernwood Retail inventory levels",
                owner="data-platform", source_kind="fake",
                source_ref="inventory"),
    ]
    for dataset in datasets:
        store.register_dataset(dataset, actor="demo")


def _add_rules(store: DataQualityStore) -> None:
    rules = [
        Rule(dataset="orders", rule_type="completeness",
             column="customer_id", severity="warning", threshold=0.02,
             owner="data-platform",
             description="Every order must have a customer"),
        Rule(dataset="orders", rule_type="uniqueness", column="order_id",
             severity="critical", threshold=0.0, owner="data-platform",
             description="order_id must be unique"),
        Rule(dataset="orders", rule_type="freshness", column="order_ts",
             severity="critical", threshold=86400.0,
             owner="data-platform",
             description="Orders must be less than a day old"),
        Rule(dataset="orders", rule_type="volume", severity="warning",
             params={"expected_min": 50, "expected_max": 500},
             owner="data-platform",
             description="Orders volume should stay in band"),
        Rule(dataset="orders", rule_type="consistency", severity="critical",
             threshold=1.0,
             params={"left": "total", "op": "product",
                     "right_a": "qty", "right_b": "unit_price",
                     "tolerance": 0.01},
             owner="data-platform",
             description="total must equal qty * unit_price"),
        Rule(dataset="orders", rule_type="referential_integrity",
             column="customer_id", severity="warning", threshold=1.0,
             params={"parent_dataset": "customers",
                     "parent_column": "customer_id"},
             owner="data-platform",
             description="Orders must reference known customers"),
        Rule(dataset="customers", rule_type="uniqueness",
             column="customer_id", severity="critical", threshold=0.0,
             owner="data-platform",
             description="customer_id must be unique"),
        Rule(dataset="customers", rule_type="validity", column="email",
             severity="warning", threshold=0.0,
             params={"regex": r"^[^@\s]+@[^@\s]+\.[^@\s]+$"},
             owner="data-platform",
             description="Customer emails must be well-formed"),
        Rule(dataset="payments", rule_type="validity", column="method",
             severity="warning", threshold=0.0,
             params={"enum": ["card", "bank_transfer", "wallet", "cod"]},
             owner="data-platform",
             description="Payment method must be a known value"),
        Rule(dataset="payments", rule_type="referential_integrity",
             column="order_id", severity="warning", threshold=1.0,
             params={"parent_dataset": "orders",
                     "parent_column": "order_id"},
             owner="data-platform",
             description="Payments must reference known orders"),
        Rule(dataset="inventory", rule_type="freshness",
             column="updated_ts", severity="critical", threshold=86400.0,
             owner="data-platform",
             description="Inventory must be updated daily"),
        Rule(dataset="inventory", rule_type="completeness",
             column="qty_on_hand", severity="warning", threshold=0.02,
             owner="data-platform",
             description="Inventory rows must have a quantity"),
    ]
    for rule in rules:
        store.add_rule(rule, actor="demo")
    for name in ("orders", "customers", "payments", "inventory"):
        for alert_rule in default_alert_rules(name):
            store.add_alert_rule(alert_rule)


def _summarise(run) -> str:
    failed = [r for r in run.results if not r.passed]
    parts = [f"score {run.score:.0f}", f"status {run.status}",
             f"{len(run.results)} checks"]
    if failed:
        parts.append("failures: " + "; ".join(
            f"{r.rule_type}({r.severity})" for r in failed))
    if run.anomalies:
        parts.append("anomalies: " + "; ".join(
            f"{a.metric} z={a.z_score:.2f}" for a in run.anomalies))
    return ", ".join(parts)


def run_demo() -> int:
    with tempfile.TemporaryDirectory(prefix="dq-demo-") as tmpdir:
        config = Config(data_dir=tmpdir)
        store = DataQualityStore(config)
        provider = FakeSourceProvider(now=NOW)
        _register(store)
        _add_rules(store)

        print("== ai-data-quality-monitor demo (Fernwood Retail) ==")
        print(f"state dir: {tmpdir} (temp, removed afterwards)\n")

        # 1. Clean orders scan.
        run = run_scan(store, provider, "orders", now=NOW, actor="demo")
        print(f"[1] orders (clean)      -> {_summarise(run)}")

        # 2. Stale inventory: freshness fails, incident opens.
        provider.set_dataset("inventory", provider.stale_inventory())
        run = run_scan(store, provider, "inventory", now=NOW, actor="demo")
        print(f"[2] inventory (stale)   -> {_summarise(run)}")

        # 3. Duplicate order ids: uniqueness fails, incident opens.
        provider.set_dataset("orders", provider.duplicate_orders(5))
        run = run_scan(store, provider, "orders", now=NOW, actor="demo")
        print(f"[3] orders (duplicates) -> {_summarise(run)}")

        # 4. Volume drop: restore clean orders, build 8 baseline runs,
        #    then scan a shrunken snapshot — anomaly detector fires.
        provider.set_dataset("orders", provider.get_rows("orders")[:120])
        # get_rows returns the (now duplicated) snapshot; rebuild clean:
        provider = FakeSourceProvider(now=NOW)
        provider.set_dataset("inventory", provider.stale_inventory())
        for _ in range(8):
            run_scan(store, provider, "orders", now=NOW, actor="demo")
        provider.set_dataset("orders", provider.shrunken_orders(12))
        run = run_scan(store, provider, "orders", now=NOW, actor="demo")
        print(f"[4] orders (volume drop)-> {_summarise(run)}")

        # 5. Scores + incident lifecycle.
        print()
        for name in ("orders", "customers", "payments", "inventory"):
            score = latest_score(store, name)
            if score is not None:
                print(f"score {name:10s} {score.score:5.1f} "
                      f"(trend: {[round(t['score']) for t in score.trend]})")

        incidents = IncidentManager(store)
        open_incidents = incidents.list_incidents(status="open")
        print(f"\nopen incidents: {len(open_incidents)}")
        for incident in open_incidents:
            print(f"  - {incident.id} {incident.dataset}: "
                  f"{incident.title}")
            print(f"    remediation: {incident.remediation[0]}")

        target = next((i for i in open_incidents
                       if i.dataset == "inventory"), None)
        if target is not None:
            try:
                incidents.resolve(target.id, actor="demo", note="")
            except ApprovalError as exc:
                print(f"\nresolve without a note refused: {exc}")
            incidents.acknowledge(target.id, actor="demo")
            resolved = incidents.resolve(
                target.id, actor="demo",
                note="Pipeline rerun completed; inventory refreshed.")
            print(f"incident {resolved.id} -> {resolved.status} "
                  f"(note: {resolved.resolution_note!r})")

        stats = store.stats()
        print(f"\nstats: {stats['datasets']} datasets, "
              f"{stats['rules']} rules, {stats['runs']} runs, "
              f"{stats['incidents']} incidents, "
              f"{stats['alerts']} alerts fired, "
              f"{len(store.read_audit())} audit entries")
        print("Nothing was written outside the temp dir.")
    return 0
