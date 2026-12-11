"""Load and check factory/tools.yaml: the list of every tool this project uses."""
from __future__ import annotations

import datetime
import re
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

import yaml

KINDS = ("ai-tool", "ai-model", "cli", "library", "library-group", "service")
RULES = ("exact", "minimum", "range")
PLATFORMS = ("linux", "macos")
NEEDED = ("all", "dev", "optional")
# The product parts a tool may belong to (`part:`). Such a tool is needed only when
# PRODUCT_PARTS in .factory/config.env names its part.
PARTS = ("backend", "frontend")
REQUIRED = ("name", "kind", "version", "version_rule", "purpose",
            "added_in_phase", "source", "verify", "licence")
MODEL_REQUIRED = ("name", "kind", "role", "base", "licence", "checked")
# An ai-model field holds plain words only: letters, digits, spaces and - . + , ( ) '
# (a date for `checked`); a licence may also hold a semicolon. Nothing that could be an
# address or an ID passes.
_PLAIN_RE = re.compile(r"[A-Za-z0-9 .+,()'-]+")
_LICENCE_RE = re.compile(r"[A-Za-z0-9 .+,;()'-]+")
_IPV4_RE = re.compile(r"\d+\.\d+\.\d+\.\d+")
_HOST_RE = re.compile(r"[A-Za-z0-9]\.[A-Za-z]")   # box.local: a dot before a letter
_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
# The longest each field may be. The licence may need a sentence; the others are short names.
MODEL_FIELD_MAX = {"name": 40, "role": 20, "base": 40, "licence": 160}
_VERSION_RE = re.compile(r"\d+(?:\.\d+)+")


class ToolsListError(Exception):
    """The tool list is missing or has a mistake a person must fix."""


@dataclass(frozen=True)
class Tool:
    name: str
    kind: str
    version: str
    version_rule: str
    purpose: str
    added_in_phase: int
    source: str
    verify: str
    licence: str
    base: bool = False
    checksum: dict[str, str] = field(default_factory=dict)
    lock_file: str | None = None
    install: dict[str, str] = field(default_factory=dict)
    settings: tuple[str, ...] = ()
    needed: str = "all"   # all: everyone. dev: not on CI machines. optional: never required.
    part: str = ""        # a product part (PARTS), or "" for a tool every project needs
    # Commands that need administrator rights, per system. The installer puts `sudo` in front.
    sudo_install: dict[str, tuple[str, ...]] = field(default_factory=dict)
    # An ai-model is served elsewhere: only its role, base model and licence are listed.
    role: str = ""
    base_model: str = ""
    checked: str = ""
    uninstall: dict[str, str] = field(default_factory=dict)   # one command per system, or none
    # For a tool the factory installs itself, but which also needs system packages (the
    # browser). One command per system, written without sudo. It runs after the tool is there.
    # The tool's check says that the packages are missing by exiting with 3.
    system_packages: dict[str, str] = field(default_factory=dict)
    # For a base tool on Linux: the line a person runs, by the package manager this machine
    # has (`apt-get`, `dnf`, ...), in the order of the list. None found: `install` (#412).
    install_by_manager: dict[str, str] = field(default_factory=dict)


def checked_by_installing(tool: Tool, platform: str) -> bool:
    """True for a library group whose check is its own install command (the pnpm packages).

    Such a group fails its check until it is installed, so setup runs the install. For any
    other group a failed check means the lock file is out of date, and a person fixes that.
    """
    return tool.kind == "library-group" and tool.verify == tool.install.get(platform)


