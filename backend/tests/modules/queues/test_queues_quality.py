import sqlite3
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.modules.queues.accounts import create_user
from app.modules.queues.game import record_report
from app.modules.queues.models import LocationStatus
from app.modules.queues.service import add_report, least_busy, list_locations

NOW = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)


def send(
    db: sqlite3.Connection, place: int, level: int, minutes_ago: float = 1,
    weight: int = 1, wait_minutes: int | None = None,
) -> None:
    add_report(db, place, level, NOW - timedelta(minutes=minutes_ago), weight, wait_minutes)


def status(db: sqlite3.Connection, place: int = 1) -> LocationStatus:
    return list_locations(db, NOW)[place - 1]


# spec: QUEUE-73
def test_a_report_with_weight_2_counts_double_in_the_level(db: sqlite3.Connection) -> None:
    send(db, 1, 1, weight=2)  # a trusted report: level 1
    send(db, 1, 2)  # an ordinary one: level 2
    found = status(db)
    assert found.level == 1  # (1*2 + 2*1) / 3 = 1.33; unweighted it would be 1.5, which is 2
    assert found.report_count == 2  # reports, not weights


# spec: QUEUE-73
def test_the_weighted_average_still_rounds_half_up(db: sqlite3.Connection) -> None:
    send(db, 1, 2, weight=2)
    send(db, 1, 4, weight=2)
    assert status(db).level == 3  # 12 / 4 = 3.0
    send(db, 2, 1, weight=1)
    send(db, 2, 2, weight=1)
    assert status(db, 2).level == 2  # 1.5 rounds up


# spec: QUEUE-73
def test_least_busy_uses_the_weighted_average(db: sqlite3.Connection) -> None:
    send(db, 1, 2)  # place 1: 2.0
    send(db, 2, 1, weight=1)
    send(db, 2, 3, weight=3)  # place 2: (1 + 9) / 4 = 2.5, unweighted 2.0
    best = least_busy(db, NOW)
    assert best is not None and best.id == 1


# spec: QUEUE-73
def test_the_trend_uses_the_weights(db: sqlite3.Connection) -> None:
    send(db, 1, 2, minutes_ago=15)
    send(db, 1, 3, minutes_ago=3, weight=1)
    send(db, 1, 2, minutes_ago=2, weight=1)  # now: 2.5 against 2.0, half a level: busier
    assert status(db).trend == "busier"
    send(db, 1, 2, minutes_ago=1, weight=4)  # now: (3 + 2 + 8) / 6 = 2.17: steady
    assert status(db).trend == "steady"


# spec: QUEUE-73
def test_a_report_of_a_hero_or_a_legend_is_stored_with_weight_2(db: sqlite3.Connection) -> None:
    hero = create_user(db, "hero", "password123", NOW - timedelta(days=9))
    newbie = create_user(db, "newbie", "password123", NOW - timedelta(days=9))
    legend = create_user(db, "legend", "password123", NOW - timedelta(days=9))
    assert hero and newbie and legend
    for user, points in ((hero, 400), (legend, 1000), (newbie, 399)):
        db.execute(
            "INSERT INTO contributions (user_id, location_id, category, points, scout, created_at) "
            "VALUES (?, 1, 'dining', ?, 0, ?)",
            (user.id, points, (NOW - timedelta(days=2)).isoformat(timespec="seconds")),
        )
    for place, user in enumerate((hero, legend, newbie), start=2):
        record_report(db, user, place, 2, NOW)
    weights = [row[0] for row in db.execute("SELECT weight FROM reports ORDER BY id")]
    assert weights == [2, 2, 1]


# spec: QUEUE-74
@pytest.mark.parametrize(
    "levels,confidence",
    [([], "none"), ([2], "low"), ([2, 2], "good"), ([2, 3], "good"), ([1, 3], "mixed"),
     ([1, 4], "mixed"), ([1, 2, 3], "mixed"), ([2, 2, 3], "good"), ([1, 1, 1, 3], "mixed")],
)
def test_the_confidence_of_a_status(
    db: sqlite3.Connection, levels: list[int], confidence: str
) -> None:
    for level in levels:
        send(db, 1, level)
    assert status(db).confidence == confidence


