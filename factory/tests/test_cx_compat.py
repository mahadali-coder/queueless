import json
import os
import signal
import subprocess
from pathlib import Path

import cx_compat
import cx_frontier_compat
import pytest


def test_the_command_names_the_profile_and_trusts_the_hook(tmp_path):
    args = cx_compat.driver("mine", tmp_path).command("do this")
    assert args[:2] == ["codex", "exec"] and args[-1] == "do this"
    assert args[args.index("--profile") + 1] == "mine"
    assert {"--oss", "--json", "--dangerously-bypass-hook-trust",
            "--dangerously-bypass-approvals-and-sandbox"} <= set(args)


def test_the_driver_offers_the_hook_before_a_command_and_a_patch(tmp_path):
    driver = cx_compat.driver("mine", tmp_path)
    assert driver.offers == frozenset({"write"}) and driver.close_stdin is True
    assert driver.key == "codex-local" and driver.settings == ".codex/hooks.json"


def test_the_session_gets_a_copy_of_the_config_and_never_the_sign_in(tmp_path):
    home, clone, work = tmp_path / "codex", tmp_path / "clone", tmp_path / "work"
    home.mkdir()
    clone.mkdir()
    (home / "config.toml").write_text('model = "x"\n', encoding="utf-8")
    (home / "mine.config.toml").write_text('model = "y"\n', encoding="utf-8")
    (home / "auth.json").write_text("{}", encoding="utf-8")
    (home / "history.jsonl").write_text("", encoding="utf-8")
    driver = cx_compat.driver("mine", home)
    driver.set_up(tmp_path, clone, work)
    copied = sorted(path.name for path in (work / "codex-home").iterdir())
    assert copied == ["config.toml", "mine.config.toml"]
    text = (work / "codex-home" / "config.toml").read_text(encoding="utf-8")
    assert text.startswith('model = "x"\n') and f'[projects."{clone}"]' in text
    assert json.loads((clone / ".codex" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
    env = driver.environment({"PATH": "/bin"}, work / "trace.txt", work)
    assert env["CODEX_HOME"] == str(work / "codex-home")
    assert env["FACTORY_COMPAT_TRACE"] == str(work / "trace.txt")


def test_without_a_profile_the_test_does_not_start(tmp_path, capsys):
    (tmp_path / ".factory").mkdir()
    (tmp_path / ".factory" / "local.env").write_text(
        "LOCAL_BASE_URL=http://localhost:8000/v1\nLOCAL_CODING_MODEL=a\nLOCAL_FAST_MODEL=b\n",
        encoding="utf-8")
    assert cx_compat.main(root=tmp_path, which=lambda name: "/usr/bin/codex") == 2
    assert "CODEX_PROFILE" in capsys.readouterr().err


def test_the_shells_working_folder_is_not_passed_on(tmp_path):
    env = cx_compat.driver("mine", tmp_path).environment(
        {"PATH": "/bin", "PWD": "/the/real/repo"}, tmp_path / "t", tmp_path)
    assert "PWD" not in env


def _run(tmp_path, capsys, home_files):
    (tmp_path / ".factory").mkdir()
    (tmp_path / ".factory" / "local.env").write_text(
        "LOCAL_BASE_URL=http://localhost:8000/v1\nLOCAL_CODING_MODEL=a\nLOCAL_FAST_MODEL=b\n"
        "CODEX_PROFILE=mine\n", encoding="utf-8")
    home = tmp_path / "codex"
    home.mkdir()
    for name, text in home_files.items():
        (home / name).write_text(text, encoding="utf-8")
    code = cx_compat.main(environ={"CODEX_HOME": str(home)}, root=tmp_path,
                          which=lambda name: None)
    return code, capsys.readouterr().err


def test_a_missing_config_file_stops_the_test(tmp_path, capsys):
    code, err = _run(tmp_path, capsys, {"mine.config.toml": ""})
    assert code == 2 and "config.toml" in err and "CODEX_PROFILE" in err


def test_a_profile_found_nowhere_stops_the_test(tmp_path, capsys):
    code, err = _run(tmp_path, capsys, {"config.toml": '[profiles.other]\nmodel = "x"\n'})
    assert code == 2 and "CODEX_PROFILE" in err and "mine" in err and '"x"' not in err


def test_a_profile_file_or_a_profile_section_is_enough(tmp_path, capsys):
    for files in ({"config.toml": "", "mine.config.toml": ""},
                  {"config.toml": '[profiles.mine]\nmodel = "x"\n'}):
        sub = tmp_path / str(len(files["config.toml"]))
        sub.mkdir()
        code, err = _run(sub, capsys, files)
        assert "CODEX_PROFILE" not in err   # goes on to the tool check, which fails on `which`


def test_the_first_line_does_not_say_that_nothing_is_billed(tmp_path):
    line = cx_compat.driver("mine", tmp_path).first_line
    assert "Nothing is billed" not in line and "CODEX_PROFILE" in line


def test_the_first_line_says_that_the_session_runs_as_the_person(tmp_path):
    line = cx_compat.driver("mine", tmp_path).first_line
    assert line.startswith("It runs as you, with your shell's variables. ")


def test_frontier_compat_uses_the_persons_codex_home_and_drops_guard_control(tmp_path):
    driver = cx_frontier_compat.DRIVER
    assert driver.key == "codex" and driver.binary == "codex"
    assert driver.offers == frozenset({"write"}) and driver.settings == ".codex/hooks.json"
    args = driver.command("do this")
    assert args[:2] == ["codex", "exec"] and args[-1] == "do this"
    assert "--oss" not in args and "--profile" not in args          # the person's own model
    assert args[args.index("--disable") + 1] == "daemon_auto_start"
    environ = {"PATH": "/bin", "FACTORY_GUARD_CONTROL": "allow", "PWD": "/the/real/repo",
               "CODEX_HOME": "/the/persons/codex"}
    env = driver.environment(environ, tmp_path / "trace.txt", tmp_path)
    assert "FACTORY_GUARD_CONTROL" not in env and "PWD" not in env
    assert env["CODEX_HOME"] == "/the/persons/codex"            # its sign-in, never copied
    assert env["FACTORY_COMPAT_TRACE"] == str(tmp_path / "trace.txt")
    assert "CODEX_HOME" not in driver.environment({"PATH": "/bin"}, tmp_path / "t", tmp_path)
    clone, work = tmp_path / "clone", tmp_path / "work"
    clone.mkdir()
    driver.set_up(tmp_path, clone, work)
    assert json.loads((clone / ".codex" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
    assert not (work / "codex-home").exists()
    assert "own sign-in" in driver.first_line


def test_frontier_compat_runs_acceptance_and_compat(monkeypatch, tmp_path):
    seen = []
    home = {"CODEX_HOME": str(tmp_path)}
    monkeypatch.setattr(cx_frontier_compat.acceptance, "main",
                        lambda driver, *rest: seen.append(("acceptance", driver.key)) or 0)
    monkeypatch.setattr(cx_frontier_compat.compat_core, "main",
                        lambda driver, *rest: seen.append(("compat", driver.key)) or 0)
    assert cx_frontier_compat.main(["acceptance"], environ=home) == 0
    assert cx_frontier_compat.main([], environ=home) == 0
    assert seen == [("acceptance", "codex"), ("compat", "codex")]


def test_frontier_compat_offers_no_trial(capsys):
    assert cx_frontier_compat.main(["trial"], environ={}) == 2
    assert "not offered" in capsys.readouterr().err


# --- the person's config.toml after `make compat TOOL=codex` (issue #109) ----------------------

TRUST = '\n[projects."/tmp/factory-compat-x/a/repo"]\ntrust_level = "trusted"\n'
MINE = (b'model = "mine"\n\n# my own note \xc3\xa9\r\n'
        b'[projects."/home/me/work"]\ntrust_level = "trusted"\n')


def codex_home(tmp_path, text=MINE):
    home = tmp_path / "codex-home"
    home.mkdir()
    if text is not None:
        (home / "config.toml").write_bytes(text)
    return home


def a_session_that_trusts(home, then=None):
    """A fake Codex run: it adds a trust entry for its temp folder, as Codex 0.163.0 does."""
    seen = {}

    def run(driver, *rest):
        backup = home / cx_frontier_compat.BACKUP
        seen["backup"] = backup.read_bytes() if backup.exists() else None
        config = home / "config.toml"
        old = config.read_text(encoding="utf-8") if config.exists() else ""
        config.write_text(old + TRUST, encoding="utf-8")
        if then is not None:
            then()
        return 2
    return run, seen


def test_after_compat_the_codex_config_is_byte_for_byte_as_before(tmp_path, monkeypatch,
                                                                    capsys):
    home = codex_home(tmp_path)
    run, seen = a_session_that_trusts(home)
    monkeypatch.setattr(cx_frontier_compat.compat_core, "main", run)
    assert cx_frontier_compat.main([], environ={"CODEX_HOME": str(home)}) == 2
    assert (home / "config.toml").read_bytes() == MINE
    # On disk while the run is on, for a kill -9: a TOML comment with the run's PID, then the
    # old file, so the backup is still a config Codex can read.
    first, rest = seen["backup"].split(b"\n", 1)
    assert first.startswith(b"# ") and str(os.getpid()).encode() in first and rest == MINE
    assert not (home / cx_frontier_compat.BACKUP).exists()
    assert "put back" in capsys.readouterr().out


def test_after_acceptance_the_codex_config_is_byte_for_byte_as_before(tmp_path, monkeypatch):
    home = codex_home(tmp_path)
    run, _ = a_session_that_trusts(home)
    monkeypatch.setattr(cx_frontier_compat.acceptance, "main", run)
    cx_frontier_compat.main(["acceptance"], environ={"CODEX_HOME": str(home)})
    assert (home / "config.toml").read_bytes() == MINE
    assert not (home / cx_frontier_compat.BACKUP).exists()


def test_the_home_is_found_from_home_when_codex_home_is_not_set(tmp_path, monkeypatch):
    home = tmp_path / "me" / ".codex"
    home.mkdir(parents=True)
    (home / "config.toml").write_bytes(MINE)
    run, _ = a_session_that_trusts(home)
    monkeypatch.setattr(cx_frontier_compat.compat_core, "main", run)
    cx_frontier_compat.main([], environ={"HOME": str(tmp_path / "me")})
    assert (home / "config.toml").read_bytes() == MINE


@pytest.mark.parametrize("error", [KeyboardInterrupt, RuntimeError])
def test_the_config_is_put_back_after_ctrl_c_or_a_crash(tmp_path, monkeypatch, error):
    home = codex_home(tmp_path)

    def stop():
        raise error()
    run, _ = a_session_that_trusts(home, stop)
    monkeypatch.setattr(cx_frontier_compat.compat_core, "main", run)
    with pytest.raises(error):
        cx_frontier_compat.main([], environ={"CODEX_HOME": str(home)})
    assert (home / "config.toml").read_bytes() == MINE
    assert not (home / cx_frontier_compat.BACKUP).exists()


@pytest.mark.parametrize("number", [signal.SIGTERM, signal.SIGHUP])
def test_the_config_is_put_back_when_the_run_is_terminated(tmp_path, monkeypatch, number):
    home = codex_home(tmp_path)
    before = signal.getsignal(signal.SIGTERM), signal.getsignal(signal.SIGHUP)
    run, _ = a_session_that_trusts(home, lambda: os.kill(os.getpid(), number))
    monkeypatch.setattr(cx_frontier_compat.compat_core, "main", run)
    with pytest.raises(SystemExit) as stop:
        cx_frontier_compat.main([], environ={"CODEX_HOME": str(home)})
    assert stop.value.code == 128 + number
    assert (home / "config.toml").read_bytes() == MINE
    assert (signal.getsignal(signal.SIGTERM), signal.getsignal(signal.SIGHUP)) == before


def test_a_config_that_did_not_exist_is_removed_again(tmp_path, monkeypatch):
    home = codex_home(tmp_path, text=None)
    run, seen = a_session_that_trusts(home)
    monkeypatch.setattr(cx_frontier_compat.compat_core, "main", run)
    cx_frontier_compat.main([], environ={"CODEX_HOME": str(home)})
    assert list(home.iterdir()) == []
    # A marker, so a kill -9 cannot leave Codex's new file looking like the person's own.
    assert b"no config.toml" in seen["backup"] and seen["backup"].count(b"\n") == 1


def test_a_config_that_codex_did_not_change_is_not_written(tmp_path, monkeypatch):
    home = codex_home(tmp_path)
    stamp = (home / "config.toml").stat().st_mtime_ns
    monkeypatch.setattr(cx_frontier_compat.compat_core, "main", lambda *rest: 0)
    assert cx_frontier_compat.main([], environ={"CODEX_HOME": str(home)}) == 0
    assert (home / "config.toml").stat().st_mtime_ns == stamp
    assert not (home / cx_frontier_compat.BACKUP).exists()


def test_the_put_back_file_keeps_its_mode_and_its_link(tmp_path, monkeypatch):
    home = codex_home(tmp_path, text=None)
    real = tmp_path / "dotfiles" / "codex.toml"
    real.parent.mkdir()
    real.write_bytes(MINE)
    real.chmod(0o600)
    (home / "config.toml").symlink_to(real)

    def replace_the_link(driver, *rest):    # a tool that writes a new file over the link
        (home / "config.toml").unlink()
        (home / "config.toml").write_text(MINE.decode() + TRUST, encoding="utf-8")
        return 0
    monkeypatch.setattr(cx_frontier_compat.compat_core, "main", replace_the_link)
    cx_frontier_compat.main([], environ={"CODEX_HOME": str(home)})
    assert (home / "config.toml").is_symlink() and (home / "config.toml").resolve() == real
    assert real.read_bytes() == MINE and real.stat().st_mode & 0o777 == 0o600


def test_a_dangling_link_stays_the_same_link(tmp_path, monkeypatch, capsys):
    """Review of #281, point 2: a link to a missing file is kept, and nothing is made at its
    target."""
    home = codex_home(tmp_path, text=None)
    gone = tmp_path / "dotfiles" / "codex.toml"
    (home / "config.toml").symlink_to(gone)
    for how in ("through the link", "over the link"):
        def write(driver, *rest, how=how):
            if how == "over the link":
                (home / "config.toml").unlink()
            else:
                gone.parent.mkdir(exist_ok=True)
            (home / "config.toml").write_text(TRUST, encoding="utf-8")
            return 0
        monkeypatch.setattr(cx_frontier_compat.compat_core, "main", write)
        cx_frontier_compat.main([], environ={"CODEX_HOME": str(home)})
        assert (home / "config.toml").is_symlink(), how
        assert os.readlink(home / "config.toml") == str(gone), how
        assert not gone.exists(), how
        assert not (home / cx_frontier_compat.BACKUP).exists(), how


def dead_pid() -> int:
    child = subprocess.Popen(["true"])
    child.wait()
    return child.pid


@pytest.mark.parametrize("left", ["dead", "unknown"])
def test_a_backup_left_by_a_killed_run_stops_the_next_run(tmp_path, monkeypatch, capsys, left):
    home = codex_home(tmp_path)
    text = (f"# make compat, run {dead_pid()}: old\nthe old one\n".encode() if left == "dead"
            else b"the old one\n")
    (home / cx_frontier_compat.BACKUP).write_bytes(text)
    called = []
    monkeypatch.setattr(cx_frontier_compat.compat_core, "main",
                        lambda *rest: called.append(1) or 0)
    assert cx_frontier_compat.main([], environ={"CODEX_HOME": str(home)}) == 2
    assert called == []
    assert (home / cx_frontier_compat.BACKUP).read_bytes() == text
    assert (home / "config.toml").read_bytes() == MINE
    err = capsys.readouterr().err
    assert str(home / cx_frontier_compat.BACKUP) in err and "stopped" in err
    assert "still on" not in err


def test_a_second_run_at_the_same_time_stops_and_leaves_the_first_ones_backup(
        tmp_path, monkeypatch, capsys):
    """Review of #281, point 1: run B must not say "left from a stopped run" while run A is
    on, and must never delete A's backup."""
    home = codex_home(tmp_path)
    environ = {"CODEX_HOME": str(home)}
    seen = {}

    def run_b():
        seen["b"] = cx_frontier_compat.main([], environ=environ)
        seen["err"] = capsys.readouterr().err
        seen["backup"] = (home / cx_frontier_compat.BACKUP).exists()
    run, _ = a_session_that_trusts(home, run_b)
    monkeypatch.setattr(cx_frontier_compat.compat_core, "main", run)
    cx_frontier_compat.main([], environ=environ)
    assert seen["b"] == 2 and seen["backup"] is True
    assert "still on" in seen["err"] and str(os.getpid()) in seen["err"]
    assert (home / "config.toml").read_bytes() == MINE      # A put back its own change
    assert not (home / cx_frontier_compat.BACKUP).exists()


def test_the_backup_is_made_in_one_exclusive_step(tmp_path, monkeypatch, capsys):
    """A backup that appears between the read and the write is not written over."""
    home = codex_home(tmp_path)
    real_link = os.link

    def someone_else_first(source, target, *rest, **kw):
        Path(target).write_bytes(f"# make compat, run {os.getpid()}: x\n".encode())
        return real_link(source, target, *rest, **kw)
    monkeypatch.setattr(cx_frontier_compat.os, "link", someone_else_first)
    monkeypatch.setattr(cx_frontier_compat.compat_core, "main", lambda *rest: 0)
    assert cx_frontier_compat.main([], environ={"CODEX_HOME": str(home)}) == 2
    assert (home / cx_frontier_compat.BACKUP).read_bytes().endswith(b": x\n")
    assert "still on" in capsys.readouterr().err
    assert sorted(path.name for path in home.iterdir()) == ["config.toml",
                                                            cx_frontier_compat.BACKUP]
