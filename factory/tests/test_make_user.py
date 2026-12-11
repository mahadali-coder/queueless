"""`make user` (issue #45): one target in the starter's Makefile with a fixed contract, so a
project built in several way branches does not add it by hand in each.

make user EMAIL=<email> [ROLE=<role>] [PARENT=<email>] runs the project's own command,
`backend/src/app/user.py` (`python -m app.user`, from the top folder), with the values in
NEW_USER_EMAIL, NEW_USER_ROLE and NEW_USER_PARENT. Only the command line counts. The command
prints the new password alone on the last line of its output."""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from make_helpers import copy_makefiles, makefile_text

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(shutil.which("make") is None, reason="make is not installed")
SHOW = ("import json, os, sys; print(json.dumps({k: os.environ.get(k) for k in "
        "('NEW_USER_EMAIL', 'NEW_USER_ROLE', 'NEW_USER_PARENT')})); print('the-password')")


def make(tmp_path, *words, command=True, env=None):
    copy_makefiles(tmp_path)
    (tmp_path / "show.py").write_text(SHOW)
    if command:
        (tmp_path / "backend" / "src" / "app").mkdir(parents=True, exist_ok=True)
        (tmp_path / "backend" / "src" / "app" / "user.py").write_text("")
    clean = {k: v for k, v in (env or os.environ).items() if k not in ("EMAIL", "ROLE", "PARENT")}
    return subprocess.run(["make", "-s", "user", f"BACKEND_RUN=python3 {tmp_path / 'show.py'}",
                           *words], cwd=tmp_path, capture_output=True, text=True, check=False,
                          env={**clean, **(env or {})})


def test_the_makefile_has_a_user_target():
    text = makefile_text()
    assert "\nuser:\n" in text
    assert "user" in text.split(".PHONY:", 1)[1].splitlines()[0].split()


def test_it_runs_the_projects_command_with_the_values_and_ends_with_the_password(tmp_path):
    done = make(tmp_path, "EMAIL=a@example.org", "ROLE=parent", "PARENT=p@example.org")
    assert done.returncode == 0, done.stderr
    values = json.loads(done.stdout.splitlines()[0])
    assert values == {"NEW_USER_EMAIL": "a@example.org", "NEW_USER_ROLE": "parent",
                      "NEW_USER_PARENT": "p@example.org"}
    assert done.stdout.splitlines()[-1] == "the-password"


def test_role_and_parent_may_be_left_out(tmp_path):
    done = make(tmp_path, "EMAIL=a@example.org")
    assert done.returncode == 0, done.stderr
    values = json.loads(done.stdout.splitlines()[0])
    assert values == {"NEW_USER_EMAIL": "a@example.org", "NEW_USER_ROLE": "",
                      "NEW_USER_PARENT": ""}


@pytest.mark.parametrize("email", ["a;touch pwned", "$$(touch pwned)", "-x"])
def test_the_values_reach_the_command_as_they_are(tmp_path, email):
    done = make(tmp_path, f"EMAIL={email}")
    assert done.returncode == 0, done.stderr
    assert not (tmp_path / "pwned").exists()
    assert json.loads(done.stdout.splitlines()[0])["NEW_USER_EMAIL"] == email.replace("$$", "$")


def test_values_from_the_shell_do_not_count(tmp_path):
    # EMAIL is often set in a shell already; it must not make an account for that address.
    env = {**os.environ, "EMAIL": "me@example.org", "ROLE": "parent"}
    done = make(tmp_path, env=env)
    assert done.returncode == 2
    assert "make user EMAIL=<email>" in done.stderr
    done = make(tmp_path, "EMAIL=a@example.org", env=env)
    assert json.loads(done.stdout.splitlines()[0])["NEW_USER_ROLE"] == ""


def test_a_project_with_no_user_command_is_told_what_to_add(tmp_path):
    done = make(tmp_path, "EMAIL=a@example.org", command=False)
    assert done.returncode == 2
    assert "backend/src/app/user.py" in done.stderr
    assert done.stdout == ""


def test_the_guide_states_the_contract():
    guide = (ROOT / "docs" / "guides" / "code-skeleton.md").read_text(encoding="utf-8")
    part = guide.split("### make user", 1)[1].split("\n## ", 1)[0]
    for words in ("`user.py` in `backend/src/app/`", "NEW_USER_EMAIL", "NEW_USER_ROLE",
                  "NEW_USER_PARENT", "last line", "command line"):
        assert words in part, words


def test_the_real_backend_run_finds_the_projects_command(tmp_path):
    # Issue #74: the backend is no package (package = false), so `python -m app.user` from the
    # top folder finds `app` only when the target puts backend/src on the path. The real
    # BACKEND_RUN runs here, against a copy of the backend's own project files and a small
    # user.py; no account is made and no database is needed. A PYTHONPATH that is set already
    # is kept.
    if shutil.which("uv") is None:
        pytest.skip("uv is not installed")
    copy_makefiles(tmp_path)
    backend = tmp_path / "backend"
    (backend / "src" / "app").mkdir(parents=True)
    for name in ("pyproject.toml", "uv.lock"):
        shutil.copyfile(ROOT / "backend" / name, backend / name)
    (backend / "src" / "app" / "__init__.py").write_text("")
    (backend / "src" / "app" / "user.py").write_text(
        "import os\nimport kept_mark\n"
        "print(os.environ['NEW_USER_EMAIL'], kept_mark.MARK)\nprint('the-password')\n")
    extra = tmp_path / "extra"
    extra.mkdir()
    (extra / "kept_mark.py").write_text("MARK = 'kept'\n")
    env = {k: v for k, v in os.environ.items()
           if k not in ("EMAIL", "ROLE", "PARENT", "VIRTUAL_ENV", "BACKEND_RUN")}
    done = subprocess.run(["make", "-s", "user", "EMAIL=a@example.org"], cwd=tmp_path,
                          capture_output=True, text=True, check=False,
                          env={**env, "PYTHONPATH": str(extra)})
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines()[0] == "a@example.org kept"
    assert done.stdout.splitlines()[-1] == "the-password"
