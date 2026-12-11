"""`make mutation` with no service code: one line and a good end, and mutmut is not started.

The real Makefile and the real script run in `tmp_path`. `uv` is a stand-in that writes down
how it was called."""
import os
import subprocess
from pathlib import Path

import pytest

from make_helpers import copy_makefiles

ROOT = Path(__file__).resolve().parents[2]
NOTHING = "mutation: there is no service code to change yet"
SERVICES = "backend/src/app/services"
MODULES = "backend/src/app/modules"


def write(path: Path, text: str = "") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def make_mutation(tmp_path: Path, files: dict[str, str], uv_exit: int = 0):
    """Run `make mutation` in a copy that holds the given files. Gives the result and the
    calls of the stand-in `uv`, each as "<folder it ran in>: <its arguments>"."""
    top = tmp_path / "top"
    top.mkdir(parents=True, exist_ok=True)
    copy_makefiles(top)
    script = write(top / "factory/scripts/mutation.sh",
                   (ROOT / "factory/scripts/mutation.sh").read_text(encoding="utf-8"))
    script.chmod(0o755)
    for name, text in files.items():
        write(top / name, text)
    calls = tmp_path / "calls.txt"
    uv = write(tmp_path / "bin/uv", "#!/bin/sh\n"
               f'echo "$(basename "$(pwd)"): $*" >> "{calls}"\nexit {uv_exit}\n')
    uv.chmod(0o755)
    # HOME is an empty folder: the Makefile puts $(HOME)/.local/bin first on the search path,
    # and the real uv may be there. No flag of a `make` that runs the tests is passed on.
    home = tmp_path / "home"
    home.mkdir()
    drop = ("MAKEFLAGS", "MFLAGS", "MAKELEVEL", "MAKEOVERRIDES")
    env = {**{k: v for k, v in os.environ.items() if k not in drop},
           "HOME": str(home), "PATH": f"{tmp_path / 'bin'}:/usr/bin:/bin"}
    done = subprocess.run(["make", "mutation"], cwd=top, env=env, capture_output=True,
                          text=True, check=False)
    return done, (calls.read_text().splitlines() if calls.exists() else [])


@pytest.mark.parametrize("files", [
    {},
    {f"{SERVICES}/__init__.py": ""},
    {f"{SERVICES}/__init__.py": "", f"{MODULES}/__init__.py": "",
     f"{MODULES}/registry.py": "def routers():\n    return []\n"},
    {f"{SERVICES}/limits.py": '"""The limits.\n\ndefault is 3.\n"""\n# def later(): pass\n'
                              "LIMIT = 3\n"},
    {f"{MODULES}/orders/routes.py": "def route():\n    return 1\n",
     f"{MODULES}/orders/service.py": "# nothing yet\n"},
    {f"{SERVICES}/notes.txt": "def not_python():\n"},
], ids=["no backend", "an empty file", "the starter after the reset", "no function",
        "a function in a route only", "a file that is not python"])
def test_with_no_service_code_it_says_so_and_ends_well(tmp_path, files):
    done, calls = make_mutation(tmp_path, files)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == NOTHING
    assert calls == []                              # mutmut was not started


@pytest.mark.parametrize("files", [
    {f"{SERVICES}/health.py": "def check() -> str:\n    return 'ok'\n"},
    {f"{SERVICES}/deep/more.py": "class A:\n    def run(self):\n        return 1\n"},
    {f"{SERVICES}/later.py": "async def wait():\n    return 1\n"},
    {f"{SERVICES}/__init__.py": "",
     f"{MODULES}/orders/service.py": "def total(a, b):\n    return a + b\n"},
], ids=["a service", "a method in a folder below", "an async function", "a module's service"])
def test_with_service_code_the_real_command_runs_in_the_backend(tmp_path, files):
    done, calls = make_mutation(tmp_path, files)
    assert done.returncode == 0, done.stderr
    assert NOTHING not in done.stdout
    assert calls == ["backend: run --frozen mutmut run", "backend: run --frozen mutmut results"]


def test_a_failed_run_of_the_real_command_still_fails(tmp_path):
    done, calls = make_mutation(
        tmp_path, {f"{SERVICES}/health.py": "def check():\n    return 1\n"}, uv_exit=1)
    assert done.returncode != 0
    assert calls == ["backend: run --frozen mutmut run"]


def test_the_guide_says_what_happens_with_no_service_code():
    guide = (ROOT / "docs/guides/code-skeleton.md").read_text(encoding="utf-8")
    part = guide.split("## Mutation testing", 1)[1].split("\n## ", 1)[0]
    assert NOTHING in part
