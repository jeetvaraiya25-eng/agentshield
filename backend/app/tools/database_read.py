"""Simulated database read. This module does not open a database connection."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class DatabaseReadArguments(BaseModel):
    """Arguments accepted by the simulated database read."""

    model_config = ConfigDict(extra="forbid")

    table: Literal["customers", "orders"]
    limit: int = Field(ge=1, le=5)


def simulate_read(arguments: DatabaseReadArguments) -> dict:
    """Return a fixed count. Caller SQL is not accepted or executed."""
    del arguments
    return {"outcome": "read", "row_count": 1}
