"""Request and response shapes for human approval of a held action."""

from datetime import datetime
from enum import Enum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ApprovalStatus(str, Enum):
    """Status stored on an approval row. Values match the database text."""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class ApprovalCreate(BaseModel):
    """Opens an approval for one action request. Status starts as pending."""

    action_request_id: UUID
    status: ApprovalStatus = ApprovalStatus.PENDING
    reviewer: str | None = Field(default=None, max_length=120)
    comment: str | None = None


class ApprovalDecision(BaseModel):
    """The human choice. Pending is not accepted here, and the reviewer is required."""

    status: ApprovalStatus
    reviewer: str = Field(min_length=1, max_length=120)
    comment: str | None = None

    @field_validator("reviewer", mode="before")
    @classmethod
    def reviewer_must_have_text(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip()
        return value

    @field_validator("status")
    @classmethod
    def must_be_final(cls, value: ApprovalStatus) -> ApprovalStatus:
        if value is ApprovalStatus.PENDING:
            raise ValueError("A decision must be approved or rejected.")
        return value


class ApprovalRead(BaseModel):
    """A stored approval, including when it was opened and when it was decided."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    action_request_id: UUID
    status: ApprovalStatus
    reviewer: str | None
    comment: str | None
    created_at: datetime
    decided_at: datetime | None
