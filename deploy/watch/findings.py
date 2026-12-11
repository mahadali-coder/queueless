"""findings: the one file the watch's `read` job hands to its `publish` job.

`read` holds read rights only and writes `findings.json`; `publish` holds `issues: write` and
trusts nothing in it: `load` refuses a file over 256 KB, an unknown or missing field, a wrong
type, a key outside the closed pattern, and any text that GitHub could act on in a title or a
field name. Standard library only; runs on Python 3.12.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Literal, cast, get_args

LIMIT_BYTES = 256 * 1024
Kind = Literal["error", "health", "deploy", "backup", "alert", "observe", "disk"]
Label = Literal["from-production", "from-monitor"]
State = Literal["firing", "fine", "not-run"]
KINDS: tuple[str, ...] = get_args(Kind)
LABELS: tuple[str, ...] = get_args(Label)
STATES: tuple[str, ...] = get_args(State)
# What the error-reading agent did with an error group: `now` (asked in this run, so its guess
# or its lack of one is the answer), `before` (read at this count in an earlier run), `no`.
Agent = Literal["no", "before", "now"]
AGENTS: tuple[str, ...] = get_args(Agent)
# Errors come from people's use of the app; everything else from a check.
LABEL_OF: dict[str, Label] = {kind: "from-production" if kind == "error" else "from-monitor"
                              for kind in KINDS}
# Printable ASCII after the prefix, without `<`, `>` and `@`: the key sits in an HTML comment in
# the body, and a key that closed it could mention a person. The space is allowed: an error's
# key holds one (`error:<ErrorType>:<METHOD> <route>`).
KEY_CHARS = r"[\x20-\x3b\x3d\x3f\x41-\x7e]"
PREFIXES = "error|health|deploy|backup|observe|disk"
KEY = re.compile(rf"({PREFIXES}):{KEY_CHARS}{{1,200}}")
TITLE = re.compile(r"[\w ./{}:(),'-]{1,200}")
FIELD_NAME = re.compile(r"[A-Za-z0-9 ()._-]{1,40}")
TIME = re.compile(r"[0-9TZ:+. -]{10,40}")
ALERT_NAME = re.compile(r"[a-z0-9-]{1,60}")
AREA = re.compile(r"[a-z0-9_-]{1,40}")
SUSPECT = re.compile(r"[0-9a-f]{7}")
RELEASE = re.compile(r"[\w.-]{1,40}")


class FindingsError(ValueError):
    """The file is not a findings file this publisher accepts."""


@dataclass(frozen=True)
class Guess:
    """The error-reading agent's checked answer: a module name or `unknown`, and a commit."""
    area: str
    suspect: str | None


@dataclass(frozen=True)
class Finding:
    key: str
    kind: Kind
    label: Label
    state: State
    title: str
    fields: list[tuple[str, str | int]]
    guess: Guess | None = None
    agent: Agent = "no"


@dataclass(frozen=True)
class AlertSeen:
    name: str
    count: int
    first_at: str
    last_at: str


@dataclass(frozen=True)
class Findings:
    version: Literal[1]
    run_at: str
    release: str | None
    triage_calls: int
    items: list[Finding]
    disk_free_bytes: int | None
    observe_heartbeat_at: str | None
    last_offsite_at: str | None
    alerts: list[AlertSeen]


def dump(f: Findings) -> bytes:
    data = {
        "version": f.version, "run_at": f.run_at, "release": f.release,
        "triage_calls": f.triage_calls,
        "items": [{"key": i.key, "kind": i.kind, "label": i.label, "state": i.state,
                   "title": i.title, "fields": [[name, value] for name, value in i.fields],
                   "guess": None if i.guess is None else {"area": i.guess.area,
                                                         "suspect": i.guess.suspect},
                   "agent": i.agent}
                  for i in f.items],
        "disk_free_bytes": f.disk_free_bytes,
        "observe_heartbeat_at": f.observe_heartbeat_at,
        "last_offsite_at": f.last_offsite_at,
        "alerts": [{"name": a.name, "count": a.count, "first_at": a.first_at,
                    "last_at": a.last_at} for a in f.alerts],
    }
    return json.dumps(data, ensure_ascii=True, indent=1).encode() + b"\n"


def _fail(why: str) -> FindingsError:
    return FindingsError(f"findings refused: {why}")


