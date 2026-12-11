#!/usr/bin/env python3
"""watch_read: the `read` job of the watch. It holds read rights only.

    python3 -m deploy.watch.watch_read --out findings.json [--probe] [--disk-drill]

It runs the checks and writes `findings.json` for the `publish` job; it never writes to
GitHub. The checks (deploy/watch/README.md has the table): the app's unhandled errors (from
`/api/ops/feedback`, labelled `from-production`, each new or grown one read by the
error-reading agent, deploy/watch/triage.py); production ready
(`/api/health/ready`, 3 tries over 2 minutes); `main` live (main's head whose gate passed more
than 30 minutes ago is not production's release); the last backup and the last off-host copy
not older than 26 hours; the log tool's alerts; its heartbeat not older than 45 minutes; the
free disk. A check that cannot see is "not-run": it opens nothing and never says "fine again".
With `deployer: "off"` in deploy/service.yaml the deploy and backup checks are not-run; with
`observe: "off"` the alert, heartbeat and disk checks are; with `offsite: "off"` the off-host
copy check is.

Environment: GITHUB_TOKEN (contents: read, actions: read), GITHUB_REPOSITORY, FEEDBACK_URL (the
app's address, the frontend's, since the watch reads /api/... paths; also the health address
unless APP_URL is set; only a run by hand sets it, and it must be the frontend's too) and
FEEDBACK_TOKEN (the app's read token); APP_MODEL_URL, APP_MODEL_NAME and APP_MODEL_KEY (the
`fast` role's model; the agent is not run while the address or the name is empty). Standard
library only; Python 3.12.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zipfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, Protocol, cast

from . import findings, github, publish
from .findings import AlertSeen, Finding, Findings, Guess
from .triage import ErrorGroup, ModelConfig, url_problem

ROOT = Path(__file__).resolve().parents[2]
SERVICE_YAML = ROOT / "deploy" / "service.yaml"
ALERTS_YAML = ROOT / "deploy" / "observe" / "alerts.yaml"
HEALTH_PATH = "/api/health/ready"
FEEDBACK_PATH = "/api/ops/feedback"
HEALTH_TRIES = 3
HEALTH_SPACING = 60.0           # 3 tries over 2 minutes
NOT_LIVE_AFTER = timedelta(minutes=30)
GATE_RUNS = "/repos/{repo}/actions/workflows/factory-check.yml/runs"
HTTP_TIMEOUT = 20
GB = 1_000_000_000
DISK_DRILL_GB = 1_000_000       # --disk-drill: no disk has this much free, so disk:low fires
MISSING = object()
RUN_LIMIT = 3                   # the agent: at most 3 groups a run
DAY_LIMIT = 20                  # and 20 a UTC day
AGENT_SECONDS = 30
COMMITS = 10
TRIAGE = Path(__file__).resolve().parent / "triage.py"
MODULES = ROOT / "backend" / "src" / "app" / "modules"
PAGE = 100
ARTIFACTS = "/repos/{repo}/actions/artifacts?name=findings&per_page=" + str(PAGE)
WATCH_RUNS = "/repos/{repo}/actions/workflows/watch.yml/runs?branch=main&event={event}&per_page=" \
    + str(PAGE)
WATCH_EVENTS = ("schedule", "workflow_dispatch")
ZIP_LIMIT = 1_000_000

# The agent as a child process: (the group on standard input, its environment) -> its output.
Child = Callable[[bytes, Mapping[str, str]], bytes | None]

# One GET: the status (0 when nothing answered) and the body.
Http = Callable[[str, Mapping[str, str]], tuple[int, bytes]]


class GitHubRead(Protocol):
    """The only GitHub calls the read job makes: GETs."""
    repo: str

    def get(self, path: str) -> Any: ...

    def download(self, url: str) -> bytes: ...


@dataclass(frozen=True)
class Service:
    """What the watch reads of deploy/service.yaml."""
    deployer: bool = False
    observe: bool = True
    offsite: bool = False
    backup_max_age_hours: int = 26
    offsite_max_age_hours: int = 26
    observe_heartbeat_max_minutes: int = 45
    disk_free_min_gb: int = 5


@dataclass(frozen=True)
class AlertDef:
    """One of the log tool's alerts: the issue it opens (None: none) and how often it runs."""
    issue_key: str | None
    period_minutes: int


