import logging
import re
import sqlite3
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response

from app.modules.queues.accounts import (
    create_user,
    end_session,
    login,
    start_session,
    user_for_token,
)

NOW = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
GOOD = {"username": "Ayse_k", "password": "password123"}
LOGOUT = {"x-queueless": "1"}


def signup(client: TestClient, **change: str) -> int:
    return client.post("/queues/auth/signup", json={**GOOD, **change}).status_code


# spec: QUEUE-35
def test_signup_makes_the_account_signs_in_and_gives_the_profile(client: TestClient) -> None:
    done = client.post("/queues/auth/signup", json=GOOD)
    assert done.status_code == 201
    found = done.json()
    profile = found["profile"]
    assert profile["username"] == "Ayse_k" and profile["points"] == 0
    assert profile["level"] == "newcomer"
    assert re.fullmatch(r"([0-9a-f]{4}-){4}[0-9a-f]{4}", found["recovery_code"])
    assert client.get("/queues/auth/me").json()["username"] == "Ayse_k"


# spec: QUEUE-35
@pytest.mark.parametrize(
    "body",
    [
        {"username": "ab", "password": "password123"},
        {"username": "a" * 21, "password": "password123"},
        {"username": "bad name", "password": "password123"},
        {"username": "ünal", "password": "password123"},
        {"username": "ok_name", "password": "short"},
        {"username": "ok_name", "password": "x" * 73},
        {"username": "ok_name", "password": "password123", "email": "a@b.c"},
        {"username": "ok_name"},
    ],
)
def test_a_bad_signup_is_refused(client: TestClient, body: dict[str, str]) -> None:
    assert client.post("/queues/auth/signup", json=body).status_code == 422


# spec: QUEUE-35
def test_the_edge_sizes_are_allowed(client: TestClient) -> None:
    assert signup(client, username="abc", password="12345678") == 201
    assert signup(client, username="a" * 20, password="x" * 72) == 201


# spec: QUEUE-35
def test_a_username_that_exists_in_any_letter_case_is_refused(client: TestClient) -> None:
    assert signup(client) == 201
    assert signup(client, username="AYSE_K") == 409
    assert signup(client, username="ayse_k") == 409


# spec: QUEUE-36
def test_the_password_and_the_session_are_kept_only_as_hashes(
    client: TestClient, db: sqlite3.Connection
) -> None:
    done = client.post("/queues/auth/signup", json=GOOD)
    token = client.cookies.get("queueless_session")
    assert token is not None and len(token) >= 40
    stored = db.execute("SELECT password_hash FROM users").fetchone()[0]
    assert stored.startswith("scrypt$") and GOOD["password"] not in stored
    kept = db.execute("SELECT token_hash, created_at, expires_at FROM sessions").fetchone()
    assert len(kept["token_hash"]) == 64 and token not in kept["token_hash"]
    span = datetime.fromisoformat(kept["expires_at"]) - datetime.fromisoformat(kept["created_at"])
    assert span == timedelta(days=30)
    cookie = done.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie and "path=/" in cookie
    assert "max-age=2592000" in cookie


# spec: QUEUE-36
def test_two_users_with_the_same_password_have_different_hashes(
    client: TestClient, db: sqlite3.Connection
) -> None:
    signup(client, username="first")
    signup(client, username="second")
    hashes = [row[0] for row in db.execute("SELECT password_hash FROM users")]
    assert len(set(hashes)) == 2


# spec: QUEUE-37
def test_login_works_and_a_wrong_password_and_an_unknown_name_look_the_same(
    client: TestClient,
) -> None:
    signup(client)
    client.post("/queues/auth/logout", headers=LOGOUT)
    assert client.post("/queues/auth/login", json=GOOD).status_code == 200
    wrong = client.post("/queues/auth/login", json={**GOOD, "password": "nope-nope"})
    nobody = {"username": "nobody", "password": "nope-nope"}
    unknown = client.post("/queues/auth/login", json=nobody)
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


# spec: QUEUE-37
def test_login_is_case_insensitive_for_the_name(client: TestClient) -> None:
    signup(client)
    assert client.post("/queues/auth/login", json={**GOOD, "username": "AYSE_K"}).status_code == 200


