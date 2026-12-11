"""Issues and the board: which issue a pull request names, what GitHub says about it, and
the moves and comments CI makes for it.

`board.py facts` (step P2-S49) runs in CI before the gate, from main's copy, with a read-only
token. It writes a small file; the gate reads that file and has no token of its own.

`board.py handle` (step P2-S50) runs in `board.yml` only, from main's copy, with `BOARD_TOKEN`.
It moves the issue's card, posts each progress entry as one comment, and keeps one live status
comment. The project's cards are in board_project.py, the comments in board_comments.py.
After a run of the `start` workflow (a pushed branch, step P2-S56) it moves the card of the
issue the branch names to In progress. A closed issue goes to Done and a reopened one back to
In progress (a branch `<n>-...` is on origin) or Ready (issue #320).
"""
from __future__ import annotations

import argparse
import functools
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Collection
from pathlib import Path
from typing import Any, Protocol

# The comments and the project's cards live next door; their public parts are also
# `board.<name>`.
from board_comments import (  # noqa: F401
    GATE_PATH,
    gate_result,
    gate_word,
    is_fork,
    own_login,
    post_progress,
    post_status,
    progress_entries,
    start_text,
    status_text,
    upsert_comment,
    upsert_status,
)
from board_project import Board, BoardError

# A branch is named `<issue number>-<short name>`.
BRANCH_RULE = re.compile(r"^(\d+)-[a-z0-9][a-z0-9-]*$")
# `Closes #4`, `refs #4`, `Fixes owner/repo#4`. A bare `Closes #` names nothing.
BODY_RULE = re.compile(
    r"\b(?P<word>close[sd]?|fix(?:e[sd])?|resolve[sd]?|refs?)(?:[ \t]*:[ \t]*|[ \t]+)"
    r"(?:(?P<repo>[\w.-]+/[\w.-]+))?#(?P<number>\d+)\b", re.IGNORECASE)
# The most issues one pull request may name. The rest are left out, and the log says so.
MAX_ISSUES = 5


class GhError(Exception):
    """GitHub answered with an error, or `gh` could not run. Never holds a token."""

    def __init__(self, message: str, not_found: bool = False) -> None:
        super().__init__(message)
        self.not_found = not_found


class Gh(Protocol):
    """What the board needs from GitHub. Tests use a small fake."""

    def api(self, path: str, method: str = "GET", fields: dict | None = None) -> Any:
        """One REST call, `path` below the API address (`repos/o/r/issues/4`). Returns the
        decoded answer (None for an empty one). Raises GhError."""
        ...

    def graphql(self, query: str, variables: dict) -> Any:
        """One GraphQL call. Returns the `data` part of the answer. Raises GhError, also when
        the answer holds errors."""
        ...


class SameHostRedirect(urllib.request.HTTPRedirectHandler):
    """Follows a redirect, but drops the token when it leads to another host or off https."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001, ANN201
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None:
            old, to = urllib.parse.urlsplit(req.full_url), urllib.parse.urlsplit(new.full_url)
            if to.scheme != "https" or to.netloc.lower() != old.netloc.lower():
                new.remove_header("Authorization")
        return new


class RealGh:
    """Talks to GitHub with the Python standard library: no `gh` program is needed, which the
    CI container does not have. The token is in the step's environment (where the workflow
    puts it) and goes out only in a request header: never on a command line, in a log, in a
    message or in this object's text."""

    TIMEOUT = 30

    def __init__(self, token: str, opener: Callable[..., Any] | None = None) -> None:
        self._base = (os.environ.get("GITHUB_API_URL") or "https://api.github.com").rstrip("/")
        if not self._base.lower().startswith("https://"):
            raise GhError("the GitHub API address (GITHUB_API_URL) must start with https://")
        self._token = token
        self._opener = opener or urllib.request.build_opener(SameHostRedirect).open

    def __repr__(self) -> str:
        return "RealGh(token=<hidden>)"

    def _call(self, url: str, method: str, body: dict | None) -> Any:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        request = urllib.request.Request(url, data=data, method=method, headers={
            "Authorization": f"Bearer {self._token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "factory-board",
            **({"Content-Type": "application/json"} if data is not None else {})})
        try:
            with self._opener(request, timeout=self.TIMEOUT) as response:
                text = response.read().decode("utf-8")
        except urllib.error.HTTPError as error:
            raise GhError(f"GitHub answered {error.code} for {method} {url}",
                          not_found=error.code == 404) from None
        except (urllib.error.URLError, OSError, TimeoutError) as error:
            raise GhError(f"cannot reach GitHub: {type(error).__name__}") from None
        return json.loads(text) if text.strip() else None

    def api(self, path: str, method: str = "GET", fields: dict | None = None) -> Any:
        return self._call(f"{self._base}/{path.lstrip('/')}", method, fields)

    def graphql(self, query: str, variables: dict) -> Any:
        answer = self._call(f"{self._base}/graphql", "POST",
                            {"query": query, "variables": variables}) or {}
        if answer.get("errors"):
            kinds = sorted({str(e.get("type") or "error") for e in answer["errors"]})
            raise GhError(f"GitHub GraphQL answered with errors: {', '.join(kinds)}")
        return answer.get("data")


