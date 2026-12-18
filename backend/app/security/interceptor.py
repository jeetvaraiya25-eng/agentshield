"""Record an action request only after the policy engine decides.

This module does not run tools and does not call an AI model. ALLOW means a
policy permitted the request. It does not mean the action was executed or
that a person approved it.
"""

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.database.models import ActionRequest, Agent, Approval, AuditLog, Policy
from app.schemas.actions import ActionRequestCreate, Decision
from app.security.policy_engine import evaluate
from app.security.request_hash import canonical_request_hash
from app.security.schema_readiness import require_authorization_schema

# The caller never chooses these values.
_STATUS_FOR_DECISION = {
    Decision.ALLOW: "allowed",
    Decision.BLOCK: "blocked",
    Decision.REQUIRE_APPROVAL: "pending_approval",
}


def intercept_action(db: Session, payload: ActionRequestCreate) -> ActionRequest:
    """Evaluate one request and store the decision in a single transaction."""
    require_authorization_schema(db)
    agent = _agent_for_decision(db, payload.agent_id)
    policies = _policies_for_agent(db, agent.id)
    outcome = evaluate(str(agent.id), payload.tool, payload.action, policies, payload.arguments)

    action_request = ActionRequest(
        agent_id=agent.id,
        tool=payload.tool,
        action=payload.action,
        resource=payload.resource,
        arguments=payload.arguments,
        decision=outcome.decision.value,
        status=_STATUS_FOR_DECISION[outcome.decision],
        request_hash=canonical_request_hash(
            agent.id,
            payload.tool,
            payload.action,
            payload.resource,
            payload.arguments,
        ),
        execution_status="not_started",
    )
    db.add(action_request)
    try:
        db.flush()
        db.add(_requested_log(agent.id, action_request))
        db.add(_decided_log(agent.id, action_request, outcome))
        if outcome.decision is Decision.REQUIRE_APPROVAL:
            db.add(
                Approval(
                    action_request_id=action_request.id,
                    status="pending",
                    reviewer=None,
                    reviewer_user_id=None,
                    comment=None,
                    decided_at=None,
                )
            )
        db.commit()
        db.refresh(action_request)
    except SQLAlchemyError:
        db.rollback()
        raise _database_unavailable()
    return action_request


def _agent_for_decision(db: Session, agent_id) -> Agent:
    """Reload the agent in this transaction and refuse the write when it is not active."""
    try:
        agent = db.get(Agent, agent_id, populate_existing=True)
    except SQLAlchemyError:
        db.rollback()
        raise _database_unavailable()
    if agent is None:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found.")
    if agent.status != "active":
        db.rollback()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This agent is inactive.")
    return agent


def _policies_for_agent(db: Session, agent_id) -> list[Policy]:
    """Load only this agent's policies. Disabled rows are included and ignored by the engine."""
    try:
        return list(db.scalars(select(Policy).where(Policy.agent_id == agent_id)).all())
    except SQLAlchemyError:
        raise _database_unavailable()


def _requested_log(agent_id, action_request: ActionRequest) -> AuditLog:
    return AuditLog(
        agent_id=agent_id,
        action_request_id=action_request.id,
        event_type="action_requested",
        decision=None,
        detail={
            "tool": action_request.tool,
            "action": action_request.action,
            "resource_present": action_request.resource is not None,
        },
    )


def _decided_log(agent_id, action_request: ActionRequest, outcome) -> AuditLog:
    return AuditLog(
        agent_id=agent_id,
        action_request_id=action_request.id,
        event_type="action_decided",
        decision=outcome.decision.value,
        detail={
            "tool": action_request.tool,
            "action": action_request.action,
            "resource_present": action_request.resource is not None,
            "reason": outcome.reason,
            "matched_policy_id": outcome.matched_policy_id,
            "policy_reason_code": outcome.reason_code,
        },
    )


def _database_unavailable() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="The database could not complete the request.",
    )
