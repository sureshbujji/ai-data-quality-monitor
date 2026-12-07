"""Quality scoring: 0–100 per dataset per run.

Starts at 100 and subtracts a penalty per failing rule, weighted by
severity (critical 25, warning 10, info 3 by default). The score is
floored at 0. The breakdown records how many rules failed per
severity so the score is explainable.
"""

from __future__ import annotations

from .types import CheckResult, QualityScore, Run

DEFAULT_PENALTIES = {"critical": 25.0, "warning": 10.0, "info": 3.0}


def compute_score(results: list[CheckResult],
                  penalties: dict[str, float] | None = None
                  ) -> tuple[float, dict]:
    """Return ``(score, breakdown)`` for a list of check results."""
    weights = dict(DEFAULT_PENALTIES)
    weights.update(penalties or {})
    score = 100.0
    breakdown: dict = {"passed": 0, "failed": 0, "by_severity": {}}
    for result in results:
        if result.passed:
            breakdown["passed"] += 1
            continue
        breakdown["failed"] += 1
        sev = result.severity
        breakdown["by_severity"][sev] = \
            breakdown["by_severity"].get(sev, 0) + 1
        score -= weights.get(sev, 10.0)
    return max(0.0, score), breakdown


def score_run(run: Run,
              penalties: dict[str, float] | None = None) -> QualityScore:
    score, breakdown = compute_score(run.results, penalties)
    return QualityScore(
        dataset=run.dataset,
        score=score,
        run_id=run.id,
        breakdown=breakdown,
    )


def score_trend(runs: list[Run]) -> list[dict]:
    """Chronological ``[{run_id, score, at}]`` for a dataset's runs."""
    ordered = sorted(runs, key=lambda r: r.started_at)
    return [{"run_id": r.id, "score": r.score, "at": r.started_at}
            for r in ordered]
