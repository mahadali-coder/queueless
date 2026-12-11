"""The GitHub REST API for the drift check's publish job (#347), with the job's token.

Built like deploy/watch/github.py: standard library urllib only, no redirects (the token is
never sent on to another address), a time limit, and no message that holds the token. Only
four calls: the open issues with a label, the issues with a label made or changed since a
time, a new issue, a comment.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

API = "https://api.github.com"
TIMEOUT = 30
PAGES = 20


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A token is never sent on to another address."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


OPEN = urllib.request.build_opener(_NoRedirect).open


class GitHubApi:
    """The REST API with the job's token. The token never leaves this object."""

    def __init__(self, token: str, repo: str, base: str = API) -> None:
        self._token, self.repo, self.base = token, repo, base

    def _call(self, method: str, path: str, payload: Any = None) -> Any:
        data = None if payload is None else json.dumps(payload).encode()
        request = urllib.request.Request(self.base + path, data=data, method=method, headers={
            "Authorization": f"Bearer {self._token}", "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "spec-drift"})
        where = f"{method} {path.split('?')[0]}"
        try:
            with OPEN(request, timeout=TIMEOUT) as answer:
                status, raw = answer.status, answer.read()
        except urllib.error.HTTPError as error:
            raise RuntimeError(f"GitHub answered {error.code} to {where}") from None
        if status // 100 != 2:
            raise RuntimeError(f"GitHub answered {status} to {where}")
        return json.loads(raw) if raw else {}

    def open_issues(self, label: str) -> list[dict[str, Any]]:
        """The open issues (never pull requests) with the label: number, author, body."""
        found: list[dict[str, Any]] = []
        name = urllib.parse.quote(label, safe="")
        for page in range(1, PAGES + 1):
            batch = self._call("GET", f"/repos/{self.repo}/issues?labels={name}&state=open"
                                      f"&per_page=100&page={page}")
            for issue in batch:
                if "pull_request" not in issue:
                    found.append({"number": issue["number"], "body": issue.get("body") or "",
                                  "user": (issue.get("user") or {}).get("login")})
            if len(batch) < 100:
                break
        return found

    def issues_since(self, label: str, since: str) -> list[dict[str, Any]]:
        """The issues (open or closed, never pull requests) with the label, changed since
        `since` (GitHub's `since` is the update time): number, author, creation time."""
        found: list[dict[str, Any]] = []
        name = urllib.parse.quote(label, safe="")
        for page in range(1, PAGES + 1):
            batch = self._call("GET", f"/repos/{self.repo}/issues?labels={name}&state=all"
                                      f"&since={urllib.parse.quote(since, safe=':')}"
                                      f"&per_page=100&page={page}")
            found += [{"number": issue["number"], "created_at": issue.get("created_at") or "",
                       "user": (issue.get("user") or {}).get("login")}
                      for issue in batch if "pull_request" not in issue]
            if len(batch) < 100:
                break
        return found

    def create(self, title: str, body: str, labels: list[str]) -> int:
        answer = self._call("POST", f"/repos/{self.repo}/issues",
                            {"title": title, "body": body, "labels": labels})
        return int(answer["number"])

    def comment(self, number: int, body: str) -> None:
        self._call("POST", f"/repos/{self.repo}/issues/{number}/comments", {"body": body})
