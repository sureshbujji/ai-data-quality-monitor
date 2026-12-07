"""Scan engine: one run over a dataset snapshot.

A run: fetch rows from the provider, profile them, evaluate every
enabled rule (with parent datasets available for referential checks),
detect anomalies against stored metric history, score the dataset,
persist the run, open incidents for critical failures, and evaluate
alert rules. Nothing here raises for bad data — a broken rule fails
its check with a message.
"""

from __future__ import annotations

import time

from .alerts import AlertManager
from .anomaly import detect_metric_anomalies
from .errors import NotFoundError
from .incidents import IncidentManager
from .profiler import profile_rows
from .rules import evaluate_rule
from .scoring import compute_score, score_trend
from .types import DatasetProfile, QualityScore, Run


def current_metrics(profile: DatasetProfile) -> dict[str, float]:
    """Metrics tracked in history for anomaly detection."""
    metrics = {"row_count": float(profile.row_count)}
    for column, col in profile.columns.items():
        metrics[f"null_rate:{column}"] = col.null_rate
    return metrics


def run_scan(store, provider, dataset_name: str,
             now: float | None = None, actor: str = "engine") -> Run:
    """Scan one dataset and persist the run. Returns the finished Run."""
    now = now if now is not None else time.time()
    dataset = store.get_dataset(dataset_name)
    if dataset is None:
        raise NotFoundError(f"dataset not registered: {dataset_name}")
    started = time.time()
    rows = provider.get_rows(dataset_name)
    profile = profile_rows(dataset_name, rows, now=now)

    # Parent datasets for referential-integrity rules.
    rules = store.list_rules(dataset=dataset_name, enabled_only=True)
    parent_names = {r.params.get("parent_dataset")
                    for r in rules
                    if r.rule_type == "referential_integrity"
                    and r.params.get("parent_dataset")}
    parents: dict[str, list[dict]] = {}
    for parent in parent_names:
        try:
            parents[parent] = provider.get_rows(parent)
        except Exception:
            parents[parent] = []

    run = Run(dataset=dataset_name, started_at=started)
    results = [evaluate_rule(rule, rows, profile, run_id=run.id,
                             now=now, parents=parents)
               for rule in rules]
    run.results = results
    run.row_count = len(rows)

    # Anomaly detection against stored history, then record today's
    # metrics so the next run has a longer baseline.
    history = store.get_metric_history(dataset_name)
    metrics = current_metrics(profile)
    run.anomalies = detect_metric_anomalies(
        history, metrics,
        z_threshold=store.config.anomaly_z_threshold,
        min_history=store.config.anomaly_min_history)
    for metric, value in metrics.items():
        store.append_metric(dataset_name, metric, value)

    penalties = {
        "critical": store.config.score_critical_penalty,
        "warning": store.config.score_warning_penalty,
        "info": store.config.score_info_penalty,
    }
    score, _breakdown = compute_score(results, penalties)
    run.score = score
    if run.critical_failures:
        run.status = "fail"
    elif run.failures:
        run.status = "warning"
    else:
        run.status = "pass"
    run.finished_at = time.time()
    store.record_run(run, actor=actor)

    incidents = IncidentManager(store)
    for result in run.critical_failures:
        incidents.open_for_failure(run, result, actor=actor)

    alerts = AlertManager(store)
    alerts.evaluate(run, now=now, actor=actor)
    return run


def latest_score(store, dataset_name: str) -> QualityScore | None:
    """The latest score for a dataset, with its trend across runs."""
    runs = store.list_runs(dataset=dataset_name)
    if not runs:
        return None
    latest = runs[-1]
    return QualityScore(
        dataset=dataset_name,
        score=latest.score,
        run_id=latest.id,
        computed_at=latest.finished_at,
        breakdown={},
        trend=score_trend(runs),
    )


def profile_dataset(store, provider, dataset_name: str,
                    now: float | None = None) -> DatasetProfile:
    """Profile a dataset snapshot without running rules."""
    rows = provider.get_rows(dataset_name)
    return profile_rows(dataset_name, rows, now=now)