# deploy/observe/alerts.yaml's alerts, used while that file is not there. `unknown-alert` is the
# backend's name for any other call; it is always added.
DEFAULT_ALERTS: dict[str, AlertDef] = {
    "heartbeat": AlertDef(None, 15),
    "no-data": AlertDef("observe:no-data", 30),
    "slow-request": AlertDef("observe:slow-request", 30),
    "model-errors": AlertDef("observe:model-errors", 15),
}
UNKNOWN_ALERT = ("unknown-alert", AlertDef("observe:unknown-alert", 15))


@dataclass(frozen=True)
class ReadConfig:
    feedback_url: str
    feedback_token: str
    app_url: str
    repo: str
    service: Service
    alert_map: dict[str, AlertDef]
    model: ModelConfig | None = None


def read_service(text: str) -> Service:
    """The switches and targets of deploy/service.yaml, read with a fixed pattern (no YAML
    library). A key that is not there keeps its default."""
    def switch(name: str, default: bool) -> bool:
        found = re.search(rf'^{name}:\s*"(on|off)"', text, re.M)
        return default if found is None else found.group(1) == "on"

    def target(name: str, default: int) -> int:
        found = re.search(rf"^\s+{name}:\s*(\d+)\s*(#.*)?$", text, re.M)
        return default if found is None else int(found.group(1))

    base = Service()
    return Service(
        deployer=switch("deployer", base.deployer), observe=switch("observe", base.observe),
        offsite=switch("offsite", base.offsite),
        backup_max_age_hours=target("backup_max_age_hours", base.backup_max_age_hours),
        offsite_max_age_hours=target("offsite_max_age_hours", base.offsite_max_age_hours),
        observe_heartbeat_max_minutes=target("observe_heartbeat_max_minutes",
                                             base.observe_heartbeat_max_minutes),
        disk_free_min_gb=target("disk_free_min_gb", base.disk_free_min_gb))


def read_alerts(text: str) -> dict[str, AlertDef]:
    """The alerts of deploy/observe/alerts.yaml: a list of `- name:` blocks, one value per line.
    A disabled alert is left out; `unknown-alert` is added."""
    found: dict[str, AlertDef] = {}
    for number, block in enumerate(re.split(r"^- ", text, flags=re.M)[1:], start=1):
        values = dict(re.findall(r"^\s*(\w+):\s*(.*?)\s*$", "  " + block, re.M))
        name = values.get("name", "").strip('"')
        period = values.get("period_minutes", "")
        who = f"alert {name[:60]!r}" if name else f"entry {number}"

        def skip(why: str, who: str = who) -> None:
            print(f"read: alerts.yaml: {who} is dropped, {why}", file=sys.stderr)

        if not findings.ALERT_NAME.fullmatch(name):
            skip("its name is not 1 to 60 of a-z, 0-9 and -")
            continue
        if not period.isdigit():
            skip("period_minutes is not a whole number")
            continue
        if values.get("enabled", "true") != "true":
            continue
        key = values.get("issue_key", "null")
        issue_key = None if key == "null" else key.strip('"')
        if issue_key is not None and not (findings.KEY.fullmatch(issue_key)
                                          and issue_key.startswith("observe:")):
            skip("issue_key is not null or a key that starts with observe:")
            continue
        found[name] = AlertDef(issue_key, int(period))
    return {**found, UNKNOWN_ALERT[0]: UNKNOWN_ALERT[1]}


def alert_map(path: Path = ALERTS_YAML) -> dict[str, AlertDef]:
    if path.is_file():
        return read_alerts(path.read_text("utf-8"))
    return {**DEFAULT_ALERTS, UNKNOWN_ALERT[0]: UNKNOWN_ALERT[1]}


def http_get(url: str, headers: Mapping[str, str]) -> tuple[int, bytes]:
    request = urllib.request.Request(url, headers=dict(headers), method="GET")
    try:
        with github.OPEN(request, timeout=HTTP_TIMEOUT) as answer:
            return answer.status, answer.read(2_000_000)
    except urllib.error.HTTPError as error:
        return error.code, b""
    except (urllib.error.URLError, OSError, ValueError):
        return 0, b""


class GitHubReader:
    """The job's token, used for GET only. The token never leaves this object."""

    def __init__(self, token: str, repo: str, base: str = github.API) -> None:
        self.repo = repo
        self._api = github.GitHubApi(token, repo, base)

    def get(self, path: str) -> Any:
        status, answer = self._api.call("GET", path)
        if status != 200:
            raise RuntimeError(f"GitHub answered {status} to GET {path.split('?')[0]}")
        return answer

    def download(self, url: str) -> bytes:
        """An artifact's zip (GET only; the token is not sent on the redirect)."""
        return self._api.download(url, ZIP_LIMIT)


def stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _when(text: object, now: datetime) -> datetime | None:
    """A time from the app or GitHub; unreadable, not a string or in the future: None."""
    if not isinstance(text, str):
        return None
    try:
        moment = github.when(text)
    except ValueError:
        return None
    return moment if moment is not None and moment <= now + timedelta(minutes=5) else None


def _check(key: str, kind: findings.Kind, state: findings.State, title: str,
           fields: list[tuple[str, str | int]] | None = None) -> Finding:
    return Finding(key=key, kind=kind, label=findings.LABEL_OF[kind], state=state,
                   title=title, fields=fields or [])


def read_health(http: Http, app_url: str, tries: int = HEALTH_TRIES,
                spacing: float = HEALTH_SPACING) -> tuple[Finding, str | None]:
    """`health:production` and the release production names (None when unknown)."""
    title = "Production does not answer its readiness check"
    if not app_url:
        return _check("health:production", "health", "not-run", title), None
    release: str | None = None
    last = 0
    for n in range(tries):
        if n:
            time.sleep(spacing)
        last, raw = http(app_url.rstrip("/") + HEALTH_PATH, {})
        try:
            answer = json.loads(raw) if raw else {}
        except ValueError:
            answer = {}
        if isinstance(answer, dict) and isinstance(answer.get("release"), str) \
                and findings.RELEASE.fullmatch(answer["release"]):
            release = answer["release"]
        if last == 200 and isinstance(answer, dict) and answer.get("status") == "ok":
            return _check("health:production", "health", "fine", title,
                          [("answered on try", n + 1)]), release
    return _check("health:production", "health", "firing", title,
                  [("tries", tries), ("last answer", last or "none")]), release


def check_health(http: Http, app_url: str, tries: int = HEALTH_TRIES,
                 spacing: float = HEALTH_SPACING) -> Finding:
    return read_health(http, app_url, tries, spacing)[0]


def check_not_live(gh: GitHubRead, release: str | None, now: Callable[[], datetime]) -> Finding:
    """`deploy:not-live`: main's head, whose gate passed more than 30 minutes ago, is not the
    release production names. Release unknown, gate not passed, gate passed 30 minutes ago or
    less (not judged yet), or GitHub not read: not-run."""
    title = "Production is not on main's head"
    if not release:
        return _check("deploy:not-live", "deploy", "not-run", title)
    try:
        head = str(gh.get(f"/repos/{gh.repo}/commits/main")["sha"])
        if head[:12] == release:
            return _check("deploy:not-live", "deploy", "fine", title, [("release", release)])
        runs = gh.get(GATE_RUNS.format(repo=gh.repo)
                      + f"?branch=main&event=push&head_sha={head}").get("workflow_runs", [])
    except (RuntimeError, KeyError, TypeError, AttributeError, ValueError):
        return _check("deploy:not-live", "deploy", "not-run", title)
    passed = [moment for run in runs if run.get("conclusion") == "success"
              for moment in [_when(run.get("updated_at"), now())] if moment is not None]
    if not passed:
        return _check("deploy:not-live", "deploy", "not-run", title)
    fields: list[tuple[str, str | int]] = [("main's head", head[:12]), ("release seen", release),
                                           ("gate passed (UTC)", stamp(min(passed)))]
    if now() - min(passed) <= NOT_LIVE_AFTER:
        # Not judged yet: "fine" here would say "fine again" on an open issue each time a new
        # commit lands while a deploy is stuck.
        return _check("deploy:not-live", "deploy", "not-run", title, fields)
    return _check("deploy:not-live", "deploy", "firing", title, fields)


def _age_check(key: str, title: str, field: str, at: str | None, now: Callable[[], datetime],
               hours: int) -> Finding:
    """Firing when `at` is older than `hours`, or there is none (null); an unreadable or
    future time is not-run."""
    kind = cast(findings.Kind, key.split(":", 1)[0])
    if at is None:
        return _check(key, kind, "firing", title, [(field, "none")])
    moment = _when(at, now())
    if moment is None:
        return _check(key, kind, "not-run", title)
    state = "firing" if now() - moment > timedelta(hours=hours) else "fine"
    return _check(key, kind, state, title, [(field, stamp(moment))])


def check_backup(last_backup_at: str | None, now: Callable[[], datetime],
                 hours: int = 26) -> Finding:
    """`backup:old`: the last backup is older than 26 hours, or there is none."""
    return _age_check("backup:old", f"The last backup is older than {hours} hours",
                      "last backup (UTC)", last_backup_at, now, hours)


