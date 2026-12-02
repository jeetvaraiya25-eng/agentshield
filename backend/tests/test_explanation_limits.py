"""Per-process explanation limits. Clocks and providers are fake. No network call is made."""

import json
import threading
import uuid
from datetime import datetime, timezone

import pytest

from app.config import settings
from app.security.explanation_facts import build_explanation_facts
from app.security.explanation_limits import ExplanationGate
from app.security.gemini_explainer import explain

FIXED = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)
SECRET_KEY = "synthetic-gemini-key"


def _user(number: int) -> str:
    return str(uuid.UUID(int=number))


def _facts(**overrides):
    values = {
        "decision": "ALLOW",
        "tool": "email",
        "action": "send",
        "action_status": "allowed",
        "execution_status": "not_started",
        "has_approval": False,
        "now": FIXED,
    }
    values.update(overrides)
    return build_explanation_facts(**values)


def _enable(monkeypatch, **overrides):
    monkeypatch.setattr(settings, "gemini_enabled", True)
    monkeypatch.setattr(settings, "gemini_api_key", SECRET_KEY)
    monkeypatch.setattr(settings, "gemini_model", "gemini-3.5-flash-lite")
    monkeypatch.setattr(settings, "gemini_timeout_seconds", "8")
    monkeypatch.setattr(settings, "gemini_max_output_tokens", "256")
    monkeypatch.setattr(settings, "gemini_max_output_chars", "500")
    monkeypatch.setattr(settings, "gemini_max_concurrent_requests", "2")
    monkeypatch.setattr(settings, "gemini_user_requests_per_minute", "10")
    monkeypatch.setattr(settings, "gemini_global_requests_per_minute", "30")
    monkeypatch.setattr(settings, "gemini_rate_limit_max_users", "1000")
    for name, value in overrides.items():
        monkeypatch.setattr(settings, name, value)


def _envelope(text: str) -> bytes:
    return json.dumps(
        {"candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": "STOP"}]}
    ).encode()


class _Transport:
    def __init__(self, text=None, error=None, status=None, body=b"", probe=None):
        self.text = text
        self.error = error
        self.status = status
        self.body = body
        self.probe = probe
        self.calls = []
        self.closed = False
        self._lock = threading.Lock()

    def __call__(self, request):
        with self._lock:
            self.calls.append(request)
        if self.probe is not None:
            self.probe()
        if self.error is not None:
            raise self.error
        if self.status is not None:
            return self.status, self.body
        return 200, _envelope("" if self.text is None else self.text)

    def close(self):
        self.closed = True


def _ok():
    return json_statement("allow_not_started")


def json_statement(code: str) -> str:
    return '{"statement":"' + code + '"}'


def _limits(gate: ExplanationGate, user: str, **overrides) -> str:
    values = {
        "concurrency": 8,
        "user_limit": 10,
        "global_limit": 30,
        "max_users": 1000,
    }
    values.update(overrides)
    return gate.begin(user, **values)


def test_user_window_allows_ten_then_falls_back_and_reopens():
    clock = {"now": 1_000.0}
    limiter = ExplanationGate(clock=lambda: clock["now"])
    user = _user(1)
    for _ in range(10):
        assert _limits(limiter, user, concurrency=4) == "ready"
        limiter.release()
    assert _limits(limiter, user, concurrency=4) == "limited"
    assert limiter.snapshot()["active"] == 0
    assert limiter.snapshot()["user_attempts"][user] == 10
    clock["now"] = 1_060.0
    assert _limits(limiter, user, concurrency=4) == "ready"
    limiter.release()
    assert limiter.snapshot()["user_attempts"][user] == 1


def test_users_are_independent_and_the_global_budget_is_shared():
    limiter = ExplanationGate(clock=lambda: 50.0)
    first, second = _user(1), _user(2)
    for _ in range(10):
        assert _limits(limiter, first, global_limit=30) == "ready"
        limiter.release()
    assert _limits(limiter, second, global_limit=30) == "ready"
    limiter.release()
    assert _limits(limiter, first, global_limit=30) == "limited"
    assert limiter.snapshot()["user_attempts"][second] == 1
    fresh = ExplanationGate(clock=lambda: 50.0)
    ready = 0
    for number in range(1, 8):
        for _ in range(3):
            if _limits(fresh, _user(number), user_limit=10, global_limit=5, concurrency=8) == "ready":
                ready += 1
                fresh.release()
    assert ready == 5
    assert fresh.snapshot()["global_attempts"] == 5


