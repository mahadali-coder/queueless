import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.api import health, ops
from app.core.db import connect
from app.core.logging import LOGGER, log_request, setup_logging
from app.core.migrations import apply, load
from app.core.settings import Settings, load_settings
from app.core.telemetry import count, start_telemetry
from app.core.telemetry_filter import ERRORS
from app.modules import registry
from app.services import errors


def elapsed_ms(start: float) -> int:
    return int((time.monotonic() - start) * 1000)


def logged_path(request: Request) -> str:
    """The route template when a route matched, else "unmatched": a raw path may hold free text,
    and the query is never logged."""
    template = getattr(request.scope.get("route"), "path", None)
    return template if isinstance(template, str) else "unmatched"


def migrate(settings: Settings) -> None:
    """Apply the migrations of this release. A MigrationError stops the start with its message."""
    conn = connect(settings)
    try:
        apply(conn, load())
    finally:
        conn.close()


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    setup_logging(settings.log_level)
    migrate(settings)
    app = FastAPI()
    app.state.settings = settings

    @app.middleware("http")
    async def log_each_request(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        start = time.monotonic()
        try:
            response = await call_next(request)
        except Exception:
            log_request(request.method, logged_path(request), 500, elapsed_ms(start))
            raise
        log_request(request.method, logged_path(request), response.status_code, elapsed_ms(start))
        return response

    @app.exception_handler(RequestValidationError)
    async def refuse_body(request: Request, exc: RequestValidationError) -> JSONResponse:
        """422 with the field and the rule, never the value that was sent: it may be a password."""
        detail = [
            {"type": item["type"], "loc": item["loc"], "msg": item["msg"]} for item in exc.errors()
        ]
        return JSONResponse({"detail": detail}, status_code=422)

    not_recorded: set[str] = set()

    @app.exception_handler(Exception)
    async def count_unhandled(request: Request, exc: Exception) -> JSONResponse:
        """Count the error by its key, then answer 500 with a fixed body. A failure to count is
        logged once by key and never changes the answer."""
        template = getattr(request.scope.get("route"), "path", None)
        route = template if isinstance(template, str) else None
        key = errors.error_key(exc, request.method, route)
        count(ERRORS, 1, {"error.type": type(exc).__name__,
                          "app.place": f"{request.method.upper()} {route or 'unmatched'}"})
        try:
            conn = connect(settings)
            try:
                errors.record(conn, key, settings.release or "dev", datetime.now(UTC))
            finally:
                conn.close()
        except Exception:  # noqa: BLE001 - any failure to count must still give the fixed 500
            if key not in not_recorded:
                not_recorded.add(key)
                LOGGER.error("error_not_recorded", extra={"fields": {"key": key}})
        return JSONResponse({"detail": "Internal Server Error"}, status_code=500)

    app.include_router(health.router)
    app.include_router(ops.router)
    for router in registry.routers():
        app.include_router(router)
    telemetry = start_telemetry(settings)
    if telemetry is not None:
        telemetry.instrument(app)
        app.router.on_shutdown.append(telemetry.shutdown)
    return app


built: dict[str, FastAPI] = {}


def __getattr__(name: str) -> FastAPI:
    """`app.main.app` (as in `uvicorn app.main:app`) is built on first use, then kept.

    Importing this module builds nothing, so it makes no database file.
    """
    if name != "app":
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    if "app" not in built:
        built["app"] = create_app()
    return built["app"]
