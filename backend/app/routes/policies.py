"""Create, list, update, and delete agent policies.

These routes store rules. They do not decide whether an action is allowed.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm.exc import StaleDataError
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.database.models import Policy
from app.schemas.policies import PolicyCreate, PolicyRead, PolicyUpdate, normalize_policy_fields
from app.security.access import owned_agent, owned_policy
from app.security.dependencies import HumanAuth, get_current_user, require_csrf
from app.security.pages import apply_window, encode_policy, mark_page, page_window, policy_after
from app.security.request_limits import limit_mutation, limit_read

router = APIRouter(prefix="/policies", tags=["Policies"])

# These columns cannot be cleared. Tool and action may be set to null.
_REQUIRED_UPDATES = ("effect", "priority", "enabled")


def _database_unavailable() -> HTTPException:
    """A safe error for the caller. It does not include SQL or connection details."""
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="The database could not complete the request.",
    )


@router.post("", response_model=PolicyRead, status_code=status.HTTP_201_CREATED)
def create_policy(
    payload: PolicyCreate,
    db: Session = Depends(get_db),
    auth: HumanAuth = Depends(require_csrf),
) -> Policy:
    """Save a policy for an agent this user owns."""
    limit_mutation(auth.user.id)
    owned_agent(db, payload.agent_id, auth.user.id)
    try:
        version, conditions = normalize_policy_fields(
            payload.tool, payload.action, payload.semantics_version, payload.conditions
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc
    policy = Policy(
        agent_id=payload.agent_id,
        name=payload.name,
        description=payload.description,
        tool=payload.tool,
        action=payload.action,
        effect=payload.effect.value,
        priority=payload.priority,
        enabled=payload.enabled,
        semantics_version=version,
        conditions=conditions,
    )
    db.add(policy)
    try:
        db.commit()
        db.refresh(policy)
    except SQLAlchemyError:
        db.rollback()
        raise _database_unavailable()
    return policy


@router.get("/{agent_id}", response_model=list[PolicyRead])
def list_policies(
    agent_id: UUID,
    response: Response,
    page: tuple[int, int] = Depends(page_window),
    db: Session = Depends(get_db),
    auth: HumanAuth = Depends(get_current_user),
) -> list[Policy]:
    """Return one page of that agent's policies. An existing agent with none gets an empty list."""
    limit_read(auth.user.id)
    owned_agent(db, agent_id, auth.user.id)
    try:
        total = db.scalar(select(func.count()).select_from(Policy).where(Policy.agent_id == agent_id))
        statement = apply_window(
            select(Policy).where(Policy.agent_id == agent_id).order_by(Policy.priority, Policy.created_at, Policy.id),
            page,
            policy_after(Policy.priority, Policy.created_at, Policy.id, page),
        )
        policies = list(db.scalars(statement).all())
    except SQLAlchemyError:
        raise _database_unavailable()
    nxt = (
        encode_policy(policies[-1].priority, policies[-1].created_at, policies[-1].id)
        if len(policies) == page.limit
        else None
    )
    mark_page(response, total=int(total or 0), limit=page.limit, offset=page.offset, next_cursor=nxt)
    return policies


@router.patch("/{policy_id}", response_model=PolicyRead)
def update_policy(
    policy_id: UUID,
    payload: PolicyUpdate,
    db: Session = Depends(get_db),
    auth: HumanAuth = Depends(require_csrf),
) -> Policy:
    """Change only the fields included in the request."""
    limit_mutation(auth.user.id)
    policy = owned_policy(db, policy_id, auth.user.id)
    changes = payload.model_dump(exclude_unset=True)
    for field in (*_REQUIRED_UPDATES, "semantics_version", "conditions"):
        if field in changes and changes[field] is None:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=f"{field} cannot be null.")
    for field, value in changes.items():
        if field == "effect" and value is not None:
            value = value.value
        setattr(policy, field, value)
    # A missing or non-list value must not become an empty list. Empty would
    # turn a version 2 restriction into an unconditional tool rule.
    if not isinstance(policy.conditions, list):
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="The stored policy definition is invalid.",
        )
    try:
        version, conditions = normalize_policy_fields(
            policy.tool, policy.action, policy.semantics_version, policy.conditions
        )
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc
    policy.semantics_version = version
    policy.conditions = conditions
    try:
        db.commit()
        db.refresh(policy)
    except StaleDataError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The policy changed before this update was saved.",
        )
    except SQLAlchemyError:
        db.rollback()
        raise _database_unavailable()
    return policy


@router.delete("/{policy_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_policy(
    policy_id: UUID,
    db: Session = Depends(get_db),
    auth: HumanAuth = Depends(require_csrf),
) -> Response:
    """Remove one policy. The agent is left in place."""
    limit_mutation(auth.user.id)
    policy = owned_policy(db, policy_id, auth.user.id)
    try:
        db.delete(policy)
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise _database_unavailable()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
