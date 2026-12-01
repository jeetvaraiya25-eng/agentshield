"""The only tools the execution gateway is allowed to call.

Names in this map are trusted functions defined in this repository.
A caller cannot add a function, a shell command, or a SQL statement.
"""

from collections.abc import Callable

from pydantic import BaseModel, ValidationError

from app.tools.database_read import DatabaseReadArguments, simulate_read
from app.tools.email import EmailSendArguments, simulate_send
from app.tools.files import FileDeleteArguments, simulate_delete
from app.tools.payments import PaymentChargeArguments, simulate_charge


class ToolNotRegistered(Exception):
    """The tool and action pair is not in the trusted registry."""


class InvalidToolArguments(Exception):
    """The stored arguments do not match the registered tool."""


class ToolExecutionFailed(Exception):
    """The simulator reported a definite failure. No exception text is stored."""


class UncertainToolOutcome(Exception):
    """The simulator could not tell whether its effect happened."""


class ToolSpec:
    """One registered simulator and the arguments it accepts."""

    def __init__(self, arguments: type[BaseModel], simulate: Callable[[BaseModel], dict]) -> None:
        self.arguments = arguments
        self.simulate = simulate


REGISTRY: dict[tuple[str, str], ToolSpec] = {
    ("email", "send"): ToolSpec(EmailSendArguments, simulate_send),
    ("files", "delete"): ToolSpec(FileDeleteArguments, simulate_delete),
    ("payments", "charge"): ToolSpec(PaymentChargeArguments, simulate_charge),
    ("database", "read"): ToolSpec(DatabaseReadArguments, simulate_read),
}

_RESULT_FIELDS = {"outcome": str, "row_count": int}


def prepare(tool: str, action: str, arguments: dict | None) -> ToolSpec:
    """Confirm the tool is registered and the stored arguments match it.

    This does not call the simulator.
    """
    spec = REGISTRY.get((_label(tool), _label(action)))
    if spec is None:
        raise ToolNotRegistered()
    try:
        spec.arguments.model_validate(arguments or {})
    except ValidationError:
        raise InvalidToolArguments() from None
    return spec


def invoke(tool: str, action: str, arguments: dict | None) -> dict:
    """Validate stored arguments and call the registered simulator.

    The return value contains only the fields the gateway is willing to store.
    """
    spec = prepare(tool, action, arguments)
    cleaned = spec.arguments.model_validate(arguments or {})
    raw = spec.simulate(cleaned)
    return _public_result(raw)


def _label(value: str) -> str:
    return str(value).strip().lower()


def _public_result(raw: dict) -> dict:
    """Drop every field the simulator was not explicitly allowed to return."""
    public: dict[str, str | int] = {}
    for key, expected in _RESULT_FIELDS.items():
        value = raw.get(key)
        if isinstance(value, bool) or not isinstance(value, expected):
            continue
        if isinstance(value, str):
            if len(value) > 40:
                continue
            public[key] = value
        else:
            public[key] = value
    if "outcome" not in public:
        public["outcome"] = "unknown"
    return public
