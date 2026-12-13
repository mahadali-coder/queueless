"""Simulated reports for a demo: python -m app.modules.queues.demo [--seed N] [--live]

It runs only when someone runs it. The shapes of the days are made up (only the dining hall's rush
from 12:00 to 13:00 comes from the students); deleting data/app.db removes everything it wrote.
"""
import argparse
import sqlite3
import time
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from math import exp
from random import Random

from app.core.db import connect
from app.modules.queues.game import insert_contribution
from app.modules.queues.service import ISTANBUL, add_report, insert_report

LIVE_SECONDS = 5
# Simulated nicknames for the leaderboard. Their password hash is not one of ours, so nobody can
# sign in as them.
NICKNAMES = (
    "ayse_k", "can-ozu", "zeynep_t", "deniz34", "elif_m", "baris_ozu", "selin_a", "kerem_s",
)


def bump(hour: float, centre: float, width: float, height: float) -> float:
    return height * exp(-(((hour - centre) / width) ** 2))


def mean_level(category: str, hour: float, weekday: bool) -> float:
    """How busy a kind of place usually is at an Istanbul hour, from 1 to 4 (made up)."""
    calm = 1.0 if weekday else 0.5
    if category == "dining":
        return 1.3 + bump(hour, 12.5, 0.8, 2.4 * calm) + bump(hour, 18.7, 0.9, 1.2)
    if category == "markets":
        return 1.3 + bump(hour, 17.5, 2.0, 1.5)
    if category == "study":
        return 1.5 + bump(hour, 15, 3.5, 1.8 * calm) + bump(hour, 21, 1.5, 0.7)
    if category == "sports":
        return 1.4 + bump(hour, 18.5, 1.8, 2.0) + bump(hour, 8, 1.0, 0.8)
    if category == "services":
        return 1.3 + bump(hour, 11.5, 2.0, 1.7 * calm)
    return 1.3 + bump(hour, 8.5, 0.8, 1.9 * calm) + bump(hour, 17.5, 1.0, 1.9 * calm)  # shuttle


def level_at(category: str, moment: datetime, rng: Random, shift: float = 0.0) -> int:
    local = moment.astimezone(ISTANBUL)
    mean = mean_level(category, local.hour + local.minute / 60, local.weekday() < 5)
    return max(1, min(4, round(mean + shift + rng.gauss(0, 0.6))))


def places(conn: sqlite3.Connection) -> list[tuple[int, str]]:
    found = conn.execute("SELECT id, category FROM locations ORDER BY id").fetchall()
    return [(int(row["id"]), str(row["category"])) for row in found]


def simulate(conn: sqlite3.Connection, now: datetime, seed: int, days: int = 7) -> int:
    """A week of reports (up to two for each place in each half hour from 07:00 to 23:00), then
    four for each place in the last 25 minutes, drifting up or down so the trends show."""
    rng = Random(seed)
    written = 0
    conn.execute("BEGIN")
    try:
        for location_id, category in places(conn):
            moment = now - timedelta(days=days)
            while moment < now - timedelta(minutes=30):
                if 7 <= moment.astimezone(ISTANBUL).hour < 23:
                    for _ in range(rng.choice((0, 1, 1, 2))):
                        when = moment + timedelta(minutes=rng.uniform(0, 30))
                        insert_report(conn, location_id, level_at(category, when, rng), when)
                        written += 1
                moment += timedelta(minutes=30)
            drift = rng.choice((-0.8, 0.0, 0.8))
            for step, minutes_ago in enumerate((25, 18, 11, 4)):
                shift = drift * (step - 1.5) / 1.5
                when = now - timedelta(minutes=minutes_ago)
                insert_report(conn, location_id, level_at(category, when, rng, shift), when)
                written += 1
        simulate_users(conn, now, rng, days)
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    return written


def simulate_users(conn: sqlite3.Connection, now: datetime, rng: Random, days: int) -> None:
    """Eight nicknames with contributions over the week, the first the most active."""
    spots = places(conn)
    for rank, name in enumerate(NICKNAMES):
        conn.execute(
            "INSERT OR IGNORE INTO users (username, username_key, password_hash, created_at) "
            "VALUES (?, ?, '!', ?)",
            (name, name.lower(), now.isoformat(timespec="seconds")),
        )
        found = conn.execute(
            "SELECT id FROM users WHERE username_key = ? AND password_hash = '!'", (name.lower(),)
        ).fetchone()
        if found is None:
            continue  # a real person has this nickname: leave it alone
        user_id = int(found[0])
        for _ in range(max(2, 32 - rank * 5 + rng.randint(0, 3))):
            location_id, category = rng.choice(spots)
            when = now - timedelta(minutes=rng.uniform(1, days * 24 * 60))
            points = rng.choice((10, 10, 15, 15, 20))
            insert_contribution(conn, user_id, location_id, category, points, points == 20, when)


def live_step(conn: sqlite3.Connection, now: datetime, rng: Random) -> None:
    """One report for a random place, as busy as that place usually is now."""
    location_id, category = rng.choice(places(conn))
    add_report(conn, location_id, level_at(category, now, rng), now)


def main(
    argv: Sequence[str] | None = None,
    sleep: Callable[[float], None] = time.sleep,
    steps: int | None = None,
) -> int:
    parser = argparse.ArgumentParser(description="Fill QueueLess with simulated reports (demo).")
    parser.add_argument("--seed", type=int, default=1, help="makes the reports repeatable")
    parser.add_argument("--live", action="store_true", help="then add a report every 5 seconds")
    args = parser.parse_args(argv)
    conn = connect()
    try:
        written = simulate(conn, datetime.now(UTC), args.seed)
        print(f"Wrote {written} simulated reports (demo data). Delete data/app.db to remove them.")
        rng = Random(args.seed + 1)
        done = 0
        while args.live and (steps is None or done < steps):
            live_step(conn, datetime.now(UTC), rng)
            sleep(LIVE_SECONDS)
            done += 1
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
