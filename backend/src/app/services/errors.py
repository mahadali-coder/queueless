"""Unhandled errors, counted by key. The key holds the error type, the method and the route
template: never the message, a path value, the query or the body (docs/guides/data-rules.md)."""
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime

KEY_MAX = 200


@dataclass(frozen=True)
class ErrorRow:
    key: str
    count: int
    first_at: str
    last_at: str
    release: str


def error_key(exc: BaseException, method: str, route: str | None) -> str:
    """`error:<ErrorType>:<METHOD> <route template or "unmatched">`, at most 200 characters."""
    return f"error:{type(exc).__name__}:{method.upper()} {route or 'unmatched'}"[:KEY_MAX]


def stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="seconds")


def record(conn: sqlite3.Connection, key: str, release: str, now: datetime) -> None:
    """Count one error: a new row, or one more on the row of this key."""
    at = stamp(now)
    conn.execute(
        "INSERT INTO app_errors (key, count, first_at, last_at, release) VALUES (?, 1, ?, ?, ?) "
        "ON CONFLICT (key) DO UPDATE SET count = count + 1, last_at = excluded.last_at, "
        "release = excluded.release",
        (key, at, at, release),
    )


def rows_since(conn: sqlite3.Connection, since: datetime) -> list[ErrorRow]:
    """The keys whose last error is at or after `since`, newest first."""
    found = conn.execute(
        "SELECT key, count, first_at, last_at, release FROM app_errors "
        "WHERE last_at >= ? ORDER BY last_at DESC, key",
        (stamp(since),),
    ).fetchall()
    return [ErrorRow(*row) for row in found]
