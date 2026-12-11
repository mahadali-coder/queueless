"""The allow-list of the telemetry (docs/guides/data-rules.md, "Production"): which keys and
values may leave, and the wrapping exporters that build a clean copy of every span, log record
and metric before the real exporter sees it."""

import contextlib
import copy
import dataclasses
import re
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from opentelemetry.sdk._logs._internal import ReadableLogRecord
from opentelemetry.sdk._logs.export import LogRecordExporter, LogRecordExportResult
from opentelemetry.sdk.metrics.export import MetricExporter, MetricExportResult, MetricsData
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import Event, ReadableSpan
from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult
from opentelemetry.sdk.util.instrumentation import InstrumentationScope
from opentelemetry.trace import SpanContext, Status, TraceState

SPAN_KEYS = frozenset({
    "http.route", "http.request.method", "http.response.status_code", "app.release",
    "app.request_id", "app.model_use", "app.model_role", "gen_ai.usage.input_tokens",
    "gen_ai.usage.output_tokens", "error.type", "app.place", "exception.type",
})
# The app's log events: every literal event name given to LOGGER in src/ (a test greps for them).
LOG_EVENTS = frozenset({"request", "error_not_recorded"})
# What a log record's `fields` (core/logging.py) become.
LOG_FIELD_KEYS = {
    "method": "http.request.method", "path": "http.route", "status": "http.response.status_code",
}
SPAN_NAMES = frozenset({"model.call"})
MODEL_ROLES = ("fast", "coding", "unknown")
METHODS = frozenset({"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"})
CLASS_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]{0,100}$")
# A model use is a short word the project's code chooses ("summary", "search"), never text.
MODEL_USE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
# A release, a service name or an environment: a short plain name.
PLAIN = re.compile(r"^[0-9A-Za-z._-]{1,40}$")
REQUEST_ID = re.compile(r"^[0-9a-f]{32}$")
DEFAULT_SERVICE = "app"
# The metric instruments that leave; every other instrument (sizes, active requests) is dropped.
REQUEST_DURATION = "http.server.request.duration"
MODEL_DURATION = "app.model.duration"
MODEL_TOKENS = "app.model.tokens"
ERRORS = "app.errors"
INSTRUMENTS = (REQUEST_DURATION, MODEL_DURATION, MODEL_TOKENS, ERRORS)

Routes = Callable[[], frozenset[str]]


