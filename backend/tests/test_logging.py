import json

import pytest
from fastapi.testclient import TestClient

from app.main import create_app


# spec: PLAT-1
def test_each_request_writes_one_json_line(
    client: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    client.get("/health")
    (line,) = [json.loads(row) for row in capsys.readouterr().out.splitlines() if row]
    assert line["event"] == "request" and line["method"] == "GET" and line["path"] == "/health"
    assert line["status"] == 200 and isinstance(line["duration_ms"], int)
    assert set(line) == {"time", "level", "event", "method", "path", "status", "duration_ms"}


# spec: PLAT-2
def test_the_query_of_a_request_is_never_logged(
    client: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    client.get("/health", params={"name": "Private Person"})
    assert "Private" not in capsys.readouterr().out


# spec: PLAT-3
def test_a_request_that_ends_in_an_error_is_logged_with_status_500(
    capsys: pytest.CaptureFixture[str],
) -> None:
    def boom() -> None:
        raise RuntimeError("broken")

    app = create_app()
    app.add_api_route("/boom", boom)
    answer = TestClient(app, raise_server_exceptions=False).get("/boom")
    assert answer.status_code == 500
    (line,) = [json.loads(row) for row in capsys.readouterr().out.splitlines() if row]
    assert line["event"] == "request" and line["path"] == "/boom" and line["status"] == 500
    assert set(line) == {"time", "level", "event", "method", "path", "status", "duration_ms"}


# spec: PLAT-2
def test_request_log_has_route_template_not_raw_path(
    capsys: pytest.CaptureFixture[str],
) -> None:
    marker = "Zq9PrivateMarker"

    def item(name: str) -> dict[str, str]:
        return {"name": name}

    app = create_app()
    app.add_api_route("/items/{name}", item)
    client = TestClient(app)
    assert client.get(f"/items/{marker}", params={"q": marker}).status_code == 200
    assert client.get(f"/{marker}").status_code == 404
    out = capsys.readouterr().out
    assert marker not in out
    lines = [json.loads(row) for row in out.splitlines() if row]
    assert [line["path"] for line in lines] == ["/items/{name}", "unmatched"]
