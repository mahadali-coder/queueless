"""`./factory-setup`: the wrapper, the menu and the paths that are not built yet."""
import os
import subprocess
from pathlib import Path

import pytest
from setup import main as setup_main

from gate_helpers import frozen_wrapper
from setup_fakes import FakeRun, ScriptedAsk

ROOT = Path(__file__).resolve().parents[2]
WRAPPER = ROOT / "factory-setup"
PATHS = ["New project", "Add to an existing repository", "Update", "Production"]


def test_menu_offers_the_four_paths_and_dispatches_new(monkeypatch):
    seen = []
    monkeypatch.setattr(setup_main, "new_project", lambda ctx, name: seen.append(name) or 0)
    ask = ScriptedAsk([0])
    assert setup_main.main([], ask=ask, run=FakeRun()) == 0
    assert ask.options == PATHS
    assert seen == [None]
    ask.finished()


def test_new_flag_skips_the_menu(monkeypatch):
    seen = []
    monkeypatch.setattr(setup_main, "new_project", lambda ctx, name: seen.append(name) or 0)
    ask = ScriptedAsk([])
    assert setup_main.main(["--new", "my-shop"], ask=ask, run=FakeRun()) == 0
    assert seen == ["my-shop"] and ask.questions == []


@pytest.mark.parametrize("argv", [["--existing", "x"], ["--update", "x"], ["--add", "production"],
                                  ["--join", "x"]])
def test_paths_not_built_yet_say_so(argv, capsys):
    ask = ScriptedAsk([])
    assert setup_main.main(argv, ask=ask, run=FakeRun()) == 2
    lines = capsys.readouterr().out.strip().splitlines()
    assert len(lines) == 1 and "not built yet" in lines[0] and "#292" in lines[0]


def test_renew_board_token_says_not_built_and_gives_the_steps_by_hand(capsys):
    ask = ScriptedAsk([])
    assert setup_main.main(["--renew-board-token"], ask=ask, run=FakeRun()) == 2
    out = capsys.readouterr().out
    assert "not built yet" in out and "#292" in out
    assert "gh secret set BOARD_TOKEN --repo" in out
    assert "https://github.com/settings/personal-access-tokens/new" in out
    assert not any("--renew-board-token" in line for line in out.splitlines())


@pytest.mark.parametrize("choice", [1, 2, 3])
def test_menu_paths_not_built_yet_say_so(choice, capsys):
    assert setup_main.main([], ask=ScriptedAsk([choice]), run=FakeRun()) == 2
    assert "#292" in capsys.readouterr().out


def test_two_paths_at_once_are_refused():
    with pytest.raises(SystemExit) as stopped:
        setup_main.main(["--new", "a", "--ai"], ask=ScriptedAsk([]), run=FakeRun())
    assert stopped.value.code == 2


def test_the_real_wrapper_still_runs_uv_locked():
    """frozen_wrapper (gate_helpers) edits a copy of this line; the real one stays --locked."""
    assert "uv run --locked --project" in WRAPPER.read_text()


def test_wrapper_help_lists_the_paths(tmp_path):
    done = subprocess.run([str(frozen_wrapper(tmp_path)), "--help"], capture_output=True,
                          text=True, check=False)
    assert done.returncode == 0, done.stderr
    for flag in ("--new", "--existing", "--update", "--add", "--ai", "--join",
                 "--renew-board-token", "--verbose"):
        assert flag in done.stdout


def test_wrapper_without_uv_points_to_install_sh(tmp_path):
    env = {"PATH": str(tmp_path), "HOME": str(tmp_path)}
    done = subprocess.run(["/bin/sh", str(WRAPPER), "--help"], capture_output=True, text=True,
                          check=False, env=env, cwd=tmp_path)
    assert done.returncode == 1
    assert "./install.sh" in done.stdout + done.stderr
    assert os.access(WRAPPER, os.X_OK)


# --- issue #375: on a machine without uv the wrapper offers the installer, then goes on ---

FAKE_INSTALLER = """#!/bin/sh
echo "installer ran: $*"
/bin/mkdir -p "$HOME/.local/bin"
printf '#!/bin/sh\\necho "uv got: $*"\\n' > "$HOME/.local/bin/uv"
/bin/chmod +x "$HOME/.local/bin/uv"
"""


def wrapper_on_a_terminal(tmp_path, typed, installer=FAKE_INSTALLER):
    """The wrapper in a folder of its own, with no uv, and `typed` on a terminal."""
    import pty
    clone = tmp_path / "clone"
    clone.mkdir()
    (clone / "factory-setup").write_text(WRAPPER.read_text(encoding="utf-8"), encoding="utf-8")
    (clone / "install.sh").write_text(installer, encoding="utf-8")
    (clone / "install.sh").chmod(0o755)
    master, slave = pty.openpty()
    os.write(master, typed.encode())
    env = {"PATH": str(tmp_path / "empty"), "HOME": str(tmp_path)}
    try:
        return subprocess.run(["/bin/sh", str(clone / "factory-setup"), "--new", "demo"],
                              stdin=slave, capture_output=True, text=True, check=False,
                              env=env, cwd=clone, timeout=30)
    finally:
        os.close(master)
        os.close(slave)


