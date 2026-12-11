"""The board's comments on an issue: one per progress entry, and one live status (step P2-S50).

A pull request that adds no step record (no file under progress/steps/ and no entry in
progress/PROGRESS.md) gets no progress comment, not even the last one on the merge: a project
keeps no step files (issue #333). Its live status comment stays.

Each comment starts with a hidden marker, so a re-run finds it again and edits it instead of
adding a second one. Only comments written by the token's own user are looked at.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

# A progress entry starts at `## YYYY-MM-DD · <ID> · …`.
ENTRY_RULE = re.compile(r"^## \d{4}-\d{2}-\d{2} · ([A-Za-z0-9][\w.-]*) · ")
STEP_RULE = re.compile(r"^Step:[ \t]*(P\d+-S\d+[a-z]?)[ \t]*$", re.MULTILINE)
STATUS_MARKER = "<!-- status -->"
ENTRY_LIMIT = 4000
TITLE_LIMIT = 100
GATE_FILE = "factory-check.yml"
GATE_PATH = f".github/workflows/{GATE_FILE}"
TOO_LARGE = "board: progress: diff too large, not posted"
STEPS_DIR = "progress/steps/"
PROGRESS_FILE = "progress/PROGRESS.md"
PAGE = 100
MAX_PAGES = 30


def progress_marker(step: str) -> str:
    return f"<!-- progress:{step} -->"


def progress_entries(patch: str) -> dict[str, str]:
    """Step ID -> the entry's added text, from the unified diff of `progress/PROGRESS.md`.

    Only added lines count: an entry already on the base branch is not posted again.
    """
    found: dict[str, list[str]] = {}
    current: list[str] | None = None
    for line in (patch or "").splitlines():
        if line.startswith("@@"):
            current = None
            continue
        added = line.startswith("+") and not line.startswith("+++")
        text = line[1:]
        if hit := ENTRY_RULE.match(text):
            current = found.setdefault(hit.group(1), []) if added else None
            if current is not None:
                current[:] = [text]
        elif added and current is not None:
            current.append(text)
    return {step: "\n".join(lines).strip() for step, lines in found.items()}


def own_login(gh: Any) -> str:
    return gh.api("user")["login"]


def _all_pages(gh: Any, path: str) -> list[dict]:
    found: list[dict] = []
    for page in range(1, MAX_PAGES + 1):
        batch = gh.api(f"{path}?per_page={PAGE}&page={page}") or []
        found += batch
        if len(batch) < PAGE:
            break
    return found


def _own_comments(gh: Any, repo: str, issue: int, me: str) -> list[dict]:
    return [c for c in _all_pages(gh, f"repos/{repo}/issues/{issue}/comments")
            if (c.get("user") or {}).get("login") == me]


def _upsert(gh: Any, repo: str, issue: int, marker: str, body: str, me: str | None) -> str:
    me = me or own_login(gh)
    for comment in _own_comments(gh, repo, issue, me):
        if (comment.get("body") or "").startswith(marker):
            if comment["body"] == body:
                return "same"
            gh.api(f"repos/{repo}/issues/comments/{comment['id']}", "PATCH", {"body": body})
            return "edited"
    gh.api(f"repos/{repo}/issues/{issue}/comments", "POST", {"body": body})
    return "added"


def upsert_comment(gh: Any, repo: str, issue: int, step: str, text: str,
                   me: str | None = None) -> str:
    """Posts or edits the progress comment of `step`: `added`, `edited` or `same`. The text is
    cut at 4000 characters."""
    marker = progress_marker(step)
    return _upsert(gh, repo, issue, marker, f"{marker}\n{text[:ENTRY_LIMIT]}", me)


def upsert_status(gh: Any, repo: str, issue: int, text: str, me: str | None = None) -> str:
    """Posts or edits the one live status comment of the issue: `added`, `edited` or `same`."""
    return _upsert(gh, repo, issue, STATUS_MARKER, f"{STATUS_MARKER}\n{text}", me)


def is_fork(pr: dict) -> bool:
    head = ((pr.get("head") or {}).get("repo") or {}).get("full_name")
    base = ((pr.get("base") or {}).get("repo") or {}).get("full_name")
    return head != base


def gate_word(run: dict) -> str:
    """One gate run as `running`, `passed` or `failed (<link>)`."""
    if run.get("status") != "completed":
        return "running"
    if run.get("conclusion") == "success":
        return "passed"
    return f"failed ({run.get('html_url', '')})"


def gate_result(gh: Any, repo: str, sha: str) -> str:
    """The gate on a commit: `running`, `passed`, `failed (<link>)` or `not found`.

    Read from the runs of the gate's workflow file (needs Actions: read on the token); the
    path pins the workflow. The newest run counts; one not yet completed is `running`.
    """
    answer = gh.api(f"repos/{repo}/actions/workflows/{GATE_FILE}/runs?head_sha={sha}") or {}
    runs = answer.get("workflow_runs", [])
    if not runs:
        return "not found"
    newest = max(runs, key=lambda run: run.get("created_at") or "")
    if any(run.get("status") != "completed" for run in runs):
        return "running"
    return gate_word(newest)


def safe_title(message: str) -> str:
    """A commit's title as a code span: no mention, no link, no image, no issue reference."""
    title = message.splitlines()[0][:TITLE_LIMIT] if message else ""
    return "`" + (title.replace("`", "'").strip() or "-") + "`"


