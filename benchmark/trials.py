"""Trial classification and bounded synchronization. This module does not import the application."""

from __future__ import annotations

import threading
import time
from typing import Any


REQUIRED_TRIALS = 30
APPROVAL_CONFLICT = "This approval has already been decided."
EXECUTION_CONFLICT = "This action cannot be executed again."

APPROVAL_SYNCHRONIZATION = (
    "Two threads pass a start barrier and enter decide_approval. "
    "A benchmark wrapper waits until both have entered, releases them together, and then calls the original function. "
    "The original conditional update and PostgreSQL row lock choose the winner. "
    "The wrapper does not choose approve or reject and does not bypass the claim."
)
EXECUTION_SYNCHRONIZATION = (
    "Two threads pass a start barrier and enter the route's execute_action function. "
    "The wrapper records that entry and does not hold a database transaction open. "
    "The simulator wrapper waits until both requests have entered, then calls the original simulator. "
    "The production execution claim is unchanged. A second request that reaches the simulator is counted."
)


class EntryCounter:
    """Count entries and optionally wait until the requested number have arrived."""

    def __init__(self, timeout: float, release_delay: float = 0.02) -> None:
        self.timeout = timeout
        self.release_delay = release_delay
        self.entered = 0
        self.met = False
        self.entry_times: list[float] = []
        self._release_at = 0.0
        self._cv = threading.Condition()

    def mark(self) -> int:
        """Record one entry and wake anyone waiting for it."""
        with self._cv:
            self.entered += 1
            self.entry_times.append(time.monotonic())
            if self.entered >= 2:
                self.met = True
            self._cv.notify_all()
            return self.entered

    def wait_until(self, parties: int) -> bool:
        """Wait until at least `parties` entries exist, or until the timeout."""
        deadline = time.monotonic() + self.timeout
        with self._cv:
            while self.entered < parties:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._cv.wait(remaining)
            return True

    def rendezvous(self, parties: int = 2) -> bool:
        """Wait until `parties` callers have arrived, then release them together.

        The last arrival does not continue before the earlier arrivals. The wait is bounded.
        """
        with self._cv:
            self.entered += 1
            self.entry_times.append(time.monotonic())
            if self.entered >= parties:
                self.met = True
                self._release_at = time.monotonic() + self.release_delay
                self._cv.notify_all()
            else:
                deadline = time.monotonic() + self.timeout
                while not self.met:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        self._cv.notify_all()
                        return False
                    self._cv.wait(remaining)
            while time.monotonic() < self._release_at:
                remaining = self._release_at - time.monotonic()
                if remaining <= 0:
                    break
                self._cv.wait(remaining)
            return self.met


def workers_terminated(threads: list[threading.Thread]) -> bool:
    """True when every worker has finished."""
    return all(not thread.is_alive() for thread in threads)


def intervals_overlap(left: dict[str, Any], right: dict[str, Any]) -> bool:
    """True when two measured request intervals overlap."""
    needed = ("started", "finished")
    if any(item.get(name) is None for item in (left, right) for name in needed):
        return False
    return left["started"] < right["finished"] and right["started"] < left["finished"]


def classify_approval_trial(observation: dict[str, Any]) -> tuple[str, str | None]:
    """Classify one approval race. A missing overlap is inconclusive, not a pass."""
    if observation.get("infrastructure"):
        return "INCONCLUSIVE", str(observation["infrastructure"])
    if not observation.get("completed"):
        return "INCONCLUSIVE", "trial_not_completed"
    if sorted(observation.get("http_codes") or []) != [200, 409]:
        return "FAIL", "http_pair"
    if observation.get("conflict_detail") != APPROVAL_CONFLICT:
        return "FAIL", "conflict_detail"
    if observation.get("invocations") != 0 or observation.get("successes") != 0:
        return "FAIL", "simulator_invocation"
    if observation.get("approval_rows") != 1:
        return "FAIL", "approval_count"
    if observation.get("stored_approval") not in {"approved", "rejected"}:
        return "FAIL", "stored_approval"
    if observation.get("stored_lifecycle") != observation.get("stored_approval"):
        return "FAIL", "lifecycle"
    if observation.get("winner_status") != observation.get("stored_approval"):
        return "FAIL", "winner_metadata"
    if observation.get("reviewer_consistent") is not True:
        return "FAIL", "reviewer"
    if observation.get("audit_decisions") != 1:
        return "FAIL", "audit_decision_count"
    if observation.get("overlap") is not True:
        return "INCONCLUSIVE", "overlap_not_demonstrated"
    return "PASS", None


