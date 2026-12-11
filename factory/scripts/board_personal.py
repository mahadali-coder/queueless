"""The board of a personal account, with the person's own `gh` sign-in and no stored token
(issue #407).

A fine-grained token cannot reach a project a person owns, so on a personal account CI has no
token for the board unless the person stores a classic one. Instead:
- `./factory-setup` and `make board` make the board with the person's `gh` (scope `project`);
- `make start` and `make next` move the issue's card to In progress with the same sign-in
  (`card_started`, best effort: a failure prints one line and never stops the work);
- Done comes from GitHub's built-in project workflows "Item closed" and "Pull request merged",
  on by default in a new project. The API can read them (`ProjectV2.workflows`) but not turn
  them on (its only workflow mutation deletes one), so a workflow that is off is named with the
  one page to click.
An organization's board is left as it was: `board.yml` moves its cards with BOARD_TOKEN.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

import agent_identity
import board
import config_file
from board_project import Board, BoardError
from board_setup import GhCli

DONE_WORKFLOWS = ("Item closed", "Pull request merged")
STARTED = "In progress"
OWNER_KIND = """
query OwnerKind($owner: String!) {
  repositoryOwner(login: $owner) { __typename }
}"""
WORKFLOWS = """
query ProjectWorkflows($owner: String!, $number: Int!) {
  repositoryOwner(login: $owner) {
    ... on ProjectV2Owner {
      projectV2(number: $number) { workflows(first: 50) { nodes { name enabled } } }
    }
  }
}"""
TOKEN_LINES = (
    "  A token for the board is optional on a personal account. Cards move with your own gh",
    "  sign-in, and closed issues go to Done by GitHub's built-in workflows. A classic token",
    "  (scopes repo and project) stored as the secret BOARD_TOKEN adds the CI moves (Ready,",
    "  Review, reopened) and the status comments: docs/guides/issues-and-board.md.",
)


class CardGh(GhCli):
    """The person's gh for a card move: it waits less, as `make start` should not hang on it."""

    TIMEOUT = 15


def project_url(owner: str, number: int | str, organization: bool = False) -> str:
    kind = "orgs" if organization else "users"
    return f"https://github.com/{kind}/{owner}/projects/{number}"


def workflows_off(gh: Any, owner: str, number: int) -> list[str]:
    """The Done workflows that are off or missing, read with the person's sign-in."""
    answer = gh.graphql(WORKFLOWS, {"owner": owner, "number": int(number)}) or {}
    project = (answer.get("repositoryOwner") or {}).get("projectV2") or {}
    nodes = (project.get("workflows") or {}).get("nodes") or []
    on = {node.get("name") for node in nodes if node and node.get("enabled")}
    return [name for name in DONE_WORKFLOWS if name not in on]


def workflow_line(owner: str, number: int | str, off: list[str]) -> str:
    """One line: the Done workflows are on, or the one place to turn them on."""
    if not off:
        return (f"  Done: GitHub's built-in workflows {' and '.join(DONE_WORKFLOWS)} are on; "
                "they need no token.")
    return (f"  Turn on {' and '.join(off)} at {project_url(owner, number)}/workflows "
            "(Edit, then Save and turn on workflow): closed issues then go to Done.")


def _owner_kind(gh: Any, owner: str) -> str:
    answer = gh.graphql(OWNER_KIND, {"owner": owner}) or {}
    return str((answer.get("repositoryOwner") or {}).get("__typename") or "")


def card_started(root: Path, issue: int, repo: str | None = None, gh: Any = None) -> str:
    """Moves the issue's card to In progress on a person's board, from no card, Backlog or Ready
    (the rule board.yml keeps). "moved", "left" (already past Ready), "none" (no board here, an
    organization's: CI moves it, or the owner's kind could not be read: then nothing is said, so
    an organization's board behaves as before) or "failed" (one line said why). It never
    raises."""
    config = config_file.read_config(Path(root) / ".factory" / "config.env")
    owner = config.get("BOARD_OWNER", "").strip()
    number = config.get("BOARD_PROJECT", "").strip()
    if not owner or not number.isdigit():
        return "none"
    repo = repo or agent_identity.origin_repo(Path(root))
    if not repo:
        return "none"
    gh = gh if gh is not None else CardGh()
    try:
        if _owner_kind(gh, owner) != "User":
            return "none"
    except (board.GhError, KeyError, ValueError, TypeError, AttributeError):
        return "none"
    try:
        cards = Board(gh, owner, int(number))
        if cards.column(repo, issue) not in board.NOT_STARTED:
            return "left"
        cards.move(repo, issue, STARTED)
    except (board.GhError, BoardError, KeyError, ValueError, TypeError, AttributeError) as error:
        print(f"board: the card of #{issue} was not moved ({error}); move it to {STARTED} on "
              f"{project_url(owner, number)}.", file=sys.stderr)
        return "failed"
    return "moved"


def main(argv: list[str] | None = None, gh: Any = None) -> int:
    """`board_personal.py card --issue <n>`, after `make start`'s push. Always 0: the work has
    started whatever the board says."""
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    card = sub.add_parser("card", help="move the issue's card to In progress on a person's board")
    card.add_argument("--issue", required=True, help="the issue's number")
    card.add_argument("--repo", default=".", help="the checkout (default: here)")
    args = parser.parse_args(argv)
    if not args.issue.isdigit():
        return 0
    if card_started(Path(args.repo), int(args.issue), gh=gh) == "moved":
        print(f"board: the card of #{args.issue} is In progress (moved with your own gh "
              "sign-in).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
