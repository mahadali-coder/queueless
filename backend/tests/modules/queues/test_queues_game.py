import sqlite3
from datetime import UTC, date, datetime, timedelta

import pytest

from app.modules.queues.accounts import User, create_user
from app.modules.queues.game import (
    Limited,
    history,
    leaderboard,
    level_for,
    longest_streak,
    profile,
    record_report,
    streak_of,
)
from app.modules.queues.insights import insights
from app.modules.queues.models import ReportResult

# Friday 11 Dec 2026, 15:00 in Istanbul.
NOW = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)


def member(db: sqlite3.Connection, name: str = "ayse") -> User:
    user = create_user(db, name, "password123", NOW - timedelta(days=60))
    assert user is not None
    return user


def contribute(
    db: sqlite3.Connection, user: User, when: datetime, category: str = "dining",
    points: int = 10, scout: int = 0, location: int = 1,
) -> None:
    db.execute(
        "INSERT INTO contributions (user_id, location_id, category, points, scout, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (user.id, location, category, points, scout, when.isoformat(timespec="seconds")),
    )


def report(
    db: sqlite3.Connection, user: User, place: int, minutes: float = 0, level: int = 2
) -> ReportResult | Limited | None:
    return record_report(db, user, place, level, NOW + timedelta(minutes=minutes))


def earned(found: ReportResult | Limited | None) -> tuple[int, list[str]]:
    assert isinstance(found, ReportResult)
    return found.earned.points, list(found.earned.reasons)


# spec: QUEUE-42
def test_the_first_report_of_the_day_at_a_quiet_place_earns_20(db: sqlite3.Connection) -> None:
    assert earned(report(db, member(db), 1)) == (20, ["report", "scout", "first_of_day"])


# spec: QUEUE-42
def test_a_second_place_earns_the_scout_bonus_but_not_the_daily_one(db: sqlite3.Connection) -> None:
    user = member(db)
    report(db, user, 1)
    assert earned(report(db, user, 2, minutes=1)) == (15, ["report", "scout"])


# spec: QUEUE-42
def test_a_place_with_a_recent_report_earns_no_scout_bonus(db: sqlite3.Connection) -> None:
    first, second = member(db, "ayse"), member(db, "can")
    report(db, first, 1)
    assert earned(report(db, second, 1, minutes=10)) == (15, ["report", "first_of_day"])
    assert earned(report(db, first, 1, minutes=20)) == (10, ["report"])


# spec: QUEUE-42
def test_the_scout_bonus_comes_back_when_the_last_report_is_over_30_minutes_old(
    db: sqlite3.Connection,
) -> None:
    first, second = member(db, "ayse"), member(db, "can")
    report(db, first, 1)
    found = earned(report(db, second, 1, minutes=31))
    assert found == (20, ["report", "scout", "first_of_day"])


# spec: QUEUE-42
def test_a_new_day_in_istanbul_earns_the_daily_bonus_again(db: sqlite3.Connection) -> None:
    user = member(db)
    report(db, user, 1)
    next_day = record_report(db, user, 2, 2, NOW + timedelta(hours=10))  # 01:00 the next day
    assert earned(next_day) == (20, ["report", "scout", "first_of_day"])


# spec: QUEUE-40
def test_the_same_place_twice_within_5_minutes_is_limited_and_stores_nothing(
    db: sqlite3.Connection,
) -> None:
    user = member(db)
    report(db, user, 1)
    again = report(db, user, 1, minutes=4)
    assert isinstance(again, Limited) and again.seconds == 60
    assert db.execute("SELECT COUNT(*) FROM reports").fetchone()[0] == 1
    assert db.execute("SELECT COUNT(*) FROM contributions").fetchone()[0] == 1
    assert not isinstance(report(db, user, 1, minutes=5), Limited)


# spec: QUEUE-40
def test_the_limit_is_for_one_user_and_one_place(db: sqlite3.Connection) -> None:
    first, second = member(db, "ayse"), member(db, "can")
    report(db, first, 1)
    assert not isinstance(report(db, second, 1, minutes=1), Limited)
    assert not isinstance(report(db, first, 2, minutes=1), Limited)


