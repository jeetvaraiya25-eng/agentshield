"""Execute one stored action through the trusted tool registry.

Authorization boundary
----------------------
The agent API key is checked before this function runs. Inside the execution
transaction the gateway loads the stored row and checks, before the claim:

- the presented credential still matches and is active
- the agent is active
- the action belongs to that agent
- the stored decision is ALLOW, or REQUIRE_APPROVAL with a bound unexpired approval
- the current policy still permits that path
- the stored request hash matches the canonical payload
- an approval hash, when required, matches that same hash
- the tool is registered and the stored arguments are valid
- execution_status is not_started

A stored REQUIRE_APPROVAL request still requires a matching approved, unexpired
approval when the current policy is ALLOW. A current BLOCK decision never runs.

The claim is a conditional update from not_started to executing. It is
committed before the simulator is called. A failed claim does not call the
simulator.

After that commit, and still before the simulator, the credential, agent,
approval binding, approval expiry, and current policy are checked again. If
any of those checks fail, the row moves from executing to prevented and the
simulator is not called. That second check is not atomic with the simulator
call. A revocation, expiry, or policy change that lands after the simulator
has started cannot undo the call.

A crash after the claim commits and before the result commits leaves
execution_status as executing. That claim is authorization to try the
simulator once, but the simulator is not called until the post-claim recheck
passes. The read transaction opened by that recheck is closed before the
simulator runs. A revocation, expiry, or policy change that lands after the
simulator has started cannot undo the call. This does not eliminate every
timing race.

If the owning agent calls execute again while the claim is still younger than
EXECUTION_CLAIM_TIMEOUT_SECONDS, the row stays executing and the simulator is
not called. After the timeout, that same authenticated call atomically
reconciles the row from executing to unknown, writes one recovery audit, and
does not call the simulator. The row is never returned to not_started. A
completion that commits first is not overwritten by recovery. There is no
separate recovery endpoint.

A later request for a terminal status, including unknown, returns the stored
state and does not call the simulator. This is at-most-once inside
AgentShield. It is not exactly-once delivery.

BLOCK is terminal and is marked prevented. A pending REQUIRE_APPROVAL stays
not_started. A missing request hash is readable and is not marked prevented,
but it cannot execute. An unauthorized agent receives a refusal that does not
include the stored action and does not write to it.
"""

from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import or_, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import settings
from app.database.diagnostics import category, note, sqlstate
from app.database.models import ActionRequest, Agent, AgentCredential, Approval, AuditLog, Policy
from app.schemas.actions import Decision, ExecutionRead, sanitize_execution_result
from app.security.approval_expiry import is_past_deadline
from app.security.credentials import AuthenticationNotConfigured, secret_matches
from app.security.policy_engine import evaluate
from app.security.request_hash import hashes_match, matching_request_hash
from app.security.schema_readiness import require_authorization_schema
from app.tools.registry import (
    InvalidToolArguments,
    ToolExecutionFailed,
    ToolNotRegistered,
    UncertainToolOutcome,
    invoke,
    prepare,
)

NOT_STARTED = "not_started"
EXECUTING = "executing"
SUCCEEDED = "succeeded"
FAILED = "failed"
PREVENTED = "prevented"
UNKNOWN = "unknown"


def execute_action(db: Session, action_id: UUID, agent_id: UUID, key_id: str, secret: str) -> ExecutionRead:
    """Claim and run one permitted action, or refuse it without calling a tool."""
    require_authorization_schema(db)
    action = _load_action(db, action_id)
    if action is None:
        raise _not_found()
    if action.agent_id != agent_id:
        db.rollback()
        raise _not_found()

    _require_active_credential(db, key_id, secret, agent_id)
    if not _agent_is_active(db, agent_id):
        _record_refusal(db, action, "agent_inactive")
        raise _inactive_agent()

    if action.execution_status == EXECUTING and _claim_is_stale(action):
        _reconcile_stale_claim(db, action)
    if action.execution_status != NOT_STARTED:
        _record_event(db, action, "execution_replayed", action.execution_status, "already_claimed")
        raise _replay(db, action)

    if action.decision == Decision.BLOCK.value:
        _prevent(db, action, "decision_block")
        raise _blocked()
    if action.decision == Decision.ALLOW.value:
        _prepare_allow(db, action)
    elif action.decision == Decision.REQUIRE_APPROVAL.value:
        _prepare_approval(db, action)
    else:
        _record_event(db, action, "execution_deferred", NOT_STARTED, "decision_not_executable")
        raise _not_executable_yet()

    _claim(db, action)
    _recheck_or_prevent(db, action, key_id, secret, agent_id)
    try:
        _release_before_simulator(db)
    except HTTPException:
        raise
    except SQLAlchemyError:
        _abandon_failed_transaction(db)
        raise _database_unavailable()
    return _run_simulator(db, action)


