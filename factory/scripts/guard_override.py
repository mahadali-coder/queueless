"""#347: an override of the spec review is a person's comment (`I approve the override: ...`).

The guard blocks, whoever runs it, a `gh pr comment`, `gh issue comment`, `gh pr review` or
`gh api` call that carries the phrase. Quotes and backslashes are removed and spaces collapsed
first, so `"I approve the "override"` and `I\\ approve` are caught too.

Final review I1: a body the phrase check cannot see (a file, a substitution, a variable) is
judged too. On a pull request (`gh pr comment`, `gh pr review`, `gh api` to `pulls/`) it is
blocked. Where the target may be an issue (`gh issue comment`, `gh api` to `.../comments`), a
body file is read, 64 KB at most, and blocked when a line starts with the phrase; a body the
guard cannot read (stdin, a missing or too large file, a substitution, a variable, `--input`,
`--editor`) is blocked. The spec step's `gh issue comment <n> --body-file <file>` passes.
"""
from __future__ import annotations

import re
import shlex
from pathlib import Path

PHRASE = re.compile(r"I\s+approve\s+the\s+override", re.IGNORECASE)
CALL = re.compile(
    r"\bgh\b[^|;&\n]*?\b(?:pr\s+comment|issue\s+comment|pr\s+review|api)\b", re.IGNORECASE)
REASON = "only a person approves an override: write the comment on GitHub yourself"
UNREAD_REASON = ("a comment whose text comes from a file, a substitution or a variable is "
                 "blocked where the guard cannot read it for an override (on a pull request, "
                 "or a file it cannot read). Give the text in --body, or ask a person to post it")
FILE_LIMIT = 64 * 1024
GH_WORD = re.compile(r"(?<![\w.-])(?:\S*/)?gh(?=\s)", re.IGNORECASE)
UNREAD = re.compile(r"[$`]|<\(")
BODY_FILE = ("--body-file", "-F")
BODY = ("--body", "-b")
EDITOR = ("--editor", "-e")
API_FIELDS = ("-F", "--field", "-f", "--raw-field")
REPO = ("-R", "--repo", "--hostname")
# gh options that take no value (gh api, pr comment, pr review, issue comment).
BOOLS = frozenset({"--paginate", "--slurp", "--include", "-i", "--silent", "--verbose",
                   "--comment", "-c", "--approve", "-a", "--request-changes", "-r", "--edit-last",
                   "--create-if-none", "--delete-last", "--yes", "--web", "-w", "--editor", "-e"})


def _plain_phrase(command: str) -> bool:
    plain = " ".join(re.sub(r"[\"'\\]", "", command).split())
    return bool(CALL.search(plain) and PHRASE.search(plain))


def _cut(text: str) -> str:
    """`text` up to the first `|`, `;`, `&` or line end outside quotes and `$(...)`."""
    quote, depth, at = "", 0, 0
    while at < len(text):
        char = text[at]
        if char == "\\" and quote != "'":
            at += 2
            continue
        if quote:
            quote = "" if char == quote else quote
        elif char in "'\"":
            quote = char
        elif text.startswith("$(", at):
            depth, at = depth + 1, at + 1
        elif char == ")" and depth:
            depth -= 1
        elif char in "|;&\n" and not depth:
            return text[:at]
        at += 1
    return text


def _options(words: list[str]) -> list[tuple[str, str | None]]:
    """(option, value) pairs of gh words: `--name value`, `--name=value`, `-Xvalue`, `-X value`.
    A word that is no option gives ("", word)."""
    out: list[tuple[str, str | None]] = []
    at = 0
    while at < len(words):
        word = words[at]
        following = words[at + 1] if at + 1 < len(words) else None
        if word in BOOLS:
            out.append((word, None))
        elif word.startswith("--") and "=" in word:
            name, _, value = word.partition("=")
            out.append((name, value))
        elif (word.startswith("--") and following is not None
              and (following == "-" or not following.startswith("-"))):
            out.append((word, following))
            at += 1
        elif word.startswith("-") and len(word) > 2 and word[1] != "-":
            out.append((word[:2], word[2:].removeprefix("=")))
        elif word.startswith("-") and len(word) == 2:
            out.append((word, following))
            at += 1
        else:
            out.append(("" if not word.startswith("-") else word, None if word.startswith("-")
                        else word))
        at += 1
    return out


def _kind(words: list[str]) -> tuple[str, list[str]] | None:
    """("pr", rest), ("issue", rest) or ("api", rest) for a comment or api call, else None."""
    at, plain = 0, []
    while at < len(words) and len(plain) < 2:
        if words[at] in REPO:
            at += 2
            continue
        if not words[at].startswith("-"):
            plain.append((words[at].lower(), at))
        at += 1
    names = [name for name, _ in plain]
    if names[:1] == ["api"]:
        return "api", words[plain[0][1] + 1:]
    if names in (["pr", "comment"], ["pr", "review"]):
        return "pr", words[plain[1][1] + 1:]
    if names == ["issue", "comment"]:
        return "issue", words[plain[1][1] + 1:]
    return None


def _file_reason(cwd: Path, name: str | None) -> str | None:
    """REASON when the file holds a line that starts with the phrase; UNREAD_REASON when it
    cannot be read for sure; None when it is plain."""
    if not name or name == "-" or re.search(r"[$`*?\[~{]", name):
        return UNREAD_REASON
    try:
        with open(cwd / name, "rb") as handle:
            data = handle.read(FILE_LIMIT + 1)
    except OSError:
        return UNREAD_REASON
    if len(data) > FILE_LIMIT:
        return UNREAD_REASON
    text = data.decode("utf-8", errors="replace").replace("﻿", "")
    if any(PHRASE.match(line.strip()) for line in text.splitlines()):
        return REASON
    return None


def _call_reason(cwd: Path, kind: str, words: list[str]) -> str | None:
    pairs = _options(words)
    files: list[str | None] = []
    unread = False
    if kind == "api":
        endpoint = next((value for name, value in pairs if name == ""), "") or ""
        for name, value in pairs:
            if name == "--input":
                unread = True
            elif name in API_FIELDS and value is not None:
                field = value.partition("=")[2]
                if field.startswith("@"):
                    files.append(field[1:])
                unread = unread or bool(UNREAD.search(value))
        path = endpoint.lower()
        if UNREAD.search(path):
            sure_pr, unsure = False, True
        else:
            sure_pr = bool(re.search(r"(^|/)pulls(/|$)", path))
            unsure = bool(re.search(r"(^|/)(comments|reviews)(/|$|\?)", path))
        if not (sure_pr or unsure):
            return None
    else:
        for name, value in pairs:
            if name in BODY_FILE:
                files.append(value)
            elif name in EDITOR:
                unread = True               # the editor writes the body (re-review residual)
            elif name in BODY and value is not None:
                unread = unread or bool(UNREAD.search(value))
        sure_pr = kind == "pr"
    if sure_pr and (files or unread):
        return UNREAD_REASON
    if unread:
        return UNREAD_REASON
    for name in files:
        reason = _file_reason(cwd, name)
        if reason:
            return reason
    return None


def reason(command: str, cwd: Path) -> str | None:
    """Why the command is blocked as an agent's override, or None."""
    if _plain_phrase(command):
        return REASON
    for found in GH_WORD.finditer(command):
        part = _cut(command[found.end():])
        try:
            words = shlex.split(part, comments=False, posix=True)
        except ValueError:
            if CALL.search("gh" + part):
                return UNREAD_REASON
            continue
        kind = _kind(words)
        if kind:
            why = _call_reason(cwd, *kind)
            if why:
                return why
    return None
