import sqlite3
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request

from app.core.db import connect
from app.modules.queues import service
from app.modules.queues.models import Category, LeastBusy, LocationStatus, ReportIn

router = APIRouter(prefix="/queues")


def database(request: Request) -> Iterator[sqlite3.Connection]:
    conn = connect(request.app.state.settings)
    try:
        yield conn
    finally:
        conn.close()


Database = Annotated[sqlite3.Connection, Depends(database)]


@router.get("/locations")
def locations(db: Database, category: Category | None = None) -> list[LocationStatus]:
    return service.list_locations(db, datetime.now(UTC), category)


@router.post("/locations/{id}/reports", status_code=201)
def report(id: int, body: ReportIn, db: Database) -> LocationStatus:
    status = service.add_report(db, id, body.level, datetime.now(UTC))
    if status is None:
        raise HTTPException(status_code=404, detail="Unknown location")
    return status


@router.get("/least-busy")
def least_busy(db: Database, category: Category | None = None) -> LeastBusy:
    return LeastBusy(location=service.least_busy(db, datetime.now(UTC), category))
