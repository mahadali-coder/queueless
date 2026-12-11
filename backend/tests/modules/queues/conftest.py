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
