import sqlite3
from datetime import UTC, datetime
from random import Random

from app.modules.queues.demo import live_step, main, simulate
from app.modules.queues.service import list_locations, pattern

# A Tuesday, 12:30 in Istanbul (09:30 UTC), so the last 7 days hold five weekdays.
NOW = datetime(2026, 12, 8, 9, 30, tzinfo=UTC)


def total(db: sqlite3.Connection) -> int:
    return int(db.execute("SELECT COUNT(*) FROM reports").fetchone()[0])


# spec: QUEUE-25
def test_nothing_is_written_until_the_simulation_runs(db: sqlite3.Connection) -> None:
    assert total(db) == 0


# spec: QUEUE-25
def test_the_simulation_fills_a_week_and_the_last_30_minutes(db: sqlite3.Connection) -> None:
    written = simulate(db, NOW, seed=1)
    assert written == total(db) and written > 500
    recent = list_locations(db, NOW)
    assert all(place.report_count > 0 for place in recent)  # every place looks alive
    found = pattern(db, 1, NOW)
    assert found is not None and sum(item.report_count for item in found.hours) > 20


# spec: QUEUE-25
def test_the_same_seed_gives_the_same_reports(db: sqlite3.Connection) -> None:
    first = simulate(db, NOW, seed=7)
    rows = db.execute("SELECT location_id, level, created_at FROM reports ORDER BY id").fetchall()
    db.execute("DELETE FROM reports")
    assert simulate(db, NOW, seed=7) == first
    again = db.execute("SELECT location_id, level, created_at FROM reports ORDER BY id").fetchall()
    assert [tuple(r) for r in again] == [tuple(r) for r in rows]


# spec: QUEUE-25
def test_the_dining_hall_is_busier_at_12_30_than_at_15_00(db: sqlite3.Connection) -> None:
    simulate(db, NOW, seed=3)
    found = pattern(db, 1, NOW)
    assert found is not None
    lunch, afternoon = found.hours[12].average, found.hours[15].average  # Istanbul hours
    assert lunch is not None and afternoon is not None and lunch > afternoon + 1


# spec: QUEUE-25
def test_a_live_step_adds_one_report(db: sqlite3.Connection) -> None:
    live_step(db, NOW, Random(1))
    assert total(db) == 1


# spec: QUEUE-25
def test_the_command_runs_the_simulation_and_then_stops_without_live(
    db: sqlite3.Connection,
) -> None:
    assert main(["--seed", "2"]) == 0
    assert total(db) > 500


# spec: QUEUE-25
def test_live_adds_a_report_every_5_seconds_until_stopped(db: sqlite3.Connection) -> None:
    slept: list[float] = []
    assert main(["--seed", "2", "--live"], sleep=slept.append, steps=3) == 0
    assert slept == [5, 5, 5]
    assert total(db) > 500 + 2  # the week, then a report for each step (some steps may add more)


# spec: QUEUE-25
def test_the_simulation_adds_nicknames_with_points_for_the_leaderboard(
    db: sqlite3.Connection,
) -> None:
    from app.modules.queues.game import leaderboard

    simulate(db, NOW, seed=1)
    found = leaderboard(db, "all", NOW)
    assert len(found) == 8 and found[0].points >= found[-1].points > 0
    # they cannot be signed in to: nobody knows a password for them
    from app.modules.queues.accounts import login

    assert login(db, found[0].username, "password123", NOW) == "bad"


# spec: QUEUE-25
def test_the_simulation_never_takes_over_a_real_account(db: sqlite3.Connection) -> None:
    from app.modules.queues.accounts import create_user
    from app.modules.queues.game import profile

    real = create_user(db, "ayse_k", "password123", NOW)
    assert real is not None
    simulate(db, NOW, seed=1)
    assert profile(db, real, NOW).points == 0 and profile(db, real, NOW).reports == 0
    assert db.execute("SELECT COUNT(*) FROM users WHERE password_hash = '!'").fetchone()[0] == 7
