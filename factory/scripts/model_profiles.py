"""Model profiles: `make models` shows, and `make models PROFILE=<name>` switches.

A profile (factory/profiles/<name>.env) holds the model settings of one mode: the ROUTE_ lines,
NEXT_MODEL and SPEC_REVIEW_WHERE, each with a comment. `.factory/config.env` is a control file:
a person runs this, never an agent (CLAUDECODE is set in an agent's shell).
"""
from __future__ import annotations

import os
import sys
from collections.abc import Callable, Mapping
from pathlib import Path

import checker_model
import config_file
import routing

ROOT = Path(__file__).resolve().parents[2]
PROFILES = ("frontier", "hybrid", "local")
CONFIG = Path(".factory/config.env")
PROFILE_KEY = "MODEL_PROFILE"
WHERE_KEY = "SPEC_REVIEW_WHERE"
NEXT_KEY = "NEXT_MODEL"
KNOWN = (*routing.SETTINGS, NEXT_KEY, WHERE_KEY)
SETTINGS_READ = (*KNOWN, PROFILE_KEY)     # read and written here (test_settings_named)
NOT_SET = "(not set)"       # a line config.env lacks: apply adds it, so the preview lists it
WHERE_DEFAULT = "ci"            # a project without the setting works as it did before: in CI
WHERE_VALUES = ("ci", "machine", "off")     # the values of SPEC_REVIEW_WHERE (doctor checks them)
PROFILE_COMMENT = "The model profile these lines started from (make models); a line may differ."


def where(values: Mapping[str, str]) -> str:
    """SPEC_REVIEW_WHERE of a config.env's values: a missing or empty setting is `ci`."""
    return values.get(WHERE_KEY, "").strip() or WHERE_DEFAULT


def _parse(path: Path) -> tuple[dict[str, str], dict[str, str]]:
    """The settings of a profile file and the comment above each."""
    values: dict[str, str] = {}
    comments: dict[str, str] = {}
    pending: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("#"):
            pending.append(line)
        elif "=" in line and line.strip():
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip()
            comments[key.strip()] = "\n".join(pending)
            pending = []
        else:
            pending = []
    return values, comments


def _path(name: str, root: Path) -> Path:
    if name not in PROFILES:
        raise ValueError(f"unknown profile {name!r}: the profiles are {', '.join(PROFILES)}")
    return root / "factory" / "profiles" / f"{name}.env"


def load(name: str, root: Path) -> dict[str, str]:
    return _parse(_path(name, root))[0]


def _now(root: Path) -> dict[str, str]:
    return config_file.read_config(root / CONFIG)


def differences(root: Path, name: str, chosen: Mapping[str, str] | None = None
                ) -> list[tuple[str, str, str]]:
    """(setting, now, profile) for each line of the profile that differs from config.env.
    `chosen`: lines of the profile set to another value (set-up's answer for where the review
    runs)."""
    now = _now(root)
    found = []
    for key, wanted in {**load(name, root), **(chosen or {})}.items():
        have = now.get(key, NOT_SET)
        if have != wanted:
            found.append((key, have, wanted))
    return found


def apply(root: Path, name: str, chosen: Mapping[str, str] | None = None) -> list[str]:
    """Write the profile's lines and MODEL_PROFILE into config.env; the names that changed.
    `chosen`: lines of the profile set to another value (as `differences`)."""
    values, comments = _parse(_path(name, root))
    comments[PROFILE_KEY] = f"# {PROFILE_COMMENT}"
    wanted = {**values, **(chosen or {}), PROFILE_KEY: name}
    path = root / CONFIG
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    have = config_file.read_config(path)
    changed: list[str] = []
    for key, value in wanted.items():
        if key in have:
            if have[key] == value:
                continue
            index = max(i for i, line in enumerate(lines) if line.partition("=")[0].strip() == key
                        and not line.lstrip().startswith("#"))
            ending = "\n" if lines[index].endswith("\n") else ""
            lines[index] = f"{key}={value}{ending}"
        else:
            if lines and not lines[-1].endswith("\n"):
                lines[-1] += "\n"
            note = f"{comments[key]}\n" if comments.get(key) else ""
            lines.append(f"\n{note}{key}={value}\n")
        changed.append(key)
    if changed:
        path.write_text("".join(lines), encoding="utf-8")
    return changed


