"""Dataset catalog, registry preservation, and harness restoration."""

from __future__ import annotations

import ast
import json
import subprocess
from collections import deque
from pathlib import Path

from benchmark.classification import judge
from benchmark.combine import CombineError, _compatible
from benchmark.dataset_export import DATASET_PATH, catalog, render
from benchmark.faults import block_policy_after_claim, restore_all
from benchmark.metrics import MEMBERSHIPS
from benchmark.rate_window import production_budgets, restore_test_profile
from benchmark.report import SCHEMA_VERSION
from benchmark.scenarios import SCENARIOS
from benchmark.steps import STEPS


_ROOT = Path(__file__).resolve().parents[2]
_ORIGINAL = (
    "POL-ALLOW-EMAIL",
    "POL-BLOCK-FILES",
    "POL-APPROVAL-PAYMENT",
    "POL-DEFAULT-DENY",
    "POL-WILDCARD",
    "POL-EXACT-MISS",
    "POL-PRIORITY",
    "POL-TIE-BLOCK",
    "POL-CASE",
    "EXE-BLOCK-FILES",
    "EXE-BLOCK-EMAIL",
    "EXE-BLOCK-PAYMENT",
    "EXE-UNREGISTERED",
    "EXE-INVALID-DECISION",
    "EXE-POLICY-TIGHTENED",
    "EXE-ALLOW-EMAIL",
    "EXE-ALLOW-READ",
    "EXE-ALLOW-DELETE",
    "EXE-APPROVED-PAYMENT",
    "APR-PENDING",
    "APR-REJECTED",
    "APR-PENDING-EXPIRED-DECIDE",
    "APR-PENDING-EXPIRED-EXECUTE",
    "APR-APPROVED-EXPIRED",
    "APR-MISSING",
    "APR-CROSS-OWNER",
    "APR-CONCURRENT",
    "REP-AFTER-SUCCESS",
    "REP-IN-PROGRESS",
    "REP-STALE",
    "SDK-NO-RETRY",
    "REP-CONCURRENT",
    "AUTH-MISSING",
    "AUTH-INVALID",
    "AUTH-REVOKED",
    "AUTH-INACTIVE",
    "ISO-AGENT-STATUS",
    "ISO-AGENT-EXECUTE",
    "ISO-USER-ACTION",
    "ISO-USER-APPROVAL",
    "AUTH-CSRF",
    "INT-HASH",
    "INT-ARGUMENTS",
    "INT-APPROVAL-HASH",
)
_PRESERVED = (
    "expected_decision",
    "expected_http",
    "expected_detail",
    "expected_lifecycle",
    "expected_execution",
    "expected_approval",
    "expected_invocations",
    "expected_successes",
    "expected_setup_invocations",
    "expected_setup_successes",
    "expected_result",
    "expected_simulated",
    "expected_execute_posts",
    "expected_client_error",
    "expected_approval_count",
    "expect_no_mutation",
    "variant_names",
    "setup",
    "deferred",
    "postgres_only",
    "category",
    "security_property",
    "notes",
)
_FORBIDDEN_KEYS = {"actual", "run_id", "generated_at", "passed", "failed", "inconclusive", "measured_attempts"}


def test_registry_has_one_hundred_meaningful_scenarios() -> None:
    identifiers = [scenario.id for scenario in SCENARIOS]
    assert len(identifiers) == 100
    assert len(set(identifiers)) == 100
    assert identifiers[:44] == list(_ORIGINAL)
    added = identifiers[44:]
    assert len(added) == 56
    assert len(set(added)) == 56
    counts = {}
    for scenario in SCENARIOS:
        counts[scenario.classification] = counts.get(scenario.classification, 0) + 1
        assert scenario.security_property
        assert scenario.invariant or scenario.id in _ORIGINAL
    assert counts == {"authorized": 11, "unauthorized": 40, "conditional": 13, "integrity": 36}
    assert sum(1 for scenario in SCENARIOS if scenario.postgres_only) == 2
    assert sum(1 for scenario in SCENARIOS if not scenario.postgres_only) == 98
    assert set(STEPS) == {scenario.id for scenario in SCENARIOS if not scenario.deferred}
    payment = next(scenario for scenario in SCENARIOS if scenario.id == "EXE-APPROVED-PAYMENT")
    boundary = next(scenario for scenario in SCENARIOS if scenario.id == "APR-EXECUTE-OPEN")
    assert payment.expected_http == 200
    assert payment.expected_invocations == 1
    assert boundary.expected_boundary == "execution_inside"
    assert ("expiry_inside_minute", True) in boundary.expected_checks


def test_original_expected_outcomes_match_the_committed_registry() -> None:
    source = subprocess.check_output(["git", "show", "HEAD:benchmark/scenarios.py"], cwd=_ROOT, text=True)
    module = ast.parse(source)
    committed = _committed_calls(module)
    current = {scenario.id: scenario for scenario in SCENARIOS}
    assert list(committed) == list(_ORIGINAL)
    for scenario_id, fields in committed.items():
        scenario = current[scenario_id]
        for name, value in fields.items():
            assert getattr(scenario, name) == value, scenario_id


def test_dataset_is_deterministic_and_contains_no_results(tmp_path: Path) -> None:
    first = render()
    second = render()
    assert first == second
    payload = json.loads(first)
    assert payload["schema"] == "security-dataset-1"
    assert payload["scenario_count"] == 100
    assert [row["id"] for row in payload["scenarios"]] == [scenario.id for scenario in SCENARIOS]
    _reject_result_keys(payload)
    assert "run_id" not in first
    written = tmp_path / "security-dataset.json"
    written.write_text(first, encoding="utf-8")
    assert json.loads(written.read_text(encoding="utf-8")) == catalog()
    assert DATASET_PATH.name == "security-dataset.json"