def _prepare_allow(db: Session, action: ActionRequest) -> None:
    """Refuse an ALLOW action unless its hash and current policy still agree."""
    if not action.request_hash:
        _record_refusal(db, action, "missing_request_hash")
        raise _cannot_execute("This action has no request hash and cannot be executed.")
    if not _hash_matches(action):
        _prevent(db, action, "request_hash_mismatch")
        raise _cannot_execute("The stored request hash does not match the stored action.")
    if _current_decision(db, action) != Decision.ALLOW.value:
        _prevent(db, action, "policy_not_allow")
        raise _cannot_execute("The current policy does not allow execution.")
    _prepare_tool(db, action)


def _prepare_approval(db: Session, action: ActionRequest) -> None:
    """Refuse a held action unless its approval is bound, current, and unexpired."""
    reason = _approval_execution_reason(db, action)
    if reason == "approval_pending":
        _record_event(db, action, "execution_deferred", NOT_STARTED, reason)
        raise _pending_approval()
    if reason == "missing_request_hash":
        _record_refusal(db, action, reason)
        raise _cannot_execute("This action has no request hash and cannot be executed.")
    if reason:
        _prevent(db, action, reason)
        raise _approval_blocked(reason)
    _prepare_tool(db, action)


def _prepare_tool(db: Session, action: ActionRequest) -> None:
    try:
        prepare(action.tool, action.action, action.arguments)
    except ToolNotRegistered:
        _prevent(db, action, "tool_not_registered")
        raise _cannot_execute("This tool is not registered.")
    except InvalidToolArguments:
        _prevent(db, action, "invalid_arguments")
        raise _cannot_execute("The stored arguments are not valid for this tool.")


def _approval_execution_reason(db: Session, action: ActionRequest) -> str | None:
    """Return a reason code when this held action must not run, or None when it may."""
    try:
        approval = db.scalar(select(Approval).where(Approval.action_request_id == action.id))
    except SQLAlchemyError:
        db.rollback()
        raise _database_unavailable()
    if approval is None:
        return "approval_missing"
    if approval.status == "pending":
        return "approval_pending"
    if approval.status == "rejected":
        return "approval_rejected"
    if approval.status != "approved":
        return "approval_not_approved"
    if not action.request_hash:
        return "missing_request_hash"
    if not _hash_matches(action):
        return "request_hash_mismatch"
    if not hashes_match(approval.request_hash, action.request_hash):
        return "approval_hash_mismatch"
    if is_past_deadline(approval.expires_at):
        return "approval_expired"
    current = _current_decision(db, action)
    if current == Decision.BLOCK.value:
        return "policy_blocked"
    if current not in {Decision.ALLOW.value, Decision.REQUIRE_APPROVAL.value}:
        return "policy_not_allow"
    return None


def _load_action(db: Session, action_id: UUID) -> ActionRequest | None:
    try:
        statement = select(ActionRequest).where(ActionRequest.id == action_id)
        if db.get_bind().dialect.name != "sqlite":
            statement = statement.with_for_update()
        return db.scalar(statement)
    except SQLAlchemyError:
        db.rollback()
        raise _database_unavailable()


def _credential_is_active(db: Session, key_id: str, secret: str, agent_id: UUID) -> bool:
    """True when this key still belongs to the agent and has not been revoked."""
    try:
        credential = db.scalar(select(AgentCredential).where(AgentCredential.key_id == key_id))
        stored_hash = credential.secret_hash if credential is not None else None
        if not secret_matches(secret, stored_hash) or credential is None:
            return False
        return (
            credential.agent_id == agent_id
            and credential.status == "active"
            and credential.revoked_at is None
        )
    except AuthenticationNotConfigured:
        raise _not_configured()
    except SQLAlchemyError:
        db.rollback()
        raise _database_unavailable()


def _require_active_credential(db: Session, key_id: str, secret: str, agent_id: UUID) -> None:
    if not _credential_is_active(db, key_id, secret, agent_id):
        db.rollback()
        raise _invalid_key()


