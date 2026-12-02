"""Latency, throughput, and overhead calculations for benchmark timings.

These functions operate on numbers supplied by the caller. They do not measure
the application and they do not invent sample values.
"""

from __future__ import annotations

import math
from typing import Any


# Medians below one microsecond are too close to a stable ratio.
TIMER_RESOLUTION_MS = 0.001


def nearest_rank(values: list[float], percentile: float) -> float | None:
    """Return the nearest-rank percentile of values that are already unsorted.

    Rank is ceil(percentile / 100 * n), using a 1-based rank. The median is p50
    by this same rule, not the average of the two central values.
    """
    if not values:
        return None
    if percentile <= 0 or percentile > 100:
        raise ValueError("percentile_out_of_range")
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    rank = math.ceil((percentile / 100) * len(ordered))
    index = min(max(rank, 1), len(ordered)) - 1
    return ordered[index]


def distribution(values: list[float]) -> dict[str, float | None]:
    """Summarize one latency distribution. An empty list has null percentiles."""
    if not values:
        return {"minimum": None, "maximum": None, "mean": None, "median": None, "p95": None, "p99": None}
    return {
        "minimum": min(values),
        "maximum": max(values),
        "mean": sum(values) / len(values),
        "median": nearest_rank(values, 50),
        "p95": nearest_rank(values, 95),
        "p99": nearest_rank(values, 99),
    }


def split_warmup(samples: list[Any], warmup_count: int) -> tuple[list[Any], list[Any]]:
    """Separate leading warm-up samples from measured samples."""
    if warmup_count < 0:
        raise ValueError("warmup_negative")
    return samples[:warmup_count], samples[warmup_count:]


def require_fresh_ids(action_ids: list[str]) -> None:
    """Reject a measured batch that repeats an action id."""
    if len(action_ids) != len(set(action_ids)):
        raise ValueError("duplicate_action_id")


def throughput(operations: int, elapsed_seconds: float) -> float | None:
    """Return operations per second. A non-positive clock has no rate."""
    if operations < 0:
        raise ValueError("negative_operations")
    if elapsed_seconds <= 0:
        return None
    return operations / elapsed_seconds


def overhead(protected_median: float | None, direct_median: float | None) -> dict[str, Any]:
    """Compare two medians. A negative difference is preserved."""
    if protected_median is None or direct_median is None:
        return {"absolute_ms": None, "relative_percent": None, "ratio": None, "reason": "missing_median"}
    absolute = protected_median - direct_median
    if direct_median < TIMER_RESOLUTION_MS:
        return {
            "absolute_ms": absolute,
            "relative_percent": None,
            "ratio": None,
            "reason": "direct_median_below_timer_resolution",
        }
    return {
        "absolute_ms": absolute,
        "relative_percent": (absolute / direct_median) * 100,
        "ratio": protected_median / direct_median,
        "reason": None,
    }


def summarize_samples(samples: list[dict[str, Any]], *, planned: int, warmup: int, concurrency: int, elapsed_seconds: float) -> dict[str, Any]:
    """Aggregate measured samples. Warm-up rows must already have been removed."""
    successful = [sample for sample in samples if sample.get("classification") == "success"]
    failed = [sample for sample in samples if sample.get("classification") == "failed"]
    inconclusive = [sample for sample in samples if sample.get("classification") == "inconclusive"]
    success_latencies = [float(sample["latency_ms"]) for sample in successful if _latency(sample)]
    failed_latencies = [float(sample["latency_ms"]) for sample in failed if _latency(sample)]
    return {
        "planned": planned,
        "attempted": len(samples),
        "completed": len(successful) + len(failed),
        "successful": len(successful),
        "failed": len(failed),
        "inconclusive": len(inconclusive),
        "warmup": warmup,
        "concurrency": concurrency,
        "latency_ms": distribution(success_latencies),
        "failed_latency_ms": distribution(failed_latencies),
        "wall_clock_seconds": elapsed_seconds,
        "successful_operations_per_second": throughput(len(successful), elapsed_seconds),
        "attempted_operations_per_second": throughput(len(samples), elapsed_seconds),
        "success_only_latency": True,
    }


def expected_invocations(kind: str, successful: int) -> int:
    """Return the simulator calls expected for one workload kind."""
    if kind == "blocked":
        return 0
    if kind in {"protected", "direct"}:
        return successful
    if kind == "none":
        return 0
    raise ValueError("unknown_workload_kind")


def _latency(sample: dict[str, Any]) -> bool:
    value = sample.get("latency_ms")
    return isinstance(value, (int, float)) and not isinstance(value, bool)