def _object(value: object, names: set[str], where: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise _fail(f"{where} is not an object")
    found = cast(dict[str, Any], value)
    if set(found) != names:
        extra, missing = sorted(set(found) - names), sorted(names - set(found))
        raise _fail(f"{where}: unknown fields {extra}, missing fields {missing}")
    return found


def _int(value: object, where: str, nullable: bool = False) -> int | None:
    if value is None and nullable:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise _fail(f"{where} is not a whole number of zero or more")
    return value


def _text(value: object, where: str, pattern: re.Pattern[str] | None = None,
          nullable: bool = False, limit: int = 400) -> str | None:
    if value is None and nullable:
        return None
    if not isinstance(value, str) or len(value) > limit:
        raise _fail(f"{where} is not a string of at most {limit} characters")
    if pattern is not None and not pattern.fullmatch(value):
        raise _fail(f"{where} does not match {pattern.pattern}")
    return value


def _one_of(value: object, allowed: tuple[str, ...], where: str) -> Any:
    if value not in allowed:
        raise _fail(f"{where} is not one of {list(allowed)}")
    return value


def _guess(value: object, where: str) -> Guess | None:
    if value is None:
        return None
    found = _object(value, {"area", "suspect"}, where)
    return Guess(cast(str, _text(found["area"], f"{where}.area", AREA)),
                 _text(found["suspect"], f"{where}.suspect", SUSPECT, nullable=True))


def _fields(value: object, where: str) -> list[tuple[str, str | int]]:
    if not isinstance(value, list) or len(cast(list[object], value)) > 20:
        raise _fail(f"{where} is not a list of at most 20 pairs")
    fields: list[tuple[str, str | int]] = []
    for n, pair in enumerate(cast(list[object], value)):
        if not isinstance(pair, list) or len(cast(list[object], pair)) != 2:
            raise _fail(f"{where}[{n}] is not a [name, value] pair")
        name, raw = cast(list[object], pair)
        name = cast(str, _text(name, f"{where}[{n}] name", FIELD_NAME))
        if isinstance(raw, bool) or not isinstance(raw, (str, int)):
            raise _fail(f"{where}[{n}] value is not a string or a whole number")
        if isinstance(raw, str):
            _text(raw, f"{where}[{n}] value")
        fields.append((name, raw))
    return fields


def _item(value: object, where: str) -> Finding:
    if isinstance(value, dict) and "agent" not in value:
        value = {**value, "agent": "no"}          # a file of the version before `agent`
    found = _object(value, {"key", "kind", "label", "state", "title", "fields", "guess",
                            "agent"}, where)
    kind = _one_of(found["kind"], KINDS, f"{where}.kind")
    label = _one_of(found["label"], LABELS, f"{where}.label")
    if found["guess"] is not None and kind != "error":
        raise _fail(f"{where}.guess on the kind {kind}: only an error has one")
    agent = _one_of(found["agent"], AGENTS, f"{where}.agent")
    if agent != "no" and kind != "error":
        raise _fail(f"{where}.agent on the kind {kind}: only an error has one")
    if label != LABEL_OF[kind]:
        raise _fail(f"{where}.label {label} does not belong to the kind {kind}")
    return Finding(key=cast(str, _text(found["key"], f"{where}.key", KEY)), kind=kind,
                   label=label, state=_one_of(found["state"], STATES, f"{where}.state"),
                   title=cast(str, _text(found["title"], f"{where}.title", TITLE)),
                   fields=_fields(found["fields"], f"{where}.fields"),
                   guess=_guess(found["guess"], f"{where}.guess"), agent=agent)


def _alert(value: object, where: str) -> AlertSeen:
    found = _object(value, {"name", "count", "first_at", "last_at"}, where)
    return AlertSeen(cast(str, _text(found["name"], f"{where}.name", ALERT_NAME)),
                     cast(int, _int(found["count"], f"{where}.count")),
                     cast(str, _text(found["first_at"], f"{where}.first_at", TIME)),
                     cast(str, _text(found["last_at"], f"{where}.last_at", TIME)))


def _list(value: object, where: str) -> list[object]:
    if not isinstance(value, list):
        raise _fail(f"{where} is not a list")
    return cast(list[object], value)


TOP = {"version", "run_at", "release", "triage_calls", "items", "disk_free_bytes",
       "observe_heartbeat_at", "last_offsite_at", "alerts"}


def load(raw: bytes) -> Findings:
    if len(raw) > LIMIT_BYTES:
        raise _fail(f"{len(raw)} bytes, more than {LIMIT_BYTES}")
    try:
        data: object = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        raise _fail("not JSON") from None
    top = _object(data, TOP, "the file")
    if top["version"] != 1 or isinstance(top["version"], bool):
        raise _fail("version is not 1")
    items = [_item(item, f"items[{n}]") for n, item in enumerate(_list(top["items"], "items"))]
    keys = [item.key for item in items]
    if len(keys) != len(set(keys)):
        raise _fail("a key is given twice")
    return Findings(
        version=1, run_at=cast(str, _text(top["run_at"], "run_at", TIME)),
        release=_text(top["release"], "release", RELEASE, nullable=True),
        triage_calls=cast(int, _int(top["triage_calls"], "triage_calls")), items=items,
        disk_free_bytes=_int(top["disk_free_bytes"], "disk_free_bytes", nullable=True),
        observe_heartbeat_at=_text(top["observe_heartbeat_at"], "observe_heartbeat_at", TIME,
                                   nullable=True),
        last_offsite_at=_text(top["last_offsite_at"], "last_offsite_at", TIME, nullable=True),
        alerts=[_alert(a, f"alerts[{n}]") for n, a in enumerate(_list(top["alerts"], "alerts"))])
