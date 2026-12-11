"""#422: what ./factory-setup and ./install.sh start gets the person's own environment. The
wrapper and `uv run` change PYTHONPATH, PATH, VIRTUAL_ENV, UV, UV_RUN_RECURSION_DEPTH and (where
Python coerces the C locale) LC_CTYPE; each wrapper keeps the person's values aside and the
Python puts them back before it starts anything. Only the folders a wrapper adds on purpose stay
on PATH. The real wrappers run here, with the real uv; only their last word is changed, so that
the Python prints the environment its children would get."""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

import child_env
from gate_helpers import frozen_wrapper

TOP = Path(__file__).resolve().parents[2]
UV = shutil.which("uv")
SETUP_DUMP = ("import json, os; from setup import main; main.give_back_the_persons_environment(); "
              "print(json.dumps(dict(os.environ)))")
INSTALL_DUMP = ("import json, os, sys; sys.path.insert(0, 'factory/scripts'); "
                "import install_machine as m; m.this_machine(); "
                "print(json.dumps(m._child(None)))")
UV_OWN = ("VIRTUAL_ENV", "UV", "UV_RUN_RECURSION_DEPTH")
pytestmark = pytest.mark.skipif(UV is None, reason="uv is not on PATH")


def person(tmp_path: Path, **extra: str) -> dict[str, str]:
    """A person's shell: uv on PATH, a home, no locale (Python coerces it), and `extra`."""
    folder = tmp_path / "uv-bin"
    folder.mkdir(exist_ok=True)
    link = folder / "uv"
    if not link.exists():
        link.symlink_to(UV)
    return {"PATH": f"{folder}:/usr/bin:/bin", "HOME": os.environ.get("HOME", str(tmp_path)),
            **extra}


def shell_env(env: dict[str, str]) -> dict[str, str]:
    """What /bin/sh itself gives a child, before any wrapper."""
    done = subprocess.run(["/bin/sh", "-c", "env -0"], env=env, capture_output=True, text=True,
                          check=True, cwd=TOP)
    return dict(item.split("=", 1) for item in done.stdout.split("\0") if "=" in item)


def last_word(wrapper_text: str, old: str, code: str) -> str:
    assert wrapper_text.count(old) == 1, old
    return wrapper_text.replace(old, f"python -c \"{code}\"")


def run_setup_wrapper(tmp_path: Path, env: dict[str, str]) -> dict[str, str]:
    wrapper = frozen_wrapper(tmp_path)
    wrapper.write_text(last_word(wrapper.read_text(), 'python -m setup.main "$@"', SETUP_DUMP))
    done = subprocess.run([str(wrapper)], env=env, capture_output=True, text=True, check=False,
                          cwd=TOP, timeout=300)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout.strip().splitlines()[-1])


def run_installer(tmp_path: Path, env: dict[str, str]) -> dict[str, str]:
    text = (TOP / "install.sh").read_text()
    old_here = 'here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd) || exit 1\n'
    assert text.count(old_here) == 1
    text = text.replace(old_here, f"here={TOP}\n")
    text = last_word(text, 'python factory/scripts/install_machine.py "$@"', INSTALL_DUMP)
    script = tmp_path / "install.sh"
    script.write_text(text)
    done = subprocess.run(["/bin/sh", str(script)], env=env, capture_output=True, text=True,
                          check=False, cwd=TOP, timeout=300)
    assert done.returncode == 0, done.stdout + done.stderr
    return json.loads(done.stdout.strip().splitlines()[-1])


def same_but(seen: dict[str, str], before: dict[str, str], **changed: str) -> None:
    """`seen` is `before` with only `changed` set. `_` (the shell's last word), OLDPWD (the
    folder before install.sh's own `cd`) and SHLVL (how deep the shells are) are the shell's, as
    in any script; __CF_USER_TEXT_ENCODING is set by macOS itself (#457)."""
    want = {**before, **changed}
    for one in (seen, want):
        for name in ("_", "OLDPWD", "SHLVL", "__CF_USER_TEXT_ENCODING"):
            one.pop(name, None)
    assert seen == want


