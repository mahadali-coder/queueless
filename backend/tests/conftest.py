import atexit
import os
import shutil
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

# Set before app.main is imported, so no test makes a database file in the repository.
SESSION_FOLDER = tempfile.mkdtemp(prefix="backend-tests-")
atexit.register(shutil.rmtree, SESSION_FOLDER, ignore_errors=True)
os.environ["DATABASE_PATH"] = str(Path(SESSION_FOLDER) / "app.db")

from app.core import telemetry  # noqa: E402
from app.main import create_app  # noqa: E402
from telemetry_support import rig  # noqa: E402

__all__ = ["rig"]  # the telemetry tests' fixture, for every folder of tests


@pytest.fixture(autouse=True)
def own_database(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A new database file for each test."""
    folder = tmp_path_factory.mktemp("database")
    monkeypatch.setenv("DATABASE_PATH", str(folder / "app.db"))


@pytest.fixture(autouse=True)
def no_telemetry(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Telemetry is off unless a test turns it on (an endpoint from a developer's .env never
    reaches the tests), and whatever a test started is shut down after it."""
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    yield
    started = telemetry.current()
    if started is not None:
        started.shutdown()


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app())
