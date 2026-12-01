"""Approval deadlines.

A pending approval and an approved execution use the same configured duration,
but they start at different times and are not renewed.

The pending deadline is the approval's creation time plus APPROVAL_TTL_HOURS.
After that instant the human can no longer approve it. The approval row stays
pending, and the original policy decision is left unchanged.

The execution deadline is assigned by the server when the human approves. It is
the decision time plus APPROVAL_TTL_HOURS and is stored in approvals.expires_at.
After that instant the approved action can no longer run. The stored human
decision stays approved.
"""

from datetime import datetime, timedelta, timezone

from app.config import settings


def as_utc(value: datetime) -> datetime:
    """Return a timezone-aware UTC datetime. Naive values are treated as UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def pending_deadline(created_at: datetime) -> datetime:
    """Return the last instant at which a pending approval can still be approved."""
    return as_utc(created_at) + timedelta(hours=settings.approval_ttl_hours)


def execution_deadline(decided_at: datetime) -> datetime:
    """Return the server-assigned expiry for an approval that is being granted now."""
    return as_utc(decided_at) + timedelta(hours=settings.approval_ttl_hours)


def is_past_deadline(deadline: datetime | None, now: datetime | None = None) -> bool:
    """True when the deadline is missing or the current instant is at or after it."""
    if deadline is None:
        return True
    current = as_utc(now or datetime.now(timezone.utc))
    return current >= as_utc(deadline)


def pending_has_expired(created_at: datetime, now: datetime | None = None) -> bool:
    """True when the pending decision window is closed."""
    return is_past_deadline(pending_deadline(created_at), now)
