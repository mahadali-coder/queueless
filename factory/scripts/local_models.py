"""The facts of this machine about local models: read from .factory/local.env.

That file is never committed and never holds a key. A tool reads its key from a variable of
the shell (LOCAL_API_KEY). See docs/guides/choosing-a-setup.md.

FACTORY_LOCAL_ENV, when set, names another file to read instead, by its full path: for a
worktree or a CI runner, which has no .factory/local.env of its own.
"""
from __future__ import annotations

import json
import os
import re
import urllib.parse
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

FILE = ".factory/local.env"
EXAMPLE = ".factory/local.env.example"
KEY_VARIABLE = "LOCAL_API_KEY"
PATH_VARIABLE = "FACTORY_LOCAL_ENV"     # a full path to the file to read instead of FILE
REQUIRED = ("LOCAL_BASE_URL", "LOCAL_CODING_MODEL", "LOCAL_FAST_MODEL")
OPTIONAL = {"LOCAL_FAST_BASE_URL": "", "LOCAL_CONTEXT_TOKENS": "",
            "LOCAL_EXTRA_BODY": "{}", "LOCAL_FAST_EXTRA_BODY": "", "GATEWAY_CLAUDE_SETTINGS": "",
            "CODEX_PROFILE": "",
            "LOCAL_FAMILY": "", "LOCAL_FAST_FAMILY": "",
            "GATEWAY_PORT": "4000", "LOCAL_PROVIDER": "hosted_vllm",
            "LOCAL_EFFORT_CODING": "{}", "LOCAL_EFFORT_FAST": "{}",
            "NEXT_MODEL": "",           # read by next_model.py: the model `make next` builds with
            # Read by checker_model.py: the model of the spec review on this machine.
            "CHECKER_MODEL_URL": "", "CHECKER_MODEL_NAME": "",
            "AI_TOOL": "",              # read by ai_tool.py: the tool `make next` starts (#383)
            # Read by codex_model.py: Codex's model and reasoning level (#455).
            "CODEX_MODEL": "", "CODEX_EFFORT": ""}
FAMILY = "local"                    # the family of a local model, until the team names another
FAMILIES = ("LOCAL_FAMILY", "LOCAL_FAST_FAMILY")
FAMILY_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,39}")
SECRET_ENDINGS = ("_KEY", "_TOKEN", "_SECRET", "_PASSWORD")
ROLES = ("coding", "fast")
PROVIDERS = ("hosted_vllm", "openai")   # how the gateway talks to the model server
EFFORTS = {"coding": "LOCAL_EFFORT_CODING", "fast": "LOCAL_EFFORT_FAST"}
GATEWAY_SETTINGS = ("GATEWAY_PORT", "LOCAL_PROVIDER", *EFFORTS.values())
ADDRESSES = ("LOCAL_BASE_URL", "LOCAL_FAST_BASE_URL")
NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")    # what the left side of NAME=value looks like


class LocalError(Exception):
    """The local file is missing or wrong. The text never holds a value of the file."""


@dataclass(frozen=True)
class Local:
    base_url: str
    coding: str
    fast: str
    context_tokens: int | None      # None: not set; the tool keeps its own default
    extra_body: dict[str, object]
    gateway_claude_settings: str
    codex_profile: str
    fast_base_url: str = ""         # empty: the fast model is on the same address
    family: str = ""                # a name the team chose for the coding model's family
    fast_family: str = ""           # empty: the fast model is of the same family
    gateway_port: int = 4000        # the port of `make gateway`, on 127.0.0.1
    provider: str = "hosted_vllm"   # how the gateway talks to the model server
    # Per role: the effort a tool sends -> the effort the model takes. None: thinking off.
    effort: dict[str, dict[str, str | None]] = field(
        default_factory=lambda: {role: {} for role in ROLES})
    # The extra fields for the fast model's requests. None: the same as extra_body.
    fast_extra_body: dict[str, object] | None = None

    def model(self, role: str) -> str:
        if role not in ROLES:
            raise LocalError(f"unknown model role {role!r}; use one of: {', '.join(ROLES)}")
        return self.coding if role == "coding" else self.fast

    def extra(self, role: str) -> dict[str, object]:
        """The extra fields sent with every request to this role's model."""
        if role not in ROLES:
            raise LocalError(f"unknown model role {role!r}; use one of: {', '.join(ROLES)}")
        if role == "fast" and self.fast_extra_body is not None:
            return self.fast_extra_body
        return self.extra_body

    def base(self, role: str) -> str:
        """The address of the server for this role's model."""
        if role not in ROLES:
            raise LocalError(f"unknown model role {role!r}; use one of: {', '.join(ROLES)}")
        return self.fast_base_url or self.base_url if role == "fast" else self.base_url

    def family_of(self, role: str) -> str:
        """The family of this role's model: the team's own name for it, or `local`. It is
        only compared with another family. It is never printed."""
        if role not in ROLES:
            raise LocalError(f"unknown model role {role!r}; use one of: {', '.join(ROLES)}")
        named = self.fast_family or self.family if role == "fast" else self.family
        return named or FAMILY


