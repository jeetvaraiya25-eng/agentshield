"""Safe SDK exceptions.

Messages are fixed sentences. They do not include response bodies, request
payloads, or credentials.
"""

from uuid import UUID


class AgentShieldError(Exception):
    """Base error for the AgentShield client."""

    def __init__(
        self,
        message: str,
        *,
        operation: str | None = None,
        status_code: int | None = None,
        action_id: UUID | None = None,
    ) -> None:
        super().__init__(message)
        self.operation = operation
        self.status_code = status_code
        self.action_id = action_id


class ConfigurationError(AgentShieldError):
    """The client settings are invalid. No request was sent."""


class ClientClosed(AgentShieldError):
    """The HTTP client has been closed."""


class NetworkTimeout(AgentShieldError):
    """The connection was not established, or a read-only request timed out."""


class UncertainSubmission(AgentShieldError):
    """POST /actions may have reached the backend. The SDK did not retry it."""


class UncertainExecution(AgentShieldError):
    """POST /execute may have reached the backend. The SDK did not retry it."""


class MalformedResponse(AgentShieldError):
    """The response did not match the documented contract."""


class APIError(AgentShieldError):
    """The backend returned a documented error response."""


class InvalidCredentials(APIError):
    """The API key is missing, invalid, or revoked."""


class InactiveAgent(APIError):
    """The authenticated agent is not active."""


class AgentMismatch(APIError):
    """The API key belongs to a different agent from the request."""


class ActionNotFound(APIError):
    """The action does not exist for this agent."""


class PolicyDenied(APIError):
    """The backend refused the action because of policy."""


class ApprovalUnavailable(APIError):
    """The action has no usable approval."""


class ApprovalRejected(AgentShieldError):
    """The human rejected the action."""


class ApprovalExpired(AgentShieldError):
    """The approval window has closed."""


class ApprovalTimeout(AgentShieldError):
    """The SDK stopped waiting. The backend approval was not changed."""


class InconsistentState(AgentShieldError):
    """The stored fields do not describe a state the SDK can act on."""


class ExecutionInProgress(AgentShieldError):
    """The action is already executing."""


class ExecutionAlreadyFinished(AgentShieldError):
    """Status shows a finished execution. This is not a new execute response."""


class ExecutionConflict(APIError):
    """The action cannot be executed again."""


class UnknownOutcome(APIError):
    """The backend recorded an uncertain outcome and will not retry it."""


class SimulatorFailed(APIError):
    """The simulated tool reported a failure."""


class BackendUnavailable(APIError):
    """The backend could not complete a read or rejected the service configuration."""


class RateLimited(APIError):
    """A response whose HTTP status is 429.

    This names the status the SDK received. It does not prove which host
    produced the response, and it does not prove that a request avoided
    submission or execution. The application uses one fixed detail when it
    refuses a request before changing an action. An intermediary can return
    that same detail, so a POST carrying it stays UncertainSubmission or
    UncertainExecution and is not retried.
    """


class RequestRejected(APIError):
    """The response rejected the request as invalid or too large.

    HTTP 413 and HTTP 422 are the size and schema checks. The exact execute
    detail for stored arguments that fail the tool schema is also this error.
    That detail means the backend stored the execution as prevented and did
    not call the simulator. Any other HTTP 403 stays uncertain on a POST.
    A copied status does not prove which host wrote it, and the SDK does not
    retry the POST.
    """


class UnexpectedResponse(APIError):
    """A read returned a status outside the documented contract.

    An ambiguous POST is reported as UncertainSubmission or UncertainExecution
    instead. Those errors mean the server may already have accepted the request.
    """
