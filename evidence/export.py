"""Build the tracked evidence package from local benchmark artifacts.

Reads originals and writes sanitized files under evidence/. Never writes back
to the source directory or the offline archive.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from pathlib import Path
from typing import Any, Callable

from evidence.schema import diagnostic_report, performance_report, security_report

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = Path(__file__).resolve().parent

Sanitizer = Callable[[Any], dict[str, Any]]

SOURCES: tuple[dict[str, Any], ...] = (
    {
        "role": "corrected_security_report",
        "source": "71ac6d44-3e79-4bf4-b45b-7b5d08dff390.json",
        "published": "security/2026-12-02/71ac6d44-corrected/report.json",
        "sanitize": security_report,
        "group": "corrected_security",
    },
    {
        "role": "pre_correction_security_report",
        "source": "83319c0f-52f7-486f-adc1-374b32a8ffc3.json",
        "published": "security/2026-12-02/83319c0f-pre-correction/report.json",
        "sanitize": security_report,
        "group": "original_security",
    },
    {
        "role": "sqlite_component",
        "source": "b55711e1-70c3-4dab-87ec-353102602d9c.json",
        "published": "security/2026-12-02/components/b55711e1-sqlite-sequential.json",
        "sanitize": security_report,
        "group": "component",
    },
    {
        "role": "postgresql_concurrency_component",
        "source": "5fd488fe-c267-4514-bd1b-1c1eb120713e.json",
        "published": "security/2026-12-02/components/5fd488fe-postgresql-concurrency.json",
        "sanitize": security_report,
        "group": "component",
    },
    {
        "role": "historical_payment_failure",
        "source": "a714fa8b-1880-4581-bb56-0c3909a6a606.json",
        "published": "performance/historical-failures/a714fa8b.json",
        "sanitize": performance_report,
        "group": "historical_failure",
    },
    {
        "role": "historical_payment_failure",
        "source": "aed7270a-8f40-43ce-b0fc-b4208bd360cf.json",
        "published": "performance/historical-failures/aed7270a.json",
        "sanitize": performance_report,
        "group": "historical_failure",
    },
    {
        "role": "historical_payment_failure",
        "source": "2392ba70-7490-4e30-b110-fb4271392994.json",
        "published": "performance/historical-failures/2392ba70.json",
        "sanitize": performance_report,
        "group": "historical_failure",
    },
    {
        "role": "later_payment_pass",
        "source": "6c8ccad3-a1db-48b3-931f-87456729ffe0.json",
        "published": "performance/later-passes/6c8ccad3.json",
        "sanitize": performance_report,
        "group": "later_pass",
    },
    {
        "role": "later_payment_pass",
        "source": "7703cde3-62ef-481d-91fe-b5e1dc9441b0.json",
        "published": "performance/later-passes/7703cde3.json",
        "sanitize": performance_report,
        "group": "later_pass",
    },
    {
        "role": "diagnostic",
        "source": "diagnostic-m18-07.json",
        "published": "performance/diagnostic-m18-07.json",
        "sanitize": diagnostic_report,
        "group": "diagnostic",
    },
)

PUBLIC_COPIES = {
    "security/2026-12-02/71ac6d44-corrected/report.json": "frontend/public/evidence/corrected-report.json",
    "security/2026-12-02/71ac6d44-corrected/scenarios.jsonl": "frontend/public/evidence/scenarios.jsonl",
    "security/2026-12-02/71ac6d44-corrected/trials.jsonl": "frontend/public/evidence/trials.jsonl",
    "security/2026-12-02/83319c0f-pre-correction/report.json": "frontend/public/evidence/pre-correction-report.json",
    "performance/historical-failures/a714fa8b.json": "frontend/public/evidence/historical-failures/a714fa8b.json",
    "performance/historical-failures/aed7270a.json": "frontend/public/evidence/historical-failures/aed7270a.json",
    "performance/historical-failures/2392ba70.json": "frontend/public/evidence/historical-failures/2392ba70.json",
    "performance/later-passes/6c8ccad3.json": "frontend/public/evidence/later-passes/6c8ccad3.json",
    "performance/later-passes/7703cde3.json": "frontend/public/evidence/later-passes/7703cde3.json",
    "performance/diagnostic-m18-07.json": "frontend/public/evidence/diagnostic-m18-07.json",
    "HOW-TO-VERIFY.txt": "frontend/public/evidence/HOW-TO-VERIFY.txt",
    "manifest.json": "frontend/public/evidence/manifest.json",
}

TRANSFORMATION = (
    "Allowlist copy with sorted keys and stable JSON. No observation fields were removed. "
    "Strings were rejected rather than redacted if a secret shape was present. "
    "The original artifact was not modified."
)


def canonical(value: Any) -> bytes:
    return (json.dumps(value, indent=2, sort_keys=True) + "\n").encode()


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def jsonl(rows: list[dict[str, Any]]) -> bytes:
    lines = [json.dumps(row, sort_keys=True, separators=(",", ":")) for row in rows]
    return ("\n".join(lines) + "\n").encode()


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _provenance(published: dict[str, Any], original_sha: str, sanitized_sha: str, source_name: str) -> dict[str, Any]:
    git = published.get("git") if isinstance(published.get("git"), dict) else {}
    environment = published.get("environment") if isinstance(published.get("environment"), dict) else {}
    metadata = published.get("metadata") if isinstance(published.get("metadata"), dict) else {}
    return {
        "run_id": published.get("run_id"),
        "generated_at": published.get("generated_at"),
        "git_commit": git.get("commit"),
        "dirty_worktree": git.get("dirty"),
        "worktree_diff_preserved": False if git.get("dirty") is True else None,
        "dataset_fingerprint": None,
        "source_fingerprint": published.get("source_fingerprint"),
        "metrics_code_fingerprint": published.get("metrics_code_fingerprint"),
        "database": environment.get("database") or environment.get("concurrency_database"),
        "database_version": metadata.get("database_version"),
        "dependency_versions": metadata.get("dependencies"),
        "benchmark_configuration": {
            "suite": published.get("suite"),
            "schema_version": published.get("schema_version"),
            "implementation_version": published.get("implementation_version"),
            "metrics_scope": published.get("metrics_scope"),
            "pool_class": metadata.get("pool_class"),
        },
        "original_command": None,
        "original_command_recorded": False,
        "source_file": source_name,
        "original_sha256": original_sha,
        "sanitized_sha256": sanitized_sha,
        "sanitization": TRANSFORMATION,
    }


def _scenario_rows(report: dict[str, Any]) -> list[dict[str, Any]]:
    return list(report["scenarios"])


def _trial_rows(report: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for scenario in report["scenarios"]:
        actual = scenario.get("actual") or {}
        trials = actual.get("trials") or []
        for trial in trials:
            rows.append({"scenario_id": scenario["id"], **trial})
    return rows


def _comparison(corrected: dict[str, Any], original: dict[str, Any]) -> dict[str, Any]:
    corrected_rows = {row["id"]: row for row in corrected["scenarios"]}
    original_rows = {row["id"]: row for row in original["scenarios"]}
    if set(corrected_rows) != set(original_rows):
        raise SystemExit("corrected and pre-correction scenario ids differ")
    differing = [
        scenario_id
        for scenario_id in sorted(corrected_rows)
        if corrected_rows[scenario_id].get("actual") != original_rows[scenario_id].get("actual")
        or corrected_rows[scenario_id].get("simulator") != original_rows[scenario_id].get("simulator")
        or corrected_rows[scenario_id].get("expected") != original_rows[scenario_id].get("expected")
    ]
    metric_differences = []
    names = sorted(set(corrected["metrics"]) | set(original["metrics"]))
    for name in names:
        left = original["metrics"].get(name)
        right = corrected["metrics"].get(name)
        if left == right:
            continue
        metric_differences.append(
            {
                "metric": name,
                "pre_correction_numerator": None if left is None else left["numerator"],
                "pre_correction_denominator": None if left is None else left["denominator"],
                "corrected_numerator": None if right is None else right["numerator"],
                "corrected_denominator": None if right is None else right["denominator"],
            }
        )
    return {
        "observations_identical": differing == [],
        "scenarios_with_observation_differences": differing,
        "metric_differences": metric_differences,
        "explanation": (
            "The pre-correction report 83319c0f and the corrected report 71ac6d44 carry the same "
            "scenario observations. Their metric denominators differ because 71ac6d44 recalculated "
            "membership. Approval refusal moved from the broader approval set to the refusal subset. "
            "False-positive and false-negative rates moved from the whole policy set to the allow "
            "set and the restricted set. Block relaxation and approval relaxation were added as "
            "separate lower-is-better rates. The corrected report did not replace any actual outcome "
            "with an expected outcome."
        ),
    }


def how_to_verify() -> str:
    return """Verify AgentShield historical benchmark evidence