def load_tools(path: Path) -> list[Tool]:
    if not path.is_file():
        raise ToolsListError(f"tool list not found: {path}")
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as error:
        raise ToolsListError(f"{path} is not valid YAML: {error}") from error
    if not isinstance(raw, list) or not raw:
        raise ToolsListError(f"{path} must be a non-empty list of tools")

    tools: list[Tool] = []
    seen: set[str] = set()
    for number, item in enumerate(raw, 1):
        if not isinstance(item, dict):
            raise ToolsListError(f"entry {number}: must have named fields")
        label = str(item.get("name", f"entry {number}"))
        if item.get("kind") == "ai-model":
            if label in seen:
                raise ToolsListError(f"{label}: listed twice")
            seen.add(label)
            tools.append(_ai_model(item, label))
            continue
        missing = [key for key in REQUIRED if key not in item]
        if missing:
            raise ToolsListError(f"{label}: missing field(s): {', '.join(missing)}")
        if not isinstance(item["version"], str):
            raise ToolsListError(f'{label}: version must be in quotes, for example "3.13"')
        if item["kind"] not in KINDS:
            raise ToolsListError(f"{label}: kind must be one of: {', '.join(KINDS)}")
        if item["version_rule"] not in RULES:
            raise ToolsListError(f"{label}: version_rule must be one of: {', '.join(RULES)}")
        if item["version_rule"] == "range" and not range_words(str(item["version"])):
            raise ToolsListError(f"{label}: version is not a range such as ^22.22.2 || >=24")
        if label in seen:
            raise ToolsListError(f"{label}: listed twice")
        seen.add(label)
        install = item.get("install") or {}
        if not isinstance(install, dict):
            raise ToolsListError(f"{label}: install must have a command for each system")
        lacking = [system for system in PLATFORMS if not install.get(system)]
        if lacking:
            raise ToolsListError(f"{label}: no install command for: {', '.join(lacking)}")
        if item["kind"] == "library-group" and not item.get("lock_file"):
            raise ToolsListError(f"{label}: a library-group needs lock_file")
        needed = item.get("needed", "all")
        if needed not in NEEDED:
            raise ToolsListError(f"{label}: needed must be one of: {', '.join(NEEDED)}")
        part = item.get("part", "")
        if part and part not in PARTS:
            raise ToolsListError(f"{label}: part must be one of: {', '.join(PARTS)}")
        tools.append(Tool(
            name=label,
            kind=item["kind"],
            version=item["version"],
            version_rule=item["version_rule"],
            purpose=str(item["purpose"]),
            added_in_phase=int(item["added_in_phase"]),
            source=str(item["source"]),
            verify=str(item["verify"]),
            licence=str(item["licence"]),
            base=bool(item.get("base", False)),
            checksum=_checksum(item, label),
            lock_file=item.get("lock_file"),
            install={system: str(install[system]) for system in PLATFORMS},
            settings=tuple(item.get("settings") or ()),
            needed=needed,
            part=part,
            sudo_install=_sudo_install(item, label),
            uninstall=_uninstall(item, label),
            system_packages=_system_packages(item, label),
            install_by_manager=_install_by_manager(item, label),
        ))
    return tools


def _ai_model(item: dict, label: str) -> Tool:
    """A model served elsewhere: no install, no check, and never an address or an ID."""
    missing = [key for key in MODEL_REQUIRED if key not in item]
    if missing:
        raise ToolsListError(f"{label}: missing field(s): {', '.join(missing)}")
    if any(item.get(key) for key in ("install", "verify", "version")):
        raise ToolsListError(f"{label}: an ai-model has nothing to install or check")
    for key in ("name", "role", "base", "licence", "checked"):
        value = str(item[key])
        if key == "checked":
            try:
                datetime.date.fromisoformat(value)
                good = bool(_DATE_RE.fullmatch(value))
            except ValueError:
                good = False
        else:
            allowed = _LICENCE_RE if key == "licence" else _PLAIN_RE
            good = (len(value) <= MODEL_FIELD_MAX[key] and bool(allowed.fullmatch(value))
                    and not _IPV4_RE.search(value)
                    and (key == "licence" or not _HOST_RE.search(value)))
        if not good:
            raise ToolsListError(
                f"{label}: {key} must be plain words (letters, digits, spaces, - . + , ( )), "
                "short, and never an address or an ID"
                if key != "checked" else f"{label}: checked must be a date, YYYY-MM-DD")
    return Tool(name=label, kind="ai-model", version="", version_rule="minimum",
                purpose=str(item.get("purpose", f"The {item['role']} model, served elsewhere")),
                added_in_phase=int(item.get("added_in_phase", 5)), source="", verify="",
                licence=str(item["licence"]), needed="optional", role=str(item["role"]),
                base_model=str(item["base"]), checked=str(item["checked"]))


def _sudo_install(item: dict, label: str) -> dict[str, tuple[str, ...]]:
    """The commands that need administrator rights, per system, or nothing."""
    raw = item.get("sudo_install")
    if raw is None:
        return {}
    if not item.get("base"):
        raise ToolsListError(f"{label}: sudo_install is only for a tool with base: true")
    if not isinstance(raw, dict) or not raw or not set(raw) <= set(PLATFORMS):
        raise ToolsListError(
            f"{label}: sudo_install needs a list of commands for one or more of: "
            f"{', '.join(PLATFORMS)}")
    found: dict[str, tuple[str, ...]] = {}
    for system, commands in raw.items():
        if not isinstance(commands, list) or not commands or not all(
                isinstance(command, str) and command.strip() for command in commands):
            raise ToolsListError(f"{label}: sudo_install for {system} must be a list of commands")
        if any(command.split()[0] == "sudo" for command in commands):
            raise ToolsListError(
                f"{label}: a sudo_install command is written without sudo; the installer adds it")
        found[system] = tuple(command.strip() for command in commands)
    return found


def _install_by_manager(item: dict, label: str) -> dict[str, str]:
    """For a base tool on Linux: package manager -> the line a person runs, or nothing."""
    raw = item.get("install_by_manager")
    if raw is None:
        return {}
    if (not item.get("base") or not isinstance(raw, dict) or not raw
            or not all(isinstance(name, str) and re.fullmatch(r"[a-z][a-z0-9-]*", name)
                       and isinstance(line, str) and line.strip() for name, line in raw.items())):
        raise ToolsListError(
            f"{label}: install_by_manager is for a base tool: a package manager (apt-get, "
            "dnf, ...) and the line a person runs on Linux with it")
    return {name: line.strip() for name, line in raw.items()}