# spec: QUEUE-39
def test_a_report_for_an_unknown_place_gives_none_and_stores_nothing(
    db: sqlite3.Connection,
) -> None:
    user = member(db)
    for place in (0, -1, 99999999999):
        assert report(db, user, place) is None
    assert db.execute("SELECT COUNT(*) FROM contributions").fetchone()[0] == 0


# spec: QUEUE-43
@pytest.mark.parametrize(
    "points,level,next_level,to_next",
    [
        (0, "newcomer", "helper", 50), (49, "newcomer", "helper", 1),
        (50, "helper", "regular", 100),
        (149, "helper", "regular", 1), (150, "regular", "hero", 250), (400, "hero", "legend", 600),
        (999, "hero", "legend", 1), (1000, "legend", None, None), (5000, "legend", None, None),
    ],
)
def test_the_level_follows_the_points(
    points: int, level: str, next_level: str | None, to_next: int | None
) -> None:
    assert level_for(points) == (level, next_level, to_next)


# spec: QUEUE-43
def test_the_profile_sums_the_points(db: sqlite3.Connection) -> None:
    user = member(db)
    contribute(db, user, NOW, points=30)
    contribute(db, user, NOW - timedelta(days=1), points=25)
    found = profile(db, user, NOW)
    assert (found.points, found.level) == (55, "helper")
    assert (found.next_level, found.points_to_next) == ("regular", 95)
    assert found.reports == 2 and found.username == "ayse"


def days(*back: int) -> list[date]:
    today = date(2026, 12, 11)
    return [today - timedelta(days=n) for n in back]


# spec: QUEUE-44
@pytest.mark.parametrize(
    "back,streak",
    [((), 0), ((0,), 1), ((1,), 1), ((0, 1, 2), 3), ((1, 2, 3), 3), ((0, 1, 3, 4), 2), ((2, 3), 0)],
)
def test_the_streak_counts_the_days_in_a_row_up_to_today_or_yesterday(
    back: tuple[int, ...], streak: int
) -> None:
    assert streak_of(days(*back), date(2026, 12, 11)) == streak


# spec: QUEUE-44
def test_the_longest_streak_is_found_anywhere() -> None:
    assert longest_streak(days(40, 41, 42, 43, 10, 9)) == 4
    assert longest_streak([]) == 0


# spec: QUEUE-44
def test_the_profile_streak_uses_istanbul_days(db: sqlite3.Connection) -> None:
    user = member(db)
    contribute(db, user, NOW)  # 15:00 on the 11th
    # 22:30 UTC on the 10th is 01:30 on the 11th in Istanbul
    contribute(db, user, NOW - timedelta(hours=13, minutes=30))
    assert profile(db, user, NOW).streak == 1
    contribute(db, user, NOW - timedelta(days=1))
    assert profile(db, user, NOW).streak == 2


def earned_badges(db: sqlite3.Connection, user: User) -> set[str]:
    return {badge.id for badge in profile(db, user, NOW).badges if badge.earned}


# spec: QUEUE-45
def test_the_eight_badges_are_listed_and_none_is_earned_at_the_start(
    db: sqlite3.Connection,
) -> None:
    found = profile(db, member(db), NOW)
    assert [badge.id for badge in found.badges] == [
        "first_report", "scout", "early_bird", "lunch_rush", "explorer", "streak_3", "streak_7",
        "reports_50",
    ]
    assert not any(badge.earned for badge in found.badges)