# spec: QUEUE-37
def test_five_failures_lock_the_name_for_15_minutes(db: sqlite3.Connection) -> None:
    create_user(db, "ayse", "password123", NOW)
    for minute in range(5):
        assert login(db, "ayse", "wrong-pass", NOW + timedelta(minutes=minute)) == "bad"
    assert login(db, "ayse", "password123", NOW + timedelta(minutes=6)) == "locked"
    assert login(db, "ayse", "password123", NOW + timedelta(minutes=14, seconds=59)) == "locked"
    after = login(db, "ayse", "password123", NOW + timedelta(minutes=20))
    assert after != "locked" and after != "bad"


# spec: QUEUE-37
def test_an_unknown_name_is_locked_the_same_way(db: sqlite3.Connection) -> None:
    for _ in range(5):
        assert login(db, "ghost", "whatever1", NOW) == "bad"
    assert login(db, "ghost", "whatever1", NOW) == "locked"


# spec: QUEUE-37
def test_the_route_answers_429_when_locked(client: TestClient) -> None:
    signup(client)
    client.post("/queues/auth/logout", headers=LOGOUT)
    for _ in range(5):
        client.post("/queues/auth/login", json={**GOOD, "password": "wrong-pass"})
    assert client.post("/queues/auth/login", json=GOOD).status_code == 429


# spec: QUEUE-38
def test_me_needs_a_session_and_logout_ends_it(client: TestClient) -> None:
    assert client.get("/queues/auth/me").status_code == 401
    signup(client)
    me = client.get("/queues/auth/me").json()
    assert set(me) == {
        "username", "points", "level", "next_level", "points_to_next", "streak", "reports",
        "badges", "today_places", "daily_goal",
    }
    done = client.post("/queues/auth/logout", headers=LOGOUT)
    assert done.status_code == 204
    assert "max-age=0" in done.headers["set-cookie"].lower()
    assert client.get("/queues/auth/me").status_code == 401


# spec: QUEUE-38
def test_logout_without_a_session_is_still_204(client: TestClient) -> None:
    assert client.post("/queues/auth/logout", headers=LOGOUT).status_code == 204


# spec: QUEUE-36
def test_a_session_ends_after_30_days_and_on_logout(db: sqlite3.Connection) -> None:
    user = create_user(db, "ayse", "password123", NOW)
    assert user is not None
    token = start_session(db, user.id, NOW)
    assert user_for_token(db, token, NOW + timedelta(days=29)) == user
    assert user_for_token(db, token, NOW + timedelta(days=30, seconds=1)) is None
    assert user_for_token(db, "not-a-token", NOW) is None and user_for_token(db, None, NOW) is None
    other = start_session(db, user.id, NOW)
    end_session(db, other)
    assert user_for_token(db, other, NOW) is None and user_for_token(db, token, NOW) == user


# spec: QUEUE-41
def test_accounts_keep_only_the_agreed_columns(db: sqlite3.Connection) -> None:
    def columns(table: str) -> list[str]:
        return [row["name"] for row in db.execute(f"PRAGMA table_info({table})")]

    assert columns("users") == [
        "id", "username", "username_key", "password_hash", "created_at", "recovery_hash",
    ]
    assert columns("contributions") == [
        "id", "user_id", "location_id", "category", "points", "scout", "created_at",
    ]


