"""Path 1, a fresh history (the default): the first commit is the root of a new history that
holds the whole project, and `.factory/installed.json` records the factory layer, so that
`factory/install --upgrade` can bring later versions. Updates come from the starter repository,
the git remote `starter`; none of its commits is in `main`. No reset, no clean, no force push."""
from __future__ import annotations

import dataclasses
import os
from pathlib import Path

import install_record
import install_repo
from setup import state
from setup.stages import Context, Stopped

NEW_ROOT = "factory-setup-new-history"      # the branch of the new root, renamed to main
MAIN = "refs/heads/main"
OWN_COMMITS = ("main has commits that are not the starter's. A fresh history would leave them "
               "out. Move them to a branch of their own, or run ./factory-setup --new <name> "
               "--keep-history, then run ./factory-setup again.")
OWN_COMMITS_ON_MAIN = ("the branch main has commits that are not the starter's, and a fresh "
                       "history would replace main and leave them out. Keep them under "
                       "another name (git branch -m main <other name>), then run "
                       "./factory-setup again.")
TAGS = "refs/tags/"
LS_REMOTE_SECONDS = 60          # a slow network or a prompt stops with a reason, not a hang
NOT_STARTERS_TAG = ("HEAD is at the test tag {tag}, but the starter repository (the remote "
                    "{remote}) does not have that tag on this commit, so it may hold work that "
                    "is not the starter's, which a fresh history would leave out. Clone the "
                    "starter's tag again, or run ./factory-setup --new <name> --keep-history.")
NO_STARTER = ("there is no starter/main to compare main with, so a fresh history could leave "
              "work out. Add the starter as the remote starter (git remote add starter <its "
              "URL>; git fetch starter), then run ./factory-setup again.")


def _git(ctx: Context, *args: str) -> tuple[int, str]:
    return ctx.run(["git", *args], ctx.root)


def record_text(root: Path) -> str:
    """`.factory/installed.json` as the installer would write it after an install of this
    starter, at this commit, into this tree: its own plan, run with the tree as both the starter
    and the project, every tool the starter has and no CODEOWNERS block (the project's own
    CODEOWNERS is set up already). Nothing is written. A `.new` it would leave beside a file is
    not recorded: none is written here. Call it with the whole tree staged and HEAD still at the
    starter's commit (that commit is the record's `starter_commit`)."""
    plan = install_repo.plan(root, root, install_repo.BUILT, "")
    return install_record.dump(dataclasses.replace(plan.record, new_files={}))