def _named(branch: str, body: str, repo: str, closing_only: bool) -> list[int]:
    found: list[int] = []
    refs: set[int] = set()
    closes: set[int] = set()
    for hit in BODY_RULE.finditer(body or ""):
        other = hit.group("repo")
        if other and other.lower() != repo.lower():
            continue
        number = int(hit.group("number"))
        is_ref = hit.group("word").lower().startswith("ref")
        (refs if is_ref else closes).add(number)
        if not (closing_only and is_ref):
            found.append(number)
    match = BRANCH_RULE.match(branch or "")
    if match:
        number = int(match.group(1))
        # An explicit `Refs #n` (and no closing keyword for n) overrides the branch's number.
        if not (closing_only and number in refs and number not in closes):
            found.insert(0, number)
    return list(dict.fromkeys(found))


def named_issues(branch: str, body: str, repo: str) -> list[int]:
    """The issue numbers a pull request names. Order kept, no repeats.

    `repo` is `owner/name`. An issue written as `other/repo#5` counts only when it is `repo`.
    """
    return _named(branch, body, repo, closing_only=False)


def closing_issues(branch: str, body: str, repo: str) -> list[int]:
    """The issues a merge finishes: the branch's leading number and those after a closing
    keyword (Closes, Fixes, Resolves, in any case). An issue named only by `Refs` is not one,
    and an explicit `Refs #n` for the branch's own number n overrides the branch."""
    return _named(branch, body, repo, closing_only=True)


def capped(numbers: list[int]) -> tuple[list[int], list[str]]:
    """The first MAX_ISSUES numbers, and a log line when some were left out."""
    if len(numbers) <= MAX_ISSUES:
        return numbers, []
    return numbers[:MAX_ISSUES], [f"board: the pull request names {len(numbers)} issues; "
                                  f"{len(numbers) - MAX_ISSUES} left out (only the first "
                                  f"{MAX_ISSUES} count)"]


def facts(event: dict, gh: Gh) -> dict:
    """What GitHub says about the issues a pull request names (from a `pull_request` event).
    The pull request is read from GitHub now, so a re-run after an edit of its description
    sees the new one; the event's copy is used only if GitHub cannot find it."""
    repo = event["repository"]["full_name"]
    pull = _pull_now(gh, repo, event)
    branch = pull["head"]["ref"]
    every = named_issues(branch, pull.get("body") or "", repo)
    named, _ = capped(every)
    result: dict = {"pr": pull["number"], "branch": branch, "author": pull["user"]["login"],
                    "named": named, "left_out": len(every) - len(named),
                    "open": [], "not_issue": [], "closed": []}
    for number in named:
        try:
            item = gh.api(f"repos/{repo}/issues/{number}")
        except GhError as error:
            if not error.not_found:
                raise
            result["not_issue"].append(number)
            continue
        if "pull_request" in item:
            result["not_issue"].append(number)
        elif item.get("state") == "open":
            result["open"].append(number)
        else:
            result["closed"].append(number)
    return result


