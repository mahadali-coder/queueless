"""`make board`: make or find this repository's project board on GitHub (step P2-S52).

It runs once, on a person's machine, with the person's own `gh` sign-in (which needs the
`project` scope). It never runs `gh auth` beyond `status`: changing a sign-in is the person's.
Running it twice changes nothing. At the end it prints the two settings for
`.factory/config.env`, the secret `board.yml` needs and the one step the API cannot do.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections.abc import Callable
from typing import Any

import board
from board import Gh, GhError

COLUMNS = board.STATUSES
COLORS = ("GRAY", "BLUE", "YELLOW", "ORANGE", "GREEN")
REPO_NAME = re.compile(r"[\w.-]+/[\w.-]+")
SECRET = "BOARD_TOKEN"
PERMISSIONS = ("Projects: read and write", "Issues: read and write",
               "Pull requests: read and write", "Contents: read", "Actions: read",
               "Metadata: read")
ORG_TOKENS = "https://github.com/organizations/{org}/settings/personal-access-tokens"
Run = Callable[[list[str]], tuple[int, str]]

FIND = """
query ProjectsOfOwner($owner: String!, $title: String!, $after: String) {
  repositoryOwner(login: $owner) {
    ... on ProjectV2Owner {
      projectsV2(first: 100, after: $after, query: $title) {
        pageInfo { hasNextPage endCursor }
        nodes {
          id number title closed
          items(first: 1) { totalCount }
          repositories(first: 100) { nodes { nameWithOwner } }
          field(name: "Status") { ... on ProjectV2SingleSelectField { id options { id name } } }
        }
      }
    }
  }
}"""
CREATE = """
mutation($owner: ID!, $title: String!) {
  createProjectV2(input: {ownerId: $owner, title: $title}) {
    projectV2 { id number title }
  }
}"""
LINK = """
mutation($project: ID!, $repository: ID!) {
  linkProjectV2ToRepository(input: {projectId: $project, repositoryId: $repository}) {
    repository { id }
  }
}"""
STATUS_FIELD = """
query StatusField($project: ID!) {
  node(id: $project) {
    ... on ProjectV2 {
      field(name: "Status") { ... on ProjectV2SingleSelectField { id options { id name } } }
    }
  }
}"""
SET_OPTIONS = """
mutation($field: ID!, $options: [ProjectV2SingleSelectFieldOptionInput!]!) {
  updateProjectV2Field(input: {fieldId: $field, singleSelectOptions: $options}) {
    projectV2Field { ... on ProjectV2SingleSelectField { id } }
  }
}"""

class GhCli:
    """The `Gh` protocol over the person's own `gh`. The sign-in stays with `gh`: this program
    never sees a token. The request goes to `gh` on its standard input, not on a command line."""

    TIMEOUT = 60

    def _run(self, command: list[str], body: dict | None) -> Any:
        data = json.dumps(body) if body is not None else None
        try:
            done = subprocess.run(command, input=data, capture_output=True, text=True,
                                  check=False, timeout=self.TIMEOUT)
        except (OSError, subprocess.TimeoutExpired) as error:
            raise GhError(f"cannot run gh ({type(error).__name__})") from None
        if done.returncode != 0:
            raise GhError(f"gh answered with an error: {done.stderr.strip()[:300]}",
                          not_found="HTTP 404" in done.stderr)
        try:
            return json.loads(done.stdout) if done.stdout.strip() else None
        except ValueError:
            raise GhError("gh gave an answer that is not JSON") from None

    def api(self, path: str, method: str = "GET", fields: dict | None = None) -> Any:
        command = ["gh", "api", path.lstrip("/"), "--method", method]
        if fields is not None:
            command += ["--input", "-"]
        return self._run(command, fields)

    def graphql(self, query: str, variables: dict) -> Any:
        answer = self._run(["gh", "api", "graphql", "--input", "-"],
                           {"query": query, "variables": variables}) or {}
        if answer.get("errors"):
            kinds = sorted({str(e.get("type") or "error") for e in answer["errors"]})
            raise GhError(f"GitHub GraphQL answered with errors: {', '.join(kinds)}")
        return answer.get("data")


def run_command(command: list[str]) -> tuple[int, str]:
    try:
        done = subprocess.run(command, capture_output=True, text=True, check=False, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as error:
        return 127, type(error).__name__
    return done.returncode, done.stdout + done.stderr


def has_scope(text: str, scope: str) -> bool:
    """`Token scopes: 'gist', 'project', 'repo'`. `read:project` is not enough for `project`.
    With several accounts signed in, only the active one's scopes count (it is the one `gh`
    uses)."""
    blocks = re.split(r"\n(?=\s*\S*\s*Logged in to )", text)
    active = [b for b in blocks if re.search(r"Active account:\s*true", b, re.IGNORECASE)]
    pattern = rf"(?<![\w:-]){re.escape(scope)}(?![\w:-])"
    return any("scopes" in line.lower() and re.search(pattern, line)
               for block in (active or [text]) for line in block.splitlines())


def has_project_scope(text: str) -> bool:
    return has_scope(text, "project")


def option_inputs(old: list[dict] | None = None) -> list[dict]:
    """The five columns. An `old` option of the same name (any case) keeps its id, so GitHub's
    built-in workflows that set it (Done) still point at it (issue #407)."""
    ids = {str(one.get("name", "")).lower(): one.get("id") for one in old or []}
    inputs = []
    for name, color in zip(COLUMNS, COLORS, strict=True):
        one: dict[str, Any] = {"name": name, "color": color, "description": ""}
        if ids.get(name.lower()):
            one["id"] = ids[name.lower()]
        inputs.append(one)
    return inputs


def _say(text: str = "") -> None:
    print(text, flush=True)


def find_project(gh: Gh, owner: str, title: str) -> dict | None:
    """The open project titled exactly `title`, or None. Reads every page. A closed one with
    the same title stops the run: it is not reused and not shadowed by a second board."""
    closed = None
    after = None
    while True:
        answer = gh.graphql(FIND, {"owner": owner, "title": title, "after": after}) or {}
        page = (answer.get("repositoryOwner") or {}).get("projectsV2") or {}
        for node in page.get("nodes") or []:
            if node and node.get("title") == title:
                if not node.get("closed"):
                    return node
                closed = node
        info = page.get("pageInfo") or {}
        if not info.get("hasNextPage"):
            break
        after = info["endCursor"]
    if closed:
        raise GhError(f"the project {title!r} (number {closed['number']}) is closed. Reopen it "
                      "on GitHub (project settings), or rename or delete it, then run this "
                      "again.")
    return None


def set_up(gh: Gh, repo: str, keep_ids: bool | None = None) -> dict:
    """Makes or finds the project, its five columns and its link. Returns the owner, the
    project's number, whether the owner is an organization and whether the columns were
    replaced. `keep_ids`: same-named options keep their ids; by default only on a personal
    account's board, where GitHub's built-in Done workflow moves the cards (issue #407)."""
    info = gh.api(f"repos/{repo}") or {}
    owner = info["owner"]["login"]
    result = {"owner": owner, "organization": info["owner"].get("type") == "Organization",
              "replaced": False}
    if keep_ids is None:
        keep_ids = not result["organization"]
    title = info["name"]
    project = find_project(gh, owner, title)
    if project is None:
        made = gh.graphql(CREATE, {"owner": info["owner"]["node_id"], "title": title})
        project = {**made["createProjectV2"]["projectV2"], "repositories": {"nodes": []}}
        _say(f"made the project {title!r} (number {project['number']}) for {owner}")
    else:
        _say(f"found the project {title!r} (number {project['number']}) of {owner}")

    linked = [one["nameWithOwner"] for one in (project.get("repositories") or {}).get("nodes")
              or [] if one]
    if repo not in linked:
        gh.graphql(LINK, {"project": project["id"], "repository": info["node_id"]})
        _say(f"linked the project to {repo}")
    else:
        _say(f"already linked to {repo}")

    field = project.get("field")
    if field is None:
        field = ((gh.graphql(STATUS_FIELD, {"project": project["id"]}) or {}).get("node")
                 or {}).get("field")
    if not field:
        raise GhError("the project has no Status field")
    if [one["name"] for one in field["options"]] == list(COLUMNS):
        _say("the Status field already has the five columns; left alone")
        return {**result, "number": int(project["number"])}
    cards = int((project.get("items") or {}).get("totalCount") or 0)
    if cards:
        names = ", ".join(one["name"] for one in field["options"])
        raise GhError(f"the Status field has the columns {names}, not the five, and the project "
                      f"has {cards} cards. Replacing the columns would clear every card's "
                      "Status, so nothing was changed. Change the columns by hand "
                      f"(board > Status field > Edit) to {', '.join(COLUMNS)}, or move the "
                      "cards away, then run this again.")
    try:
        gh.graphql(SET_OPTIONS, {"field": field["id"],
                                 "options": option_inputs(field["options"] if keep_ids
                                                          else None)})
    except GhError as error:
        raise GhError(f"could not set the Status columns ({error}). Nothing else was changed. "
                      "Run this again.") from None
    _say("set the Status columns: " + ", ".join(COLUMNS))
    return {**result, "number": int(project["number"]), "replaced": True}


def permission_lines(owner: str, organization: bool) -> list[str]:
    """GitHub lists Projects under "Organization permissions" (or "Account permissions"),
    further down the page than the repository ones. An organization shows that section only
    when it allows fine-grained tokens. `make board` and `./factory-setup` both print this."""
    projects, *repository = PERMISSIONS
    kind = "Organization" if organization else "Account"
    lines = ["  Repository permissions: " + "; ".join(repository) + ".",
             f"  {kind} permissions (further down the page): {projects}."]
    if organization:
        lines.append("  If there is no Organization permissions section, the organization does "
                     "not allow fine-grained tokens yet: an owner allows them at "
                     f"{ORG_TOKENS.format(org=owner)}.")
    return lines


def _personal_report(gh: Gh, owner: str, number: int) -> None:
    """A person's board needs no token (issue #407): the Done workflows and the optional one."""
    import board_personal
    _say(f"The board: {board_personal.project_url(owner, number)}")
    try:
        _say(board_personal.workflow_line(owner, number,
                                          board_personal.workflows_off(gh, owner, number)))
    except GhError as error:
        _say(f"  The built-in workflows could not be read ({error}).")
    for line in board_personal.TOKEN_LINES:
        _say(line)


def report(done: dict, repo: str, gh: Gh | None = None) -> None:
    owner, number = done["owner"], done["number"]
    _say()
    _say("Paste these two lines into .factory/config.env (and commit them):")
    _say(f"  BOARD_OWNER={owner}")
    _say(f"  BOARD_PROJECT={number}")
    _say()
    if not done["organization"] and gh is not None:
        _personal_report(gh, owner, number)
        return
    _say(f"Make a fine-grained personal token and keep it as the secret {SECRET}.")
    _say(f"  Owner of the resource: {owner}. Repository access: only {repo}.")
    for line in permission_lines(owner, done["organization"]):
        _say(line)
    _say("  Then store it. Paste the token at the prompt, never on the command line:")
    _say(f"  gh secret set {SECRET} --repo {repo}")
    _say("  With GitHub Pro or Team, or a public repository, keep it in an environment instead,")
    _say("  that only the default branch may use (see docs/guides/issues-and-board.md):")
    _say(f"  gh secret set {SECRET} --env board --repo {repo}")
    _say(f"  gh variable set BOARD_ENVIRONMENT --repo {repo}   (type: board)")
    _say()
    _say("Closed issues move to Done by the board workflow.")


def main(argv: list[str] | None = None, gh: Gh | None = None, run: Run = run_command) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", help="owner/name; default: the repository of this folder")
    args = parser.parse_args(argv)

    code, text = run(["gh", "auth", "status"])
    if code != 0:
        _say("board: gh is not signed in. Sign in with "
             "`gh auth login -s workflow,project`, then run this again.")
        return 1
    if not any("scopes" in line.lower() for line in text.splitlines()):
        _say("board: could not read the sign-in's scopes; if you use GH_TOKEN, unset it or "
             "make sure it can manage projects (then run this again).")
        return 1
    if not has_project_scope(text):
        _say("board: the gh sign-in lacks the `project` scope. Run this, then try again:")
        _say("  gh auth refresh -s project")
        return 1

    repo = args.repo
    if repo and not REPO_NAME.fullmatch(repo):
        _say("board: --repo must look like <owner>/<name>.")
        return 1
    if not repo:
        code, text = run(["gh", "repo", "view", "--json", "nameWithOwner", "-q",
                          ".nameWithOwner"])
        repo = text.strip()
        if code != 0 or not REPO_NAME.fullmatch(repo):
            _say("board: cannot tell which repository this is. Pass --repo <owner>/<name>.")
            return 1
    try:
        gh = gh or GhCli()
        done = set_up(gh, repo)
    except GhError as error:
        _say(f"board: {error}")
        return 1
    except KeyError as error:
        _say(f"board: GitHub's answer had no {error}; nothing more was changed.")
        return 1
    except ValueError:
        _say("board: GitHub's answer was not understood; run this again.")
        return 1
    report(done, repo, gh)
    return 0


if __name__ == "__main__":
    sys.exit(main())