def test_wrapper_without_uv_asks_runs_the_installer_and_goes_on(tmp_path):
    done = wrapper_on_a_terminal(tmp_path, "\n")       # Enter: the default is yes
    assert done.returncode == 0, done.stdout + done.stderr
    assert "Run ./install.sh now? [y/n, Enter = y]" in done.stdout
    # plain ./install.sh: the installer's default leaves the whole gate out (#376)
    assert "installer ran: \n" in done.stdout
    assert "uv got: run --locked --project" in done.stdout and "--new demo" in done.stdout


def test_wrapper_without_uv_stops_on_no(tmp_path):
    done = wrapper_on_a_terminal(tmp_path, "n\n")
    assert done.returncode == 1
    assert "installer ran" not in done.stdout and "./install.sh" in done.stdout


def test_wrapper_stops_when_the_installer_fails(tmp_path):
    done = wrapper_on_a_terminal(tmp_path, "y\n", "#!/bin/sh\nexit 3\n")
    assert done.returncode == 1
    assert "did not finish" in done.stdout and "uv got" not in done.stdout


def test_wrapper_without_uv_and_without_a_terminal_installs_nothing(tmp_path):
    clone = tmp_path / "clone"
    clone.mkdir()
    (clone / "factory-setup").write_text(WRAPPER.read_text(encoding="utf-8"), encoding="utf-8")
    (clone / "install.sh").write_text(FAKE_INSTALLER, encoding="utf-8")
    (clone / "install.sh").chmod(0o755)
    env = {"PATH": str(tmp_path / "empty"), "HOME": str(tmp_path)}
    done = subprocess.run(["/bin/sh", str(clone / "factory-setup"), "--new", "demo"],
                          stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False,
                          env=env, cwd=clone)
    assert done.returncode == 1
    assert "installer ran" not in done.stdout and "Run ./install.sh first" in done.stdout


def test_the_wrapper_is_a_control_file_everywhere():
    import guard
    assert "factory-setup" in guard.CONTROL_FILES
    for name in ("AGENTS.md", "docs/guides/the-gate.md"):
        assert "`factory-setup`" in (ROOT / name).read_text(encoding="utf-8"), name
    assert "/factory-setup " in (ROOT / "CODEOWNERS").read_text(encoding="utf-8")
    assert "| `factory-setup` | project owner |" in (ROOT / "OWNERS.md").read_text(encoding="utf-8")


# --- issue #421: the wrapper's PYTHONPATH is for set-up's own Python, never for what it starts ---

FAKE_UV = """#!/bin/sh
echo "PYTHONPATH=${PYTHONPATH-<unset>}"
echo "SAVED=${FACTORY_PERSON_PYTHONPATH-<unset>}"
"""


def wrapper_with_fake_uv(tmp_path, extra):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "uv").write_text(FAKE_UV)
    (bin_dir / "uv").chmod(0o755)
    env = {"PATH": f"{bin_dir}:/usr/bin:/bin", "HOME": str(tmp_path), **extra}
    done = subprocess.run(["/bin/sh", str(WRAPPER), "--help"], capture_output=True, text=True,
                          check=False, env=env, cwd=tmp_path)
    assert done.returncode == 0, done.stderr
    return dict(line.split("=", 1) for line in done.stdout.splitlines())


def test_wrapper_saves_that_the_person_had_no_pythonpath(tmp_path):
    seen = wrapper_with_fake_uv(tmp_path, {})
    assert seen["PYTHONPATH"].endswith("/factory/scripts")
    assert seen["SAVED"] == "unset"


def test_wrapper_saves_the_persons_own_pythonpath(tmp_path):
    seen = wrapper_with_fake_uv(tmp_path, {"PYTHONPATH": "/opt/mine"})
    assert seen["PYTHONPATH"].endswith("/factory/scripts:/opt/mine")
    assert seen["SAVED"] == "set:/opt/mine"


@pytest.mark.parametrize(("saved", "before", "after"), [
    ("unset", "/w/factory:/w/factory/scripts", None),
    ("set:/opt/mine", "/w/factory:/w/factory/scripts:/opt/mine", "/opt/mine"),
    ("set:", "/w/factory:/w/factory/scripts", ""),
])
def test_main_gives_what_it_starts_the_persons_own_pythonpath(monkeypatch, saved, before, after):
    monkeypatch.setenv("FACTORY_PERSON_PYTHONPATH", saved)
    monkeypatch.setenv("PYTHONPATH", before)
    seen = []
    monkeypatch.setattr(setup_main, "new_project",
                        lambda ctx, name: seen.append(os.environ.get("PYTHONPATH")) or 0)
    assert setup_main.main(["--new", "my-shop"], ask=ScriptedAsk([]), run=FakeRun()) == 0
    assert seen == [after]
    assert "FACTORY_PERSON_PYTHONPATH" not in os.environ


def test_main_without_the_wrapper_leaves_pythonpath_alone(monkeypatch):
    monkeypatch.delenv("FACTORY_PERSON_PYTHONPATH", raising=False)
    monkeypatch.setenv("PYTHONPATH", "/opt/mine")
    monkeypatch.setattr(setup_main, "new_project", lambda ctx, name: 0)
    assert setup_main.main(["--new", "my-shop"], ask=ScriptedAsk([]), run=FakeRun()) == 0
    assert os.environ["PYTHONPATH"] == "/opt/mine"
