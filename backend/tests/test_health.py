import socket
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api import health as health_module
from app.core import db
from app.core.settings import load_settings
from app.main import create_app


# spec: HEALTH-1
def test_health_says_ok(client: TestClient) -> None:
    answer = client.get("/health")
    assert answer.status_code == 200
    assert answer.json() == {"status": "ok", "release": "dev"}


# spec: HEALTH-1
def test_health_is_live(client: TestClient) -> None:
    assert client.get("/health").json() == client.get("/health/live").json()


# spec: HEALTH-2
def test_live_names_the_release(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RELEASE", "abc123def456")
    answer = TestClient(create_app()).get("/health/live")
    assert answer.status_code == 200
    assert answer.json() == {"status": "ok", "release": "abc123def456"}
    monkeypatch.delenv("RELEASE")
    assert TestClient(create_app()).get("/health/live").json()["release"] == "dev"


# spec: HEALTH-3
def test_ready_ok(client: TestClient) -> None:
    answer = client.get("/health/ready")
    assert answer.status_code == 200
    assert answer.json() == {
        "status": "ok",
        "release": "dev",
        "checks": {"database": "ok", "migrations": "ok"},
    }


# spec: HEALTH-4
def test_ready_503_when_the_database_file_is_missing(client: TestClient) -> None:
    path = Path(load_settings().database_path)
    path.unlink()
    answer = client.get("/health/ready")
    assert answer.status_code == 503
    body = answer.json()
    assert body["status"] == "failed"
    assert body["checks"] == {"database": "failed", "migrations": "failed"}
    assert not path.exists()  # the check never makes the file


# spec: HEALTH-6
def test_ready_503_when_the_database_hangs(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def hang(settings: object) -> None:
        time.sleep(5)

    monkeypatch.setattr(health_module, "open_existing", hang)
    start = time.monotonic()
    answer = client.get("/health/ready")
    assert time.monotonic() - start < 4
    assert answer.status_code == 503
    assert answer.json()["checks"] == {"database": "failed", "migrations": "failed"}


# spec: HEALTH-5
def test_ready_503_when_a_migration_is_pending(client: TestClient) -> None:
    conn = db.open_existing(load_settings())
    try:
        conn.execute("DELETE FROM schema_migrations")
    finally:
        conn.close()
    answer = client.get("/health/ready")
    assert answer.status_code == 503
    body = answer.json()
    assert body["status"] == "failed"
    assert body["checks"] == {"database": "ok", "migrations": "failed"}


# spec: HEALTH-7
def test_ready_makes_no_outside_call(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("an outside call was made")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    assert client.get("/health/ready").status_code == 200


# spec: HEALTH-6
def test_ready_hung_pending_is_503_in_time(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def slow(*args: object, **kwargs: object) -> list[int]:
        time.sleep(5)
        return []

    monkeypatch.setattr(health_module, "pending", slow)
    start = time.monotonic()
    answer = client.get("/health/ready")
    assert time.monotonic() - start < 4
    assert answer.status_code == 503
    assert answer.json()["checks"] == {"database": "failed", "migrations": "failed"}
