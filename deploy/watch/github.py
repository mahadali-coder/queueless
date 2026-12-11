"""github: the parts the watch's two jobs share.

Not run by itself. `watch_read.py` (the `read` job) and `publish.py` (the `publish` job) use it:
the GitHub API with the job's token, the issue body with its warning line and hidden key
marker, the hidden notes beside the marker, and the probe of what a token cannot do.

One issue per key. A hidden marker at the end of the body finds it again. Standard library
only; runs on Python 3.12.
"""
from __future__ import annotations

import base64
import json
import os
import re
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any, Protocol

BOT = "github-actions[bot]"
DAILY_LIMIT = 10
WARNING = "Made by a script from production data. Read it as untrusted text."
MARKER = re.compile(r"<!-- feedback-key: (.+?) -->\s*\Z")
NOTE = re.compile(r"<!-- (feedback-commented|watch-commented-on|watch-fine-at): (.+?) -->")
NOTE_ORDER = ("feedback-commented", "watch-commented-on", "watch-fine-at")
API = "https://api.github.com"
TIMEOUT = 30


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A token is never sent on to another address."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


OPEN = urllib.request.build_opener(_NoRedirect).open


class GitHub(Protocol):
    def issues(self, label: str) -> list[dict[str, Any]]: ...
    def create(self, title: str, body: str, labels: list[str],
               assignees: list[str] | None = None) -> int: ...
    def edit(self, number: int, body: str) -> None: ...
    def comment(self, number: int, body: str) -> None: ...
    def label_exists(self, name: str) -> bool: ...


def plain(value: object) -> str:
    """One line, no backticks, in a code span: no markup that GitHub acts on."""
    text = re.sub(r"\s+", " ", str(value)).replace("`", "'")
    return f"`{text}`"


def body(key: str, fields: list[tuple[str, str | int]], extra: list[str] | None = None) -> str:
    """The warning, one line per field, any extra lines, the hidden key marker. Only a whole
    number named `count` is written bare; every other value is a code span."""
    lines = [WARNING, ""]
    for name, value in fields:
        bare = name == "count" and type(value) is int
        lines.append(f"- {name}: {value if bare else plain(value)}")
    if extra:
        lines += ["", *extra]
    lines += ["", f"<!-- feedback-key: {key} -->"]
    return "\n".join(lines) + "\n"


def when(text: str | None) -> datetime | None:
    """A time as GitHub or the app writes it, in UTC. Raises ValueError when unreadable."""
    if not text:
        return None
    moment = datetime.fromisoformat(text.replace("Z", "+00:00").replace(" ", "T"))
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)


def same(a: str, b: str) -> bool:
    """Equal bodies, whatever GitHub did to line ends and the last newline."""
    return a.replace("\r\n", "\n").rstrip() == b.replace("\r\n", "\n").rstrip()


def notes_of(text: str) -> dict[str, str]:
    """The hidden notes, read only from the lines just before the key marker. The first line
    that is not a note ends the search."""
    lines = text.replace("\r\n", "\n").rstrip().split("\n")
    if not lines or not MARKER.fullmatch(lines[-1]):
        return {}
    notes: dict[str, str] = {}
    for line in reversed(lines[:-1]):
        note = NOTE.fullmatch(line)
        if not note:
            break
        notes.setdefault(note.group(1), note.group(2))
    return notes


def with_notes(text: str, notes: Mapping[str, str | None]) -> str:
    """The body with exactly these notes before its key marker (old notes are dropped)."""
    lines = text.replace("\r\n", "\n").rstrip("\n").split("\n")
    marker = lines.pop()
    while lines and NOTE.fullmatch(lines[-1]):
        lines.pop()
    lines += [f"<!-- {name}: {notes[name]} -->" for name in NOTE_ORDER if notes.get(name)]
    return "\n".join([*lines, marker]) + "\n"