# spec: QUEUE-45
def test_first_report_and_scout_and_reports_50(db: sqlite3.Connection) -> None:
    user = member(db)
    contribute(db, user, NOW)
    assert earned_badges(db, user) == {"first_report"}
    for index in range(4):
        contribute(db, user, NOW - timedelta(hours=index + 1), scout=1)
    assert "scout" not in earned_badges(db, user)
    contribute(db, user, NOW - timedelta(hours=9), scout=1)
    assert "scout" in earned_badges(db, user)
    for index in range(43):  # 1 + 4 + 1 + 43 = 49 reports so far
        contribute(db, user, NOW - timedelta(minutes=index + 1))
    assert "reports_50" not in earned_badges(db, user)
    contribute(db, user, NOW - timedelta(minutes=60))
    assert "reports_50" in earned_badges(db, user)


# spec: QUEUE-45
def test_early_bird_is_before_nine_in_istanbul(db: sqlite3.Connection) -> None:
    user = member(db)
    contribute(db, user, datetime(2026, 12, 11, 6, 0, tzinfo=UTC))  # 09:00 in Istanbul
    assert "early_bird" not in earned_badges(db, user)
    contribute(db, user, datetime(2026, 12, 11, 5, 59, tzinfo=UTC))  # 08:59
    assert "early_bird" in earned_badges(db, user)


# spec: QUEUE-45
def test_lunch_rush_is_a_dining_report_on_a_weekday_from_12_to_12_59(
    db: sqlite3.Connection,
) -> None:
    user = member(db)
    contribute(db, user, datetime(2026, 12, 12, 9, 30, tzinfo=UTC))  # Saturday 12:30
    contribute(db, user, datetime(2026, 12, 11, 10, 0, tzinfo=UTC))  # Friday 13:00
    contribute(db, user, datetime(2026, 12, 11, 8, 59, tzinfo=UTC))  # Friday 11:59
    contribute(db, user, datetime(2026, 12, 11, 9, 30, tzinfo=UTC), category="sports")  # not dining
    assert "lunch_rush" not in earned_badges(db, user)
    contribute(db, user, datetime(2026, 12, 11, 9, 30, tzinfo=UTC))  # Friday 12:30, dining
    assert "lunch_rush" in earned_badges(db, user)


# spec: QUEUE-45
def test_explorer_needs_all_six_categories(db: sqlite3.Connection) -> None:
    user = member(db)
    kinds = ["dining", "markets", "study", "sports", "services"]
    for index, kind in enumerate(kinds):
        contribute(db, user, NOW - timedelta(hours=index), category=kind)
    assert "explorer" not in earned_badges(db, user)
    contribute(db, user, NOW - timedelta(hours=9), category="shuttle")
    assert "explorer" in earned_badges(db, user)


# spec: QUEUE-45
def test_streak_badges_count_a_streak_of_any_time(db: sqlite3.Connection) -> None:
    user = member(db)
    for back in (30, 31, 32):
        contribute(db, user, NOW - timedelta(days=back))
    assert profile(db, user, NOW).streak == 0
    assert {"streak_3"} <= earned_badges(db, user) and "streak_7" not in earned_badges(db, user)
    for back in (33, 34, 35, 36):
        contribute(db, user, NOW - timedelta(days=back))
    assert "streak_7" in earned_badges(db, user)


def make_users(db: sqlite3.Connection, count: int) -> list[User]:
    return [member(db, f"user{index:02d}") for index in range(count)]


# spec: QUEUE-46
def test_the_week_starts_on_monday_at_midnight_in_istanbul(db: sqlite3.Connection) -> None:
    inside, outside = make_users(db, 2)
    contribute(db, inside, datetime(2026, 12, 6, 21, 0, tzinfo=UTC), points=10)  # Monday 00:00
    contribute(db, outside, datetime(2026, 12, 6, 20, 59, tzinfo=UTC), points=10)  # Sunday 23:59
    assert [row.username for row in leaderboard(db, "week", NOW)] == ["user00"]
    assert [row.username for row in leaderboard(db, "all", NOW)] == ["user00", "user01"]


