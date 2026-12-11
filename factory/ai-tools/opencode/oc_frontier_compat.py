"""make compat TOOL=opencode-frontier: the smoke test, with OpenCode on a frontier model.

The model is OPENCODE_MODEL of .factory/config.env (`<provider>/<model>`). The session gets a
new home folder, and from the shell only the key variable of that provider and what a program
needs to start: never another provider's key, an address or the person's OpenCode settings.
It spends tokens of the team's provider account. Never part of `make check`.
"""
from __future__ import annotations

import dataclasses
import os
import shutil
import sys
from collections.abc import Callable, Mapping
from pathlib import Path

import oc_compat
import oc_generate

import acceptance
import compat_core
import generate_core
import trial

ROOT = Path(__file__).resolve().parents[3]
KEY = "opencode-frontier"
# The variable OpenCode reads each provider's key from. Another provider is not offered.
PROVIDER_KEYS = {"anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY",
                 "google": "GOOGLE_GENERATIVE_AI_API_KEY"}


class UnknownProvider(Exception):
    """The provider of OPENCODE_MODEL has no known key variable."""


def provider_of(model: str) -> str:
    return model.split("/", 1)[0]


def key_variable(provider: str) -> str:
    if provider not in PROVIDER_KEYS:
        raise UnknownProvider(f"oc_compat: no known key variable for provider {provider}")
    return PROVIDER_KEYS[provider]


def environment_for(provider: str
                    ) -> Callable[[Mapping[str, str], Path, Path], dict[str, str]]:
    key = key_variable(provider)

    def environment(environ: Mapping[str, str], trace: Path, work: Path) -> dict[str, str]:
        return compat_core.scratch_home(environ, trace, work, keep=(key,))
    return environment


def set_up_for(model: str) -> Callable[[Path, Path, Path], None]:
    def set_up(root: Path, clone: Path, work: Path) -> None:
        (work / compat_core.HOME_FOLDER).mkdir(parents=True, exist_ok=True)
        for name, content in oc_generate.render(clone, oc_generate.Frontier(model)).items():
            path = clone / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
    return set_up


def driver(model: str) -> compat_core.Driver:
    """The driver of the local smoke test, on the frontier model. Raises UnknownProvider."""
    key = key_variable(provider_of(model))
    return dataclasses.replace(
        oc_compat.DRIVER, key=KEY, environment=environment_for(provider_of(model)),
        set_up=set_up_for(model), ask=None, helper=None, export=None,
        first_line=f"It uses OPENCODE_MODEL of .factory/config.env. From your shell it gets "
                   f"{key} and no other key or address. It is billed to that account.")


def main(argv: list[str] | None = None, environ: Mapping[str, str] | None = None,
         which: Callable[[str], object] = shutil.which, root: Path = ROOT) -> int:
    environ = os.environ if environ is None else environ
    try:
        model = oc_generate.frontier_model(oc_generate.read_config(root))
        if not model:
            raise generate_core.GenerateError(
                "set OPENCODE_MODEL in .factory/config.env (<provider>/<model>)")
        chosen = driver(model)
    except generate_core.GenerateError as error:
        print(f"compat: {error}", file=sys.stderr)
        return 2
    except UnknownProvider as error:
        print(error, file=sys.stderr)
        return 2
    if acceptance.wanted(argv):
        return acceptance.main(chosen, environ, which, root)
    if trial.wanted(argv)[0]:
        print(f"trial: not offered for the setup {KEY}", file=sys.stderr)
        return 2
    return compat_core.main(chosen, environ, which, root)


if __name__ == "__main__":
    sys.exit(main())
