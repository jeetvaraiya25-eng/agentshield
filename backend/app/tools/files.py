"""Simulated file deletion. This module does not touch the filesystem."""

from pydantic import BaseModel, ConfigDict, Field, field_validator


class FileDeleteArguments(BaseModel):
    """Arguments accepted by the simulated file tool."""

    model_config = ConfigDict(extra="forbid")

    path: str = Field(min_length=1, max_length=500)

    @field_validator("path")
    @classmethod
    def path_is_plain_text(cls, value: str) -> str:
        if "\x00" in value or not value.strip():
            raise ValueError("invalid path")
        return value


def simulate_delete(arguments: FileDeleteArguments) -> dict:
    """Return a fixed result. No file is deleted."""
    del arguments
    return {"outcome": "deleted"}
