"""The closing summary of path 1: what is done, what waits for a person, what is not set yet,
and what to do next. At most one screen."""
from __future__ import annotations

import ai_tool
import board_setup
import local_models

TOKEN_PAGE = "https://github.com/settings/personal-access-tokens/new"
DOCS = ("docs/architecture.md", "docs/developer-guide.md", "docs/user-guide.md")
BACKLOG = "#292"
# #371: the specs a new project starts with are the starter's; make specs-init writes its own.
SPECS_WORDS = "specs are the starter's: make specs-init"
# #404: the defaults set-up took instead of asking, each with how to change it: the first lines
# of the block, before what is not set yet.
NOT_YET = "Defaults, and what is not set yet:"
EXAMPLE_DEFAULT = ("  Example module: kept as a reference; make remove-example removes it when "
                   "your first feature is in.")
OWNERS_DEFAULT = "Owners: {handle} (edit CODEOWNERS)"
LICENCE_DEFAULT = "Licence: all rights reserved, held by {holder} (edit LICENSE)"
RUNNER_DEFAULT = "CI runner: GitHub's (./factory-setup --add runner for your own)"
REVIEW_DEFAULT = "Spec review: off for now (./factory-setup --ai)"
WIDTH = 120          # the longest line of the summary
# #440: the first CI run failed only on advisories published after the starter release.
CI_ADVISORIES = "ci_advisories"
ADVISORIES_FIRST = ("Set up, but CI is red: the package audit fails on security advisories "
                    "published after the starter release (issue #{number}).")
ADVISORIES_WAITING = ("  First: issue #{number}. Update each package it lists, or accept it with a "
                      "reason in factory/osv-scanner.toml.")
# Which history the first commit has, and how the project takes a newer starter.
HISTORY_WORDS = {"fresh": "a fresh history", "kept": "on the starter's history"}
HISTORY_LINES = {
    "fresh": "  Updates to a newer starter: factory/install --upgrade, see docs/guides/upgrade.md. "
             f"Other set-up paths: issue {BACKLOG}.",
    "kept": "  Updates to a newer starter: git merge from the starter, see docs/guides/upgrade.md. "
            f"Other set-up paths: issue {BACKLOG}.",
}


def renew_lines(repo: str, indent: str = "  ") -> list[str]:
    """How to replace the board token by hand: a new token, then the secret."""
    return [
        f"{indent}Make a new token at {TOKEN_PAGE} (same owner, repository and "
        "permissions),",
        f"{indent}then run: gh secret set {board_setup.SECRET} --repo {repo}   "
        "(gh asks for the value)",
    ]


MODE_NAMES = {"frontier": "Frontier only", "hybrid": "Hybrid", "local": "Full local"}
WHERE_WORDS = {"ci": "in CI", "machine": "on this machine", "off": "nowhere (off)"}


def _tool(values: dict[str, str]) -> ai_tool.Tool:
    """The person's AI tool the Models stage recorded (#383); Claude Code when it did not run."""
    return ai_tool.TOOLS.get(values.get("ai_tool", ""), ai_tool.TOOLS[ai_tool.DEFAULT])


def _claude_code(values: dict[str, str]) -> bool:
    return _tool(values).value == ai_tool.DEFAULT


def models_line(values: dict[str, str]) -> str | None:
    """One line: the mode, the model that builds and where the spec review runs."""
    profile = values.get("models")
    if not profile:
        return None
    built = values.get("next_model", "")
    gateway = ", via make gateway" if _claude_code(values) else ""
    builds = ("the T4 model" if not built else
              f"your hosted model ({built}{gateway})"
              if built in local_models.ROLES else built)
    where = WHERE_WORDS.get(values.get("review_where", "ci"), "in CI")
    review = ("spec review and drift check in CI" if values.get("spec_review") == "yes"
              else f"spec review {where}")
    return f"  Models: {MODE_NAMES.get(profile, profile)}; make next builds on {builds}; {review}."


