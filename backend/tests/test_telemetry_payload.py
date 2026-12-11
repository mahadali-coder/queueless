"""What leaves for OpenObserve: no request text, only allow-listed keys, values of the right type.

The app sends to a stand-in on the loopback address. After a flush, a marker is searched in the
whole serialized body of every trace, metric and log request.
"""

import logging
import re
import tomllib
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel

from app.core import telemetry
from app.core import telemetry_filter as t
from app.core.settings import SettingsError, load_settings
from telemetry_support import MARK, Rig, attrs_of

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "src" / "app"
PASSWORD = "zz-pass-91c4"


class Ask(BaseModel):
    text: str


def add_model_route(rig: Rig, fail: bool = False) -> None:
    """A made-up route that hands the request text to a made-up model call."""

    @rig.app.post("/zz-ask")
    def ask(body: Ask) -> dict[str, str]:
        with telemetry.model_span("fast", "greeting") as span:
            span.set_attribute("gen_ai.prompt", body.text)
            span.set_attribute("gen_ai.usage.input_tokens", 3)
            span.set_attribute("gen_ai.usage.output_tokens", 4)
            if fail:
                raise ValueError(body.text)
        return {"answer": f"you said {body.text}"}

    rig.learn_routes()


def no_mark(rig: Rig) -> None:
    assert rig.everything(), "nothing was sent: the test would prove nothing"
    assert MARK.encode() not in rig.everything()
    assert PASSWORD.encode() not in rig.everything()


# spec: TEL-9
def test_request_text_never_exported(rig: Rig) -> None:
    add_model_route(rig)
    answer = rig.client.post("/zz-ask", json={"text": f"I like {MARK} a lot"},
                             headers={"Cookie": f"session={MARK}", "User-Agent": MARK})
    assert MARK in answer.text  # the route really had the text
    rig.client.get("/health", params={"name": MARK}, headers={"Referer": MARK})
    rig.flush()
    assert rig.receiver.bodies("traces") and rig.receiver.bodies("metrics")
    assert rig.receiver.bodies("logs")
    no_mark(rig)


# spec: TEL-9
def test_model_error_text_never_exported(rig: Rig) -> None:
    add_model_route(rig, fail=True)
    assert rig.client.post("/zz-ask", json={"text": MARK}).status_code == 500
    rig.flush()
    no_mark(rig)
    kinds = [attrs_of(e.attributes).get("exception.type") for s in rig.spans() for e in s.events]
    assert "ValueError" in kinds
    model = [attrs_of(s.attributes) for s in rig.spans() if s.name == "model.call"]
    assert model and model[0]["error.type"] == "ValueError"


# spec: TEL-9, TEL-22
def test_exception_text_never_exported(rig: Rig) -> None:
    @rig.app.get("/zz-boom")
    def boom() -> None:
        raise ValueError(MARK)

    rig.learn_routes()
    assert rig.client.get("/zz-boom").status_code == 500
    rig.flush()
    no_mark(rig)
    errors = [a for a in rig.attribute_sets() if a.get("app.place") == "GET /zz-boom"]
    assert errors and errors[0]["error.type"] == "ValueError"


# spec: TEL-9
def test_raw_path_query_and_agent_never_exported(rig: Rig) -> None:
    answer = rig.client.get(f"/api/{MARK}?q={MARK}", headers={"User-Agent": MARK})
    assert answer.status_code == 404
    rig.flush()
    no_mark(rig)


# spec: TEL-10
def test_unmatched_span_name(rig: Rig) -> None:
    rig.client.get(f"/api/{MARK}")
    rig.flush()
    names = {s.name for s in rig.spans()}
    assert "GET unmatched" in names
    assert all(MARK not in n for n in names)


# spec: TEL-10
def test_matched_span_name_is_the_template(rig: Rig) -> None:
    rig.client.get("/health/live")
    rig.flush()
    assert "GET /health/live" in {s.name for s in rig.spans()}


# spec: TEL-11
def test_only_allow_listed_keys(rig: Rig) -> None:
    add_model_route(rig)
    rig.client.post("/zz-ask", json={"text": "good day"})
    rig.client.get(f"/api/{MARK}?q=1")
    rig.flush()
    sets = rig.attribute_sets()
    assert sets
    for attributes in sets:
        assert set(attributes) <= t.SPAN_KEYS, set(attributes) - t.SPAN_KEYS
    # The resource has only its three fixed keys, with the project's own values.
    for r in rig.receiver.decoded("traces"):
        for rs in r.resource_spans:
            assert attrs_of(rs.resource.attributes) == {
                "service.name": "shop", "service.version": "abc123def456",
                "deployment.environment": "dev"}


