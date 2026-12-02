"""Shared query bounds for list routes. The JSON body stays a list.

offset cannot pass 10,000, which keeps a large OFFSET from scanning the whole table.
X-Next-Cursor continues from the last returned row, so older rows stay reachable
without raising that offset cap.
"""

import base64
import json
from datetime import datetime
from uuid import UUID

from fastapi import HTTPException, Query, Response, status
from sqlalchemy import and_, or_

DEFAULT_PAGE = 50
MAX_PAGE = 100
MAX_OFFSET = 10000


class Page(tuple):
    """limit, offset, and an optional decoded cursor."""

    limit: int
    offset: int
    cursor: tuple[str, ...] | None

    def __new__(cls, limit: int, offset: int, cursor: tuple[str, ...] | None) -> "Page":
        item = tuple.__new__(cls, (limit, offset, cursor))
        item.limit = limit
        item.offset = offset
        item.cursor = cursor
        return item


def page_window(
    limit: int = Query(default=DEFAULT_PAGE, ge=1, le=MAX_PAGE),
    offset: int = Query(default=0, ge=0, le=MAX_OFFSET),
    cursor: str | None = Query(default=None, max_length=512),
) -> Page:
    """Return the requested page. Callers apply it after the ownership filter."""
    if cursor and offset:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Use the page cursor without an offset.",
        )
    return Page(limit, offset, _decode_cursor(cursor) if cursor else None)


def read_cursor(cursor: str | None) -> tuple[str, ...] | None:
    """Decode a cursor query value. An empty value means the first page."""
    if not cursor:
        return None
    return _decode_cursor(cursor)


def descending_before(time_column, id_column, page: Page):
    """Match rows older than a created_at/id cursor. Offset is not a cursor."""
    if page.cursor is None:
        return None
    stamp, row_id = _time_and_id(page.cursor)
    return or_(time_column < stamp, and_(time_column == stamp, id_column < row_id))


def policy_after(priority_column, time_column, id_column, page: Page):
    """Match policy rows after a priority/created_at/id cursor."""
    if page.cursor is None:
        return None
    if len(page.cursor) != 3 or not page.cursor[0].isdigit():
        raise _bad_cursor()
    stamp, row_id = _time_and_id(page.cursor[1:])
    priority = int(page.cursor[0])
    return or_(
        priority_column > priority,
        and_(priority_column == priority, time_column > stamp),
        and_(priority_column == priority, time_column == stamp, id_column > row_id),
    )


def apply_window(statement, page: Page, predicate):
    """Add the cursor or the bounded offset, then the limit."""
    if predicate is not None:
        statement = statement.where(predicate)
    else:
        statement = statement.offset(page.offset)
    return statement.limit(page.limit)


def encode_time_id(stamp: datetime, row_id: UUID) -> str:
    return _encode((stamp.isoformat(), str(row_id)))


def encode_policy(priority: int, stamp: datetime, row_id: UUID) -> str:
    return _encode((str(priority), stamp.isoformat(), str(row_id)))


def mark_page(response: Response, *, total: int, limit: int, offset: int, next_cursor: str | None = None) -> None:
    """Tell the caller how to request the next page. The body is unchanged."""
    response.headers["X-Total-Count"] = str(total)
    response.headers["X-Limit"] = str(limit)
    response.headers["X-Offset"] = str(offset)
    response.headers["Cache-Control"] = "no-store"
    if next_cursor:
        response.headers["X-Next-Cursor"] = next_cursor


def _encode(parts: tuple[str, ...]) -> str:
    raw = json.dumps(list(parts), separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _decode_cursor(value: str) -> tuple[str, ...]:
    padded = value + ("=" * (-len(value) % 4))
    try:
        parsed = json.loads(base64.urlsafe_b64decode(padded.encode()).decode())
    except (ValueError, UnicodeError):
        raise _bad_cursor()
    if not isinstance(parsed, list) or not parsed or len(parsed) > 3:
        raise _bad_cursor()
    if not all(isinstance(item, str) and 0 < len(item) <= 80 for item in parsed):
        raise _bad_cursor()
    return tuple(parsed)


def _time_and_id(parts: tuple[str, ...]) -> tuple[datetime, UUID]:
    if len(parts) != 2:
        raise _bad_cursor()
    try:
        return datetime.fromisoformat(parts[0]), UUID(parts[1])
    except ValueError:
        raise _bad_cursor()


def _bad_cursor() -> HTTPException:
    return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="The page cursor is invalid.")
