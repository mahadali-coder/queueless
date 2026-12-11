"""Traces, metrics and logs to OpenObserve, with no request text (docs/guides/data-rules.md).

Text leaves a span by more than its attribute keys (its name, its status description, its events,
its links, the resource), so the redaction sits where every exported item passes: wrapping
exporters (core/telemetry_filter.py) build a clean copy of each span, log record and metric before
the real exporter sees it. Only the keys of SPAN_KEYS get through, and each value is checked.

The app never waits for OpenObserve: batch processors with bounded queues, a 2 second export
timeout, no check at start, a shutdown that gives up after 2 seconds. An empty endpoint means
off: nothing is started, not even a thread.

A project's model calls go in `model_span(role, use)`: the role (`fast`, `coding` or `unknown`,
never a model name), a short word for the use, and token counts. Never a prompt or an answer.
"""

import base64
import contextlib
import json
import logging
import sys
import threading
import time
import uuid
import warnings
from collections.abc import Callable, Generator, Mapping
from dataclasses import dataclass, field
from typing import Any, Literal, TextIO

import requests
from opentelemetry import trace as trace_api
from opentelemetry._logs import LogRecord as SdkLogRecord
from opentelemetry._logs import SeverityNumber
from opentelemetry.context import Context, get_current
from opentelemetry.exporter.otlp.proto.http import Compression
from opentelemetry.exporter.otlp.proto.http._log_exporter import OTLPLogExporter
from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.propagate import set_global_textmap
from opentelemetry.propagators.textmap import (
    CarrierT,
    Getter,
    Setter,
    TextMapPropagator,
    default_getter,
    default_setter,
)
from opentelemetry.sdk._logs import LoggerProvider
from opentelemetry.sdk._logs.export import BatchLogRecordProcessor, LogRecordExporter
from opentelemetry.sdk.metrics import AlwaysOffExemplarFilter, MeterProvider
from opentelemetry.sdk.metrics.export import MetricExporter, PeriodicExportingMetricReader
from opentelemetry.sdk.metrics.view import View
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter

from app.core.logging import LOGGER
from app.core.settings import (
    Settings,
    use_new_http_names,
    without_header_capture_environment,
    without_otlp_environment,
)
from app.core.telemetry_filter import (
    DEFAULT_SERVICE,
    ERRORS,
    LOG_EVENTS,
    LOG_FIELD_KEYS,
    MODEL_DURATION,
    MODEL_ROLES,
    MODEL_TOKENS,
    MODEL_USE,
    PLAIN,
    REQUEST_DURATION,
    AllowListLogExporter,
    AllowListMetricExporter,
    AllowListSpanExporter,
    clean_attributes,
    route_templates,
)

EXPORT_TIMEOUT_SECONDS = 2
QUEUE_SIZE = 2048
SHUTDOWN_SECONDS = 2
FAILURE_LOG_SECONDS = 600
VIEW_KEYS = {
    MODEL_DURATION: ["app.model_use", "app.model_role", "error.type"],
    MODEL_TOKENS: ["app.model_use", "app.model_role"],
    ERRORS: ["error.type", "app.place"],
    REQUEST_DURATION: ["http.route", "http.request.method", "http.response.status_code"],
}


class NoPropagation(TextMapPropagator):
    """Reads nothing from a request and writes nothing to one: no remote parent, no trace
    state, no baggage."""

    def extract(self, carrier: CarrierT, context: Context | None = None,
                getter: Getter[CarrierT] = default_getter) -> Context:
        return context if context is not None else get_current()

    def inject(self, carrier: CarrierT, context: Context | None = None,
               setter: Setter[CarrierT] = default_setter) -> None:
        return None

    @property
    def fields(self) -> set[str]:
        return set()


