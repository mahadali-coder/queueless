"""The environment for a command that a script starts, as if a person had typed it."""
from __future__ import annotations

import os
from collections.abc import Mapping, MutableMapping

# `make new-project NAME=x` hands these to its children. A `make` started below it would read
# them as its own flags, print "Entering directory" lines and see NAME as given. VIRTUAL_ENV is
# the factory's own environment: `uv run` in the backend would warn that it does not match.
MAKE_VARIABLES = ("MAKEFLAGS", "MFLAGS", "MAKELEVEL", "MAKEOVERRIDES", "VIRTUAL_ENV")


def child_env(also_drop: tuple[str, ...] = (), drop_git: bool = False) -> dict[str, str]:
    """The environment of this process without the variables of the `make` that started it,
    and without the names in `also_drop` (the script's own settings). With `drop_git` also
    without every GIT_* variable: a script started from a git hook inherits GIT_DIR and would
    read the wrong repository."""
    drop = (*MAKE_VARIABLES, *also_drop)
    return {key: value for key, value in os.environ.items()
            if key not in drop and not (drop_git and key.startswith("GIT_"))}


# What a wrapper (./factory-setup, ./install.sh) keeps aside of the person's environment before
# `uv run` starts its Python (issues #421, #422). `uv run` puts VIRTUAL_ENV, its .venv/bin in
# front of PATH, UV and UV_RUN_RECURSION_DEPTH; Python sets LC_CTYPE when it coerces the C
# locale; ./factory-setup sets PYTHONPATH for its own code. Each name is saved as
# FACTORY_PERSON_<name>: `set:<value>`, or `unset` when the person had none. PATH is saved after
# the folders the wrapper adds on purpose (~/.local/bin: uv and the tools the installer gets).
PERSON_NAMES = ("PYTHONPATH", "PATH", "VIRTUAL_ENV", "UV", "UV_RUN_RECURSION_DEPTH", "LC_CTYPE")
PERSON_PREFIX = "FACTORY_PERSON_"
# install.sh's notes to the installer itself: no program the installer starts reads them.
INSTALLER_NOTES = ("FACTORY_ORIGINAL_PATH", "FACTORY_INSTALLED_UV")


def give_back(environ: MutableMapping[str, str] | None = None) -> None:
    """Put back, in `environ` (this process's own by default), what the wrapper saved of the
    person's environment, and drop the saved copies: what this process starts from now on gets
    the person's own values, as if they typed the command. A name with nothing saved (no
    wrapper ran) stays as it is."""
    environ = os.environ if environ is None else environ
    for name in PERSON_NAMES:
        saved = environ.pop(PERSON_PREFIX + name, None)
        if saved is None:
            continue
        if saved.startswith("set:"):
            environ[name] = saved[len("set:"):]
        elif saved == "unset":
            environ.pop(name, None)


def without_notes(env: Mapping[str, str]) -> dict[str, str]:
    """`env` without the installer's own notes (INSTALLER_NOTES)."""
    return {key: value for key, value in env.items() if key not in INSTALLER_NOTES}
