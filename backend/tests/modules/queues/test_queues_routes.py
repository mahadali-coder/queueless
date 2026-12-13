import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app.modules.queues.routes import router
from app.modules.queues.service import add_report
from app.openapi import render

KEYS = {
    "id", "name", "category", "kind", "building", "note", "info_url", "level", "trend",
    "confidence", "wait_minutes", "report_count", "last_report_at",
}


def reports_stored(db: sqlite3.Connection) -> int:
    return int(db.execute("SELECT COUNT(*) FROM reports").fetchone()[0])


def old(db: sqlite3.Connection, location: int, level: int, minutes_ago: int = 1) -> None:
    add_report(db, location, level, datetime.now(UTC) - timedelta(minutes=minutes_ago))


# spec: QUEUE-2
def test_the_list_has_every_location_in_seed_order_with_the_agreed_keys(
    client: TestClient,
) -> None:
    found = client.get("/queues/locations").json()
    assert [item["id"] for item in found] == list(range(1, 21))
    assert all(set(item) == KEYS for item in found)
    assert found[0]["name"] == "Main dining hall" and found[0]["level"] is None


# spec: QUEUE-4
def test_the_list_can_be_limited_to_a_category(client: TestClient) -> None:
    found = client.get("/queues/locations", params={"category": "dining"}).json()
    assert len(found) == 5 and {item["category"] for item in found} == {"dining"}


# spec: QUEUE-4
@pytest.mark.parametrize("category", ["food", "Dining", ""])
def test_an_unknown_category_is_refused(client: TestClient, category: str) -> None:
    assert client.get("/queues/locations", params={"category": category}).status_code == 422


# spec: QUEUE-5
def test_a_report_gives_201_the_status_the_points_and_the_profile(member: TestClient) -> None:
    done = member.post("/queues/locations/1/reports", json={"level": 3})
    assert done.status_code == 201
    found = done.json()
    assert set(found) == {"location", "earned", "profile"}
    assert found["location"]["level"] == 3 and found["location"]["report_count"] == 1
    assert found["earned"] == {"points": 20, "reasons": ["report", "scout", "first_of_day"]}
    assert found["profile"]["points"] == 20 and found["profile"]["reports"] == 1
    assert member.get("/queues/locations").json()[0]["report_count"] == 1


# spec: QUEUE-6
@pytest.mark.parametrize(
    "body",
    [{"level": 0}, {"level": 5}, {"level": "3"}, {"level": 3.0}, {"level": True},
     {"level": None}, {}, {"level": 2, "name": "Ada"}],
)
def test_a_bad_body_is_refused_and_nothing_is_stored(
    member: TestClient, db: sqlite3.Connection, body: dict[str, object]
) -> None:
    assert member.post("/queues/locations/1/reports", json=body).status_code == 422
    assert reports_stored(db) == 0


# spec: QUEUE-6
def test_a_body_that_is_not_json_is_refused(member: TestClient, db: sqlite3.Connection) -> None:
    done = member.post(
        "/queues/locations/1/reports", content="not json",
        headers={"content-type": "application/json"},
    )
    assert done.status_code == 422 and reports_stored(db) == 0


# spec: QUEUE-7
@pytest.mark.parametrize("location", ["0", "-1", "99999999999"])
def test_a_report_for_an_unknown_location_is_a_404(
    member: TestClient, db: sqlite3.Connection, location: str
) -> None:
    done = member.post(f"/queues/locations/{location}/reports", json={"level": 2})
    assert done.status_code == 404 and reports_stored(db) == 0


# spec: QUEUE-7
def test_a_location_id_that_is_not_a_number_is_a_422(
    member: TestClient, db: sqlite3.Connection
) -> None:
    assert member.post("/queues/locations/abc/reports", json={"level": 2}).status_code == 422
    assert reports_stored(db) == 0


# spec: QUEUE-9, QUEUE-10
def test_least_busy_is_null_on_an_empty_database(client: TestClient) -> None:
    assert client.get("/queues/least-busy").json() == {"location": None}


# spec: QUEUE-9
def test_least_busy_is_the_lowest_recent_average(
    client: TestClient, db: sqlite3.Connection
) -> None:
    old(db, 6, 3)
    old(db, 7, 1)
    old(db, 8, 1, minutes_ago=45)  # too old: never chosen
    best = client.get("/queues/least-busy").json()["location"]
    assert best["id"] == 7 and best["level"] == 1


# spec: QUEUE-10
def test_least_busy_can_be_limited_to_a_category(
    client: TestClient, db: sqlite3.Connection
) -> None:
    old(db, 1, 1)
    old(db, 10, 4)
    best = client.get("/queues/least-busy", params={"category": "sports"}).json()["location"]
    assert best["id"] == 10
    assert client.get("/queues/least-busy", params={"category": "food"}).status_code == 422