def _agent_is_active(db: Session, agent_id: UUID) -> bool:
    try:
        agent = db.get(Agent, agent_id, populate_existing=True)
    except SQLAlchemyError:
        db.rollback()
        raise _database_unavailable()
    return agent is not None and agent.status == "active"


def _current_decision(db: Session, action: ActionRequest) -> str:
    try:
        policies = list(db.scalars(select(Policy).where(Policy.agent_id == action.agent_id)).all())
    except SQLAlchemyError:
        db.rollback()
        raise _database_unavailable()
    arguments = dict(action.arguments or {})
    return evaluate(str(action.agent_id), action.tool, action.action, policies, arguments).decision.value


def _hash_matches(action: ActionRequest) -> bool:
    return (
        matching_request_hash(
            action.agent_id,
            action.tool,
            action.action,
            action.resource,
            action.arguments,
            action.request_hash,
        )
        is not None
    )


def _claim(db: Session, action: ActionRequest) -> None:
    """Move not_started to executing and commit that claim before any tool call."""
    try:
        claimed = _transition(db, action.id, NOT_STARTED, EXECUTING, claimed_at=_now())
        if not claimed:
            db.rollback()
            current = _refresh_action(db, action.id)
            _record_event(db, current, "execution_replayed", current.execution_status, "already_claimed")
            raise _replay(db, current)
        _add_log(db, action, "execution_claimed", EXECUTING, "claim_committed")
        _commit(db)
        note("claim_committed", action_id=str(action.id), execution_status=EXECUTING)
    except HTTPException:
        raise
    except SQLAlchemyError as exc:
        note("claim_failed", action_id=str(action.id), error_class=type(exc).__name__, sqlstate=sqlstate(exc), category=category(exc))
        db.rollback()
        raise _database_unavailable()


def _recheck_or_prevent(db: Session, action: ActionRequest, key_id: str, secret: str, agent_id: UUID) -> None:
    """Repeat the live checks after the claim. Do not call the simulator on failure.

    A passing recheck is the moment execution is granted. The read transaction
    is closed before the caller invokes the simulator. A change that commits
    after this return can still race with the simulator, and a revocation
    cannot undo a call that has already started.
    """
    try:
        if not _credential_is_active(db, key_id, secret, agent_id):
            _prevent_claimed(db, action, "credential_inactive")
            raise _invalid_key()
        if not _agent_is_active(db, agent_id):
            _prevent_claimed(db, action, "agent_inactive")
            raise _inactive_agent()
        if action.decision == Decision.ALLOW.value:
            if _current_decision(db, action) != Decision.ALLOW.value:
                _prevent_claimed(db, action, "policy_not_allow")
                raise _cannot_execute("The current policy does not allow execution.")
        elif action.decision == Decision.REQUIRE_APPROVAL.value:
            reason = _approval_execution_reason(db, action)
            if reason:
                _prevent_claimed(db, action, reason)
                raise _approval_blocked(reason)
        else:
            _prevent_claimed(db, action, "decision_not_executable")
            raise _not_executable_yet()
        db.rollback()
    except HTTPException:
        raise
    except SQLAlchemyError:
        db.rollback()
        raise _database_unavailable()


def _release_before_simulator(db: Session) -> None:
    """Close the post-claim read transaction before any simulator call.

    A database error here keeps the committed claim in executing. The simulator
    is not called and the request is not retried.
    """
    try:
        db.rollback()
    except SQLAlchemyError:
        _abandon_failed_transaction(db)
        raise _database_unavailable()


def _abandon_failed_transaction(db: Session) -> None:
    """Roll back after a database failure. A second database failure is ignored."""
    try:
        db.rollback()
    except SQLAlchemyError:
        return


