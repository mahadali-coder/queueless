"""Helpers for the tests of the gate. Every repository here lives in a temp folder."""
import os
import shutil
import subprocess
from pathlib import Path

import check
import model_profiles

TOP = Path(__file__).resolve().parents[2]

PASS = "true"
FAIL = "sh -c 'echo broken-thing; exit 1'"


def fake_key():
    # Made up. Built at run time so that no scanner finds it in this file.
    return "AKIA" + "Q7ZT4M2XP5LK" + "WB3N"


def gate_brought_its_own_files(root):
    """True when the gate is another folder than `root`, as in CI.

    The gate then puts its own copies of the GATE_FILES (those of the main branch) in place of
    the change's. A test that reads the text of such a file would judge main's copy, so it
    skips. On a person's machine, and on main after a merge, the copies are the same.
    """
    gate = os.environ.get("FACTORY_GATE")
    return bool(gate) and Path(gate).resolve() != Path(root).resolve()


# In CI the gate puts main's factory/pyproject.toml in place of the change's (GATE_FILES) and
# keeps the change's own factory/uv.lock, which the audit and the tests must see (issue #418).
# When the change edits the pyproject.toml (adds a package), the two differ, and `uv run
# --locked` stops. A test that starts the starter's own tools through make passes this to make,
# the way the gate's own TEST_CMD runs (`--frozen`: use the lock as it is).
MAKE_FROZEN = "FACTORY_RUN=uv run --frozen --project factory"


def frozen_wrapper(tmp_path):
    """A copy of ./factory-setup that runs uv with --frozen, for the same reason as MAKE_FROZEN."""
    text = (TOP / "factory-setup").read_text()
    changed = text.replace("here=${0%/*}\n", f"here={TOP}\n", 1).replace("--locked", "--frozen")
    assert changed.count(f"here={TOP}\n") == 1 and "--locked" not in changed != text
    text = changed
    wrapper = tmp_path / "factory-setup"
    wrapper.write_text(text)
    wrapper.chmod(0o755)
    return wrapper


def as_frontier(project):
    """Give a copy of config.env the frontier profile's lines, as the starter's holds them.

    A project's config.env holds the model profile its set-up applied (issue #380): a test
    that copies it and expects the starter's routes sets them back here first."""
    shutil.copytree(TOP / "factory" / "profiles", project / "factory" / "profiles",
                    dirs_exist_ok=True)
    model_profiles.apply(project, "frontier")


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True,
                          capture_output=True, text=True).stdout


def settings(tmp_path, **values):
    """Write a settings file. A value of None leaves the line out."""
    lines = {"LINT_CMD": PASS, "TYPECHECK_CMD": PASS, "TEST_CMD": PASS, "DEP_AUDIT_CMD": PASS,
             "REQUIRED_STEPS": "lint typecheck test dep_audit", "BASE_REF": "",
             # The starter's own case (issue #333); a project leaves it out or sets off.
             "STEP_RECORD": "on"}
    lines.update(values)
    path = tmp_path / "config.env"
    path.write_text("".join(f"{key}={value}\n" for key, value in lines.items()
                            if value is not None))
    return path


def run(capsys, repo, config_file, *args):
    code = check.main([*args, "--root", str(repo)], config_file=config_file)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def run_with_gate(capsys, repo, config_file, gate, *args):
    code = check.main([*args, "--root", str(repo)], config_file=config_file, gate=gate)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


# The eval tools must never run inside the gate (issue #46). The word eval in a setting's
# name is fine: only the values of the settings are read.
EVAL_TOOLS = ("eval_checkers", "eval-checkers", "eval_models", "eval-models", "evalframework")
EVAL_RULE_WHY = ("no setting of .factory/config.env may run an eval tool (make eval-checkers, "
                 "make eval-models, the eval framework): they are advice only, can cost money, "
                 "and are never part of make check. A setting may have eval in its name.")


def eval_tools_in_settings(text):
    """The names of the settings in `text` (config.env) whose value names an eval tool."""
    found = []
    for line in text.splitlines():
        if line.lstrip().startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        if any(tool in value.lower() for tool in EVAL_TOOLS):
            found.append(name.strip())
    return found
