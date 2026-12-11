"""The project's own settings for the secret scan (issue #124).

`factory/gitleaks.toml` belongs to the factory: the installer copies it and compares it on
each upgrade. A project keeps its own additions in two files beside it, which the installer
never compares or replaces:

- `.factory/gitleaks.toml`: allowlists (`[[allowlists]]` tables) and nothing else. The gate
  adds them to the factory's settings. A project file cannot turn a rule off or replace one.
- `.factory/gitleaks-baseline.json`: a scanner report of findings that are known and accepted
  (`make check` passes them). Taken with `check.sh --secret-baseline`.

Both are read from the gate's folder, never from the change: in CI that is the default
branch, so a change cannot hide its own secret by editing them.
"""
from __future__ import annotations

import re
import shutil
import tomllib
from pathlib import Path

PROJECT_FILE = ".factory/gitleaks.toml"
BASELINE_FILE = ".factory/gitleaks-baseline.json"
# The keys of one gitleaks allowlist (gitleaks 8.25 and later).
KEYS = ("description", "condition", "commits", "paths", "regexTarget", "regexes", "stopwords",
        "targetRules")
TEXT_KEYS = ("description", "condition", "regexTarget")
# An allowlist that matches everything turns the scan off. A pattern found in each of these
# samples is refused, and so is a stopword shorter than three characters.
PATTERN_KEYS = ("paths", "regexes")
# The key-shaped sample is made up, and built at run time so that no scanner finds it here.
SAMPLES = ("a", "Z", "-", "x/y.z", "src/main.go", "AKIA" + "Q7ZT4M2XP5LK" + "WB3N")
MIN_STOPWORD = 3


class SettingsError(Exception):
    """The project file holds something the gate does not take."""


def _quoted(text: str) -> str:
    """A TOML basic string."""
    out = []
    for char in text:
        if char in '"\\':
            out.append("\\" + char)
        elif char == "\t":
            out.append("\\t")
        elif ord(char) < 0x20 or ord(char) == 0x7F:
            out.append(f"\\u{ord(char):04X}")
        else:
            out.append(char)
    return '"' + "".join(out) + '"'


def _value(key: str, value: object, number: int) -> str:
    where = f"{PROJECT_FILE}: allowlist {number}, {key}"
    if key in TEXT_KEYS:
        if not isinstance(value, str):
            raise SettingsError(f"{where} must be a text")
        return _quoted(value)
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise SettingsError(f"{where} must be a list of texts")
    if key in PATTERN_KEYS:
        wide = next((item for item in value if _matches_everything(item)), None)
        if wide is not None:
            raise SettingsError(f"{where}: {wide!r} matches everything, so every finding would "
                                "pass. Name the folders, files or values it is for")
    if key == "stopwords":
        short = next((item for item in value if len(item) < MIN_STOPWORD), None)
        if short is not None:
            raise SettingsError(f"{where}: the stopword {short!r} is shorter than "
                                f"{MIN_STOPWORD} characters, so it would let almost any "
                                "finding through")
    return "[" + ", ".join(_quoted(item) for item in value) + "]"


def _matches_everything(pattern: str) -> bool:
    """True when the pattern is found in every sample: a path, a word, a key, one sign. A
    pattern Python cannot read is left to the scanner, which reports it."""
    try:
        found = re.compile(pattern)
    except (re.error, OverflowError):
        return False
    return all(found.search(sample) for sample in SAMPLES)


def allowlists(text: str) -> str:
    """The project file's allowlists, written again as TOML tables that can follow the
    factory's settings. Empty when there are none. SettingsError for anything else."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise SettingsError(f"{PROJECT_FILE} is not valid TOML: {error}") from None
    other = sorted(set(data) - {"allowlists"})
    if other:
        raise SettingsError(f"{PROJECT_FILE} may hold only [[allowlists]] tables, not: "
                            f"{', '.join(other)}. To change a rule, ask the factory's owner")
    tables = data.get("allowlists", [])
    if not isinstance(tables, list):
        raise SettingsError(f"{PROJECT_FILE}: write each allowlist as [[allowlists]]")
    parts = []
    for number, table in enumerate(tables, 1):
        if not isinstance(table, dict):
            raise SettingsError(f"{PROJECT_FILE}: write each allowlist as [[allowlists]]")
        unknown = sorted(set(table) - set(KEYS))
        if unknown:
            raise SettingsError(f"{PROJECT_FILE}: allowlist {number} has unknown key(s): "
                                f"{', '.join(unknown)}. Known: {' '.join(KEYS)}")
        lines = [f"{key} = {_value(key, table[key], number)}" for key in KEYS if key in table]
        parts.append("\n[[allowlists]]\n" + "".join(line + "\n" for line in lines))
    return "".join(parts)


def _project_file(gate: Path, name: str) -> Path | None:
    path = gate / name
    if path.is_symlink():
        raise SettingsError(f"{name} is a link; the gate reads only a plain file")
    if not path.exists():
        return None
    if not path.is_file():
        raise SettingsError(f"{name} is not a plain file; the gate reads only a plain file")
    return path


def scanner_files(factory_settings: Path, gate: Path, folder: Path,
                  baseline: bool = True) -> tuple[Path, Path | None]:
    """Write the scanner's settings into `folder`: the factory's, then the project's
    allowlists. Gives that file and a copy of the project's baseline (None when it has none,
    or when `baseline` is False)."""
    text = factory_settings.read_text(encoding="utf-8")
    project = _project_file(gate, PROJECT_FILE)
    if project is not None:
        text = text.rstrip("\n") + "\n" + allowlists(project.read_text(encoding="utf-8"))
    settings = folder / "gitleaks.toml"
    settings.write_text(text, encoding="utf-8")
    found = _project_file(gate, BASELINE_FILE) if baseline else None
    if found is None:
        return settings, None
    copy = folder / "gitleaks-baseline.json"
    shutil.copyfile(found, copy)
    return settings, copy