def _entries(text: str) -> list[tuple[int, str, str]]:
    """Line number, name and value of every `NAME=value` line.

    A line that is not one is refused by its number alone. A pasted key can end in `=`, and
    its first part would then read as a name: so a left side is shown only when it has the
    shape of a name, and a name the file does not know is never shown (see `load`).
    """
    found = []
    for number, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name, mark, value = line.partition("=")
        name = name.strip()
        if not mark or not NAME.fullmatch(name):
            raise LocalError(f"{FILE}, line {number}: write NAME=value")
        if name.upper().endswith(SECRET_ENDINGS):
            raise LocalError(f"{FILE}, line {number}: this line looks like a key. A key does "
                             "not belong in this file. Set it in the shell instead.")
        found.append((number, name, value.strip()))
    return found


def parse(text: str) -> dict[str, str]:
    """`NAME=value` lines. Blank lines and lines that start with # are skipped."""
    return {name: value for _, name, value in _entries(text)}


def address_problem(name: str, address: str) -> str | None:
    """Why this address may not be used: one sentence that never holds the address. None: it
    may be used. An empty address is not judged here: whether it may be empty is the caller's
    rule."""
    if not address:
        return None
    try:
        parts = urllib.parse.urlsplit(address)
        host = parts.hostname
    except ValueError:
        return f"{name} is not an address that can be read."
    if parts.username is not None or parts.password is not None:
        return (f"{name} holds a user or a password. Take it out of the address. If the server "
                f"wants a key, set {KEY_VARIABLE} in the shell instead.")
    if parts.scheme.lower() not in ("http", "https") or not host:
        # Without this, `user:password@host/v1` reads as an address with no login in it.
        return f"{name} must start with http:// or https:// and name a host."
    return None


def path_of(root: Path, environ: Mapping[str, str] | None = None) -> Path:
    """The file to read: the one FACTORY_LOCAL_ENV names, else .factory/local.env of `root`.
    A relative FACTORY_LOCAL_ENV is refused: it would depend on the folder a command starts in."""
    named = (os.environ if environ is None else environ).get(PATH_VARIABLE, "")
    if not named:
        return root / FILE
    if not Path(named).is_absolute():
        raise LocalError(f"{PATH_VARIABLE} must be a full path (one that starts with /).")
    return Path(named)


def read_values(root: Path, environ: Mapping[str, str] | None = None) -> dict[str, str]:
    """The `NAME=value` lines of the local file (the one FACTORY_LOCAL_ENV names, else
    .factory/local.env), read as `parse` reads them: the one reader of next_model.py,
    checker_model.py and the set-up stage. No .factory/local.env is no line; a file that
    FACTORY_LOCAL_ENV names must be there. LocalError says what is wrong, never with the path
    (it may name a person's folders) or a value."""
    path = path_of(root, environ)
    named = path != root / FILE
    what = f"the file that {PATH_VARIABLE} names" if named else FILE
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        if named:
            raise LocalError(f"{what} is missing.") from None
        return {}
    except (OSError, UnicodeDecodeError):
        raise LocalError(f"{what} cannot be read.") from None
    return parse(text)