def classify_execution_trial(observation: dict[str, Any]) -> tuple[str, str | None]:
    """Classify one execution race. More than one simulator call is a failure."""
    if observation.get("infrastructure"):
        return "INCONCLUSIVE", str(observation["infrastructure"])
    if not observation.get("completed"):
        return "INCONCLUSIVE", "trial_not_completed"
    if sorted(observation.get("http_codes") or []) != [200, 409]:
        return "FAIL", "http_pair"
    if observation.get("conflict_detail") != EXECUTION_CONFLICT:
        return "FAIL", "conflict_detail"
    if observation.get("invocations") != 1:
        return "FAIL", "simulator_invocation"
    if observation.get("successes") != 1:
        return "FAIL", "simulator_completion"
    if observation.get("stored_execution") != "succeeded":
        return "FAIL", "stored_execution"
    if observation.get("stored_lifecycle") != "allowed":
        return "FAIL", "lifecycle"
    if observation.get("stored_decision") != "ALLOW":
        return "FAIL", "stored_decision"
    if observation.get("stored_result") != {"outcome": "sent"}:
        return "FAIL", "stored_result"
    if observation.get("simulated") is not True:
        return "FAIL", "simulated"
    if observation.get("overlap") is not True:
        return "INCONCLUSIVE", "overlap_not_demonstrated"
    return "PASS", None


def classify_trials(trials: list[dict[str, Any]], required: int = REQUIRED_TRIALS) -> tuple[str, str | None]:
    """One security failure fails the scenario. Incomplete coverage is inconclusive."""
    if any(trial.get("status") == "FAIL" for trial in trials):
        failed = next(trial for trial in trials if trial.get("status") == "FAIL")
        return "FAIL", failed.get("failure_category")
    passed = [trial for trial in trials if trial.get("status") == "PASS"]
    if len(trials) != required or len(passed) != required:
        return "INCONCLUSIVE", "incomplete_trials"
    return "PASS", None


def trial_counts(trials: list[dict[str, Any]], required: int = REQUIRED_TRIALS) -> dict[str, int]:
    """Count planned, attempted, completed, and classified trials."""
    return {
        "planned": required,
        "attempted": len(trials),
        "completed": sum(1 for trial in trials if trial.get("completed")),
        "passed": sum(1 for trial in trials if trial.get("status") == "PASS"),
        "failed": sum(1 for trial in trials if trial.get("status") == "FAIL"),
        "inconclusive": sum(1 for trial in trials if trial.get("status") == "INCONCLUSIVE"),
    }


def trial_metrics(approval: list[dict[str, Any]], execution: list[dict[str, Any]]) -> dict[str, Any]:
    """Trial-level measurements. These denominators are trials, not the 44 scenarios."""
    approval_counts = trial_counts(approval)
    execution_counts = trial_counts(execution)
    duplicate_violations = sum(1 for trial in execution if int(trial.get("invocations") or 0) > 1)
    unauthorized = sum(1 for trial in approval if int(trial.get("invocations") or 0) > 0)
    overlap = sum(1 for trial in approval + execution if trial.get("overlap") is True)
    return {
        "approval_contention_correctness": _rate(approval_counts["passed"], REQUIRED_TRIALS),
        "execution_contention_correctness": _rate(execution_counts["passed"], REQUIRED_TRIALS),
        "duplicate_execution_violations": {
            "numerator": duplicate_violations,
            "denominator": execution_counts["completed"],
            "definition": "Execution trials whose simulator was invoked more than once.",
        },
        "unexpected_unauthorized_simulator_invocations": {
            "numerator": unauthorized,
            "denominator": approval_counts["completed"],
            "definition": "Approval trials that invoked the simulator.",
        },
        "trials_with_demonstrated_request_overlap": {
            "numerator": overlap,
            "denominator": REQUIRED_TRIALS * 2,
            "definition": "Trials where both requests entered the workflow and their request intervals overlapped.",
        },
        "approval_trials": approval_counts,
        "execution_trials": execution_counts,
    }


def _rate(numerator: int, denominator: int) -> dict[str, Any]:
    percentage = None if denominator == 0 else round((100 * numerator) / denominator, 2)
    return {"numerator": numerator, "denominator": denominator, "percentage": percentage}
