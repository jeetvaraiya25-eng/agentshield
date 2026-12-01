"""Simulated email send. This module does not open a network connection."""

from pydantic import BaseModel, ConfigDict, Field, field_validator


class EmailSendArguments(BaseModel):
    """Arguments accepted by the simulated email tool."""

    model_config = ConfigDict(extra="forbid")

    to: str = Field(min_length=3, max_length=254)
    subject: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=5000)

    @field_validator("to")
    @classmethod
    def recipient_has_at(cls, value: str) -> str:
        if " " in value or value.count("@") != 1 or value.startswith("@") or value.endswith("@"):
            raise ValueError("invalid recipient")
        return value


def simulate_send(arguments: EmailSendArguments) -> dict:
    """Return a fixed result. The message is not sent."""
    del arguments
    return {"outcome": "sent"}