# spec: QUEUE-41
def test_no_log_or_output_holds_a_username_or_a_password(
    client: TestClient, caplog: pytest.LogCaptureFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    caplog.set_level(logging.DEBUG)
    client.post("/queues/auth/signup", json={"username": "secretname", "password": "secretpass1"})
    client.post("/queues/auth/login", json={"username": "secretname", "password": "wrongpass1"})
    out = capsys.readouterr()
    everything = caplog.text + out.out + out.err
    assert "secretname" not in everything and "secretpass1" not in everything
    assert "wrongpass1" not in everything


# spec: QUEUE-37
def test_attempts_sent_at_the_same_time_cannot_get_past_the_lock(db: sqlite3.Connection) -> None:
    from concurrent.futures import ThreadPoolExecutor

    from app.core.db import connect

    create_user(db, "victim", "password123", NOW)

    def attempt(_: int) -> str:
        conn = connect()
        try:
            found = login(conn, "victim", "wrong-pass", NOW)
            return found if isinstance(found, str) else "ok"
        finally:
            conn.close()

    with ThreadPoolExecutor(max_workers=12) as pool:
        outcomes = list(pool.map(attempt, range(30)))
    assert outcomes.count("bad") == 5 and outcomes.count("locked") == 25


# spec: QUEUE-37
def test_a_right_password_gives_back_its_place_in_the_count(db: sqlite3.Connection) -> None:
    create_user(db, "ayse", "password123", NOW)
    for _ in range(4):
        login(db, "ayse", "wrong-pass", NOW)
    assert not isinstance(login(db, "ayse", "password123", NOW), str)  # the 5th attempt is right
    assert login(db, "ayse", "wrong-pass", NOW) == "bad"  # so the next one still counts as the 5th


# spec: QUEUE-41
def test_failed_attempts_older_than_15_minutes_are_removed(db: sqlite3.Connection) -> None:
    for name in ("a1", "b2", "c3"):
        login(db, name, "whatever1", NOW)
    login(db, "d4", "whatever1", NOW + timedelta(minutes=16))
    left = [row[0] for row in db.execute("SELECT username_key FROM login_failures")]
    assert left == ["d4"]


# spec: QUEUE-41
@pytest.mark.parametrize(
    "path,body,secret",
    [
        ("/queues/auth/signup", {"username": "ok_name", "password": "short12"}, "short12"),
        ("/queues/auth/signup", {"username": "ok_name", "password": "p" * 90}, "p" * 90),
        ("/queues/auth/login", {"username": "ok_name", "password": "x" * 129}, "x" * 129),
    ],
)
def test_a_refused_body_never_repeats_the_password(
    client: TestClient, path: str, body: dict[str, str], secret: str
) -> None:
    done = client.post(path, json=body)
    assert done.status_code == 422
    assert secret not in done.text
    assert {item["loc"][-1] for item in done.json()["detail"]} == {"password"}


# spec: QUEUE-38
def test_logout_needs_the_header_a_page_of_another_site_cannot_send(client: TestClient) -> None:
    signup(client)
    assert client.post("/queues/auth/logout").status_code == 403
    assert client.post("/queues/auth/logout", headers={"x-queueless": "0"}).status_code == 403
    assert client.get("/queues/auth/me").status_code == 200  # the session stays
    assert client.post("/queues/auth/logout", headers=LOGOUT).status_code == 204
    assert client.get("/queues/auth/me").status_code == 401


# spec: QUEUE-64
def test_history_needs_a_session(client: TestClient) -> None:
    assert client.get("/queues/auth/history").status_code == 401


# spec: QUEUE-64
def test_history_lists_the_last_contributions_newest_first_and_never_the_level(
    client: TestClient,
) -> None:
    signup(client)
    for place in (1, 6, 9):
        sent = client.post(f"/queues/locations/{place}/reports", json={"level": 4})
        assert sent.status_code == 201
    found = client.get("/queues/auth/history").json()
    assert [item["location_id"] for item in found] == [9, 6, 1]
    assert set(found[0]) == {"location_id", "name", "category", "points", "created_at"}
    assert found[0]["name"] == "Library" and found[0]["category"] == "study"


def recover(client: TestClient, **change: str) -> Response:
    body = {"username": "Ayse_k", "recovery_code": "x", "new_password": "newpassword9", **change}
    return client.post("/queues/auth/recover", json=body)


def signed_up(client: TestClient) -> str:
    done = client.post("/queues/auth/signup", json=GOOD)
    client.post("/queues/auth/logout", headers=LOGOUT)
    return str(done.json()["recovery_code"])


# spec: QUEUE-78
def test_the_code_is_kept_only_as_a_hash(client: TestClient, db: sqlite3.Connection) -> None:
    code = signed_up(client)
    stored = db.execute("SELECT recovery_hash FROM users").fetchone()[0]
    assert len(stored) == 64 and code.replace("-", "") not in stored and code not in stored


# spec: QUEUE-78
def test_recovering_sets_the_new_password_signs_in_and_gives_a_new_code(client: TestClient) -> None:
    code = signed_up(client)
    done = recover(client, recovery_code=code)
    assert done.status_code == 200
    found = done.json()
    assert found["profile"]["username"] == "Ayse_k" and found["recovery_code"] != code
    assert client.get("/queues/auth/me").status_code == 200  # signed in
    client.post("/queues/auth/logout", headers=LOGOUT)
    assert client.post("/queues/auth/login", json=GOOD).status_code == 401  # the old password
    again = {"username": "Ayse_k", "password": "newpassword9"}
    assert client.post("/queues/auth/login", json=again).status_code == 200


# spec: QUEUE-78
def test_the_old_code_stops_working_and_the_new_one_works(client: TestClient) -> None:
    code = signed_up(client)
    fresh = recover(client, recovery_code=code).json()["recovery_code"]
    client.post("/queues/auth/logout", headers=LOGOUT)
    assert recover(client, recovery_code=code).status_code == 401
    assert recover(client, recovery_code=fresh).status_code == 200


# spec: QUEUE-78
def test_the_code_works_in_capitals_without_the_dashes(client: TestClient) -> None:
    code = signed_up(client)
    done = recover(client, recovery_code=code.replace("-", "").upper())
    assert done.status_code == 200


# spec: QUEUE-78
def test_recovering_ends_every_session_of_that_user(
    client: TestClient, db: sqlite3.Connection
) -> None:
    code = signed_up(client)
    client.post("/queues/auth/login", json=GOOD)  # a session on another device
    other = client.cookies.get("queueless_session")
    assert other is not None
    client.cookies.clear()
    recover(client, recovery_code=code)
    assert db.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 1  # only the new one
    client.cookies.set("queueless_session", other)
    assert client.get("/queues/auth/me").status_code == 401


# spec: QUEUE-78
def test_a_wrong_code_and_an_unknown_name_look_the_same(client: TestClient) -> None:
    signed_up(client)
    wrong = recover(client, recovery_code="0000-0000-0000-0000-0000")
    unknown = recover(client, username="nobody", recovery_code="0000-0000-0000-0000-0000")
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


# spec: QUEUE-78
def test_recovery_attempts_count_with_the_failed_sign_ins(client: TestClient) -> None:
    code = signed_up(client)
    for _ in range(3):
        client.post("/queues/auth/login", json={**GOOD, "password": "wrong-pass"})
    for _ in range(2):
        assert recover(client, recovery_code="1111-1111-1111-1111-1111").status_code == 401
    assert recover(client, recovery_code=code).status_code == 429


# spec: QUEUE-78
def test_an_account_without_a_code_cannot_be_recovered(
    db: sqlite3.Connection, client: TestClient
) -> None:
    create_user(db, "oldtimer", "password123", NOW)  # made before codes existed: no hash
    done = recover(client, username="oldtimer", recovery_code="0000-0000-0000-0000-0000")
    assert done.status_code == 401


# spec: QUEUE-78
@pytest.mark.parametrize("password", ["short12", "x" * 73])
def test_a_bad_new_password_is_refused_without_repeating_it(
    client: TestClient, password: str
) -> None:
    code = signed_up(client)
    done = recover(client, recovery_code=code, new_password=password)
    assert done.status_code == 422 and password not in done.text
    assert recover(client, recovery_code=code).status_code == 200  # the code was not used


# spec: QUEUE-78
def test_two_recoveries_with_the_same_code_at_the_same_time_give_one_success(
    db: sqlite3.Connection,
) -> None:
    from concurrent.futures import ThreadPoolExecutor

    from app.core.db import connect
    from app.modules.queues.accounts import issue_recovery_code
    from app.modules.queues.accounts import recover as recover_account

    user = create_user(db, "twice", "password123", NOW)
    assert user is not None
    code = issue_recovery_code(db, user.id)

    def attempt(_: int) -> str:
        conn = connect()
        try:
            found = recover_account(conn, "twice", code, "newpassword9", NOW)
            return found if isinstance(found, str) else "ok"
        finally:
            conn.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = sorted(pool.map(attempt, range(2)))
    assert outcomes == ["bad", "ok"]
