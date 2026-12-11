"""The only file that reads the environment. Everything else gets a Settings value."""
import contextlib
import os
import re
import threading
from collections.abc import Generator, Mapping
from dataclasses import dataclass, field
from pathlib import Path

LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")
# The top folder of the repository: a relative DATABASE_PATH is read from here, not from the
# folder the app was started in.
TOP = Path(__file__).resolve().parents[4]
DEFAULT_DATABASE_PATH = "data/app.db"
# The telemetry's names: the service in every item, and the OpenObserve stream of traces and logs.
SERVICE_NAME = re.compile(r"[0-9A-Za-z._-]{1,40}")
STREAM_NAME = re.compile(r"[a-z0-9_]{1,40}")


class SettingsError(Exception):
    """A setting has a value the app cannot use."""


@dataclass(frozen=True)
class Settings:
    app_env: str
    log_level: str
    database_path: str  # always absolute
    release: str  # the release that runs, set by the deployer; empty when not deployed
    cookie_secure: bool
    # Bearer tokens of the two ops routes. Empty: the route refuses every call.
    feedback_read_token: str = field(repr=False)  # GET /ops/feedback
    observe_alert_token: str = field(repr=False)  # POST /ops/alerts
    # Traces, metrics and logs to OpenObserve (core/telemetry.py). An empty endpoint means off.
    otel_endpoint: str = ""
    otel_service_name: str = "app"
    observe_stream: str = "app"
    # The ingest user's name and passcode; never logged.
    observe_ingest_user: str = ""
    observe_ingest_password: str = field(default="", repr=False)


def load_settings(environ: Mapping[str, str] | None = None) -> Settings:
    """Read the settings from `environ`, or from the real environment when none is given."""
    environ = os.environ if environ is None else environ
    log_level = (environ.get("LOG_LEVEL") or "").strip().upper() or "INFO"  # empty means unset
    if log_level not in LOG_LEVELS:
        raise SettingsError(f"LOG_LEVEL must be one of {', '.join(LOG_LEVELS)}, not '{log_level}'")
    app_env = environ.get("APP_ENV", "dev")
    database_path = TOP / (environ.get("DATABASE_PATH") or DEFAULT_DATABASE_PATH)
    return Settings(
        app_env=app_env,
        log_level=log_level,
        database_path=str(database_path),
        release=environ.get("RELEASE", ""),
        cookie_secure=_cookie_secure(environ.get("COOKIE_SECURE", ""), app_env),
        feedback_read_token=environ.get("FEEDBACK_READ_TOKEN", "").strip(),
        observe_alert_token=environ.get("OBSERVE_ALERT_TOKEN", "").strip(),
        otel_endpoint=environ.get("OTEL_EXPORTER_OTLP_ENDPOINT", "").strip(),
        otel_service_name=_name(environ, "OTEL_SERVICE_NAME", SERVICE_NAME),
        observe_stream=_name(environ, "OBSERVE_STREAM", STREAM_NAME),
        observe_ingest_user=environ.get("OBSERVE_INGEST_USER", "").strip(),
        observe_ingest_password=environ.get("OBSERVE_INGEST_PASSWORD", "").strip(),
    )


def _name(environ: Mapping[str, str], setting: str, rule: re.Pattern[str]) -> str:
    """A short plain name, `app` when empty; any other value stops the start."""
    value = (environ.get(setting) or "").strip() or "app"
    if not rule.fullmatch(value):
        raise SettingsError(f"{setting} must be a short plain name ({rule.pattern}), not "
                            f"'{value[:40]}'")
    return value


def _cookie_secure(raw: str, app_env: str) -> bool:
    """COOKIE_SECURE: `true` (also when empty) or `false`; production refuses `false`."""
    value = raw.strip().lower()
    if value not in ("", "true", "false"):
        raise SettingsError(f"COOKIE_SECURE must be true or false, not '{raw}'")
    secure = value != "false"
    if not secure and app_env == "production":
        raise SettingsError("COOKIE_SECURE must be true when APP_ENV is production")
    return secure


def use_new_http_names() -> None:
    """Ask the telemetry instrumentation for the newer HTTP names (route in the metrics, seconds).
    It reads this once, when it is imported, so the telemetry calls this before it imports it."""
    os.environ.setdefault("OTEL_SEMCONV_STABILITY_OPT_IN", "http")


_HIDING = threading.Lock()


@contextlib.contextmanager
def _hiding(prefix: str) -> Generator[None]:
    """Take every variable that starts with `prefix` out of the environment, then put it back.
    One lock for all of it: the environment belongs to the whole process, so only one hider at a
    time. It does not stop other code from reading the environment meanwhile, so it is safe only
    at single-threaded startup."""
    with _HIDING:
        hidden = {k: os.environ.pop(k) for k in list(os.environ) if k.startswith(prefix)}
        try:
            yield
        finally:
            os.environ.update(hidden)


def without_otlp_environment() -> contextlib.AbstractContextManager[None]:
    """Hide every OTEL_EXPORTER_* variable while the exporters are built, so that the endpoint,
    headers, certificates and timeouts come only from the app's own settings.

    For the start only: it changes the process environment for a moment, under a module lock, and
    is safe only at single-threaded startup, while no request is served yet."""
    return _hiding("OTEL_EXPORTER_")


def without_header_capture_environment() -> contextlib.AbstractContextManager[None]:
    """Hide every OTEL_INSTRUMENTATION_HTTP_CAPTURE_* variable (the headers to capture for a
    request, a response, a client call, and the sanitize list) while the HTTP instrumentation is
    set up, so that a host's setting can never put a header value on a span.

    Same rules as `without_otlp_environment`: the start only, under the same lock."""
    return _hiding("OTEL_INSTRUMENTATION_HTTP_CAPTURE_")
