import sqlite3
from collections.abc import Callable

from fastapi import Request

from app.core.db import connect


def with_database[T](request: Request, work: Callable[[sqlite3.Connection], T]) -> T:
    """Open the connection, run `work` and close it, all in the route's own thread: SQLite refuses
    a connection used in a thread other than the one that opened it, so no dependency opens it."""
    conn = connect(request.app.state.settings)
    try:
        return work(conn)
    finally:
        conn.close()
