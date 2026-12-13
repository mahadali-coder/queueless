"""Points, levels, streaks, badges and the leaderboard, and the one way a signed-in user reports."""
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from math import ceil
from typing import Literal

from app.modules.queues.accounts import User
from app.modules.queues.models import (
    Badge,
    BadgeId,
    Earned,
    HistoryItem,
    LeaderboardEntry,
    LevelName,
    Profile,
    Reason,
    ReportResult,
)
from app.modules.queues.service import ISTANBUL, WINDOW, insert_report, rows
from app.services.errors import stamp

POINTS_REPORT, POINTS_SCOUT, POINTS_FIRST_OF_DAY = 10, 5, 5
DAILY_GOAL_PLACES, POINTS_DAILY_GOAL = 3, 10  # 3 different places in a day
HISTORY_LENGTH = 10
TRUSTED_WEIGHT = 2  # a report from a Queue Hero or a Legend counts double (it names no one)
TRUSTED_AGE = timedelta(days=7)  # ... but only from an account that is not brand new
COOLDOWN = timedelta(minutes=5)  # one user, one place
HOUR = timedelta(hours=1)
HOURLY_CAP = 12  # reports of one user, over all places, in an hour
TOP = 10
LEVELS: tuple[tuple[LevelName, int], ...] = (
    ("newcomer", 0), ("helper", 50), ("regular", 150), ("hero", 400), ("legend", 1000),
)
BADGES: tuple[BadgeId, ...] = (
    "first_report", "scout", "early_bird", "lunch_rush", "explorer", "streak_3", "streak_7",
    "reports_50",
)
CATEGORY_COUNT = 6


@dataclass(frozen=True)
class Limited:
    seconds: int  # until the user may report this place again


def level_for(points: int) -> tuple[LevelName, LevelName | None, int | None]:
    """The level of a total, the next level and the points still needed for it."""
    index = max(i for i, (_, floor) in enumerate(LEVELS) if points >= floor)
    if index + 1 == len(LEVELS):
        return LEVELS[index][0], None, None
    following = LEVELS[index + 1]
    return LEVELS[index][0], following[0], following[1] - points


def streak_of(days: list[date], today: date) -> int:
    """The days in a row with a report, ending today or yesterday; 0 when the last was earlier."""
    have = set(days)
    day = today if today in have else today - timedelta(days=1)
    count = 0
    while day in have:
        count += 1
        day -= timedelta(days=1)
    return count


def longest_streak(days: list[date]) -> int:
    best = run = 0
    previous: date | None = None
    for day in sorted(set(days)):
        run = run + 1 if previous is not None and day - previous == timedelta(days=1) else 1
        best = max(best, run)
        previous = day
    return best


def profile(conn: sqlite3.Connection, user: User, now: datetime) -> Profile:
    found = conn.execute(
        "SELECT location_id, category, points, scout, created_at FROM contributions "
        "WHERE user_id = ?",
        (user.id,),
    ).fetchall()
    local = [(row, datetime.fromisoformat(row["created_at"]).astimezone(ISTANBUL)) for row in found]
    points = sum(int(row["points"]) for row, _ in local)
    days = [when.date() for _, when in local]
    today = now.astimezone(ISTANBUL).date()
    streak = streak_of(days, today)
    today_places = len({row["location_id"] for row, when in local if when.date() == today})
    longest = longest_streak(days)
    earned: dict[BadgeId, bool] = {
        "first_report": len(local) >= 1,
        "scout": sum(int(row["scout"]) for row, _ in local) >= 5,
        "early_bird": any(when.hour < 9 for _, when in local),
        "lunch_rush": any(
            row["category"] == "dining" and when.weekday() < 5 and when.hour == 12
            for row, when in local
        ),
        "explorer": len({row["category"] for row, _ in local}) == CATEGORY_COUNT,
        "streak_3": longest >= 3,
        "streak_7": longest >= 7,
        "reports_50": len(local) >= 50,
    }
    level, next_level, to_next = level_for(points)
    return Profile(
        username=user.username, points=points, level=level, next_level=next_level,
        points_to_next=to_next, streak=streak, reports=len(local),
        badges=[Badge(id=badge, earned=earned[badge]) for badge in BADGES],
        today_places=today_places, daily_goal=DAILY_GOAL_PLACES,
    )


