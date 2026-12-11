import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from fractions import Fraction

from app.modules.queues.models import (
    Category,
    LocationStatus,
    Pattern,
    PatternHour,
    Trend,
)
from app.services.errors import stamp

WINDOW = timedelta(minutes=30)
RECENT = timedelta(minutes=10)  # the part of the window that is "now" for the trend
PATTERN_DAYS = 28
ISTANBUL = timezone(timedelta(hours=3))  # Turkey has had no clock change since 2016
HALF = Fraction(1, 2)


def half_up(total: int, count: int) -> int:
    """The average `total / count`, rounded half up (2.5 gives 3), in whole numbers only."""
    return (2 * total + count) // (2 * count)


@dataclass(frozen=True)
class Row:
    status: LocationStatus
    total: int  # the sum of the recent levels


def trend_of(count: int, total: int, new_count: int, new_total: int) -> Trend | None:
    """The average of the last 10 minutes against the 20 before it; None without both parts."""
    old_count = count - new_count
    if new_count == 0 or old_count == 0:
        return None
    change = Fraction(new_total, new_count) - Fraction(total - new_total, old_count)
    if change >= HALF:
        return "busier"
    return "quieter" if change <= -HALF else "steady"


def rows(
    conn: sqlite3.Connection,
    now: datetime,
    where: str = "",
    params: tuple[str | int, ...] = (),
) -> list[Row]:
    """Every location, in seed order, with its reports from the last 30 minutes."""
    found = conn.execute(
        "SELECT l.id, l.name, l.category, l.kind, l.building, l.note, l.info_url, "
        "COUNT(r.id) AS n, COALESCE(SUM(r.level), 0) AS total, MAX(r.created_at) AS last_at, "
        "COALESCE(SUM(r.created_at >= ?), 0) AS n_new, "
        "COALESCE(SUM(CASE WHEN r.created_at >= ? THEN r.level END), 0) AS t_new "
        "FROM locations l LEFT JOIN reports r ON r.location_id = l.id AND r.created_at >= ? "
        f"{where} GROUP BY l.id ORDER BY l.id",
        (stamp(now - RECENT), stamp(now - RECENT), stamp(now - WINDOW), *params),
    ).fetchall()
    return [
        Row(
            LocationStatus(
                id=row["id"], name=row["name"], category=row["category"], kind=row["kind"],
                building=row["building"], note=row["note"], info_url=row["info_url"],
                level=half_up(row["total"], row["n"]) if row["n"] else None,
                trend=trend_of(row["n"], row["total"], row["n_new"], row["t_new"]),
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


def insert_report(conn: sqlite3.Connection, location_id: int, level: int, now: datetime) -> None:
    conn.execute(
        "INSERT INTO reports (location_id, level, created_at) VALUES (?, ?, ?)",
        (location_id, level, stamp(now)),
    )


def add_report(
    conn: sqlite3.Connection, location_id: int, level: int, now: datetime
) -> LocationStatus | None:
    """Store one report and give the location's new status; None when the location is unknown."""
    if conn.execute("SELECT 1 FROM locations WHERE id = ?", (location_id,)).fetchone() is None:
        return None
    insert_report(conn, location_id, level, now)
    return rows(conn, now, "WHERE l.id = ?", (location_id,))[0].status


def pattern(conn: sqlite3.Connection, location_id: int, now: datetime) -> Pattern | None:
    """The average level of each Istanbul hour over the last 28 days; None for an unknown place."""
    if conn.execute("SELECT 1 FROM locations WHERE id = ?", (location_id,)).fetchone() is None:
        return None
    found = conn.execute(
        "SELECT CAST(strftime('%H', created_at, '+3 hours') AS INTEGER) AS hour, "
        "AVG(level) AS average, COUNT(*) AS n FROM reports "
        "WHERE location_id = ? AND created_at >= ? GROUP BY hour",
        (location_id, stamp(now - timedelta(days=PATTERN_DAYS))),
    ).fetchall()
    by_hour = {row["hour"]: (round(row["average"], 2), row["n"]) for row in found}
    hours = [
        PatternHour(hour=hour, average=by_hour.get(hour, (None, 0))[0],
                    report_count=by_hour.get(hour, (None, 0))[1])
        for hour in range(24)
    ]
    return Pattern(location_id=location_id, now_hour=now.astimezone(ISTANBUL).hour, hours=hours)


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