def test_concurrent_reservations_cannot_exceed_either_budget():
    limiter = ExplanationGate(clock=lambda: 10.0)
    barrier = threading.Barrier(25)
    found: list[str] = []
    lock = threading.Lock()

    def once():
        barrier.wait()
        outcome = _limits(limiter, _user(1), concurrency=100, user_limit=10, global_limit=30)
        with lock:
            found.append(outcome)
        if outcome == "ready":
            limiter.release()

    threads = [threading.Thread(target=once) for _ in range(25)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert found.count("ready") == 10
    assert found.count("limited") == 15
    assert limiter.snapshot()["global_attempts"] == 10

    global_gate = ExplanationGate(clock=lambda: 10.0)
    barrier = threading.Barrier(40)
    global_found: list[str] = []

    def global_once(number: int):
        barrier.wait()
        outcome = _limits(global_gate, _user(number), concurrency=100, user_limit=10, global_limit=15)
        with lock:
            global_found.append(outcome)
        if outcome == "ready":
            global_gate.release()

    workers = [threading.Thread(target=global_once, args=(index % 4 + 1,)) for index in range(40)]
    for thread in workers:
        thread.start()
    for thread in workers:
        thread.join()
    assert global_found.count("ready") == 15
    assert global_gate.snapshot()["global_attempts"] == 15
    assert global_gate.snapshot()["active"] == 0


def test_a_rejected_budget_does_not_reserve_the_other_budget_or_a_slot():
    limiter = ExplanationGate(clock=lambda: 5.0)
    assert _limits(limiter, _user(1), user_limit=5, global_limit=1, concurrency=1) == "ready"
    limiter.release()
    assert _limits(limiter, _user(2), user_limit=5, global_limit=1, concurrency=1) == "limited"
    snapshot = limiter.snapshot()
    assert snapshot["active"] == 0
    assert snapshot["global_attempts"] == 1
    assert _user(2) not in snapshot["user_attempts"]
    assert _limits(limiter, _user(3), user_limit=5, global_limit=1, concurrency=1) == "limited"
    assert limiter.snapshot()["active"] == 0


def test_tracking_is_bounded_and_active_entries_are_not_evicted():
    clock = {"now": 20.0}
    limiter = ExplanationGate(clock=lambda: clock["now"])
    assert _limits(limiter, _user(1), user_limit=1, max_users=2) == "ready"
    limiter.release()
    assert _limits(limiter, _user(2), user_limit=1, max_users=2) == "ready"
    limiter.release()
    assert _limits(limiter, _user(3), user_limit=1, max_users=2) == "tracking_full"
    assert limiter.snapshot()["users"] == 2
    assert _limits(limiter, _user(1), user_limit=1, max_users=2) == "limited"
    assert limiter.snapshot()["user_attempts"][_user(1)] == 1
    clock["now"] = 80.0
    assert _limits(limiter, _user(3), user_limit=1, max_users=2) == "ready"
    limiter.release()
    assert limiter.snapshot()["users"] == 1
    assert list(limiter.snapshot()["user_attempts"]) == [_user(3)]


def test_email_addresses_are_not_stored():
    limiter = ExplanationGate(clock=lambda: 1.0)
    with pytest.raises(ValueError):
        limiter.begin("person@example.com", concurrency=2, user_limit=10, global_limit=30, max_users=10)
    assert limiter.snapshot()["users"] == 0


def test_disabled_inconsistent_and_invalid_configuration_consume_no_quota(monkeypatch):
    limiter = ExplanationGate(clock=lambda: 1.0)
    monkeypatch.setattr("app.security.gemini_explainer.gate", limiter)

    def refuse(_runtime):
        raise AssertionError("client constructed")

    for values in (
        {"gemini_enabled": False},
        {"gemini_api_key": ""},
        {"gemini_model": ""},
        {"gemini_timeout_seconds": "99"},
        {"gemini_max_concurrent_requests": "0"},
    ):
        _enable(monkeypatch, **values)
        result = explain(_facts(), transport=refuse)
        assert result.explanation_source == "deterministic_fallback"
    _enable(monkeypatch)
    inconsistent = explain(_facts(decision="BLOCK", action_status="blocked", execution_status="succeeded"), transport=refuse)
    assert inconsistent.explanation_source == "deterministic_fallback"
    assert limiter.snapshot()["global_attempts"] == 0
    assert limiter.snapshot()["active"] == 0


def test_provider_rejection_keeps_status_consumes_quota_and_releases_the_slot(monkeypatch):
    from app.security.gemini_explainer import ProviderFailure, request_explanation

    limiter = ExplanationGate(clock=lambda: 1.0)
    monkeypatch.setattr("app.security.gemini_explainer.gate", limiter)
    _enable(monkeypatch)
    body = json.dumps({"error": {"message": SECRET_KEY, "status": "INVALID_ARGUMENT"}}).encode()
    sender = _Transport(status=400, body=body)
    with pytest.raises(ProviderFailure) as raised:
        request_explanation(_facts(), transport=sender)
    assert raised.value.http_status == 400
    assert raised.value.provider_status == "INVALID_ARGUMENT"
    assert SECRET_KEY not in str(raised.value)
    assert len(sender.calls) == 1
    assert explain(_facts(), transport=sender).explanation_source == "deterministic_fallback"
    assert limiter.snapshot()["global_attempts"] == 1
    assert limiter.snapshot()["active"] == 0


def test_provider_failures_consume_quota_and_release_the_slot(monkeypatch):
    limiter = ExplanationGate(clock=lambda: 1.0)
    monkeypatch.setattr("app.security.gemini_explainer.gate", limiter)
    _enable(monkeypatch)
    timeout_sender = _Transport(error=TimeoutError("timed out"))
    assert explain(_facts(), transport=timeout_sender).explanation_source == "deterministic_fallback"
    assert timeout_sender.closed is True
    denied_body = json.dumps({"error": {"message": SECRET_KEY}}).encode()
    denied_sender = _Transport(status=401, body=denied_body)
    denied_result = explain(_facts(), transport=denied_sender)
    assert denied_result.explanation_source == "deterministic_fallback"
    assert SECRET_KEY not in denied_result.explanation
    assert denied_sender.closed is True
    assert limiter.snapshot()["global_attempts"] == 2
    assert limiter.snapshot()["active"] == 0

    def explode(_runtime):
        raise RuntimeError("programming-defect")

    with pytest.raises(RuntimeError, match="programming-defect"):
        explain(_facts(), transport=explode)
    assert limiter.snapshot()["active"] == 0
    assert limiter.snapshot()["global_attempts"] == 3


def test_saturation_does_not_wait_or_consume_quota(monkeypatch):
    limiter = ExplanationGate(clock=lambda: 3.0)
    monkeypatch.setattr("app.security.gemini_explainer.gate", limiter)
    _enable(monkeypatch)
    both = threading.Event()
    release = threading.Event()
    entered: list[int] = []
    count_lock = threading.Lock()

    def probe():
        with count_lock:
            entered.append(1)
            if len(entered) == 2:
                both.set()
        assert release.wait(2)

    sender = _Transport(text=_ok(), probe=probe)
    results: list[object] = []

    def call():
        results.append(explain(_facts(), user_key=_user(7), transport=sender))

    workers = [threading.Thread(target=call) for _ in range(2)]
    for thread in workers:
        thread.start()
    try:
        assert both.wait(2)
        probe_done = []

        def other():
            probe_done.append(_limits(limiter, _user(8), concurrency=2, user_limit=10, global_limit=30))

        extra = threading.Thread(target=other)
        extra.start()
        extra.join(2)
        assert not extra.is_alive()
        assert probe_done == ["saturated"]
        third = explain(_facts(), user_key=_user(7), transport=sender)
        assert third.explanation_source == "deterministic_fallback"
        assert limiter.snapshot()["global_attempts"] == 2
        assert limiter.snapshot()["active"] == 2
        assert len(sender.calls) == 2
    finally:
        release.set()
    for thread in workers:
        thread.join(2)
        assert not thread.is_alive()
    assert limiter.snapshot()["active"] == 0
    assert [item.explanation_source for item in results] == ["gemini", "gemini"]
    again = explain(_facts(), user_key=_user(7), transport=sender)
    assert again.explanation_source == "gemini"
    assert limiter.snapshot()["active"] == 0
    assert sender.closed is True


def test_module_gate_is_shared_by_later_requests(monkeypatch):
    from app.security.explanation_limits import gate

    gate.reset()
    _enable(monkeypatch)
    sender = _Transport(text=_ok())
    first = explain(_facts(), user_key=_user(4), transport=sender)
    second = explain(_facts(), user_key=_user(4), transport=sender)
    assert first.explanation_source == second.explanation_source == "gemini"
    assert gate.snapshot()["user_attempts"][_user(4)] == 2
    gate.reset()
