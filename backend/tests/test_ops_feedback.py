"""GET /ops/feedback: what production says back, for the watch. Its own token."""
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.db import connect
from app.core.settings import load_settings
from app.main import create_app
from app.services import errors, ops

TOKEN = "a" * 64
FEEDBACK_TOKEN = "f" * 64
URL = "/ops/feedback"


@pytest.fixture
def ops_client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("OBSERVE_ALERT_TOKEN", TOKEN)
    monkeypatch.setenv("FEEDBACK_READ_TOKEN", FEEDBACK_TOKEN)
    monkeypatch.setenv("RELEASE", "0123456789ab")
    return TestClient(create_app())


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def backups_file() -> Path:
    return Path(load_settings().database_path).parent / "backups.json"


# spec: OPS-12
@pytest.mark.parametrize("header", [{}, bearer("b" * 64), bearer(""), bearer(TOKEN),
                                    {"Authorization": f"Basic {FEEDBACK_TOKEN}"}])
def test_feedback_needs_its_token(ops_client: TestClient, header: dict[str, str]) -> None:
    assert ops_client.get(URL, headers=header).status_code == 401


# spec: OPS-13
def test_empty_setting_is_always_401(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FEEDBACK_READ_TOKEN", "")
    client = TestClient(create_app())
    for header in ({}, bearer(""), {"Authorization": "Bearer "}, bearer("x")):
        assert client.get(URL, headers=header).status_code == 401


# spec: OPS-14, OPS-15, OPS-16
def test_feedback_fields(ops_client: TestClient) -> None:
    body = ops_client.get(URL, headers=bearer(FEEDBACK_TOKEN)).json()
    assert set(body) == {"release", "last_backup_at", "last_offsite_at", "alerts",
                         "observe_heartbeat_at", "disk_free_bytes", "errors"}
    assert body["release"] == "0123456789ab"
    assert body["alerts"] == [] and body["errors"] == []
    assert body["last_backup_at"] is None and body["last_offsite_at"] is None
    assert body["observe_heartbeat_at"] is None
    assert isinstance(body["disk_free_bytes"], int) and body["disk_free_bytes"] > 0


# spec: OPS-14
def test_release_is_dev_when_not_deployed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FEEDBACK_READ_TOKEN", FEEDBACK_TOKEN)
    monkeypatch.delenv("RELEASE", raising=False)
    body = TestClient(create_app()).get(URL, headers=bearer(FEEDBACK_TOKEN)).json()
    assert body["release"] == "dev"


# spec: OPS-15
def test_feedback_backup_times_from_backups_json(ops_client: TestClient) -> None:
    backups_file().write_text(json.dumps({
        "last_backup_at": "2026-10-23T02:10:00Z", "last_offsite_at": "2026-10-23T02:20:00Z"}))
    body = ops_client.get(URL, headers=bearer(FEEDBACK_TOKEN)).json()
    assert body["last_backup_at"] == "2026-10-23T02:10:00Z"
    assert body["last_offsite_at"] == "2026-10-23T02:20:00Z"


# spec: OPS-15
@pytest.mark.parametrize("text", ["not json", "[]", '"x"', '{"last_backup_at": 5}',
                                  '{"last_backup_at": null, "last_offsite_at": ["a"]}', ""])
def test_backups_json_unreadable_gives_none(ops_client: TestClient, text: str) -> None:
    backups_file().write_text(text)
    body = ops_client.get(URL, headers=bearer(FEEDBACK_TOKEN)).json()
    assert (body["last_backup_at"], body["last_offsite_at"]) == (None, None)


# spec: OPS-15
def test_backups_json_that_is_a_folder_gives_none(ops_client: TestClient) -> None:
    backups_file().mkdir()
    body = ops_client.get(URL, headers=bearer(FEEDBACK_TOKEN)).json()
    assert (body["last_backup_at"], body["last_offsite_at"]) == (None, None)


# spec: OPS-16
def test_disk_free_bytes_is_none_on_error(
        ops_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(path: object) -> None:
        raise OSError("no")

    monkeypatch.setattr(ops.os, "statvfs", broken)
    assert ops_client.get(URL, headers=bearer(FEEDBACK_TOKEN)).json()["disk_free_bytes"] is None


# spec: OPS-18
def test_errors_are_listed_by_key(ops_client: TestClient) -> None:
    conn = connect(load_settings())
    try:
        errors.record(conn, "error:ValueError:GET /x", "0123456789ab",
                      datetime(2026, 10, 23, 1, 0, tzinfo=UTC))
        errors.record(conn, "error:ValueError:GET /x", "0123456789ab",
                      datetime(2026, 10, 23, 2, 0, tzinfo=UTC))
    finally:
        conn.close()
    (row,) = ops_client.get(URL, headers=bearer(FEEDBACK_TOKEN)).json()["errors"]
    assert row == {"key": "error:ValueError:GET /x", "count": 2,
                   "first_at": "2026-10-23T01:00:00+00:00", "last_at": "2026-10-23T02:00:00+00:00",
                   "release": "0123456789ab"}


# spec: OPS-12
def test_alert_and_feedback_tokens_are_not_interchangeable(ops_client: TestClient) -> None:
    alert = ops_client.post("/ops/alerts", json={"alert": "heartbeat"},
                            headers=bearer(FEEDBACK_TOKEN))
    assert alert.status_code == 401
    assert ops_client.get(URL, headers=bearer(TOKEN)).status_code == 401
    assert ops_client.post("/ops/alerts", json={"alert": "heartbeat"},
                           headers=bearer(TOKEN)).status_code == 204
    assert ops_client.get(URL, headers=bearer(FEEDBACK_TOKEN)).status_code == 200


# spec: OPS-12
def test_the_same_value_in_both_settings_is_still_checked_per_route(
        monkeypatch: pytest.MonkeyPatch) -> None:
    # The settings are separate. Equal values are the owner's mistake, but each route reads its own.
    monkeypatch.setenv("OBSERVE_ALERT_TOKEN", TOKEN)
    monkeypatch.setenv("FEEDBACK_READ_TOKEN", "")
    client = TestClient(create_app())
    assert client.get(URL, headers=bearer(TOKEN)).status_code == 401
    assert client.post("/ops/alerts", json={"alert": "heartbeat"},
                       headers=bearer(TOKEN)).status_code == 204