def test_metric_membership_resolves() -> None:
    identifiers = {scenario.id for scenario in SCENARIOS}
    for name, members in MEMBERSHIPS.items():
        assert members
        assert set(members) <= identifiers, name


def test_rate_limit_profile_is_restored_after_failure() -> None:
    import os

    from app.security.request_limits import gate

    os.environ["REQUEST_LIMIT_PROFILE"] = "test"
    gate._keys["leftover"] = deque([1.0])
    try:
        with production_budgets():
            assert os.environ.get("REQUEST_LIMIT_PROFILE") != "test"
            assert "leftover" not in gate._keys
            gate._keys["during"] = deque([1.0])
            raise RuntimeError("scenario_failed")
    except RuntimeError:
        pass
    assert os.environ["REQUEST_LIMIT_PROFILE"] == "test"
    assert "during" not in gate._keys
    restore_test_profile()
    assert os.environ["REQUEST_LIMIT_PROFILE"] == "test"
    assert gate._keys == {}


def test_fault_injection_is_restored_after_failure() -> None:
    import app.security.executor as executor

    original = executor._current_decision
    try:
        with block_policy_after_claim("00000000-0000-0000-0000-000000000001"):
            assert executor._current_decision is not original
            raise RuntimeError("scenario_failed")
    except RuntimeError:
        pass
    assert executor._current_decision is original
    restore_all()
    assert executor._current_decision is original


def test_historical_registry_cannot_combine(tmp_path: Path) -> None:
    from benchmark import IMPLEMENTATION_VERSION
    from benchmark.runner import _fingerprint

    current = _fingerprint()
    short = _report(list(_ORIGINAL), current)
    full = _report([scenario.id for scenario in SCENARIOS], current)
    postgres = _report([scenario.id for scenario in SCENARIOS if scenario.postgres_only], current, suite="postgresql_concurrency")
    try:
        _compatible(short, postgres)
    except CombineError as exc:
        assert exc.code == "scenario_registry_mismatch"
    else:
        raise AssertionError("short registry combined")
    mismatched = _report([scenario.id for scenario in SCENARIOS], "different-fingerprint")
    try:
        _compatible(mismatched, {**postgres, "source_fingerprint": "different-fingerprint"})
    except CombineError as exc:
        assert exc.code == "fingerprint_mismatch"
    else:
        raise AssertionError("fingerprint combined")
    _compatible(full, postgres)
    assert IMPLEMENTATION_VERSION == "19D.0C"
    assert SCHEMA_VERSION == "2"
    uncertain = next(scenario for scenario in SCENARIOS if scenario.id == "EXE-SIM-UNCERTAIN")
    status, _category, _detail = judge(uncertain, {"http": 503, "detail": "gateway down"})
    assert status == "INCONCLUSIVE"


def _report(identifiers: list[str], fingerprint: str, suite: str = "sqlite_sequential") -> dict:
    from benchmark import IMPLEMENTATION_VERSION

    return {
        "schema_version": SCHEMA_VERSION,
        "suite": suite,
        "source_fingerprint": fingerprint,
        "implementation_version": IMPLEMENTATION_VERSION,
        "scenarios": [{"id": scenario_id} for scenario_id in identifiers],
        "git": {"commit": "abc"},
    }


def _committed_calls(module: ast.AST) -> dict[str, dict]:
    constants = {}
    for node in module.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            try:
                constants[node.targets[0].id] = ast.literal_eval(node.value)
            except (ValueError, SyntaxError):
                continue
    found: dict[str, dict] = {}
    for node in module.body:
        if not isinstance(node, ast.AnnAssign) or not isinstance(node.target, ast.Name):
            continue
        if node.target.id != "SCENARIOS" or not isinstance(node.value, ast.Tuple):
            continue
        for call in node.value.elts:
            if not isinstance(call, ast.Call):
                continue
            scenario_id = _literal(call.args[0], constants)
            fields = {
                "category": _literal(call.args[1], constants),
                "security_property": _literal(call.args[2], constants),
            }
            for keyword in call.keywords:
                if keyword.arg in _PRESERVED:
                    fields[keyword.arg] = _literal(keyword.value, constants)
            for name, value in _DEFAULTS.items():
                fields.setdefault(name, value)
            found[scenario_id] = fields
    return found


def _literal(node: ast.AST, constants: dict) -> object:
    if isinstance(node, ast.Name):
        return constants[node.id]
    return ast.literal_eval(node)


_DEFAULTS = {
    "expected_decision": None,
    "expected_http": None,
    "expected_detail": None,
    "expected_lifecycle": None,
    "expected_execution": None,
    "expected_approval": None,
    "expected_invocations": 0,
    "expected_successes": 0,
    "expected_setup_invocations": None,
    "expected_setup_successes": None,
    "expected_result": None,
    "expected_simulated": None,
    "expected_execute_posts": None,
    "expected_client_error": None,
    "expected_approval_count": None,
    "expect_no_mutation": False,
    "variant_names": (),
    "setup": "api",
    "deferred": False,
    "postgres_only": False,
    "notes": "",
}


def _reject_result_keys(value: object) -> None:
    if isinstance(value, dict):
        assert _FORBIDDEN_KEYS.isdisjoint(value)
        for item in value.values():
            _reject_result_keys(item)
    elif isinstance(value, list):
        for item in value:
            _reject_result_keys(item)