class FailureLogHandler(logging.Handler):
    """The SDK's own messages go to the container log only: one fixed line per interval, with
    no message text. They are never exported (this handler is not the exporting one)."""

    def __init__(self, interval: float = FAILURE_LOG_SECONDS,
                 clock: Callable[[], float] = time.monotonic,
                 out: Callable[[], TextIO] | None = None) -> None:
        super().__init__(level=logging.WARNING)
        self._interval = interval
        self._clock = clock
        self._out = out or (lambda: sys.stdout)
        self._last: float | None = None
        self._lock = threading.Lock()

    def emit(self, record: logging.LogRecord) -> None:
        with self._lock:
            now = self._clock()
            if self._last is not None and now - self._last < self._interval:
                return
            self._last = now
        stream = self._out()
        stream.write(json.dumps({"level": "warning", "event": "telemetry_export_problem"}) + "\n")
        stream.flush()


class ExportLogHandler(logging.Handler):
    """Hands the app's own log records to the SDK's logger. Only a fixed event name and checked
    fields go in: the text of a record never enters the SDK's queue."""

    def __init__(self, provider: LoggerProvider, routes: Callable[[], frozenset[str]]) -> None:
        super().__init__()
        self._logger = provider.get_logger(DEFAULT_SERVICE)
        self._routes = routes

    def emit(self, record: logging.LogRecord) -> None:
        try:
            fields = getattr(record, "fields", {})
            wanted = {LOG_FIELD_KEYS[k]: v for k, v in fields.items() if k in LOG_FIELD_KEYS}
            body = record.msg if isinstance(record.msg, str) and record.msg in LOG_EVENTS \
                else "app.log"
            number = {"DEBUG": SeverityNumber.DEBUG, "INFO": SeverityNumber.INFO,
                      "WARNING": SeverityNumber.WARN, "ERROR": SeverityNumber.ERROR,
                      }.get(record.levelname, SeverityNumber.FATAL)
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                self._logger.emit(SdkLogRecord(
                    timestamp=int(record.created * 1e9),
                    severity_text=record.levelname, severity_number=number,
                    body=body, attributes=clean_attributes(wanted, self._routes), context=None,
                ))
        except Exception:  # noqa: BLE001 - a log line must never fail a request
            pass


@dataclass
class TestExporters:
    """For tests: send without compression, flush often, or swap the inner exporters."""

    __test__ = False  # not a test class, whatever pytest thinks of the name
    compress: bool = False
    metric_interval_ms: int = 60_000
    span: SpanExporter | None = None
    metric: MetricExporter | None = None
    log: LogRecordExporter | None = None


@dataclass
class Telemetry:
    settings: Settings
    tracer_provider: TracerProvider
    meter_provider: MeterProvider
    logger_provider: LoggerProvider
    log_handler: logging.Handler
    routes: set[str] = field(default_factory=lambda: set[str]())
    instruments: dict[str, Any] = field(default_factory=lambda: dict[str, Any]())
    instrumented: list[Any] = field(default_factory=lambda: list[Any]())

    def known_routes(self) -> frozenset[str]:
        return frozenset(self.routes)

    def instrument(self, app: Any) -> None:
        """Instrument the FastAPI app. Call it last, once all routers are included: it builds the
        middleware stack, so no middleware or exception handler may be added after it (a late
        handler would be ignored without a word)."""
        self.routes |= route_templates(app)
        # Imported here, after start_telemetry set the setting that the instrumentation reads
        # once, at import.
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

        release = self.settings.release if PLAIN.match(self.settings.release) else "dev"

        def on_request(span: trace_api.Span, scope: Mapping[str, Any]) -> None:
            if span.is_recording():
                span.set_attribute("app.request_id", uuid.uuid4().hex)
                span.set_attribute("app.release", release)

        # The instrumentation reads the header settings from the environment when it builds its
        # middleware, and an empty list below counts as "not given". Starlette builds the stack
        # at the first request, so it is built here, with those variables hidden.
        with without_header_capture_environment():
            FastAPIInstrumentor.instrument_app(
                app, tracer_provider=self.tracer_provider, meter_provider=self.meter_provider,
                server_request_hook=on_request,
                http_capture_headers_server_request=[], http_capture_headers_server_response=[],
                exclude_spans=["receive", "send"],
            )
            app.middleware_stack = app.build_middleware_stack()
        self.instrumented.append(app)

    def force_flush(self) -> None:
        self.tracer_provider.force_flush(2000)
        self.logger_provider.force_flush(2000)
        self.meter_provider.force_flush(2000)

    def shutdown(self) -> None:
        """At most SHUTDOWN_SECONDS, whatever the endpoint does."""
        global _current
        if _current is self:
            _current = None
        LOGGER.removeHandler(self.log_handler)
        for app in self.instrumented:
            with contextlib.suppress(Exception):
                from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

                FastAPIInstrumentor.uninstrument_app(app)
        self.instrumented.clear()

        def stop() -> None:
            for provider in (self.tracer_provider, self.logger_provider, self.meter_provider):
                with contextlib.suppress(Exception):
                    provider.shutdown()

        worker = threading.Thread(target=stop, daemon=True, name="telemetry-shutdown")
        worker.start()
        worker.join(SHUTDOWN_SECONDS - 0.1)  # the call itself stays under the 2 s
        # The failure handler stays: an export thread may still be running, and the SDK must
        # never fall back to printing its own messages.