def record_report(
    conn: sqlite3.Connection, user: User, location_id: int, level: int, now: datetime,
    wait_minutes: int | None = None,
) -> ReportResult | Limited | None:
    """Store a report and the user's contribution together. None for an unknown place; Limited when
    the user reported this place less than 5 minutes ago (nothing is stored then)."""
    conn.execute("BEGIN IMMEDIATE")  # the write lock now, so two reports at once take turns
    try:
        place = conn.execute(
            "SELECT category FROM locations WHERE id = ?", (location_id,)
        ).fetchone()
        if place is None:
            conn.execute("ROLLBACK")
            return None
        last = conn.execute(
            "SELECT MAX(created_at) FROM contributions WHERE user_id = ? AND location_id = ?",
            (user.id, location_id),
        ).fetchone()[0]
        if last is not None:
            wait = datetime.fromisoformat(last) + COOLDOWN - now
            if wait > timedelta(0):
                conn.execute("ROLLBACK")
                return Limited(ceil(wait.total_seconds()))
        lately = conn.execute(
            "SELECT created_at FROM contributions WHERE user_id = ? AND created_at > ? "
            "ORDER BY created_at",
            (user.id, stamp(now - HOUR)),
        ).fetchall()
        if len(lately) >= HOURLY_CAP:
            frees = datetime.fromisoformat(lately[-HOURLY_CAP]["created_at"]) + HOUR - now
            conn.execute("ROLLBACK")
            return Limited(ceil(frees.total_seconds()))
        reasons: list[Reason] = ["report"]
        scout = conn.execute(
            "SELECT COUNT(*) FROM reports WHERE location_id = ? AND created_at >= ?",
            (location_id, stamp(now - WINDOW)),
        ).fetchone()[0] == 0
        if scout:
            reasons.append("scout")
        today = now.astimezone(ISTANBUL).date().isoformat()
        places_today = {
            int(row[0])
            for row in conn.execute(
                "SELECT DISTINCT location_id FROM contributions "
                "WHERE user_id = ? AND date(created_at, '+3 hours') = ?",
                (user.id, today),
            )
        }
        if not places_today:
            reasons.append("first_of_day")
        if location_id not in places_today and len(places_today) + 1 == DAILY_GOAL_PLACES:
            reasons.append("daily_goal")
        points = POINTS_REPORT + (POINTS_SCOUT if scout else 0)
        points += POINTS_FIRST_OF_DAY if "first_of_day" in reasons else 0
        points += POINTS_DAILY_GOAL if "daily_goal" in reasons else 0
        total = conn.execute(
            "SELECT COALESCE(SUM(points), 0) FROM contributions WHERE user_id = ?", (user.id,)
        ).fetchone()[0]
        joined = conn.execute("SELECT created_at FROM users WHERE id = ?", (user.id,)).fetchone()
        old_enough = joined is not None and now - datetime.fromisoformat(joined[0]) >= TRUSTED_AGE
        trusted = old_enough and level_for(int(total))[0] in ("hero", "legend")
        weight = TRUSTED_WEIGHT if trusted else 1
        insert_report(conn, location_id, level, now, weight, wait_minutes)
        insert_contribution(conn, user.id, location_id, str(place["category"]), points, scout, now)
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    status = rows(conn, now, "WHERE l.id = ?", (location_id,))[0].status
    return ReportResult(
        location=status, earned=Earned(points=points, reasons=reasons),
        profile=profile(conn, user, now),
    )


def insert_contribution(
    conn: sqlite3.Connection, user_id: int, location_id: int, category: str, points: int,
    scout: bool, now: datetime,
) -> None:
    conn.execute(
        "INSERT INTO contributions (user_id, location_id, category, points, scout, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (user_id, location_id, category, points, int(scout), stamp(now)),
    )


def leaderboard(
    conn: sqlite3.Connection, period: Literal["week", "all"], now: datetime
) -> list[LeaderboardEntry]:
    """The best 10 by points, this Istanbul week (from Monday 00:00) or all time."""
    local = now.astimezone(ISTANBUL)
    monday = (local - timedelta(days=local.weekday())).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    since = stamp(monday) if period == "week" else "0"
    best = conn.execute(
        "SELECT u.id AS id, u.username AS username, SUM(c.points) AS points "
        "FROM contributions c JOIN users u ON u.id = c.user_id WHERE c.created_at >= ? "
        "GROUP BY u.id HAVING SUM(c.points) > 0 "
        "ORDER BY points DESC, u.username COLLATE NOCASE LIMIT ?",
        (since, TOP),
    ).fetchall()
    entries: list[LeaderboardEntry] = []
    for rank, row in enumerate(best, start=1):
        total = conn.execute(
            "SELECT SUM(points) FROM contributions WHERE user_id = ?", (row["id"],)
        ).fetchone()[0]
        entries.append(
            LeaderboardEntry(
                rank=rank, username=row["username"], level=level_for(int(total))[0],
                points=int(row["points"]),
            )
        )
    return entries


def history(conn: sqlite3.Connection, user: User) -> list[HistoryItem]:
    """The user's last 10 contributions, newest first: the place, the points and the time."""
    found = conn.execute(
        "SELECT c.location_id AS location_id, l.name AS name, c.category AS category, "
        "c.points AS points, c.created_at AS created_at FROM contributions c "
        "JOIN locations l ON l.id = c.location_id WHERE c.user_id = ? "
        "ORDER BY c.created_at DESC, c.id DESC LIMIT ?",
        (user.id, HISTORY_LENGTH),
    ).fetchall()
    return [
        HistoryItem(
            location_id=row["location_id"], name=row["name"], category=row["category"],
            points=row["points"], created_at=row["created_at"],
        )
        for row in found
    ]