STATUSES = ("Backlog", "Ready", "In progress", "Review", "Done")
READY_LABEL = "ready-for-factory"
NOT_SET_UP = "board: not set up (see docs/guides/issues-and-board.md)"
PULL_EVENTS = ("pull_request_target", "pull_request")
GATE_WORKFLOW = "factory-check"
START_WORKFLOW = "start"
START_PATH = ".github/workflows/start.yml"
# The columns a pushed branch may move a card out of: never back from Review or Done.
NOT_STARTED = (None, "Backlog", "Ready")
WORKING = ("In progress", "Review")
PARENT_DEPTH = 5


TRANSITIONS = ("opened", "reopened", "ready_for_review", "converted_to_draft", "closed")


def pull_column(pull: dict) -> str:
    """The column a pull request's issues belong in, from its state now: a draft In progress,
    open and ready Review, merged Done, closed without a merge Ready."""
    if pull.get("merged"):
        return "Done"
    if pull.get("state") == "closed":
        return "Ready"
    return "In progress" if pull.get("draft") else "Review"


def pull_moves(pull: dict, numbers: list[int], current: Callable[[int], str | None],
               transition: bool, closing: Collection[int]) -> list[tuple[int, str]]:
    """The cards to move for a pull request in its state now. A run for an event that changes
    the pull request (`transition`) moves its cards; any other run (a push, the gate's end)
    only heals a card the board itself put in In progress or Review. Closed without a merge
    goes to Ready only from In progress or Review. Merged is Done for the issues it closes
    (`closing`); an issue named only by `Refs` stays where it is."""
    column = pull_column(pull)
    if column == "Done":
        return [(n, column) for n in numbers if n in closing]
    if transition and column != "Ready":
        return [(n, column) for n in numbers]
    return [(n, column) for n in numbers if current(n) in WORKING]


def moves(event_name: str, event: dict,
          current: Callable[[int], str | None]) -> list[tuple[int, str]]:
    """The cards to move for one event: (issue number, column). `current` gives a card's
    column now. A move never goes back past a person's choice (decision 5 of plan 2f). For a
    pull request, `event["pull_request"]` is its state now (see pull_moves)."""
    action = event.get("action")
    if event_name == "issues":
        number = event["issue"]["number"]
        if action == "opened":
            return [(number, "Backlog")]
        if (action == "labeled" and (event.get("label") or {}).get("name") == READY_LABEL
                and current(number) in (None, "Backlog")):
            return [(number, "Ready")]
        return []
    if event_name not in PULL_EVENTS:
        return []
    pull = event["pull_request"]
    if not pull.get("state"):
        pull = {**pull, "state": "closed" if action == "closed" else "open"}
    repo = event["repository"]["full_name"]
    numbers, _ = capped(named_issues(pull["head"]["ref"], pull.get("body") or "", repo))
    closing = closing_issues(pull["head"]["ref"], pull.get("body") or "", repo)
    return pull_moves(pull, numbers, current, action in TRANSITIONS, closing)


def parent_status(children: list[str | None], own: str | None = None) -> str | None:
    """A parent's column from its sub-issues' columns: Done when all are Done, In progress
    when any is In progress or Review, else the parent's own."""
    if children and all(column == "Done" for column in children):
        return "Done"
    if any(column in WORKING for column in children):
        return "In progress"
    return own


def _repo_of(item: dict, default: str) -> str:
    url = (item.get("repository_url") or "").rstrip("/")
    return "/".join(url.split("/")[-2:]) if "/repos/" in url else default


def _issues_only(gh: Gh, repo: str, numbers: list[int],
                 keep_closed: Collection[int] = ()) -> list[int]:
    """The numbers that are open issues of `repo` (not pull requests, not missing). A closed
    issue counts only when it is in `keep_closed` (the issues a merge closes: GitHub may have
    closed them already)."""
    found = []
    for number in numbers:
        try:
            item = gh.api(f"repos/{repo}/issues/{number}")
        except GhError as error:
            if not error.not_found:
                raise
            continue
        item = item or {}
        if "pull_request" not in item and (number in keep_closed
                                           or item.get("state") != "closed"):
            found.append(number)
    return found


