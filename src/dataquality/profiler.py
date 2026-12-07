"""Per-column profiling of a dataset snapshot.

For every column: row count, null rate, distinct count, inferred
type, numeric min/max/mean/std, and top values for categoricals.
Also computes the dataset-level duplicate-row rate.
"""

from __future__ import annotations

import math
from collections import Counter

from .types import ColumnProfile, DatasetProfile


def _infer_dtype(column: str, values: list) -> str:
    if not values:
        return "string"
    if all(isinstance(v, bool) for v in values):
        return "boolean"
    if all(isinstance(v, (int, float)) and not isinstance(v, bool)
           for v in values):
        if column.endswith("_ts"):
            return "timestamp"
        return "numeric"
    if all(isinstance(v, str) for v in values):
        return "string"
    return "mixed"


def _mean_std(numbers: list[float]) -> tuple[float, float]:
    n = len(numbers)
    mean = sum(numbers) / n
    var = sum((x - mean) ** 2 for x in numbers) / n
    return mean, math.sqrt(var)


def profile_rows(dataset: str, rows: list[dict],
                 now: float | None = None) -> DatasetProfile:
    import time
    generated_at = now if now is not None else time.time()
    row_count = len(rows)
    columns: dict[str, ColumnProfile] = {}

    if row_count:
        all_keys: list[str] = []
        for row in rows:
            for key in row:
                if key not in all_keys:
                    all_keys.append(key)
        for column in all_keys:
            values = [row.get(column) for row in rows]
            null_count = sum(1 for v in values if v is None)
            non_null = [v for v in values if v is not None]
            dtype = _infer_dtype(column, non_null)
            distinct = len({v if isinstance(v, (str, int, float, bool))
                            else str(v) for v in non_null})
            profile = ColumnProfile(
                column=column,
                dtype=dtype,
                row_count=row_count,
                null_count=null_count,
                null_rate=(null_count / row_count) if row_count else 0.0,
                distinct_count=distinct,
            )
            if dtype in ("numeric", "timestamp"):
                numbers = [float(v) for v in non_null]
                profile.min_value = min(numbers)
                profile.max_value = max(numbers)
                mean, std = _mean_std(numbers)
                profile.mean = mean
                profile.std = std
            if dtype in ("string", "boolean", "mixed"):
                counts = Counter(
                    v if isinstance(v, (str, int, float, bool)) else str(v)
                    for v in non_null)
                profile.top_values = [
                    {"value": str(value), "count": count}
                    for value, count in counts.most_common(5)
                ]
            columns[column] = profile

    duplicate_row_rate = 0.0
    if row_count:
        keys = [tuple(sorted((k, str(v)) for k, v in row.items()))
                for row in rows]
        duplicate_row_rate = 1.0 - (len(set(keys)) / row_count)

    return DatasetProfile(
        dataset=dataset,
        row_count=row_count,
        duplicate_row_rate=duplicate_row_rate,
        columns=columns,
        generated_at=generated_at,
    )