def _count(value: object, low: int, high: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and low <= value <= high


def _matches(rule: re.Pattern[str], value: object) -> bool:
    return isinstance(value, str) and rule.match(value) is not None


def _place(value: object, known: frozenset[str]) -> bool:
    """`unknown`, or `<METHOD> <route template>` (`unmatched` when no route matched)."""
    if value == "unknown":
        return True
    if not isinstance(value, str):
        return False
    method, _, route = value.partition(" ")
    return method in METHODS and (route == "unmatched" or route in known)


def clean_value(key: str, value: object, routes: Routes) -> object | None:
    """The value when it has the right type for its key, else None (the key is then dropped)."""
    match key:
        case "http.route":
            ok = isinstance(value, str) and (value == "unmatched" or value in routes())
        case "http.request.method":
            ok = value in METHODS
        case "http.response.status_code":
            ok = _count(value, 100, 599)
        case "app.release":
            ok = _matches(PLAIN, value)
        case "app.request_id":
            ok = _matches(REQUEST_ID, value)
        case "app.model_use":
            ok = _matches(MODEL_USE, value)
        case "app.model_role":
            ok = value in MODEL_ROLES
        case "gen_ai.usage.input_tokens" | "gen_ai.usage.output_tokens":
            ok = _count(value, 0, 10_000_000)
        case "error.type" | "exception.type":
            ok = _matches(CLASS_NAME, value)
        case "app.place":
            ok = _place(value, routes())
        case _:
            ok = False
    return value if ok else None


def clean_attributes(attributes: Mapping[str, object] | None, routes: Routes) -> dict[str, Any]:
    clean: dict[str, Any] = {}
    for key, value in (attributes or {}).items():
        if key in SPAN_KEYS:
            checked = clean_value(key, value, routes)
            if checked is not None:
                clean[key] = checked
    return clean


def clean_resource(resource: Resource | None) -> Resource:
    """Rebuilt from the three fixed keys, each value checked."""
    attrs = dict(resource.attributes) if resource is not None else {}

    def pick(key: str, fallback: str) -> str:
        value = attrs.get(key)
        return value if isinstance(value, str) and PLAIN.match(value) else fallback

    return Resource({
        "service.name": pick("service.name", DEFAULT_SERVICE),
        "service.version": pick("service.version", "dev"),
        "deployment.environment": pick("deployment.environment", "unknown"),
    })


SCOPE = InstrumentationScope(DEFAULT_SERVICE)


def _walk(routes: Sequence[Any], prefix: str, found: set[str], depth: int = 0) -> None:
    """Route templates, by the shape of FastAPI's included routers (best effort: a router it
    cannot read adds nothing, and its routes then show as `unmatched`)."""
    for route in routes:
        path = getattr(route, "path", None)
        if isinstance(path, str) and path:
            found.add(prefix + path)
        inner = getattr(route, "original_router", None)
        if inner is not None and depth < 8:
            context = getattr(route, "include_context", None)
            extra = getattr(context, "prefix", "")
            _walk(inner.routes, prefix + (extra if isinstance(extra, str) else ""), found,
                  depth + 1)


def route_templates(app: Any) -> set[str]:
    """Every route template of the app: the documented paths and the walked routes."""
    found: set[str] = set()
    with contextlib.suppress(Exception):
        found |= set(app.openapi().get("paths", {}))
    with contextlib.suppress(Exception):
        _walk(app.routes, "", found)
    return found


def _plain_context(context: SpanContext | None) -> SpanContext | None:
    """The same ids and flags with an empty trace state: caller text never rides along."""
    if context is None:
        return None
    return SpanContext(context.trace_id, context.span_id, context.is_remote,
                       context.trace_flags, TraceState())


class AllowListSpanExporter(SpanExporter):
    """Builds a clean copy of every span before the inner exporter sees it."""

    def __init__(self, inner: SpanExporter, routes: Routes) -> None:
        self._inner = inner
        self._routes = routes

    def clean(self, span: ReadableSpan) -> ReadableSpan:
        raw = dict(span.attributes or {})
        # The older names of the HTTP keys, in case the instrumentation uses them.
        raw.setdefault("http.request.method", raw.get("http.method"))
        raw.setdefault("http.response.status_code", raw.get("http.status_code"))
        attributes = clean_attributes(raw, self._routes)
        method = attributes.get("http.request.method")
        if method is not None:
            route = attributes.setdefault("http.route", "unmatched")
            name = f"{method} {route}"
        else:
            name = span.name if span.name in SPAN_NAMES else "app.span"
        events: list[Event] = []
        for event in span.events:
            if event.name == "exception":
                kind: Any = clean_value(
                    "exception.type", (event.attributes or {}).get("exception.type"), self._routes)
                events.append(Event("exception", {"exception.type": kind} if kind else {},
                                    event.timestamp))
        return ReadableSpan(
            name=name,
            context=_plain_context(span.context),
            parent=_plain_context(span.parent),
            resource=clean_resource(span.resource),
            attributes=attributes,
            events=events,
            links=(),
            kind=span.kind,
            status=Status(span.status.status_code),
            start_time=span.start_time,
            end_time=span.end_time,
            instrumentation_scope=SCOPE,
        )

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        try:
            clean = [self.clean(span) for span in spans]
        except Exception:  # noqa: BLE001 - nothing leaves if the copy cannot be made
            return SpanExportResult.FAILURE
        return self._inner.export(clean)

    def shutdown(self) -> None:
        self._inner.shutdown()

    def force_flush(self, timeout_millis: int = 30_000) -> bool:
        return self._inner.force_flush(timeout_millis)


class AllowListLogExporter(LogRecordExporter):
    """Builds a clean copy of every log record before the inner exporter sees it."""

    def __init__(self, inner: LogRecordExporter, routes: Routes) -> None:
        self._inner = inner
        self._routes = routes

    def clean(self, item: ReadableLogRecord) -> ReadableLogRecord:
        record = item.log_record
        body = record.body if isinstance(record.body, str) and record.body in LOG_EVENTS \
            else "app.log"
        copied: Any = copy.copy(record)
        copied.body = body
        copied.attributes = clean_attributes(dict(record.attributes or {}), self._routes)
        with contextlib.suppress(AttributeError):
            copied.event_name = None
        with contextlib.suppress(AttributeError):
            copied.exception = None
        return ReadableLogRecord(
            log_record=copied, resource=clean_resource(item.resource),
            instrumentation_scope=SCOPE, limits=item.limits,
        )

    def export(self, batch: Sequence[ReadableLogRecord]) -> LogRecordExportResult:
        try:
            clean = [self.clean(item) for item in batch]
        except Exception:  # noqa: BLE001
            return LogRecordExportResult.FAILURE
        return self._inner.export(clean)

    def shutdown(self) -> None:
        self._inner.shutdown()

    def force_flush(self, timeout_millis: int = 10_000) -> bool:
        return self._inner.force_flush(timeout_millis)


class AllowListMetricExporter(MetricExporter):
    """Passes only the named instruments, each data point with its attributes cut to SPAN_KEYS
    and no exemplars. Every other instrument is dropped (one stream per instrument)."""

    def __init__(self, inner: MetricExporter, routes: Routes) -> None:
        # The inner exporter's own preferences (temporality, aggregation) are kept.
        super().__init__(
            preferred_temporality=getattr(inner, "_preferred_temporality", None),
            preferred_aggregation=getattr(inner, "_preferred_aggregation", None),
        )
        self._inner: Any = inner
        self._routes = routes

    def clean(self, data: MetricsData) -> MetricsData:
        resource_metrics: list[Any] = []
        for rm in data.resource_metrics:
            # One scope for all: the encoder keeps one entry per scope name.
            metrics: list[Any] = []
            for sm in rm.scope_metrics:
                for metric in sm.metrics:
                    if metric.name not in INSTRUMENTS:
                        continue
                    points = [
                        dataclasses.replace(
                            point, attributes=clean_attributes(point.attributes, self._routes),
                            exemplars=[])
                        for point in metric.data.data_points
                    ]
                    metrics.append(dataclasses.replace(
                        metric, data=dataclasses.replace(metric.data, data_points=points)))
            if metrics:
                scope = dataclasses.replace(rm.scope_metrics[0], scope=SCOPE, metrics=metrics,
                                            schema_url="")
                resource_metrics.append(dataclasses.replace(
                    rm, resource=clean_resource(rm.resource), scope_metrics=[scope],
                    schema_url=""))
        return MetricsData(resource_metrics=resource_metrics)

    def export(self, metrics_data: MetricsData, timeout_millis: float = 10_000,
               **kwargs: Any) -> MetricExportResult:
        try:
            clean = self.clean(metrics_data)
        except Exception:  # noqa: BLE001
            return MetricExportResult.FAILURE
        if not clean.resource_metrics:
            return MetricExportResult.SUCCESS
        return self._inner.export(clean, timeout_millis)

    def force_flush(self, timeout_millis: float = 10_000) -> bool:
        return self._inner.force_flush(timeout_millis)

    def shutdown(self, timeout_millis: float = 30_000, **kwargs: Any) -> None:
        self._inner.shutdown(timeout_millis)
