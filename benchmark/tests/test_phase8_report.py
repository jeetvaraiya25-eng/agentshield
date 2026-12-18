"""Verifier tests for the Phase 8 report. They do not run the benchmark."""

import copy
import shutil
from pathlib import Path

import pytest

from benchmark.phase8_benchmark import cases, implementation_fingerprint, source_fingerprint, verify_phase8_report
from benchmark.provenance import ROOT, _hash_files, implementation_fingerprint as provenance_fingerprint
from benchmark.provenance import implementation_paths


def _report() -> dict:
    observations = []
    for case in cases():
        observations.append(
            {
                "scenario_id": case["scenario_id"],
                "expected_decision": case["expected_decision"],
                "actual_decision": case["expected_decision"],
                "expected_reason_code": case["expected_reason_code"],
                "actual_reason_code": case["expected_reason_code"],
                "expected_simulator_invocations": case["expected_simulator_invocations"],
                "actual_simulator_invocations": case["expected_simulator_invocations"],
                "http": 201,
                "status": "PASS",
            }
        )
    return {
        "schema_version": "phase8-adversarial-dataset-1",
        "dataset_fingerprint": source_fingerprint(),
        "implementation_fingerprint": implementation_fingerprint(),
        "fingerprint_scope": "working-tree-source",
        "passed": len(observations),
        "failed": 0,
        "scenarios": observations,
    }


def test_declared_ids_are_unique_and_fingerprints_differ():
    ids = [item["scenario_id"] for item in cases()]
    assert len(ids) == len(set(ids))
    assert source_fingerprint() != provenance_fingerprint()


def test_verifier_accepts_a_complete_report():
    verify_phase8_report(_report())


def test_verifier_rejects_hidden_failures_and_bad_fingerprints():
    missing = _report()
    missing["scenarios"] = missing["scenarios"][:-1]
    missing["passed"] -= 1
    with pytest.raises(ValueError, match="scenario set"):
        verify_phase8_report(missing)
    hidden = _report()
    hidden["scenarios"][0]["actual_decision"] = "ALLOW" if hidden["scenarios"][0]["expected_decision"] != "ALLOW" else "BLOCK"
    hidden["scenarios"][0]["status"] = "PASS"
    with pytest.raises(ValueError, match="hidden"):
        verify_phase8_report(hidden)
    dataset = _report()
    dataset["dataset_fingerprint"] = "0" * 64
    with pytest.raises(ValueError, match="dataset fingerprint"):
        verify_phase8_report(dataset)
    implementation = _report()
    implementation["implementation_fingerprint"] = "1" * 64
    with pytest.raises(ValueError, match="implementation fingerprint"):
        verify_phase8_report(implementation)
    duplicate = _report()
    duplicate["scenarios"].append(copy.deepcopy(duplicate["scenarios"][0]))
    with pytest.raises(ValueError, match="duplicate"):
        verify_phase8_report(duplicate)
    counts = _report()
    counts["passed"] = counts["passed"] - 1
    with pytest.raises(ValueError, match="summary"):
        verify_phase8_report(counts)


def test_changing_source_bytes_changes_the_implementation_fingerprint(tmp_path):
    sample = tmp_path / "backend" / "app" / "sample.py"
    sample.parent.mkdir(parents=True)
    sample.write_text("value = 1\n")
    first = _hash_files([sample], tmp_path)
    sample.write_text("value = 2\n")
    second = _hash_files([sample], tmp_path)
    assert first != second


def test_virtualenv_sources_are_excluded(tmp_path):
    app = tmp_path / "backend" / "app"
    app.mkdir(parents=True)
    (app / "sample.py").write_text("value = 1\n")
    vendored = app / ".venv" / "pkg.py"
    vendored.parent.mkdir()
    vendored.write_text("value = 9\n")
    for name in ("backend/requirements.txt", "sdk/pyproject.toml", "benchmark/requirements.txt"):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x\n")
    paths = [item.relative_to(tmp_path).as_posix() for item in implementation_paths(tmp_path)]
    assert "backend/app/sample.py" in paths
    assert all(".venv" not in item for item in paths)


def test_an_isolated_source_snapshot_has_the_same_fingerprint(tmp_path):
    for path in implementation_paths(ROOT):
        destination = tmp_path / path.relative_to(ROOT)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, destination)
    assert provenance_fingerprint(tmp_path) == provenance_fingerprint(ROOT)