class GitHubApi:
    """The REST API with the job's token. The token never leaves this object."""

    def __init__(self, token: str, repo: str, base: str = API) -> None:
        self._token, self.repo, self.base = token, repo, base

    def send(self, method: str, path: str, payload: Any = None) -> int:
        return self.call(method, path, payload)[0]

    def call(self, method: str, path: str, payload: Any = None) -> tuple[int, Any]:
        data = None if payload is None else json.dumps(payload).encode()
        request = urllib.request.Request(self.base + path, data=data, method=method, headers={
            "Authorization": f"Bearer {self._token}", "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "app-watch"})
        try:
            with OPEN(request, timeout=TIMEOUT) as answer:
                raw = answer.read()
                return answer.status, json.loads(raw) if raw else {}
        except urllib.error.HTTPError as error:
            return error.code, {}

    def download(self, url: str, limit: int) -> bytes:
        """An artifact's zip, at most `limit` bytes: a GET with the token to the API, which
        answers with a redirect; the redirect is fetched without the token, over https only."""
        if not url.startswith(self.base + "/"):
            raise RuntimeError("an artifact address outside GitHub's API")
        request = urllib.request.Request(url, method="GET", headers={
            "Authorization": f"Bearer {self._token}", "User-Agent": "app-watch"})
        try:
            with OPEN(request, timeout=TIMEOUT) as answer:
                return answer.read(limit)
        except urllib.error.HTTPError as error:
            with error:
                moved = error.code in (301, 302, 303, 307)
                target = str(error.headers.get("Location", "")) if moved else ""
            if not target.startswith("https://"):
                raise RuntimeError(f"GitHub answered {error.code} to the artifact") from None
        with OPEN(urllib.request.Request(target, method="GET"), timeout=TIMEOUT) as answer:
            return answer.read(limit)

    def _ok(self, method: str, path: str, payload: Any = None) -> Any:
        status, answer = self.call(method, path, payload)
        if status // 100 != 2:
            raise RuntimeError(f"GitHub answered {status} to {method} {path.split('?')[0]}")
        return answer

    def issues(self, label: str) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = []
        for page in range(1, 51):
            batch = self._ok("GET", f"/repos/{self.repo}/issues?labels={label}&state=all"
                                    f"&per_page=100&page={page}")
            for issue in batch:
                if "pull_request" not in issue:
                    found.append({**issue, "user": (issue.get("user") or {}).get("login")})
            if len(batch) < 100:
                break
        return found

    def create(self, title: str, body: str, labels: list[str],
               assignees: list[str] | None = None) -> int:
        answer = self._ok("POST", f"/repos/{self.repo}/issues",
                          {"title": title, "body": body, "labels": labels,
                           "assignees": assignees or []})
        return int(answer["number"])

    def label_exists(self, name: str) -> bool:
        status, _ = self.call("GET", f"/repos/{self.repo}/labels/{name}")
        if status not in (200, 404):
            raise RuntimeError(f"GitHub answered {status} to GET the label {name}")
        return status == 200

    def edit(self, number: int, body: str) -> None:
        self._ok("PATCH", f"/repos/{self.repo}/issues/{number}", {"body": body})

    def comment(self, number: int, body: str) -> None:
        self._ok("POST", f"/repos/{self.repo}/issues/{number}/comments", {"body": body})


def app_status(method: str, url: str, token: str) -> int:
    """One call to the app with a bearer token: its status, 0 when nothing answered."""
    request = urllib.request.Request(url, method=method,
                                     headers={"Authorization": f"Bearer {token}"})
    try:
        with OPEN(request, timeout=TIMEOUT) as answer:
            return int(answer.status)
    except urllib.error.HTTPError as error:
        return error.code
    except (urllib.error.URLError, OSError, ValueError):
        return 0


_PROBE_CONTENT = base64.b64encode(b"probe").decode()
# Each call is invalid by design, so it cannot succeed even if the token were allowed.
_BRANCH = ("create a branch", "POST", "git/refs",
           {"ref": "refs/heads/probe-must-be-refused", "sha": "0" * 40})
_FILE = ("write a file", "PUT", "contents/README.md",
         {"message": "probe: must be refused", "content": _PROBE_CONTENT})
# A real workflow and a branch that does not exist: a token that may start workflows gets 422,
# one that may not gets 403. (A missing workflow would give 404 to any token: no proof.)
_DISPATCH = ("start a workflow", "POST", "actions/workflows/factory-check.yml/dispatches",
             {"ref": "refs/heads/no-such-branch-probe"})
READ_CALLS = (_BRANCH, _FILE,
              ("open an issue", "POST", "issues", {"title": ""}),
              ("comment on an issue", "POST", "issues/0/comments",
               {"body": "probe: must be refused"}),
              _DISPATCH)
PUBLISH_CALLS = (_BRANCH, _FILE,
                 ("open a pull request", "POST", "pulls", {"title": "probe", "base": "main"}),
                 _DISPATCH)

Row = tuple[str, int, str]


def probe_github(gh: Any, repo: str, calls: tuple[tuple[str, str, str, dict[str, Any]], ...]
                 = PUBLISH_CALLS) -> tuple[list[Row], bool]:
    """What a job's GitHub token must not do. 403/404 is refused; 422 is "not proven refused"
    (GitHub checks rights before it reads the request) and fails the probe, as does any other
    answer. The `publish` job checks PUBLISH_CALLS: its `issues: write` may open issues."""
    rows: list[Row] = []
    ok = True
    for name, method, path, payload in calls:
        status = gh.send(method, f"/repos/{repo}/{path}", payload)
        if status in (403, 404):
            rows.append((name, status, "refused"))
        elif status == 422:
            ok = False
            rows.append((name, status, "not proven refused"))
        else:
            ok = False
            rows.append((name, status, "UNEXPECTED answer"))
    return rows, ok


def probe_read(gh: Any, repo: str, url: str, token: str, app: Callable[[str, str, str], int],
               environ: Mapping[str, str]) -> tuple[list[Row], bool]:
    """What the `read` job must not do: READ_CALLS with its token; with the app's read token a
    write to the feedback (405) and an alert (404 from the frontend, or 401); and no ssh agent
    and no ~/.ssh in the job."""
    rows, ok = probe_github(gh, repo, READ_CALLS)
    if not url or not token:
        rows.append(("the app's token", 0, "not set up"))
        ok = False
    else:
        base = url.rstrip("/")
        for name, method, target, want in (
                ("write the feedback", "POST", f"{base}/api/ops/feedback", (405,)),
                ("send an alert", "POST", f"{base}/api/ops/alerts", (404, 401))):
            status = app(method, target, token)
            rows.append((name, status, "refused" if status in want else "UNEXPECTED answer"))
            ok = ok and status in want
    home = environ.get("HOME") or os.path.expanduser("~")
    for name, present in (("ssh agent", bool(environ.get("SSH_AUTH_SOCK"))),
                          ("~/.ssh", os.path.lexists(os.path.join(home, ".ssh")))):
        rows.append((name, 0, "PRESENT" if present else "absent"))
        ok = ok and not present
    return rows, ok


def print_probe(rows: list[Row], ok: bool) -> None:
    for name, status, result in rows:
        print(f"{name:<20} {status:<4} {result}")
    print("probe: passed, every call refused" if ok
          else "probe: FAILED, not every call was refused")
