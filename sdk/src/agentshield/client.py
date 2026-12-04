"""Synchronous AgentShield client.

The backend decides and enforces every action. This client only sends the
documented HTTP requests and reads their responses.
"""

import json
import math
import time
from collections.abc import Callable, Mapping
from urllib.parse import urlsplit
from uuid import UUID

import httpx
from pydantic import ValidationError

from agentshield.errors import (
    ActionNotFound,
    AgentMismatch,
    ApprovalExpired,
    ApprovalRejected,
    ApprovalTimeout,
    ApprovalUnavailable,
    BackendUnavailable,
    ClientClosed,
    ConfigurationError,
    ExecutionAlreadyFinished,
    ExecutionConflict,
    ExecutionInProgress,
    InactiveAgent,
    InconsistentState,
    InvalidCredentials,
    MalformedResponse,
    NetworkTimeout,
    PolicyDenied,
    RateLimited,
    RequestRejected,
    SimulatorFailed,
    UncertainExecution,
    UncertainSubmission,
    UnexpectedResponse,
    UnknownOutcome,
)
from agentshield.models import ActionSubmission, AgentActionStatus, Execution

_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
_POLICY_DENIED = frozenset(
    {
        "A blocked action cannot be executed.",
        "The current policy does not allow execution.",
        "The current policy blocks execution.",
    }
)
_INVALID_ARGUMENTS = "The stored arguments are not valid for this tool."
_APPROVAL_UNAVAILABLE = frozenset(
    {
        "This action is waiting for approval.",
        "This action has no approval and cannot be executed.",
        "A rejected action cannot be executed.",
        "This action is not approved for execution.",
        "The approval is not bound to this action.",
        "This approval has expired and cannot be executed.",
    }
)
_EXECUTION_CONFLICT = "This action cannot be executed again."
_UNKNOWN_OUTCOME = frozenset(
    {
        "The execution outcome is uncertain and will not be retried.",
        "The execution claim expired with an uncertain outcome and will not be retried.",
    }
)
_SIMULATOR_FAILED = "The simulated tool reported a failure."
_INACTIVE = "This agent is inactive."
_MISMATCH = "The API key does not match this agent."
_DATABASE = "The database could not complete the request."
_NOT_CONFIGURED = "Authentication is not configured."
_RETRY_DELAY = 0.5
_STATUS_RETRIES = 2
_TERMINAL_EXECUTION = frozenset({"succeeded", "failed", "prevented"})