def check_offsite(last_offsite_at: str | None, now: Callable[[], datetime], offsite: bool,
                  hours: int = 26) -> Finding:
    """`backup:offsite-old`: the newest off-host copy is older than 26 hours, or there is none.
    With `offsite: "off"` in deploy/service.yaml: not-run."""
    title = f"The last off-host backup copy is older than {hours} hours"
    if not offsite:
        return _check("backup:offsite-old", "backup", "not-run", title)
    return _age_check("backup:offsite-old", title, "last off-host copy (UTC)", last_offsite_at,
                      now, hours)


def check_heartbeat(at: str | None, now: Callable[[], datetime],
                    max_minutes: int = 45) -> Finding:
    """`observe:down`: the log tool's last heartbeat is older than 45 minutes, or there was
    none. An unreadable or future time is not-run."""
    title = f"The log tool sent no heartbeat for {max_minutes} minutes"
    if at is None:
        return _check("observe:down", "observe", "firing", title, [("last heartbeat", "none")])
    moment = _when(at, now())
    if moment is None:
        return _check("observe:down", "observe", "not-run", title)
    state = "firing" if now() - moment > timedelta(minutes=max_minutes) else "fine"
    return _check("observe:down", "observe", state, title,
                  [("last heartbeat (UTC)", stamp(moment))])