# spec: QUEUE-46
def test_the_leaderboard_is_ranked_by_points_then_name_and_leaves_out_zero(
    db: sqlite3.Connection,
) -> None:
    ayse, can, deniz, elif_, nobody = make_users(db, 5)
    for user, points in ((ayse, 30), (can, 20), (deniz, 20), (elif_, 5)):
        contribute(db, user, NOW, points=points)
    found = leaderboard(db, "week", NOW)
    assert [(row.rank, row.username, row.points) for row in found] == [
        (1, "user00", 30), (2, "user01", 20), (3, "user02", 20), (4, "user03", 5),
    ]
    assert nobody.username not in [row.username for row in found]


# spec: QUEUE-46
def test_the_level_in_the_leaderboard_follows_all_time_points(db: sqlite3.Connection) -> None:
    (user,) = make_users(db, 1)
    contribute(db, user, NOW - timedelta(days=30), points=60)
    contribute(db, user, NOW, points=10)
    (row,) = leaderboard(db, "week", NOW)
    assert (row.points, row.level) == (10, "helper")


# spec: QUEUE-46
def test_the_leaderboard_has_at_most_ten(db: sqlite3.Connection) -> None:
    for index, user in enumerate(make_users(db, 12)):
        contribute(db, user, NOW, points=10 + index)
    found = leaderboard(db, "all", NOW)
    assert len(found) == 10 and found[0].points == 21 and found[-1].rank == 10


def insert_reports(
    db: sqlite3.Connection, place: int, hour: int, levels: list[int], days_ago: int = 1
) -> None:
    """Reports at an Istanbul hour of the day `days_ago` before."""
    when = (NOW - timedelta(days=days_ago)).replace(hour=hour - 3, minute=30)
    for level in levels:
        db.execute(
            "INSERT INTO reports (location_id, level, created_at) VALUES (?, ?, ?)",
            (place, level, when.isoformat(timespec="seconds")),
        )


# spec: QUEUE-47
def test_the_insights_have_the_six_categories_in_order(db: sqlite3.Connection) -> None:
    found = insights(db, NOW)
    assert [item.category for item in found] == [
        "dining", "markets", "study", "sports", "services", "shuttle",
    ]
    assert all(len(item.hours) == 24 for item in found)
    assert all(item.busiest_hour is None and item.quietest_hour is None for item in found)


# spec: QUEUE-47
def test_the_busiest_and_quietest_hours_need_3_reports(db: sqlite3.Connection) -> None:
    insert_reports(db, 1, 12, [4, 4, 3])  # dining, 3.67
    insert_reports(db, 2, 12, [4])  # another dining place, the same category and hour
    insert_reports(db, 1, 15, [1, 1, 2])  # 1.33
    insert_reports(db, 3, 9, [1, 1])  # only 2 reports: never named
    insert_reports(db, 3, 18, [3, 3, 3], days_ago=2)
    dining = insights(db, NOW)[0]
    assert (dining.busiest_hour, dining.quietest_hour) == (12, 15)
    assert dining.hours[12].report_count == 4 and dining.hours[12].average == 3.75
    assert dining.hours[9].report_count == 2  # too few to be named, but still shown
    assert dining.hours[10].average is None


# spec: QUEUE-47
def test_a_tie_goes_to_the_earlier_hour_and_old_reports_are_left_out(
    db: sqlite3.Connection,
) -> None:
    insert_reports(db, 1, 14, [3, 3, 3])
    insert_reports(db, 1, 10, [3, 3, 3])
    insert_reports(db, 1, 20, [1, 1, 1], days_ago=29)
    dining = insights(db, NOW)[0]
    assert dining.busiest_hour == 10 and dining.quietest_hour == 10
    assert dining.hours[20].report_count == 0


# spec: QUEUE-40
def test_reports_sent_at_the_same_time_are_stored_once_and_the_rest_are_limited(
    db: sqlite3.Connection,
) -> None:
    from concurrent.futures import ThreadPoolExecutor

    from app.core.db import connect

    user = member(db)

    def send(_: int) -> str:
        conn = connect()
        try:
            found = record_report(conn, user, 1, 2, NOW)
            return "stored" if isinstance(found, ReportResult) else "limited"
        finally:
            conn.close()

    with ThreadPoolExecutor(max_workers=8) as pool:
        outcomes = list(pool.map(send, range(8)))
    assert outcomes.count("stored") == 1 and outcomes.count("limited") == 7
    assert db.execute("SELECT COUNT(*) FROM reports").fetchone()[0] == 1