_current: Telemetry | None = None


def current() -> Telemetry | None:
    return _current


def _headers(settings: Settings, stream: bool) -> dict[str, str]:
    headers: dict[str, str] = {}
    if settings.observe_ingest_user and settings.observe_ingest_password:
        raw = f"{settings.observe_ingest_user}:{settings.observe_ingest_password}".encode()
        headers["Authorization"] = "Basic " + base64.b64encode(raw).decode()
    if stream:
        headers["stream-name"] = settings.observe_stream
    return headers


def _session() -> requests.Session:
    """Reaches only the endpoint it is given: no proxy or .netrc from the environment, and a
    redirect is an error, not a new place to send telemetry."""
    made = requests.Session()
    made.trust_env = False
    made.max_redirects = 0
    return made


def _quiet_sdk() -> None:
    """The SDK's own messages: one fixed line per interval, never its text (FailureLogHandler)."""
    sdk_logger = logging.getLogger("opentelemetry")
    sdk_logger.handlers = [FailureLogHandler()]
    sdk_logger.propagate = False


def start_telemetry(settings: Settings, *, exporters: TestExporters | None = None
                    ) -> Telemetry | None:
    """None, and nothing started, when the endpoint is empty. Never waits for OpenObserve."""
    global _current
    endpoint = settings.otel_endpoint.strip().rstrip("/")
    if not endpoint:
        return None
    use_new_http_names()
    if _current is not None:
        _current.shutdown()
    test = exporters or TestExporters(compress=True)
    compression = Compression.Gzip if test.compress else Compression.NoCompression
    holder: list[Telemetry] = []

    def routes() -> frozenset[str]:
        return holder[0].known_routes() if holder else frozenset()

    def exporter(kind: Any, signal: str, stream: bool) -> Any:
        return kind(endpoint=f"{endpoint}/v1/{signal}", headers=_headers(settings, stream),
                    timeout=EXPORT_TIMEOUT_SECONDS, compression=compression, session=_session())

    with without_otlp_environment():
        span_inner = test.span or exporter(OTLPSpanExporter, "traces", True)
        log_inner = test.log or exporter(OTLPLogExporter, "logs", True)
        metric_inner = test.metric or exporter(OTLPMetricExporter, "metrics", False)
    # Nothing is read from a request and nothing is written to one: no remote parent, no
    # trace state, no baggage (nobody upstream traces this app).
    set_global_textmap(NoPropagation())

    resource = Resource({
        "service.name": settings.otel_service_name,
        "service.version": settings.release if PLAIN.match(settings.release) else "dev",
        "deployment.environment": settings.app_env if PLAIN.match(settings.app_env)
        else "unknown",
    })
    delay = 1000 if exporters else 5000
    tracer_provider = TracerProvider(resource=resource, shutdown_on_exit=False)
    tracer_provider.add_span_processor(BatchSpanProcessor(
        AllowListSpanExporter(span_inner, routes), max_queue_size=QUEUE_SIZE,
        export_timeout_millis=EXPORT_TIMEOUT_SECONDS * 1000, schedule_delay_millis=delay))
    logger_provider = LoggerProvider(resource=resource, shutdown_on_exit=False)
    logger_provider.add_log_record_processor(BatchLogRecordProcessor(
        AllowListLogExporter(log_inner, routes), max_queue_size=QUEUE_SIZE,
        export_timeout_millis=EXPORT_TIMEOUT_SECONDS * 1000, schedule_delay_millis=delay))
    reader = PeriodicExportingMetricReader(
        AllowListMetricExporter(metric_inner, routes),
        export_interval_millis=test.metric_interval_ms,
        export_timeout_millis=EXPORT_TIMEOUT_SECONDS * 1000)
    meter_provider = MeterProvider(
        resource=resource, metric_readers=[reader], shutdown_on_exit=False,
        exemplar_filter=AlwaysOffExemplarFilter(),
        views=[View(instrument_name=name, attribute_keys=set(keys))
               for name, keys in VIEW_KEYS.items()])

    _quiet_sdk()
    log_handler = ExportLogHandler(logger_provider, routes)
    LOGGER.addHandler(log_handler)
    meter = meter_provider.get_meter(DEFAULT_SERVICE)
    instruments = {
        MODEL_DURATION: meter.create_histogram(MODEL_DURATION, unit="s"),
        MODEL_TOKENS: meter.create_counter(MODEL_TOKENS),
        ERRORS: meter.create_counter(ERRORS),
    }
    telemetry = Telemetry(
        settings=settings, tracer_provider=tracer_provider, meter_provider=meter_provider,
        logger_provider=logger_provider, log_handler=log_handler, instruments=instruments)
    holder.append(telemetry)
    _current = telemetry
    return telemetry


