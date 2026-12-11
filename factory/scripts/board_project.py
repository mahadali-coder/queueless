"""The board's project on GitHub: a card's column, read and set through GraphQL (step P2-S50).

The project's `Status` field and its option IDs are read once per run, by name. No ID is
written down anywhere.
"""
from __future__ import annotations

from typing import Any

PROJECT_QUERY = """
query($owner: String!, $number: Int!) {
  repositoryOwner(login: $owner) {
    ... on ProjectV2Owner {
      projectV2(number: $number) {
        id
        field(name: "Status") { ... on ProjectV2SingleSelectField { id options { id name } } }
      }
    }
  }
}"""

ITEM_QUERY = """
query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) {
    issue(number: $number) {
      id
      projectItems(first: 50) {
        nodes {
          id
          project { id }
          fieldValueByName(name: "Status") { ... on ProjectV2ItemFieldSingleSelectValue { name } }
        }
      }
    }
  }
}"""

ADD_ITEM = """
mutation($project: ID!, $content: ID!) {
  addProjectV2ItemById(input: {projectId: $project, contentId: $content}) { item { id } }
}"""

SET_STATUS = """
mutation($project: ID!, $item: ID!, $field: ID!, $option: String!) {
  updateProjectV2ItemFieldValue(input: {projectId: $project, itemId: $item, fieldId: $field,
                                        value: {singleSelectOptionId: $option}}) {
    projectV2Item { id }
  }
}"""


class BoardError(Exception):
    """The project or its Status field is not what the board needs."""


class Board:
    """One project (`owner`'s project number `number`) and the cards of one run."""

    def __init__(self, gh: Any, owner: str, number: int) -> None:
        self._gh = gh
        answer = gh.graphql(PROJECT_QUERY, {"owner": owner, "number": number}) or {}
        project = (answer.get("repositoryOwner") or {}).get("projectV2")
        if not project:
            raise BoardError(f"project {number} of {owner} not found")
        field = project.get("field") or {}
        if not field.get("options"):
            raise BoardError(f"project {number} has no Status field with options")
        self.project = project["id"]
        self.field = field["id"]
        self.options = {option["name"]: option["id"] for option in field["options"]}
        self._cards: dict[tuple[str, int], tuple[str, str | None, str | None]] = {}

    def _card(self, repo: str, issue: int) -> tuple[str, str | None, str | None]:
        """(the issue's node ID, its item ID on this project or None, its column or None)."""
        key = (repo, issue)
        if key not in self._cards:
            owner, name = repo.split("/", 1)
            answer = self._gh.graphql(ITEM_QUERY, {"owner": owner, "name": name,
                                                   "number": issue}) or {}
            node = (answer.get("repository") or {}).get("issue") or {}
            if not node:
                raise BoardError(f"issue #{issue} not found")
            item, column = None, None
            for one in (node.get("projectItems") or {}).get("nodes") or []:
                if (one.get("project") or {}).get("id") == self.project:
                    item = one["id"]
                    column = (one.get("fieldValueByName") or {}).get("name")
            self._cards[key] = (node["id"], item, column)
        return self._cards[key]

    def column(self, repo: str, issue: int) -> str | None:
        """The card's column, or None (no card, or no column set)."""
        return self._card(repo, issue)[2]

    def on_board(self, repo: str, issue: int) -> bool:
        """Whether the issue has a card on this project (with or without a column)."""
        return self._card(repo, issue)[1] is not None

    def move(self, repo: str, issue: int, column: str) -> None:
        """Puts the issue's card in `column`, adding the card first when there is none."""
        if column not in self.options:
            raise BoardError(f"the Status field has no option {column!r}")
        node, item, _ = self._card(repo, issue)
        if item is None:
            added = self._gh.graphql(ADD_ITEM, {"project": self.project, "content": node})
            item = added["addProjectV2ItemById"]["item"]["id"]
        self._gh.graphql(SET_STATUS, {"project": self.project, "item": item,
                                      "field": self.field, "option": self.options[column]})
        self._cards[(repo, issue)] = (node, item, column)