def _follow_parent(gh: Gh, board: Board, repo: str, number: int, depth: int = 0) -> list[str]:
    """Moves the parent of `number` (and its parent, …) after its sub-issues."""
    try:
        parent = gh.api(f"repos/{repo}/issues/{number}/parent")
    except GhError as error:
        if error.not_found:
            return []
        raise
    if not parent or _repo_of(parent, repo) != repo or depth >= PARENT_DEPTH:
        return []
    top = parent["number"]
    own = board.column(repo, top)
    if own == "Done" and parent.get("state") == "closed":
        return []                       # a closed parent stays in Done
    children = gh.api(f"repos/{repo}/issues/{top}/sub_issues?per_page=100") or []
    columns = [board.column(repo, child["number"]) for child in children
               if _repo_of(child, repo) == repo]
    new = parent_status(columns, own)
    if not new or new == own:
        return []
    board.move(repo, top, new)
    return [f"board: #{top} (parent) {own or 'no column'} -> {new}",
            *_follow_parent(gh, board, repo, top, depth + 1)]


def _has_work_branch(gh: Gh, repo: str, number: int) -> bool:
    """Whether a branch `<number>-<short name>` is on origin (the rule `start` uses)."""
    refs = gh.api(f"repos/{repo}/git/matching-refs/heads/{number}-") or []
    return any((m := BRANCH_RULE.match(str(one.get("ref", "")).removeprefix("refs/heads/")))
               and int(m.group(1)) == number for one in refs)


def _issue_closed_or_reopened(gh: Gh, board: Board, repo: str, event: dict) -> list[str]:
    """A closed issue (also closed as not planned) goes to Done, from any column. A reopened
    one goes to In progress when a branch `<n>-...` is on origin, else to Ready. An issue with
    no card on the board gets none. Run twice, the second run leaves the card where it is."""
    number = event["issue"]["number"]
    if not board.on_board(repo, number):
        return [f"board: #{number} is not on the board; nothing to move"]
    if event["action"] == "closed":
        column = "Done"
    else:
        column = "In progress" if _has_work_branch(gh, repo, number) else "Ready"
    return _move_all(gh, board, repo, [(number, column)])


def _move_all(gh: Gh, board: Board, repo: str, pairs: list[tuple[int, str]]) -> list[str]:
    log = []
    for number, column in pairs:
        before = board.column(repo, number)
        if before == column:
            log.append(f"board: #{number} already in {column}")
            continue
        board.move(repo, number, column)
        log.append(f"board: #{number} {before or 'no column'} -> {column}")
        log += _follow_parent(gh, board, repo, number)
    return log


def _gate_finished(gh: Gh, board: Board, event: dict, repo: str) -> list[str]:
    """The `workflow_run` of the gate has ended: the status of its pull requests' issues."""
    run = event.get("workflow_run") or {}
    if event.get("action") != "completed" or run.get("name") != GATE_WORKFLOW \
            or run.get("path") != GATE_PATH:
        return ["board: not a finished gate run; nothing to do"]
    numbers = [one["number"] for one in run.get("pull_requests") or []]
    branch = run.get("head_branch") or ""
    if not numbers and branch and branch != event["repository"].get("default_branch"):
        head_owner = ((run.get("head_repository") or {}).get("owner") or {}).get("login")
        head = urllib.parse.quote(f"{head_owner or repo.split('/')[0]}:{branch}", safe=":")
        numbers = [one["number"] for one in
                   gh.api(f"repos/{repo}/pulls?state=open&head={head}") or []]
    if not numbers:
        return ["board: the gate ran on no pull request; nothing to do"]
    me = ""
    log = []
    for number in numbers:
        pull = gh.api(f"repos/{repo}/pulls/{number}")
        if is_fork(pull):
            log.append(f"board: pull request #{number} is from a fork; the board does nothing "
                       "for it")
            continue
        issues, closing, cut = _pull_issues(gh, repo, pull)
        log += cut
        if not issues:
            continue
        log += _reconcile(gh, board, event, repo, pull, issues, closing, transition=False)
        me = me or own_login(gh)
        # A push run that was lost or cancelled posted no progress; this heals it (same twice).
        if not (pull.get("state") == "closed" and not pull.get("merged")):
            log += post_progress(gh, repo, pull, issues, me)
        # The run's own result, when it ran on the pull request's head commit.
        gate = gate_word(run) if run.get("head_sha") == pull["head"]["sha"] else None
        log += post_status(gh, repo, pull, issues, me, functools.partial(board.column, repo),
                           gate)
    return log or ["board: the pull request names no issue; nothing to do"]