# spec: QUEUE-40
def test_the_13th_report_in_an_hour_is_limited_until_the_oldest_is_an_hour_old(
    db: sqlite3.Connection,
) -> None:
    user = member(db)
    for place in range(1, 13):
        assert isinstance(report(db, user, place, minutes=place - 1), ReportResult)
    thirteenth = report(db, user, 13, minutes=12)
    assert isinstance(thirteenth, Limited) and thirteenth.seconds == 48 * 60
    assert db.execute("SELECT COUNT(*) FROM reports").fetchone()[0] == 12
    assert isinstance(report(db, user, 13, minutes=60), ReportResult)  # the first is an hour old


# spec: QUEUE-40
def test_the_hourly_limit_is_for_one_user(db: sqlite3.Connection) -> None:
    first, second = member(db, "ayse"), member(db, "can")
    for place in range(1, 13):
        report(db, first, place, minutes=place - 1)
    assert isinstance(report(db, second, 13, minutes=12), ReportResult)


# spec: QUEUE-63
def test_the_third_different_place_of_the_day_earns_the_daily_goal(db: sqlite3.Connection) -> None:
    user = member(db)
    assert earned(report(db, user, 1)) == (20, ["report", "scout", "first_of_day"])
    assert earned(report(db, user, 2, minutes=1)) == (15, ["report", "scout"])
    assert earned(report(db, user, 3, minutes=2)) == (25, ["report", "scout", "daily_goal"])
    assert earned(report(db, user, 4, minutes=3)) == (15, ["report", "scout"])  # once a day


# spec: QUEUE-63
def test_a_repeated_place_does_not_count_towards_the_daily_goal(db: sqlite3.Connection) -> None:
    user = member(db)
    report(db, user, 1)
    report(db, user, 2, minutes=1)
    assert "daily_goal" not in earned(report(db, user, 1, minutes=6))[1]  # place 1 again
    assert earned(report(db, user, 3, minutes=7))[1].count("daily_goal") == 1


# spec: QUEUE-63
def test_the_daily_goal_starts_again_the_next_istanbul_day(db: sqlite3.Connection) -> None:
    user = member(db)
    for place, minutes in ((1, 0), (2, 1), (3, 2)):
        report(db, user, place, minutes=minutes)
    next_day = NOW + timedelta(hours=10)  # 01:00 the next day in Istanbul
    for place in (1, 2):
        assert "daily_goal" not in earned(record_report(db, user, place, 2, next_day))[1]
    assert "daily_goal" in earned(record_report(db, user, 3, 2, next_day + timedelta(minutes=1)))[1]


# spec: QUEUE-63
def test_the_profile_counts_the_different_places_of_today(db: sqlite3.Connection) -> None:
    user = member(db)
    assert (profile(db, user, NOW).today_places, profile(db, user, NOW).daily_goal) == (0, 3)
    contribute(db, user, NOW, location=1)
    contribute(db, user, NOW - timedelta(minutes=10), location=1)
    contribute(db, user, NOW - timedelta(minutes=20), location=2)
    contribute(db, user, NOW - timedelta(days=1), location=3)  # yesterday
    assert profile(db, user, NOW).today_places == 2


# spec: QUEUE-64
def test_the_history_is_the_last_10_newest_first(db: sqlite3.Connection) -> None:
    user, other = member(db), member(db, "can")
    for index in range(12):
        contribute(db, user, NOW - timedelta(minutes=index), location=index + 1, points=index + 1)
    contribute(db, other, NOW, location=1)  # someone else's
    found = history(db, user)
    assert [item.location_id for item in found] == list(range(1, 11))
    assert found[0].points == 1 and found[0].name == "Main dining hall"
    assert found[0].created_at == NOW.isoformat(timespec="seconds")
