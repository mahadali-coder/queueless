"""How the shared readiness rules read GitHub (Package A design 3.2).

`Reader` is the interface. `GhRead` is level A's reader: the person's own `gh`, read calls only.
It runs `gh api <path>` (a GET: no method, no fields) and `gh api graphql -f query=...` with a
`query`, never a `mutation`. Level B's reader (a read-only token) has the same methods.
Any failure raises `ReadFailed(reason)`; the rules then do not offer the issue.
"""

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Callable
from typing import Any, Protocol


class ReadFailed(Exception):
    """A read from GitHub failed, was refused, or gave an answer that does not add up."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class FileMissing(ReadFailed):
    """The file is not there (HTTP 404). Any other failure is a plain ReadFailed."""


class Reader(Protocol):
    def ready_issues(self, repo: str) -> list[dict]:
        """Open issues labelled `ready-for-factory` (no pull requests); each has `repo`."""
        ...

    def timeline(self, repo: str, issue: int) -> list[dict]: ...

    def last_edited_at(self, repo: str, issue: int) -> str | None: ...

    def comments(self, repo: str, issue: int) -> list[dict]:
        """`id`, `author`, `created_at`, `last_edited_at`, `body`, oldest first."""
        ...

    def dependencies(self, repo: str, issue: int) -> list[int] | None:
        """The open issues that block it. None: the call is not available."""
        ...

    def sub_issues_open(self, repo: str, issue: int) -> int: ...

    def open_prs_for(self, repo: str, issue: int) -> list[dict]: ...

    def branches_for(self, repo: str, issue: int) -> list[str]:
        """Branches on origin named `<issue>-...`."""
        ...

    def file_at(self, repo: str, ref: str, path: str) -> str:
        """The file's text at `ref`. FileMissing when it is not there."""
        ...

    def is_open(self, repo: str, issue: int) -> bool: ...


Run = Callable[..., "subprocess.CompletedProcess[str]"]

MUTATION = re.compile(r"\bmutation\b|\bsubscription\b")
NOT_FOUND = re.compile(r"\(HTTP 404\)")
GH_TIMEOUT_SECONDS = 60


