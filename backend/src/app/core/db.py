"""The database: one SQLite file at `DATABASE_PATH`, through the standard library."""
import sqlite3
from pathlib import Path

from app.core.settings import Settings, load_settings

BUSY_TIMEOUT_MS = 5000


def prepare(conn: sqlite3.Connection) -> sqlite3.Connection:
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
    return conn


def connect(settings: Settings | None = None) -> sqlite3.Connection:
    """Open the database, making its folder and file when they are missing.

    The connection is in autocommit mode: a transaction is opened with an explicit BEGIN.
    """
    settings = settings or load_settings()
    path = Path(settings.database_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    return prepare(sqlite3.connect(path, isolation_level=None))


def open_existing(settings: Settings) -> sqlite3.Connection:
    """Open the database for reading and writing, but never make it (readiness, the ops routes).

    A missing file raises sqlite3.OperationalError.
    """
    uri = Path(settings.database_path).as_uri() + "?mode=rw"
    return prepare(sqlite3.connect(uri, uri=True, isolation_level=None))
