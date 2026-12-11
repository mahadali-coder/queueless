"""Log lines: one JSON object per line on standard output."""
import json
import logging
import sys
from datetime import UTC, datetime
from typing import cast

LOGGER = logging.getLogger("app")


class JsonLineHandler(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        fields = cast(dict[str, object], getattr(record, "fields", {}))
        line: dict[str, object] = {
            "time": datetime.now(UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname.lower(),
            "event": record.getMessage(),
        }
        line.update(fields)
        # sys.stdout is read at each call, so a test that captures output sees the line.
        sys.stdout.write(json.dumps(line) + "\n")
        sys.stdout.flush()


def setup_logging(level: str) -> None:
    LOGGER.handlers.clear()
    LOGGER.addHandler(JsonLineHandler())
    LOGGER.setLevel(level)
    LOGGER.propagate = False


def log_request(method: str, path: str, status: int, duration_ms: int) -> None:
    """`path` is the route template, never the raw path. The query string is never logged."""
    LOGGER.info("request", extra={"fields": {
        "method": method, "path": path, "status": status, "duration_ms": duration_ms}})
