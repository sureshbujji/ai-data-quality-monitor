"""Incidents: opened by failed critical rules, closed by humans.

Lifecycle: open -> acknowledged -> resolved. Resolution is a
deliberate human action: it requires a non-empty note and the
actor, and both are recorded in the audit log. A second critical
failure for the same rule while an incident is open does not open a
duplicate — it is attached to the existing incident.
"""

from __future__ import annotations

from .errors import ApprovalError, NotFoundError, ValidationError
from .types import CheckResult, Incident, Run

REMEDIATION: dict[str, list[str]] = {
    "completeness": [
        "Check the upstream ingestion job for dropped or unmapped fields.",
        "Add a not-null constraint or a default at the source.",
        "Backfill the affected column from the source system.",
    ],
    "uniqueness": [
        "Find the duplicate keys and dedupe at the source or in the load.",
        "Add a primary-key / unique constraint on the key column.",
        "Check for a double-run of the ingestion job.",
    ],
    "validity": [
        "Fix the offending values at the source or add input validation.",
        "Review the enum/regex/range the rule enforces — it may be stale.",
        "Quarantine invalid rows instead of loading them.",
    ],
    "freshness": [
        "Check whether the upstream pipeline ran — look for a stuck job.",
        "Verify the source system's clock and the extraction schedule.",
        "Page the pipeline owner if the delay exceeds the SLA.",
    ],
    "volume": [
        "Check for a partial load or a failed extract step.",
        "Compare against the source system's own row count.",
        "Look for a filter or date-range change in the query.",
    ],
    "referential_integrity": [
        "Load the parent dataset before the child, or fix load order.",
        "Investigate orphan keys: deleted parents or bad joins.",
        "Add a foreign-key constraint or a pre-load orphan check.",
    ],
    "consistency": [
        "Recompute the derived column from its inputs.",
        "Check for rounding or currency-conversion changes.",
        "Trace the failing rows back to the originating transaction.",
    ],
}


def remediation_for(rule_type: str) -> list[str]:
    return list(REMEDIATION.get(rule_type, [
        "Investigate the failing rule and its evidence rows.",
        "Contact the dataset owner listed on the rule.",
    ]))


class IncidentManager:
    """Incident lifecycle operations over a store."""

    def __init__(self, store) -> None:
        self.store = store

    def open_for_failure(self, run: Run, result: CheckResult,
                         actor: str = "engine") -> Incident | None:
        """Open an incident for a failed critical rule, unless one is
        already open/acknowledged for the same dataset + rule."""
        if result.severity != "critical":
            return None
        existing = self.store.find_incident(
            dataset=result.dataset, rule_id=result.rule_id,
            statuses=("open", "acknowledged"))
        if existing is not None:
            return existing
        incident = Incident(
            dataset=result.dataset,
            rule_id=result.rule_id,
            title=(f"{result.rule_type} failure on {result.dataset}: "
                   f"{result.message}"),
            severity="critical",
            status="open",
            remediation=remediation_for(result.rule_type),
            run_id=run.id,
            check_result_id=result.id,
        )
        self.store.add_incident(incident)
        self.store.append_audit("incident.opened", actor, {
            "incident_id": incident.id, "dataset": incident.dataset,
            "rule_id": incident.rule_id, "run_id": run.id})
        return incident

    def acknowledge(self, incident_id: str, actor: str) -> Incident:
        incident = self.store.get_incident(incident_id)
        if incident is None:
            raise NotFoundError(f"unknown incident: {incident_id}")
        if incident.status == "resolved":
            raise ValidationError(
                f"incident {incident_id} is already resolved")
        if incident.status == "acknowledged":
            return incident
        incident.status = "acknowledged"
        import time
        incident.acknowledged_at = time.time()
        incident.acknowledged_by = actor
        self.store.update_incident(incident)
        self.store.append_audit("incident.acknowledged", actor, {
            "incident_id": incident.id})
        return incident

    def resolve(self, incident_id: str, actor: str,
                note: str | None) -> Incident:
        """Resolve an incident. A note is mandatory — resolving is a
        deliberate human action and the note is the record of why."""
        if note is None or not str(note).strip():
            raise ApprovalError(
                "resolution requires a note: resolving an incident is a "
                "deliberate human action, not an automatic step")
        incident = self.store.get_incident(incident_id)
        if incident is None:
            raise NotFoundError(f"unknown incident: {incident_id}")
        if incident.status == "resolved":
            raise ValidationError(
                f"incident {incident_id} is already resolved")
        import time
        incident.status = "resolved"
        incident.resolved_at = time.time()
        incident.resolved_by = actor
        incident.resolution_note = str(note).strip()
        self.store.update_incident(incident)
        self.store.append_audit("incident.resolved", actor, {
            "incident_id": incident.id, "note": incident.resolution_note})
        return incident

    def list_incidents(self, status: str | None = None,
                       dataset: str | None = None) -> list[Incident]:
        return self.store.list_incidents(status=status, dataset=dataset)
