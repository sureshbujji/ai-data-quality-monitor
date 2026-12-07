"""Alerting: immediate alerts and digests, behind persisted cooldowns.

An alert rule watches one metric for one dataset (``critical_failures``,
``score_below``, or ``anomaly``). When it fires, the firing time is
persisted in the store, and the same rule cannot re-fire until its
cooldown has elapsed — so a flapping dataset does not spam.
"""

from __future__ import annotations

import time

from .errors import NotFoundError, ValidationError
from .types import Alert, AlertRule, Run

METRICS = ("critical_failures", "score_below", "anomaly")


def default_alert_rules(dataset: str,
                         cooldown_seconds: float = 3600.0
                         ) -> list[AlertRule]:
    """Sensible defaults for a dataset: immediate on any critical
    failure, digest when the score drops below 80."""
    return [
        AlertRule(
            dataset=dataset, metric="critical_failures",
            channel="immediate", severity="critical",
            threshold=0.0, cooldown_seconds=cooldown_seconds,
            description=f"Immediate alert on any critical failure in "
                        f"{dataset}"),
        AlertRule(
            dataset=dataset, metric="score_below",
            channel="digest", severity="warning",
            threshold=80.0, cooldown_seconds=cooldown_seconds,
            description=f"Digest alert when {dataset} score drops "
                        f"below 80"),
    ]


class AlertManager:
    """Evaluates alert rules against a finished run."""

    def __init__(self, store) -> None:
        self.store = store

    def add_rule(self, rule: AlertRule, actor: str = "cli") -> AlertRule:
        if rule.metric not in METRICS:
            raise ValidationError(f"unknown alert metric: {rule.metric}")
        self.store.add_alert_rule(rule)
        self.store.append_audit("alert_rule.added", actor, {
            "alert_rule_id": rule.id, "dataset": rule.dataset,
            "metric": rule.metric, "channel": rule.channel})
        return rule

    def _metric_value(self, rule: AlertRule, run: Run) -> float:
        if rule.metric == "critical_failures":
            return float(len(run.critical_failures))
        if rule.metric == "score_below":
            return float(run.score)
        if rule.metric == "anomaly":
            return float(len(run.anomalies))
        raise ValidationError(f"unknown alert metric: {rule.metric}")

    def _should_fire(self, rule: AlertRule, run: Run) -> bool:
        value = self._metric_value(rule, run)
        if rule.metric == "score_below":
            threshold = rule.threshold if rule.threshold is not None \
                else 80.0
            return value < threshold
        threshold = rule.threshold if rule.threshold is not None else 0.0
        return value > threshold

    def evaluate(self, run: Run, now: float | None = None,
                 actor: str = "engine") -> list[Alert]:
        """Fire alerts for ``run``; respects per-rule cooldowns."""
        now = now if now is not None else time.time()
        fired: list[Alert] = []
        for rule in self.store.list_alert_rules(dataset=run.dataset):
            if not rule.enabled or not self._should_fire(rule, run):
                continue
            last = self.store.alert_last_fired(rule.id)
            if last is not None and (now - last) < rule.cooldown_seconds:
                continue
            value = self._metric_value(rule, run)
            alert = Alert(
                alert_rule_id=rule.id,
                dataset=run.dataset,
                channel=rule.channel,
                severity=rule.severity,
                message=(f"{rule.metric}={value:g} on {run.dataset} "
                         f"(run {run.id}, score {run.score:.1f})"),
                fired_at=now,
            )
            self.store.add_alert(alert)
            self.store.set_alert_last_fired(rule.id, now)
            self.store.append_audit("alert.fired", actor, {
                "alert_id": alert.id, "alert_rule_id": rule.id,
                "dataset": run.dataset, "channel": rule.channel})
            fired.append(alert)
        return fired

    def list_alerts(self, dataset: str | None = None,
                    channel: str | None = None) -> list[Alert]:
        return self.store.list_alerts(dataset=dataset, channel=channel)

    def digest(self, dataset: str | None = None) -> list[Alert]:
        """All digest-channel alerts (the digest a human reviews)."""
        return self.list_alerts(dataset=dataset, channel="digest")
