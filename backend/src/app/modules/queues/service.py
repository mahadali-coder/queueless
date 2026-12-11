import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta
from fractions import Fraction

from app.modules.queues.models import Category, LocationStatus
from app.services.errors import stamp

WINDOW = timedelta(minutes=30)


def half_up(total: int, count: int) -> int:
    """The average `total / count`, rounded half up (2.5 gives 3), in whole numbers only."""
    return (2 * total + count) // (2 * count)


@dataclass(frozen=True)
class Row:
    status: LocationStatus
    total: int  # the sum of the recent levels


def rows(
    conn: sqlite3.Connection,
    now: datetime,
    where: str = "",
    params: tuple[str | int, ...] = (),
) -> list[Row]:
    """Every location, in seed order, with its reports from the last 30 minutes."""
    found = conn.execute(
        "SELECT l.id, l.name, l.category, l.kind, l.building, l.note, l.info_url, "
        "COUNT(r.id) AS n, COALESCE(SUM(r.level), 0) AS total, MAX(r.created_at) AS last_at "
        "FROM locations l LEFT JOIN reports r ON r.location_id = l.id AND r.created_at >= ? "
        f"{where} GROUP BY l.id ORDER BY l.id",
        (stamp(now - WINDOW), *params),
    ).fetchall()
    return [
        Row(
            LocationStatus(
                id=row["id"], name=row["name"], category=row["category"], kind=row["kind"],
                building=row["building"], note=row["note"], info_url=row["info_url"],
                level=half_up(row["total"], row["n"]) if row["n"] else None,
                report_count=row["n"], last_report_at=row["last_at"],
            ),
            row["total"],
        )
        for row in found
    ]


def list_locations(
    conn: sqlite3.Connection, now: datetime, category: Category | None = None
) -> list[LocationStatus]:
    return [row.status for row in list_rows(conn, now, category)]


def add_report(
    conn: sqlite3.Connection, location_id: int, level: int, now: datetime
) -> LocationStatus | None:
    """Store one report and give the location's new status; None when the location is unknown."""
    if conn.execute("SELECT 1 FROM locations WHERE id = ?", (location_id,)).fetchone() is None:
        return None
    conn.execute(
        "INSERT INTO reports (location_id, level, created_at) VALUES (?, ?, ?)",
        (location_id, level, stamp(now)),
    )
    return rows(conn, now, "WHERE l.id = ?", (location_id,))[0].status


def least_busy(
    conn: sqlite3.Connection, now: datetime, category: Category | None = None
) -> LocationStatus | None:
    """The location with the lowest recent average (not rounded); only those with recent reports.
    A tie goes to the one with more recent reports, then to the lower id."""
    recent = [row for row in list_rows(conn, now, category) if row.status.report_count > 0]
    if not recent:
        return None
    best = min(
        recent,
        key=lambda row: (
            Fraction(row.total, row.status.report_count),
            -row.status.report_count,
            row.status.id,
        ),
    )
    return best.status


def list_rows(conn: sqlite3.Connection, now: datetime, category: Category | None) -> list[Row]:
    if category is None:
        return rows(conn, now)
    return rows(conn, now, "WHERE l.category = ?", (category,))