# What the app's code calls. Each does nothing when telemetry is off, and never raises.

def role_of(value: object) -> str:
    return value if isinstance(value, str) and value in MODEL_ROLES else "unknown"


class _NoSpan:
    def set_attribute(self, key: str, value: object) -> None:
        pass


def count(name: str, amount: int | float, attributes: Mapping[str, object]) -> None:
    telemetry = _current
    if telemetry is None:
        return
    try:
        instrument = telemetry.instruments[name]
        if name == MODEL_DURATION:
            instrument.record(amount, dict(attributes))
        else:
            instrument.add(amount, dict(attributes))
    except Exception:  # noqa: BLE001
        pass


def _tokens(active: Any) -> int:
    found: Mapping[str, object] = getattr(active, "attributes", None) or {}
    total = 0
    for key in ("gen_ai.usage.input_tokens", "gen_ai.usage.output_tokens"):
        number = found.get(key)
        if isinstance(number, int) and not isinstance(number, bool) and number >= 0:
            total += number
    return total


@contextlib.contextmanager
def model_span(role: Literal["fast", "coding", "unknown"], use: str) -> Generator[Any]:
    """One model call, as a span `model.call` and two metrics (duration, tokens by role and use).

    Set only `gen_ai.usage.input_tokens` and `gen_ai.usage.output_tokens` on the span you get;
    anything else (a prompt, an answer, a model name) is dropped before export. An exception
    passes through; only its type is kept.

    `use` is a constant word chosen in code (`^[a-z][a-z0-9_]{0,39}$`), never taken from a
    request; any other value is recorded as `unknown`."""
    telemetry = _current
    if telemetry is None:
        yield _NoSpan()
        return
    checked_use = use if MODEL_USE.match(use) else "unknown"
    labels = {"app.model_use": checked_use, "app.model_role": role_of(role)}
    tracer = telemetry.tracer_provider.get_tracer(DEFAULT_SERVICE)
    start = time.monotonic()
    error_type: str | None = None
    with tracer.start_as_current_span("model.call", attributes=labels) as active:
        try:
            yield active
        except Exception as error:
            error_type = type(error).__name__
            active.set_attribute("error.type", error_type)
            raise
        finally:
            duration = {**labels, **({"error.type": error_type} if error_type else {})}
            count(MODEL_DURATION, time.monotonic() - start, duration)
            tokens = _tokens(active)
            if tokens:
                count(MODEL_TOKENS, tokens, labels)
