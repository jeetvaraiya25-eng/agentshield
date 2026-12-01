"""Request and response shapes for security benchmark results."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.actions import Decision


class BenchmarkResultCreate(BaseModel):
    """The outcome to store for one benchmark scenario."""

    scenario_id: str = Field(min_length=1, max_length=80)
    scenario_description: str = ""
    expected_decision: Decision
    actual_decision: Decision
    matched: bool


class BenchmarkResultRead(BaseModel):
    """A stored benchmark result, including its id and time."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    scenario_id: str
    scenario_description: str
    expected_decision: Decision
    actual_decision: Decision
    matched: bool
    created_at: datetime