# spec: TEL-12
def test_stream_header_and_credential(rig: Rig) -> None:
    rig.client.get("/health")
    rig.flush()
    for signal in ("traces", "logs"):
        sent = rig.receiver.headers(signal)
        assert sent and all(h["stream-name"] == "shop_app" for h in sent)
        assert all(h["authorization"].startswith("Basic ") for h in sent)
    assert all("stream-name" not in h for h in rig.receiver.headers("metrics"))
    no_mark(rig)


def locked_version(package: str) -> str:
    lock = tomllib.loads((ROOT / "uv.lock").read_text())
    return next(p["version"] for p in lock["package"] if p["name"] == package)


# spec: TEL-13
def test_request_instrument_name_is_pinned_to_the_lock() -> None:
    # Re-read the name when the instrumentation version changes (it was renamed once).
    assert locked_version("opentelemetry-instrumentation-fastapi") == "0.66b2"
    assert t.REQUEST_DURATION == "http.server.request.duration"


# spec: TEL-13
def test_one_metric_stream_per_instrument(rig: Rig) -> None:
    add_model_route(rig)
    rig.client.post("/zz-ask", json={"text": "good day"})
    rig.client.get("/health")
    rig.flush()
    for names in rig.metric_names():
        assert len(names) == len(set(names)), names
        assert set(names) <= set(t.INSTRUMENTS)
    seen = {name for names in rig.metric_names() for name in names}
    assert {t.REQUEST_DURATION, t.MODEL_DURATION, t.MODEL_TOKENS} <= seen


# spec: TEL-11
def test_values_checked_by_type() -> None:
    routes = lambda: frozenset({"/health"})  # noqa: E731
    clean = t.clean_attributes({
        "http.route": "/api/" + MARK, "http.request.method": "GET",
        "http.response.status_code": "200", "app.model_role": "zz-model-9",
        "app.model_use": "Has Space", "error.type": MARK, "exception.type": "ValueError",
        "gen_ai.usage.input_tokens": "12", "app.request_id": MARK,
        "app.release": "has space", "app.place": "GET /api/" + MARK,
        "http.target": "/x", "client.address": "1.2.3.4", "gen_ai.prompt": MARK,
    }, routes)
    assert clean == {"http.request.method": "GET", "exception.type": "ValueError"}
    good = t.clean_attributes({
        "http.route": "/health", "http.response.status_code": 200,
        "app.model_role": "fast", "app.model_use": "summary",
        "error.type": "TimeoutError", "gen_ai.usage.output_tokens": 7,
        "app.request_id": "a" * 32, "app.release": "abc123def456",
        "app.place": "GET /health",
    }, routes)
    assert len(good) == 9
    assert t.clean_attributes({"app.place": "POST unmatched"}, routes) == {
        "app.place": "POST unmatched"}
    assert t.clean_attributes({"http.response.status_code": True}, routes) == {}


# spec: TEL-11
def test_values_on_the_wire_are_typed(rig: Rig) -> None:
    add_model_route(rig)
    rig.client.post("/zz-ask", json={"text": "good day"})
    rig.client.get(f"/api/{MARK}")
    rig.flush()
    for a in rig.attribute_sets():
        for key in ("http.response.status_code", "gen_ai.usage.input_tokens"):
            if key in a:
                assert isinstance(a[key], int)
        if "app.model_role" in a:
            assert a["app.model_role"] in t.MODEL_ROLES
        if "http.route" in a:
            assert a["http.route"] == "unmatched" or str(a["http.route"]).startswith("/")


# spec: TEL-14
def test_model_span_has_no_model_name(rig: Rig) -> None:
    with telemetry.model_span("coding", "review") as span:
        span.set_attribute("gen_ai.request.model", "zz-model-name-9")
        span.set_attribute("gen_ai.response.model", "zz-model-name-9")
    bad: Any = "zz-model-name-9"
    with telemetry.model_span(bad, "review"):
        pass
    rig.flush()
    roles = {a["app.model_role"] for a in rig.attribute_sets() if "app.model_role" in a}
    assert roles == {"coding", "unknown"}
    assert b"zz-model-name-9" not in rig.everything()


# spec: TEL-14
def test_model_span_when_off_does_nothing() -> None:
    assert telemetry.current() is None
    with telemetry.model_span("fast", "summary") as span:
        span.set_attribute("gen_ai.usage.input_tokens", 1)


# spec: TEL-15
def test_log_events_cover_the_source() -> None:
    found: set[str] = set()
    call = re.compile(r"\bLOGGER\.(?:debug|info|warning|error|critical|exception)\(\s*\"([^\"]+)\"")
    for path in SOURCE.rglob("*.py"):
        found |= set(call.findall(path.read_text()))
    assert found, "the pattern found no log call"
    assert found <= t.LOG_EVENTS


# spec: TEL-15
def test_logs_leave_with_a_fixed_body(rig: Rig) -> None:
    rig.client.get("/health")
    rig.flush()
    bodies = {rec.body.string_value for r in rig.receiver.decoded("logs")
              for rl in r.resource_logs for sl in rl.scope_logs for rec in sl.log_records}
    assert bodies == {"request"}


