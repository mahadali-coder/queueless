"""Two hardening points of the telemetry: host header capture, and the environment lock."""

import threading

import pytest
from fastapi.testclient import TestClient
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from app.core import telemetry as telemetry_module
from app.core.settings import without_otlp_environment
from app.main import create_app
from otlp_receiver import OtlpReceiver

SECRET = "zz-header-value-3b9e"
CAPTURE_VARIABLES = {
    "OTEL_INSTRUMENTATION_HTTP_CAPTURE_HEADERS_SERVER_REQUEST": "authorization,cookie,.*",
    "OTEL_INSTRUMENTATION_HTTP_CAPTURE_HEADERS_SERVER_RESPONSE": "set-cookie,x-zz-out,.*",
    "OTEL_INSTRUMENTATION_HTTP_CAPTURE_HEADERS_SANITIZE_FIELDS": "none-of-these",
}


# spec: TEL-21
def test_host_header_capture_settings_put_no_header_on_a_span(
        monkeypatch: pytest.MonkeyPatch) -> None:
    """The spans are read in memory, before the export rebuild: the instrumentation itself must
    not capture a header, whatever the host's environment says."""
    receiver = OtlpReceiver()
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", receiver.url)
    for name, value in CAPTURE_VARIABLES.items():
        monkeypatch.setenv(name, value)
    app = create_app()
    started = telemetry_module.current()
    assert started is not None
    memory = InMemorySpanExporter()
    started.tracer_provider.add_span_processor(SimpleSpanProcessor(memory))
    try:
        client = TestClient(app, raise_server_exceptions=False)
        answer = client.get("/health", headers={"Authorization": f"Bearer {SECRET}",
                                                "Cookie": f"session={SECRET}"})
        assert answer.status_code == 200
        spans = memory.get_finished_spans()
        assert spans, "no span was made: the test would prove nothing"
        keys = {key for span in spans for key in (span.attributes or {})}
        assert not [k for k in keys if "header" in k], keys
        assert SECRET not in repr([dict(s.attributes or {}) for s in spans])
        # The host's settings are back as they were once the instrumentation is set up.
        import os
        for name, value in CAPTURE_VARIABLES.items():
            assert os.environ[name] == value
    finally:
        started.shutdown()
        receiver.close()


# spec: TEL-21
def test_without_otlp_environment_takes_the_lock(monkeypatch: pytest.MonkeyPatch) -> None:
    """A second caller waits until the first one has put the environment back."""
    import os
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://zz.invalid")
    inside = threading.Event()
    release = threading.Event()
    seen: list[str | None] = []

    def first() -> None:
        with without_otlp_environment():
            inside.set()
            release.wait(5)

    def second() -> None:
        with without_otlp_environment():
            seen.append(os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"))

    one = threading.Thread(target=first)
    one.start()
    assert inside.wait(5)
    two = threading.Thread(target=second)
    two.start()
    two.join(0.3)
    assert two.is_alive(), "the second caller did not wait"
    release.set()
    one.join(5)
    two.join(5)
    # Without the lock the second caller would have saved nothing and restored nothing wrong
    # only by luck; with it, it never sees the variable hidden by the first.
    assert seen == [None]
    assert os.environ["OTEL_EXPORTER_OTLP_ENDPOINT"] == "http://zz.invalid"
