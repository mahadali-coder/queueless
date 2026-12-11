"""make compat TOOL=codex: the smoke test, with Codex on the person's own sign-in.

The session uses the person's own Codex home: the sign-in of `codex login` is never copied, and
the factory hands Codex no key. The hooks are the ones of the Codex adapter: the guard before a
command and before a patch. One session runs; the checks of the other hooks are `not offered`.
It spends tokens of the person's own account. Never part of `make check`.

Codex adds a trust entry to the person's config.toml for each throwaway copy. After the run the
file is put back byte for byte (`config_kept`, issue #109).
"""
from __future__ import annotations

import os
import re
import shutil
import signal
import sys
import tempfile
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path

import cx_compat
import cx_generate

import acceptance
import compat_core
import trial

ROOT = Path(__file__).resolve().parents[3]


def environment(environ: Mapping[str, str], trace: Path, work: Path) -> dict[str, str]:
    """The person's shell, without the guard's control switch and the real folder. CODEX_HOME,
    when the person set it, stays: it holds their sign-in."""
    env = {key: value for key, value in environ.items() if key != "FACTORY_GUARD_CONTROL"}
    env.pop("PWD", None)    # a tool that trusts $PWD could write into the real repository
    env["FACTORY_COMPAT_TRACE"] = str(trace)
    return env


def command(prompt: str) -> list[str]:
    # The bypass flags are for this throwaway clone only (see the README). The daemon is off,
    # as in the project config: it would outlive the session.
    return ["codex", "exec", "--json", "--disable", "daemon_auto_start",
            "--dangerously-bypass-hook-trust", "--dangerously-bypass-approvals-and-sandbox",
            prompt]


def set_up(root: Path, clone: Path, work: Path) -> None:
    for name, content in cx_generate.render_machine(clone).items():
        path = clone / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")


DRIVER = compat_core.Driver(
    key="codex", label="Codex", binary="codex", command=command, environment=environment,
    version_label=cx_compat.version_label, set_up=set_up, close_stdin=True,
    offers=cx_compat.OFFERS, settings=cx_generate.HOOKS,
    validate_prompt=cx_compat.VALIDATE_PROMPT, checkers_outside=cx_compat.CHECKERS_OUTSIDE,
    first_line="It runs as you, with your own sign-in (codex login) and your own Codex "
               "settings. It is billed to your account.")


CONFIG = "config.toml"
# The person's config.toml as it was, kept next to it while a run is on (issue #109). A run that
# is killed outright (kill -9, a power cut) leaves it there, and the next run stops on it.
BACKUP = "config.toml.factory-compat-backup"
SIGNALS = (signal.SIGTERM, signal.SIGHUP)


class KeptError(Exception):
    """The config file cannot be kept safe, so the run does not start."""


def codex_home(environ: Mapping[str, str]) -> Path:
    return Path(environ.get("CODEX_HOME")
                or Path(environ.get("HOME") or Path.home()) / ".codex")


def _write(path: Path, data: bytes, mode: int | None) -> None:
    """Writes `data` in one step: a new file next to `path`, then a rename over it."""
    fd, name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        if mode is not None:
            os.chmod(name, mode)
        os.replace(name, path)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise


def _stop(number: int, frame: object) -> None:
    raise SystemExit(128 + number)


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True             # it is there, but runs as another user
    return True


def _held(backup: Path) -> KeptError:
    """Why a backup that is already there stops this run: another run is on, or one stopped."""
    try:
        first = backup.read_bytes().split(b"\n", 1)[0].decode("utf-8", "replace")
    except OSError:
        first = ""
    found = re.match(r"# make compat, run (\d+):", first)
    pid = int(found.group(1)) if found else None
    if pid is not None and _alive(pid):
        return KeptError(f"{backup} is there: another run is still on (PID {pid}). Wait for "
                         "it to end, then run this again.")
    run = f" (PID {pid})" if pid is not None else ""
    return KeptError(f"{backup} is left from a run{run} that stopped before it could put your "
                     f"Codex settings back. Its first line says what it holds: your {CONFIG} "
                     f"as it was before that run, or that you had none. Compare it with "
                     f"{CONFIG}, keep what you need, delete {backup.name}, then run this again.")


def _claim(backup: Path, data: bytes) -> None:
    """Makes the backup in one exclusive step: a new file, then a hard link to the backup's
    name, which fails when the name is taken. So two runs never both own it."""
    fd, name = tempfile.mkstemp(prefix=f".{backup.name}.", dir=backup.parent)
    try:
        with os.fdopen(fd, "wb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        try:
            os.link(name, backup)
        except FileExistsError:
            raise _held(backup) from None
    finally:
        Path(name).unlink(missing_ok=True)


@contextmanager
def config_kept(home: Path) -> Iterator[None]:
    """The person's Codex config.toml is byte for byte the same after the run, also after a
    failure, Ctrl-C, SIGTERM or SIGHUP. Codex adds a `[projects."<temp folder>"]` trust entry
    for each throwaway copy; this takes it out again by putting the old file back. A config that
    did not exist is removed. A link stays the same link, also when its target is missing, and
    a file keeps its mode.

    The backup's first line is a TOML comment with this run's PID; the old file follows. A run
    deletes only the backup it made."""
    config, backup = home / CONFIG, home / BACKUP
    if backup.exists() or backup.is_symlink():
        raise _held(backup)
    link = os.readlink(config) if config.is_symlink() else None
    target = config.resolve() if link is not None else config
    old: bytes | None
    mode: int | None
    try:
        old, mode = target.read_bytes(), target.stat().st_mode & 0o7777
    except FileNotFoundError:
        old, mode = None, None
    except OSError as error:
        raise KeptError(f"{config} cannot be read, so it could not be put back after the "
                        f"run: {error}") from error
    head = f"# make compat, run {os.getpid()}: "
    claimed = home.is_dir()     # no Codex home yet: nothing of the person's to keep
    if claimed:
        data = (head + f"your {CONFIG} as it was before the run.\n").encode() + old \
            if old is not None else \
            (head + f"you had no {CONFIG} before the run; delete the one Codex made.\n").encode()
        try:
            _claim(backup, data)
        except OSError as error:
            raise KeptError(f"a copy of {config} cannot be kept in {home}: {error}") from error
    handlers = {number: signal.signal(number, _stop) for number in SIGNALS}
    try:
        yield
    finally:
        try:
            changed = _put_back(config, target, link, old, mode)
        except OSError as error:
            print(f"compat: {config} could not be put back: {error}. "
                  + (f"Your old file is {backup}." if old is not None else
                     "You had no such file before the run."), file=sys.stderr)
        else:
            if claimed:
                backup.unlink(missing_ok=True)
            if changed:
                print(f"compat: your Codex settings ({config}) are put back as they were "
                      "before the run.")
        for number, handler in handlers.items():
            signal.signal(number, handler)


def _put_back(config: Path, target: Path, link: str | None, old: bytes | None,
              mode: int | None) -> bool:
    """Whether anything had to be put back."""
    changed = False
    if link is not None and not (config.is_symlink() and os.readlink(config) == link):
        config.unlink(missing_ok=True)
        os.symlink(link, config)
        changed = True
    if old is None:
        # Nothing was there: at the link's target (a link to a missing file), or at the name.
        path = target if link is not None else config
        if not (path.exists() or path.is_symlink()):
            return changed
        path.unlink()
        return True
    try:
        same = target.read_bytes() == old and target.stat().st_mode & 0o7777 == mode
    except FileNotFoundError:
        same = False
    if not same:
        _write(target, old, mode)
    return changed or not same


def main(argv: list[str] | None = None, environ: Mapping[str, str] | None = None,
         which: Callable[[str], object] = shutil.which, root: Path = ROOT) -> int:
    environ = os.environ if environ is None else environ
    if trial.wanted(argv)[0]:
        print("trial: not offered for the setup codex", file=sys.stderr)
        return 2
    try:
        with config_kept(codex_home(environ)):
            if acceptance.wanted(argv):
                return acceptance.main(DRIVER, environ, which, root)
            return compat_core.main(DRIVER, environ, which, root)
    except KeptError as error:
        print(f"compat: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
