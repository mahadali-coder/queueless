import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

from app.modules.queues.shuttle import (
    ScheduleCache,
    next_departure,
    next_shuttles,
    parse_times,
)

PAYLOAD = {
    "success": True,
    "show_dates": False,
    "data": [
        {
            "title_en": "2026 - 27 Fall semester",
            "data": [
                {"title_en": "WEEKDAYS", "data": ["07:45", "11:40", "12:40", "22:30", "00:00"]},
                {"title_en": "WEEKEND", "data": ["10:00", "14:00", "00:10"]},
            ],
        }
    ],
}


def at(day: int, hour: int, minute: int) -> datetime:
    """A moment in Istanbul (UTC+3) as the UTC time the backend gets. 11 Dec 2026 is a Friday."""
    return datetime(2026, 12, day, tzinfo=UTC) + timedelta(hours=hour - 3, minutes=minute)


# spec: QUEUE-24
def test_the_times_of_weekdays_and_weekend_are_read() -> None:
    assert parse_times(PAYLOAD, weekend=False) == ["07:45", "11:40", "12:40", "22:30", "00:00"]
    assert parse_times(PAYLOAD, weekend=True) == ["10:00", "14:00", "00:10"]


# spec: QUEUE-24
@pytest.mark.parametrize(
    "payload",
    [None, [], {}, {"data": []}, {"data": [{"data": "x"}]},
     {"data": [{"data": [{"title_en": "WEEKDAYS", "data": [5, "x"]}]}]}],
)
def test_a_payload_of_another_shape_gives_no_times(payload: object) -> None:
    assert parse_times(payload, weekend=False) == []


# spec: QUEUE-24
def test_the_next_departure_and_the_minutes_to_it() -> None:
    times = parse_times(PAYLOAD, weekend=False)
    assert next_departure(times, at(11, 11, 35)) == ("11:40", 5)
    assert next_departure(times, at(11, 11, 40)) == ("11:40", 0)
    assert next_departure(times, at(11, 12, 41)) == ("22:30", 589)


# spec: QUEUE-24
def test_a_time_before_3_in_the_morning_counts_as_after_midnight_from_noon() -> None:
    times = parse_times(PAYLOAD, weekend=False)
    assert next_departure(times, at(11, 23, 30)) == ("00:00", 30)
    assert next_departure(times, at(12, 0, 5)) == ("07:45", 460)  # early morning: as written


# spec: QUEUE-24
def test_no_more_departure_today_is_none() -> None:
    assert next_departure(["08:00"], at(11, 9, 0)) is None
    assert next_departure([], at(11, 9, 0)) is None


# spec: QUEUE-24
def test_the_cache_keeps_an_answer_for_10_minutes_and_a_failure_for_1() -> None:
    clock = [0.0]
    calls: list[int] = []

    def fetch(url: str) -> object:
        calls.append(1)
        if len(calls) == 1:
            raise OSError("down")
        return PAYLOAD

    cache = ScheduleCache(fetch=fetch, clock=lambda: clock[0])
    assert cache.times(27, weekend=False) == []  # a failure
    clock[0] = 30
    assert cache.times(27, weekend=False) == [] and len(calls) == 1  # kept for 1 minute
    clock[0] = 61
    assert cache.times(27, weekend=False)[0] == "07:45" and len(calls) == 2
    clock[0] = 600
    cache.times(27, weekend=False)
    assert len(calls) == 2  # kept for 10 minutes
    clock[0] = 61 + 601
    cache.times(27, weekend=False)
    assert len(calls) == 3


# spec: QUEUE-24
def test_every_shuttle_place_gets_its_next_departure(db: sqlite3.Connection) -> None:
    asked: list[str] = []

    def fetch(url: str) -> object:
        asked.append(url)
        return PAYLOAD

    found = next_shuttles(db, at(11, 11, 35), ScheduleCache(fetch=fetch))
    assert [item.location_id for item in found] == [16, 17, 18, 19, 20]
    assert all((item.next, item.minutes) == ("11:40", 5) for item in found)
    assert sorted(asked) == sorted(
        f"https://shuttle.ozyegin.edu.tr/proxy-path.php?path=shuttle/{n}" for n in (27, 6, 4, 13, 8)
    )


# spec: QUEUE-24
def test_a_site_that_cannot_be_read_gives_none_for_each(db: sqlite3.Connection) -> None:
    def fetch(url: str) -> object:
        raise OSError("down")

    found = next_shuttles(db, at(11, 11, 35), ScheduleCache(fetch=fetch))
    assert len(found) == 5 and all(item.next is None and item.minutes is None for item in found)
