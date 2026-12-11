"""A small stand-in for GitHub, for the board's tests: it records every call and serves canned
issues, comments, project items, pull request files, commits and check runs."""
from __future__ import annotations

import re
from typing import Any

import board

COLUMNS = ("Backlog", "Ready", "In progress", "Review", "Done")


class FakeGh:
    def __init__(self, repo: str = "example-org/widgets", me: str = "board-bot") -> None:
        self.repo = repo
        self.me = me
        self.calls: list[tuple[str, str, str, Any]] = []
        self.issues: dict[int, dict] = {}
        self.parents: dict[int, int] = {}
        self.comments: dict[int, list[dict]] = {}
        self.status: dict[int, str | None] = {}    # an issue with a card: its column
        self.files: dict[int, list[dict]] = {}
        self.commits: dict[int, list[dict]] = {}
        self.workflow_runs: dict[str, list[dict]] = {}
        self.pulls: dict[int, dict] = {}
        self.branches: list[str] = []              # branch names on origin
        self.options = {name: f"opt-{i}" for i, name in enumerate(COLUMNS)}
        self.owner_type = "Organization"           # the board owner's kind (issue #407)
        self._next = 1000

    # Set-up helpers for tests.
    def issue(self, number: int, column: str | None = None, parent: int | None = None,
              state: str = "open") -> None:
        self.issues[number] = {"number": number, "state": state}
        if column is not None:
            self.status[number] = column
        if parent is not None:
            self.parents[number] = parent

    def comment(self, number: int, body: str, login: str | None = None) -> dict:
        self._next += 1
        item = {"id": self._next, "body": body, "user": {"login": login or self.me}}
        self.comments.setdefault(number, []).append(item)
        return item

    def writes(self) -> list[tuple[str, str, str, Any]]:
        return [call for call in self.calls
                if (call[0] == "api" and call[1] in ("POST", "PATCH", "DELETE"))
                or (call[0] == "graphql" and "mutation" in call[2])]

    # The Gh protocol.
    def api(self, path: str, method: str = "GET", fields: dict | None = None) -> Any:
        self.calls.append(("api", method, path, fields))
        where, _, query = path.partition("?")
        params = dict(part.split("=", 1) for part in query.split("&") if "=" in part)
        if where == "user":
            return {"login": self.me}
        prefix = f"repos/{self.repo}/"
        assert where.startswith(prefix), where
        rest = where[len(prefix):]
        answer = self._route(rest, method, fields or {}, params)
        if isinstance(answer, list) and "per_page" in params:
            size, page = int(params["per_page"]), int(params.get("page", "1"))
            answer = answer[(page - 1) * size:page * size]
        return answer

    def _route(self, rest: str, method: str, fields: dict, params: dict) -> Any:
        if m := re.fullmatch(r"issues/comments/(\d+)", rest):
            for items in self.comments.values():
                for item in items:
                    if item["id"] == int(m.group(1)):
                        item["body"] = fields["body"]
                        return item
            raise board.GhError("not found", not_found=True)
        if m := re.fullmatch(r"issues/(\d+)/comments", rest):
            number = int(m.group(1))
            if method == "POST":
                return self.comment(number, fields["body"])
            return list(self.comments.get(number, []))
        if m := re.fullmatch(r"issues/(\d+)/parent", rest):
            number = int(m.group(1))
            if number not in self.parents:
                raise board.GhError("not found", not_found=True)
            top = self.parents[number]
            return {"number": top, "state": self.issues.get(top, {}).get("state", "open"),
                    "repository_url": f"https://api.github.com/repos/{self.repo}"}
        if m := re.fullmatch(r"issues/(\d+)/sub_issues", rest):
            number = int(m.group(1))
            return [{"number": child, "repository_url": f"https://api.github.com/repos/{self.repo}"}
                    for child, parent in sorted(self.parents.items()) if parent == number]
        if m := re.fullmatch(r"issues/(\d+)", rest):
            item = self.issues.setdefault(int(m.group(1)), {"number": int(m.group(1)),
                                                             "state": "open"})
            if method == "PATCH":
                item.update(fields)
            return item
        if m := re.fullmatch(r"pulls/(\d+)/files", rest):
            return self.files.get(int(m.group(1)), [])
        if m := re.fullmatch(r"pulls/(\d+)/commits", rest):
            return self.commits.get(int(m.group(1)), [])
        if m := re.fullmatch(r"pulls/(\d+)", rest):
            if int(m.group(1)) not in self.pulls:
                raise board.GhError("not found", not_found=True)
            return self.pulls[int(m.group(1))]
        if m := re.fullmatch(r"git/matching-refs/heads/(.*)", rest):
            return [{"ref": f"refs/heads/{b}"} for b in self.branches if b.startswith(m.group(1))]
        if rest == "pulls":
            branch = params.get("head", "").split(":", 1)[-1]
            return [pull for pull in self.pulls.values() if pull["head"]["ref"] == branch]
        if rest == "actions/workflows/factory-check.yml/runs":
            runs = self.workflow_runs.get(params.get("head_sha", ""), [])
            return {"total_count": len(runs), "workflow_runs": runs}
        raise AssertionError(f"FakeGh has no route for {method} {rest}")

    def graphql(self, query: str, variables: dict) -> Any:
        self.calls.append(("graphql", "POST", query, variables))
        if "OwnerKind" in query:
            return {"repositoryOwner": {"__typename": self.owner_type}}
        if "addProjectV2ItemById" in query:
            number = int(variables["content"].removeprefix("I_"))
            self.status.setdefault(number, None)
            return {"addProjectV2ItemById": {"item": {"id": f"ITEM_{number}"}}}
        if "updateProjectV2ItemFieldValue" in query:
            number = int(variables["item"].removeprefix("ITEM_"))
            names = {value: key for key, value in self.options.items()}
            self.status[number] = names[variables["option"]]
            return {"updateProjectV2ItemFieldValue": {"projectV2Item": {"id": variables["item"]}}}
        if "ProjectV2Owner" in query:
            options = [{"id": v, "name": k} for k, v in self.options.items()]
            return {"repositoryOwner": {"projectV2": {"id": "PROJECT", "field": {
                "id": "FIELD", "options": options}}}}
        if "projectItems" in query:
            number = variables["number"]
            nodes = []
            if number in self.status:
                column = self.status[number]
                nodes.append({"id": f"ITEM_{number}", "project": {"id": "PROJECT"},
                              "fieldValueByName": {"name": column} if column else None})
            nodes.append({"id": "OTHER", "project": {"id": "OTHER-PROJECT"},
                          "fieldValueByName": {"name": "Done"}})
            return {"repository": {"issue": {"id": f"I_{number}",
                                              "projectItems": {"nodes": nodes}}}}
        raise AssertionError("FakeGh has no answer for this query")


