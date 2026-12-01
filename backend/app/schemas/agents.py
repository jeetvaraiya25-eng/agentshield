"""Request and response shapes for registered agents."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class AgentCreate(BaseModel):
    """Data needed to register an agent. The database assigns the id and timestamps."""

    name: str = Field(min_length=1, max_length=120)
    description: str = ""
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
