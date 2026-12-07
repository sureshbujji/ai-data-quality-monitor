"""Dataset sources.

A ``SourceProvider`` supplies row snapshots for a named dataset. The
deterministic ``FakeSourceProvider`` serves fictional Fernwood Retail
data for tests and the demo; CSV and JSON file adapters let real files
be registered as datasets.
"""

from __future__ import annotations

import csv
import json
import os
import random
from typing import Protocol

from .errors import NotFoundError

# Fixed "now" for deterministic fake data: 2026-11-19 09:17 PT.
FAKE_NOW = 1794567420.0

REGIONS = ["north", "south", "east", "west"]
STATUSES = ["pending", "shipped", "delivered", "cancelled"]
PAYMENT_METHODS = ["card", "bank_transfer", "wallet", "cod"]
COUNTRIES = ["US", "CA", "GB", "IN", "AU"]
TIERS = ["bronze", "silver", "gold", "platinum"]
WAREHOUSES = ["WH-01", "WH-02", "WH-03"]


class SourceProvider(Protocol):
    """Supplies row snapshots for named datasets."""

    def list_datasets(self) -> list[str]:
        ...

    def get_rows(self, name: str) -> list[dict]:
        ...


def _fernwood_orders(rng: random.Random, n: int = 120,
                     now: float = FAKE_NOW) -> list[dict]:
    rows = []
    for i in range(n):
        qty = rng.randint(1, 8)
        price = round(rng.uniform(9.99, 249.99), 2)
        rows.append({
            "order_id": f"ORD-{10000 + i}",
            "customer_id": f"CUST-{1000 + rng.randint(0, 59)}",
            "order_ts": now - rng.randint(0, 6 * 86400),
            "qty": qty,
            "unit_price": price,
            "total": round(qty * price, 2),
            "status": rng.choice(STATUSES),
            "region": rng.choice(REGIONS),
        })
    return rows


def _fernwood_customers(rng: random.Random, n: int = 60,
                        now: float = FAKE_NOW) -> list[dict]:
    rows = []
    for i in range(n):
        rows.append({
            "customer_id": f"CUST-{1000 + i}",
            "name": f"Customer {1000 + i}",
            "email": f"customer{1000 + i}@fernwood.example",
            "signup_ts": now - rng.randint(30 * 86400, 900 * 86400),
            "country": rng.choice(COUNTRIES),
            "tier": rng.choice(TIERS),
        })
    return rows


def _fernwood_payments(rng: random.Random, n: int = 110,
                       now: float = FAKE_NOW) -> list[dict]:
    rows = []
    for i in range(n):
        rows.append({
            "payment_id": f"PAY-{20000 + i}",
            "order_id": f"ORD-{10000 + rng.randint(0, 119)}",
            "amount": round(rng.uniform(9.99, 1200.00), 2),
            "method": rng.choice(PAYMENT_METHODS),
            "paid_ts": now - rng.randint(0, 6 * 86400),
            "status": rng.choice(["succeeded", "succeeded", "succeeded",
                                  "failed", "refunded"]),
        })
    return rows


def _fernwood_inventory(rng: random.Random, n: int = 40,
                        now: float = FAKE_NOW) -> list[dict]:
    rows = []
    for i in range(n):
        rows.append({
            "sku": f"SKU-{3000 + i}",
            "warehouse": rng.choice(WAREHOUSES),
            "qty_on_hand": rng.randint(0, 500),
            "reorder_level": rng.choice([10, 25, 50]),
            "updated_ts": now - rng.randint(0, 3 * 86400),
        })
    return rows


