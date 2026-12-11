import threading
from queue import Empty, Queue
from typing import Literal

from fastapi import APIRouter, Request, Response

from app.core.db import open_existing
from app.core.migrations import load, pending
from app.core.settings import Settings
from app.models.health import LiveResponse, ReadyResponse

router = APIRouter()

# Both readiness checks together must answer within this many seconds.
READY_WAIT = 2.0

Checks = dict[Literal["database", "migrations"], Literal["ok", "failed"]]
FAILED: Checks = {"database": "failed", "migrations": "failed"}


def release_of(request: Request) -> str:
    settings: Settings = request.app.state.settings
    return settings.release or "dev"


def run_checks(settings: Settings, answers: "Queue[Checks]") -> None:
    """Both checks on one connection, in one go. The file is opened only if it exists, so a wrong
    path (a volume not mounted) is not mistaken for a new, empty database."""
    try:
        conn = open_existing(settings)
        try:
            conn.execute("SELECT 1 FROM schema_migrations").fetchall()
            checks: Checks = {"database": "ok", "migrations": "failed"}
            if pending(conn, load()) == []:
                checks["migrations"] = "ok"
        finally:
            conn.close()
        answers.put(checks)
    except Exception:  # noqa: BLE001 - any failure is "failed"; its message is never read
        answers.put(dict(FAILED))


def readiness(settings: Settings, wait: float = READY_WAIT) -> Checks:
    """Runs both checks in one worker thread and waits for it `wait` seconds as a whole. A
    timeout fails both: a hung thread cannot hold the route, and is left to end on its own."""
    answers: Queue[Checks] = Queue(maxsize=1)
    threading.Thread(target=run_checks, args=(settings, answers), daemon=True).start()
    try:
        return answers.get(timeout=wait)
    except Empty:
        return dict(FAILED)


@router.get("/health")
@router.get("/health/live")
def live(request: Request) -> LiveResponse:
    """The process answers. Nothing else is checked, so a busy database never restarts it."""
    return LiveResponse(status="ok", release=release_of(request))


@router.get("/health/ready", responses={503: {"model": ReadyResponse}})
def ready(request: Request, response: Response) -> ReadyResponse:
    """The database answers and every migration is applied. No model call, no outside call."""
    checks = readiness(request.app.state.settings)
    ok = all(value == "ok" for value in checks.values())
    if not ok:
        response.status_code = 503
    status = "ok" if ok else "failed"
    return ReadyResponse(status=status, release=release_of(request), checks=checks)
