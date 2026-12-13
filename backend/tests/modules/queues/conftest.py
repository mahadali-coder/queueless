import sqlite3
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.core.db import connect


@pytest.fixture
def db(client: TestClient) -> Iterator[sqlite3.Connection]:
    """This test's database, already migrated by the `client` fixture."""
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()


@pytest.fixture(autouse=True)
def plain_cookies(monkeypatch: pytest.MonkeyPatch) -> None:
    """The test client speaks http, and a Secure cookie is never sent back over http."""
    monkeypatch.setenv("COOKIE_SECURE", "false")


@pytest.fixture
def member(client: TestClient) -> TestClient:
    """The client, signed up and signed in as `tester` (the cookie stays in the client)."""
    body = {"username": "tester", "password": "password123"}
    done = client.post("/queues/auth/signup", json=body)
    assert done.status_code == 201
    return client
