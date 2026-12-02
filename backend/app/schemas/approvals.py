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
    """The human choice. The reviewer name comes from the logged-in user.

    Request hashes, expiry timestamps, and reviewer identity are not accepted
    from the client. Extra fields are ignored.
    """

    status: ApprovalStatus
    comment: str | None = Field(default=None, max_length=2048)

    @field_validator("status")
    @classmethod
    def must_be_final(cls, value: ApprovalStatus) -> ApprovalStatus:
        if value is ApprovalStatus.PENDING:
            raise ValueError("A decision must be approved or rejected.")
        return value


class ApprovalRead(BaseModel):
    """A stored approval, including when it was opened and when it was decided.

    pending_expires_at is the deadline for making the human decision. expires_at
    is the deadline for executing an approved action. It stays empty until the
    server approves the row. effectively_expired is calculated by the server.
    It is true when a pending decision window or an approved execution window
    has closed. The stored status remains pending or approved.
    """

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    action_request_id: UUID
    status: ApprovalStatus
    reviewer: str | None
    reviewer_user_id: UUID | None
    comment: str | None
    created_at: datetime
    decided_at: datetime | None
    expires_at: datetime | None = None
    pending_expires_at: datetime
    effectively_expired: bool
