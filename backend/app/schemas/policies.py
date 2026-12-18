"""Request and response shapes for agent permissions."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.actions import Decision
from app.security.policy_contract import PolicyDefinitionError, validated_definition


class PolicyCreate(BaseModel):
    """A permission or restriction to attach to one agent."""

    agent_id: UUID
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=2048)
    tool: str | None = Field(default=None, max_length=80)
    action: str | None = Field(default=None, max_length=80)
    effect: Decision
    priority: int = Field(default=100, ge=0)
    enabled: bool = True
    semantics_version: int = 1
    conditions: list = Field(default_factory=list)

    @field_validator("semantics_version", mode="before")
    @classmethod
    def version_is_an_integer(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("The policy semantics version is not supported.")
        return value

    @field_validator("conditions")
    @classmethod
    def conditions_are_bounded(cls, value: list) -> list:
        if len(value) > 8:
            raise ValueError("A policy has too many conditions.")
        return value


class PolicyUpdate(BaseModel):
    """Fields that can be changed later. Leave a field out to keep its current value."""

    tool: str | None = Field(default=None, max_length=80)
    action: str | None = Field(default=None, max_length=80)
    effect: Decision | None = None
    priority: int | None = Field(default=None, ge=0)
    enabled: bool | None = None
    semantics_version: int | None = None
    conditions: list | None = None
    expected_revision: int | None = Field(default=None, ge=0)

    @field_validator("expected_revision", mode="before")
    @classmethod
    def revision_is_an_integer(cls, value: object) -> object:
        if value is None or type(value) is int:
            return value
        raise ValueError("The policy revision is not valid.")

    @field_validator("semantics_version", mode="before")
    @classmethod
    def version_is_an_integer(cls, value: object) -> object:
        if value is None or type(value) is int:
            return value
        raise ValueError("The policy semantics version is not supported.")


class PolicyRead(BaseModel):
    """A stored policy, including its id and creation time."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    agent_id: UUID
    name: str
    description: str
    tool: str | None
    action: str | None
    effect: Decision
    priority: int
    enabled: bool
    semantics_version: int = 1
    conditions: list = Field(default_factory=list)
    revision: int = 0
    created_at: datetime


def normalize_policy_fields(tool, action, semantics_version: int, conditions: list) -> tuple[int, list]:
    """Return stored semantics fields or raise ValueError with a fixed message."""
    try:
        return validated_definition(tool, action, semantics_version, conditions)
    except PolicyDefinitionError as exc:
        raise ValueError(str(exc)) from exc
