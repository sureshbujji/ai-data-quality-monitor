"""Configuration for the data-quality monitor.

Precedence (lowest to highest): defaults < JSON config file <
environment variables prefixed ``AI_DATA_QUALITY_`` < explicit
keyword arguments. The data directory is only ever set explicitly
(via ``data_dir`` or the env var) — there is no implicit discovery.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass


@dataclass
class Config:
    # Where state lives: ``<data_dir>/state.json`` (atomic JSON) and
    # ``<data_dir>/audit.jsonl`` (append-only audit log).
    data_dir: str = "dataquality-data"

    # Freshness rule default: a dataset whose newest timestamp is
    # older than this many seconds is stale.
    freshness_max_age_seconds: float = 86400.0

    # Anomaly detection: z-score beyond this threshold fires, once at
    # least ``anomaly_min_history`` points exist.
    anomaly_z_threshold: float = 3.0
    anomaly_min_history: int = 7

    # Alerting: the same alert rule may not re-fire within this many
    # seconds of its previous firing.
    alert_cooldown_seconds: float = 3600.0

    # Scoring penalties per failing rule, by severity.
    score_critical_penalty: float = 25.0
    score_warning_penalty: float = 10.0
    score_info_penalty: float = 3.0

    # HTTP API bind address.
    api_host: str = "127.0.0.1"
    api_port: int = 8766

    @classmethod
    def from_file(cls, path: str) -> "Config":
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict):
            raise ValueError("config file must contain a JSON object")
        known = set(cls.__dataclass_fields__)
        unknown = sorted(set(data) - known)
        if unknown:
            raise ValueError(f"unknown config keys: {', '.join(unknown)}")
        return cls(**data)

    @classmethod
    def from_env(cls, base: "Config | None" = None,
                 overrides: dict | None = None) -> "Config":
        """Build a config from ``base``, then env vars, then kwargs.

        ``overrides`` (explicit keyword arguments) always win.
        """
        cfg = base or cls()
        prefix = "AI_DATA_QUALITY_"
        for key, value in os.environ.items():
            if not key.startswith(prefix):
                continue
            name = key[len(prefix):].lower()
            if name not in cls.__dataclass_fields__:
                continue
            current = getattr(cfg, name)
            if isinstance(current, bool):
                parsed: object = value.strip().lower() in ("1", "true", "yes")
            elif isinstance(current, int):
                parsed = int(value)
            elif isinstance(current, float):
                parsed = float(value)
            else:
                parsed = value
            setattr(cfg, name, parsed)
        for name, value in (overrides or {}).items():
            if name not in cls.__dataclass_fields__:
                raise ValueError(f"unknown config key: {name}")
            if value is not None:
                setattr(cfg, name, value)
        return cfg

    @property
    def state_path(self) -> str:
        return os.path.join(self.data_dir, "state.json")

    @property
    def audit_path(self) -> str:
        return os.path.join(self.data_dir, "audit.jsonl")

    def to_dict(self) -> dict:
        return {name: getattr(self, name)
                for name in self.__dataclass_fields__}
