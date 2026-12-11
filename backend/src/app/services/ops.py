"""What the log tool's alerts leave in the app, and what the watch reads back.

An alert is a count per name with the first and last time, the heartbeat time, and the free disk.
The time of an alert is always the backend's own: a body can carry no time. No token is read from
a log or written to one, and a token is compared in constant time.
"""
import hmac
import json
import os
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

from app.core.settings import Settings
from app.models.ops import AlertRow, ErrorRow, Feedback
from app.services import errors

# The names in deploy/observe/alerts.yaml, and the name for anything else. A test keeps them equal.
OBSERVE_ALERTS: frozenset[str] = frozenset(
    {"heartbeat", "no-data", "slow-request", "model-errors", "unknown-alert"}
)
UNKNOWN = "unknown-alert"
MAX_BODY = 1024
ERRORS_LIMIT = 200
# The header the frontend proxy adds to what it forwards (`make proxy-check` finds out which).
FORWARD_HEADER = "x-forwarded-host"
# The folder of the database holds this file, written by the deploy host's backup.
BACKUPS_FILE = "backups.json"


def now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def token_matches(authorization: str | None, expected: str) -> bool:
    """True only for `Bearer <expected>`, compared in constant time. An empty setting matches
    nothing, whatever is sent."""
    if not expected or not authorization:
        return False
    scheme, _, given = authorization.partition(" ")
    if scheme.lower() != "bearer":
        return False
    return hmac.compare_digest(given.strip().encode(), expected.encode())


def alert_name(body: bytes) -> str | None:
    """The name of a body that is exactly `{"alert": <known name>}`, else None."""
    try:
        found: object = json.loads(body)
    except ValueError:
        return None
    if not isinstance(found, dict):
        return None
    fields = cast(dict[str, object], found)
    if set(fields) != {"alert"}:
        return None
    name = fields["alert"]
    if isinstance(name, str) and name in OBSERVE_ALERTS and name != UNKNOWN:
        return name
    return None


def record(conn: sqlite3.Connection, name: str) -> None:
    """Count one call of this alert, with the backend's time."""
    at = now()
    conn.execute(
        "INSERT INTO observe_alerts (name, count, first_at, last_at) VALUES (?, 1, ?, ?) "
        "ON CONFLICT (name) DO UPDATE SET count = count + 1, last_at = excluded.last_at",
        (name, at, at),
    )


def alerts(conn: sqlite3.Connection) -> list[AlertRow]:
    found = conn.execute(
        "SELECT name, count, first_at, last_at FROM observe_alerts ORDER BY name"
    ).fetchall()
    return [AlertRow(name=str(r["name"]), count=int(r["count"]), first_at=str(r["first_at"]),
                     last_at=str(r["last_at"])) for r in found]


def heartbeat_at(rows: list[AlertRow]) -> str | None:
    return next((row.last_at for row in rows if row.name == "heartbeat"), None)


def disk_free_bytes(database_path: str) -> int | None:
    """Free bytes for the user, on the disk of the database file; None when it cannot be read."""
    try:
        stat = os.statvfs(Path(database_path).parent)
        return int(stat.f_bavail * stat.f_frsize)
    except (OSError, ValueError):
        return None


def backup_time(database_path: str, field: str) -> str | None:
    """`field` of `backups.json` beside the database file. Missing, unreadable, or not a
    string: None."""
    try:
        text = (Path(database_path).parent / BACKUPS_FILE).read_text("utf-8")
        found: object = json.loads(text)
    except (OSError, ValueError):
        return None
    if not isinstance(found, dict):
        return None
    value: object = cast(dict[str, object], found).get(field)
    return value if isinstance(value, str) else None


def feedback(conn: sqlite3.Connection, settings: Settings) -> Feedback:
    rows = alerts(conn)
    seen = errors.rows_since(conn, datetime.min.replace(tzinfo=UTC))[:ERRORS_LIMIT]
    return Feedback(
        release=settings.release or "dev",
        last_backup_at=backup_time(settings.database_path, "last_backup_at"),
        last_offsite_at=backup_time(settings.database_path, "last_offsite_at"),
        alerts=rows,
        observe_heartbeat_at=heartbeat_at(rows),
        disk_free_bytes=disk_free_bytes(settings.database_path),
        errors=[ErrorRow(key=e.key, count=e.count, first_at=e.first_at, last_at=e.last_at,
                         release=e.release) for e in seen],
    )
