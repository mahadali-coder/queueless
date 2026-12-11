import importlib
import os
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest
from fastapi import FastAPI

from app.core.db import connect, open_existing
from app.core.migrations import MigrationError
from app.core.settings import load_settings
from app.main import create_app

SOURCE = Path(__file__).resolve().parents[1] / "src"


# spec: PLAT-9
def test_connect_makes_the_folder(tmp_path: Path) -> None:
    path = tmp_path / "a" / "b" / "app.db"
    conn = connect(load_settings({"DATABASE_PATH": str(path)}))
    assert path.is_file()
    assert conn.row_factory is sqlite3.Row
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == 5000
    conn.close()


def test_connect_without_settings_reads_the_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "env" / "app.db"))
    connect().close()
    assert (tmp_path / "env" / "app.db").is_file()


# spec: PLAT-9
def test_open_existing_never_makes_a_file(tmp_path: Path) -> None:
    settings = load_settings({"DATABASE_PATH": str(tmp_path / "data" / "app.db")})
    with pytest.raises(sqlite3.OperationalError):
        open_existing(settings)
    assert not (tmp_path / "data").exists()
    connect(settings).close()
    conn = open_existing(settings)
    conn.execute("CREATE TABLE x (a)")
    assert conn.row_factory is sqlite3.Row
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == 5000
    conn.close()


def test_each_test_has_a_database_outside_the_repository() -> None:
    path = Path(load_settings().database_path)
    assert not path.is_relative_to(SOURCE.parents[1])
    assert not path.exists()


# spec: PLAT-11
def test_create_app_applies_the_migrations(tmp_path: Path) -> None:
    path = tmp_path / "data" / "app.db"
    create_app(load_settings({"DATABASE_PATH": str(path)}))
    with closing(sqlite3.connect(path)) as conn:
        rows = conn.execute("SELECT number FROM schema_migrations").fetchall()
    assert (1,) in rows


# spec: PLAT-11
def test_a_changed_migration_stops_create_app(tmp_path: Path) -> None:
    settings = load_settings({"DATABASE_PATH": str(tmp_path / "app.db")})
    create_app(settings)
    with closing(sqlite3.connect(tmp_path / "app.db")) as conn:
        conn.execute("UPDATE schema_migrations SET sha256 = 'changed' WHERE number = 1")
        conn.commit()
    with pytest.raises(MigrationError, match="0001_start.sql"):
        create_app(settings)


# spec: PLAT-10
def test_uvicorn_import_string_still_resolves() -> None:
    """As uvicorn reads `app.main:app`: import the module, then getattr with the name."""
    module, name, other = importlib.import_module("app.main"), "app", "nothing"
    built = getattr(module, name)
    assert isinstance(built, FastAPI)
    assert getattr(module, name) is built
    with pytest.raises(AttributeError, match=other):
        getattr(module, other)


# spec: PLAT-10
def test_import_and_openapi_make_no_database_file_in_the_repository(tmp_path: Path) -> None:
    """A copy of the backend's source: its top folder is tmp_path (Ruling 1, review I5)."""
    copy = tmp_path / "backend" / "src"
    shutil.copytree(SOURCE, copy, ignore=shutil.ignore_patterns("__pycache__"))
    env = {key: value for key, value in os.environ.items() if key != "DATABASE_PATH"}
    env["PYTHONPATH"] = str(copy)

    def run(*args: str) -> None:
        subprocess.run([sys.executable, *args], check=True, env=env, cwd=tmp_path,
                       capture_output=True)

    run("-c", "import app.main")
    run("-m", "app.openapi")
    assert not (tmp_path / "data").exists()
    assert not [path for path in tmp_path.rglob("*.db")]
    # The control: building the app makes the file under the copy's top folder.
    run("-c", "import app.main; app.main.app")
    assert (tmp_path / "data" / "app.db").is_file()
