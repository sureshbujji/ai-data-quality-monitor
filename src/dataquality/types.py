"""Core dataclasses for the data-quality monitor.

Every record is JSON-serialisable via ``to_dict`` / ``from_dict`` so
the store can persist one atomic JSON document.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import asdict, dataclass, field

SEVERITIES = ("info", "warning", "critical")

RULE_TYPES = (
    "completeness",
    "uniqueness",
    "validity",
    "freshness",
    "volume",
    "referential_integrity",
    "consistency",
)

INCIDENT_STATUSES = ("open", "acknowledged", "resolved")

ALERT_CHANNELS = ("immediate", "digest")


def _new_id() -> str:
    return uuid.uuid4().hex[:12]


def _now() -> float:
    return time.time()


def _filter_fields(cls, data: dict) -> dict:
    known = set(cls.__dataclass_fields__)
    return {k: v for k, v in data.items() if k in known}


@dataclass
class Dataset:
    """A registered dataset: a named source of rows."""

    name: str
    description: str = ""
    owner: str = ""
    source_kind: str = "fake"  # fake | csv | json
    source_ref: str = ""  # provider key or file path
    columns: list[str] = field(default_factory=list)
    registered_at: float = field(default_factory=_now)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Dataset":
        return cls(**_filter_fields(cls, data))


@dataclass
class ColumnProfile:
    """Per-column statistics from one profiling pass."""

    column: str
    dtype: str  # numeric | string | timestamp | boolean | mixed
    row_count: int
    null_count: int
    null_rate: float
    distinct_count: int
    min_value: float | str | None = None
    max_value: float | str | None = None
    mean: float | None = None
    std: float | None = None
    top_values: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "ColumnProfile":
        return cls(**_filter_fields(cls, data))


@dataclass
class DatasetProfile:
    """Whole-dataset profile: one ColumnProfile per column."""

    dataset: str
    row_count: int
    duplicate_row_rate: float
    columns: dict[str, ColumnProfile] = field(default_factory=dict)
    generated_at: float = field(default_factory=_now)

    def to_dict(self) -> dict:
        data = asdict(self)
        return data

    @classmethod
    def from_dict(cls, data: dict) -> "DatasetProfile":
        data = dict(data)
        cols = data.get("columns") or {}
        data["columns"] = {k: ColumnProfile.from_dict(v)
                           for k, v in cols.items()}
        return cls(**_filter_fields(cls, data))


@dataclass
class Rule:
    """A data-quality rule evaluated on every scan of its dataset."""

    id: str = field(default_factory=_new_id)
    dataset: str = ""
    rule_type: str = "completeness"
    severity: str = "warning"
    column: str | None = None
    threshold: float | None = None
    params: dict = field(default_factory=dict)
    owner: str = ""
    description: str = ""
    enabled: bool = True
    created_at: float = field(default_factory=_now)

    def __post_init__(self) -> None:
        if self.rule_type not in RULE_TYPES:
            raise ValueError(f"unknown rule type: {self.rule_type}")
        if self.severity not in SEVERITIES:
            raise ValueError(f"unknown severity: {self.severity}")

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Rule":
        return cls(**_filter_fields(cls, data))


@dataclass
class CheckResult:
    """The outcome of evaluating one rule against one snapshot."""

    id: str = field(default_factory=_new_id)
    run_id: str = ""
    rule_id: str = ""
    dataset: str = ""
    rule_type: str = ""
    severity: str = "warning"
    passed: bool = True
    observed: float | None = None
    threshold: float | None = None
    message: str = ""
    evidence: list[dict] = field(default_factory=list)
    checked_at: float = field(default_factory=_now)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "CheckResult":
        return cls(**_filter_fields(cls, data))


@dataclass
class AnomalyResult:
    """One anomaly verdict for a metric value against its history."""

    metric: str
    value: float
    is_anomaly: bool
    z_score: float | None = None
    mean: float | None = None
    std: float | None = None
    method: str = "zscore"
    message: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "AnomalyResult":
        return cls(**_filter_fields(cls, data))


@dataclass
class Run:
    """One scan run over a dataset snapshot."""

    id: str = field(default_factory=_new_id)
    dataset: str = ""
    started_at: float = field(default_factory=_now)
    finished_at: float = field(default_factory=_now)
    row_count: int = 0
    results: list[CheckResult] = field(default_factory=list)
    anomalies: list[AnomalyResult] = field(default_factory=list)
    score: float = 100.0
    status: str = "pass"  # pass | warning | fail

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Run":
        data = dict(data)
        data["results"] = [CheckResult.from_dict(r)
                           for r in data.get("results") or []]
        data["anomalies"] = [AnomalyResult.from_dict(a)
                             for a in data.get("anomalies") or []]
        return cls(**_filter_fields(cls, data))

    @property
    def failures(self) -> list[CheckResult]:
        return [r for r in self.results if not r.passed]

    @property
    def critical_failures(self) -> list[CheckResult]:
        return [r for r in self.results
                if not r.passed and r.severity == "critical"]


@dataclass
class Incident:
    """An incident opened by a failed critical rule.

    Lifecycle: open -> acknowledged -> resolved. Resolution requires
    an explicit note — it is a deliberate human action, recorded in
    the audit log.
    """

    id: str = field(default_factory=_new_id)
    dataset: str = ""
    rule_id: str = ""
    title: str = ""
    severity: str = "critical"
    status: str = "open"
    opened_at: float = field(default_factory=_now)
    acknowledged_at: float | None = None
    acknowledged_by: str | None = None
    resolved_at: float | None = None
    resolved_by: str | None = None
    resolution_note: str | None = None
    remediation: list[str] = field(default_factory=list)
    run_id: str = ""
    check_result_id: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Incident":
        return cls(**_filter_fields(cls, data))


@dataclass
class AlertRule:
    """A rule that turns scan outcomes into alerts."""

    id: str = field(default_factory=_new_id)
    dataset: str = ""
    metric: str = "critical_failures"  # critical_failures | score_below | anomaly
    channel: str = "immediate"  # immediate | digest
    severity: str = "warning"
    threshold: float | None = None
    cooldown_seconds: float = 3600.0
    description: str = ""
    enabled: bool = True
    created_at: float = field(default_factory=_now)

    def __post_init__(self) -> None:
        if self.channel not in ALERT_CHANNELS:
            raise ValueError(f"unknown alert channel: {self.channel}")
        if self.severity not in SEVERITIES:
            raise ValueError(f"unknown severity: {self.severity}")

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "AlertRule":
        return cls(**_filter_fields(cls, data))


@dataclass
class Alert:
    """One fired alert."""

    id: str = field(default_factory=_new_id)
    alert_rule_id: str = ""
    dataset: str = ""
    channel: str = "immediate"
    severity: str = "warning"
    message: str = ""
    fired_at: float = field(default_factory=_now)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Alert":
        return cls(**_filter_fields(cls, data))


@dataclass
class QualityScore:
    """A dataset's quality score for one run, plus its trend."""

    dataset: str
    score: float
    run_id: str = ""
    computed_at: float = field(default_factory=_now)
    breakdown: dict = field(default_factory=dict)
    trend: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "QualityScore":
        return cls(**_filter_fields(cls, data))