def summary_lines(values: dict[str, str]) -> list[str]:
    repo = values.get("repo") or "<owner/name>"
    history = "kept" if values.get("history") == "kept" else "fresh"
    personal = values.get("owner_type") == "User"
    visibility = f" ({values['visibility']})" if values.get("visibility") else ""
    release = f", from {values['release']}" if values.get("release") else ""
    advisories = values.get(CI_ADVISORIES)
    runner = ", on your own runner (CI_RUNNER)," if values.get("ci_runner") == "self-hosted" else ""
    done = [
        f"  The project {values.get('name', '')} on GitHub: {repo}{visibility}, with the set-up "
        f"issue #{values.get('issue', '?')}.",
        f"  The first commit ({HISTORY_WORDS[history]}{release}) is on main and its first CI run"
        + runner + " passed." if not advisories else
        f"  The first commit ({HISTORY_WORDS[history]}{release}) is on main.",
        "  The labels and the board are made; on a personal account cards move with your own gh "
        "sign-in and no token is stored." if personal else
        f"  The labels and the board are made; the token (BOARD_TOKEN) expires "
        f"{values['token_expires']}: renew it a week before (Board stage)."
        if values.get("token_expires") else
        "  The labels are made, the board is made and the token you made is stored (BOARD_TOKEN).",
    ]
    if advisories:
        done.insert(2, f"  Its first CI run{runner} failed, only on the package audit: see issue "
                       f"#{advisories}.")
    models = models_line(values)
    if models:
        done.append(models)
    if values.get("spec_review") == "yes" and not models:     # else the Models line says so
        done.append("  The spec review in CI and the weekly drift check are on "
                    "(SPEC_REVIEW_ENABLED, DRIFT_ENABLED and the checker model's secrets).")
    waiting = [ADVISORIES_WAITING.format(number=advisories)] if advisories else []
    waiting.append(f"  Fill in {DOCS[0]}, {DOCS[1]}, {DOCS[2]}; {SPECS_WORDS}.")
    not_yet = []
    if values.get("licence") == "later":
        not_yet.append("  The licence: later. LICENSE grants no licence yet.")
    not_yet += [
        "  QUEUE_RISKS, INFRA_COSTS_FILE: at their defaults. REPORT_DIR, LOG_ARCHIVE_DIR: per "
        "machine, outside the repository.",
        "  CHANGELOG.md keeps the starter's released sections: your first release takes a "
        "version above them.",
    ]
    if values.get("keep_kit"):
        not_yet.append("  Production: the kit is kept; see deploy/README.md. The watch of "
                       "production (WATCH_ENABLED) is off until the host runs.")
    not_yet.append(HISTORY_LINES[history])
    not_yet.append(f"  Teammates: gh repo clone {repo}, then ./install.sh and ./factory-setup --ai "
                   "on their machine.")
    first = ADVISORIES_FIRST.format(number=advisories) if advisories else "All set."
    return [first, "Done:", *done, "", "Waiting for you:", *waiting, "", NOT_YET,
            *default_lines(values), *not_yet, "", "Next:", *next_lines(values)]


def default_lines(values: dict[str, str]) -> list[str]:
    """#404: each default set-up took instead of a question, and how to change it. Two that fit
    in WIDTH share a line (the one-screen limit)."""
    items = []
    if values.get("owners_default") and values.get("owner_handle"):
        items.append(OWNERS_DEFAULT.format(handle=values["owner_handle"]))
    if values.get("licence_holder"):
        items.append(LICENCE_DEFAULT.format(holder=values["licence_holder"]))
    if values.get("ci_runner") != "self-hosted":
        items.append(RUNNER_DEFAULT)
    if values.get("spec_review") not in ("yes", "machine") and \
            values.get("review_where") != "machine":
        items.append(REVIEW_DEFAULT)
    groups: list[list[str]] = []
    for item in items:
        # "  a; b.": the indent, the two, "; " and the full stop
        if groups and len(groups[-1]) == 1 and len(groups[-1][0]) + len(item) + 5 <= WIDTH:
            groups[-1].append(item[0].lower() + item[1:])
        else:
            groups.append([item])
    lines = [EXAMPLE_DEFAULT] if values.get("keep_example") == "yes" else []
    return lines + ["  " + "; ".join(group) + "." for group in groups]


def next_lines(values: dict[str, str]) -> list[str]:
    """What to do next: one line on the idea and the issue, then the next 2-3 commands (make
    gateway only where make next builds on the model you host). The sign-in and the gateway
    were said at the Models stage; the commands keep the gateway (one screen, #371)."""
    hosted = values.get("next_model", "") in local_models.ROLES and _claude_code(values)
    lines = ['  Tell the agent your idea and say "make it an issue"; approve it: "I approve #<n>". '
             'Then run:']
    lines.append("    make doctor        checks this machine" +
                 (f" (and sign in: {_tool(values).sign_in_short})"
                  if values.get("sign_in") == "later"
                  else ""))
    if hosted:
        lines.append("    make gateway       starts the gateway to the model you host")
    lines.append("    make next N=<n>    posts the spec; after spec-approved, run it again to "
                 "build")
    return lines