def owner_lines(old: str, new: str) -> list[str]:
    """The `gh` lines the owner runs when SPEC_REVIEW_WHERE moves; never run here."""
    if old == new:
        return []
    if new != "ci":
        if old != "ci":
            return []
        return ["The CI spec review and drift check must stop. Run these yourself:",
                "  gh variable delete SPEC_REVIEW_ENABLED",
                "  gh variable delete DRIFT_ENABLED"]
    return ["The CI spec review and drift check need their switches. Run these yourself:",
            "  gh variable set SPEC_REVIEW_ENABLED --body yes",
            "  gh variable set DRIFT_ENABLED --body yes",
            "The model's secrets must be set as docs/guides/checkers.md says."]


def _yes(question: str) -> bool:
    try:
        return input(question).strip().lower() in ("y", "yes")
    except (EOFError, KeyboardInterrupt):
        print()
        return False


def main(argv: list[str] | None = None, root: Path = ROOT, environ: Mapping[str, str] | None = None,
         ask: Callable[[str], bool] = _yes) -> int:
    environ = os.environ if environ is None else environ
    if argv:
        print("models: no options; name a profile with PROFILE=<name>", file=sys.stderr)
        return 2
    name = environ.get("PROFILE", "")
    if name and "CLAUDECODE" in environ:
        print("models: refused in an agent's shell: .factory/config.env is a control file. "
              "A person runs make models PROFILE=<name>.", file=sys.stderr)
        return 2
    if name and name not in PROFILES:
        names = ", ".join(PROFILES)
        print(f"models: unknown profile {name!r}: the profiles are {names}", file=sys.stderr)
        return 2
    try:
        if not name:
            return _show(root, environ)
        return _switch(root, name, ask)
    except (OSError, routing.RoutingError, ValueError) as error:
        print(f"models: {error}", file=sys.stderr)
        return 2


def where_problem(values: Mapping[str, str]) -> str | None:
    """Why SPEC_REVIEW_WHERE cannot be used, or None: it must be one of WHERE_VALUES."""
    if where(values) in WHERE_VALUES:
        return None
    return f"{WHERE_KEY} is none of {', '.join(WHERE_VALUES)} (empty means {WHERE_DEFAULT})"


def leaves_line(root: Path, environ: Mapping[str, str],
                resolve: checker_model.Resolve | None = None) -> str | None:
    """With MODEL_PROFILE=local, checker_model.LEAVES_WARNING when the checker's address
    (the environment, then .factory/local.env) leaves this machine and its private network.
    #371: a checker set to a hosted address before is said, not silently kept."""
    if _now(root).get(PROFILE_KEY, "") != "local":
        return None
    url = checker_model.machine_url(root, environ)
    if url and checker_model.leaves(url, resolve or checker_model._resolve):
        return checker_model.LEAVES_WARNING
    return None


def _show(root: Path, environ: Mapping[str, str] | None = None) -> int:
    now = _now(root)
    current = now.get(PROFILE_KEY, "") or "(none recorded)"
    print(f"profile: {current}")
    print(routing.routes(routing.load(root / routing.FILE), routing.read_settings(root)), end="")
    if current in PROFILES:
        rows = differences(root, current)
        print(f"\nLines that differ from the {current} profile:" if rows else
              f"\nNo line differs from the {current} profile.")
        for key, have, wanted in rows:
            print(f"  {key}: now {have or '(empty)'}, profile {wanted or '(empty)'}")
    if warning := leaves_line(root, os.environ if environ is None else environ):
        print(f"\nwarning: {warning}.")
    if problem := where_problem(now):
        print(f"models: {problem} in {CONFIG}: make models PROFILE=<name> writes a value",
              file=sys.stderr)
        return 1
    return 0


def _switch(root: Path, name: str, ask: Callable[[str], bool]) -> int:
    rows = differences(root, name)
    recorded = _now(root).get(PROFILE_KEY, "")
    if not rows and recorded == name:
        print(f"Already on the {name} profile: nothing to change.")
        return 0
    print(f"Switching to the {name} profile changes these lines of .factory/config.env:")
    for key, have, wanted in rows:
        print(f"  {key}: {have or '(empty)'} -> {wanted or '(empty)'}")
    if recorded != name:
        print(f"  {PROFILE_KEY}: {recorded or '(empty)'} -> {name}")
    if not ask("Write them? [y/n, Enter = n] "):
        print("Nothing written.")
        return 1
    old = where(_now(root))
    changed = apply(root, name)
    print(f"Written: {', '.join(changed)}")
    for line in owner_lines(old, load(name, root)[WHERE_KEY]):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
