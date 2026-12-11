#!/usr/bin/env python3
"""A stand-in for GitHub and its `gh` command, for the set-up check of issue #422.

`./factory-setup --new` runs as on a person's machine (setup-check.yml, the job `person`), and
nothing is made on GitHub: the repositories are bare git repositories under
`$FAKE_GITHUB/repos/<owner>/<name>.git`, which git reaches through the fake `ssh` beside this
file (`git@github.com:<owner>/<name>.git`), and every `gh` call set-up, its stages and `make`
make is answered here from `$FAKE_GITHUB/state.json`. The board's GraphQL is the tests' own
FakeProjectGh (fake_gh.py). Each call is written to `$FAKE_GITHUB/calls.log`; a call this file
does not serve fails, with a line in `$FAKE_GITHUB/not-served.log`, so the job can show it.

The person is `dev-0422` (a personal account, so the board needs no token). There are no GitHub
Actions here: `gh run list` gives a finished, green run for a commit that a repository holds, and
`gh run watch` passes. The first CI run on GitHub is the one part of set-up this does not check.
Standard library only: it runs with the machine's python3.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parents[1] / "scripts")]

LOGIN = "dev-0422"
HOST = "github.com"
VERSION = "gh version 2.83.0 (the fake GitHub of the set-up check, factory/tests/person_setup)"
NOT_FOUND = "gh: Not Found (HTTP 404)"
# The options that take a value; any other `--x` is a flag.
VALUED = {"--repo", "-R", "--json", "-q", "--jq", "--method", "-X", "--title", "--body", "-b",
          "--color", "--description", "--workflow", "--commit", "--limit", "-L", "--state",
          "--input", "--add-assignee", "-h", "--hostname", "--interval", "-s", "--scopes",
          "--env", "-e"}
SCOPES = "'gist', 'project', 'read:org', 'repo', 'workflow'"


class Answer(Exception):
    """Ends a call: the exit code and what goes to the error output."""

    def __init__(self, code: int, error: str = "") -> None:
        super().__init__(error)
        self.code = code
        self.error = error


def home() -> Path:
    root = os.environ.get("FAKE_GITHUB")
    if not root:
        raise Answer(1, "fake gh: FAKE_GITHUB is not set")
    return Path(root)


def load() -> dict[str, Any]:
    path = home() / "state.json"
    state = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    state.setdefault("repos", {})
    state.setdefault("board", {"projects": [], "cards": {}, "workflows": None})
    return state


def save(state: dict[str, Any]) -> None:
    path = home() / "state.json"
    path.write_text(json.dumps(state, indent=1, sort_keys=True), encoding="utf-8")


def bare(repo: str) -> Path:
    return home() / "repos" / f"{repo}.git"


def parse(words: list[str]) -> tuple[list[str], dict[str, str], list[str]]:
    """(the words, the options and their values, what follows `--`)."""
    plain: list[str] = []
    options: dict[str, str] = {}
    rest: list[str] = []
    i = 0
    while i < len(words):
        word = words[i]
        if word == "--":
            rest = words[i + 1:]
            break
        if word.startswith("-") and len(word) > 1:
            name, _, value = word.partition("=")
            if value or "=" in word:
                options[name] = value
            elif name in VALUED and i + 1 < len(words):
                options[name] = words[i + 1]
                i += 1
            else:
                options[name] = ""
        else:
            plain.append(word)
        i += 1
    return plain, options, rest


def jq(data: Any, query: str) -> str:
    """The few `-q` forms set-up uses: `.a.b` and `.[].a`."""
    items = [data]
    for part in filter(None, re.split(r"\.(?![^\[]*\])", query.strip())):
        if part == "[]":
            items = [one for item in items for one in (item or [])]
            continue
        if part.startswith("[]"):
            items = [one for item in items for one in (item or [])]
            part = part[2:].lstrip(".")
            if not part:
                continue
        items = [item.get(part) if isinstance(item, dict) else None for item in items]
    return "".join(text(item) + "\n" for item in items)


def text(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "null"
    if isinstance(value, (dict, list)):
        return json.dumps(value)
    return str(value)


def show(data: Any, options: dict[str, str]) -> None:
    query = options.get("-q", options.get("--jq"))
    if query is not None:
        sys.stdout.write(jq(data, query))
        return
    if "--json" in options and isinstance(data, dict):
        fields = options["--json"].split(",")
        data = {key: data.get(key) for key in fields}
    if "--json" in options and isinstance(data, list):
        fields = options["--json"].split(",")
        data = [{key: item.get(key) for key in fields} for item in data]
    sys.stdout.write(json.dumps(data) + "\n")


def owner_type(owner: str) -> str:
    return "User" if owner == LOGIN else "Organization"


def repo_of(state: dict[str, Any], repo: str) -> dict[str, Any]:
    if not bare(repo).is_dir():
        raise Answer(1, f"GraphQL: Could not resolve to a Repository with the name '{repo}'. "
                        f"({NOT_FOUND})")
    return state["repos"].setdefault(repo, {"issues": [], "labels": [], "variables": {},
                                            "secrets": [], "delete_branch_on_merge": False})


def repo_json(state: dict[str, Any], repo: str) -> dict[str, Any]:
    owner, name = repo.split("/", 1)
    data = repo_of(state, repo)
    return {"name": name, "full_name": repo, "node_id": f"R_{name}", "visibility": "private",
            "owner": {"login": owner, "type": owner_type(owner), "node_id": f"O_{owner}"},
            "permissions": {"admin": owner == LOGIN},
            "delete_branch_on_merge": data["delete_branch_on_merge"],
            "deleteBranchOnMerge": data["delete_branch_on_merge"],
            "isEmpty": not git_refs(repo)}


def git_refs(repo: str) -> list[str]:
    done = subprocess.run(["git", "-C", str(bare(repo)), "for-each-ref", "--format=%(objectname)"],
                          capture_output=True, text=True, check=False)
    return done.stdout.split()


def holds(repo: str, sha: str) -> bool:
    for ref in git_refs(repo):
        if subprocess.run(["git", "-C", str(bare(repo)), "merge-base", "--is-ancestor", sha, ref],
                          capture_output=True, check=False).returncode == 0:
            return True
    return False


def which_repo(state: dict[str, Any], options: dict[str, str], plain: list[str] | None = None
               ) -> str:
    repo = options.get("--repo") or options.get("-R") or os.environ.get("GH_REPO") or \
        (plain[0] if plain else None) or state.get("default_repo")
    if not repo:
        raise Answer(1, "fake gh: no repository named, and no default (gh repo set-default)")
    return repo


# --- the commands


def auth(state: dict[str, Any], plain: list[str], options: dict[str, str]) -> None:
    if plain[:1] == ["status"]:
        sys.stdout.write(f"{HOST}\n  Logged in to {HOST} account {LOGIN} (keyring)\n"
                         "  - Active account: true\n  - Git operations protocol: ssh\n"
                         f"  - Token scopes: {SCOPES}\n")
        return
    if plain[:1] in (["setup-git"], ["refresh"]):
        return
    raise Answer(1, "fake gh: not served")


def config(state: dict[str, Any], plain: list[str], options: dict[str, str]) -> None:
    if plain == ["get", "git_protocol"]:
        sys.stdout.write("ssh\n")
        return
    raise Answer(1, "fake gh: not served")


def api(state: dict[str, Any], plain: list[str], options: dict[str, str]) -> None:
    path = plain[0].lstrip("/") if plain else ""
    if path == "user":
        show({"login": LOGIN, "name": "A Person", "email": None, "type": "User"}, options)
        return
    if path == "user/orgs":
        show([], options)
        return
    if path == "graphql":
        show({"data": graphql(state, json.loads(sys.stdin.read() or "{}"))}, options)
        return
    if path.startswith("orgs/"):
        raise Answer(1, NOT_FOUND)
    found = re.fullmatch(r"repos/([\w.-]+/[\w.-]+)(/.*)?", path)
    if not found:
        raise Answer(1, "fake gh: not served")
    repo, rest = found.group(1), found.group(2) or ""
    if rest == "":
        show(repo_json(state, repo), options)
    elif rest == "/actions/permissions":
        show({"enabled": True, "allowed_actions": "all"}, options)
    elif rest == "/actions/runners":
        show({"total_count": 0, "runners": []}, options)
    else:
        raise Answer(1, "fake gh: not served")


def graphql(state: dict[str, Any], body: dict[str, Any]) -> Any:
    """The board's queries, answered by the tests' FakeProjectGh over the saved projects."""
    from fake_gh import FakeProjectGh
    repo = state.get("default_repo") or f"{LOGIN}/project"
    owner = repo.split("/")[0]
    gh = FakeProjectGh(repo, owner_type=owner_type(owner))
    board = state["board"]
    gh.projects = board["projects"]
    gh.cards = {int(number): column for number, column in board["cards"].items()}
    if board["workflows"] is not None:
        gh.workflows = board["workflows"]
    answer = gh.graphql(body.get("query", ""), body.get("variables") or {})
    board.update(projects=gh.projects, workflows=gh.workflows,
                 cards={str(number): column for number, column in gh.cards.items()})
    return answer


def repo(state: dict[str, Any], plain: list[str], options: dict[str, str], rest: list[str]
         ) -> None:
    verb, args = (plain[0], plain[1:]) if plain else ("", [])
    if verb == "create":
        name = args[0] if "/" in args[0] else f"{LOGIN}/{args[0]}"
        if bare(name).exists():
            raise Answer(1, "GraphQL: Name already exists on this account (createRepository)")
        bare(name).parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare(name))], check=True)
        repo_of(state, name)
        sys.stdout.write(f"https://{HOST}/{name}\n")
    elif verb == "view":
        show(repo_json(state, which_repo(state, options, args)), options)
    elif verb == "set-default":
        if "--view" in options:
            if not state.get("default_repo"):
                raise Answer(1, "no default repository has been set")
            sys.stdout.write(f"{state['default_repo']}\n")
            return
        repo_of(state, args[0])
        state["default_repo"] = args[0]
    elif verb == "edit":
        data = repo_of(state, which_repo(state, options, args))
        if "--delete-branch-on-merge" in options:
            data["delete_branch_on_merge"] = True
    elif verb == "clone":
        name = args[0]
        target = args[1] if len(args) > 1 else name.split("/")[-1]
        repo_of(state, name)
        code = subprocess.run(["git", "clone", f"git@{HOST}:{name}.git", target, *rest],
                              check=False).returncode
        if code:
            raise Answer(code)
    else:
        raise Answer(1, "fake gh: not served")


def issue(state: dict[str, Any], plain: list[str], options: dict[str, str]) -> None:
    data = repo_of(state, which_repo(state, options))
    if plain[:1] == ["create"]:
        number = len(data["issues"]) + 1
        data["issues"].append({"number": number, "title": options.get("--title", ""),
                               "body": options.get("--body", ""), "state": "OPEN"})
        sys.stdout.write(f"https://{HOST}/{which_repo(state, options)}/issues/{number}\n")
    elif plain[:1] == ["list"]:
        show(data["issues"], options)
    elif plain[:1] == ["edit"] and len(plain) == 2 and set(options) <= {"--repo", "-R",
                                                                         "--add-assignee"} \
            and "--add-assignee" in options:
        found = [one for one in data["issues"] if str(one["number"]) == plain[1]]
        if not found:
            raise Answer(1, "GraphQL: Could not resolve to an issue with the number of "
                         f"{plain[1]}.")
        for login in options["--add-assignee"].split(","):
            login = LOGIN if login == "@me" else login
            assignees = found[0].setdefault("assignees", [])
            if {"login": login} not in assignees:
                assignees.append({"login": login})
        sys.stdout.write(f"https://{HOST}/{which_repo(state, options)}/issues/{plain[1]}\n")
    else:
        raise Answer(1, "fake gh: not served")


def label(state: dict[str, Any], plain: list[str], options: dict[str, str]) -> None:
    data = repo_of(state, which_repo(state, options))
    if plain[:1] == ["create"]:
        names = [one["name"] for one in data["labels"]]
        if plain[1] in names and "--force" not in options:
            raise Answer(1, f"label with name \"{plain[1]}\" already exists")
        data["labels"] = [one for one in data["labels"] if one["name"] != plain[1]]
        data["labels"].append({"name": plain[1], "color": options.get("--color", ""),
                               "description": options.get("--description", "")})
    elif plain[:1] == ["list"]:
        show(data["labels"], options)
    else:
        raise Answer(1, "fake gh: not served")


def variable(state: dict[str, Any], plain: list[str], options: dict[str, str]) -> None:
    data = repo_of(state, which_repo(state, options))
    verb, name = plain[0], (plain[1] if len(plain) > 1 else "")
    if verb == "get":
        if name not in data["variables"]:
            raise Answer(1, f"variable {name} was not found")
        sys.stdout.write(data["variables"][name] + "\n")
    elif verb == "set":
        data["variables"][name] = options.get("--body", options.get("-b", ""))
    elif verb == "delete":
        data["variables"].pop(name, None)
    else:
        raise Answer(1, "fake gh: not served")


def secret(state: dict[str, Any], plain: list[str], options: dict[str, str]) -> None:
    data = repo_of(state, which_repo(state, options))
    if plain[:1] == ["set"]:
        if not sys.stdin.isatty():
            sys.stdin.read()            # the value is read and never kept
        if plain[1] not in data["secrets"]:
            data["secrets"].append(plain[1])
    elif plain[:1] == ["list"]:
        if "--json" in options:
            show([{"name": name} for name in data["secrets"]], options)
        else:
            sys.stdout.write("".join(f"{name}\t2026-01-01T00:00:00Z\n"
                                     for name in data["secrets"]))
    else:
        raise Answer(1, "fake gh: not served")


def run(state: dict[str, Any], plain: list[str], options: dict[str, str]) -> None:
    repo_name = which_repo(state, options)
    if plain[:1] == ["list"]:
        sha = options.get("--commit", "")
        runs = [{"databaseId": 1, "status": "completed", "conclusion": "success",
                 "url": f"https://{HOST}/{repo_name}/actions/runs/1 (fake: no Actions here)"}] \
            if sha and holds(repo_name, sha) else []
        show(runs, options)
    elif plain[:1] == ["watch"]:
        return
    else:
        raise Answer(1, "fake gh: not served")


def main(argv: list[str]) -> int:
    if argv[:1] in (["--version"], ["version"]):
        sys.stdout.write(VERSION + "\n")
        return 0
    home().mkdir(parents=True, exist_ok=True)
    with (home() / "calls.log").open("a", encoding="utf-8") as log:
        log.write(" ".join(["gh", *argv]) + "\n")
    plain, options, rest = parse(argv[1:])
    commands = {"auth": auth, "config": config, "api": api, "issue": issue, "label": label,
                "variable": variable, "secret": secret, "run": run}
    try:
        state = load()
        group = argv[0] if argv else ""
        if group == "repo":
            repo(state, plain, options, rest)
        elif group in commands:
            commands[group](state, plain, options)
        else:
            raise Answer(1, "fake gh: not served")
        save(state)
    except Answer as answer:
        if answer.error:
            sys.stderr.write(answer.error + "\n")
        if "not served" in answer.error:
            with (home() / "not-served.log").open("a", encoding="utf-8") as log:
                log.write(" ".join(["gh", *argv]) + "\n")
        return answer.code
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