# spec: QUEUE-11
def test_the_description_names_the_three_routes() -> None:
    paths = json.loads(render())["paths"]
    for path in (
        "/queues/locations", "/queues/locations/{id}/reports", "/queues/least-busy",
        "/queues/locations/{id}/pattern", "/queues/next-shuttles",
    ):
        assert path in paths


# spec: QUEUE-2
def test_many_requests_at_once_all_succeed(client: TestClient) -> None:
    """The browser asks for the list and the least busy place together. A connection must be
    used in the thread that opened it, or SQLite refuses it (only now and then, under load)."""
    def status(path: str) -> int:
        return client.get(path).status_code

    paths = ["/queues/locations", "/queues/least-busy"] * 40
    with ThreadPoolExecutor(max_workers=16) as pool:
        codes = list(pool.map(status, paths))
    assert codes == [200] * len(paths)


# spec: QUEUE-2
def test_no_route_gets_its_connection_from_a_dependency() -> None:
    """A dependency runs in one worker thread and the route in another, and SQLite refuses a
    connection used in a thread other than the one that opened it. So each route opens and
    closes its own connection inside its own body."""
    routes = router.routes
    assert len(routes) == 13  # 7 for the places, 6 for the accounts
    for route in routes:
        assert isinstance(route, APIRoute)
        assert route.dependant.dependencies == []


# spec: QUEUE-23
def test_the_pattern_route_answers_24_hours(client: TestClient, db: sqlite3.Connection) -> None:
    old(db, 1, 3)
    found = client.get("/queues/locations/1/pattern").json()
    assert set(found) == {"location_id", "now_hour", "hours"}
    assert [item["hour"] for item in found["hours"]] == list(range(24))
    assert set(found["hours"][0]) == {"hour", "average", "report_count"}
    assert sum(item["report_count"] for item in found["hours"]) == 1


# spec: QUEUE-23
@pytest.mark.parametrize("location,code", [("0", 404), ("99999999999", 404), ("abc", 422)])
def test_the_pattern_of_an_unknown_place(client: TestClient, location: str, code: int) -> None:
    assert client.get(f"/queues/locations/{location}/pattern").status_code == code


# spec: QUEUE-24
def test_the_next_shuttles_route_answers_one_item_for_each_shuttle_place(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.modules.queues import shuttle

    def down(url: str) -> object:
        raise OSError("down")

    monkeypatch.setattr(shuttle, "SCHEDULES", shuttle.ScheduleCache(fetch=down))
    found = client.get("/queues/next-shuttles").json()
    assert [item["location_id"] for item in found] == [16, 17, 18, 19, 20]
    assert all(set(item) == {"location_id", "next", "minutes"} for item in found)
    assert all(item["next"] is None and item["minutes"] is None for item in found)


# spec: QUEUE-39
def test_a_report_without_a_session_is_refused_and_nothing_is_stored(
    client: TestClient, db: sqlite3.Connection
) -> None:
    assert client.post("/queues/locations/1/reports", json={"level": 2}).status_code == 401
    assert client.post("/queues/locations/99999/reports", json={"level": 2}).status_code == 401
    client.cookies.set("queueless_session", "forged-token")
    assert client.post("/queues/locations/1/reports", json={"level": 2}).status_code == 401
    assert reports_stored(db) == 0


# spec: QUEUE-40
def test_a_sooner_report_is_a_429_with_the_seconds_left(
    member: TestClient, db: sqlite3.Connection
) -> None:
    assert member.post("/queues/locations/1/reports", json={"level": 2}).status_code == 201
    again = member.post("/queues/locations/1/reports", json={"level": 3})
    assert again.status_code == 429
    assert 1 <= int(again.headers["retry-after"]) <= 300
    assert reports_stored(db) == 1
    assert member.post("/queues/locations/2/reports", json={"level": 3}).status_code == 201


# spec: QUEUE-46
def test_the_leaderboard_route(member: TestClient, client: TestClient) -> None:
    member.post("/queues/locations/1/reports", json={"level": 2})
    base = "/queues/leaderboard"
    urls = (base, f"{base}?period=week", f"{base}?period=all")
    for url in urls:
        found = client.get(url).json()
        assert found == [{"rank": 1, "username": "tester", "level": "newcomer", "points": 20}]
    assert client.get("/queues/leaderboard?period=year").status_code == 422


# spec: QUEUE-47
def test_the_insights_route(client: TestClient) -> None:
    found = client.get("/queues/insights").json()
    assert [item["category"] for item in found][:2] == ["dining", "markets"] and len(found) == 6
    assert set(found[0]) == {"category", "hours", "busiest_hour", "quietest_hour"}


# spec: QUEUE-11
def test_the_description_names_the_account_routes() -> None:
    paths = json.loads(render())["paths"]
    for path in (
        "/queues/auth/signup", "/queues/auth/login", "/queues/auth/logout", "/queues/auth/me",
        "/queues/leaderboard", "/queues/insights", "/queues/auth/history", "/queues/auth/recover",
    ):
        assert path in paths
