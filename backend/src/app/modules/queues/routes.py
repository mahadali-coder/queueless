import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, Request

from app.core.db import connect
from app.modules.queues import service, shuttle
from app.modules.queues.models import (
    Category,
    LeastBusy,
    LocationStatus,
    NextShuttle,
    Pattern,
    ReportIn,
)

router = APIRouter(prefix="/queues")


def with_database[T](request: Request, work: Callable[[sqlite3.Connection], T]) -> T:
    """Open the connection, run `work` and close it, all in the route's own thread: SQLite refuses
    a connection used in a thread other than the one that opened it, so no dependency opens it."""
    conn = connect(request.app.state.settings)
    try:
        return work(conn)
    finally:
        conn.close()


@router.get("/locations")
def locations(request: Request, category: Category | None = None) -> list[LocationStatus]:
    return with_database(
        request, lambda db: service.list_locations(db, datetime.now(UTC), category)
    )


@router.post("/locations/{id}/reports", status_code=201)
def report(id: int, body: ReportIn, request: Request) -> LocationStatus:
    status = with_database(
        request, lambda db: service.add_report(db, id, body.level, datetime.now(UTC))
    )
    if status is None:
        raise HTTPException(status_code=404, detail="Unknown location")
    return status


@router.get("/least-busy")
def least_busy(request: Request, category: Category | None = None) -> LeastBusy:
    found = with_database(request, lambda db: service.least_busy(db, datetime.now(UTC), category))
    return LeastBusy(location=found)


@router.get("/locations/{id}/pattern")
def location_pattern(id: int, request: Request) -> Pattern:
    found = with_database(request, lambda db: service.pattern(db, id, datetime.now(UTC)))
    if found is None:
        raise HTTPException(status_code=404, detail="Unknown location")
    return found


@router.get("/next-shuttles")
def next_shuttles(request: Request) -> list[NextShuttle]:
    return with_database(request, lambda db: shuttle.next_shuttles(db, datetime.now(UTC)))