def _work_started(gh: Gh, board: Board, event: dict, repo: str) -> list[str]:
    """The `workflow_run` of `start` has ended: a branch other than main was pushed (step
    P2-S56). The issue the branch names goes to In progress, only from Backlog or Ready (or
    from no card), and its live status says the work started on that branch. While a pull
    request is open for the branch, its own runs set the card, so this does nothing."""
    run = event.get("workflow_run") or {}
    if event.get("action") != "completed" or run.get("path") != START_PATH:
        return ["board: not a finished start run; nothing to do"]
    if (run.get("head_repository") or {}).get("full_name") != repo:
        return ["board: the push was not to this repository; nothing to do"]
    if run.get("conclusion") != "success":
        return ["board: the start run did not succeed; nothing to do"]
    branch = run.get("head_branch") or ""
    match = BRANCH_RULE.match(branch)
    if not match:
        return ["board: the branch has no issue number (<n>-<short name>); nothing to do"]
    number = int(match.group(1))
    head = urllib.parse.quote(f"{repo.split('/')[0]}:{branch}", safe=":")
    pulls = gh.api(f"repos/{repo}/pulls?state=open&head={head}") or []
    if pulls:
        return [f"board: pull request #{pulls[0]['number']} is open for the branch; its runs "
                "set the card"]
    if not _issues_only(gh, repo, [number]):
        return [f"board: #{number} is not an open issue of this repository; nothing to do"]
    before = board.column(repo, number)
    if before not in NOT_STARTED:
        return [f"board: #{number} is in {before}; a push does not move it"]
    log = _move_all(gh, board, repo, [(number, "In progress")])
    text = start_text(branch, board.column(repo, number))
    result = upsert_status(gh, repo, number, text, own_login(gh))
    return [*log, f"board: #{number} status {result} (branch {branch})"]


def _pull_issues(gh: Gh, repo: str, pull: dict) -> tuple[list[int], list[int], list[str]]:
    """The issues a pull request names that the board acts on (at most MAX_ISSUES, open, or
    closed and closed by this merge), the ones its merge closes, and the log of the cap."""
    branch, body = pull["head"]["ref"], pull.get("body") or ""
    named, cut = capped(named_issues(branch, body, repo))
    closing = [n for n in closing_issues(branch, body, repo) if n in named] \
        if pull.get("merged") else []
    return _issues_only(gh, repo, named, keep_closed=closing), closing, cut


def _reconcile(gh: Gh, board: Board, event: dict, repo: str, pull: dict, numbers: list[int],
               closing: list[int], transition: bool) -> list[str]:
    """Sets the cards of `numbers` from the pull request's state now, whatever event ran this:
    GitHub keeps one waiting run per concurrency group, so a run can be cancelled and its move
    lost; the next run heals it. A merge also closes the issues it finishes (`closing`) that
    GitHub does not: all of them off the default branch, and on it those named only by the
    branch's number (GitHub closes those of a closing keyword itself)."""
    column = functools.partial(board.column, repo)
    log = _move_all(gh, board, repo, pull_moves(pull, numbers, column, transition, closing))
    if pull.get("merged"):
        on_default = pull["base"]["ref"] == event["repository"].get("default_branch")
        by_word = set(_named("", pull.get("body") or "", repo, closing_only=True))
        for number in [n for n in closing if n in numbers]:
            if on_default and number in by_word:
                continue
            if (gh.api(f"repos/{repo}/issues/{number}") or {}).get("state") != "closed":
                gh.api(f"repos/{repo}/issues/{number}", "PATCH",
                       {"state": "closed", "state_reason": "completed"})
                log.append(f"board: #{number} closed")
    return log


def _pull_now(gh: Gh, repo: str, event: dict) -> dict:
    """The pull request as GitHub has it now; the event's copy if GitHub cannot find it."""
    pull = event["pull_request"]
    try:
        return gh.api(f"repos/{repo}/pulls/{pull['number']}") or pull
    except GhError as error:
        if not error.not_found:
            raise
    return {**pull, "state": pull.get("state")
            or ("closed" if event.get("action") == "closed" else "open")}


