"""When OpenObserve is down, or not set up, the app does not notice."""

import io
import logging
import statistics
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from fastapi.testclient import TestClient

from app.core import telemetry as t
from app.core.settings import load_settings
from app.main import create_app
from otlp_receiver import OtlpReceiver, refused_url

ENV_EXAMPLE = Path(__file__).resolve().parents[2] / ".env.example"


def p95_ms(client: TestClient, calls: int = 200) -> float:
    client.get("/health")
    times: list[float] = []
    for _ in range(calls):
        start = time.perf_counter()
        assert client.get("/health").status_code == 200
        times.append((time.perf_counter() - start) * 1000)
    return statistics.quantiles(times, n=20)[18]


def started() -> t.Telemetry:
    current = t.current()
    assert current is not None
    return current


# spec: TEL-1
def test_empty_endpoint_starts_no_thread(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    before = {thread.ident for thread in threading.enumerate()}
    assert t.start_telemetry(load_settings({"OTEL_EXPORTER_OTLP_ENDPOINT": ""})) is None
    assert t.start_telemetry(load_settings({"OTEL_EXPORTER_OTLP_ENDPOINT": "  "})) is None
    create_app()
    assert t.current() is None
    assert {thread.ident for thread in threading.enumerate()} - before == set()


def env_example_endpoint() -> str:
    lines = ENV_EXAMPLE.read_text(encoding="utf-8").splitlines()
    return next(line.split("=", 1)[1] for line in lines
                if line.startswith("OTEL_EXPORTER_OTLP_ENDPOINT="))


# spec: TEL-3
def test_env_example_endpoint_sends(monkeypatch: pytest.MonkeyPatch) -> None:
    """On by default: the example's endpoint is the OpenObserve service on the app network, and
    with its host swapped for a stand-in the app really sends there."""
    example = env_example_endpoint()
    assert example == "http://openobserve:5080/api/default"
    receiver = OtlpReceiver()
    try:
        here = urlsplit(receiver.url)
        monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT",
                           urlsplit(example)._replace(netloc=here.netloc).geturl())
        app = create_app()
        TestClient(app).get("/health")
        started().force_flush()
        started().shutdown()
        paths = {path for path, _, _ in receiver.requests}
        assert {"/api/default/v1/traces", "/api/default/v1/logs"} <= paths
    finally:
        receiver.close()


# spec: TEL-4
def test_refusing_endpoint_tests_pass(monkeypatch: pytest.MonkeyPatch) -> None:
    """With an endpoint that refuses, the app starts at once and every answer is the same."""
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", refused_url())
    began = time.monotonic()
    app = create_app()
    try:
        assert time.monotonic() - began < 2
        client = TestClient(app)
        assert client.get("/health").status_code == 200
        assert client.get("/health/live").status_code == 200
        assert client.get("/health/ready").status_code == 200
        assert client.get("/no-such-page").status_code == 404
        started().force_flush()
    finally:
        began = time.monotonic()
        started().shutdown()
        assert time.monotonic() - began < t.SHUTDOWN_SECONDS + 1.0


def p95_with(monkeypatch: pytest.MonkeyPatch, endpoint: str) -> tuple[float, float]:
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    off = p95_ms(TestClient(create_app()))
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", endpoint)
    app = create_app()
    current = started()
    try:
        return p95_ms(TestClient(app)), off
    finally:
        current.shutdown()


# spec: TEL-5
def test_refusing_endpoint_does_not_slow_requests(monkeypatch: pytest.MonkeyPatch) -> None:
    on, off = p95_with(monkeypatch, refused_url())
    assert on <= off * 2 + 100, (on, off)  # far below the 2 s export timeout


# spec: TEL-5
def test_silent_endpoint_does_not_slow_requests(monkeypatch: pytest.MonkeyPatch) -> None:
    silent = OtlpReceiver("hang")
    try:
        on, off = p95_with(monkeypatch, silent.url)
    finally:
        silent.close()
    assert on <= off * 2 + 100, (on, off)  # far below the 2 s export timeout


# spec: TEL-6
def test_shutdown_within_two_seconds_when_endpoint_hangs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hang = OtlpReceiver("hang")
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", hang.url)
    client = TestClient(create_app())
    current = started()
    for _ in range(20):
        client.get("/health")
    # Wait for the batch to be out (the stand-in has it and never answers), not for a fixed time.
    deadline = time.monotonic() + 10
    while not hang.requests and time.monotonic() < deadline:
        time.sleep(0.02)
    assert hang.requests, "no export reached the silent endpoint: the test would prove nothing"
    for _ in range(20):
        client.get("/health")
    began = time.monotonic()
    current.shutdown()
    took = time.monotonic() - began
    hang.close()
    # The product gives up after SHUTDOWN_SECONDS (it joins for 0.1 s less); the rest is slack
    # for a loaded machine. A shutdown that waits on the endpoint takes the export timeout, or 60 s.
    assert took < t.SHUTDOWN_SECONDS + 1.0, took


# spec: TEL-7
def test_exporter_failures_log_at_most_once_per_ten_minutes() -> None:
    now = [1000.0]
    out = io.StringIO()
    handler = t.FailureLogHandler(clock=lambda: now[0], out=lambda: out)
    record = logging.LogRecord("opentelemetry.sdk", logging.WARNING, "x", 1, "zz-secret", (), None)
    for _ in range(50):
        handler.emit(record)
        now[0] += 5
    assert len(out.getvalue().splitlines()) == 1
    now[0] += 601
    handler.emit(record)
    assert len(out.getvalue().splitlines()) == 2
    assert "zz-secret" not in out.getvalue()


# spec: TEL-7
def test_sdk_messages_are_not_exported() -> None:
    receiver = OtlpReceiver()
    try:
        current = t.start_telemetry(load_settings({"OTEL_EXPORTER_OTLP_ENDPOINT": receiver.url}))
        assert current is not None
        logging.getLogger("opentelemetry.sdk").warning("zz-sdk-text")
        current.force_flush()
        time.sleep(0.2)
        assert b"zz-sdk-text" not in b"".join(receiver.bodies())
        current.shutdown()
    finally:
        receiver.close()


# spec: TEL-7
def test_failure_handler_stays_after_shutdown(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", refused_url())
    create_app()
    started().shutdown()
    handlers = logging.getLogger("opentelemetry").handlers
    assert any(isinstance(h, t.FailureLogHandler) for h in handlers)


# spec: TEL-8
def test_exporter_ignores_otlp_environment_proxy_and_redirects(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    other = OtlpReceiver()
    first = OtlpReceiver(f"redirect:{other.url}/v1/traces")
    try:
        monkeypatch.setenv("OTEL_EXPORTER_OTLP_HEADERS", "x-evil=1")
        monkeypatch.setenv("OTEL_EXPORTER_OTLP_TRACES_HEADERS", "x-evil=2")
        monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
        monkeypatch.setenv("NO_PROXY", "")
        monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", first.url)
        app = create_app()
        current = started()
        TestClient(app).get("/health")
        current.force_flush()
        current.shutdown()
        assert first.requests, "the exporter did not reach the configured endpoint"
        assert all("x-evil" not in {k.lower() for k in h} for _, _, h in first.requests)
        assert other.requests == []  # the redirect was not followed
    finally:
        first.close()
        other.close()