def _run_simulator(db: Session, action: ActionRequest) -> ExecutionRead:
    tool = action.tool
    action_name = action.action
    arguments = dict(action.arguments or {})
    action_id = action.id
    note("simulator_start", action_id=str(action_id), execution_status=EXECUTING)
    try:
        result = invoke(tool, action_name, arguments)
        note("simulator_done", action_id=str(action_id), simulator="completed")
    except ToolExecutionFailed:
        note("simulator_done", action_id=str(action_id), simulator="failed")
        finished = _record_outcome(
            db, _refresh_action(db, action_id), FAILED, {"outcome": "failed"}, "execution_failed", "simulator_failed"
        )
        raise _tool_failed(finished, db) from None
    except UncertainToolOutcome:
        finished = _record_outcome(
            db,
            _refresh_action(db, action_id),
            UNKNOWN,
            {"outcome": "unknown"},
            "execution_uncertain",
            "uncertain_outcome",
        )
        raise _uncertain(finished, db) from None
    except (ToolNotRegistered, InvalidToolArguments):
        _prevent_claimed(db, _refresh_action(db, action_id), "tool_not_registered")
        raise _cannot_execute("This tool is not registered.") from None
    except Exception:
        finished = _record_outcome(
            db,
            _refresh_action(db, action_id),
            UNKNOWN,
            {"outcome": "unknown"},
            "execution_uncertain",
            "uncertain_outcome",
        )
        raise _uncertain(finished, db) from None
    finished = _record_outcome(
        db, _refresh_action(db, action_id), SUCCEEDED, result, "execution_succeeded", "simulator_completed"
    )
    return _view(db, finished)


def _prevent(db: Session, action: ActionRequest, reason: str) -> None:
    try:
        changed = _transition(db, action.id, NOT_STARTED, PREVENTED, claimed_at=None)
        if not changed:
            db.rollback()
            raise _replay(db, _refresh_action(db, action.id))
        _add_log(db, action, "execution_prevented", PREVENTED, reason)
        _commit(db)
    except HTTPException:
        raise
    except SQLAlchemyError:
        db.rollback()
        raise _database_unavailable()


def _prevent_claimed(db: Session, action: ActionRequest, reason: str) -> None:
    try:
        changed = _transition(db, action.id, EXECUTING, PREVENTED, claimed_at=None, executed_at=_now())
        if changed:
            _add_log(db, action, "execution_prevented", PREVENTED, reason)
            _commit(db)
    except SQLAlchemyError:
        db.rollback()
        raise _database_unavailable()


def _record_outcome(
    db: Session,
    action: ActionRequest,
    execution_status: str,
    result: dict,
    event_type: str,
    reason: str,
) -> ActionRequest:
    try:
        changed = _transition(
            db,
            action.id,
            EXECUTING,
            execution_status,
            claimed_at=None,
            executed_at=_now(),
            result=result,
        )
        if not changed:
            db.rollback()
            raise _replay(db, _refresh_action(db, action.id))
        _add_log(db, action, event_type, execution_status, reason)
        _commit(db)
        db.refresh(action)
    except HTTPException:
        raise
    except SQLAlchemyError:
        db.rollback()
        raise _database_unavailable()
    return action


def _record_refusal(db: Session, action: ActionRequest, reason: str) -> None:
    """Audit a refusal that must leave execution_status unchanged."""
    _record_event(db, action, "execution_prevented", action.execution_status, reason)


def _record_event(db: Session, action: ActionRequest, event_type: str, execution_status: str, reason: str) -> None:
    try:
        _add_log(db, action, event_type, execution_status, reason)
        _commit(db)
    except SQLAlchemyError:
        db.rollback()
        raise _database_unavailable()


def _transition(
    db: Session,
    action_id: UUID,
    expected: str,
    new_status: str,
    claimed_at: datetime | None,
    executed_at: datetime | None = None,
    result: dict | None = None,
) -> bool:
    values: dict = {"execution_status": new_status}
    if claimed_at is not None:
        values["execution_claimed_at"] = claimed_at
    if executed_at is not None:
        values["executed_at"] = executed_at
    if result is not None:
        values["execution_result"] = result
    changed = db.execute(
        update(ActionRequest)
        .where(ActionRequest.id == action_id, ActionRequest.execution_status == expected)
        .values(**values)
        .returning(ActionRequest.id)
        .execution_options(synchronize_session=False)
    ).scalars().all()
    return len(changed) == 1


def _commit(db: Session) -> None:
    db.commit()


def _claim_is_stale(action: ActionRequest) -> bool:
    """A missing claim time is stale. A claim inside the timeout is still active."""
    claimed_at = action.execution_claimed_at
    if claimed_at is None:
        return True
    if claimed_at.tzinfo is None:
        claimed_at = claimed_at.replace(tzinfo=timezone.utc)
    deadline = claimed_at + timedelta(seconds=settings.execution_claim_timeout_seconds)
    return _now() >= deadline