def handle(event_name: str, event: dict, gh: Gh, settings: dict) -> list[str]:
    """Moves the cards and posts the comments for one event. Returns plain lines for the job
    log: issue numbers, columns, added/edited/same; never a comment's text or a title.

    `settings`: `project` (the project's number, `BOARD_PROJECT`) and `token` (whether
    `BOARD_TOKEN` is set). Without both, one line and nothing else. For a pull request from a
    fork the board does nothing: one line. A pull request counts for its first MAX_ISSUES
    issues only.
    """
    if not str(settings.get("project") or "").strip() or not settings.get("token"):
        return [NOT_SET_UP]
    repo = event["repository"]["full_name"]
    board = Board(gh, repo.split("/", 1)[0], int(settings["project"]))
    column = functools.partial(board.column, repo)
    if event_name == "workflow_run":
        if (event.get("workflow_run") or {}).get("name") == START_WORKFLOW:
            return _work_started(gh, board, event, repo)
        return _gate_finished(gh, board, event, repo)
    if event_name == "issues" and event.get("action") in ("closed", "reopened"):
        return _issue_closed_or_reopened(gh, board, repo, event)
    if event_name == "issues":
        log = _move_all(gh, board, repo, moves(event_name, event, column))
        return log or [f"board: #{event['issue']['number']} nothing to move"]
    if event_name not in PULL_EVENTS:
        return [f"board: nothing to do for {event_name}"]
    if is_fork(event["pull_request"]):
        return [f"board: pull request #{event['pull_request']['number']} is from a fork; the "
                "board does nothing for it"]
    pull = _pull_now(gh, repo, event)
    action = event.get("action")
    merged = bool(pull.get("merged"))
    numbers, closing, log = _pull_issues(gh, repo, pull)
    if not numbers:
        return [*log, f"board: pull request #{pull['number']} names no open issue; nothing to do"]
    log += _reconcile(gh, board, event, repo, pull, numbers, closing, action in TRANSITIONS)
    me = own_login(gh)
    if not (pull.get("state") == "closed" and not merged):
        log += post_progress(gh, repo, pull, numbers, me)
    log += post_status(gh, repo, pull, numbers, me, column)
    return log


def _facts_command(args: argparse.Namespace) -> int:
    token = os.environ.get("GH_TOKEN", "")
    if not token:
        print("board: GH_TOKEN is not set, so the issues cannot be read.", file=sys.stderr)
        return 2
    event = json.loads(Path(args.event).read_text(encoding="utf-8"))
    try:
        found = facts(event, RealGh(token))
    except GhError as error:
        print(f"board: GitHub could not answer: {error}", file=sys.stderr)
        return 2
    Path(args.out).write_text(json.dumps(found), encoding="utf-8")
    return 0


def _handle_command(args: argparse.Namespace) -> int:
    token = os.environ.get("BOARD_TOKEN", "")
    settings = {"project": os.environ.get("BOARD_PROJECT", ""), "token": bool(token)}
    event_name = args.name or os.environ.get("GITHUB_EVENT_NAME", "")
    if not settings["project"].strip() or not token:
        print(NOT_SET_UP)
        return 0
    event = json.loads(Path(args.event).read_text(encoding="utf-8"))
    try:
        lines = handle(event_name, event, RealGh(token), settings)
    except (GhError, BoardError) as error:
        print(f"board: {error}", file=sys.stderr)
        return 1
    print("\n".join(lines))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    one = sub.add_parser("facts", help="write the facts about the issues a pull request names")
    one.add_argument("--event", required=True, help="the event file of the workflow run")
    one.add_argument("--out", required=True, help="where to write the facts")
    two = sub.add_parser("handle", help="move the cards and post the comments for one event")
    two.add_argument("--event", required=True, help="the event file of the workflow run")
    two.add_argument("--name", help="the event's name (default: GITHUB_EVENT_NAME)")
    args = parser.parse_args(argv)
    if args.command == "facts":
        return _facts_command(args)
    return _handle_command(args)


if __name__ == "__main__":
    sys.exit(main())