class FakeProjectGh:
    """A stand-in for one owner's projects, for `make board`'s tests: an organization's, or a
    person's (`owner_type="User"`, issue #407), with the built-in workflows and the cards."""

    def __init__(self, repo: str = "example-org/widgets", refuse_options: bool = False,
                 owner_type: str = "Organization") -> None:
        self.owner, self.name = repo.split("/")
        self.refuse_options = refuse_options
        self.owner_type = owner_type
        self.calls: list[tuple[str, str, str, Any]] = []
        self.projects: list[dict] = []
        # A new project's default workflows: these two are on (GitHub's docs).
        self.workflows = {"Item closed": True, "Pull request merged": True,
                          "Item added to project": False, "Auto-add to project": False}
        self.cards: dict[int, str | None] = {}     # issue number: its column

    def writes(self) -> list[tuple[str, str, str, Any]]:
        return [call for call in self.calls if "mutation" in call[2]]

    def make_project(self, title: str, options: tuple[str, ...]) -> dict:
        number = len(self.projects) + 1
        project = {"id": f"P{number}", "number": number, "title": title, "closed": False,
                   "repos": [], "options": list(options),
                   "ids": [f"o{i}" for i in range(len(options))]}
        self.projects.append(project)
        return project

    def _status(self, project: dict) -> dict:
        return {"id": f"F{project['number']}", "options": [
            {"id": one, "name": name} for one, name in zip(project["ids"], project["options"],
                                                           strict=True)]}

    def _cards(self, query: str, variables: dict) -> Any:
        project = self.projects[-1]
        names = dict(zip(project["ids"], project["options"], strict=True))
        if "addProjectV2ItemById" in query:
            number = int(variables["content"].removeprefix("I_"))
            self.cards.setdefault(number, None)
            return {"addProjectV2ItemById": {"item": {"id": f"ITEM_{number}"}}}
        if "updateProjectV2ItemFieldValue" in query:
            self.cards[int(variables["item"].removeprefix("ITEM_"))] = names[variables["option"]]
            return {"updateProjectV2ItemFieldValue": {"projectV2Item": {"id": variables["item"]}}}
        if "projectItems" in query:
            number = variables["number"]
            nodes = [{"id": f"ITEM_{number}", "project": {"id": project["id"]},
                      "fieldValueByName": {"name": self.cards[number]}
                      if self.cards[number] else None}] if number in self.cards else []
            return {"repository": {"issue": {"id": f"I_{number}",
                                              "projectItems": {"nodes": nodes}}}}
        return {"repositoryOwner": {"projectV2": {"id": project["id"],
                                                  "field": self._status(project)}}}

    def api(self, path: str, method: str = "GET", fields: dict | None = None) -> Any:
        self.calls.append(("api", method, path, fields))
        assert path == f"repos/{self.owner}/{self.name}" and method == "GET", path
        return {"name": self.name, "full_name": f"{self.owner}/{self.name}", "node_id": "REPO",
                "owner": {"login": self.owner, "node_id": "OWNER", "type": self.owner_type}}

    def graphql(self, query: str, variables: dict) -> Any:
        self.calls.append(("graphql", "POST", query, variables))
        if "ProjectsOfOwner" in query:
            hits = [p for p in self.projects if variables["title"] in p["title"]]
            start = int(variables.get("after") or 0)
            page = hits[start:start + 100]
            more = start + 100 < len(hits)
            nodes = [{"id": p["id"], "number": p["number"], "title": p["title"],
                      "closed": p["closed"], "field": self._status(p),
                      "items": {"totalCount": p.get("items", 0)},
                      "repositories": {"nodes": [{"nameWithOwner": r} for r in p["repos"]]}}
                     for p in page]
            return {"repositoryOwner": {"projectsV2": {
                "nodes": nodes,
                "pageInfo": {"hasNextPage": more, "endCursor": str(start + 100)}}}}
        if "OwnerKind" in query:
            return {"repositoryOwner": {"__typename": self.owner_type}}
        if "ProjectWorkflows" in query:
            nodes = [{"name": name, "enabled": on} for name, on in self.workflows.items()]
            return {"repositoryOwner": {"projectV2": {"workflows": {"nodes": nodes}}}}
        if any(word in query for word in ("addProjectV2ItemById", "ItemFieldValue",
                                           "projectItems", "projectV2(number")):
            return self._cards(query, variables)
        if "createProjectV2Field" in query:
            raise AssertionError("no Stage field is ever made")
        if "createProjectV2(" in query:
            project = self.make_project(variables["title"], ("Todo", "In Progress", "Done"))
            return {"createProjectV2": {"projectV2": {
                "id": project["id"], "number": project["number"], "title": project["title"]}}}
        if "linkProjectV2ToRepository" in query:
            next(p for p in self.projects if p["id"] == variables["project"]
                 )["repos"].append(f"{self.owner}/{self.name}")
            return {"linkProjectV2ToRepository": {"repository": {"id": "REPO"}}}
        if "updateProjectV2Field" in query:
            if self.refuse_options:
                raise board.GhError("timed out")
            for p in self.projects:
                if f"F{p['number']}" == variables["field"]:
                    p["options"] = [o["name"] for o in variables["options"]]
                    p["ids"] = [o.get("id") or f"new{i}"
                                for i, o in enumerate(variables["options"])]
            return {"updateProjectV2Field": {}}
        if "StatusField" in query:
            project = next(p for p in self.projects if p["id"] == variables["project"])
            return {"node": {"field": self._status(project)}}
        raise AssertionError("FakeProjectGh has no answer for this query")