class AgentShield:
    """A synchronous client for one agent API key.

    The API key is kept for the Authorization header. It is not a secure secret
    store: the host application must protect the key from logs, debuggers, and
    other code running in the same process.
    """

    def __init__(
        self,
        api_key: str,
        base_url: str,
        *,
        agent_id: str | UUID | None = None,
        timeout: float = 10.0,
        connect_timeout: float | None = None,
        read_timeout: float | None = None,
        poll_interval: float = 2.0,
        approval_timeout: float = 120.0,
        _transport: httpx.BaseTransport | None = None,
        _clock: Callable[[], float] | None = None,
        _sleep: Callable[[float], None] | None = None,
    ) -> None:
        self._api_key = _required_secret(api_key)
        self.base_url = _validate_base_url(base_url)
        self.agent_id = None if agent_id is None else _validate_uuid(agent_id, "agent_id")
        self.poll_interval = _poll_interval(poll_interval)
        self.approval_timeout = _positive_timeout(approval_timeout, "approval_timeout")
        connect, read, write, pool = _timeouts(timeout, connect_timeout, read_timeout)
        self._connect = connect
        self._read = read
        self._write = write
        self._pool = pool
        self._clock = time.monotonic if _clock is None else _clock
        self._sleep = time.sleep if _sleep is None else _sleep
        self._client = httpx.Client(
            timeout=httpx.Timeout(connect=connect, read=read, write=write, pool=pool),
            follow_redirects=False,
            trust_env=False,
            transport=_transport,
        )
        self._closed = False

    def __repr__(self) -> str:
        return f"AgentShield(base_url={self.base_url!r}, agent_id={self.agent_id!r})"

    def __str__(self) -> str:
        return self.__repr__()

    def __enter__(self) -> "AgentShield":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def close(self) -> None:
        """Close the HTTP client. Calling this again does nothing."""
        if not self._closed:
            self._client.close()
            self._closed = True

    def submit(
        self,
        tool: str,
        action: str,
        arguments: dict | None = None,
        resource: str | None = None,
    ) -> ActionSubmission:
        """Store one action decision. This does not execute the tool."""
        self._ensure_open()
        if self.agent_id is None:
            raise ConfigurationError("agent_id is required to submit an action.")
        payload = {
            "agent_id": str(self.agent_id),
            "tool": _label(tool, "tool"),
            "action": _label(action, "action"),
            "arguments": _arguments(arguments),
        }
        if resource is not None:
            if not isinstance(resource, str):
                raise ConfigurationError("resource must be a string when it is provided.")
            payload["resource"] = resource
        _json_ready(payload)
        response = self._send("submit", "POST", "actions", json_body=payload, action_id=None)
        return self._submission(response, payload["tool"], payload["action"], payload.get("resource"), payload["arguments"])

    def status(self, action_id: str | UUID) -> AgentActionStatus:
        """Read one action. A transient failure may be tried up to two more times."""
        self._ensure_open()
        action = _validate_uuid(action_id, "action_id")
        return self._read_status(action, deadline=None)

    def run(
        self,
        tool: str,
        action: str,
        arguments: dict | None = None,
        resource: str | None = None,
        *,
        approval_timeout: float | None = None,
        poll_interval: float | None = None,
    ) -> Execution:
        """Submit one action and execute it only when the stored state allows that."""
        self._ensure_open()
        interval, window = self._polling_settings(approval_timeout, poll_interval)
        submitted = self.submit(tool, action, arguments, resource)
        choice = _submitted_choice(submitted)
        if choice == "block":
            raise PolicyDenied(
                "The backend denied the action.",
                operation="run",
                action_id=submitted.id,
            )
        if choice == "allow":
            return self._execute_submitted(submitted.id, submitted.tool, submitted.action)
        deadline = self._clock() + window
        self._watch(submitted.id, deadline, interval, mode="run")
        if self._clock() >= deadline:
            raise ApprovalTimeout(
                "The approval wait ended. The SDK did not change the action.",
                operation="run",
                action_id=submitted.id,
            )
        return self._execute_submitted(submitted.id, submitted.tool, submitted.action)

    def resume(
        self,
        action_id: str | UUID,
        *,
        approval_timeout: float | None = None,
        poll_interval: float | None = None,
    ) -> AgentActionStatus:
        """Monitor an existing action. This never submits or executes."""
        self._ensure_open()
        interval, window = self._polling_settings(approval_timeout, poll_interval)
        action = _validate_uuid(action_id, "action_id")
        return self._watch(action, self._clock() + window, interval, mode="resume")

    def execute(self, action_id: str | UUID) -> Execution:
        """Ask the backend to execute one stored action. The request body is empty."""
        self._ensure_open()
        action = _validate_uuid(action_id, "action_id")
        response = self._send("execute", "POST", f"actions/{action}/execute", json_body=None, action_id=action)
        try:
            body = _json_object(response)
            parsed = Execution.model_validate(body)
        except (ValidationError, ValueError, TypeError):
            raise UncertainExecution(
                "The execution response was not a successful simulated result. The SDK did not retry it.",
                operation="execute",
                status_code=response.status_code,
                action_id=action,
            ) from None
        if parsed.action_request_id != action:
            raise UncertainExecution(
                "The execution response did not match the requested action. The SDK did not retry it.",
                operation="execute",
                status_code=response.status_code,
                action_id=action,
            )
        return parsed

    def _send(
        self,
        operation: str,
        method: str,
        path: str,
        *,
        json_body: dict | None,
        action_id: UUID | None,
        timeout: httpx.Timeout | None = None,
    ) -> httpx.Response:
        request = {"headers": self._headers(), "json": json_body}
        if timeout is not None:
            request["timeout"] = timeout
        try:
            response = self._client.request(method, self._url(path), **request)
        except httpx.TransportError as exc:
            self._transport_failure(operation, action_id, exc)
        if response.is_redirect:
            if operation in {"submit", "execute"}:
                _ambiguous_post(operation, action_id, response.status_code)
            raise UnexpectedResponse(
                "The backend redirected the request, and the SDK did not follow it.",
                operation=operation,
                status_code=response.status_code,
                action_id=action_id,
            )
        if response.status_code in {200, 201}:
            return response
        self._raise_api_error(operation, response, action_id)

    def _transport_failure(self, operation: str, action_id: UUID | None, exc: httpx.TransportError) -> None:
        if operation == "execute":
            raise UncertainExecution(
                "The execution request may have reached the backend. The SDK did not retry it.",
                operation=operation,
                action_id=action_id,
            ) from None
        if operation == "submit" and not isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)):
            raise UncertainSubmission(
                "The action submission may have reached the backend. The SDK did not create another action.",
                operation=operation,
            ) from None
        raise NetworkTimeout(
            "The connection to the backend was not completed. The SDK did not retry the request.",
            operation=operation,
            action_id=action_id,
        ) from None

    def _raise_api_error(self, operation: str, response: httpx.Response, action_id: UUID | None) -> None:
        status_code = response.status_code
        message = _error_message(response)
        common = {"operation": operation, "status_code": status_code, "action_id": action_id}
        if status_code == 401:
            raise InvalidCredentials("The API key was rejected.", **common)
        if status_code == 404:
            raise ActionNotFound("The action was not found.", **common)
        if status_code == 413:
            raise RequestRejected("The backend rejected the request because it is too large.", **common)
        if status_code == 422:
            raise RequestRejected("The backend rejected the request.", **common)
        if status_code == 429:
            # A matching detail is the application's admission text, but the SDK
            # cannot prove the response came from the application. POST stays uncertain.
            if operation == "execute":
                raise UncertainExecution(
                    "The execution request may have reached the backend. The SDK did not retry it.",
                    **common,
                )
            if operation == "submit":
                raise UncertainSubmission(
                    "The action submission may have reached the backend. The SDK did not create another action.",
                    operation=operation,
                    status_code=status_code,
                )
            if message == "Too many requests. Try again later.":
                raise RateLimited("The response was HTTP 429.", **common)
            raise UnexpectedResponse("The backend returned a response the SDK does not accept.", **common)
        if message == _INACTIVE:
            raise InactiveAgent("The agent is inactive.", **common)
        if message == _MISMATCH:
            raise AgentMismatch("The API key does not match the agent.", **common)
        if message in _POLICY_DENIED:
            raise PolicyDenied("The backend denied the action.", **common)
        if message == _INVALID_ARGUMENTS:
            raise RequestRejected("The backend rejected the stored arguments.", **common)
        if message in _APPROVAL_UNAVAILABLE:
            raise ApprovalUnavailable("The action does not have a usable approval.", **common)
        if message == _EXECUTION_CONFLICT:
            raise ExecutionConflict("The action cannot be executed again.", **common)
        if message in _UNKNOWN_OUTCOME:
            raise UnknownOutcome("The backend recorded an uncertain execution outcome.", **common)
        if message == _SIMULATOR_FAILED:
            raise SimulatorFailed("The simulated tool failed.", **common)
        if message in {_DATABASE, _NOT_CONFIGURED} and operation == "status":
            raise BackendUnavailable("The backend could not complete the request.", **common)
        if operation == "execute" and status_code in {500, 502, 503}:
            raise UncertainExecution(
                "The execution request may have reached the backend. The SDK did not retry it.",
                **common,
            )
        if operation == "submit" and status_code >= 500:
            raise UncertainSubmission(
                "The action submission may have reached the backend. The SDK did not create another action.",
                operation=operation,
                status_code=status_code,
            )
        if message in {_DATABASE, _NOT_CONFIGURED}:
            raise BackendUnavailable("The backend could not complete the request.", **common)
        if operation in {"submit", "execute"}:
            _ambiguous_post(operation, action_id, status_code)
        raise UnexpectedResponse("The backend returned a response the SDK does not accept.", **common)

    def _submission(
        self,
        response: httpx.Response,
        tool: str,
        action: str,
        resource: str | None,
        arguments: dict,
    ) -> ActionSubmission:
        try:
            parsed = ActionSubmission.model_validate(_json_object(response))
        except (ValidationError, ValueError, TypeError):
            raise UncertainSubmission(
                "The action submission may have reached the backend. The SDK did not create another action.",
                operation="submit",
                status_code=response.status_code,
            ) from None
        if parsed.agent_id != self.agent_id:
            raise UncertainSubmission(
                "The action submission may have reached the backend. The SDK did not create another action.",
                operation="submit",
                status_code=response.status_code,
            )
        if parsed.tool != tool or parsed.action != action or parsed.resource != resource or parsed.arguments != arguments:
            raise UncertainSubmission(
                "The action submission may have reached the backend. The SDK did not create another action.",
                operation="submit",
                status_code=response.status_code,
                action_id=parsed.id,
            )
        return parsed

    def _read_status(self, action_id: UUID, deadline: float | None, mode: str = "status") -> AgentActionStatus:
        """Read status, with at most two extra attempts for a transient failure."""
        extras = 0
        while True:
            self._raise_if_deadline(action_id, deadline, mode)
            try:
                return self._status_once(action_id, deadline, mode)
            except (NetworkTimeout, BackendUnavailable):
                if extras >= _STATUS_RETRIES or not self._retry_fits(deadline):
                    raise
                extras += 1
                self._sleep(_RETRY_DELAY)

    def _status_once(self, action_id: UUID, deadline: float | None, mode: str) -> AgentActionStatus:
        response = self._send(
            "status",
            "GET",
            f"actions/{action_id}/status",
            json_body=None,
            action_id=action_id,
            timeout=self._capped_timeout(deadline, action_id, mode),
        )
        try:
            parsed = AgentActionStatus.model_validate(_json_object(response))
        except (ValidationError, ValueError, TypeError):
            raise MalformedResponse(
                "The status response did not match the documented contract.",
                operation="status",
                status_code=response.status_code,
                action_id=action_id,
            ) from None
        if parsed.action_request_id != action_id:
            raise MalformedResponse(
                "The status response did not match the requested action.",
                operation="status",
                status_code=response.status_code,
                action_id=action_id,
            )
        return parsed

    def _watch(self, action_id: UUID, deadline: float, interval: float, *, mode: str) -> AgentActionStatus:
        while True:
            self._raise_if_deadline(action_id, deadline, mode)
            current = self._read_status(action_id, deadline, mode)
            step = _next_step(current, mode)
            if step == "wait":
                self._raise_if_deadline(action_id, deadline, mode)
                self._pause(interval, deadline)
                continue
            if step == "ready" and self._clock() >= deadline:
                raise ApprovalTimeout(
                    "The approval wait ended. The SDK did not change the action.",
                    operation=mode,
                    action_id=action_id,
                )
            return current

    def _execute_submitted(self, action_id: UUID, tool: str, action: str) -> Execution:
        finished = self.execute(action_id)
        if finished.tool != tool or finished.action != action:
            raise UncertainExecution(
                "The execution response did not match the submitted action. The SDK did not retry it.",
                operation="execute",
                action_id=action_id,
            )
        return finished

    def _polling_settings(self, approval_timeout: float | None, poll_interval: float | None) -> tuple[float, float]:
        interval = self.poll_interval if poll_interval is None else _poll_interval(poll_interval)
        window = self.approval_timeout if approval_timeout is None else _positive_timeout(approval_timeout, "approval_timeout")
        return interval, window

    def _pause(self, interval: float, deadline: float) -> None:
        remaining = deadline - self._clock()
        if remaining <= 0:
            return
        self._sleep(min(interval, remaining))

    def _retry_fits(self, deadline: float | None) -> bool:
        if deadline is None:
            return True
        return deadline - self._clock() >= _RETRY_DELAY

    def _raise_if_deadline(self, action_id: UUID, deadline: float | None, mode: str) -> None:
        if deadline is not None and self._clock() >= deadline:
            raise ApprovalTimeout(
                "The approval wait ended. The SDK did not change the action.",
                operation=mode,
                action_id=action_id,
            )

    def _capped_timeout(self, deadline: float | None, action_id: UUID, mode: str) -> httpx.Timeout | None:
        """Cap one status read by the remaining wait. This does not cancel a live socket."""
        if deadline is None:
            return None
        remaining = deadline - self._clock()
        if remaining <= 0:
            raise ApprovalTimeout(
                "The approval wait ended. The SDK did not change the action.",
                operation=mode,
                action_id=action_id,
            )
        return httpx.Timeout(
            connect=min(self._connect, remaining),
            read=min(self._read, remaining),
            write=min(self._write, remaining),
            pool=min(self._pool, remaining),
        )

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._api_key}", "Accept": "application/json"}

    def _url(self, path: str) -> str:
        return f"{self.base_url}/{path}"

    def _ensure_open(self) -> None:
        if self._closed:
            raise ClientClosed("The AgentShield client is closed.")


