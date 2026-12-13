import sqlite3
from datetime import datetime, timedelta
from typing import get_args

from app.modules.queues.models import Category, CategoryInsight, PatternHour
from app.modules.queues.service import PATTERN_DAYS
from app.services.errors import stamp

MIN_REPORTS = 3  # an hour with fewer reports is never named the busiest or the quietest


def insights(conn: sqlite3.Connection, now: datetime) -> list[CategoryInsight]:
    """For each category, the average level of each Istanbul hour over the last 28 days."""
    found = conn.execute(
        "SELECT l.category AS category, CAST(strftime('%H', r.created_at, '+3 hours') AS INTEGER) "
        "AS hour, AVG(r.level) AS average, COUNT(*) AS n FROM reports r "
        "JOIN locations l ON l.id = r.location_id WHERE r.created_at >= ? "
        "GROUP BY l.category, hour",
        (stamp(now - timedelta(days=PATTERN_DAYS)),),
    ).fetchall()
    kept = {(row["category"], row["hour"]): (round(row["average"], 2), row["n"]) for row in found}
    result: list[CategoryInsight] = []
    categories: tuple[Category, ...] = get_args(Category)
    for category in categories:
        hours = [
            PatternHour(hour=hour, average=kept.get((category, hour), (None, 0))[0],
                        report_count=kept.get((category, hour), (None, 0))[1])
            for hour in range(24)
        ]
        known = [h for h in hours if h.average is not None and h.report_count >= MIN_REPORTS]
        busiest = max(known, key=lambda h: (h.average or 0, -h.hour), default=None)
        quietest = min(known, key=lambda h: (h.average or 0, h.hour), default=None)
        result.append(
            CategoryInsight(
                category=category, hours=hours,
                busiest_hour=busiest.hour if busiest else None,
                quietest_hour=quietest.hour if quietest else None,
            )
        )
    return result