class FakeSourceProvider:
    """Deterministic fictional Fernwood Retail datasets.

    ``set_dataset`` overrides one dataset's rows (used by the demo
    to stage stale / duplicate / shrunken snapshots).
    """

    def __init__(self, seed: int = 42, now: float = FAKE_NOW) -> None:
        self.seed = seed
        self.now = now
        rng = random.Random(seed)
        self._datasets: dict[str, list[dict]] = {
            "orders": _fernwood_orders(rng, now=now),
            "customers": _fernwood_customers(rng, now=now),
            "payments": _fernwood_payments(rng, now=now),
            "inventory": _fernwood_inventory(rng, now=now),
        }

    def list_datasets(self) -> list[str]:
        return sorted(self._datasets)

    def get_rows(self, name: str) -> list[dict]:
        if name not in self._datasets:
            raise NotFoundError(f"unknown dataset: {name}")
        return [dict(row) for row in self._datasets[name]]

    def set_dataset(self, name: str, rows: list[dict]) -> None:
        self._datasets[name] = [dict(row) for row in rows]

    def stale_inventory(self, age_seconds: float = 10 * 86400) -> list[dict]:
        """Inventory whose newest update is ``age_seconds`` old."""
        rows = self.get_rows("inventory")
        for row in rows:
            row["updated_ts"] = self.now - age_seconds
        return rows

    def duplicate_orders(self, dup_count: int = 5) -> list[dict]:
        """Orders with ``dup_count`` rows sharing an order_id."""
        rows = self.get_rows("orders")
        for i in range(dup_count):
            copy = dict(rows[i])
            rows.append(copy)
        return rows

    def shrunken_orders(self, n: int = 12) -> list[dict]:
        """A much smaller orders snapshot (volume-drop scenario),
        taken from the most recent rows so freshness still passes."""
        rows = sorted(self.get_rows("orders"),
                      key=lambda r: r["order_ts"], reverse=True)
        return rows[:n]


def _coerce_value(raw: str):
    """Best-effort typed coercion for CSV/JSON-adjacent values."""
    if raw is None or raw == "":
        return None
    lowered = raw.strip().lower()
    if lowered in ("true", "false"):
        return lowered == "true"
    try:
        return int(raw)
    except (TypeError, ValueError):
        pass
    try:
        return float(raw)
    except (TypeError, ValueError):
        pass
    return raw


class CsvFileProvider:
    """Every ``*.csv`` file in a directory is a dataset."""

    def __init__(self, directory: str) -> None:
        self.directory = directory

    def list_datasets(self) -> list[str]:
        names = []
        for entry in sorted(os.listdir(self.directory)):
            if entry.endswith(".csv"):
                names.append(entry[:-4])
        return names

    def get_rows(self, name: str) -> list[dict]:
        path = os.path.join(self.directory, f"{name}.csv")
        if not os.path.exists(path):
            raise NotFoundError(f"unknown dataset: {name} ({path})")
        with open(path, "r", encoding="utf-8", newline="") as fh:
            reader = csv.DictReader(fh)
            return [{k: _coerce_value(v) for k, v in row.items()}
                    for row in reader]


class JsonFileProvider:
    """Every ``*.json`` file in a directory is a dataset (a list of rows,
    or an object with a ``rows`` key)."""

    def __init__(self, directory: str) -> None:
        self.directory = directory

    def list_datasets(self) -> list[str]:
        names = []
        for entry in sorted(os.listdir(self.directory)):
            if entry.endswith(".json"):
                names.append(entry[:-5])
        return names

    def get_rows(self, name: str) -> list[dict]:
        path = os.path.join(self.directory, f"{name}.json")
        if not os.path.exists(path):
            raise NotFoundError(f"unknown dataset: {name} ({path})")
        with open(path, "r", encoding="utf-8") as fh:
            payload = json.load(fh)
        rows = payload["rows"] if isinstance(payload, dict) else payload
        if not isinstance(rows, list):
            raise ValueError(f"dataset {name}: expected a list of rows")
        return [dict(row) for row in rows]


class FileSourceProvider:
    """CSV + JSON adapters over one directory (csv wins on collision)."""

    def __init__(self, directory: str) -> None:
        self.csv = CsvFileProvider(directory)
        self.json = JsonFileProvider(directory)

    def list_datasets(self) -> list[str]:
        names = set(self.csv.list_datasets()) | set(self.json.list_datasets())
        return sorted(names)

    def get_rows(self, name: str) -> list[dict]:
        if name in self.csv.list_datasets():
            return self.csv.get_rows(name)
        if name in self.json.list_datasets():
            return self.json.get_rows(name)
        raise NotFoundError(f"unknown dataset: {name}")
