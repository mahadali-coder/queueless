"""POST /ops/alerts: the route the log tool's alerts call. The order is size (413), token (401,
not counted), then the name."""
import hmac
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.db import connect
from app.core.settings import load_settings
from app.main import create_app
from app.services import ops

TOKEN = "a" * 64
FEEDBACK_TOKEN = "f" * 64
URL = "/ops/alerts"
# The alerts of the log tool, OpenObserve (plan 8d, Task 12). The closed list equals their names.
ALERTS_YAML = Path(__file__).resolve().parents[2] / "deploy" / "observe" / "alerts.yaml"


@pytest.fixture
def ops_client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("OBSERVE_ALERT_TOKEN", TOKEN)
    monkeypatch.setenv("FEEDBACK_READ_TOKEN", FEEDBACK_TOKEN)
    return TestClient(create_app())


def bearer(token: str = TOKEN) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def stored() -> dict[str, int]:
    conn = connect(load_settings())
    try:
        return {str(r["name"]): int(r["count"])
                for r in conn.execute("SELECT name, count FROM observe_alerts")}
    finally:
        conn.close()


def feedback(client: TestClient) -> dict[str, object]:
    answer = client.get("/ops/feedback", headers=bearer(FEEDBACK_TOKEN))
    assert answer.status_code == 200
    return answer.json()


# spec: OPS-1
def test_size_limit_before_token(ops_client: TestClient) -> None:
    answer = ops_client.post(URL, content=b"x" * 2048)
    assert answer.status_code == 413
    assert stored() == {}


# spec: OPS-1
def test_size_limit_when_the_length_is_not_told(ops_client: TestClient) -> None:
    def chunks():  # no Content-Length: the body is read past 1024 bytes and stopped
        yield b"x" * 700
        yield b"x" * 700

    answer = ops_client.post(URL, content=chunks())
    assert answer.status_code == 413
    assert stored() == {}


# spec: OPS-2
@pytest.mark.parametrize("token", [None, "b" * 64, ""])
def test_wrong_token_is_401_and_not_counted(
        ops_client: TestClient, monkeypatch: pytest.MonkeyPatch, token: str | None) -> None:
    headers = {} if token is None else bearer(token)
    answer = ops_client.post(URL, json={"alert": "heartbeat"}, headers=headers)
    assert answer.status_code == 401
    assert stored() == {}


