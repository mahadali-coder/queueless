import json
import os
import subprocess
import sys
from pathlib import Path

from app.openapi import render


# spec: PLAT-22
def test_the_description_is_the_same_every_time() -> None:
    assert render() == render()
    assert render().endswith("}\n")


# spec: PLAT-22
def test_the_committed_description_is_up_to_date() -> None:
    # Run from the top of the repository, as the gate does.
    stale = "The API contract is out of date: backend/openapi.json. Run: make api-client"
    assert Path("backend/openapi.json").read_text() == render(), stale


# spec: PLAT-22
def test_it_names_the_health_route() -> None:
    assert "/health" in json.loads(render())["paths"]


# spec: PLAT-22
def test_the_module_prints_the_description() -> None:
    env = {**os.environ, "PYTHONPATH": "backend/src"}
    done = subprocess.run(
        [sys.executable, "-m", "app.openapi"], capture_output=True, text=True, check=True, env=env
    )
    assert done.stdout == render()