def file_count(ctx: Context, leaving: set[str] | frozenset[str] = frozenset()) -> int:
    """How many files the first commit holds: those git would track, less those deleted or
    still to leave, and the record it adds."""
    code, listed = _git(ctx, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    _, deleted = _git(ctx, "ls-files", "-z", "--deleted")
    gone = set(filter(None, deleted.split("\0"))) | set(leaving)
    files = set(filter(None, listed.split("\0"))) - gone
    return len(files | {install_record.RECORD}) if code == 0 else 0


def back_on_main(ctx: Context) -> None:
    """A run that stopped between the new root's branch and its commit: HEAD is that branch,
    with no commit yet. Back on main; the index and the files stay as they are."""
    code, branch = _git(ctx, "symbolic-ref", "--short", "HEAD")
    born = _git(ctx, "rev-parse", "--verify", "--quiet", "HEAD")[0] == 0
    if code == 0 and branch.strip() == NEW_ROOT and not born:
        if _git(ctx, "symbolic-ref", "HEAD", MAIN)[0] != 0:
            raise Stopped(f"git could not go back to main. See {ctx.log}.")


def check_on_starter(ctx: Context) -> None:
    """HEAD, whose tree becomes the new root, and the branch main, which the new root replaces
    (#430: HEAD may be another branch), must hold only the starter's commits, or the new root
    would leave work out. A release branch's test tag (#422) counts as the starter's when HEAD
    is that very commit and the starter repository has the tag on it: the commit is the
    starter's, not on its main. On that path main may be that very commit, not one before it:
    `name_main` proves the tag on main again (#430 review S1)."""
    base = state.base_ref(ctx.root)
    if base is None:
        raise Stopped(NO_STARTER)
    proven = None
    if base.startswith(TAGS):
        _check_test_tag(ctx, base[len(TAGS):])
        proven = _git(ctx, "rev-parse", "--verify", "--quiet", "HEAD")[1].strip()
    elif not _holds(ctx, "HEAD", base):
        raise Stopped(OWN_COMMITS)
    if not _main_is_starters(ctx, proven):
        raise Stopped(OWN_COMMITS_ON_MAIN)


def _holds(ctx: Context, commit: str, starter: str) -> bool:
    """Every commit of `commit` is in `starter`."""
    return _git(ctx, "merge-base", "--is-ancestor", commit, starter)[0] == 0


def _main_is_starters(ctx: Context, proven: str | None) -> bool:
    """No branch main, or one whose every commit is in the starter's main, or main is the very
    commit `proven` (a test tag's commit the starter repository has the tag on)."""
    code, main = _git(ctx, "rev-parse", "--verify", "--quiet", MAIN)
    if code != 0:
        return True
    starter = state.starter_main(ctx.root)
    if starter and _holds(ctx, main.strip(), f"refs/remotes/{starter}"):
        return True
    return main.strip() == proven


def _check_test_tag(ctx: Context, tag: str) -> None:
    """The starter repository has `tag` on the commit HEAD is, or set-up stops."""
    if not _starter_has_tag(ctx, tag, "HEAD"):
        raise Stopped(NOT_STARTERS_TAG.format(tag=tag, remote=state.starter_remote(ctx.root)))


def _starter_has_tag(ctx: Context, tag: str, commit: str) -> bool:
    """The starter repository has `tag`, and on `commit`. Only the lines of that very tag count
    (ls-remote patterns also match a longer name that ends in it, and the output holds the
    error output too); git asks nothing on the terminal, and a minute is the most it waits. A
    starter that cannot be reached stops set-up."""
    remote = state.starter_remote(ctx.root)
    ref = f"{TAGS}{tag}"
    code, listed = ctx.run(["git", "ls-remote", "--tags", remote, ref, f"{ref}^{{}}"], ctx.root,
                           env={**os.environ, "GIT_TERMINAL_PROMPT": "0"}, stdin="",
                           timeout=LS_REMOTE_SECONDS)
    if code != 0:
        raise Stopped(f"the starter repository (the remote {remote}) cannot be reached to check "
                      f"the test tag {tag}. Check the network, then run ./factory-setup again.")
    _, here = _git(ctx, "rev-parse", "--verify", "--quiet", f"{commit}^{{commit}}")
    remote_commits = {words[0] for words in (line.split("\t") for line in listed.splitlines())
                      if len(words) == 2 and words[1] in (ref, f"{ref}^{{}}")}
    return bool(here.strip()) and here.strip() in remote_commits


def commit(ctx: Context, message: list[str]) -> None:
    """Stage the tree, add the record, then make the commit on a new root and name it main."""
    if _git(ctx, "add", "-A")[0] != 0:
        raise Stopped(f"git could not add the changes. See {ctx.log}.")
    try:
        text = record_text(ctx.root)
    except install_repo.Refused as problem:
        raise Stopped(f"{install_record.RECORD} could not be made: {problem}") from None
    record = ctx.root / install_record.RECORD
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(text, encoding="utf-8")
    if _git(ctx, "add", "--", install_record.RECORD)[0] != 0:
        raise Stopped(f"git could not add {install_record.RECORD}. See {ctx.log}.")
    if _git(ctx, "checkout", "--orphan", NEW_ROOT)[0] != 0:
        raise Stopped(f"git could not start the new history. See {ctx.log}.")
    args = [arg for line in message for arg in ("-m", line)]
    if _git(ctx, "commit", *args)[0] != 0:
        _git(ctx, "symbolic-ref", "HEAD", MAIN)
        raise Stopped(f"git did not make the commit (a hook may have stopped it). See {ctx.log}.")
    name_main(ctx)


def name_main(ctx: Context) -> None:
    """The new root's branch becomes main (the starter's commits stay at starter/main). A run
    resumed after a stop between the root's commit and its name (perhaps begun under a set-up
    that did not check main, #430) checks again that the main it replaces is the starter's:
    in the starter's main, or at a test tag the starter repository has on main's commit (a
    local tag alone proves nothing)."""
    code, branch = _git(ctx, "symbolic-ref", "--short", "HEAD")
    if code != 0 or branch.strip() != NEW_ROOT:
        return
    if not _main_is_starters(ctx, None) and not _tag_proves_main(ctx):
        raise Stopped(OWN_COMMITS_ON_MAIN)
    if _git(ctx, "branch", "-M", NEW_ROOT, "main")[0] != 0:
        raise Stopped(f"git could not name the new history main. See {ctx.log}.")


def _tag_proves_main(ctx: Context) -> bool:
    """main is at a test tag that the starter repository has on that very commit."""
    _, tagged = _git(ctx, "tag", "--points-at", MAIN, "--list", "v*-rc*")
    return any(_starter_has_tag(ctx, tag, MAIN)
               for tag in tagged.split() if state.TEST_TAG.fullmatch(tag))
