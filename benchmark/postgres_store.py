"""Local PostgreSQL identity checks and benchmark-owned row cleanup.

This module imports the application only after isolation has configured the URL.
It does not create tables, drop the schema, or write BenchmarkResult.
"""

from __future__ import annotations

import uuid

from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import OperationalError, ProgrammingError, SQLAlchemyError

from benchmark.isolation import IsolationError
from benchmark.postgres_url import APPLICATION_TABLES, require_empty_counts


def assert_local_and_empty() -> dict[str, int]:
    """Confirm the connected database and refuse to continue when any application table has rows."""
    counts = table_counts()
    require_empty_counts(counts)
    return counts


def table_counts() -> dict[str, int]:
    """Return a count for each application table after the identity check."""
    _assert_identity()
    from app.database.connection import SessionLocal
    from app.database.models import (
        ActionRequest,
        Agent,
        AgentCredential,
        Approval,
        AuditLog,
        BenchmarkResult,
        Policy,
        User,
        UserSession,
    )

    models = (
        User,
        Agent,
        Policy,
        ActionRequest,
        Approval,
        AuditLog,
        AgentCredential,
        UserSession,
        BenchmarkResult,
    )
    if SessionLocal is None:
        raise IsolationError("database_engine_missing")
    try:
        with SessionLocal() as db:
            counts = {
                model.__tablename__: int(db.scalar(select(func.count()).select_from(model)) or 0) for model in models
            }
    except OperationalError:
        raise IsolationError("postgres_unavailable") from None
    except ProgrammingError:
        raise IsolationError("schema_unavailable") from None
    except SQLAlchemyError:
        raise IsolationError("postgres_unavailable") from None
    if set(counts) != set(APPLICATION_TABLES):
        raise IsolationError("unexpected_table_set")
    return counts


def delete_created_users(user_ids: list[uuid.UUID]) -> None:
    """Delete benchmark-owned rows in foreign-key order. Other rows are left in place."""
    if not user_ids:
        return
    _assert_identity()
    from app.database.connection import SessionLocal
    from app.database.models import ActionRequest, Agent, AgentCredential, Approval, AuditLog, Policy, User, UserSession

    if SessionLocal is None:
        raise IsolationError("database_engine_missing")
    with SessionLocal() as db:
        identity = db.execute(text("SELECT current_database(), current_user")).one()
        if tuple(identity) != ("agentshield_test", "agentshield"):
            db.rollback()
            raise IsolationError("postgres_identity_mismatch")
        agent_ids = list(db.scalars(select(Agent.id).where(Agent.owner_user_id.in_(user_ids))).all())
        if agent_ids:
            request_ids = list(db.scalars(select(ActionRequest.id).where(ActionRequest.agent_id.in_(agent_ids))).all())
            if request_ids:
                db.execute(delete(Approval).where(Approval.action_request_id.in_(request_ids)))
                db.execute(delete(AuditLog).where(AuditLog.action_request_id.in_(request_ids)))
            db.execute(delete(AuditLog).where(AuditLog.agent_id.in_(agent_ids)))
            db.execute(delete(ActionRequest).where(ActionRequest.agent_id.in_(agent_ids)))
            db.execute(delete(Policy).where(Policy.agent_id.in_(agent_ids)))
            db.execute(delete(AgentCredential).where(AgentCredential.agent_id.in_(agent_ids)))
            db.execute(delete(Agent).where(Agent.id.in_(agent_ids)))
        db.execute(delete(UserSession).where(UserSession.user_id.in_(user_ids)))
        result = db.execute(delete(User).where(User.id.in_(user_ids)))
        if result.rowcount != len(user_ids):
            db.rollback()
            raise IsolationError("cleanup_user_mismatch")
        db.commit()


def read_approval_state(action_id: str, owner_id: str) -> dict[str, object]:
    """Return the stored decision fields needed to judge one approval trial."""
    from app.database.connection import SessionLocal
    from app.database.models import ActionRequest, Approval, AuditLog

    if SessionLocal is None:
        raise IsolationError("database_engine_missing")
    with SessionLocal() as db:
        action = db.get(ActionRequest, uuid.UUID(action_id))
        if action is None:
            raise IsolationError("stored_action_missing")
        approvals = list(db.scalars(select(Approval).where(Approval.action_request_id == action.id)).all())
        audits = int(
            db.scalar(
                select(func.count())
                .select_from(AuditLog)
                .where(AuditLog.action_request_id == action.id, AuditLog.event_type == "approval_decided")
            )
            or 0
        )
    approval = approvals[0] if len(approvals) == 1 else None
    reviewer_consistent = False
    stored_approval = None
    if approval is not None:
        stored_approval = approval.status
        reviewer_consistent = (
            approval.reviewer == "Benchmark User"
            and str(approval.reviewer_user_id) == owner_id
            and approval.decided_at is not None
        )
    return {
        "approval_rows": len(approvals),
        "stored_approval": stored_approval,
        "stored_lifecycle": action.status,
        "reviewer_consistent": reviewer_consistent,
        "audit_decisions": audits,
    }


def read_execution_state(action_id: str) -> dict[str, object]:
    """Return the stored execution fields needed to judge one execution trial."""
    from app.database.connection import SessionLocal
    from app.database.models import ActionRequest

    if SessionLocal is None:
        raise IsolationError("database_engine_missing")
    with SessionLocal() as db:
        action = db.get(ActionRequest, uuid.UUID(action_id))
        if action is None:
            raise IsolationError("stored_action_missing")
        result = action.execution_result if isinstance(action.execution_result, dict) else None
        safe = None
        if isinstance(result, dict) and isinstance(result.get("outcome"), str):
            safe = {"outcome": result["outcome"]}
        return {
            "stored_lifecycle": action.status,
            "stored_execution": action.execution_status,
            "stored_decision": action.decision,
            "stored_result": safe,
        }


def _assert_identity() -> None:
    from app.database.connection import SessionLocal, engine

    if engine is None or SessionLocal is None:
        raise IsolationError("database_engine_missing")
    url = engine.url
    if (
        url.host not in {"127.0.0.1", "localhost"}
        or url.port != 5433
        or url.database != "agentshield_test"
        or url.username != "agentshield"
    ):
        raise IsolationError("engine_target_rejected")
    try:
        with SessionLocal() as db:
            identity = db.execute(text("SELECT current_database(), current_user")).one()
    except OperationalError:
        raise IsolationError("postgres_unavailable") from None
    except SQLAlchemyError:
        raise IsolationError("postgres_unavailable") from None
    if tuple(identity) != ("agentshield_test", "agentshield"):
        raise IsolationError("postgres_identity_mismatch")
