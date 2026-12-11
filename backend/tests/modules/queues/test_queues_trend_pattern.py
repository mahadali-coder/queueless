import sqlite3
from datetime import UTC, datetime, timedelta

from app.modules.queues.service import add_report, list_locations, pattern

NOW = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)


def report(db: sqlite3.Connection, location: int, level: int, minutes_ago: float) -> None:
    add_report(db, location, level, NOW - timedelta(minutes=minutes_ago))


def trend_of(db: sqlite3.Connection, location: int = 1) -> str | None:
    return list_locations(db, NOW)[location - 1].trend


# spec: QUEUE-22
def test_a_place_getting_busier_says_so(db: sqlite3.Connection) -> None:
    report(db, 1, 2, 15)
    report(db, 1, 3, 3)
    assert trend_of(db) == "busier"


# spec: QUEUE-22
def test_a_place_getting_quieter_says_so(db: sqlite3.Connection) -> None:
    report(db, 1, 4, 15)
    report(db, 1, 3, 3)
    assert trend_of(db) == "quieter"


# spec: QUEUE-22
def test_a_small_change_is_steady(db: sqlite3.Connection) -> None:
    report(db, 1, 2, 20)
    report(db, 1, 2, 15)
    report(db, 1, 2, 5)
    report(db, 1, 2, 3)
    report(db, 1, 3, 2)
    assert trend_of(db) == "steady"  # 2.0 before, 2.33 now: less than half a level


# spec: QUEUE-22
def test_half_a_level_is_enough(db: sqlite3.Connection) -> None:
    report(db, 1, 2, 15)
    report(db, 1, 2, 4)
    report(db, 1, 3, 3)
    assert trend_of(db) == "busier"  # 2.0 before, 2.5 now


# spec: QUEUE-22
def test_without_both_parts_there_is_no_trend(db: sqlite3.Connection) -> None:
    assert trend_of(db) is None
    report(db, 1, 3, 2)  # only the last 10 minutes
    assert trend_of(db) is None
    report(db, 2, 3, 20)  # only the 20 minutes before
    assert trend_of(db, 2) is None


# spec: QUEUE-23
def test_the_pattern_averages_each_istanbul_hour(db: sqlite3.Connection) -> None:
    for days, level in ((1, 1), (2, 2), (3, 2)):  # 09:30 UTC is 12:30 in Istanbul
        add_report(db, 1, level, NOW.replace(hour=9, minute=30) - timedelta(days=days))
    found = pattern(db, 1, NOW)
    assert found is not None
    assert found.location_id == 1 and found.now_hour == 15  # 12:00 UTC is 15:00 in Istanbul
    assert [item.hour for item in found.hours] == list(range(24))
    assert (found.hours[12].average, found.hours[12].report_count) == (1.67, 3)
    assert (found.hours[13].average, found.hours[13].report_count) == (None, 0)


# spec: QUEUE-23
def test_the_pattern_leaves_out_reports_older_than_28_days(db: sqlite3.Connection) -> None:
    add_report(db, 1, 4, NOW - timedelta(days=29))
    add_report(db, 1, 2, NOW - timedelta(days=27))
    found = pattern(db, 1, NOW)
    assert found is not None
    assert sum(item.report_count for item in found.hours) == 1


# spec: QUEUE-23
def test_the_pattern_of_an_unknown_place_is_none(db: sqlite3.Connection) -> None:
    assert pattern(db, 0, NOW) is None
    assert pattern(db, 99999999999, NOW) is None