# spec: QUEUE-74
def test_old_reports_do_not_count_for_the_confidence(db: sqlite3.Connection) -> None:
    send(db, 1, 1, minutes_ago=40)
    send(db, 1, 4, minutes_ago=2)
    assert status(db).confidence == "low"


# spec: QUEUE-75
@pytest.mark.parametrize(
    "minutes,expected",
    [([], None), ([10], 10), ([5, 15, 30], 15), ([10, 20], 15), ([5, 10], 8), ([0, 0, 0], 0)],
)
def test_the_wait_is_the_median_rounded_half_up(
    db: sqlite3.Connection, minutes: list[int], expected: int | None
) -> None:
    for value in minutes:
        send(db, 1, 2, wait_minutes=value)
    assert status(db).wait_minutes == expected


# spec: QUEUE-75
def test_reports_without_a_wait_and_old_ones_are_left_out(db: sqlite3.Connection) -> None:
    send(db, 1, 2)  # no wait given
    send(db, 1, 2, wait_minutes=30, minutes_ago=45)  # too old
    assert status(db).wait_minutes is None
    send(db, 1, 3, wait_minutes=20)
    assert status(db).wait_minutes == 20


# spec: QUEUE-75
@pytest.mark.parametrize("wait", [0, 5, 180])
def test_a_report_can_carry_a_wait(member: TestClient, wait: int) -> None:
    done = member.post("/queues/locations/1/reports", json={"level": 3, "wait_minutes": wait})
    assert done.status_code == 201
    assert done.json()["location"]["wait_minutes"] == wait


# spec: QUEUE-75
@pytest.mark.parametrize("wait", [-1, 181, "10", 10.5, True, 1000])
def test_a_bad_wait_is_refused_and_nothing_is_stored(
    member: TestClient, db: sqlite3.Connection, wait: object
) -> None:
    done = member.post("/queues/locations/1/reports", json={"level": 3, "wait_minutes": wait})
    assert done.status_code == 422
    assert db.execute("SELECT COUNT(*) FROM reports").fetchone()[0] == 0


# spec: QUEUE-75
def test_a_report_without_a_wait_still_works_and_the_wait_is_null(member: TestClient) -> None:
    done = member.post("/queues/locations/1/reports", json={"level": 3})
    assert done.status_code == 201 and done.json()["location"]["wait_minutes"] is None
    assert done.json()["location"]["confidence"] == "low"


def weight_after(db: sqlite3.Connection, joined_ago: timedelta, points: int) -> int:
    user = create_user(db, "tester", "password123", NOW - joined_ago)
    assert user is not None
    db.execute(
        "INSERT INTO contributions (user_id, location_id, category, points, scout, created_at) "
        "VALUES (?, 1, 'dining', ?, 0, ?)",
        (user.id, points, (NOW - timedelta(days=1)).isoformat(timespec="seconds")),
    )
    record_report(db, user, 2, 2, NOW)
    return int(db.execute("SELECT weight FROM reports").fetchone()[0])


# spec: QUEUE-73
@pytest.mark.parametrize(
    "joined_ago,points,weight",
    [
        (timedelta(days=7), 400, 2), (timedelta(days=30), 1000, 2),
        (timedelta(days=6, hours=23), 400, 1),  # the account is too new: a new account is cheap
        (timedelta(days=2), 5000, 1), (timedelta(days=30), 399, 1),
    ],
)
def test_the_double_weight_needs_the_level_and_an_account_of_7_days(
    db: sqlite3.Connection, joined_ago: timedelta, points: int, weight: int
) -> None:
    assert weight_after(db, joined_ago, points) == weight
