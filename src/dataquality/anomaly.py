"""Anomaly detection over metric history.

Two detectors, both guarded against flat/constant series (a zero
standard deviation must never divide by zero or fire spuriously):

- z-score: the new value vs the rolling mean/std of the history.
  The effective std is floored at ``max(1e-9, 1% of |mean|)`` so a
  constant series only fires on a genuinely large jump.
- level shift: the mean of the last 3 history points vs the mean of
  the rest — a sustained step, not a single outlier.
"""

from __future__ import annotations

import math

from .types import AnomalyResult


def _mean_std(values: list[float]) -> tuple[float, float]:
    n = len(values)
    mean = sum(values) / n
    var = sum((x - mean) ** 2 for x in values) / n
    return mean, math.sqrt(var)


def _effective_std(std: float, mean: float) -> float:
    """Floor the std so flat series cannot divide by zero or fire on
    rounding noise. A constant series needs a >=1% move to count."""
    return max(std, 1e-9, 0.01 * abs(mean))


def detect_anomaly(history: list[float], value: float,
                   metric: str = "metric",
                   z_threshold: float = 3.0,
                   min_history: int = 7) -> AnomalyResult:
    """Z-score verdict for ``value`` against ``history``."""
    if len(history) < min_history:
        return AnomalyResult(
            metric=metric, value=value, is_anomaly=False,
            method="zscore",
            message=f"insufficient history ({len(history)} < "
                    f"{min_history} points)")
    mean, std = _mean_std(history)
    eff_std = _effective_std(std, mean)
    z = (value - mean) / eff_std
    is_anomaly = abs(z) >= z_threshold
    return AnomalyResult(
        metric=metric, value=value, is_anomaly=is_anomaly,
        z_score=z, mean=mean, std=std, method="zscore",
        message=(f"z-score {z:.2f} vs threshold {z_threshold} "
                 f"(mean {mean:.2f}, std {std:.4f})"))


def detect_level_shift(history: list[float], value: float,
                       metric: str = "metric",
                       z_threshold: float = 3.0,
                       min_history: int = 7,
                       window: int = 3) -> AnomalyResult:
    """Level-shift verdict: is the recent level (last ``window``
    history points plus the new value) a step away from the older
    level?"""
    if len(history) < min_history:
        return AnomalyResult(
            metric=metric, value=value, is_anomaly=False,
            method="level_shift",
            message=f"insufficient history ({len(history)} < "
                    f"{min_history} points)")
    recent = history[-window:] + [value]
    older = history[:-window] or history[:1]
    recent_mean = sum(recent) / len(recent)
    older_mean, older_std = _mean_std(older)
    eff_std = _effective_std(older_std, older_mean)
    z = (recent_mean - older_mean) / eff_std
    is_anomaly = abs(z) >= z_threshold
    return AnomalyResult(
        metric=metric, value=value, is_anomaly=is_anomaly,
        z_score=z, mean=older_mean, std=older_std,
        method="level_shift",
        message=(f"level shift z {z:.2f} vs threshold {z_threshold} "
                 f"(recent mean {recent_mean:.2f}, older mean "
                 f"{older_mean:.2f})"))


def detect_metric_anomalies(history_map: dict[str, list[float]],
                            current: dict[str, float],
                            z_threshold: float = 3.0,
                            min_history: int = 7) -> list[AnomalyResult]:
    """Run both detectors over every metric with history; return only
    the anomalies (quiet on stable series)."""
    found: list[AnomalyResult] = []
    for metric, value in current.items():
        history = history_map.get(metric, [])
        z_result = detect_anomaly(history, value, metric=metric,
                                  z_threshold=z_threshold,
                                  min_history=min_history)
        if z_result.is_anomaly:
            found.append(z_result)
            continue
        shift = detect_level_shift(history, value, metric=metric,
                                   z_threshold=z_threshold,
                                   min_history=min_history)
        if shift.is_anomaly:
            found.append(shift)
    return found
