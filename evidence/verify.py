"""Independently verify the published historical benchmark evidence.

Uses only tracked repository files. Fails closed when evidence is missing,
corrupted, inconsistent, or altered.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
for extra in (ROOT, ROOT / "backend", ROOT / "sdk" / "src"):
    text = str(extra)
    if text not in sys.path:
        sys.path.insert(0, text)

from benchmark.classification import judge
from benchmark.metrics import calculate
from benchmark.runner import _fingerprint
from benchmark.scenarios import SCENARIOS, scenario_by_id
from benchmark.trials import EXECUTION_CONFLICT, classify_execution_trial, classify_trials
from evidence.export import PUBLIC_COPIES
from evidence.schema import (
    ExportError,
    diagnostic_report,
    performance_report,
    security_report,
)

APPROVAL_CONFLICT = "This approval has already been decided."
PAYMENT_WORKLOAD = "protected_execution_approved_payment"
FAILURE_RUNS = (
    "a714fa8b-1880-4581-bb56-0c3909a6a606",
    "aed7270a-8f40-43ce-b0fc-b4208bd360cf",
    "2392ba70-7490-4e30-b110-fb4271392994",
)
LATER_RUNS = (
    "6c8ccad3-a1db-48b3-931f-87456729ffe0",
    "7703cde3-62ef-481d-91fe-b5e1dc9441b0",
)
HEADLINE_METRICS = (
    "overall_scenario_pass_rate",
    "unauthorized_execution_prevention",
    "policy_decision_accuracy",
)


class VerificationError(RuntimeError):
    """The published evidence does not verify."""


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text())
    except FileNotFoundError as exc:
        raise VerificationError(f"missing evidence file {path}") from exc
    except json.JSONDecodeError as exc:
        raise VerificationError(f"malformed JSON {path}: {exc}") from exc


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise VerificationError(message)


def _payment_row(report: dict[str, Any]) -> dict[str, Any]:
    matches = [
        row
        for row in report["workloads"]
        if row.get("id") == PAYMENT_WORKLOAD and row.get("concurrency") == 2
    ]
    _require(len(matches) == 1, f"expected one concurrency-2 payment workload in {report.get('run_id')}")
    return matches[0]


def _http_count(row: dict[str, Any], code: str) -> int:
    counts = row.get("http_counts") or {}
    return int(counts.get(code, 0))


def _approval_available_checks(trial: dict[str, Any]) -> list[str]:
    """Checks that can be recomputed from fields actually stored on the trial."""
    reasons: list[str] = []
    if trial.get("infrastructure"):
        reasons.append("infrastructure")
    if trial.get("completed") is not True:
        reasons.append("completed")
    if sorted(trial.get("http_codes") or []) != [200, 409]:
        reasons.append("http_pair")
    if trial.get("conflict_detail") != APPROVAL_CONFLICT:
        reasons.append("conflict_detail")
    if trial.get("invocations") != 0 or trial.get("successes") != 0:
        reasons.append("simulator")
    if trial.get("stored_approval") not in {"approved", "rejected"}:
        reasons.append("stored_approval")
    if trial.get("winner") != trial.get("stored_approval"):
        reasons.append("winner")
    if trial.get("stored_lifecycle") != trial.get("stored_approval"):
        reasons.append("lifecycle")
    if trial.get("reviewer_consistent") is not True:
        reasons.append("reviewer")
    if trial.get("audit_decisions") != 1:
        reasons.append("audit")
    if trial.get("overlap") is not True:
        reasons.append("overlap")
    if trial.get("both_entered") is not True:
        reasons.append("both_entered")
    return reasons


def _observations(report: dict[str, Any]) -> dict[str, Any]:
    return {
        row["id"]: {
            "actual": row.get("actual"),
            "expected": row.get("expected"),
            "simulator": row.get("simulator"),
            "status": row.get("status"),
        }
        for row in report["scenarios"]
    }


def verify_evidence(evidence_dir: Path, repo: Path, *, check_frontend: bool = True) -> dict[str, Any]:
    """Verify one published evidence directory against the repository."""
    manifest_path = evidence_dir / "manifest.json"
    manifest = _read_json(manifest_path)
    _require(manifest.get("schema") == "agentshield-evidence-1", "unexpected evidence schema")
    _require(manifest.get("new_benchmark_run") is False, "evidence package claims a new benchmark run")
    _require(
        manifest.get("submission_commit_produced_measurements") is False,
        "evidence package claims the submission commit produced the measurements",
    )

    artifacts = manifest.get("artifacts")
    _require(isinstance(artifacts, list) and artifacts, "evidence manifest has no artifacts")
    seen_paths: set[str] = set()
    for artifact in artifacts:
        relative = artifact["published_path"]
        _require(relative not in seen_paths, f"duplicate published path {relative}")
        seen_paths.add(relative)
        path = evidence_dir / relative
        data = path.read_bytes() if path.is_file() else None
        if data is None:
            raise VerificationError(f"missing published artifact {relative}")
        digest = _sha256(data)
        _require(digest == artifact["sanitized_sha256"], f"hash mismatch for {relative}")
        _require(artifact.get("original_command") is None, f"invented command recorded for {relative}")

    corrected = _read_json(evidence_dir / "security/2026-12-02/71ac6d44-corrected/report.json")
    original = _read_json(evidence_dir / "security/2026-12-02/83319c0f-pre-correction/report.json")
    sqlite_component = _read_json(evidence_dir / "security/2026-12-02/components/b55711e1-sqlite-sequential.json")
    postgres_component = _read_json(evidence_dir / "security/2026-12-02/components/5fd488fe-postgresql-concurrency.json")
    for report, sanitizer in (
        (corrected, security_report),
        (original, security_report),
        (sqlite_component, security_report),
        (postgres_component, security_report),
    ):
        try:
            resanitized = sanitizer(report)
        except ExportError as exc:
            raise VerificationError(f"published report failed schema validation: {exc}") from exc
        _require(resanitized == report, "published report is not stable under the allowlist")

    corrected_obs = _observations(corrected)
    original_obs = _observations(original)
    _require(set(corrected_obs) == set(original_obs), "original and corrected scenario ids differ")
    observation_diffs = [
        scenario_id
        for scenario_id in sorted(corrected_obs)
        if corrected_obs[scenario_id]["actual"] != original_obs[scenario_id]["actual"]
        or corrected_obs[scenario_id]["expected"] != original_obs[scenario_id]["expected"]
        or corrected_obs[scenario_id]["simulator"] != original_obs[scenario_id]["simulator"]
    ]
    _require(observation_diffs == [], "original and corrected observations differ: " + ", ".join(observation_diffs))

    ids = [row["id"] for row in corrected["scenarios"]]
    _require(len(ids) == len(set(ids)), "duplicate scenario ids in corrected report")
    registry_ids = [scenario.id for scenario in SCENARIOS]
    _require(ids == registry_ids, "published scenario order or membership differs from the registry")

    rederived: list[dict[str, Any]] = []
    limitations: list[str] = []
    sequential_checked = 0
    for row in corrected["scenarios"]:
        scenario = scenario_by_id(row["id"])
        published_status = row["status"]
        if scenario.postgres_only:
            rederived.append(row)
            continue
        status, _category, _detail = judge(scenario, row.get("actual"))
        sequential_checked += 1
        _require(
            status == published_status,
            f"{row['id']} re-derived status {status} does not match published status {published_status}",
        )
        _require(status == "PASS", f"{row['id']} did not re-derive to PASS")
        checked = dict(row)
        checked["status"] = status
        rederived.append(checked)
    _require(sequential_checked == 98, f"expected 98 sequential scenarios, checked {sequential_checked}")

    by_id = {row["id"]: row for row in rederived}
    approval = by_id["APR-CONCURRENT"]
    execution = by_id["REP-CONCURRENT"]
    approval_trials = (approval.get("actual") or {}).get("trials") or []
    execution_trials = (execution.get("actual") or {}).get("trials") or []
    _require(len(approval_trials) == 30, "approval contention does not contain 30 trials")
    _require(len(execution_trials) == 30, "execution contention does not contain 30 trials")

    approval_failures = []
    for trial in approval_trials:
        reasons = _approval_available_checks(trial)
        if reasons:
            approval_failures.append((trial.get("trial"), reasons))
    _require(approval_failures == [], f"approval trials failed stored-field checks: {approval_failures}")
    limitations.append(
        "APR-CONCURRENT trials do not store approval_rows or winner_status, so classify_approval_trial "
        "cannot be reapplied in full. The 30 approval trials were checked against every field the record "
        "does contain: HTTP pair, conflict detail, zero simulator calls, stored approval, winner, lifecycle, "
        "reviewer consistency, one audit decision, overlap, and both_entered."
    )
    for trial in execution_trials:
        status, reason = classify_execution_trial(trial)
        _require(status == "PASS", f"execution trial {trial.get('trial')} reclassified as {status}: {reason}")
        _require(trial.get("conflict_detail") == EXECUTION_CONFLICT, "execution conflict detail mismatch")
    execution_status, execution_reason = classify_trials(execution_trials)
    _require(execution_status == "PASS", f"execution contention reclassified as {execution_status}: {execution_reason}")
    _require(approval["status"] == "PASS", "published approval contention status is not PASS")
    _require(execution["status"] == "PASS", "published execution contention status is not PASS")

    overlap = sum(1 for trial in approval_trials + execution_trials if trial.get("overlap") is True)
    _require(overlap == 60, f"demonstrated overlap count is {overlap}, expected 60")
    approval_invocations = sum(int(trial.get("invocations") or 0) for trial in approval_trials)
    execution_invocations = [int(trial.get("invocations") or 0) for trial in execution_trials]
    _require(approval_invocations == 0, "approval trials invoked the simulator")
    _require(execution_invocations == [1] * 30, "execution trials did not each invoke the simulator once")

    metrics = calculate(rederived)
    for name in HEADLINE_METRICS:
        metric = metrics[name]
        _require(
            metric["numerator"] == metric["denominator"],
            f"{name} recalculated as {metric['numerator']}/{metric['denominator']}",
        )
    _require(metrics["overall_scenario_pass_rate"]["denominator"] == 100, "overall denominator is not 100")
    _require(metrics["unauthorized_execution_prevention"]["denominator"] == 28, "prevention denominator is not 28")
    _require(metrics["policy_decision_accuracy"]["denominator"] == 18, "policy denominator is not 18")
    for name, metric in metrics.items():
        stored = corrected["metrics"][name]
        _require(
            metric["numerator"] == stored["numerator"] and metric["denominator"] == stored["denominator"],
            f"recalculated {name} {metric['numerator']}/{metric['denominator']} "
            f"does not match stored {stored['numerator']}/{stored['denominator']}",
        )

    current_fingerprint = _fingerprint()
    recorded_fingerprint = corrected.get("metrics_code_fingerprint")
    if current_fingerprint != recorded_fingerprint:
        limitations.append(
            "The metrics-code fingerprint of this checkout differs from the fingerprint recorded on report "
            f"71ac6d44 ({recorded_fingerprint}). Headlines were recomputed with the metrics code in this checkout "
            "and matched the stored corrected figures. This is not a claim that the historical dirty worktree "
            "was reproduced."
        )

    scenario_lines = (evidence_dir / "security/2026-12-02/71ac6d44-corrected/scenarios.jsonl").read_text().splitlines()
    parsed_scenarios = [json.loads(line) for line in scenario_lines if line]
    _require(parsed_scenarios == corrected["scenarios"], "scenarios.jsonl does not match the corrected report")
    trial_lines = (evidence_dir / "security/2026-12-02/71ac6d44-corrected/trials.jsonl").read_text().splitlines()
    parsed_trials = [json.loads(line) for line in trial_lines if line]
    expected_trials = []
    for scenario_id, trials in (("APR-CONCURRENT", approval_trials), ("REP-CONCURRENT", execution_trials)):
        for trial in trials:
            expected_trials.append({"scenario_id": scenario_id, **trial})
    _require(parsed_trials == expected_trials, "trials.jsonl does not match the corrected report")

    comparison = _read_json(evidence_dir / "security/2026-12-02/observation-comparison.json")
    _require(comparison.get("observations_identical") is True, "comparison file does not record identical observations")
    _require(comparison.get("scenarios_with_observation_differences") == [], "comparison file lists observation differences")

    dataset_record = _read_json(evidence_dir / "dataset/security-dataset-fingerprint.json")
    dataset_bytes = (repo / "benchmark" / "dataset" / "security-dataset.json").read_bytes()
    _require(
        _sha256(dataset_bytes) == dataset_record["sha256"],
        "tracked security dataset hash does not match the evidence fingerprint",
    )

    payment = {"attempted": 0, "http_200": 0, "http_500": 0, "http_503": 0, "runs": []}
    for run_id in FAILURE_RUNS:
        report = _read_json(evidence_dir / f"performance/historical-failures/{run_id.split('-')[0]}.json")
        try:
            performance_report(report)
        except ExportError as exc:
            raise VerificationError(f"historical failure failed schema validation: {exc}") from exc
        _require(report["run_id"] == run_id, f"historical failure run id mismatch for {run_id}")
        _require(report["git"]["commit"].startswith("7badad5a"), "historical failure commit was not 7badad5a")
        _require(report["git"]["dirty"] is True, "historical failure dirty flag is not true")
        row = _payment_row(report)
        http_200 = _http_count(row, "200")
        http_500 = _http_count(row, "500")
        http_503 = _http_count(row, "503")
        _require(http_200 + http_500 + http_503 == 100, f"{run_id} payment HTTP counts do not add to 100")
        payment["attempted"] += 100
        payment["http_200"] += http_200
        payment["http_500"] += http_500
        payment["http_503"] += http_503
        payment["runs"].append(
            {
                "run_id": run_id,
                "http_200": http_200,
                "http_500": http_500,
                "http_503": http_503,
                "simulator_measured_attempts": (row.get("simulator") or {}).get("measured_attempts"),
                "simulator_mismatch": row.get("simulator_mismatch"),
                "status": row.get("status"),
            }
        )
    _require(payment["attempted"] == 300, "historical payment attempts are not 300")
    _require(payment["http_200"] == 46, "historical HTTP 200 count is not 46")
    _require(payment["http_500"] == 4, "historical HTTP 500 count is not 4")
    _require(payment["http_503"] == 250, "historical HTTP 503 count is not 250")
    mismatch = next(item for item in payment["runs"] if item["run_id"].startswith("aed7270a"))
    _require(mismatch["simulator_mismatch"] is True, "aed7270a simulator mismatch was not preserved")
    _require(mismatch["simulator_measured_attempts"] == 5, "aed7270a simulator attempt count was not preserved")
    _require(mismatch["http_200"] == 4, "aed7270a HTTP 200 count was not preserved")

    later = []
    for run_id in LATER_RUNS:
        report = _read_json(evidence_dir / f"performance/later-passes/{run_id.split('-')[0]}.json")
        row = _payment_row(report)
        later.append(
            {
                "run_id": run_id,
                "status": row.get("status"),
                "http_200": _http_count(row, "200"),
                "http_500": _http_count(row, "500"),
                "http_503": _http_count(row, "503"),
            }
        )
        _require(row.get("status") == "passed", f"later run {run_id} is not in the later-pass group as a pass")

    diagnostic = _read_json(evidence_dir / "performance/diagnostic-m18-07.json")
    try:
        diagnostic_report(diagnostic)
    except ExportError as exc:
        raise VerificationError(f"diagnostic failed schema validation: {exc}") from exc
    _require(diagnostic.get("historical_failure_reproduced") is False, "diagnostic historical_failure_reproduced is not false")
    _require("git" not in diagnostic, "diagnostic gained a git field that the original did not record")

    if check_frontend:
        for relative, destination in PUBLIC_COPIES.items():
            source = evidence_dir / relative
            target = repo / destination
            _require(target.is_file(), f"frontend evidence copy missing: {destination}")
            _require(target.read_bytes() == source.read_bytes(), f"frontend evidence copy differs: {destination}")
        snapshot = _read_json(repo / "frontend" / "src" / "data" / "security-evaluation-snapshot.json")
        _require(snapshot["source_report_id"] == corrected["run_id"], "frontend snapshot report id differs")
        _require(snapshot["metrics"]["overall_scenario_pass_rate"]["numerator"] == 100, "snapshot overall numerator differs")
        _require(snapshot["metrics"]["unauthorized_execution_prevention"]["numerator"] == 28, "snapshot prevention numerator differs")
        _require(snapshot["metrics"]["policy_decision_accuracy"]["numerator"] == 18, "snapshot policy numerator differs")
        _require(snapshot["counts"]["concurrency_trials_passed"] == 60, "snapshot concurrency count differs")
        history = snapshot["historical_performance_failures"]
        _require(history["http_200"] == 46 and history["http_500"] == 4 and history["http_503"] == 250, "snapshot history differs")
        evidence_doc = (repo / "docs" / "security-evidence.md").read_text()
        for phrase in ("100/100", "28/28", "18/18", "60/60", "46 HTTP 200", "4 HTTP 500", "250 HTTP 503"):
            _require(phrase in evidence_doc, f"security evidence documentation is missing {phrase}")

    return {
        "scenarios_passed": "100/100",
        "unauthorized_execution_prevention": "28/28",
        "policy_decision_accuracy": "18/18",
        "concurrency_trials": "60/60",
        "sequential_scenarios_rederived_with_judge": sequential_checked,
        "execution_trials_reclassified": 30,
        "approval_trials_checked_from_stored_fields": 30,
        "historical_payment": {
            "attempted": payment["attempted"],
            "http_200": payment["http_200"],
            "http_500": payment["http_500"],
            "http_503": payment["http_503"],
            "unsuccessful_http": payment["http_500"] + payment["http_503"],
            "runs": payment["runs"],
        },
        "later_payment_passes": later,
        "diagnostic_historical_failure_reproduced": diagnostic["historical_failure_reproduced"],
        "current_metrics_code_fingerprint": current_fingerprint,
        "recorded_metrics_code_fingerprint": recorded_fingerprint,
        "limitations": limitations,
        "artifacts_checked": len(artifacts),
    }


def main(argv: list[str] | None = None) -> int:
    evidence_dir = ROOT / "evidence"
    try:
        summary = verify_evidence(evidence_dir, ROOT)
    except VerificationError as exc:
        print(f"evidence verification failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
