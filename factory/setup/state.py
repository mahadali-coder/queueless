"""Readers of what an earlier, half-finished set-up already did."""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from setup.stages import Run

SETUP_ISSUE_TITLE = "Set up the project"
ORIGIN = re.compile(r"(?:https://(?:[^@/]+@)?github\.com/|git@github\.com:|"
                    r"ssh://git@github\.com/)([\w.-]+)/([\w.-]+?)(?:\.git)?/?")
BACKEND_NAME = re.compile(r'^name = "([^"]+)-backend"', flags=re.M)
REFS_LINE = re.compile(r"^Refs #\d+\s*$", flags=re.M)
STEP_LINE = re.compile(r"^Step:\s*(\S+)\s*$", flags=re.M)


RELEASE = re.compile(r"v\d+\.\d+\.\d+")
# A release branch's test tag (#422): the head of `release-x.y.z`, tagged so that the owner can
# run set-up from it before the merge. It has no GitHub release, so no one else starts from it.
TEST_TAG = re.compile(r"v\d+\.\d+\.\d+-rc\d+")


def _git(root: Path, *args: str) -> tuple[int, str]:
    done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True,
                          check=False)
    return done.returncode, done.stdout


def project_name(root: Path) -> str | None:
    """`<x>` from `name = "<x>-backend"` in backend/pyproject.toml; None for the starter."""
    try:
        text = (root / "backend/pyproject.toml").read_text(encoding="utf-8")
    except OSError:
        return None
    found = BACKEND_NAME.search(text)
    return found.group(1) if found else None


def head_project_name(root: Path) -> str | None:
    """`<x>` when backend/pyproject.toml at HEAD (the committed tree) names `<x>-backend`."""
    code, text = _git(root, "show", "HEAD:backend/pyproject.toml")
    found = BACKEND_NAME.search(text) if code == 0 else None
    return found.group(1) if found else None


def first_commit(root: Path) -> str | None:
    """The project's first commit: the oldest commit in HEAD's history whose
    backend/pyproject.toml names `<project>-backend`, when its message has a `Refs #` line
    (factory-setup made it; since issue #333 it has no `Step:` line, and one made before has
    one too). Read from history, not from HEAD's message, so it
    holds after later commits, after a merge and in a teammate's clone. None while HEAD is
    still the starter's (its backend is named `backend`)."""
    name = head_project_name(root)
    if name is None:
        return None
    code, listed = _git(root, "log", "--reverse", "--format=%H", "-S",
                        f'name = "{name}-backend"', "HEAD", "--", "backend/pyproject.toml")
    shas = listed.split()
    if code != 0 or not shas:
        return None
    code, message = _git(root, "log", "-1", "--format=%B", shas[0])
    made = code == 0 and REFS_LINE.search(message) is not None
    return shas[0] if made else None


def is_root_commit(root: Path, sha: str) -> bool:
    """True when the commit has no parent: the first commit of a fresh history."""
    code, text = _git(root, "rev-list", "--parents", "-n", "1", sha)
    return code == 0 and len(text.split()) == 1


def step_files_at(root: Path, ref: str) -> set[str]:
    """The step IDs with a file in progress/steps/ at `ref` (README.md is not a step)."""
    code, listed = _git(root, "ls-tree", "-r", "--name-only", ref, "--", "progress/steps/")
    names = (Path(line) for line in listed.splitlines()) if code == 0 else iter(())
    return {name.stem for name in names
            if name.suffix == ".md" and re.fullmatch(r"P\d+-S\d+[a-z]?", name.stem)}


def on_origin_main(root: Path, sha: str) -> bool:
    """True when `origin/main` (as last fetched) exists and holds the commit `sha`."""
    if _git(root, "rev-parse", "--verify", "--quiet", "refs/remotes/origin/main")[0] != 0:
        return False
    return _git(root, "merge-base", "--is-ancestor", sha, "refs/remotes/origin/main")[0] == 0


def set_up_already(root: Path) -> bool:
    """True when there is nothing left to set up in this clone: the first commit is on
    `origin/main`, and either this is a teammate's clone (no remote `starter`) or work went on
    after the first commit (HEAD is not that commit). The owner's own clone right after the
    first push still runs its stages, so a later run can watch the first CI run again."""
    first = first_commit(root)
    if first is None:
        return _renamed_elsewhere(root)
    if not on_origin_main(root, first):
        return False
    code, remotes = _git(root, "remote")
    if code != 0 or "starter" not in remotes.split():
        return True
    code, head = _git(root, "rev-parse", "HEAD")
    return code == 0 and head.strip() != first


def _renamed_elsewhere(root: Path) -> bool:
    """A project whose first commit lost its `Refs #` line (squashed, reworded) or
    is cut off (a shallow clone): HEAD's tree names the project and `origin/main` holds HEAD,
    or the clone is shallow."""
    if head_project_name(root) is None:
        return False
    code, shallow = _git(root, "rev-parse", "--is-shallow-repository")
    return (code == 0 and shallow.strip() == "true") or on_origin_main(root, "HEAD")


