import json
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.db import connect
from app.core.migrations import MIGRATIONS, apply, expand_only_problems, load
from app.core.settings import load_settings
from app.main import create_app
from app.services import errors

NOW = datetime(2026, 1, 5, 12, 0, tzinfo=UTC)
FIXED_BODY = {"detail": "Internal Server Error"}


def app_with_routes() -> TestClient:
    def boom() -> None:
        raise IndexError("list index out of range")

    def item(name: str) -> None:
        raise ValueError(f"bad {name}")

    app = create_app()
    app.add_api_route("/boom", boom)
    app.add_api_route("/items/{name}", item)
    app.add_api_route("/echo", boom, methods=["POST"])
    return TestClient(app, raise_server_exceptions=False)


def rows() -> list[errors.ErrorRow]:
    conn = connect(load_settings())
    try:
        return errors.rows_since(conn, NOW - timedelta(days=3650))
    finally:
        conn.close()


# spec: ERR-1, ERR-2
def test_error_counted_by_key() -> None:
    client = app_with_routes()
    first = client.get("/boom")
    second = client.get("/boom")
    assert first.status_code == second.status_code == 500
    assert first.json() == second.json() == FIXED_BODY
    (row,) = rows()
    assert row.key == "error:IndexError:GET /boom"
    assert row.count == 2
    assert row.first_at <= row.last_at


# spec: ERR-3
def test_key_has_route_template_not_path_values() -> None:
    marker = "Zq9PathMarker"
    client = app_with_routes()
    client.get(f"/items/{marker}")
    client.get("/items/other")
    (row,) = rows()
    assert row.key == "error:ValueError:GET /items/{name}" and row.count == 2
    assert marker not in row.key
    assert errors.error_key(KeyError("x"), "GET", None) == "error:KeyError:GET unmatched"
    long = type("E" * 300, (Exception,), {})
    assert len(errors.error_key(long(), "POST", "/a" * 200)) <= 200


# spec: ERR-4
def test_message_and_request_text_never_stored() -> None:
    mark = "MARK-7f3a91"

    def leak() -> None:
        raise RuntimeError(f"message {mark}")

    app = create_app()
    app.add_api_route("/leak", leak, methods=["POST"])
    client = TestClient(app, raise_server_exceptions=False)
    answer = client.post(f"/leak?q={mark}", content=f'{{"text": "{mark}"}}', headers={
        "content-type": "application/json", "x-note": mark})
    assert answer.status_code == 500 and mark not in answer.text
    settings = load_settings()
    conn = connect(settings)
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.close()
    for path in Path(settings.database_path).parent.iterdir():
        assert mark.encode() not in path.read_bytes(), path.name
    (row,) = rows()
    assert row.key == "error:RuntimeError:POST /leak"


# spec: ERR-5
def test_record_failure_keeps_the_500(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fail(*args: object, **kwargs: object) -> None:
        raise sqlite3.OperationalError("disk is full")

    monkeypatch.setattr(errors, "record", fail)
    client = app_with_routes()
    first = client.get("/boom")
    second = client.get("/boom")
    assert first.status_code == second.status_code == 500
    assert first.json() == second.json() == FIXED_BODY
    lines = [json.loads(row) for row in capsys.readouterr().out.splitlines() if row]
    logged = [line for line in lines if line["event"] == "error_not_recorded"]
    assert [line["key"] for line in logged] == ["error:IndexError:GET /boom"]
    assert "disk is full" not in json.dumps(logged)


# spec: ERR-5
def test_connect_failure_keeps_the_500(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    client = app_with_routes()

    def no_connection(*args: object, **kwargs: object) -> None:
        raise RuntimeError("cannot open")

    monkeypatch.setattr("app.main.connect", no_connection)
    answer = client.get("/boom")
    assert answer.status_code == 500 and answer.json() == FIXED_BODY
    out = capsys.readouterr().out
    assert "error_not_recorded" in out and "cannot open" not in out


# spec: ERR-6
def test_migration_is_expand_only(tmp_path: Path) -> None:
    (migration,) = [m for m in load() if m.name == "0003_app_errors.sql"]
    assert expand_only_problems(migration) == [] and migration.contract is None
    assert (MIGRATIONS / "0003_app_errors.sql").is_file()
    conn = sqlite3.connect(tmp_path / "a.db", isolation_level=None)
    apply(conn, load())
    columns = [row[1] for row in conn.execute("PRAGMA table_info(app_errors)")]
    conn.close()
    assert columns == ["key", "count", "first_at", "last_at", "release"]


# spec: ERR-2, ERR-7
def test_rows_since_filters_by_last_time() -> None:
    create_app()  # applies the migrations
    conn = connect(load_settings())
    errors.record(conn, "error:A:GET /a", "r1", NOW - timedelta(hours=5))
    errors.record(conn, "error:B:GET /b", "r1", NOW)
    errors.record(conn, "error:B:GET /b", "r2", NOW + timedelta(minutes=1))
    found = errors.rows_since(conn, NOW - timedelta(hours=1))
    conn.close()
    assert [(r.key, r.count, r.release) for r in found] == [("error:B:GET /b", 2, "r2")]
    assert found[0].first_at < found[0].last_at
