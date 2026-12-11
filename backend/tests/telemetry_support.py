"""Helpers for the telemetry tests: an app that sends to a stand-in OpenObserve."""

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core import telemetry as telemetry_module
from app.core import telemetry_filter
from app.main import create_app
from otlp_receiver import OtlpReceiver

MARK = "zz-mark-7f3a"


def attrs_of(items: Any) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for kv in items:
        which = kv.value.WhichOneof("value")
        out[kv.key] = getattr(kv.value, which) if which else None
    return out


@dataclass
class Rig:
    app: FastAPI
    client: TestClient
    receiver: OtlpReceiver
    telemetry: telemetry_module.Telemetry

    def learn_routes(self) -> None:
        """Routes a test adds after the app was built become known templates too."""
        self.telemetry.routes |= telemetry_filter.route_templates(self.app)

    def flush(self) -> None:
        self.telemetry.force_flush()

    def everything(self) -> bytes:
        return b"".join(self.receiver.bodies())

    def spans(self) -> list[Any]:
        return [s for r in self.receiver.decoded("traces") for rs in r.resource_spans
                for ss in rs.scope_spans for s in ss.spans]

    def attribute_sets(self) -> list[dict[str, Any]]:
        """The attributes of every span, span event, log record and metric data point."""
        spans = self.spans()
        found = [attrs_of(s.attributes) for s in spans]
        found += [attrs_of(e.attributes) for s in spans for e in s.events]
        for r in self.receiver.decoded("logs"):
            for rl in r.resource_logs:
                found += [attrs_of(rec.attributes) for sl in rl.scope_logs
                          for rec in sl.log_records]
        for point in self.points():
            found.append(attrs_of(point.attributes))
        return found

    def metric_names(self) -> list[list[str]]:
        return [[m.name for rm in r.resource_metrics for sm in rm.scope_metrics for m in sm.metrics]
                for r in self.receiver.decoded("metrics")]

    def points(self) -> list[Any]:
        return [p for r in self.receiver.decoded("metrics") for rm in r.resource_metrics
                for sm in rm.scope_metrics for m in sm.metrics
                for p in getattr(m, m.WhichOneof("data")).data_points]


@pytest.fixture
def rig(monkeypatch: pytest.MonkeyPatch) -> Iterator[Rig]:
    receiver = OtlpReceiver()
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", receiver.url)
    monkeypatch.setenv("RELEASE", "abc123def456")
    monkeypatch.setenv("OTEL_SERVICE_NAME", "shop")
    monkeypatch.setenv("OBSERVE_STREAM", "shop_app")
    monkeypatch.setenv("OBSERVE_INGEST_USER", "ingest@example.test")
    monkeypatch.setenv("OBSERVE_INGEST_PASSWORD", "zz-pass-91c4")
    app = create_app()
    started = telemetry_module.current()
    assert started is not None
    yield Rig(app, TestClient(app, raise_server_exceptions=False), receiver, started)
    started.shutdown()
    receiver.close()
