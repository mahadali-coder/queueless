"""A stand-in OpenObserve for the telemetry tests: a thread HTTP server on the loopback address,
on a free port the system picks.

It keeps every request body (gzip undone) and its headers. `mode` says how it answers: `ok` (an
empty success), `hang` (it accepts and never answers, until `close`), `redirect:<url>` (a 307).
"""

import gzip
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from opentelemetry.proto.collector.logs.v1.logs_service_pb2 import ExportLogsServiceRequest
from opentelemetry.proto.collector.metrics.v1.metrics_service_pb2 import (
    ExportMetricsServiceRequest,
)
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest

SIGNALS: dict[str, Any] = {
    "traces": ExportTraceServiceRequest,
    "metrics": ExportMetricsServiceRequest,
    "logs": ExportLogsServiceRequest,
}


def refused_url() -> str:
    """An address on the loopback that refuses: a free port, closed again at once."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    return f"http://127.0.0.1:{port}/api/default"


class OtlpReceiver:
    def __init__(self, mode: str = "ok") -> None:
        self.mode = mode
        self.requests: list[tuple[str, bytes, dict[str, str]]] = []
        self._stop = threading.Event()
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802 - the name the base class calls
                length = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(length)
                if self.headers.get("Content-Encoding") == "gzip":
                    body = gzip.decompress(body)
                owner.requests.append((self.path, body, dict(self.headers.items())))
                if owner.mode.startswith("redirect:"):
                    self.send_response(307)
                    self.send_header("Location", owner.mode.removeprefix("redirect:"))
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if owner.mode == "hang":
                    owner._stop.wait(60)  # noqa: SLF001
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/x-protobuf")
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                """Log nothing."""

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}/api/default"

    def bodies(self, signal: str | None = None) -> list[bytes]:
        return [b for path, b, _ in self.requests if signal is None or path.endswith(signal)]

    def headers(self, signal: str) -> list[dict[str, str]]:
        return [{k.lower(): v for k, v in h.items()} for path, _, h in self.requests
                if path.endswith(signal)]

    def decoded(self, signal: str) -> list[Any]:
        found: list[Any] = []
        for body in self.bodies(signal):
            message = SIGNALS[signal]()
            message.ParseFromString(body)
            found.append(message)
        return found

    def close(self) -> None:
        self._stop.set()
        self.server.shutdown()
        self.server.server_close()
