"""The description of the API (OpenAPI), as the text of backend/openapi.json.

Run `python -m app.openapi` to print it. The frontend client is made from it
(`make api-client`).
"""
import dataclasses
import json
import tempfile
from pathlib import Path

from app.core.settings import load_settings
from app.main import create_app


def render() -> str:
    """Sorted keys, two spaces of indent and a newline at the end: the same bytes every time.

    The app is built on a database in a temporary folder, so no file is left behind, and with
    the telemetry off.
    """
    with tempfile.TemporaryDirectory() as folder:
        settings = dataclasses.replace(
            load_settings(), database_path=str(Path(folder) / "app.db"), otel_endpoint=""
        )
        return json.dumps(create_app(settings).openapi(), indent=2, sort_keys=True) + "\n"


if __name__ == "__main__":
    print(render(), end="")
