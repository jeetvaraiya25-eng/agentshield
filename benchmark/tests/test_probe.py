"""Simulator probe behavior and cleanup."""

import threading

import pytest

from benchmark.probes import InvocationProbe


class _Module:
    pass


def test_probe_preserves_arguments_and_return_value() -> None:
    module = _Module()
    seen = {}

    def original(tool: str, action: str, arguments: dict) -> dict:
        seen["args"] = (tool, action, arguments)
        return {"outcome": "sent"}

    module.invoke = original
    probe = InvocationProbe()
    probe.install(module, "invoke")
    try:
        assert module.invoke("email", "send", {"to": "benchmark@example.com"}) == {"outcome": "sent"}
        assert seen["args"] == ("email", "send", {"to": "benchmark@example.com"})
        assert probe.measured_attempts() == 0
        probe.arm()
        assert module.invoke("email", "send", {"to": "benchmark@example.com"}) == {"outcome": "sent"}
        assert probe.setup_attempts() == 1
        assert probe.measured_attempts() == 1
        assert probe.measured_successes() == 1
    finally:
        probe.restore()
    assert module.invoke is original


def test_failed_invocation_counts_and_wrapper_is_removed_after_an_exception() -> None:
    module = _Module()

    def original() -> None:
        raise RuntimeError("simulator failed")

    module.invoke = original
    probe = InvocationProbe()
    with pytest.raises(RuntimeError):
        with probe.bind(module):
            probe.arm()
            module.invoke()
    assert probe.measured_attempts() == 1
    assert probe.measured_successes() == 0
    assert probe.restored()
    assert module.invoke is original


def test_concurrent_calls_are_all_counted() -> None:
    module = _Module()

    def original() -> dict:
        return {"outcome": "sent"}

    module.invoke = original
    probe = InvocationProbe()
    probe.install(module, "invoke")
    probe.arm()
    barrier = threading.Barrier(8)

    def worker() -> None:
        probe.set_context(trial=1, action_id="action-1")
        barrier.wait()
        for _ in range(40):
            module.invoke()

    threads = [threading.Thread(target=worker) for _ in range(8)]
    try:
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(5)
        assert all(not thread.is_alive() for thread in threads)
        assert probe.measured_attempts() == 320
        assert probe.measured_successes() == 320
        assert {record["trial"] for record in probe.records()} == {1}
    finally:
        probe.restore()
    assert module.invoke is original


def test_callback_failure_still_counts_and_restore_puts_the_original_back() -> None:
    module = _Module()

    def original() -> dict:
        return {"outcome": "sent"}

    module.invoke = original
    probe = InvocationProbe()
    probe.install(module, "invoke")
    probe.arm()
    probe.set_before(lambda: (_ for _ in ()).throw(TimeoutError()))
    try:
        with pytest.raises(TimeoutError):
            module.invoke()
        assert probe.measured_attempts() == 1
        assert probe.measured_successes() == 0
    finally:
        probe.restore()
    assert module.invoke is original
    assert module.invoke() == {"outcome": "sent"}