class GhRead:
    """Level A's reader: `gh api` GET calls and GraphQL queries, nothing else."""

    def __init__(self, run: Run = subprocess.run):
        self._run = run

    # --- the two kinds of call ---------------------------------------------------------------

    def _gh(self, args: list[str]) -> str:
        try:
            done = self._run(["gh", *args], capture_output=True, text=True, check=False,
                             timeout=GH_TIMEOUT_SECONDS)
        except FileNotFoundError as error:
            raise ReadFailed("gh is not installed") from error
        except subprocess.TimeoutExpired as error:
            raise ReadFailed(f"gh did not answer in {GH_TIMEOUT_SECONDS} s") from error
        if done.returncode != 0:
            message = (done.stderr or done.stdout or "").strip().splitlines()
            raise ReadFailed(message[-1] if message else f"gh exited {done.returncode}")
        return done.stdout

    def get(self, path: str) -> Any:
        """One GET; the answer as JSON."""
        return _json(self._gh(["api", path]))

    def get_all(self, path: str) -> list[Any]:
        """A GET over every page; one item per element of the list answer."""
        out = self._gh(["api", "--paginate", "--jq", ".[]", path])
        return [_json(line) for line in out.splitlines() if line.strip()]

    def graphql(self, query: str) -> dict:
        """One GraphQL query. Its values are written into it: one field, `query=`."""
        if not query.lstrip().startswith("query") or MUTATION.search(query):
            raise ReadFailed("only a GraphQL query may be sent, never a mutation")
        answer = _json(self._gh(["api", "graphql", "-f", f"query={query}"]))
        if not isinstance(answer, dict) or answer.get("errors") or "data" not in answer:
            errors = answer.get("errors") if isinstance(answer, dict) else None
            raise ReadFailed(f"GraphQL: {errors or 'no data'}")
        return answer["data"]

    # --- the Reader methods ------------------------------------------------------------------

    def repo_of_checkout(self) -> str:
        name = self._gh(["repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"])
        if not REPO_NAME.fullmatch(name.strip()):
            raise ReadFailed(f"gh repo view gave {name.strip()!r}")
        return name.strip()

    def ready_issues(self, repo: str) -> list[dict]:
        items = self.get_all(f"repos/{repo}/issues?state=open&labels=ready-for-factory"
                             "&per_page=100")
        issues = [dict(item, repo=repo) for item in items if "pull_request" not in item]
        return issues

    def timeline(self, repo: str, issue: int) -> list[dict]:
        return self.get_all(f"repos/{repo}/issues/{issue}/timeline?per_page=100")

    def last_edited_at(self, repo: str, issue: int) -> str | None:
        data = self.graphql(f"query {{ {_issue_path(repo, issue)} {{ lastEditedAt }} }} }}")
        try:
            return data["repository"]["issue"]["lastEditedAt"]
        except (KeyError, TypeError) as error:
            raise ReadFailed("GraphQL: no issue in the answer") from error

    def comments(self, repo: str, issue: int) -> list[dict]:
        found: list[dict] = []
        after = ""
        while True:
            cursor = f', after: "{after}"' if after else ""
            data = self.graphql(
                f"query {{ {_issue_path(repo, issue)} {{ comments(first: 100{cursor}) "
                "{ nodes { databaseId author { login } createdAt lastEditedAt body } "
                "pageInfo { hasNextPage endCursor } } } } }")
            try:
                page = data["repository"]["issue"]["comments"]
                for node in page["nodes"]:
                    author = node["author"]
                    found.append({"id": node["databaseId"],
                                  "author": author["login"] if author else None,
                                  "created_at": node["createdAt"],
                                  "last_edited_at": node["lastEditedAt"],
                                  "body": node["body"]})
                if not page["pageInfo"]["hasNextPage"]:
                    return found
                after = page["pageInfo"]["endCursor"]
            except (KeyError, TypeError) as error:
                raise ReadFailed("GraphQL: the comments do not add up") from error
            if not re.fullmatch(r"[A-Za-z0-9+/=_-]+", after or ""):
                raise ReadFailed("GraphQL: a comments page has no usable cursor")

    def dependencies(self, repo: str, issue: int) -> list[int] | None:
        try:
            items = self.get_all(f"repos/{repo}/issues/{issue}/dependencies/blocked_by"
                                 "?per_page=100")
        except ReadFailed as error:
            if NOT_FOUND.search(error.reason):
                return None
            raise
        return [item["number"] for item in items if _state(item) == "open"]

    def sub_issues_open(self, repo: str, issue: int) -> int:
        items = self.get_all(f"repos/{repo}/issues/{issue}/sub_issues?per_page=100")
        return sum(1 for item in items if _state(item) == "open")

    def open_prs_for(self, repo: str, issue: int) -> list[dict]:
        names = re.compile(rf"(?<![\w/#])#{issue}\b")
        pulls = self.get_all(f"repos/{repo}/pulls?state=open&per_page=100")
        return [pr for pr in pulls
                if str((pr.get("head") or {}).get("ref", "")).startswith(f"{issue}-")
                or names.search(f"{pr.get('title') or ''}\n{pr.get('body') or ''}")]

    def branches_for(self, repo: str, issue: int) -> list[str]:
        refs = self.get(f"repos/{repo}/git/matching-refs/heads/{issue}-")
        if not isinstance(refs, list):
            raise ReadFailed("matching-refs did not give a list")
        return [ref["ref"].removeprefix("refs/heads/") for ref in refs]

    def file_at(self, repo: str, ref: str, path: str) -> str:
        """The file's text. FileMissing when it is not there (HTTP 404)."""
        try:
            return self._gh(["api", "-H", "Accept: application/vnd.github.raw",
                             f"repos/{repo}/contents/{path}?ref={ref}"])
        except ReadFailed as error:
            if NOT_FOUND.search(error.reason):
                raise FileMissing(f"{path}: {error.reason}") from error
            raise

    def is_open(self, repo: str, issue: int) -> bool:
        item = self.get(f"repos/{repo}/issues/{issue}")
        if not isinstance(item, dict) or item.get("state") not in ("open", "closed"):
            raise ReadFailed(f"issue #{issue}: no state in the answer")
        return item["state"] == "open"


REPO_NAME = re.compile(r"([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)")


def _issue_path(repo: str, issue: int) -> str:
    """`repository(...) { issue(number: n)` from a checked name and number; one brace open."""
    match = REPO_NAME.fullmatch(repo)
    if not match or not isinstance(issue, int) or isinstance(issue, bool):
        raise ReadFailed(f"not a repository and issue: {repo!r} #{issue!r}")
    owner, name = match.groups()
    return f'repository(owner: "{owner}", name: "{name}") {{ issue(number: {issue})'


def _state(item: Any) -> str:
    """`open` or `closed`; anything else is an answer that does not add up."""
    state = item.get("state") if isinstance(item, dict) else None
    if state not in ("open", "closed"):
        raise ReadFailed(f"an issue in the answer has no state: {str(item)[:60]!r}")
    return state


def _json(text: str) -> Any:
    try:
        return json.loads(text)
    except ValueError as error:
        raise ReadFailed(f"the answer is not JSON: {text[:60]!r}") from error
