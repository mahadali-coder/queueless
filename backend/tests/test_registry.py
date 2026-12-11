import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from app.main import create_app
from app.modules import registry

BACKEND = Path(__file__).resolve().parents[1]
MODULES = BACKEND / "src" / "app" / "modules"
MODULE_NAMES = sorted(init.parent.name for init in MODULES.glob("*/__init__.py"))


# spec: PLAT-20
def test_the_app_serves_every_router_of_the_registry() -> None:
    # This FastAPI keeps an included router as one object in app.routes, so ask the description.
    served = set(create_app().openapi()["paths"])
    routers = registry.routers()
    # A project started with `make new-project` has no module: the list is empty and only the
    # routes of the app itself are served.
    assert routers or not MODULE_NAMES
    assert "/health" in served
    for router in routers:
        assert router.routes
        for route in router.routes:
            assert getattr(route, "path", None) in served


# spec: PLAT-20
def test_the_registry_file_has_one_line_per_module() -> None:
    lines = (MODULES / "registry.py").read_text(encoding="utf-8").splitlines()
    names = MODULE_NAMES
    assert (MODULES / "registry.py").is_file()
    for name in names:
        assert lines.count(f"from app.modules.{name} import routes as {name}") == 1, name
        assert lines.count(f"        {name}.router,") == 1, name
    imported = [m for line in lines if (m := re.match(r"from app\.modules\.(\w+) import", line))]
    listed = [m for line in lines if (m := re.match(r" {8}(\w+)\.router,$", line))]
    assert sorted(m.group(1) for m in imported) == names
    assert sorted(m.group(1) for m in listed) == names


@pytest.mark.skipif(
    not MODULE_NAMES,
    reason="no module in this project; the made-up case below runs",
)
def test_a_registry_line_for_a_module_that_is_gone_stops_the_app(tmp_path: Path) -> None:
    source = tmp_path / "src"
    shutil.copytree(BACKEND / "src", source, ignore=shutil.ignore_patterns("__pycache__"))
    gone = MODULE_NAMES[0]
    shutil.rmtree(source / "app" / "modules" / gone)
    assert_the_app_stops(tmp_path, source, gone)


# spec: PLAT-20
def test_a_registry_line_for_a_made_up_module_that_is_gone_stops_the_app(tmp_path: Path) -> None:
    # Holds with and without a module in the project: the module is made up in a copy.
    source = tmp_path / "src"
    shutil.copytree(BACKEND / "src", source, ignore=shutil.ignore_patterns("__pycache__"))
    registry_file = source / "app" / "modules" / "registry.py"
    text = registry_file.read_text(encoding="utf-8")
    madeup = "from app.modules.madeup import routes as madeup\n"
    anchor = "from fastapi import APIRouter\n"
    text = text.replace(anchor, anchor + madeup)
    text = text.replace("    return [\n", "    return [\n        madeup.router,\n")
    registry_file.write_text(text, encoding="utf-8")
    assert_the_app_stops(tmp_path, source, "madeup")


def assert_the_app_stops(tmp_path: Path, source: Path, gone: str) -> None:
    env = {**os.environ, "PYTHONPATH": str(source)}
    done = subprocess.run(
        [sys.executable, "-c", "import app.main"],
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp_path,
    )
    assert done.returncode != 0
    assert f"app.modules.{gone}" in done.stderr
