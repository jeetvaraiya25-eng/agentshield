"""Owner checks for human routes.

A resource that belongs to someone else is reported as missing.
"""

from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.database.models import ActionRequest, Agent, Approval, AuditLog, Policy


def database_unavailable() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="The database could not complete the request.",
    )


def owned_agent(db: Session, agent_id: UUID, owner_id: UUID) -> Agent:
    """Return the agent when this user owns it."""
    try:
        agent = db.get(Agent, agent_id)
    except SQLAlchemyError:
        raise database_unavailable()
    if agent is None or agent.owner_user_id != owner_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found.")
    return agent


def owned_policy(db: Session, policy_id: UUID, owner_id: UUID) -> Policy:
    """Return the policy when this user owns its agent."""
    try:
        policy = db.get(Policy, policy_id)
    except SQLAlchemyError:
        raise database_unavailable()
    if policy is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Policy not found.")
    try:
        agent = db.get(Agent, policy.agent_id)
    except SQLAlchemyError:
        raise database_unavailable()
    if agent is None or agent.owner_user_id != owner_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Policy not found.")
    return policy


def owned_action(db: Session, action_id: UUID, owner_id: UUID) -> ActionRequest:
    """Return the action request when this user owns its agent."""
    try:
        action_request = db.get(ActionRequest, action_id)
    except SQLAlchemyError:
        raise database_unavailable()
    if action_request is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Action request not found.")
    try:
        agent = db.get(Agent, action_request.agent_id)
    except SQLAlchemyError:
        raise database_unavailable()
    if agent is None or agent.owner_user_id != owner_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Action request not found.")
    return action_request


def audit_matches_action():
    """True for an agent-only audit, or an action owned by that same agent.

    A non-null action id with no row, or an action on a different agent, is not visible.
    """
    return or_(AuditLog.action_request_id.is_(None), ActionRequest.agent_id == AuditLog.agent_id)


def owned_audit(db: Session, audit_id: UUID, owner_id: UUID) -> tuple[AuditLog, UUID | None]:
    """Return an owned audit whose action, when present, belongs to the same agent.

    A missing row, another user's row, and a mismatched action produce the same not-found error.
    """
    try:
        row = db.execute(
            select(AuditLog, ActionRequest.agent_id)
            .join(Agent, AuditLog.agent_id == Agent.id)
            .outerjoin(ActionRequest, AuditLog.action_request_id == ActionRequest.id)
            .where(AuditLog.id == audit_id, Agent.owner_user_id == owner_id, audit_matches_action())
        ).one_or_none()
    except SQLAlchemyError:
        raise database_unavailable()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Audit event not found.")
    audit, action_agent_id = row
    visible_action_id = audit.action_request_id if action_agent_id == audit.agent_id else None
    return audit, visible_action_id


def owned_approval(db: Session, approval_id: UUID, owner_id: UUID) -> Approval:
    """Return the approval when this user owns the agent behind its action request."""
    try:
        approval = db.get(Approval, approval_id)
    except SQLAlchemyError:
        raise database_unavailable()
    if approval is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval not found.")
    try:
        action_request = db.get(ActionRequest, approval.action_request_id)
        agent = db.get(Agent, action_request.agent_id) if action_request is not None else None
    except SQLAlchemyError:
        raise database_unavailable()
    if agent is None or agent.owner_user_id != owner_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval not found.")
    return approval