# spec: OPS-3
def test_empty_setting_is_always_401(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OBSERVE_ALERT_TOKEN", "")
    client = TestClient(create_app())
    for header in (bearer(), bearer(""), {"Authorization": "Bearer "},
                   {"Authorization": "Bearer"}, {}):
        refused = client.post(URL, json={"alert": "heartbeat"}, headers=header)
        assert refused.status_code == 401
    assert stored() == {}


# spec: OPS-2
def test_other_scheme_is_401(ops_client: TestClient) -> None:
    answer = ops_client.post(URL, json={"alert": "heartbeat"},
                             headers={"Authorization": f"Basic {TOKEN}"})
    assert answer.status_code == 401


# spec: OPS-4
def test_token_compared_in_constant_time(
        ops_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[int] = []
    real = hmac.compare_digest

    def spy(a: bytes, b: bytes) -> bool:
        seen.append(1)
        return real(a, b)

    monkeypatch.setattr(hmac, "compare_digest", spy)
    ops_client.post(URL, json={"alert": "heartbeat"}, headers=bearer("b" * 64))
    assert seen


# spec: OPS-5, OPS-6
def test_known_name_is_counted_with_backend_time(
        ops_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ops, "now", lambda: "2026-10-23T10:00:00Z")
    with_time = ops_client.post(
        URL, json={"alert": "slow-request", "at": "2020-01-01T00:00:00Z"}, headers=bearer())
    assert (with_time.status_code, stored()) == (400, {"unknown-alert": 1})
    first = ops_client.post(URL, json={"alert": "slow-request"}, headers=bearer())
    assert first.status_code == 204
    monkeypatch.setattr(ops, "now", lambda: "2026-10-23T11:00:00Z")
    assert ops_client.post(URL, json={"alert": "slow-request"}, headers=bearer()).status_code == 204
    assert stored()["slow-request"] == 2
    rows = feedback(ops_client)["alerts"]
    (row,) = [r for r in rows if r["name"] == "slow-request"]  # type: ignore[attr-defined]
    assert (row["count"], row["first_at"], row["last_at"]) == (
        2, "2026-10-23T10:00:00Z", "2026-10-23T11:00:00Z")


# spec: OPS-6
@pytest.mark.parametrize("body", [b'{"alert": "nonsense"}', b"not json", b'["heartbeat"]',
                                  b'{"alert": 5}', b'{"alert": "unknown-alert"}', b""])
def test_other_name_is_unknown_alert(ops_client: TestClient, body: bytes) -> None:
    answer = ops_client.post(URL, content=body, headers=bearer())
    assert answer.status_code == 400
    assert stored() == {"unknown-alert": 1}


def alerts_yaml_names() -> set[str]:
    return set(re.findall(r"^- name: ([\w-]+)$", ALERTS_YAML.read_text("utf-8"), re.M))


# spec: OPS-7
def test_closed_list_equals_alerts_yaml_plus_unknown_alert() -> None:
    names = alerts_yaml_names()
    assert names == {"heartbeat", "no-data", "slow-request", "model-errors"}
    assert ops.OBSERVE_ALERTS == frozenset(names | {"unknown-alert"})


# spec: OPS-17
def test_heartbeat_sets_observe_heartbeat_at(
        ops_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    assert feedback(ops_client)["observe_heartbeat_at"] is None
    monkeypatch.setattr(ops, "now", lambda: "2026-10-23T09:30:00Z")
    assert ops_client.post(URL, json={"alert": "heartbeat"}, headers=bearer()).status_code == 204
    assert feedback(ops_client)["observe_heartbeat_at"] == "2026-10-23T09:30:00Z"


# spec: OPS-11
def test_alert_rows_are_not_errors(ops_client: TestClient) -> None:
    for body in ({"alert": "no-data"}, {"alert": "other"}):
        ops_client.post(URL, json=body, headers=bearer())
    ops_client.post(URL, content=b"x" * 2048)
    ops_client.post(URL, json={"alert": "no-data"}, headers=bearer("b" * 64))
    assert feedback(ops_client)["errors"] == []


# spec: OPS-8
def test_alert_route_refuses_proxied_requests(ops_client: TestClient) -> None:
    # `make proxy-check` finds spellings (%61lerts, %2F) that pass the frontend proxy; the proxy
    # adds this header, the log tool's own call does not.
    answer = ops_client.post(URL, json={"alert": "heartbeat"},
                             headers={**bearer(), "X-Forwarded-Host": "example.test"})
    assert answer.status_code == 404
    assert stored() == {}


# spec: OPS-8
def test_proxied_request_over_2kb_is_404_not_413(ops_client: TestClient) -> None:
    # The guard comes before the size check: a proxied big request is refused as 404.
    answer = ops_client.post(URL, content=b"x" * 2048, headers={"X-Forwarded-Host": "example.test"})
    assert answer.status_code == 404
    assert stored() == {}


# spec: OPS-10
def test_no_token_is_written_to_the_log(
        ops_client: TestClient, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level("DEBUG")
    ops_client.post(URL, json={"alert": "heartbeat"}, headers=bearer())
    ops_client.post(URL, json={"alert": "heartbeat"}, headers=bearer("c" * 64))
    ops_client.get("/ops/feedback", headers=bearer(FEEDBACK_TOKEN))
    ops_client.get("/ops/feedback", headers=bearer("d" * 64))
    text = caplog.text + "".join(str(r.__dict__) for r in caplog.records)
    for secret in (TOKEN, FEEDBACK_TOKEN, "c" * 64, "d" * 64):
        assert secret not in text
