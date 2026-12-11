"""~/.local/bin on the person's PATH: one marked line in their shell's start file (#432).

./install.sh puts uv, Codex, Claude Code and OpenCode in ~/.local/bin. On macOS (zsh) and on
some Linux machines no start file puts that folder on PATH, so a new terminal does not find
them. When the person's own PATH lacks the folder, set-up adds MARKED once to the start file of
their shell, and `./install.sh --uninstall --tools` takes out that one line and nothing else.

Only three files are ever written, each in the home folder: ~/.zshrc (zsh), ~/.bashrc (bash),
and on macOS ~/.bash_profile (bash: Terminal starts a login shell, which reads that file).
Another shell gets the line printed, not written. Nothing here runs in CI: install_machine.py
does not call it there.
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

LINE = 'export PATH="$HOME/.local/bin:$PATH"'
MARKED = f"{LINE}  # added by factory-starter ./install.sh (#432)"
# The only names a record may hold, so a changed record cannot lead the uninstall elsewhere.
START_FILES = (".zshrc", ".bashrc", ".bash_profile")
# Lines that already put the folder on PATH: the person's own, and the one uv's installer adds.
# Beside one of these nothing is added.
THEIRS = (LINE, '. "$HOME/.local/bin/env"')
# What a login bash on macOS reads instead of ~/.bash_profile, when that file is not there.
OTHER_LOGIN_FILES = (".bash_login", ".profile")


def shown(name: str) -> str:
    return f"~/{name}"


def start_files(shell: str, platform: str, home: Path) -> tuple[list[str], str | None] | None:
    """The start files to write for this shell, and a note for the person (or None). None for
    a shell whose start file set-up does not write."""
    name = os.path.basename(shell)
    if name == "zsh":
        return [".zshrc"], None
    if name != "bash":
        return None
    if platform != "macos" or (home / ".bash_profile").exists():
        return [".bashrc"] + ([".bash_profile"] if platform == "macos" else []), None
    other = next((file for file in OTHER_LOGIN_FILES if (home / file).exists()), None)
    if other is None:
        return [".bashrc", ".bash_profile"], None
    # A new ~/.bash_profile would hide the file the person's login shell reads now.
    return [".bashrc"], (f"your login shell (bash) reads {shown(other)}, which set-up does not "
                         f"change. If a new terminal does not find the programs, add this line "
                         f"to {shown(other)}: {LINE}")


# The files are handled as bytes: no line ending of the person's file changes (CRLF, a lone CR,
# bytes that are not UTF-8), adding or taking out (review M2).
_MARKED = MARKED.encode()
_THEIRS = tuple(line.encode() for line in THEIRS)


def _lines(data: bytes) -> list[bytes]:
    """The lines as bash and zsh read them, each with its own ending: they split only on \n. A
    lone \r is part of a line; a \r before the \n stays with its line (CRLF)."""
    parts = data.split(b"\n")
    lines = [part + b"\n" for part in parts[:-1]]
    if parts[-1]:
        lines.append(parts[-1])
    return lines


def _ours(line: bytes) -> bool:
    return line.strip() == _MARKED


def add(home: Path, name: str) -> str:
    """Add MARKED to ~/<name>. "added", "created" (there was no file: set-up made it), "ours"
    (it was there), "theirs" (a line in THEIRS was there: nothing added) or "failed" (nothing
    changed). The line ends as the file's lines do (CRLF or LF)."""
    path = home / name
    try:
        made = not (path.exists() or path.is_symlink())
        data = b"" if made else path.read_bytes()
        lines = _lines(data)
        if any(_ours(line) for line in lines):
            return "ours"
        if any(line.strip() in _THEIRS for line in lines):
            return "theirs"
        ending = b"\r\n" if b"\r\n" in data else b"\n"
        # After a last line with no \n (a lone \r is none to the shell, re-review SF2).
        start = ending if data and not data.endswith(b"\n") else b""
        # Appending follows a link (a dotfiles folder) and keeps the file's mode.
        with path.open("ab") as file:
            file.write(start + _MARKED + ending)
    except OSError:
        return "failed"
    return "created" if made else "added"


def take_out(home: Path, name: str, created: bool = False) -> str:
    """Take MARKED out of ~/<name>, and nothing else: every other byte stays. A file set-up
    made (`created`) that is empty then is deleted, when it is still a plain file with one name;
    otherwise it is emptied in place. "removed", "gone" (no such line, or no
    file) or "failed" (nothing changed)."""
    path = home / name
    try:
        if not path.exists():
            return "failed" if path.is_symlink() else "gone"
        target = path.resolve()                 # a link stays a link: its target is changed
        data = target.read_bytes()
        lines = _lines(data)
        kept = [line for line in lines if not _ours(line)]
        if len(kept) == len(lines):
            return "gone"
        if not os.access(target, os.W_OK):      # as `add` refuses it (review nit)
            return "failed"
        text = b"".join(kept)
        if created and not text and not path.is_symlink() and path.stat().st_nlink == 1:
            # Only a plain file with one name is deleted: a link (a dotfiles folder) or a second
            # name is emptied in place, so nothing outside ~/<name> goes (re-review SF1).
            path.unlink()
        elif (created and not text) or target.stat().st_nlink > 1:
            # Through a link, or a file with another name (a hard link): written in place, so
            # every name keeps the one file.
            with target.open("r+b") as file:
                file.write(text)
                file.truncate()
        else:
            _replace(target, text)
    except (OSError, RuntimeError):
        return "failed"
    return "removed"


def _replace(target: Path, text: bytes) -> None:
    """Write `text` to a new file next to `target`, with its mode, then move it into place."""
    mode = target.stat().st_mode & 0o7777
    handle, draft = tempfile.mkstemp(dir=target.parent, prefix=target.name + ".", suffix=".new")
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(text)
        os.chmod(draft, mode)
        os.replace(draft, target)
    except BaseException:
        Path(draft).unlink(missing_ok=True)
        raise
