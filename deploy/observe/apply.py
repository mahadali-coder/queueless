#!/usr/bin/env python3
"""apply: sets OpenObserve up for the app. The owner runs it on the deploy host:

    python3 deploy/observe/apply.py --env ~/.config/<service>-observe/observe.env \
        --alerts deploy/observe/alerts.yaml --service <service> --stream app \
        [--url http://127.0.0.1:5080] [--service-yaml deploy/service.yaml]

It logs in as root (from observe.env) and makes what is missing, changes what differs, and
leaves the rest: the ingest user, retention per stream, the alerts template and destination,
the enabled alerts and the dashboards. A second run prints `same` for everything. It prints
`<kind> <name> <created|updated|same>` lines only, never a value from observe.env.

The ingest credential is the ingest passcode of a user with role admin (the form OpenObserve
v1.1.0 was measured with). The user's login password is made at random and thrown away, so
nobody can log in as that user; only the passcode is kept, and apply.py writes it into
observe.env as OBSERVE_INGEST_PASSWORD (the owner copies it to the app's settings).

A passcode once written is never replaced by mistake: apply.py makes a new one only when
OBSERVE_INGEST_PASSWORD is empty. When the passcode in the file no longer works, it stops and
says so. It deletes only a user it made itself (last name `ingest`), and refuses an ingest user
that is the root user.

The service name, the stream and the slow-request limit (`request_p95_seconds` of
deploy/service.yaml, read with a fixed pattern) are filled into alerts.yaml and the dashboards.
Standard library only; Python 3.12.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import secrets
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

ORG = "default"
DESTINATION = "app-alerts"
WEBHOOK_URL = "http://backend:8020/ops/alerts"
ALERT_STREAM_TYPE = "traces"
RETENTION_DAYS = 30
INGEST_LABEL = "ingest"  # the user's label, and the last name that marks a user apply.py made
HTTP_TIMEOUT = 30
PLAIN_SERVICE = re.compile(r"[a-z0-9][a-z0-9_-]{0,62}")
PLAIN_STREAM = re.compile(r"[A-Za-z0-9_]{1,64}")
PLAIN_URL = re.compile(r"https?://[A-Za-z0-9.\[\]:-]+(/[A-Za-z0-9._/-]*)?")
# Plain http sends the root login in clear: only to this host.
THIS_HOST_URL = re.compile(r"http://(127\.0\.0\.1|localhost|\[::1\])(:\d+)?(/.*)?")
# OpenObserve v1.1.0's password rule (8 to 128 characters, a lowercase letter, an uppercase
# letter, a digit and a special character), with the special characters kept to `-` and `_`:
# Compose's --env-file reads quotes, `$`, `#` and spaces in its own way, and apply.py does not.
SAFE_PASSWORD = re.compile(r"[A-Za-z0-9_-]{8,128}")
P95_LINE = re.compile(r"^  request_p95_seconds:\s*(\d+)\s*(#.*)?$", re.M)
SERVICE_YAML = Path(__file__).resolve().parents[1] / "service.yaml"


@dataclass(frozen=True)
class Facts:
    """What OpenObserve v1.1.0 was measured to need. It has no read-only role, so apply.py
    makes no reader user (query.py's credential)."""

    ingest_form: str
    ingest_role: str
    name_placeholder: str
    zero_count_alert: bool


FACTS = Facts(ingest_form="passcode", ingest_role="admin", name_placeholder="{alert_name}",
              zero_count_alert=True)


@dataclass(frozen=True)
class Alert:
    name: str
    stream: str
    sql: str
    period_minutes: int | None
    threshold: int
    issue_key: str | None
    enabled: bool


@dataclass(frozen=True)
class User:
    label: str
    email: str
    role: str
    secret: str  # the passcode in observe.env; empty means "make a new one"


@dataclass(frozen=True)
class Wanted:
    users: tuple[User, ...]
    retention: Mapping[tuple[str, str], int]
    template: Mapping[str, Any]
    destination: Mapping[str, Any]
    alerts: Mapping[str, Mapping[str, Any]]
    dashboards: Mapping[str, Mapping[str, Any]]


@dataclass(frozen=True)
class Current:
    users: Mapping[str, tuple[str, str]]  # email -> (role, last name)
    working: frozenset[str]  # labels of users whose secret works
    streams: Mapping[tuple[str, str], int | None]  # existing streams -> retention days
    templates: Mapping[str, Mapping[str, Any]]
    destinations: Mapping[str, Mapping[str, Any]]
    alerts: Mapping[str, tuple[str, Mapping[str, Any]]]  # name -> (id, body)
    dashboards: Mapping[str, tuple[str, Mapping[str, Any]]]  # title -> (id, body)


@dataclass(frozen=True)
class Change:
    kind: str
    name: str
    action: str  # created | updated | same
    body: Mapping[str, Any] = field(default_factory=dict)
    ref: str = ""  # the alert's or dashboard's id, the user's email, the stream's type


class ApplyError(Exception):
    """OpenObserve refused a call, or a change would be unsafe. The message names only the
    kind and the name, never a value."""


class Unreachable(Exception):
    """OpenObserve did not answer at all."""


class OOClient(Protocol):
    def call(self, method: str, path: str, body: object = None, *,
             auth: tuple[str, str] | None = None) -> tuple[int, Any]: ...


def meets_password_rule(password: str) -> bool:
    return (SAFE_PASSWORD.fullmatch(password) is not None
            and all(re.search(cls, password) for cls in ("[a-z]", "[A-Z]", "[0-9]", "[-_]")))


def ingest_login() -> str:
    """A random login password for the ingest user that always meets the password rule."""
    return secrets.token_urlsafe(32) + "aA1-"


def _email_path(email: str) -> str:
    return urllib.parse.quote(email, safe="@")


# --- reading the files


_LINE = re.compile(r"^(?:(- )|  )([a-z_]+): (.*)$")


def _scalar(text: str) -> object:
    if text in ("null", "true", "false") or re.fullmatch(r"-?\d+", text) or text.startswith('"'):
        return json.loads(text)
    if re.fullmatch(r"[A-Za-z0-9_.:-]+", text):
        return text
    raise ValueError(f"alerts.yaml: not a plain value: {text}")


def load_alerts(path: Path) -> list[Alert]:
    """The alerts of alerts.yaml, read as the plain subset its header describes."""
    rows: list[dict[str, object]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        found = _LINE.match(line)
        if not found:
            raise ValueError(f"alerts.yaml: not a plain line: {line}")
        if found.group(1):
            rows.append({})
        elif not rows:
            raise ValueError("alerts.yaml: a value before the first alert")
        rows[-1][found.group(2)] = _scalar(found.group(3).strip())
    return [Alert(**row) for row in rows]  # type: ignore[arg-type]


def request_p95_seconds(path: Path) -> int | None:
    """`request_p95_seconds` under `targets:` of service.yaml, or None when it is not there."""
    found = P95_LINE.search(path.read_text(encoding="utf-8"))
    return int(found.group(1)) if found else None


def read_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.lstrip().startswith("#") and "=" in line:
            name, _, value = line.partition("=")
            values[name.strip()] = value.strip()
    return values


def save_env_value(path: Path, name: str, value: str) -> None:
    """Sets `name=value` in the env file, in place of its line, keeping the file -rw-------."""
    lines = path.read_text(encoding="utf-8").splitlines()
    out = [f"{name}={value}" if line.partition("=")[0].strip() == name else line
           for line in lines]
    if f"{name}={value}" not in out:
        out.append(f"{name}={value}")
    handle, temp = tempfile.mkstemp(dir=path.parent, prefix=".observe-env-")
    try:
        os.fchmod(handle, 0o600)
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            file.write("\n".join(out) + "\n")
        os.replace(temp, path)
    except BaseException:  # pragma: no cover - a full disk or a lost folder
        Path(temp).unlink(missing_ok=True)
        raise


# --- what should be there


def retention(stream: str) -> dict[tuple[str, str], int]:
    """Days kept per stream; apply.py makes these streams when they are missing."""
    return {(stream, "logs"): RETENTION_DAYS, (stream, "traces"): RETENTION_DAYS}


def _fill(text: str, fills: Mapping[str, str]) -> str:
    for name, value in fills.items():
        text = text.replace("{" + name + "}", value)
    return text


def alert_body(alert: Alert, fills: Mapping[str, str], service: str) -> dict[str, Any]:
    period = alert.period_minutes or 15
    return {
        "name": alert.name, "stream_type": ALERT_STREAM_TYPE,
        "stream_name": _fill(alert.stream, fills), "is_real_time": False,
        "query_condition": {"type": "sql", "sql": _fill(alert.sql, fills)},
        "trigger_condition": {"period": period, "operator": ">=", "threshold": alert.threshold,
                              "frequency": period, "frequency_type": "minutes", "silence": 0},
        "destinations": [DESTINATION], "enabled": True,
        "description": f"{service} {alert.issue_key or 'heartbeat'}",
    }


def wanted(alerts_yaml: Path, env: Mapping[str, str], facts: Facts, *, service: str,
           stream: str, request_p95_seconds: int) -> Wanted:
    fills = {"stream": stream, "service": service,
             "request_p95_micros": str(request_p95_seconds * 1_000_000)}
    users = (User(INGEST_LABEL, env["OBSERVE_INGEST_USER"], facts.ingest_role,
                  env.get("OBSERVE_INGEST_PASSWORD", "")),)
    alerts = {a.name: alert_body(a, fills, service) for a in load_alerts(alerts_yaml)
              if a.enabled and (facts.zero_count_alert or a.name != "no-data")}
    dashboards = {}
    folder = alerts_yaml.parent / "dashboards"
    if not any(folder.glob("*.json")):
        print(f"apply: no dashboards found at {folder}", file=sys.stderr)
    for path in sorted(folder.glob("*.json")):
        board = json.loads(_fill(path.read_text(encoding="utf-8"), fills))
        dashboards[board["title"]] = board
    body = json.dumps({"alert": facts.name_placeholder})
    return Wanted(
        users=users, retention=retention(stream),
        template={"name": DESTINATION, "body": body, "type": "http"},
        destination={"name": DESTINATION, "url": WEBHOOK_URL, "method": "post", "type": "http",
                     "template": DESTINATION,
                     "headers": {"Authorization": f"Bearer {env['OBSERVE_ALERT_TOKEN']}"}},
        alerts=alerts, dashboards=dashboards)


# --- what is there


def _get(client: OOClient, path: str) -> Any:
    status, body = client.call("GET", path)
    return body if status == 200 else None


def _works(client: OOClient, user: User) -> bool:
    if not user.secret:
        return False
    # An empty batch: ingests nothing, answers 200 only to a working passcode.
    status, _ = client.call("POST", f"/api/{ORG}/v1/logs", {"resourceLogs": []},
                            auth=(user.email, user.secret))
    if status == 200:
        return True
    if status in (401, 403):
        return False
    # Any other answer says nothing about the passcode: stop, rather than act on a guess.
    raise ApplyError(f"user {user.label}: OpenObserve answered {status} to the passcode check")


def read_current(client: OOClient, want: Wanted) -> Current:
    listed = _get(client, f"/api/{ORG}/users") or {}
    users = {str(u.get("email")).lower(): (str(u.get("role")), str(u.get("last_name") or ""))
             for u in listed.get("data", [])}
    working = frozenset(u.label for u in want.users
                        if u.email.lower() in users and _works(client, u))
    streams: dict[tuple[str, str], int | None] = {}
    for kind in sorted({kind for _, kind in want.retention}):
        names = {s.get("name") for s in (_get(client, f"/api/{ORG}/streams?type={kind}")
                                         or {}).get("list", [])}
        for stream, stream_kind in want.retention:
            if stream_kind == kind and stream in names:
                schema = _get(client, f"/api/{ORG}/streams/{stream}/schema?type={kind}") or {}
                streams[(stream, kind)] = (schema.get("settings") or {}).get("data_retention")
    templates = {}
    if (found := _get(client, f"/api/{ORG}/alerts/templates/{DESTINATION}")) is not None:
        templates[DESTINATION] = found
    destinations = {}
    if (found := _get(client, f"/api/{ORG}/alerts/destinations/{DESTINATION}")) is not None:
        destinations[DESTINATION] = found
    alerts = {}
    for item in (_get(client, f"/api/v2/{ORG}/alerts") or {}).get("list", []):
        if item.get("name") in want.alerts:
            alert_id = str(item.get("alert_id") or item.get("id"))
            alerts[item["name"]] = (alert_id, _get(client, f"/api/v2/{ORG}/alerts/{alert_id}")
                                    or {})
    dashboards = {}
    for item in (_get(client, f"/api/{ORG}/dashboards") or {}).get("dashboards", []):
        if item.get("title") in want.dashboards:
            dash_id = str(item.get("dashboard_id"))
            got = _get(client, f"/api/{ORG}/dashboards/{dash_id}") or {}
            # v1.1.0 wraps the board under "v<version>" and wants its hash back on an update.
            board = got.get(f"v{got.get('version')}") or got
            ref = f"{dash_id}?hash={urllib.parse.quote(str(got['hash']))}" if got.get("hash") \
                else dash_id
            dashboards[item["title"]] = (ref, board)
    return Current(users, working, streams, templates, destinations, alerts, dashboards)


# --- the difference


def _covers(have: object, want: object) -> bool:
    """True when every value in `want` is in `have` (extra keys in `have` do not count)."""
    if isinstance(want, Mapping):
        return isinstance(have, Mapping) and all(
            key in have and _covers(have[key], value) for key, value in want.items())
    if isinstance(want, list):
        # OpenObserve adds keys inside a dashboard's panels and queries.
        return isinstance(have, list) and len(have) == len(want) and all(
            _covers(h, w) for h, w in zip(have, want, strict=True))
    return have == want


def _one(kind: str, name: str, have: object | None, want: Mapping[str, Any],
         ref: str = "") -> Change:
    if have is None:
        return Change(kind, name, "created", want, ref)
    return Change(kind, name, "same" if _covers(have, want) else "updated", want, ref)


def _user_change(current: Current, user: User) -> Change:
    body = {"email": user.email, "role": user.role}
    if user.email.lower() not in current.users:
        return Change("user", user.label, "created", body, user.email)
    role, last_name = current.users[user.email.lower()]
    if user.secret:
        if user.label in current.working and role == user.role:
            return Change("user", user.label, "same", body, user.email)
        # Never replace a passcode the app may be using: the owner decides.
        raise ApplyError(f"user {user.label}: the passcode in observe.env does not work or the "
                         "role differs; to make a new one, empty OBSERVE_INGEST_PASSWORD in "
                         "observe.env and run apply.py again")
    if last_name != user.label:
        raise ApplyError(f"user {user.label}: OBSERVE_INGEST_USER names a user not made by "
                         "apply.py; name a new one")
    return Change("user", user.label, "updated", body, user.email)


def changes(current: Current, wanted: Wanted) -> list[Change]:
    """What `run` does to turn `current` into `wanted`. Pure; raises ApplyError for a change
    that would be unsafe, before anything is done."""
    out = [_user_change(current, user) for user in wanted.users]
    for (stream, kind), days in wanted.retention.items():
        name = f"{stream}/{kind}"
        if (stream, kind) in current.streams:
            action = "same" if current.streams[(stream, kind)] == days else "updated"
            out.append(Change("stream", name, action, {"data_retention": days}, kind))
        else:
            out.append(Change("stream", name, "created", {"data_retention": days}, kind))
    out.append(_one("template", DESTINATION, current.templates.get(DESTINATION),
                    wanted.template))
    out.append(_one("destination", DESTINATION, current.destinations.get(DESTINATION),
                    wanted.destination))
    for name, body in wanted.alerts.items():
        alert_id, have = current.alerts.get(name, ("", None))
        out.append(_one("alert", name, have, body, alert_id))
    for title, body in wanted.dashboards.items():
        dash_id, have = current.dashboards.get(title, ("", None))
        out.append(_one("dashboard", title, have, body, dash_id))
    return out


# --- doing it


def _send(client: OOClient, change: Change, method: str, path: str, body: object,
          auth: tuple[str, str] | None = None) -> Any:
    status, answer = client.call(method, path, body, auth=auth)
    if not 200 <= status < 300:
        raise ApplyError(f"{change.kind} {change.name}: OpenObserve answered {status}")
    return answer


def _make_user(client: OOClient, change: Change,
               save_passcode: Callable[[str], None] | None) -> None:
    email = change.ref
    if change.action == "updated":  # only a user apply.py made, and only with no passcode set
        _send(client, change, "DELETE", f"/api/{ORG}/users/{_email_path(email)}", None)
    login = ingest_login()  # never kept: nobody logs in as this user
    _send(client, change, "POST", f"/api/{ORG}/users",
          {"email": email, "password": login, "role": change.body["role"],
           "first_name": "observe", "last_name": change.name})
    answer = _send(client, change, "GET", f"/api/{ORG}/passcode", None, auth=(email, login))
    passcode = ((answer or {}).get("data") or {}).get("passcode") if isinstance(
        answer, dict) else None
    if not isinstance(passcode, str) or not passcode:
        raise ApplyError(f"{change.kind} {change.name}: OpenObserve gave no passcode")
    if save_passcode is not None:
        save_passcode(passcode)


def _apply(client: OOClient, change: Change,
           save_passcode: Callable[[str], None] | None) -> None:
    made = change.action == "created"
    match change.kind:
        case "user":
            _make_user(client, change, save_passcode)
        case "stream":
            stream = change.name.split("/")[0]
            if made:
                _send(client, change, "POST", f"/api/{ORG}/streams/{stream}?type={change.ref}",
                      {"fields": [], "settings": dict(change.body)})
            else:
                _send(client, change, "PUT",
                      f"/api/{ORG}/streams/{stream}/settings?type={change.ref}",
                      dict(change.body))
        case "template" | "destination":
            base = f"/api/{ORG}/alerts/{change.kind}s"
            _send(client, change, "POST" if made else "PUT",
                  base if made else f"{base}/{change.name}", dict(change.body))
        case "alert":
            base = f"/api/v2/{ORG}/alerts"
            _send(client, change, "POST" if made else "PUT",
                  base if made else f"{base}/{change.ref}", dict(change.body))
        case _:  # dashboard
            base = f"/api/{ORG}/dashboards"
            _send(client, change, "POST" if made else "PUT",
                  base if made else f"{base}/{change.ref}", dict(change.body))


def run(client: OOClient, changes: list[Change], *,
        save_passcode: Callable[[str], None] | None = None) -> list[str]:
    """Makes each change and prints `<kind> <name> <created|updated|same>`."""
    lines = []
    for change in changes:
        if change.action != "same":
            _apply(client, change, save_passcode)
        line = f"{change.kind} {change.name} {change.action}"
        print(line, flush=True)
        lines.append(line)
    return lines


# --- the command


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


class HttpClient:
    """OpenObserve's HTTP API, as root unless a call names its own login."""

    def __init__(self, url: str, root: tuple[str, str]) -> None:
        self.url = url.rstrip("/")
        self.root = root
        self.open = urllib.request.build_opener(_NoRedirect).open

    def call(self, method: str, path: str, body: object = None, *,
             auth: tuple[str, str] | None = None) -> tuple[int, Any]:
        user, password = auth or self.root
        token = base64.b64encode(f"{user}:{password}".encode()).decode()
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(
            self.url + path, data=data, method=method,
            headers={"Authorization": f"Basic {token}", "Content-Type": "application/json"})
        try:
            with self.open(request, timeout=HTTP_TIMEOUT) as answer:
                status, raw = answer.status, answer.read(5_000_000)
        except urllib.error.HTTPError as error:
            status, raw = error.code, b""
        except (urllib.error.URLError, OSError) as error:  # refused, no route, timed out
            raise Unreachable from error
        try:
            return status, json.loads(raw) if raw else None
        except ValueError:
            return status, None


def _refuse(text: str) -> int:
    print(f"apply: {text}", file=sys.stderr)
    return 2


def main(argv: list[str] | None = None, *,
         client: Callable[[str, tuple[str, str]], OOClient] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Sets OpenObserve up for the app.")
    parser.add_argument("--env", required=True, type=Path, help="observe.env")
    parser.add_argument("--alerts", required=True, type=Path, help="alerts.yaml")
    parser.add_argument("--service", required=True, help="the app's service name")
    parser.add_argument("--stream", required=True, help="the app's stream (OBSERVE_STREAM)")
    parser.add_argument("--url", default="http://127.0.0.1:5080")
    parser.add_argument("--service-yaml", type=Path, default=SERVICE_YAML)
    args = parser.parse_args(argv)
    if not PLAIN_SERVICE.fullmatch(args.service) or not PLAIN_STREAM.fullmatch(args.stream):
        return _refuse("--service must be plain (a-z, 0-9, - and _) and --stream plain "
                       "(letters, digits and _)")
    if not PLAIN_URL.fullmatch(args.url):
        return _refuse("--url must be a plain http:// or https:// address with no login in it")
    if args.url.startswith("http://") and not THIS_HOST_URL.fullmatch(args.url):
        return _refuse("--url: plain http only to 127.0.0.1, localhost or [::1]; "
                       "another host needs https://")
    p95 = request_p95_seconds(args.service_yaml)
    if p95 is None:
        return _refuse("service.yaml has no targets: request_p95_seconds")
    env = read_env(args.env)
    need = ("ZO_ROOT_USER_EMAIL", "ZO_ROOT_USER_PASSWORD", "OBSERVE_INGEST_USER",
            "OBSERVE_ALERT_TOKEN")
    missing = [name for name in need if not env.get(name)]
    if missing:
        return _refuse(f"observe.env has no value for {', '.join(missing)}")
    if not meets_password_rule(env["ZO_ROOT_USER_PASSWORD"]):
        return _refuse("ZO_ROOT_USER_PASSWORD breaks OpenObserve's rule: 8 to 128 characters "
                       "with a lowercase letter, an uppercase letter, a digit and `-` or `_`; "
                       "only letters, digits, `-` and `_`")
    if env["OBSERVE_INGEST_USER"].lower() == env["ZO_ROOT_USER_EMAIL"].lower():
        return _refuse("OBSERVE_INGEST_USER must not be the root user; name a new one")
    oo = (client or HttpClient)(args.url, (env["ZO_ROOT_USER_EMAIL"],
                                           env["ZO_ROOT_USER_PASSWORD"]))
    want = wanted(args.alerts, env, FACTS, service=args.service, stream=args.stream,
                  request_p95_seconds=p95)

    had_passcode = bool(env.get("OBSERVE_INGEST_PASSWORD"))

    def save(passcode: str) -> None:
        save_env_value(args.env, "OBSERVE_INGEST_PASSWORD", passcode)
        if had_passcode:  # the user was gone (OpenObserve rebuilt): the old one cannot work
            print("apply: the ingest user was missing, so apply.py made it and replaced the "
                  "old passcode in observe.env", file=sys.stderr)
        print("apply: the ingest passcode is now OBSERVE_INGEST_PASSWORD in observe.env; "
              "copy it to the app's settings", file=sys.stderr)

    try:
        run(oo, changes(read_current(oo, want), want), save_passcode=save)
    except ApplyError as error:
        print(f"apply: {error}", file=sys.stderr)
        return 1
    except Unreachable:
        print(f"apply: OpenObserve not reachable at {args.url}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
