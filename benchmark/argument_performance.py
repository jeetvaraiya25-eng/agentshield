"""Local latency of the legacy and conditional policy evaluators."""

from __future__ import annotations

import json
import statistics
import time
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Rule:
    id: str
    effect: str
    tool: str
    action: str
    priority: int = 100
    enabled: bool = True
    agent_id: str = "perf"
    semantics_version: int = 1
    conditions: list = field(default_factory=list)


def measure(samples: int = 200) -> dict:
    from app.security.policy_engine import evaluate

    configurations = []
    for policies, conditions in ((1, 1), (10, 1), (50, 1), (10, 8)):
        legacy = [
            Rule(f"legacy-{index}", "ALLOW" if index == 0 else "BLOCK", "email", "send", priority=index + 1)
            for index in range(policies)
        ]
        conditional = [
            Rule(
                f"conditional-{index}",
                "BLOCK" if index % 2 else "ALLOW",
                "payments",
                "charge",
                priority=index + 1,
                semantics_version=2,
                conditions=[{"field": "amount", "operator": "lte", "value": 100 + index} for _ in range(conditions)],
            )
            for index in range(policies)
        ]
        arguments = {"amount": 50, "currency": "USD"}
        configurations.append(("legacy", policies, conditions, legacy, "email", "send", {}))
        configurations.append(("conditional", policies, conditions, conditional, "payments", "charge", arguments))
    results = []
    for name, policies, conditions, rules, tool, action, arguments in configurations:
        timings = []
        for _ in range(samples):
            started = time.perf_counter()
            evaluate("perf", tool, action, rules, arguments)
            timings.append((time.perf_counter() - started) * 1000)
        ordered = sorted(timings)
        results.append(
            {
                "engine": name,
                "policies": policies,
                "conditions_per_policy": conditions if name == "conditional" else 0,
                "samples": samples,
                "median_ms": statistics.median(ordered),
                "p95_ms": ordered[max(0, int(len(ordered) * 0.95) - 1)],
                "p99_ms": ordered[max(0, int(len(ordered) * 0.99) - 1)],
            }
        )
    return {"samples_per_configuration": samples, "configurations": results}


if __name__ == "__main__":
    import sys

    destination = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/tmp/argument-performance.json")
    report = measure()
    destination.write_text(json.dumps(report, indent=2))
    print(destination)
