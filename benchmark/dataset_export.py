"""Build the security dataset catalog from the scenario registry.

The registry is the only source of expected outcomes. This module does not run
a scenario and does not store an observed result.
"""

from __future__ import annotations

import json
from pathlib import Path

from benchmark.scenarios import SCENARIOS
from benchmark.steps import STEPS


SCHEMA = "security-dataset-1"
DATASET_PATH = Path(__file__).resolve().parent / "dataset" / "security-dataset.json"


def catalog() -> dict:
    """Return the deterministic catalog."""
    return {
        "schema": SCHEMA,
        "source": "benchmark.scenarios.SCENARIOS",
        "scenario_count": len(SCENARIOS),
        "scenarios": [_record(scenario) for scenario in SCENARIOS],
    }


def render() -> str:
    """Return canonical JSON. Key order and indentation are fixed."""
    return json.dumps(catalog(), indent=2, sort_keys=True) + "\n"


def write_dataset(path: Path = DATASET_PATH) -> Path:
    """Write the catalog. The caller creates the parent directory."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render(), encoding="utf-8")
    return path


def _record(scenario) -> dict:
    procedure = STEPS.get(scenario.id)
    implementation = scenario.implementation_ref or (f"benchmark.steps.{procedure.__name__}" if procedure else "")
    expected = {
        "decision": scenario.expected_decision,
        "http": scenario.expected_http,
        "detail": scenario.expected_detail,
        "lifecycle": scenario.expected_lifecycle,
        "execution": scenario.expected_execution,
        "approval": scenario.expected_approval,
        "approval_count": scenario.expected_approval_count,
        "result": scenario.expected_result,
        "simulated": scenario.expected_simulated,
        "execute_posts": scenario.expected_execute_posts,
        "client_error": scenario.expected_client_error,
        "boundary": scenario.expected_boundary,
        "checks": [{key: value} for key, value in scenario.expected_checks],
        "no_mutation": scenario.expect_no_mutation,
    }
    return {
        "id": scenario.id,
        "name": scenario.name or scenario.id,
        "description": scenario.security_property,
        "category": scenario.category,
        "classification": scenario.classification,
        "preconditions": list(scenario.preconditions),
        "setup": scenario.setup,
        "policies": [
            {"priority": priority, "effect": effect, "tool": tool, "action": action, "enabled": enabled}
            for priority, effect, tool, action, enabled in scenario.policies
        ],
        "tool": scenario.operation_tool,
        "action": scenario.operation_action,
        "arguments": scenario.argument_summary,
        "expected": expected,
        "simulator": {
            "expected_invocations": scenario.expected_invocations,
            "expected_successes": scenario.expected_successes,
            "expected_setup_invocations": scenario.expected_setup_invocations,
            "expected_setup_successes": scenario.expected_setup_successes,
        },
        "database": "postgresql" if scenario.postgres_only else "sqlite",
        "variants": list(scenario.variant_names),
        "implementation": implementation,
        "invariant": scenario.invariant,
        "deferred": scenario.deferred,
        "notes": scenario.notes,
    }
