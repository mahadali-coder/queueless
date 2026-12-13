import sqlite3
from datetime import UTC, datetime, timedelta
from fractions import Fraction
from math import floor

from hypothesis import given
from hypothesis import strategies as st

from app.modules.queues.service import add_report, half_up, least_busy, list_locations

NOW = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
LIBRARY = "https://library.ozyegin.edu.tr/en/opening-hours"
SHUTTLE = "https://shuttle.ozyegin.edu.tr/detail.php?lang=en&route_id="

NAMES = [
    "Main dining hall", "Student Center café", "Dorm 2 cafés", "Dorm 4-5 food outlets",
    "Dorm 6 food outlets", "Şok Market", "Dorm 4-5 mini market", "Dorm 6 mini market",
    "Library", "Fitness and cardio area", "Swimming pool (semi-Olympic, indoor)",
    "Indoor sports hall and courts", "Dorm 4-5 fitness studio", "Post office (PTT)",
    "Bookstore (Kitabevi)", "Shuttle to Çekmeköy Metro", "Shuttle to Kadıköy",
    "Shuttle to Bostancı", "Shuttle to Ataşehir", "Shuttle to Taşdelen",
]
CATEGORIES = ["dining"] * 5 + ["markets"] * 3 + ["study"] + ["sports"] * 4 + ["services"] * 2 + [
    "shuttle"
] * 5


def report(db: sqlite3.Connection, location: int, level: int, minutes_ago: int = 1) -> None:
    add_report(db, location, level, NOW - timedelta(minutes=minutes_ago))


# spec: QUEUE-1
def test_the_seed_holds_the_20_locations_in_order(db: sqlite3.Connection) -> None:
    found = list_locations(db, NOW)
    assert [loc.name for loc in found] == NAMES
    assert [loc.id for loc in found] == list(range(1, 21))
    assert [loc.category for loc in found] == CATEGORIES
    assert all(loc.kind == ("crowd" if loc.category in ("study", "sports") else "queue")
               for loc in found)


# spec: QUEUE-1
def test_the_seed_has_the_notes_buildings_and_links_of_the_spec(db: sqlite3.Connection) -> None:
    found = {loc.name: loc for loc in list_locations(db, NOW)}
    assert found["Main dining hall"].note == "Usually very busy Mon–Fri 12:00–13:00 (long lines)"
    assert found["Şok Market"].building == "Student Center, floor -3"
    assert found["Dorm 6 mini market"].note == "Open 16:00–04:00"
    assert found["Post office (PTT)"].note == "Open Thursdays 10:00–12:00 only"
    assert found["Library"].info_url == LIBRARY
    assert found["Library"].note == "Hours change by season; a 24/7 study area exists"
    routes = [found[name].info_url for name in NAMES[15:]]
    assert routes == [f"{SHUTTLE}{n}" for n in (27, 6, 4, 13, 8)]
    assert all(found[name].building == "Campus shuttle stop" for name in NAMES[15:])


# spec: QUEUE-3
@given(st.lists(st.integers(min_value=1, max_value=4), min_size=1, max_size=50))
def test_half_up_is_the_average_rounded_half_up(levels: list[int]) -> None:
    expected = floor(Fraction(sum(levels), len(levels)) + Fraction(1, 2))
    assert half_up(sum(levels), len(levels)) == expected


# spec: QUEUE-3
def test_two_and_a_half_rounds_up() -> None:
    assert half_up(5, 2) == 3


# spec: QUEUE-3
def test_a_report_of_29_minutes_counts_and_one_of_31_does_not(db: sqlite3.Connection) -> None:
    report(db, 1, 4, minutes_ago=29)
    report(db, 1, 1, minutes_ago=31)
    first = list_locations(db, NOW)[0]
    assert (first.level, first.report_count) == (4, 1)


# spec: QUEUE-3
def test_a_location_without_recent_reports_has_no_status(db: sqlite3.Connection) -> None:
    report(db, 1, 3, minutes_ago=45)
    first = list_locations(db, NOW)[0]
    assert (first.level, first.report_count, first.last_report_at) == (None, 0, None)


# spec: QUEUE-3
def test_the_last_report_time_is_the_newest_one_and_level_is_rounded(
    db: sqlite3.Connection,
) -> None:
    report(db, 1, 2, minutes_ago=10)
    report(db, 1, 3, minutes_ago=2)
    first = list_locations(db, NOW)[0]
    assert first.level == 3  # the average 2.5 rounds up
    assert first.report_count == 2
    assert first.last_report_at == (NOW - timedelta(minutes=2)).isoformat(timespec="seconds")


# spec: QUEUE-4
def test_the_list_can_be_limited_to_a_category(db: sqlite3.Connection) -> None:
    assert [loc.name for loc in list_locations(db, NOW, "study")] == ["Library"]


# spec: QUEUE-5
def test_a_report_gives_the_updated_status(db: sqlite3.Connection) -> None:
    status = add_report(db, 9, 3, NOW)
    assert status is not None
    assert (status.name, status.level, status.report_count) == ("Library", 3, 1)


# spec: QUEUE-7
def test_a_report_for_an_unknown_location_gives_none_and_stores_nothing(
    db: sqlite3.Connection,
) -> None:
    for location in (0, -1, 99999999999):
        assert add_report(db, location, 2, NOW) is None
    assert db.execute("SELECT COUNT(*) FROM reports").fetchone()[0] == 0


# spec: QUEUE-8
def test_a_report_holds_only_the_location_the_level_and_the_time(db: sqlite3.Connection) -> None:
    columns = [row["name"] for row in db.execute("PRAGMA table_info(reports)")]
    assert columns == ["id", "location_id", "level", "created_at", "weight", "wait_minutes"]


# spec: QUEUE-9
def test_least_busy_ranks_by_the_raw_average_not_the_rounded_level(
    db: sqlite3.Connection,
) -> None:
    for level in (2, 2, 2, 3, 3):  # average 2.4 on location 1
        report(db, 1, level)
    report(db, 2, 2)  # average 2.0 on location 2: both show level 2, the raw value decides
    best = least_busy(db, NOW)
    assert best is not None and best.id == 2


# spec: QUEUE-9
def test_a_tie_goes_to_more_recent_reports_then_to_the_lower_id(db: sqlite3.Connection) -> None:
    report(db, 3, 2)
    report(db, 4, 2)
    report(db, 4, 2)
    best = least_busy(db, NOW)
    assert best is not None and best.id == 4
    report(db, 3, 2)
    best = least_busy(db, NOW)
    assert best is not None and best.id == 3


# spec: QUEUE-10
def test_least_busy_is_none_when_nothing_is_recent(db: sqlite3.Connection) -> None:
    assert least_busy(db, NOW) is None
    report(db, 1, 1, minutes_ago=40)
    assert least_busy(db, NOW) is None


# spec: QUEUE-10
def test_least_busy_can_be_limited_to_a_category(db: sqlite3.Connection) -> None:
    report(db, 1, 1)  # a very quiet dining place
    report(db, 10, 4)  # a full sports place
    best = least_busy(db, NOW, "sports")
    assert best is not None and best.id == 10
