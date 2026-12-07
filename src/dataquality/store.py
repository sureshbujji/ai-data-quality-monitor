"""Persistence: one atomic JSON document + an append-only audit log.

The store file holds datasets, rules, runs, incidents, alert rules,
alerts, alert cooldown state, and metric history. Saves go through a
temp file + ``os.replace`` so a crash mid-save cannot corrupt state.
The audit log is append-only JSONL: every registration, rule change,
scan, incident transition, and alert firing is recorded.
"""

from __future__ import annotations

import json
import os
import tempfile
import time

from .errors import NotFoundError
from .types import (Alert, AlertRule, Dataset, Incident, Rule, Run)


def _empty_state() -> dict:
    return {
        "datasets": {},
        "rules": [],
        "runs": [],
        "incidents": [],
        "alert_rules": [],
        "alerts": [],
        "alert_state": {},  # alert_rule_id -> last fired epoch
        "metric_history": {},  # dataset -> metric -> [values]
    }


class DataQualityStore:
    """File-backed store for the data-quality monitor."""

    def __init__(self, config) -> None:
        self.config = config
        self.state = _empty_state()
        self._load()

    # -- persistence -------------------------------------------------------
    def _load(self) -> None:
        path = self.config.state_path
        if not os.path.exists(path):
            return
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            merged = _empty_state()
            merged.update(data)
            self.state = merged

    def save(self) -> None:
        os.makedirs(self.config.data_dir, exist_ok=True)
        directory = os.path.dirname(self.config.state_path) or "."
        fd, tmp_path = tempfile.mkstemp(dir=directory, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(self.state, fh, indent=2, sort_keys=True,
                          default=str)
            os.replace(tmp_path, self.config.state_path)
        except BaseException:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise

    def append_audit(self, action: str, actor: str,
                     details: dict | None = None) -> dict:
        os.makedirs(self.config.data_dir, exist_ok=True)
        entry = {"ts": time.time(), "action": action, "actor": actor,
                 "details": details or {}}
        with open(self.config.audit_path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, sort_keys=True) + "\n")
        return entry

    def read_audit(self, limit: int = 200) -> list[dict]:
        if not os.path.exists(self.config.audit_path):
            return []
        with open(self.config.audit_path, "r", encoding="utf-8") as fh:
            lines = [line for line in fh if line.strip()]
        entries = [json.loads(line) for line in lines[-limit:]]
        return entries

    # -- datasets ----------------------------------------------------------
    def register_dataset(self, dataset: Dataset,
                         actor: str = "cli") -> Dataset:
        self.state["datasets"][dataset.name] = dataset.to_dict()
        self.save()
        self.append_audit("dataset.registered", actor, {
            "dataset": dataset.name, "source_kind": dataset.source_kind})
        return dataset

    def get_dataset(self, name: str) -> Dataset | None:
        raw = self.state["datasets"].get(name)
        return Dataset.from_dict(raw) if raw else None

    def list_datasets(self) -> list[Dataset]:
        return [Dataset.from_dict(d)
                for d in self.state["datasets"].values()]

    # -- rules -------------------------------------------------------------
    def add_rule(self, rule: Rule, actor: str = "cli") -> Rule:
        self.state["rules"].append(rule.to_dict())
        self.save()
        self.append_audit("rule.added", actor, {
            "rule_id": rule.id, "dataset": rule.dataset,
            "rule_type": rule.rule_type})
        return rule

    def list_rules(self, dataset: str | None = None,
                   enabled_only: bool = False) -> list[Rule]:
        rules = [Rule.from_dict(r) for r in self.state["rules"]]
        if dataset is not None:
            rules = [r for r in rules if r.dataset == dataset]
        if enabled_only:
            rules = [r for r in rules if r.enabled]
        return rules

    def get_rule(self, rule_id: str) -> Rule | None:
        for raw in self.state["rules"]:
            if raw.get("id") == rule_id:
                return Rule.from_dict(raw)
        return None

    # -- runs --------------------------------------------------------------
    def record_run(self, run: Run, actor: str = "engine") -> Run:
        self.state["runs"].append(run.to_dict())
        self.save()
        self.append_audit("run.recorded", actor, {
            "run_id": run.id, "dataset": run.dataset,
            "score": run.score, "status": run.status,
            "failures": len(run.failures)})
        return run

    def list_runs(self, dataset: str | None = None) -> list[Run]:
        runs = [Run.from_dict(r) for r in self.state["runs"]]
        if dataset is not None:
            runs = [r for r in runs if r.dataset == dataset]
        return sorted(runs, key=lambda r: r.started_at)

    def get_run(self, run_id: str) -> Run | None:
        for raw in self.state["runs"]:
            if raw.get("id") == run_id:
                return Run.from_dict(raw)
        return None

    # -- metric history ----------------------------------------------------
    def append_metric(self, dataset: str, metric: str, value: float
                      ) -> None:
        history = self.state["metric_history"].setdefault(dataset, {})
        history.setdefault(metric, []).append(value)
        self.save()

    def get_metric_history(self, dataset: str,
                           metric: str | None = None
                           ) -> dict[str, list[float]] | list[float]:
        history = self.state["metric_history"].get(dataset, {})
        if metric is not None:
            return list(history.get(metric, []))
        return {k: list(v) for k, v in history.items()}

    # -- incidents ---------------------------------------------------------
    def add_incident(self, incident: Incident) -> Incident:
        self.state["incidents"].append(incident.to_dict())
        self.save()
        return incident

    def update_incident(self, incident: Incident) -> Incident:
        for i, raw in enumerate(self.state["incidents"]):
            if raw.get("id") == incident.id:
                self.state["incidents"][i] = incident.to_dict()
                self.save()
                return incident
        raise NotFoundError(f"unknown incident: {incident.id}")

    def get_incident(self, incident_id: str) -> Incident | None:
        for raw in self.state["incidents"]:
            if raw.get("id") == incident_id:
                return Incident.from_dict(raw)
        return None

    def find_incident(self, dataset: str, rule_id: str,
                      statuses: tuple[str, ...] = ("open", "acknowledged")
                      ) -> Incident | None:
        for raw in self.state["incidents"]:
            if (raw.get("dataset") == dataset
                    and raw.get("rule_id") == rule_id
                    and raw.get("status") in statuses):
                return Incident.from_dict(raw)
        return None

    def list_incidents(self, status: str | None = None,
                       dataset: str | None = None) -> list[Incident]:
        incidents = [Incident.from_dict(i)
                     for i in self.state["incidents"]]
        if status is not None:
            incidents = [i for i in incidents if i.status == status]
        if dataset is not None:
            incidents = [i for i in incidents if i.dataset == dataset]
        return sorted(incidents, key=lambda i: i.opened_at)

    # -- alerts ------------------------------------------------------------
    def add_alert_rule(self, rule: AlertRule) -> AlertRule:
        self.state["alert_rules"].append(rule.to_dict())
        self.save()
        return rule

    def list_alert_rules(self, dataset: str | None = None
                         ) -> list[AlertRule]:
        rules = [AlertRule.from_dict(r)
                 for r in self.state["alert_rules"]]
        if dataset is not None:
            rules = [r for r in rules if r.dataset == dataset]
        return rules

    def add_alert(self, alert: Alert) -> Alert:
        self.state["alerts"].append(alert.to_dict())
        self.save()
        return alert

    def list_alerts(self, dataset: str | None = None,
                    channel: str | None = None) -> list[Alert]:
        alerts = [Alert.from_dict(a) for a in self.state["alerts"]]
        if dataset is not None:
            alerts = [a for a in alerts if a.dataset == dataset]
        if channel is not None:
            alerts = [a for a in alerts if a.channel == channel]
        return sorted(alerts, key=lambda a: a.fired_at)

    def alert_last_fired(self, alert_rule_id: str) -> float | None:
        return self.state["alert_state"].get(alert_rule_id)

    def set_alert_last_fired(self, alert_rule_id: str, ts: float) -> None:
        self.state["alert_state"][alert_rule_id] = ts
        self.save()

    # -- stats -------------------------------------------------------------
    def stats(self) -> dict:
        runs = self.list_runs()
        return {
            "datasets": len(self.state["datasets"]),
            "rules": len(self.state["rules"]),
            "runs": len(runs),
            "incidents": len(self.state["incidents"]),
            "incidents_open": len(
                self.list_incidents(status="open")),
            "incidents_acknowledged": len(
                self.list_incidents(status="acknowledged")),
            "incidents_resolved": len(
                self.list_incidents(status="resolved")),
            "alerts": len(self.state["alerts"]),
            "alert_rules": len(self.state["alert_rules"]),
            "latest_scores": {
                ds: self.list_runs(dataset=ds)[-1].score
                for ds in self.state["datasets"]
                if self.list_runs(dataset=ds)
            },
        }
