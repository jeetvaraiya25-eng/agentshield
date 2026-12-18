"""Checks for opt-in investigation tooling. These tests do not open PostgreSQL."""

import pytest

from app.database import diagnostics
from benchmark.investigation_phase3 import _fingerprint, _reject_url, _skipped, _stage
from benchmark.performance import _INVESTIGATION_ROWS, _observe


def test_diagnostic_notes_stay_empty_when_the_flag_is_off(monkeypatch) -> None:
    diagnostics._NOTES.clear()
    monkeypatch.setattr(diagnostics, "_ENABLED", False)
    diagnostics.note("claim_failed", error_class="OperationalError", sqlstate="08006", password="not-stored")
    assert diagnostics.snapshot() == []


def test_default_note_cap_remains_400(monkeypatch) -> None:
    diagnostics._NOTES.clear()
    monkeypatch.setattr(diagnostics, "_ENABLED", True)
    monkeypatch.delenv("AGENTSHIELD_INVESTIGATION", raising=False)
    for _ in range(401):
        diagnostics.note("phase", error_class="OperationalError")
    assert len(diagnostics.snapshot()) == 400
    diagnostics._NOTES.clear()


def test_investigation_note_cap_is_opt_in(monkeypatch) -> None:
    diagnostics._NOTES.clear()
    monkeypatch.setattr(diagnostics, "_ENABLED", True)
    monkeypatch.setenv("AGENTSHIELD_INVESTIGATION", "1")
    for _ in range(401):
        diagnostics.note("phase", sqlstate="08006")
    assert len(diagnostics.snapshot()) == 401
    diagnostics._NOTES.clear()


def test_diagnostic_notes_drop_urls_and_unknown_fields(monkeypatch) -> None:
    diagnostics._NOTES.clear()
    monkeypatch.setattr(diagnostics, "_ENABLED", True)
    diagnostics.note("phase", error_class="postgresql://user:secret@host/db", extra="secret")
    item = diagnostics.snapshot()[-1]
    assert item == {"phase": "phase"}
    diagnostics._NOTES.clear()


def test_observe_records_nothing_until_investigation_mode(monkeypatch) -> None:
    before = len(_INVESTIGATION_ROWS)
    monkeypatch.delenv("AGENTSHIELD_INVESTIGATION", raising=False)
    sample = {"latency_ms": 1.0, "classification": "success", "http": 200}
    assert _observe(sample, "action-1") is sample
    assert "action_id" not in sample
    assert len(_INVESTIGATION_ROWS) == before
    monkeypatch.setenv("AGENTSHIELD_INVESTIGATION", "1")
    recorded = _observe({"latency_ms": 1.0, "classification": "failed", "http": 503}, "action-2")
    assert recorded["classification"] == "failed"
    assert recorded["action_id"] == "action-2"
    assert _INVESTIGATION_ROWS[-1]["http"] == 503
    _INVESTIGATION_ROWS.pop()


def test_source_fingerprint_includes_the_runner_and_skips_local_trees() -> None:
    digest, files = _fingerprint()
    assert "benchmark/investigation_phase3.py" in files
    assert all(not _skipped(path) for path in files)
    assert not any(".venv" in path or "node_modules" in path or "__pycache__" in path for path in files)
    assert len(digest) == 64


def test_investigation_url_rejects_supabase_and_non_local_targets() -> None:
    with pytest.raises(SystemExit):
        _reject_url("postgresql://agentshield:pw@db.supabase.co:5433/agentshield_test")
    with pytest.raises(SystemExit):
        _reject_url("postgresql://agentshield:pw@127.0.0.1:5432/postgres?sslmode=require")
    _reject_url("postgresql://agentshield:pw@127.0.0.1:5433/agentshield_test")


def test_failure_stage_names_the_gap_around_the_simulator() -> None:
    assert _stage(200, ["claim_committed", "simulator_start", "simulator_done"]) == "completed"
    assert _stage(503, []) == "before_claim"
    assert _stage(503, ["claim_committed"]) == "after_claim_before_simulator"
    assert _stage(503, ["claim_committed", "simulator_start"]) == "during_simulator"
    assert _stage(503, ["claim_committed", "simulator_start", "simulator_done"]) == "after_simulator"