def _system_packages(item: dict, label: str) -> dict[str, str]:
    """One command per system for the system packages of a tool, or nothing."""
    raw = item.get("system_packages")
    if raw is None:
        return {}
    if (not isinstance(raw, dict) or not raw or not set(raw) <= set(PLATFORMS)
            or not all(isinstance(command, str) and command.strip() for command in raw.values())
            or any(command.split()[0] == "sudo" for command in raw.values())):
        raise ToolsListError(
            f"{label}: system_packages needs one command, written without sudo, for one or "
            f"more of: {', '.join(PLATFORMS)}")
    return {system: command.strip() for system, command in raw.items()}


def _uninstall(item: dict, label: str) -> dict[str, str]:
    """One command per system that removes the tool, or nothing."""
    raw = item.get("uninstall")
    if raw is None:
        return {}
    if not isinstance(raw, dict) or set(raw) != set(PLATFORMS) or not all(
            isinstance(command, str) and command.strip() for command in raw.values()):
        raise ToolsListError(
            f"{label}: uninstall needs one command for each of: {', '.join(PLATFORMS)}")
    return {system: str(raw[system]).strip() for system in PLATFORMS}


_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def _checksum(item: dict, label: str) -> dict[str, str]:
    """One SHA-256 per system, or nothing."""
    raw = item.get("checksum")
    if raw is None:
        return {}
    if not isinstance(raw, dict) or set(raw) != set(PLATFORMS):
        raise ToolsListError(
            f"{label}: checksum needs one value for each of: {', '.join(PLATFORMS)}")
    for system, value in raw.items():
        if not _SHA256_RE.match(str(value)):
            raise ToolsListError(
                f"{label}: checksum for {system} is not a SHA-256 (64 hex characters)")
    return {system: str(value) for system, value in raw.items()}


def parse_version(text: str) -> tuple[int, ...] | None:
    """The first dotted number in the text, for example 'git version 2.53.0' -> (2, 53, 0)."""
    match = _VERSION_RE.search(text)
    if not match:
        return None
    return tuple(int(part) for part in match.group(0).split("."))


_COMPARATOR_RE = re.compile(r"(>=|<=|>|<|=|\^|~)?\s*v?(\d+(?:\.\d+)*)")


def range_words(spec: str) -> list[list[tuple[str, tuple[int, ...]]]] | None:
    """An npm range (`^22.22.2 || >=24`, `>=20 <21`): its alternatives, each a list of
    (sign, version). None when a part is not a comparator."""
    alternatives = []
    for alternative in spec.split("||"):
        text = alternative.strip()
        words = []
        while text:
            match = _COMPARATOR_RE.match(text)
            if not match:
                return None
            sign, bound = match.group(1) or "", tuple(int(p) for p in match.group(2).split("."))
            if sign in ("~", ">", "<=") and len(bound) < 3:
                return None     # npm reads these short forms otherwise; never guess (#411)
            words.append((sign, bound))
            text = text[match.end():].lstrip()
        if not words:
            return None
        alternatives.append(words)
    return alternatives


def _meets(found: tuple[int, ...], sign: str, bound: tuple[int, ...]) -> bool:
    given, width = len(bound), max(len(found), len(bound), 3)
    have, want = _pad(found, width), _pad(bound, width)
    if sign == ">=":
        return have >= want
    if sign == ">":
        return have > want
    if sign == "<=":
        return have <= want
    if sign == "<":
        return have < want
    if sign == "^":                     # the same major line, not older
        return have >= want and have[0] == want[0]
    if sign == "~":                     # the same minor line, not older
        return have >= want and have[:2] == want[:2]
    return have[:given] == want[:given]     # `20`: that line; `=1.2.3`: exactly


def version_ok(found: tuple[int, ...], wanted: str, rule: str) -> bool:
    """exact: found starts with wanted ('3.13' accepts 3.13.1). minimum: found is not older.
    range: found is in the npm range (Node.js: only some major lines have what the frontend
    needs, issue #411)."""
    if rule == "range":
        return any(all(_meets(found, sign, bound) for sign, bound in words)
                   for words in range_words(wanted) or [])
    want = tuple(int(part) for part in wanted.split("."))
    if rule == "exact":
        return found[:len(want)] == want
    width = max(len(found), len(want))
    return _pad(found, width) >= _pad(want, width)


def _pad(parts: tuple[int, ...], width: int) -> tuple[int, ...]:
    return parts + (0,) * (width - len(parts))


def platform_key() -> str:
    if sys.platform.startswith("linux"):
        return "linux"
    if sys.platform == "darwin":
        return "macos"
    raise ToolsListError("unsupported system: use Linux or macOS. On Windows, use WSL.")


def is_ci(environ: Mapping[str, str]) -> bool:
    """CI=1 and CI=true both mean: this is a CI machine, ask no questions."""
    return environ.get("CI", "").strip().lower() in ("1", "true")