def _reconcile_stale_claim(db: Session, action: ActionRequest) -> None:
    """Move one old executing row to unknown. This always raises and never calls a tool."""
    cutoff = _now() - timedelta(seconds=settings.execution_claim_timeout_seconds)
    try:
        changed = db.execute(
            update(ActionRequest)
            .where(
                ActionRequest.id == action.id,
                ActionRequest.execution_status == EXECUTING,
                or_(
                    ActionRequest.execution_claimed_at.is_(None),
                    ActionRequest.execution_claimed_at <= cutoff,
                ),
            )
            .values(
                execution_status=UNKNOWN,
                executed_at=_now(),
                execution_result={"outcome": "unknown"},
            )
            .returning(ActionRequest.id)
            .execution_options(synchronize_session=False)
        ).scalars().all()
        if len(changed) != 1:
            db.rollback()
            current = _refresh_action(db, action.id)
            _record_event(db, current, "execution_replayed", current.execution_status, "already_claimed")
            raise _replay(db, current)
        _add_log(db, action, "execution_recovered", UNKNOWN, "stale_claim")
        _commit(db)
        db.refresh(action)
    except HTTPException:
        raise
    except SQLAlchemyError:
        db.rollback()
        raise _database_unavailable()
    body = _view(db, action).model_dump(mode="json")
    body["message"] = "The execution claim expired with an uncertain outcome and will not be retried."
    raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=body)


def _refresh_action(db: Session, action_id: UUID) -> ActionRequest:
    current = db.get(ActionRequest, action_id)
    if current is None:
        raise _not_found()
    return current


def _add_log(db: Session, action: ActionRequest, event_type: str, execution_status: str, reason: str) -> None:
    names = sorted(str(key) for key in (action.arguments or {}))
    db.add(
        AuditLog(
            agent_id=action.agent_id,
            action_request_id=action.id,
            event_type=event_type,
            decision=action.decision,
            detail={
                "tool": action.tool,
                "action": action.action,
                "resource_present": action.resource is not None,
                "execution_status": execution_status,
                "reason": reason,
                "argument_names": names,
            },
        )
    )


def _view(db: Session, action: ActionRequest) -> ExecutionRead:
    approval = db.scalar(select(Approval.status).where(Approval.action_request_id == action.id))
    decision = Decision(action.decision) if action.decision in {item.value for item in Decision} else None
    return ExecutionRead(
        action_request_id=action.id,
        decision=decision,
        approval_status=approval,
        action_status=action.status,
        execution_status=action.execution_status,
        tool=action.tool,
        action=action.action,
        simulated=True,
        result=sanitize_execution_result(action.tool, action.action, action.execution_status, action.execution_result),
    )


def _replay(db: Session, action: ActionRequest) -> HTTPException:
    body = _view(db, action).model_dump(mode="json")
    body["message"] = "This action cannot be executed again."
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=body)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _not_found() -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Action not found.")


def _inactive_agent() -> HTTPException:
    return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This agent is inactive.")


def _blocked() -> HTTPException:
    return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="A blocked action cannot be executed.")


def _pending_approval() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail="This action is waiting for approval.",
    )


def _not_executable_yet() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail="This action cannot be executed.",
    )


def _approval_blocked(reason: str) -> HTTPException:
    messages = {
        "approval_missing": "This action has no approval and cannot be executed.",
        "approval_rejected": "A rejected action cannot be executed.",
        "approval_not_approved": "This action is not approved for execution.",
        "approval_hash_mismatch": "The approval is not bound to this action.",
        "approval_expired": "This approval has expired and cannot be executed.",
        "request_hash_mismatch": "The stored request hash does not match the stored action.",
        "policy_blocked": "The current policy blocks execution.",
        "policy_not_allow": "The current policy does not allow execution.",
        "approval_pending": "This action is waiting for approval.",
    }
    return HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail=messages.get(reason, "This action cannot be executed."),
    )


def _cannot_execute(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail)


def _invalid_key() -> HTTPException:
    return HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid API key.")


def _tool_failed(action: ActionRequest, db: Session) -> HTTPException:
    body = _view(db, action).model_dump(mode="json")
    body["message"] = "The simulated tool reported a failure."
    return HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=body)


def _uncertain(action: ActionRequest, db: Session) -> HTTPException:
    body = _view(db, action).model_dump(mode="json")
    body["message"] = "The execution outcome is uncertain and will not be retried."
    return HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=body)


def _not_configured() -> HTTPException:
    return HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Authentication is not configured.")


def _database_unavailable() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="The database could not complete the request.",
    )
