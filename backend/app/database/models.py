"""PostgreSQL tables for AgentShield.

These classes describe the tables. They are not created when the API starts.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, JSON, String, Text, Uuid, event
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.connection import Base
from app.security.approval_expiry import is_past_deadline, pending_deadline, pending_has_expired


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Agent(Base):
    """A registered AI agent."""

    __tablename__ = "agents"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(32), default="active", nullable=False)
    # Null only for rows created before ownership existed. New agents always set an owner.
    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    policies: Mapped[list[Policy]] = relationship(back_populates="agent")
    action_requests: Mapped[list[ActionRequest]] = relationship(back_populates="agent")
    audit_logs: Mapped[list[AuditLog]] = relationship(back_populates="agent")
    credentials: Mapped[list[AgentCredential]] = relationship(back_populates="agent")

    __table_args__ = (Index("ix_agents_owner_created", "owner_user_id", "created_at", "id"),)


class Policy(Base):
    """A permission or restriction that belongs to one agent."""

    __tablename__ = "policies"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    agent_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("agents.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    tool: Mapped[str | None] = mapped_column(String(80), nullable=True)
    action: Mapped[str | None] = mapped_column(String(80), nullable=True)
    effect: Mapped[str] = mapped_column(String(32), nullable=False)
    priority: Mapped[int] = mapped_column(Integer, default=100, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # Version 1 is the original priority rule and has no conditions.
    # Version 2 adds a conjunction of typed conditions. Existing rows stay version 1.
    semantics_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    conditions: Mapped[list] = mapped_column(JSON, nullable=False, default=list, server_default="[]")
    # Incremented on every update so a stale write cannot replace a newer definition.
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    agent: Mapped[Agent] = relationship(back_populates="policies")

    __table_args__ = (Index("ix_policies_agent_order", "agent_id", "priority", "created_at", "id"),)
    __mapper_args__ = {"version_id_col": revision}


@event.listens_for(Policy.__table__, "after_create")
def _install_sqlite_policy_limit(target, connection, **_kwargs) -> None:
    """Create the SQLite cap when the table is created. PostgreSQL uses migration 0006."""
    del target
    if connection.dialect.name != "sqlite":
        return
    from app.security.policy_limit import install_sqlite_policy_limit

    install_sqlite_policy_limit(connection)


class ActionRequest(Base):
    """One action an agent asked to perform."""

    __tablename__ = "action_requests"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    agent_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("agents.id"), nullable=False)
    tool: Mapped[str] = mapped_column(String(80), nullable=False)
    action: Mapped[str] = mapped_column(String(80), nullable=False)
    resource: Mapped[str | None] = mapped_column(Text, nullable=True)
    arguments: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    decision: Mapped[str | None] = mapped_column(String(32), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="received", nullable=False)
    # Null only for rows created before execution existed. New actions always set a hash.
    request_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    execution_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="not_started", server_default="not_started"
    )
    execution_claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    execution_result: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    agent: Mapped[Agent] = relationship(back_populates="action_requests")
    approval: Mapped[Approval | None] = relationship(back_populates="action_request", uselist=False)
    audit_logs: Mapped[list[AuditLog]] = relationship(back_populates="action_request")

    __table_args__ = (Index("ix_action_requests_agent_created", "agent_id", "created_at", "id"),)


class Approval(Base):
    """The human decision for an action that was held for review."""

    __tablename__ = "approvals"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    action_request_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("action_requests.id"), unique=True, nullable=False
    )
    status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)
    reviewer: Mapped[str | None] = mapped_column(String(120), nullable=True)
    reviewer_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True, index=True
    )
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Set only when a human approves. Pending and rejected rows leave both empty.
    request_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    action_request: Mapped[ActionRequest] = relationship(back_populates="approval")

    __table_args__ = (Index("ix_approvals_status_created", "status", "created_at", "id"),)

    @property
    def pending_expires_at(self) -> datetime:
        """When this pending approval can no longer be approved. This is not expires_at."""
        return pending_deadline(self.created_at)

    @property
    def effectively_expired(self) -> bool:
        """Whether the current window for this row has closed.

        Pending means the decision window has closed. Approved means the
        execution window has closed. The stored status is not changed.
        """
        if self.status == "pending":
            return pending_has_expired(self.created_at)
        if self.status == "approved":
            return is_past_deadline(self.expires_at)
        return False


class AuditLog(Base):
    """A record of a decision or an action. This is the history of what happened."""

    __tablename__ = "audit_logs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    agent_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("agents.id"), nullable=True)
    action_request_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("action_requests.id"), nullable=True)
    event_type: Mapped[str] = mapped_column(String(80), nullable=False)
    decision: Mapped[str | None] = mapped_column(String(32), nullable=True)
    detail: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    agent: Mapped[Agent | None] = relationship(back_populates="audit_logs")
    action_request: Mapped[ActionRequest | None] = relationship(back_populates="audit_logs")

    __table_args__ = (
        Index("ix_audit_logs_agent_created", "agent_id", "created_at", "id"),
        Index("ix_audit_logs_action_request_id", "action_request_id"),
        Index("ix_audit_logs_created", "created_at", "id"),
    )


class AgentCredential(Base):
    """A revocable API key for one agent. Only the hash of the secret is stored."""

    __tablename__ = "agent_credentials"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    agent_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("agents.id"), nullable=False, index=True)
    key_id: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    secret_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    key_hint: Mapped[str] = mapped_column(String(8), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="active", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    agent: Mapped[Agent] = relationship(back_populates="credentials")

    __table_args__ = (Index("ix_agent_credentials_agent_created", "agent_id", "created_at", "id"),)


class User(Base):
    """A human reviewer. The password is stored only as an Argon2 hash."""

    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(254), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="active", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    sessions: Mapped[list[UserSession]] = relationship(back_populates="user")


class UserSession(Base):
    """An opaque human login. The session secret and CSRF token are stored as hashes."""

    __tablename__ = "user_sessions"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    secret_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    csrf_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    user: Mapped[User] = relationship(back_populates="sessions")


class BenchmarkResult(Base):
    """The outcome of one security benchmark scenario."""

    __tablename__ = "benchmark_results"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    scenario_id: Mapped[str] = mapped_column(String(80), nullable=False)
    scenario_description: Mapped[str] = mapped_column(Text, default="")
    expected_decision: Mapped[str] = mapped_column(String(32), nullable=False)
    actual_decision: Mapped[str] = mapped_column(String(32), nullable=False)
    matched: Mapped[bool] = mapped_column(Boolean, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
