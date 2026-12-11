"""Does this push bring new code? Read by the pre-push hook (`check.sh --pre-push`).

git gives the hook one line per ref: `<local ref> <local sha> <remote ref> <remote sha>`. The
full check is skipped only when every ref is a delete, or when every commit the push would add
to the remote is an empty commit (no file changed, like the `Start #<n>` commit of `make start`).
A tag of a commit that is already on the remote adds no commit, so it is skipped too. When
anything is unclear the answer is "run the check".
"""
from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Mapping
from pathlib import Path

ZERO = re.compile(r"0{40}|0{64}")
SHA = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
DELETES = "full check not run: this push only deletes refs on the remote"
TIMEOUT_SECONDS = 15      # for `git ls-remote`; slower than that, the check runs
EMPTY = ("full check not run: this push adds no file change (only empty commits, or commits "
         "already on the remote)")


def _git(root: Path, env: Mapping[str, str] | None, *args: str) -> str | None:
    done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True,
                          check=False, env=dict(env) if env is not None else None)
    return done.stdout.strip() if done.returncode == 0 else None


def _ls_remote_env(root: Path, env: Mapping[str, str] | None) -> dict[str, str]:
    """The hook may run with no terminal: git must not wait for a password. GIT_TERMINAL_PROMPT
    stops git's own prompt; BatchMode stops ssh's, unless the person chose their own ssh."""
    child = {**(env if env is not None else os.environ), "GIT_TERMINAL_PROMPT": "0"}
    if ("GIT_SSH_COMMAND" not in child and "GIT_SSH" not in child
            and _git(root, child, "config", "--get", "core.sshCommand") is None):
        child["GIT_SSH_COMMAND"] = "ssh -o BatchMode=yes"
    return child


def remote_tips(root: Path, env: Mapping[str, str] | None, url: str) -> list[str] | None:
    """The commits the remote's refs point at, as the remote itself says now (`git ls-remote`
    of the URL git pushes to), kept only when this clone has them. None when the remote cannot
    be asked in time, or when ls-remote would read another URL than the push goes to (a remote
    name, or an insteadOf rewrite that pushInsteadOf undoes): then the check runs. Local
    refs/remotes/ are never trusted here: they can be stale, belong to another URL, or be
    written by anyone."""
    if not url:
        return None
    # `--get-url` asks nothing of the network: it prints the URL ls-remote would read.
    if _git(root, env, "ls-remote", "--get-url", "--", url) != url:
        return None
    child = _ls_remote_env(root, env)
    try:
        done = subprocess.run(["git", "-C", str(root), "ls-remote", "--", url],
                              capture_output=True, text=True, check=False, env=child,
                              timeout=TIMEOUT_SECONDS)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if done.returncode != 0:
        return None
    # Branches and tags only: refs/pull/* and the like hold code no check has passed.
    shas = sorted({words[0] for words in (line.split() for line in done.stdout.splitlines())
                   if len(words) == 2 and words[1].startswith(("refs/heads/", "refs/tags/"))
                   and SHA.fullmatch(words[0])})
    if not shas:
        return []
    # One process for all: `<sha> commit <size>` when this clone has the commit.
    asked = subprocess.run(["git", "-C", str(root), "cat-file", "--batch-check"],
                           input="".join(f"{sha}^{{commit}}\n" for sha in shas),
                           capture_output=True, text=True, check=False,
                           env=dict(env) if env is not None else None)
    if asked.returncode != 0:
        return None
    answers = asked.stdout.splitlines()
    if len(answers) != len(shas):
        return None
    return [sha for sha, answer in zip(shas, answers, strict=True)
            if answer.split()[1:2] == ["commit"]]


def _empty(root: Path, env: Mapping[str, str] | None, commit: str) -> bool:
    """One parent and the same tree as it: a commit that changes no file."""
    line = _git(root, env, "rev-list", "--parents", "-n", "1", commit)
    words = line.split() if line else []
    if len(words) != 2:            # a root commit or a merge: not taken for empty
        return False
    trees = _git(root, env, "rev-parse", f"{words[0]}^{{tree}}", f"{words[1]}^{{tree}}")
    found = trees.split() if trees else []
    return len(found) == 2 and found[0] == found[1]


def _adds_no_change(root: Path, env: Mapping[str, str] | None, known_tips: list[str],
                    local: str, remote_sha: str, *, hint: bool = False) -> bool:
    """True when every commit `local` holds beyond `known_tips` (and the ref's remote sha) is
    empty. With hint, the tips are this clone's own refs/remotes/: only good for saying "run"."""
    commit = _git(root, env, "rev-parse", "--verify", "--quiet", f"{local}^{{commit}}")
    if not commit:
        return False                # a tag of a tree or a blob, or an unknown object
    known = ["--remotes"] if hint else list(known_tips)
    if not ZERO.fullmatch(remote_sha):
        if not _git(root, env, "rev-parse", "--verify", "--quiet", f"{remote_sha}^{{commit}}"):
            return False            # the remote is at a commit this clone does not have
        known.append(remote_sha)
    listed = _git(root, env, "rev-list", commit, "--not", *known, "--")
    if listed is None:
        return False
    return all(_empty(root, env, sha) for sha in listed.split())


def skip_reason(root: Path, url: str, text: str,
                env: Mapping[str, str] | None = None) -> str | None:
    """The line to print when the full check is not needed, or None: run it."""
    lines = [line.split() for line in text.splitlines() if line.strip()]
    if not lines or any(len(words) != 4 for words in lines):
        return None
    if any(not SHA.fullmatch(words[1]) or not SHA.fullmatch(words[3]) for words in lines):
        return None
    if all(ZERO.fullmatch(words[1]) for words in lines):
        return DELETES
    pushed = [words for words in lines if not ZERO.fullmatch(words[1])]
    # First what this clone already knows, with no network: a commit with a file change that no
    # refs/remotes/ ref holds is new code, so the check runs and the remote is never asked.
    # A "no new code" answer here is only a hint; the remote itself must confirm it.
    if not all(_adds_no_change(root, env, [], local, remote_sha, hint=True)
               for _, local, _, remote_sha in pushed):
        return None
    tips = remote_tips(root, env, url)
    if tips is None:
        return None                 # the remote could not be asked: run the check
    for _, local, _, remote_sha in pushed:
        if not _adds_no_change(root, env, tips, local, remote_sha):
            return None
    return EMPTY