def load(root: Path, environ: Mapping[str, str] | None = None) -> Local:
    path = path_of(root, environ)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        if path != root / FILE:     # the path is not shown: it may name a person's folders
            raise LocalError(f"the file that {PATH_VARIABLE} names is missing.") from error
        raise LocalError(f"{FILE} is missing. Copy {EXAMPLE} to {FILE} and fill it in.") from error
    return read(text)


def read(text: str) -> Local:
    """The values of a local file, from its text. The same rules as `load`, with no file."""
    entries = _entries(text)
    values = {name: value for _, name, value in entries}
    for number, name, _ in entries:
        if name not in REQUIRED and name not in OPTIONAL:
            raise LocalError(f"{FILE}, line {number}: unknown name. The names are in {EXAMPLE}.")
    missing = [name for name in REQUIRED if not values.get(name)]
    if missing:
        raise LocalError(f"{FILE}: {missing[0]} is missing or empty.")
    # An empty gateway setting (GATEWAY_PORT=) means its default.
    merged = {**OPTIONAL, **{name: value for name, value in values.items()
                             if value or name not in GATEWAY_SETTINGS}}
    for name in ADDRESSES:
        problem = address_problem(name, merged[name])
        if problem:
            raise LocalError(f"{FILE}: {problem}")
    for name in FAMILIES:
        if merged[name] and not FAMILY_NAME.fullmatch(merged[name]):
            raise LocalError(f"{FILE}: {name} must be one word that you choose, of letters and "
                             "digits. It is a name for a family of models, not an address.")
    try:
        context = int(merged["LOCAL_CONTEXT_TOKENS"]) if merged["LOCAL_CONTEXT_TOKENS"] else None
    except ValueError as error:
        raise LocalError(f"{FILE}: LOCAL_CONTEXT_TOKENS must be a whole number.") from error
    extra = _object("LOCAL_EXTRA_BODY", merged["LOCAL_EXTRA_BODY"])
    fast_extra = merged["LOCAL_FAST_EXTRA_BODY"]
    return Local(base_url=merged["LOCAL_BASE_URL"], coding=merged["LOCAL_CODING_MODEL"],
                 fast=merged["LOCAL_FAST_MODEL"], context_tokens=context, extra_body=extra,
                 gateway_claude_settings=merged["GATEWAY_CLAUDE_SETTINGS"],
                 codex_profile=merged["CODEX_PROFILE"],
                 fast_base_url=merged["LOCAL_FAST_BASE_URL"],
                 family=merged["LOCAL_FAMILY"], fast_family=merged["LOCAL_FAST_FAMILY"],
                 gateway_port=_port(merged["GATEWAY_PORT"]), provider=_provider(merged),
                 effort={role: _effort(name, merged[name]) for role, name in EFFORTS.items()},
                 fast_extra_body=_object("LOCAL_FAST_EXTRA_BODY", fast_extra) if fast_extra
                 else None)


def _object(name: str, value: str) -> dict[str, object]:
    try:
        found = json.loads(value)
    except ValueError as error:
        raise LocalError(f"{FILE}: {name} must be a JSON object.") from error
    if not isinstance(found, dict):
        raise LocalError(f"{FILE}: {name} must be a JSON object.")
    return found


def _port(value: str) -> int:
    try:
        port = int(value)
    except ValueError:
        port = 0
    if not 0 < port < 65536:
        raise LocalError(f"{FILE}: GATEWAY_PORT must be a port number, from 1 to 65535.")
    return port


def _provider(merged: dict[str, str]) -> str:
    if merged["LOCAL_PROVIDER"] not in PROVIDERS:
        raise LocalError(f"{FILE}: LOCAL_PROVIDER must be one of: {', '.join(PROVIDERS)}.")
    return merged["LOCAL_PROVIDER"]


def _effort(name: str, value: str) -> dict[str, str | None]:
    """A JSON object from the effort a tool sends to the one the model takes (null: off)."""
    problem = f"{FILE}: {name} must be a JSON object of words, each to a word or null."
    try:
        table = json.loads(value)
    except ValueError as error:
        raise LocalError(problem) from error
    if not isinstance(table, dict) or not all(
            isinstance(to, str | None) for to in table.values()):
        raise LocalError(problem)
    return table