def check_disk(free: int | None, min_gb: int) -> Finding:
    """`disk:low`: less than `min_gb` GB free on the database's disk. Unknown: not-run."""
    title = f"Less than {min_gb} GB free on the database's disk"
    if free is None:
        return _check("disk:low", "disk", "not-run", title)
    state = "firing" if free < min_gb * GB else "fine"
    return _check("disk:low", "disk", state, title,
                  [("free GB", free // GB), ("limit GB", min_gb)])


def _alert_title(name: str) -> str:
    return f"The log tool's alert {name} fired"


def check_alerts(alerts: list[AlertSeen] | None, alerts_wanted: Mapping[str, AlertDef],
                 now: Callable[[], datetime]) -> list[Finding]:
    """One finding per alert that opens an issue. Firing while its last call is within two of
    its periods; fine after that, or when it never fired; not-run when the alerts are unknown
    or its last time is unreadable or in the future. The body holds the name, the times and
    the count only."""
    rows = {row.name: row for row in alerts or []}
    found: list[Finding] = []
    for name, wanted in alerts_wanted.items():
        if wanted.issue_key is None:
            continue
        title = _alert_title(name)
        if alerts is None:
            found.append(_check(wanted.issue_key, "alert", "not-run", title))
            continue
        row = rows.get(name)
        if row is None:
            found.append(_check(wanted.issue_key, "alert", "fine", title, [("alert", name)]))
            continue
        last = _when(row.last_at, now())
        if last is None:
            found.append(_check(wanted.issue_key, "alert", "not-run", title))
            continue
        quiet = now() - last > timedelta(minutes=2 * wanted.period_minutes)
        found.append(_check(wanted.issue_key, "alert", "fine" if quiet else "firing", title, [
            ("alert", name), ("count", row.count), ("first fired (UTC)", row.first_at),
            ("last fired (UTC)", stamp(last))]))
    return found


def _title_part(value: object) -> str:
    """A value for a title: one line, letters, digits and route characters only."""
    return re.sub(r"[^\w ./{}:-]", "_", re.sub(r"\s+", " ", str(value))).strip()


def safe_key(key: str) -> str:
    """A key the publisher accepts. A key already in the closed set is unchanged (so issues
    made before keep their key). Otherwise the characters outside the set become `_`, and a
    short hash of the original keeps two different keys apart."""
    if findings.KEY.fullmatch(key):
        return key
    prefix, _, rest = key.partition(":")
    safe = "".join(c if re.fullmatch(findings.KEY_CHARS, c) else "_" for c in rest)
    digest = hashlib.sha256(key.encode("utf-8", "surrogatepass")).hexdigest()[:8]
    return f"{prefix}:{safe[:180] or '_'}~{digest}"


def check_errors(feedback: Mapping[str, Any]) -> list[Finding]:
    """One finding per unhandled error the app counted (`Feedback.errors`), labelled
    `from-production`, always firing (seen in this read). The key is the app's own,
    `error:<ErrorType>:<METHOD> <route template>`: it holds no message and no path values."""
    found: list[Finding] = []
    rows = feedback.get("errors") or []
    if not isinstance(rows, list):
        raise TypeError("errors is not a list")
    for row in rows:
        try:
            item = _error_item(row)
        except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
            print("read: an error row was skipped (a value was not what the app writes)",
                  file=sys.stderr)
            continue
        if item is not None:
            found.append(item)
    return found


def _error_item(row: Any) -> Finding | None:
    """One finding for one error row; None for a key that is not an error key. Raises on a value
    that is not what the app writes: the caller skips only that row."""
    key = str(row["key"])
    if not key.startswith("error:"):
        return None
    kind, _, place = key.removeprefix("error:").partition(":")
    count = int(row["count"])
    if count < 0:
        raise ValueError("count is negative")
    return Finding(
        key=safe_key(key), kind="error", label="from-production", state="firing",
        title=f"Error: {_title_part(kind)} in {_title_part(place)}"[:200],
        fields=[("type", kind[:400]), ("place", place[:400]), ("count", count),
                ("first seen (UTC)", str(row["first_at"])[:400]),
                (publish.SEEN_FIELD, str(row["last_at"])[:400]),
                ("release", str(row["release"])[:400])])


def module_names() -> list[str]:
    """The backend's module names: the closed list of the agent's `area`."""
    if not MODULES.is_dir():
        return []
    return sorted(p.name for p in MODULES.iterdir()
                  if p.is_dir() and not p.name.startswith(("_", ".")))


def recent_commits(gh: GitHubRead) -> list[tuple[str, str]]:
    """The last 10 commits on main: sha7 and the first line (at most 100 characters)."""
    try:
        answer = gh.get(f"/repos/{gh.repo}/commits?sha=main&per_page={COMMITS}")
        return [(str(c["sha"])[:7], str(c["commit"]["message"]).split("\n", 1)[0][:100])
                for c in answer[:COMMITS]]
    except (RuntimeError, KeyError, TypeError, AttributeError, ValueError, IndexError):
        return []


def error_groups(items: list[Finding]) -> list[ErrorGroup]:
    """The error findings as the agent may read them: type, place, count, last time."""
    groups: list[ErrorGroup] = []
    for item in items:
        if item.kind != "error" or item.state != "firing":
            continue
        fields = dict(item.fields)
        count = fields.get("count")
        groups.append(ErrorGroup(key=item.key, kind=str(fields.get("type", "")),
                                 place=str(fields.get("place", "")),
                                 count=count if isinstance(count, int) else 0,
                                 last_at=str(fields.get(publish.SEEN_FIELD, ""))))
    return groups


def _own_runs(gh: GitHubRead) -> set[int]:
    """The ids of the watch's own runs: this repository's `watch.yml`, on main, started by the
    schedule or by hand. Each run is checked again here, not trusted to the query. Raises when
    GitHub cannot be read, or when one event's page is full (100 runs): the page may hide some,
    so the caller counts the day as used, as `calls_today` does for artifacts."""
    ids: set[int] = set()
    for event in WATCH_EVENTS:
        page = gh.get(WATCH_RUNS.format(repo=gh.repo, event=event)).get("workflow_runs", [])
        if len(page) >= PAGE:
            raise RuntimeError(f"a full page of {PAGE} {event} runs: some may be missing")
        for run in page:
            if (run.get("event") == event and run.get("head_branch") == "main"
                    and (run.get("repository") or {}).get("full_name") == gh.repo
                    and (run.get("head_repository") or {}).get("full_name") == gh.repo
                    and isinstance(run.get("id"), int)):
                ids.add(run["id"])
    return ids


def _runs_findings(gh: GitHubRead) -> tuple[list[tuple[str, dict[str, Any]]], list[str]]:
    """The `findings` artifacts of earlier runs of this watch on main, not expired, sorted here
    newest first (GitHub's order is not relied on); and the created times of the whole page,
    which `calls_today` uses to tell whether the page can hold all of today. An artifact counts
    only if its run is one of the watch's own (`_own_runs`) and is not from a fork: a fork's
    run in a public project could plant one."""
    answer = gh.get(ARTIFACTS.format(repo=gh.repo))
    page = list(answer.get("artifacts", []))
    wanted = [a for a in page
              if a.get("name") == "findings" and not a.get("expired")
              and (a.get("workflow_run") or {}).get("head_branch") == "main"
              and (a.get("workflow_run") or {}).get("repository_id")
              == (a.get("workflow_run") or {}).get("head_repository_id")]
    own = _own_runs(gh) if wanted else set()
    found = [(str(a.get("created_at") or ""), a) for a in wanted
             if a["workflow_run"].get("id") in own]
    return (sorted(found, key=lambda pair: pair[0], reverse=True),
            [str(a.get("created_at") or "") for a in page])


def _artifact_findings(gh: GitHubRead, artifact: Mapping[str, Any]) -> Findings:
    with zipfile.ZipFile(io.BytesIO(gh.download(str(artifact["archive_download_url"])))) as z:
        info = z.getinfo("findings.json")
        if info.file_size > findings.LIMIT_BYTES:
            raise findings.FindingsError("findings refused: too big")
        return findings.load(z.read(info))


READ_ERRORS = (RuntimeError, OSError, ValueError, KeyError, TypeError, AttributeError,
               zipfile.BadZipFile)


def calls_today(gh: GitHubRead, today: date) -> int:
    """The agent's calls today: `triage_calls` summed over today's earlier runs. A run that
    cannot be read counts as the day's whole limit: no call is made on a guess. One page of
    100 is read. A full page that is all from today, or has nothing from today, may miss some
    of today's runs on other pages: that also counts as the whole limit."""
    total = 0
    try:
        runs, created = _runs_findings(gh)
    except READ_ERRORS:
        return DAY_LIMIT
    day = today.isoformat()
    from_today = sum(c.startswith(day) for c in created)
    if len(created) >= PAGE and from_today in (0, len(created)):
        return DAY_LIMIT
    for when, artifact in runs:
        if not when.startswith(day):
            continue
        try:
            total += _artifact_findings(gh, artifact).triage_calls
        except READ_ERRORS:
            return DAY_LIMIT
    return total


def previous_counts(gh: GitHubRead) -> dict[str, int]:
    """Each error's count, in the newest earlier run that can be read, at which the agent had
    read it (`agent` is `now` or `before`); {} when none. A group the agent was not given for
    want of room stays out, so it is new again."""
    try:
        runs, _ = _runs_findings(gh)
    except READ_ERRORS:
        return {}
    for _, artifact in runs:
        try:
            before = _artifact_findings(gh, artifact)
        except READ_ERRORS:
            continue
        read = {i.key for i in before.items if i.kind == "error" and i.agent != "no"}
        return {g.key: g.count for g in error_groups(before.items) if g.key in read}
    return {}


def new_or_grown(groups: list[ErrorGroup], before: Mapping[str, int]) -> list[ErrorGroup]:
    """The groups that are new or have grown since the last run, the newest first."""
    picked = [g for g in groups if g.key not in before or g.count > before[g.key]]
    return sorted(picked, key=lambda g: g.last_at, reverse=True)


def _child(payload: bytes, env: Mapping[str, str]) -> bytes | None:
    done = subprocess.run([sys.executable, str(TRIAGE)], input=payload, env=dict(env),
                          capture_output=True, timeout=AGENT_SECONDS, check=False)
    return done.stdout if done.returncode == 0 else None


def run_triage(groups: list[ErrorGroup], model: ModelConfig, modules: list[str],
               commits: list[tuple[str, str]], calls_today: int,
               child: Child | None = None) -> tuple[dict[str, Guess | None], int]:
    """At most 3 groups a run, and no more than 20 a UTC day with `calls_today`. Each call
    is a child process whose environment is exactly PATH, HOME and the three APP_MODEL_*.
    An answer that fails `publish.check_guess`, or none, is None; the next group still runs."""
    run = child or _child
    env = {"PATH": os.environ.get("PATH", os.defpath), "HOME": os.environ.get("HOME", "/"),
           "APP_MODEL_URL": model.url, "APP_MODEL_NAME": model.name,
           "APP_MODEL_KEY": model.key}
    shas = [sha for sha, _ in commits]
    allowed = max(0, min(RUN_LIMIT, DAY_LIMIT - calls_today))
    guesses: dict[str, Guess | None] = {}
    for group in groups[:allowed]:
        payload = json.dumps({"group": vars(group), "modules": modules,
                              "commits": [list(c) for c in commits]}).encode()
        try:
            out = run(payload, env)
            raw: object = json.loads(out) if out and len(out) <= 4096 else None
        except (subprocess.TimeoutExpired, OSError, ValueError):
            raw = None
        guesses[group.key] = publish.check_guess(raw, group.key, modules, shas)
    return guesses, len(guesses)


def _agent(cfg: ReadConfig, items: list[Finding], gh: GitHubRead, now: Callable[[], datetime],
           modules: list[str], child: Child | None) -> tuple[list[Finding], int]:
    if cfg.model is None:
        print("read: the agent is not run (APP_MODEL_URL or APP_MODEL_NAME is not set)")
        return items, 0
    problem = url_problem(cfg.model.url)
    if problem:
        # The key is never sent. The reason holds no secret, not even the address.
        print(f"read: the agent is not run ({problem})")
        return [*items, _check("observe:agent", "observe", "not-run",
                               "The error-reading agent is not run", [("reason", problem)])], 0
    before = previous_counts(gh)
    all_groups = error_groups(items)
    groups = new_or_grown(all_groups, before)
    used = calls_today(gh, now().astimezone(UTC).date()) if groups else 0
    guesses: dict[str, Guess | None] = {}
    calls = 0
    if groups:
        guesses, calls = run_triage(groups, cfg.model, modules, recent_commits(gh), used, child)
        print(f"read: the agent read {calls} error group(s); {used + calls} today")
    counts = {g.key: g.count for g in all_groups}
    out: list[Finding] = []
    for item in items:
        if item.kind != "error":
            out.append(item)
        elif item.key in guesses:
            out.append(replace(item, guess=guesses[item.key], agent="now"))
        elif item.key in before and counts.get(item.key, 0) <= before[item.key]:
            out.append(replace(item, agent="before"))
        else:
            out.append(item)
    return out, calls


def fit(f: Findings) -> Findings:
    """The findings within 256 KB, so the checks are always reported: the oldest errors are
    left out first."""
    if len(findings.dump(f)) <= findings.LIMIT_BYTES:
        return f
    checks = [i for i in f.items if i.kind != "error"]
    errors = sorted((i for i in f.items if i.kind == "error"),
                    key=lambda i: str(dict(i.fields).get(publish.SEEN_FIELD, "")))
    dropped = 0
    while errors and len(findings.dump(replace(f, items=checks + errors))) > findings.LIMIT_BYTES:
        errors.pop(0)
        dropped += 1
    print(f"read: findings over 256 KB: the {dropped} oldest errors are left out",
          file=sys.stderr)
    return replace(f, items=checks + errors)


def _feedback(cfg: ReadConfig, http: Http) -> dict[str, Any] | None:
    if not cfg.feedback_url or not cfg.feedback_token:
        return None
    status, raw = http(cfg.feedback_url.rstrip("/") + FEEDBACK_PATH,
                       {"Authorization": f"Bearer {cfg.feedback_token}"})
    try:
        answer = json.loads(raw) if status == 200 else None
    except ValueError:
        return None
    return answer if isinstance(answer, dict) else None


def _time_field(answer: Mapping[str, Any] | None, name: str) -> object:
    """A time field of the feedback: a string, None (null), or MISSING (not read, not there,
    or not a string or null)."""
    if answer is None:
        return MISSING
    value = answer.get(name, MISSING)
    return value if value is None or isinstance(value, str) else MISSING


def _alerts_of(answer: Mapping[str, Any] | None) -> list[AlertSeen] | None:
    """The alert rows the feedback gives; None when unknown. A row that is not an alert row
    makes the whole list unknown."""
    if answer is None or not isinstance(answer.get("alerts"), list):
        return None
    rows: list[AlertSeen] = []
    for row in answer["alerts"]:
        try:
            seen = AlertSeen(str(row["name"]), int(row["count"]), str(row["first_at"]),
                             str(row["last_at"]))
        except (KeyError, TypeError, ValueError):
            return None
        if (not findings.ALERT_NAME.fullmatch(seen.name) or seen.count < 0
                or not findings.TIME.fullmatch(seen.first_at)
                or not findings.TIME.fullmatch(seen.last_at)):
            return None
        rows.append(seen)
    return rows


def read_all(cfg: ReadConfig, http: Http, gh: GitHubRead, now: Callable[[], datetime],
             spacing: float = HEALTH_SPACING, modules: list[str] | None = None,
             child: Child | None = None) -> Findings:
    service = cfg.service
    health, release = read_health(http, cfg.app_url, spacing=spacing)
    answer = _feedback(cfg, http)
    items = [health]
    backup = _time_field(answer, "last_backup_at")
    offsite = _time_field(answer, "last_offsite_at")
    if service.deployer:
        items.append(check_not_live(gh, release, now))
        items.append(check_backup(cast(str | None, backup), now, service.backup_max_age_hours)
                     if backup is not MISSING else
                     _check("backup:old", "backup", "not-run",
                            f"The last backup is older than {service.backup_max_age_hours} "
                            "hours"))
        items.append(check_offsite(cast(str | None, offsite), now, service.offsite,
                                   service.offsite_max_age_hours)
                     if offsite is not MISSING else
                     check_offsite(None, now, False, service.offsite_max_age_hours))
    else:
        items.append(_check("deploy:not-live", "deploy", "not-run",
                            "Production is not on main's head"))
        items.append(_check("backup:old", "backup", "not-run",
                            f"The last backup is older than {service.backup_max_age_hours} "
                            "hours"))
        items.append(check_offsite(None, now, False, service.offsite_max_age_hours))
    heartbeat = _time_field(answer, "observe_heartbeat_at")
    alerts = _alerts_of(answer)
    disk: object = answer.get("disk_free_bytes", MISSING) if answer is not None else MISSING
    free = disk if isinstance(disk, int) and not isinstance(disk, bool) else None
    if service.observe:
        items.append(check_heartbeat(cast(str | None, heartbeat), now,
                                     service.observe_heartbeat_max_minutes)
                     if heartbeat is not MISSING else
                     _check("observe:down", "observe", "not-run",
                            "The log tool sent no heartbeat for "
                            f"{service.observe_heartbeat_max_minutes} minutes"))
        items.append(check_disk(free, service.disk_free_min_gb))
        items += check_alerts(alerts, cfg.alert_map, now)
    else:
        items.append(_check("observe:down", "observe", "not-run",
                            "The log tool sent no heartbeat for "
                            f"{service.observe_heartbeat_max_minutes} minutes"))
        items.append(_check("disk:low", "disk", "not-run",
                            f"Less than {service.disk_free_min_gb} GB free on the database's "
                            "disk"))
        items += check_alerts(None, cfg.alert_map, now)
    if answer is not None:
        try:
            items += check_errors(answer)
        except (KeyError, TypeError, ValueError, AttributeError):
            print("read: the feedback's errors could not be read", file=sys.stderr)
    seen: set[str] = set()
    items = [i for i in items if not (i.key in seen or seen.add(i.key))]
    items, calls = _agent(cfg, items, gh, now, module_names() if modules is None else modules,
                          child)
    return fit(Findings(version=1, run_at=stamp(now()), release=release, triage_calls=calls,
                    items=items,
                    disk_free_bytes=free,
                    observe_heartbeat_at=heartbeat if isinstance(heartbeat, str) else None,
                    last_offsite_at=offsite if isinstance(offsite, str) else None,
                    alerts=alerts or []))


def main(argv: list[str] | None = None, environ: Mapping[str, str] | None = None,
         http: Http = http_get, github_api: Callable[[Mapping[str, str]], Any] | None = None,
         now: Callable[[], datetime] = lambda: datetime.now(UTC),
         service_yaml: Path = SERVICE_YAML, alerts_yaml: Path = ALERTS_YAML) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", required=True, help="where findings.json is written")
    parser.add_argument("--probe", action="store_true", help="check what the tokens cannot do")
    parser.add_argument("--disk-drill", action="store_true",
                        help="the disk check's drill: disk:low fires for this run only")
    args = parser.parse_args(argv)
    env = os.environ if environ is None else environ
    repo = env.get("GITHUB_REPOSITORY", "")
    url, token = env.get("FEEDBACK_URL", ""), env.get("FEEDBACK_TOKEN", "")
    base = env.get("GITHUB_API_URL") or github.API
    if args.probe:
        api = (github_api or (lambda e: github.GitHubApi(e.get("GITHUB_TOKEN", ""), repo,
                                                         base)))(env)
        rows, ok = github.probe_read(api, repo, url, token, github.app_status, env)
        github.print_probe(rows, ok)
        empty = Findings(1, stamp(now()), None, 0, [], None, None, None, [])
        Path(args.out).write_bytes(findings.dump(empty))
        return 0 if ok else 1
    try:
        service = read_service(service_yaml.read_text("utf-8"))
    except OSError:
        print(f"read: {service_yaml.name} could not be read; the defaults are used")
        service = Service()
    if args.disk_drill:
        service = Service(**{**vars(service), "disk_free_min_gb": DISK_DRILL_GB})
        print("read: the disk drill: disk:low fires for this run only")
    cfg = ReadConfig(feedback_url=url, feedback_token=token, app_url=env.get("APP_URL") or url,
                     repo=repo, service=service, alert_map=alert_map(alerts_yaml),
                     model=ModelConfig.from_env(env))
    if not url or not token:
        print("read: not set up (FEEDBACK_URL or FEEDBACK_TOKEN is empty)")
    reader = GitHubReader(env.get("GITHUB_TOKEN", ""), repo, base)
    result = read_all(cfg, http, reader, now)
    raw = findings.dump(result)
    try:
        findings.load(raw)        # what publish would refuse is refused here first
    except findings.FindingsError as error:
        print(f"read: {error}", file=sys.stderr)
        return 1
    Path(args.out).write_bytes(raw)
    for item in result.items:
        print(f"{item.state:<8} {item.key}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