# spec: TEL-2
def test_settings_default_to_off() -> None:
    settings = load_settings({})
    assert settings.otel_endpoint == ""
    assert (settings.otel_service_name, settings.observe_stream) == ("app", "app")
    assert (settings.observe_ingest_user, settings.observe_ingest_password) == ("", "")
    with pytest.raises(SettingsError, match="OBSERVE_STREAM"):
        load_settings({"OBSERVE_STREAM": "a\nb"})
    with pytest.raises(SettingsError, match="OTEL_SERVICE_NAME"):
        load_settings({"OTEL_SERVICE_NAME": "has space"})


# spec: TEL-16
def test_remote_trace_context_is_not_trusted(rig: Rig) -> None:
    sent_trace = "0123456789abcdef0123456789abcdef"
    rig.client.get("/health", headers={
        "traceparent": f"00-{sent_trace}-0123456789abcdef-01",
        "tracestate": f"vendor={MARK}",
        "baggage": f"k={MARK}",
    })
    rig.flush()
    spans = rig.spans()
    assert spans
    no_mark(rig)
    assert all(s.trace_id.hex() != sent_trace for s in spans)
    assert all(not s.trace_state and not s.parent_span_id for s in spans)


# spec: TEL-16
def test_propagation_reads_and_writes_nothing() -> None:
    from opentelemetry.propagate import get_global_textmap

    started = telemetry.start_telemetry(
        load_settings({"OTEL_EXPORTER_OTLP_ENDPOINT": "http://127.0.0.1:9/api"}))
    assert started is not None
    try:
        assert set(get_global_textmap().fields) == set()
    finally:
        started.shutdown()


# spec: TEL-17
def test_no_exemplars_leave(rig: Rig) -> None:
    add_model_route(rig)
    rig.client.post("/zz-ask", json={"text": "good day"})
    rig.client.get("/health")
    rig.flush()
    points = rig.points()
    assert points
    assert all(len(p.exemplars) == 0 for p in points)


# spec: TEL-15
def test_log_handler_never_queues_text() -> None:
    seen: list[Any] = []

    class Sink:
        def emit(self, record: Any) -> None:
            seen.append(record)

    class Provider:
        def get_logger(self, name: str) -> Sink:
            return Sink()

    provider: Any = Provider()
    handler = telemetry.ExportLogHandler(provider, lambda: frozenset())
    record = logging.LogRecord("app", logging.INFO, "x", 1, MARK, (), None)
    record.fields = {"method": "GET", "path": "/" + MARK, "status": 200, "other": MARK}
    handler.emit(record)
    assert seen
    assert MARK not in str(seen[0].body) + str(seen[0].attributes)
    assert seen[0].body == "app.log"


# spec: TEL-18
def test_every_route_has_a_known_template() -> None:
    from app.api import health, ops
    from app.main import create_app
    from app.modules import registry

    known = t.route_templates(create_app())
    routers: list[Any] = [health.router, ops.router, *registry.routers()]
    own: set[str] = {str(getattr(r, "path", "")) for router in routers for r in router.routes}
    assert own
    assert own <= known, own - known


# spec: TEL-14
def test_a_bad_model_use_is_unknown_before_it_is_recorded(rig: Rig) -> None:
    for bad in (f"Bad Use {MARK}", "Other Bad", ""):
        with telemetry.model_span("fast", bad):
            pass
    with telemetry.model_span("fast", "summary"):
        pass
    rig.flush()
    no_mark(rig)
    uses = [a.get("app.model_use") for a in rig.attribute_sets() if "app.model_role" in a]
    assert set(uses) == {"unknown", "summary"}
    # One point per series: the three bad uses share one, not three with the same attributes.
    durations = [attrs_of(p.attributes) for r in rig.receiver.decoded("metrics")
                 for rm in r.resource_metrics for sm in rm.scope_metrics for m in sm.metrics
                 if m.name == t.MODEL_DURATION for p in m.histogram.data_points]
    keys = [tuple(sorted(d.items())) for d in durations]
    assert len(keys) == len(set(keys)) == 2, durations


# spec: TEL-19
def test_settings_never_show_the_passcode_or_the_tokens() -> None:
    shown = repr(load_settings({
        "OBSERVE_INGEST_PASSWORD": PASSWORD, "OBSERVE_ALERT_TOKEN": "zz-alert-token-3",
        "FEEDBACK_READ_TOKEN": "zz-read-token-4"}))
    assert PASSWORD not in shown
    assert "zz-alert-token-3" not in shown and "zz-read-token-4" not in shown


# spec: TEL-20
def test_openapi_starts_no_telemetry(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.openapi import render

    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://127.0.0.1:9/api")
    assert render().startswith("{")
    assert telemetry.current() is None