@pytest.mark.parametrize("extra", [
    {},
    {"PYTHONPATH": "/opt/mine", "VIRTUAL_ENV": "/opt/venv", "LC_CTYPE": "C", "UV": "/opt/uv"},
])
def test_set_up_gives_what_it_starts_the_persons_environment(tmp_path, extra):
    env = person(tmp_path, **extra)
    seen = run_setup_wrapper(tmp_path, env)
    before = shell_env(env)
    same_but(seen, before, PATH=f"{env['HOME']}/.local/bin:{before['PATH']}")
    assert not [name for name in seen if name.startswith(child_env.PERSON_PREFIX)]


@pytest.mark.parametrize("extra", [{}, {"VIRTUAL_ENV": "/opt/venv", "UV_RUN_RECURSION_DEPTH": "3"}])
def test_the_installer_gives_what_it_starts_the_persons_environment(tmp_path, extra):
    env = person(tmp_path, **extra)
    seen = run_installer(tmp_path, env)
    before = shell_env(env)
    pnpm = f"{env['HOME']}/.local/share/pnpm"
    # Its own folders (the tools it gets) and settings are needed by what it starts.
    same_but(seen, before, PATH=f"{env['HOME']}/.local/bin:{pnpm}:{pnpm}/bin:{before['PATH']}",
             PNPM_HOME=pnpm, PYTHONUNBUFFERED="1")
    for name in child_env.INSTALLER_NOTES:
        assert name not in seen


def test_without_a_wrapper_nothing_changes(monkeypatch):
    environ = {"PATH": "/x", "VIRTUAL_ENV": "/v", "UV": "/u"}
    child_env.give_back(environ)
    assert environ == {"PATH": "/x", "VIRTUAL_ENV": "/v", "UV": "/u"}


def test_each_saved_value_comes_back_and_the_copies_go():
    environ = {"PATH": "/venv/bin:/x", "VIRTUAL_ENV": "/venv", "UV": "/u", "LC_CTYPE": "C.UTF-8",
               "FACTORY_PERSON_PATH": "set:/x", "FACTORY_PERSON_VIRTUAL_ENV": "unset",
               "FACTORY_PERSON_UV": "set:/mine", "FACTORY_PERSON_LC_CTYPE": "set:",
               "FACTORY_PERSON_PYTHONPATH": "unset"}
    child_env.give_back(environ)
    assert environ == {"PATH": "/x", "UV": "/mine", "LC_CTYPE": ""}


def test_the_wrappers_save_the_same_names_as_the_python_gives_back():
    names = " ".join(child_env.PERSON_NAMES)
    for wrapper in ("factory-setup", "install.sh"):
        assert f"for name in {names}; do" in (TOP / wrapper).read_text(), wrapper


def test_set_up_hands_the_persons_path_from_before_its_folder_only_to_the_installer(tmp_path):
    """#432: ./factory-setup puts ~/.local/bin in front of PATH. The PATH from before that goes
    to ./install.sh only (setup.machine.SHELL_PATH), so the installer can tell that a new
    terminal would not find the AI tools. No other child sees it."""
    env = person(tmp_path)
    wrapper = frozen_wrapper(tmp_path)
    dump = ("import json, os; from setup import main, machine; "
            "main.give_back_the_persons_environment(); "
            "print(json.dumps([machine.SHELL_PATH, dict(os.environ)]))")
    wrapper.write_text(last_word(wrapper.read_text(), 'python -m setup.main "$@"', dump))
    done = subprocess.run([str(wrapper)], env=env, capture_output=True, text=True, check=False,
                          cwd=TOP, timeout=300)
    assert done.returncode == 0, done.stderr
    kept, seen = json.loads(done.stdout.strip().splitlines()[-1])
    assert kept == {"path": shell_env(env)["PATH"]}
    assert "FACTORY_ORIGINAL_PATH" not in seen