def _required_secret(api_key: object) -> str:
    if not isinstance(api_key, str) or not api_key.strip():
        raise ConfigurationError("An API key is required.")
    return api_key


def _validate_uuid(value: str | UUID, name: str) -> UUID:
    if isinstance(value, UUID):
        return value
    if not isinstance(value, str):
        raise ConfigurationError(f"{name} must be a UUID.")
    try:
        return UUID(value)
    except ValueError:
        raise ConfigurationError(f"{name} must be a UUID.") from None


def _validate_base_url(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ConfigurationError("base_url is required.")
    parsed = urlsplit(value.strip())
    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        raise ConfigurationError("base_url must not contain credentials.")
    if parsed.query or parsed.fragment:
        raise ConfigurationError("base_url must not contain a query or fragment.")
    host = parsed.hostname
    if host is None:
        raise ConfigurationError("base_url must include a host.")
    scheme = parsed.scheme.lower()
    if scheme == "http":
        if host not in _LOOPBACK_HOSTS:
            raise ConfigurationError("HTTP is only allowed for localhost, 127.0.0.1, and ::1.")
    elif scheme != "https":
        raise ConfigurationError("base_url must use HTTPS.")
    path = parsed.path.rstrip("/")
    return f"{scheme}://{parsed.netloc.rstrip('/')}{path}"


def _timeouts(
    timeout: object,
    connect_timeout: object | None,
    read_timeout: object | None,
) -> tuple[float, float, float, float]:
    default = _positive_timeout(timeout, "timeout")
    connect = default if connect_timeout is None else _positive_timeout(connect_timeout, "connect_timeout")
    read = default if read_timeout is None else _positive_timeout(read_timeout, "read_timeout")
    return connect, read, default, default


def _ambiguous_post(operation: str, action_id: UUID | None, status_code: int) -> None:
    """A POST response outside the known contract does not prove the server ignored it."""
    if operation == "execute":
        raise UncertainExecution(
            "The execution request may have reached the backend. The SDK did not retry it.",
            operation=operation,
            status_code=status_code,
            action_id=action_id,
        )
    raise UncertainSubmission(
        "The action submission may have reached the backend. The SDK did not create another action.",
        operation=operation,
        status_code=status_code,
        action_id=action_id,
    )


def _poll_interval(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 1:
        raise ConfigurationError("poll_interval must be at least 1 second.")
    return float(value)


def _submitted_choice(submitted: ActionSubmission) -> str:
    """Return allow, block, or poll. Any other stored combination stops."""
    if submitted.decision == "BLOCK" and submitted.status == "blocked":
        return "block"
    if submitted.decision == "ALLOW" and submitted.status == "allowed":
        return "allow"
    if submitted.decision == "REQUIRE_APPROVAL" and submitted.status == "pending_approval":
        return "poll"
    raise InconsistentState(
        "The action state is not consistent enough to continue.",
        operation="run",
        action_id=submitted.id,
    )


def _next_step(current: AgentActionStatus, mode: str) -> str:
    """Return wait, ready, or report. Ready is the only state that run() may execute."""
    action_id = current.action_request_id
    execution = current.execution_status
    if execution == "executing":
        if mode == "resume":
            return "report"
        raise ExecutionInProgress("The action is already executing.", operation=mode, action_id=action_id)
    if execution in _TERMINAL_EXECUTION:
        if mode == "resume":
            return "report"
        raise ExecutionAlreadyFinished(
            "The action has already reached a terminal execution state.",
            operation=mode,
            action_id=action_id,
        )
    if execution == "unknown":
        if mode == "resume":
            return "report"
        raise UnknownOutcome(
            "The backend recorded an uncertain execution outcome.",
            operation=mode,
            action_id=action_id,
        )
    if execution != "not_started" or current.decision is None or current.action_status == "unrecognized":
        raise InconsistentState("The action state is not consistent enough to continue.", operation=mode, action_id=action_id)
    if current.approval_status == "unrecognized":
        raise InconsistentState("The action state is not consistent enough to continue.", operation=mode, action_id=action_id)
    if current.decision == "ALLOW" and current.action_status == "allowed" and current.approval_status is None:
        if mode == "resume":
            return "report"
        raise InconsistentState("The action state is not consistent enough to continue.", operation=mode, action_id=action_id)
    if current.decision == "BLOCK" and current.action_status == "blocked" and current.approval_status is None:
        if mode == "resume":
            return "report"
        raise InconsistentState("The action state is not consistent enough to continue.", operation=mode, action_id=action_id)
    if current.decision != "REQUIRE_APPROVAL" or current.action_status == "unrecognized":
        raise InconsistentState("The action state is not consistent enough to continue.", operation=mode, action_id=action_id)
    approval = current.approval_status
    expired = current.approval_effectively_expired
    if approval == "pending" and current.action_status == "pending_approval":
        if expired is False:
            return "wait"
        if expired is True:
            raise ApprovalExpired("The approval window has closed.", operation=mode, action_id=action_id)
    elif approval is None and current.action_status == "pending_approval":
        raise ApprovalUnavailable("The action does not have a usable approval.", operation=mode, action_id=action_id)
    elif approval == "rejected" and current.action_status == "rejected" and expired is False:
        raise ApprovalRejected("The approval was rejected.", operation=mode, action_id=action_id)
    elif approval == "approved" and current.action_status == "approved":
        if expired is True:
            raise ApprovalExpired("The approval window has closed.", operation=mode, action_id=action_id)
        if expired is False and current.expires_at is not None:
            return "ready" if mode == "run" else "report"
    raise InconsistentState("The action state is not consistent enough to continue.", operation=mode, action_id=action_id)


def _positive_timeout(value: object, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        raise ConfigurationError(f"{name} must be a positive number of seconds.")
    return float(value)


def _label(value: object, name: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 80:
        raise ConfigurationError(f"{name} must be a non-empty string of at most 80 characters.")
    return value


def _arguments(value: dict | None) -> dict:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ConfigurationError("arguments must be an object.")
    return value


def _json_ready(payload: Mapping[str, object]) -> None:
    try:
        json.dumps(payload)
    except (TypeError, ValueError):
        raise ConfigurationError("The action request must be JSON.") from None


def _json_object(response: httpx.Response) -> object:
    try:
        return response.json()
    except ValueError:
        raise ValueError("response is not JSON") from None


def _error_message(response: httpx.Response) -> str | None:
    try:
        payload = response.json()
    except ValueError:
        return None
    if not isinstance(payload, dict):
        return None
    detail = payload.get("detail")
    if isinstance(detail, str):
        return detail
    if isinstance(detail, dict):
        message = detail.get("message")
        if isinstance(message, str):
            return message
    return None