def status_text(pr: dict, commits: list[dict], gate: str, column: str | None = None) -> str:
    """The live status: the pull request, the card's column, each commit and the gate.

    For a pull request from a fork, numbers only: no commit titles and no step IDs.
    """
    fork = is_fork(pr)
    state = "draft" if pr.get("draft") else "ready for review"
    if pr.get("merged"):
        state = "merged"
    elif pr.get("state") == "closed":
        state = "closed"
    lines = ["**Status** (kept up to date by CI)", "",
             f"- pull request: #{pr['number']} ({state})",
             f"- column: {column or 'not on the board'}",
             f"- gate: {gate}", "- commits:"]
    for one in commits:
        line = f"  - `{one['sha'][:7]}`"
        if not fork:
            message = (one.get("commit") or {}).get("message") or ""
            step = STEP_RULE.search(message)
            line += f" {safe_title(message)}" + (f" · {step.group(1)}" if step else "")
        lines.append(line)
    if not commits:
        lines.append("  - none yet")
    return "\n".join(lines)


def start_text(branch: str, column: str | None) -> str:
    """The live status when the work has started on a branch and no pull request is open yet
    (step P2-S56). The branch name holds only lowercase letters, digits and dashes."""
    return "\n".join(["**Status** (kept up to date by CI)", "",
                      f"- work started on branch `{branch}`",
                      f"- column: {column or 'not on the board'}",
                      "- pull request: none yet"])


def merge_text(pr: dict, gate: str) -> str:
    """The last comment, on the merge: the pull request and the gate's result."""
    return (f"Merged: pull request #{pr['number']} into `{pr['base']['ref']}`.\n"
            f"gate: {gate}")


def post_progress(gh: Any, repo: str, pull: dict, numbers: list[int], me: str) -> list[str]:
    """Each progress entry the pull request adds, one comment per issue; on the merge, a last
    comment with the pull request and the gate's result."""
    posts: list[tuple[str, str]] = []
    log = []
    recorded = False
    for one in _all_pages(gh, f"repos/{repo}/pulls/{pull['number']}/files"):
        name = str(one.get("filename") or "")
        recorded = recorded or name == PROGRESS_FILE or (
            name.startswith(STEPS_DIR) and name.endswith(".md")
            and name != f"{STEPS_DIR}README.md")
        if name == PROGRESS_FILE:
            if "patch" not in one:                 # GitHub leaves out a too large diff
                log.append(TOO_LARGE)
            else:
                posts += list(progress_entries(one["patch"] or "").items())
    if not recorded:
        return log
    if pull.get("merged"):
        gate = gate_result(gh, repo, pull["head"]["sha"])
        posts.append((f"merged-{pull['number']}", merge_text(pull, gate)))
    for number in numbers:
        for step, text in posts:
            result = upsert_comment(gh, repo, number, step, text, me)
            log.append(f"board: #{number} progress {step} {result}")
    return log


def post_status(gh: Any, repo: str, pull: dict, numbers: list[int], me: str,
                column: Callable[[int], str | None], gate: str | None = None) -> list[str]:
    """The live status comment of each issue the pull request names. `gate` is the gate's
    result when the caller knows it already (a finished run); else it is read."""
    if not numbers:
        return []
    commits = _all_pages(gh, f"repos/{repo}/pulls/{pull['number']}/commits")
    gate = gate or gate_result(gh, repo, pull["head"]["sha"])
    log = []
    for number in numbers:
        text = status_text(pull, commits, gate, column=column(number))
        result = upsert_status(gh, repo, number, text, me)
        log.append(f"board: #{number} status {result} (pull request #{pull['number']})")
    return log