These files are sanitized historical observations from 2026-12-02.
They are not a new benchmark run, and they are not a claim that AgentShield is universally secure.

The security measurements were produced from a dirty worktree at 8a760b09ccf37810adbd48901dd47f3244295da1.
The performance measurements were produced from a dirty worktree at 7badad5a5c080f7c209a40de6468bc1028d219da.
Neither worktree diff was preserved. Commit cdbc06c393b0844252e84d48aabebae754763eb8 is the published tree.
It did not produce these measurements.

Checksums show that a published file still matches the recorded bytes.
They do not by themselves prove that the original observations were correct.
Checking this package is not the same as reproducing the historical environment.

From the repository root:

    PYTHONPATH="backend:sdk/src:." python evidence/verify.py

The command uses only tracked files. It does not need production credentials, Supabase, Gemini, a running backend, or the private benchmark/results directory.

An unsuccessful HTTP response does not prove the underlying operation did not execute.
The three historical payment failures remain unresolved. Later passing runs are stored separately and do not establish the cause.
"""


def export_package(source_dir: Path, evidence_dir: Path, *, copy_frontend: bool) -> dict[str, Any]:
    """Sanitize the selected originals into evidence_dir."""
    if evidence_dir.resolve() == source_dir.resolve():
        raise SystemExit("refusing to write evidence into the source directory")
    artifacts: list[dict[str, Any]] = []
    sanitized: dict[str, dict[str, Any]] = {}

    for spec in SOURCES:
        source_path = source_dir / spec["source"]
        raw = source_path.read_bytes()
        published = spec["sanitize"](json.loads(raw))
        payload = canonical(published)
        destination = evidence_dir / spec["published"]
        _write(destination, payload)
        record = {
            "role": spec["role"],
            "group": spec["group"],
            "published_path": spec["published"],
            **_provenance(published, sha256(raw), sha256(payload), spec["source"]),
        }
        artifacts.append(record)
        sanitized[spec["role"] + ":" + spec["source"]] = published

    corrected = sanitized["corrected_security_report:71ac6d44-3e79-4bf4-b45b-7b5d08dff390.json"]
    original = sanitized["pre_correction_security_report:83319c0f-52f7-486f-adc1-374b32a8ffc3.json"]

    scenarios_path = "security/2026-12-02/71ac6d44-corrected/scenarios.jsonl"
    scenario_bytes = jsonl(_scenario_rows(corrected))
    _write(evidence_dir / scenarios_path, scenario_bytes)
    artifacts.append(
        {
            "role": "corrected_security_scenarios",
            "group": "corrected_security",
            "published_path": scenarios_path,
            "run_id": corrected.get("run_id"),
            "generated_at": corrected.get("generated_at"),
            "git_commit": corrected["git"]["commit"],
            "dirty_worktree": True,
            "worktree_diff_preserved": False,
            "dataset_fingerprint": None,
            "source_fingerprint": corrected.get("source_fingerprint"),
            "metrics_code_fingerprint": corrected.get("metrics_code_fingerprint"),
            "database": corrected["environment"].get("database"),
            "database_version": None,
            "dependency_versions": None,
            "benchmark_configuration": {"suite": corrected.get("suite"), "metrics_scope": corrected.get("metrics_scope")},
            "original_command": None,
            "original_command_recorded": False,
            "source_file": "71ac6d44-3e79-4bf4-b45b-7b5d08dff390.json",
            "original_sha256": next(item["original_sha256"] for item in artifacts if item["published_path"].endswith("71ac6d44-corrected/report.json")),
            "sanitized_sha256": sha256(scenario_bytes),
            "sanitization": "JSONL extract of sanitized scenarios. One scenario per line. No fields removed.",
        }
    )

    trials_path = "security/2026-12-02/71ac6d44-corrected/trials.jsonl"
    trial_bytes = jsonl(_trial_rows(corrected))
    _write(evidence_dir / trials_path, trial_bytes)
    artifacts.append(
        {
            "role": "concurrency_trials",
            "group": "concurrency_trials",
            "published_path": trials_path,
            "run_id": corrected.get("run_id"),
            "generated_at": corrected.get("generated_at"),
            "git_commit": corrected["git"]["commit"],
            "dirty_worktree": True,
            "worktree_diff_preserved": False,
            "dataset_fingerprint": None,
            "source_fingerprint": corrected.get("source_fingerprint"),
            "metrics_code_fingerprint": corrected.get("metrics_code_fingerprint"),
            "database": "postgresql",
            "database_version": None,
            "dependency_versions": None,
            "benchmark_configuration": {"suite": "postgresql_concurrency"},
            "original_command": None,
            "original_command_recorded": False,
            "source_file": "71ac6d44-3e79-4bf4-b45b-7b5d08dff390.json",
            "original_sha256": next(item["original_sha256"] for item in artifacts if item["published_path"].endswith("71ac6d44-corrected/report.json")),
            "sanitized_sha256": sha256(trial_bytes),
            "sanitization": "JSONL extract of sanitized trials. scenario_id was added so each line identifies its scenario. Trial fields were not removed.",
        }
    )

    comparison = _comparison(corrected, original)
    comparison_path = "security/2026-12-02/observation-comparison.json"
    comparison_bytes = canonical(comparison)
    _write(evidence_dir / comparison_path, comparison_bytes)
    artifacts.append(
        {
            "role": "observation_comparison",
            "group": "integrity",
            "published_path": comparison_path,
            "run_id": None,
            "generated_at": None,
            "git_commit": None,
            "dirty_worktree": None,
            "worktree_diff_preserved": False,
            "dataset_fingerprint": None,
            "source_fingerprint": None,
            "metrics_code_fingerprint": None,
            "database": None,
            "database_version": None,
            "dependency_versions": None,
            "benchmark_configuration": None,
            "original_command": None,
            "original_command_recorded": False,
            "source_file": None,
            "original_sha256": None,
            "sanitized_sha256": sha256(comparison_bytes),
            "sanitization": "Derived comparison of the two sanitized security reports. Not an original measurement.",
        }
    )

    dataset_path = ROOT / "benchmark" / "dataset" / "security-dataset.json"
    dataset_hash = sha256(dataset_path.read_bytes())
    fingerprint = {
        "path": "benchmark/dataset/security-dataset.json",
        "sha256": dataset_hash,
        "role": "expected_scenario_definitions",
        "note": (
            "This file is generated from benchmark/scenarios.py. It defines expected outcomes. "
            "It does not contain historical observations. The verifier uses the scenario registry in code "
            "and checks that this file's hash still matches."
        ),
    }
    fingerprint_path = "dataset/security-dataset-fingerprint.json"
    fingerprint_bytes = canonical(fingerprint)
    _write(evidence_dir / fingerprint_path, fingerprint_bytes)
    artifacts.append(
        {
            "role": "dataset_fingerprint",
            "group": "dataset",
            "published_path": fingerprint_path,
            "run_id": None,
            "generated_at": None,
            "git_commit": None,
            "dirty_worktree": None,
            "worktree_diff_preserved": None,
            "dataset_fingerprint": dataset_hash,
            "source_fingerprint": None,
            "metrics_code_fingerprint": None,
            "database": None,
            "database_version": None,
            "dependency_versions": None,
            "benchmark_configuration": None,
            "original_command": None,
            "original_command_recorded": False,
            "source_file": "benchmark/dataset/security-dataset.json",
            "original_sha256": dataset_hash,
            "sanitized_sha256": sha256(fingerprint_bytes),
            "sanitization": "Fingerprint record only. The dataset file itself stays at its existing tracked path.",
        }
    )

    instructions = how_to_verify()
    instructions_path = evidence_dir / "HOW-TO-VERIFY.txt"
    instruction_bytes = instructions.encode()
    _write(instructions_path, instruction_bytes)
    artifacts.append(
        {
            "role": "verification_instructions",
            "group": "reproduction",
            "published_path": "HOW-TO-VERIFY.txt",
            "run_id": None,
            "generated_at": None,
            "git_commit": None,
            "dirty_worktree": None,
            "worktree_diff_preserved": None,
            "dataset_fingerprint": None,
            "source_fingerprint": None,
            "metrics_code_fingerprint": None,
            "database": None,
            "database_version": None,
            "dependency_versions": None,
            "benchmark_configuration": None,
            "original_command": None,
            "original_command_recorded": False,
            "source_file": None,
            "original_sha256": None,
            "sanitized_sha256": sha256(instruction_bytes),
            "sanitization": "Authored verification instructions. Not a measurement.",
        }
    )

    manifest = {
        "schema": "agentshield-evidence-1",
        "phase": "historical evidence publication",
        "new_benchmark_run": False,
        "submission_commit": "cdbc06c393b0844252e84d48aabebae754763eb8",
        "submission_commit_produced_measurements": False,
        "measurement_commits": [
            {
                "commit": "8a760b09ccf37810adbd48901dd47f3244295da1",
                "dirty": True,
                "diff_preserved": False,
                "covers": "100-scenario security reports, including 71ac6d44 and 83319c0f",
            },
            {
                "commit": "7badad5a5c080f7c209a40de6468bc1028d219da",
                "dirty": True,
                "diff_preserved": False,
                "covers": "PostgreSQL performance runs, including the three historical payment failures and the later passes",
            },
        ],
        "disclosures": [
            "Checksums establish that a published artifact still has the recorded bytes. They are not independent proof that the original observations were correct.",
            "Verifying these files is distinct from reproducing the historical environment. The dirty worktree diffs were not preserved.",
            "No original benchmark command line was recorded in the source artifacts, so none is published.",
            "Dependency versions were recorded on the performance artifacts and were not recorded on the security artifacts.",
            "The diagnostic artifact does not record a git commit.",
            "An unsuccessful HTTP response does not prove the underlying operation did not execute.",
            "Later passing performance runs are separate from the historical failures. They do not establish the root cause and do not prove a fix.",
            "This package does not claim that AgentShield is 100% secure.",
        ],
        "artifacts": artifacts,
    }
    manifest_bytes = canonical(manifest)
    _write(evidence_dir / "manifest.json", manifest_bytes)

    if copy_frontend:
        for relative, destination in PUBLIC_COPIES.items():
            target = ROOT / destination
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(evidence_dir / relative, target)
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export sanitized historical benchmark evidence.")
    parser.add_argument("--source", type=Path, default=ROOT / "benchmark" / "results")
    parser.add_argument("--output", type=Path, default=EVIDENCE)
    parser.add_argument("--skip-frontend", action="store_true")
    args = parser.parse_args(argv)
    export_package(args.source, args.output, copy_frontend=not args.skip_frontend)
    print(f"wrote {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
