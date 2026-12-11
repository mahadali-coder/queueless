"""make compat TOOL=codex-local: the smoke test, with Codex on a local model through a gateway.

Codex gets the guard on commands and on its patch tool, so one session runs and the checks of
the other hooks are `not offered`.
The session uses its own Codex home: a copy of the person's config file and of the profile
named in .factory/local.env (CODEX_PROFILE). The sign-in file is never copied.
"""
from __future__ import annotations

import os
import re
import shutil
import sys
from collections.abc import Callable, Mapping
from pathlib import Path

import cx_generate

import acceptance
import compat_core
import local_models
import trial

ROOT = Path(__file__).resolve().parents[3]
HOME_FOLDER = "codex-home"
OFFERS = frozenset({"write"})       # the guard before a command and before a patch
VALIDATE_PROMPT = "$validate"       # a `$` mention starts a skill in `codex exec` (P7-S4 probe)
# Codex cannot keep a helper read-only, so its session only prints the validate commands and
# the checkers are answered by this setup's reviewer, outside the session (plan 7b, branch F).
CHECKERS_OUTSIDE = "claude-code"


def environment(environ: Mapping[str, str], trace: Path, work: Path) -> dict[str, str]:
    env = {key: value for key, value in environ.items() if key != "FACTORY_GUARD_CONTROL"}
    env.pop("PWD", None)    # a tool that trusts $PWD could write into the real repository
    env["CODEX_HOME"] = str(work / HOME_FOLDER)
    env["FACTORY_COMPAT_TRACE"] = str(trace)
    return env


def version_label(output: str) -> str:
    return "Codex " + (output.strip().split() or ["version not known"])[-1]


def profile_problem(profile: str, codex_home: Path) -> str | None:
    """Why the profile cannot be found in the person's Codex home, or None when it can.

    Codex 0.160.0 reads a profile from its own file `<profile>.config.toml` (the option help
    names it a v2 profile), and an older form is a `[profiles.<name>]` section in config.toml.
    Either is enough. Only the names are looked at, never the values.
    """
    try:
        text = (codex_home / "config.toml").read_text(encoding="utf-8")
    except OSError:
        return (f"{codex_home / 'config.toml'} is not a readable file (needed for "
                "CODEX_PROFILE; CODEX_HOME names the folder).")
    if (codex_home / f"{profile}.config.toml").is_file():
        return None
    if re.search(rf"^\s*\[profiles\.(?:{re.escape(profile)}|\"{re.escape(profile)}\")\]",
                 text, re.MULTILINE):
        return None
    return (f"the profile named in CODEX_PROFILE ({profile}) is neither the file "
            f"{profile}.config.toml nor a [profiles.{profile}] section in {codex_home}.")


def driver(profile: str, codex_home: Path) -> compat_core.Driver:
    def command(prompt: str) -> list[str]:
        return ["codex", "exec", "--oss", "--profile", profile, "--json",
                "--dangerously-bypass-hook-trust", "--dangerously-bypass-approvals-and-sandbox",
                prompt]

    def set_up(root: Path, clone: Path, work: Path) -> None:
        target = work / HOME_FOLDER
        target.mkdir(parents=True, exist_ok=True)
        for name in ("config.toml", f"{profile}.config.toml"):
            try:
                text = (codex_home / name).read_text(encoding="utf-8")
            except OSError:
                continue
            if name == "config.toml":
                text = text.rstrip("\n") + f'\n\n[projects."{clone}"]\ntrust_level = "trusted"\n'
            (target / name).write_text(text, encoding="utf-8")
        for name, content in cx_generate.render_machine(clone).items():
            path = clone / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")

    return compat_core.Driver(
        key="codex-local", label="Codex on a local model", binary="codex", command=command,
        environment=environment, version_label=version_label, set_up=set_up, close_stdin=True,
        offers=OFFERS, settings=".codex/hooks.json", validate_prompt=VALIDATE_PROMPT,
        checkers_outside=CHECKERS_OUTSIDE,
        first_line="It runs as you, with your shell's variables. Where the run goes, and "
                   "whether it is billed, is decided by your own "
                   "Codex profile (CODEX_PROFILE).")


def main(argv: list[str] | None = None, environ: Mapping[str, str] | None = None,
         which: Callable[[str], object] = shutil.which, root: Path = ROOT) -> int:
    environ = os.environ if environ is None else environ
    try:
        profile = local_models.load(root).codex_profile
    except local_models.LocalError as error:
        print(f"compat: {error}", file=sys.stderr)
        return 2
    if not profile:
        print(f"compat: CODEX_PROFILE is empty in {local_models.FILE}. Give the name of the "
              "profile in your Codex config that points at your gateway.", file=sys.stderr)
        return 2
    home = Path(environ.get("CODEX_HOME") or Path.home() / ".codex")
    problem = profile_problem(profile, home)
    if problem:
        print(f"compat: {problem}", file=sys.stderr)
        return 2
    if acceptance.wanted(argv):
        return acceptance.main(driver(profile, home), environ, which, root)
    is_trial, task = trial.wanted(argv)
    if is_trial:    # which model answered is not read from Codex
        return trial.main(driver(profile, home), trial.Plan(), environ, which, root, only=task)
    return compat_core.main(driver(profile, home), environ, which, root)


if __name__ == "__main__":
    sys.exit(main())
