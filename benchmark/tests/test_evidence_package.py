"""Tests for the published historical evidence package.

Negative tests copy evidence into a temporary directory before altering it.
They do not modify the tracked artifacts.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest

from evidence.export import export_package
from evidence.schema import ExportError, bounded_string, security_report
from evidence.verify import VerificationError, verify_evidence

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "evidence"
ARCHIVE = Path("/Users/jeet/Documents/AgentShield-hackathon-archive-2026-12-05")


def test_published_evidence_verifies() -> None:
    summary = verify_evidence(EVIDENCE, ROOT)
    assert summary["scenarios_passed"] == "100/100"
    assert summary["unauthorized_execution_prevention"] == "28/28"
    assert summary["policy_decision_accuracy"] == "18/18"
    assert summary["concurrency_trials"] == "60/60"
    payment = summary["historical_payment"]
    assert payment["attempted"] == 300
    assert payment["http_200"] == 46
    assert payment["http_500"] == 4
    assert payment["http_503"] == 250
    assert payment["unsuccessful_http"] == 254
    mismatch = next(item for item in payment["runs"] if item["run_id"].startswith("aed7270a"))
    assert mismatch["simulator_mismatch"] is True
    assert mismatch["simulator_measured_attempts"] == 5
    assert summary["diagnostic_historical_failure_reproduced"] is False


def test_gitignore_still_excludes_private_results() -> None:
    text = (ROOT / ".gitignore").read_text()
    assert "benchmark/results/" in text


def test_secret_shapes_are_rejected() -> None:
    with pytest.raises(ExportError):
        bounded_string("postgres://user:secret@db.example/app", "sample")
    with pytest.raises(ExportError):
        bounded_string("Bearer super-secret-token", "sample")
    with pytest.raises(ExportError):
        security_report({"run_id": "x", "notes": "ignored", "unexpected": "value"})


def test_byte_tamper_is_rejected(tmp_path: Path) -> None:
    copied = tmp_path / "evidence"
    shutil.copytree(EVIDENCE, copied)
    target = copied / "security/2026-12-02/71ac6d44-corrected/report.json"
    original = target.read_bytes()
    target.write_bytes(original.replace(b"PASS", b"FAIL", 1))
    with pytest.raises(VerificationError, match="hash mismatch|malformed JSON"):
        verify_evidence(copied, ROOT, check_frontend=False)


def test_status_tamper_with_updated_hash_is_rejected(tmp_path: Path) -> None:
    copied = tmp_path / "evidence"
    shutil.copytree(EVIDENCE, copied)
    report_path = copied / "security/2026-12-02/71ac6d44-corrected/report.json"
    report = json.loads(report_path.read_text())
    target = next(row for row in report["scenarios"] if row["id"] == "POL-ALLOW-EMAIL")
    assert target["status"] == "PASS"
    target["status"] = "FAIL"
    payload = (json.dumps(report, indent=2, sort_keys=True) + "\n").encode()
    report_path.write_bytes(payload)

    jsonl_path = copied / "security/2026-12-02/71ac6d44-corrected/scenarios.jsonl"
    rows = [json.loads(line) for line in jsonl_path.read_text().splitlines() if line]
    for row in rows:
        if row["id"] == "POL-ALLOW-EMAIL":
            row["status"] = "FAIL"
    jsonl_path.write_text("".join(json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n" for row in rows))

    manifest_path = copied / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    replacements = {
        "security/2026-12-02/71ac6d44-corrected/report.json": payload,
        "security/2026-12-02/71ac6d44-corrected/scenarios.jsonl": jsonl_path.read_bytes(),
    }
    for artifact in manifest["artifacts"]:
        if artifact["published_path"] in replacements:
            artifact["sanitized_sha256"] = hashlib.sha256(replacements[artifact["published_path"]]).hexdigest()
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")

    with pytest.raises(VerificationError, match="POL-ALLOW-EMAIL"):
        verify_evidence(copied, ROOT, check_frontend=False)


def test_missing_artifact_is_rejected(tmp_path: Path) -> None:
    copied = tmp_path / "evidence"
    shutil.copytree(EVIDENCE, copied)
    (copied / "security/2026-12-02/71ac6d44-corrected/trials.jsonl").unlink()
    with pytest.raises(VerificationError, match="missing published artifact"):
        verify_evidence(copied, ROOT, check_frontend=False)


def test_export_reproduces_published_hashes(tmp_path: Path) -> None:
    source = ROOT / "benchmark" / "results"
    if not (source / "71ac6d44-3e79-4bf4-b45b-7b5d08dff390.json").is_file():
        pytest.skip("private benchmark results are not present")
    export_package(source, tmp_path / "evidence", copy_frontend=False)
    published = json.loads((EVIDENCE / "manifest.json").read_text())
    regenerated = json.loads((tmp_path / "evidence" / "manifest.json").read_text())
    published_hashes = {item["published_path"]: item["sanitized_sha256"] for item in published["artifacts"]}
    regenerated_hashes = {item["published_path"]: item["sanitized_sha256"] for item in regenerated["artifacts"]}
    assert regenerated_hashes == published_hashes


def test_frontend_download_paths_are_present() -> None:
    page = (ROOT / "frontend" / "src" / "app" / "evaluation.jsx").read_text()
    for href in (
        "/evidence/corrected-report.json",
        "/evidence/scenarios.jsonl",
        "/evidence/trials.jsonl",
        "/evidence/historical-failures/a714fa8b.json",
        "/evidence/historical-failures/aed7270a.json",
        "/evidence/historical-failures/2392ba70.json",
        "/evidence/manifest.json",
        "/evidence/HOW-TO-VERIFY.txt",
    ):
        assert href in page
        assert (ROOT / "frontend" / "public" / href.removeprefix("/")).is_file()


def test_offline_archive_still_matches_manifest() -> None:
    sums = ARCHIVE / "SHA256SUMS"
    if not sums.is_file():
        pytest.skip("offline archive is not on this machine")
    import subprocess

    completed = subprocess.run(
        ["shasum", "-a", "256", "-c", str(sums)],
        cwd=ARCHIVE / "benchmark-results",
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr
