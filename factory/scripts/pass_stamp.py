"""A passed full check, kept so the pre-push hook need not run it again (issue #399).

`make check` (the full mode) that passes on a clean tree writes one small file inside the git
folder (`git rev-parse --git-path factory-check-pass.json`: never tracked, never shared, one per
worktree). It holds what the check judged: the commit and its tree, a hash of the gate's own
files (the settings and the scripts the check runs from), the base it compared against, and the
factory version. The pre-push hook skips its stage only when every ref it sends is that commit,
HEAD is that commit, no tracked file differs, and all the rest is the same now. Anything else,
a stamp that cannot be read included, runs the stage as before. A full check or pre-push stage
that fails deletes the stamp. CI never reads or writes one: CI is the gate.

The stamp is a time saver on one machine, not a proof: anyone who can write the git folder can
write one. The guard keeps agents out of .git/, and CI checks every pull request in full.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from collections.abc import Mapping, Sequence
from pathlib import Path

import push_check

NAME = "factory-check-pass.json"
FORMAT = 1
# The gate's own files, read from the gate's folder on disk: what the check runs from.
GATE_PATHS = ("factory/VERSION", "factory/scripts", "factory/pyproject.toml", "factory/uv.lock",
              "factory/gitleaks.toml", "factory/osv-scanner.toml", "factory/factory.mk",
              "Makefile", ".githooks", ".factory/gitleaks.toml",
              ".factory/gitleaks-baseline.json")
SKIPPED_DIRS = {"__pycache__", ".venv", "node_modules", ".pytest_cache", ".ruff_cache"}
# Variables that change what the check runs or reads. A pass with one of them set keeps no stamp:
# a plain push must not trust a run that, say, collected tests without running them.
CHANGING_NAMES = ("CHECK_BASE", "PROGRESS_FILE", "ISSUE_FACTS", "EVENT", "GIT_INDEX_FILE",
                  "PYTHONPATH", "PYTHONHOME", "NODE_OPTIONS", "COVERAGE_RCFILE",
                  "COVERAGE_PROCESS_START", "VIRTUAL_ENV", "LD_PRELOAD", "LD_AUDIT",
                  "BASH_ENV")
CHANGING_PREFIXES = ("PYTEST_", "RUFF_", "MYPY", "PYRIGHT", "GITLEAKS_", "OSV_", "ESLINT_",
                     "VITEST_", "PLAYWRIGHT_", "UV_", "NPM_CONFIG_", "npm_config_")
# What `uv run` (check.sh) sets for the gate's own Python; VIRTUAL_ENV counts only when it is
# another folder than the one this Python runs from.
UV_OWN = ("UV", "UV_RUN_RECURSION_DEPTH")
# What pytest itself sets in the processes it runs; none of them is a choice of the person.
PYTEST_OWN = ("PYTEST_CURRENT_TEST", "PYTEST_VERSION", "PYTEST_XDIST_WORKER",
              "PYTEST_XDIST_WORKER_COUNT", "PYTEST_XDIST_TESTRUNUID")
KEYS = ("commit", "tree", "gate", "base", "base_sha", "factory_version", "environment")
LINE = "full check not run: this commit passed make check at {when} ({short})"


def _git(root: Path, env: Mapping[str, str] | None, *args: str) -> str | None:
    try:
        # errors="replace": a file name that is not UTF-8 must not stop the gate.
        done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True,
                              errors="replace", check=False,
                              env=dict(env) if env is not None else None)
    except OSError:
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def path(root: Path, env: Mapping[str, str] | None = None) -> Path | None:
    """Where this worktree's stamp lives, or None outside a repository."""
    found = _git(root, env, "rev-parse", "--path-format=absolute", "--git-path", NAME)
    return Path(found) if found else None


def _files(top: Path) -> list[Path]:
    if top.is_file():
        return [top]
    if not top.is_dir():
        return []
    found: list[Path] = []
    for folder, dirs, names in os.walk(top):
        dirs[:] = sorted(name for name in dirs if name not in SKIPPED_DIRS)
        found += [Path(folder) / name for name in sorted(names) if not name.endswith(".pyc")]
    return found


def gate_hash(gate: Path, settings: Path, extra: Sequence[str] = ()) -> str:
    """sha256 of the gate's own files as they are on disk: the settings file the check read,
    the local file next to it, and GATE_PATHS plus `extra` (GATE_FILES) inside the gate."""
    digest = hashlib.sha256()
    named = [("settings", settings), ("local", settings.parent / "local.env")]
    for name in (*GATE_PATHS, *extra):
        top = gate / name
        named += [(f"gate/{item.relative_to(gate).as_posix()}", item) for item in _files(top)]
        if not top.exists():
            named.append((f"missing/{name}", top))
    for name, item in named:
        try:
            data = item.read_bytes() if item.is_file() else b"\0missing"
        except OSError:
            data = b"\0unreadable"
        digest.update(f"{name}\0{len(data)}\0".encode())
        digest.update(data)
    return digest.hexdigest()


def tracked_clean(root: Path, env: Mapping[str, str] | None, *, new_files: bool = False) -> bool:
    """No tracked file differs from HEAD (staged or not); with new_files, no new file either."""
    status = _git(root, env, "status", "--porcelain", "-z",
                  "--untracked-files=" + ("normal" if new_files else "no"))
    return status == ""


def _same_folder(one: str, other: str) -> bool:
    try:
        return Path(one).resolve() == Path(other).resolve()
    except (OSError, RuntimeError):
        return False


def environment_hash(environ: Mapping[str, str], root: Path,
                     env: Mapping[str, str] | None = None) -> str:
    """sha256 of PATH and HOME: the programs the steps find and the settings in the home folder.
    PATH is read as the folders it names, in order, without git's exec path (git puts it first
    when it runs a hook) and this Python's own bin folder (uv run puts it first), each named
    once: `make` and check.sh put the same folders in front twice. An empty entry (leading,
    trailing or `::`) is the current folder, `.`, as the shell reads it."""
    leave_out = {str(Path(sys.prefix) / "bin")}
    exec_path = _git(root, env, "--exec-path")
    if exec_path:
        leave_out.add(exec_path)
    folders: list[str] = []
    for folder in environ.get("PATH", "").split(os.pathsep):
        folder = folder or "."      # an empty entry is the current folder, for the shell too
        if folder not in leave_out and folder not in folders:
            folders.append(folder)
    text = "\0".join(["PATH", *folders, "HOME", environ.get("HOME", "")])
    return hashlib.sha256(text.encode("utf-8", errors="surrogateescape")).hexdigest()


def hidden_from_status(root: Path, env: Mapping[str, str] | None) -> bool:
    """True when a tracked file is marked assume-unchanged or skip-worktree: git status does not
    look at it, so the tree may differ from HEAD while status says clean. Unknown counts too."""
    listed = _git(root, env, "ls-files", "-v")
    if listed is None:
        return True
    return any(line[:1].islower() or line[:1] == "S" for line in listed.splitlines())


def changing_variable(environ: Mapping[str, str]) -> str | None:
    """The first set variable (sorted) that changes what the check runs, or None."""
    for name in sorted(environ):
        if name in PYTEST_OWN or name in UV_OWN:
            continue
        if name == "VIRTUAL_ENV" and _same_folder(environ[name], sys.prefix):
            continue
        if name in CHANGING_NAMES or name.startswith(CHANGING_PREFIXES):
            return name
    return None


def snapshot(root: Path, gate: Path, settings: Path, config: Mapping[str, str], base: str,
             env: Mapping[str, str] | None = None) -> dict[str, str] | None:
    """The key of HEAD when the tree is clean (no tracked change, no new file, no file hidden
    from git status), else None. Taken before the steps run and again after: a stamp is written
    only when both are the same, so it names the commit the check read (review I-1)."""
    if not tracked_clean(root, env, new_files=True) or hidden_from_status(root, env):
        return None
    return key(root, gate, settings, config, base, env)


def key(root: Path, gate: Path, settings: Path, config: Mapping[str, str], base: str,
        env: Mapping[str, str] | None = None) -> dict[str, str] | None:
    """What a check of HEAD judges now. None when git cannot say it all."""
    commit = _git(root, env, "rev-parse", "--verify", "--quiet", "HEAD^{commit}")
    tree = _git(root, env, "rev-parse", "--verify", "--quiet", "HEAD^{tree}")
    if not commit or not tree:
        return None
    base_sha = ""
    if base:
        base_sha = _git(root, env, "rev-parse", "--verify", "--quiet", f"{base}^{{commit}}") or ""
        if not base_sha:
            return None
    try:
        version = (gate / "factory" / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        version = ""
    return {"commit": commit, "tree": tree,
            "gate": gate_hash(gate, settings, config.get("GATE_FILES", "").split()),
            "base": base, "base_sha": base_sha, "factory_version": version,
            "environment": environment_hash(os.environ, root, env)}


def write(root: Path, now: Mapping[str, str], env: Mapping[str, str] | None = None) -> bool:
    """Keep the stamp of a passed full check. The caller gives the key the snapshots before and
    after the run agreed on. False when nothing was written; no temp file is left then."""
    where = path(root, env)
    if where is None:
        return False
    data = {"format": FORMAT, **now, "passed_at": int(time.time())}
    temp = None
    try:
        where.parent.mkdir(parents=True, exist_ok=True)
        handle, temp = tempfile.mkstemp(prefix=NAME, dir=where.parent)
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            json.dump(data, out)
        os.replace(temp, where)
    except OSError:
        if temp is not None:
            Path(temp).unlink(missing_ok=True)
        return False
    return True


def remove(root: Path, env: Mapping[str, str] | None = None) -> None:
    where = path(root, env)
    if where is not None:
        try:
            where.unlink(missing_ok=True)
        except OSError:
            pass


def _read(where: Path) -> dict[str, object] | None:
    try:
        data = json.loads(where.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and data.get("format") == FORMAT else None


def _sent(push_lines: str) -> list[str] | None:
    """The commits the pushed refs send (deletes send none). None for a line git never gives."""
    lines = [line.split() for line in push_lines.splitlines() if line.strip()]
    if not lines or any(len(words) != 4 for words in lines):
        return None
    return [words[1] for words in lines if not push_check.ZERO.fullmatch(words[1])]


def skip_line(root: Path, now: Mapping[str, str] | None, push_lines: str,
              env: Mapping[str, str] | None = None) -> str | None:
    """The line to print when this push sends exactly the commit a full check passed on, or
    None: run the hook's stage."""
    if now is None:
        return None
    sent = _sent(push_lines)
    if not sent or any(sha != now["commit"] for sha in sent):
        return None
    where = path(root, env)
    stamp = _read(where) if where is not None else None
    if stamp is None or any(stamp.get(name) != now[name] for name in KEYS):
        return None
    if not tracked_clean(root, env):
        return None
    passed = stamp.get("passed_at")
    if not isinstance(passed, int) or isinstance(passed, bool):
        return None
    when = time.strftime("%Y-%m-%d %H:%M", time.localtime(passed))
    return LINE.format(when=when, short=now["commit"][:12])
