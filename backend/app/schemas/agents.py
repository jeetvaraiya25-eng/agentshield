"""Request and response shapes for registered agents."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class AgentCreate(BaseModel):
    """Data needed to register an agent. The database assigns the id and timestamps."""

    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=2048)
    status: str = Field(default="active", min_length=1, max_length=32)


class AgentRead(BaseModel):
    """An agent as it is stored, including its id and timestamps."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    description: str
    status: str
    created_at: datetime
    updated_at: datetime


class AgentCreated(AgentRead):
    """Registration response. api_key is present only in this response."""

    api_key: str
    credential_id: UUID
    key_hint: str


class AgentStatusUpdate(BaseModel):
    """The only agent field a human can change after registration."""

    status: Literal["active", "inactive"]


class CredentialRead(BaseModel):
    """A stored credential without its secret or secret hash."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    key_id: str
    key_hint: str
    status: str
    created_at: datetime
    revoked_at: datetime | None


class CredentialCreated(CredentialRead):
    """Rotation response. api_key is present only in this response."""

    api_key: str