def remote_url(root: Path, remote: str) -> str | None:
    """The address of a remote, read without the log: it may hold a token (`https://x:t@...`)."""
    code, url = _git(root, "remote", "get-url", remote)
    return url.strip() if code == 0 and url.strip() else None


def remote_repo(root: Path, remote: str) -> tuple[str, str] | None:
    """(owner, name) of the GitHub repository a remote points to; None for any other address."""
    found = ORIGIN.fullmatch(remote_url(root, remote) or "")
    return (found.group(1), found.group(2)) if found else None


def repo_from_origin(root: Path) -> str | None:
    """`owner/name` of the GitHub repository `origin` points to. None while `origin` is still
    the starter, which is when no remote `starter` exists yet."""
    code, remotes = _git(root, "remote")
    if code != 0 or "starter" not in remotes.split():
        return None
    found = remote_repo(root, "origin")
    return f"{found[0]}/{found[1]}" if found else None


def release_tag(root: Path) -> str | None:
    """The release HEAD is at (#403): the newest tag `v<x.y.z>` on HEAD, lightweight or not;
    None when HEAD is at none."""
    code, listed = _git(root, "tag", "--points-at", "HEAD", "--list", "v*",
                        "--sort=-version:refname")
    tags = [tag for tag in listed.split() if RELEASE.fullmatch(tag)] if code == 0 else []
    return tags[0] if tags else None


def test_tag(root: Path) -> str | None:
    """The test tag HEAD is at (#422): the newest `v<x.y.z>-rc<n>` on HEAD; None at none."""
    code, listed = _git(root, "tag", "--points-at", "HEAD", "--list", "v*-rc*",
                        "--sort=-version:refname")
    tags = [tag for tag in listed.split() if TEST_TAG.fullmatch(tag)] if code == 0 else []
    return tags[0] if tags else None


def starter_main(root: Path) -> str | None:
    """The starter's main as last fetched: `starter/main`, before the rename `origin/main`."""
    for ref in ("starter/main", "origin/main"):
        if _git(root, "rev-parse", "--verify", "--quiet", f"refs/remotes/{ref}")[0] == 0:
            return ref
    return None


def base_ref(root: Path) -> str | None:
    """What the starter gave this clone: its main, or, while HEAD is at a release branch's
    test tag that main does not hold, that tag (`refs/tags/<tag>`, #422). None with no
    starter's main to read."""
    main = starter_main(root)
    if main is None:
        return None
    tag = test_tag(root)
    if tag and _git(root, "merge-base", "--is-ancestor", "HEAD", f"refs/remotes/{main}")[0] != 0:
        return f"refs/tags/{tag}"
    return main


def starter_remote(root: Path) -> str:
    """The remote that is the starter: `starter`, or `origin` before the rename."""
    code, remotes = _git(root, "remote")
    return "starter" if code == 0 and "starter" in remotes.split() else "origin"


def new_step(root: Path) -> str | None:
    """The step of a set-up begun before issue #333 (a project now has none): the `Step:` line
    of the first commit once it is made; before that, the one file in progress/steps/ that the
    starter's main does not have (before the rename: origin/main), else the `Step:` line of HEAD
    when HEAD is not on the starter's main."""
    first = first_commit(root)
    if first is not None:
        _, message = _git(root, "log", "-1", "--format=%B", first)
        steps = STEP_LINE.findall(message)
        if steps:
            return steps[-1]
    base = base_ref(root)
    if base is None:
        return None
    _, listed = _git(root, "ls-tree", "-r", "--name-only", base, "--", "progress/steps/")
    known = {Path(line).name for line in listed.splitlines()}
    folder = root / "progress/steps"
    new = sorted(p.stem for p in folder.glob("*.md")
                 if p.name not in known and p.name != "README.md") if folder.is_dir() else []
    if len(new) == 1:
        return new[0]
    # A fresh history: the starter's step files are gone and the one left is the project's,
    # whatever its name.
    own = sorted(p.stem for p in folder.glob("*.md") if p.name != "README.md") \
        if folder.is_dir() else []
    if not new and len(own) == 1 and known - {"README.md", f"{own[0]}.md"}:
        return own[0]
    if _git(root, "merge-base", "--is-ancestor", "HEAD", base)[0] == 0:
        return None
    _, message = _git(root, "log", "-1", "--format=%B", "HEAD")
    steps = STEP_LINE.findall(message)
    return steps[-1] if steps else None


def setup_issue(run: Run, root: Path, repo: str) -> int | None:
    """The number of the issue titled exactly `Set up the project`, open or closed."""
    code, out = run(["gh", "issue", "list", "--repo", repo, "--state", "all", "--json",
                     "number,title", "--limit", "200"], root)
    if code != 0:
        return None
    try:
        items = json.loads(out)
        for item in items:
            if item["title"] == SETUP_ISSUE_TITLE:
                return int(item["number"])
    except (ValueError, TypeError, KeyError):
        return None
    return None
