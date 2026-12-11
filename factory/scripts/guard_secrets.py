"""The secret files an agent does not read, and the commands that show the GitHub token (#344).

guard.py asks these for each command it reads, and for the AI tool's own read tool. A secret
the agent sees lands in the session's transcript, where a prompt injection could send it out.
The make targets and the app read the files themselves; only the agent's own reads stop.
"""
from __future__ import annotations

import fnmatch
import glob
import os
import posixpath
import re
from collections.abc import Mapping
from pathlib import Path

# The names of secret files, compared in lower case (`.ENV` too). The write rule of guard.py has
# its own list; reading also covers `local.env`, the settings of the local models.
SECRET_NAMES = (".env", ".env.*", "local.env", "*.pem", "*.key", "*.p12", "*.pfx", "id_rsa*",
                "id_ed25519*", "id_ecdsa*", "id_dsa*", ".git-credentials", ".netrc", "_netrc",
                ".credentials.json")
# The shapes a project shares on purpose (`.env.local.example` too): they hold no value.
READ_OK = (".example", ".sample", ".template", ".pub")
# Folders in the home folder whose every file is secret: gh's sign-in (hosts.yml) and the
# factory's own (the agent's token, ~/.config/factory/agent-token).
SECRET_FOLDERS = (".config/gh", ".config/factory")
# Files in the home folder with a common name that hold a sign-in.
SECRET_FILES = (".docker/config.json",)
# Folders in the home folder a search or copy stays out of, as they hold sign-ins (fix round 1,
# I3): the secret folders and files above, and these.
HOLDING_FOLDERS = (".ssh", ".claude", ".aws")
# Sample names that a pattern (`-name '.env*'`, a glob) is held against.
SECRET_SAMPLES = (".env", ".env.local", "local.env", "x.pem", "x.key", "x.p12", "x.pfx", "id_rsa",
                  "id_ed25519", "id_ecdsa", "id_dsa", ".git-credentials", ".netrc")
# The names of key files a search tool does read: ripgrep leaves hidden files (.env) out.
KEY_NAMES = ("*.pem", "*.key", "*.p12", "*.pfx", "id_rsa*", "id_ed25519*", "id_ecdsa*", "id_dsa*")
HOLDS_TAIL = (
    "holds the person's sign-ins (gh, the factory's token, ssh keys, Claude Code's own): an "
    "agent does not search, copy or pack a folder that holds them. Search the project, or name "
    "the files you need.")
PROC_ENVIRON = re.compile(r"^/proc/[^/]+(?:/task/[^/]+)?/environ$")
SECRET_READ_TAIL = (
    "is a secret file. An agent does not read secrets: what it reads lands in the session's "
    "transcript, where a prompt injection could send it out. The make targets and the app read "
    "these files themselves; ask a person if you need to know a value.")
TOKEN_REASON = (
    "this shows the GitHub token (gh auth token, gh auth status --show-token, gh auth "
    "git-credential, git credential fill, printenv of it, or $GH_TOKEN or $GITHUB_TOKEN on the "
    "line). An agent does not read secrets: gh and git use the token themselves.")
TOKEN_NAMES = ("GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN")
TOKEN_EXPANSION = re.compile(r"\$\{?[#!]?(?:" + "|".join(TOKEN_NAMES) + r")(?![A-Za-z0-9_])")
# Programs that show, copy, pack or send the files they are given, or load them into the shell.
# Compared by their base name, in lower case. Editors, ssh and scp are blocked outright already.
READERS = frozenset({
    "cat", "tac", "nl", "less", "more", "most", "pg", "head", "tail", "grep", "egrep", "fgrep",
    "zgrep", "zcat", "rg", "ag", "ack", "sed", "gsed", "awk", "gawk", "mawk", "nawk", "bat",
    "batcat", "strings", "xxd", "hexdump", "hd", "od", "base64", "base32", "basenc", "cut",
    "sort", "uniq", "paste", "column", "fold", "fmt", "pr", "expand", "unexpand", "rev", "diff",
    "sdiff", "diff3", "cmp", "comm", "join", "jq", "yq", "iconv", "split", "csplit", "look",
    "cp", "mv", "rsync", "scp", "install", "ln", "link", "dd", "curl", "wget", "nc", "ncat",
    "tar", "bsdtar", "zip", "7z", "7zz", "gzip", "bzip2", "xz", "zstd", "lz4", "brotli",
    "source", ".", "xclip", "xsel", "pbcopy", "wl-copy", "view", "vi", "vim", "nvim", "nano",
    "emacs", "code", "dotenv"})
# openssl makes keys too (`-keyout key.pem`): only what it is given to read counts.
OPENSSL_INPUTS = ("-in", "-inkey", "-key", "-kfile", "-passin")
GLOB_SIGNS = re.compile(r"[*?\[]")
# An input redirect and its file (`< .env`, `0<.env`, `<> .env`); not `<<`, `<<<` or `<(`.
INPUT_REDIRECT = re.compile(r"(?<![<\\])<>?(?![<(&])\s*(\"[^\"]*\"|'[^']*'|[^\s;&|()<>]+)")
BRACE = re.compile(r"\{([^{}]*,[^{}]*)\}")


def secret_folders() -> list[str]:
    """The secret folders as full paths, in lower case: in the home folder, and where gh's own
    settings name another folder (GH_CONFIG_DIR, XDG_CONFIG_HOME)."""
    home = os.path.expanduser("~")
    folders = [posixpath.join(home, folder) for folder in SECRET_FOLDERS]
    if os.environ.get("GH_CONFIG_DIR"):
        folders.append(os.environ["GH_CONFIG_DIR"])
    if os.environ.get("XDG_CONFIG_HOME"):
        folders += [posixpath.join(os.environ["XDG_CONFIG_HOME"], name) for name in ("gh",
                                                                                     "factory")]
    return [posixpath.normpath(folder).casefold() for folder in folders]


def secret_files() -> list[str]:
    """The secret files of the home folder with a common name, as full paths in lower case."""
    home = os.path.expanduser("~")
    return [posixpath.join(home, name).casefold() for name in SECRET_FILES]


def _secret_name(name: str) -> bool:
    folded = name.casefold()
    if folded.endswith(READ_OK):
        return False
    return any(fnmatch.fnmatchcase(folded, pattern) for pattern in SECRET_NAMES)


def _braces(word: str) -> list[str]:
    """A word with its `{a,b}` groups spread out, as the shell does (at most 64 words)."""
    words, done = [word], []
    while words and len(done) + len(words) <= 64:
        each = words.pop()
        found = BRACE.search(each)
        if found is None:
            done.append(each)
            continue
        words += [each[:found.start()] + part + each[found.end():]
                  for part in found[1].split(",")]
    return done + words


def secret_path(cwd: Path, word: str) -> bool:
    """Does the word name a secret file: by its name, by what a link leads to, by a folder it
    lies in, or by a pattern the shell would match to one?"""
    if not word or "\0" in word:
        return False
    for each in _braces(word):
        full = os.path.expanduser(os.path.expandvars(each))
        full = full if full.startswith("/") else posixpath.join(str(cwd), full)
        found = glob.glob(full) if GLOB_SIGNS.search(full) else [full]
        for place in found:
            if _secret_place(place):
                return True
    return False


def _secret_place(place: str) -> bool:
    places = {posixpath.normpath(place), os.path.realpath(place)}
    for each in places:
        if not os.path.isdir(each) and _secret_name(posixpath.basename(each)):
            return True
        if PROC_ENVIRON.match(each):
            return True
        folded = each.casefold()
        if any(folded == folder or folded.startswith(folder + "/")
               for folder in secret_folders()) or folded in secret_files():
            return True
    return False


def _pattern_secret(word: str) -> bool:
    """A pattern (`.env*`, `*.{pem,py}`) whose last part matches a secret file's name. A last
    part of only `*` is left to the shell's own match (it skips hidden files)."""
    last = posixpath.basename(word)
    if not GLOB_SIGNS.search(last) or not last.strip("*"):
        return False
    return any(fnmatch.fnmatchcase(sample, each.casefold()) for each in _braces(last)
               for sample in SECRET_SAMPLES)


def _holding_places() -> list[str]:
    home = os.path.expanduser("~")
    return [*secret_folders(), *secret_files(),
            *(posixpath.join(home, name).casefold() for name in HOLDING_FOLDERS)]


def holds_secrets(cwd: Path, word: str) -> bool:
    """Does the word name a folder that holds the person's sign-ins: the home folder, ~/.config,
    ~/.ssh, ~/.claude, / and their kind (a search or a copy of it reads them)?"""
    if not word or "\0" in word:
        return False
    for each in _braces(word):
        full = os.path.expanduser(os.path.expandvars(each))
        full = full if full.startswith("/") else posixpath.join(str(cwd), full)
        for place in glob.glob(full) if GLOB_SIGNS.search(full) else [full]:
            for real in {posixpath.normpath(place), os.path.realpath(place)}:
                folded = real.casefold().rstrip("/") + "/"
                if any((held + "/").startswith(folded) for held in _holding_places()):
                    return True
    return False


def _key_folder(folder: str) -> bool:
    """A folder with a key file right in it, which a search tool reads."""
    try:
        names = os.listdir(folder)
    except OSError:
        return False
    return any(fnmatch.fnmatchcase(name.casefold(), pattern) and not name.casefold().endswith(
        READ_OK) for name in names for pattern in KEY_NAMES)


def _candidates(arg: str) -> list[str]:
    """The paths a word may give a reader: the word, the value after `=` (`--file=.env`,
    `if=.env`) and the file after `@` (`-d @.env`, `-F f=@.env`)."""
    found = [] if arg.startswith("-") else [arg]
    if "=" in arg:
        found.append(arg.partition("=")[2])
    if "@" in arg:
        found.append(arg.rpartition("@")[2])
    return [each for each in found if each]


def read_reason(cwd: Path, program: str, args: list[str]) -> str | None:
    """The reason to block one command (its program by base name in lower case, its words) that
    reads a secret file, or None. A `<` before a secret file blocks whatever the program."""
    for at, arg in enumerate(args[:-1]):
        if arg.lstrip("0123456789") in ("<", "<>", "<&") and secret_path(cwd, args[at + 1]):
            return f"{args[at + 1]} {SECRET_READ_TAIL}"
    if program in ("<", "<>") and args and secret_path(cwd, args[0]):
        return f"{args[0]} {SECRET_READ_TAIL}"
    if program == "openssl":
        words = [args[at + 1] for at, arg in enumerate(args[:-1]) if arg in OPENSSL_INPUTS]
        words += [arg.partition(":")[2] for arg in args if arg.startswith(("file:", "env:"))]
    elif program in READERS:
        words = [each for arg in _sources(program, args) for each in _candidates(arg)]
    else:
        return None
    for word in words:
        if secret_path(cwd, word):
            return f"{word} {SECRET_READ_TAIL}"
    for word in _searched(program, args):
        if holds_secrets(cwd, word):
            return f"{word} {HOLDS_TAIL}"
    return None


COPIERS = frozenset({"cp", "mv", "install", "ln", "link", "rsync", "scp"})
SEARCHERS = frozenset({"grep", "egrep", "fgrep", "rg", "ag", "ack"})
PACKERS = frozenset({"tar", "bsdtar", "zip", "7z", "7zz"})
RECURSIVE = re.compile(r"-[A-Za-z]*[rRa][A-Za-z]*|--recursive|--dereference-recursive|--archive"
                       r"|--directories=recurse|-drecurse")
PATTERN_GIVEN = ("-e", "-f", "--regexp", "--file")


def _sources(program: str, args: list[str]) -> list[str]:
    """The words a reader reads. A copier's last word (or its `-t` folder) is its target, which
    the write rule judges (fix round 1, M1: `cp .env.example .env` is a write of .env)."""
    if program not in COPIERS:
        return args
    words, target, skip = [], False, False
    for at, arg in enumerate(args):
        if skip:
            skip = False
        elif arg in ("-t", "--target-directory"):
            target = skip = True
        elif arg.startswith("--target-directory="):
            target = True
        else:
            words.append((at, arg))
    plain = [at for at, arg in words if not arg.startswith("-")]
    last = plain[-1] if plain and not target else None
    return [arg for at, arg in words if at != last]


def _searched(program: str, args: list[str]) -> list[str]:
    """The folders a recursive search, copy or pack goes through (fix round 1, I3); the folder
    the agent is in when a search names none."""
    recursive = any(RECURSIVE.fullmatch(arg) for arg in args)
    if program in SEARCHERS and (recursive or program not in ("grep", "egrep", "fgrep")):
        plain = [arg for arg in args if not arg.startswith("-")]
        given = any(arg in PATTERN_GIVEN or arg.startswith(("--regexp=", "--file="))
                    for arg in args)
        return (plain if given else plain[1:]) or ["."]
    if program in PACKERS or (program in COPIERS and recursive):
        return [arg for arg in args if not arg.startswith("-")]
    return []


def redirect_reason(cwd: Path, command: str) -> str | None:
    """An input redirect from a secret file anywhere on the line, whatever reads it. The guard's
    reader of the line drops input redirects, so the raw text is read here."""
    for found in INPUT_REDIRECT.finditer(command):
        word = found[1].strip("'\"")
        if secret_path(cwd, word):
            return f"{word} {SECRET_READ_TAIL}"
    return None


def path_reason(cwd: Path, path: str) -> str | None:
    """The reason to block the AI tool's read tool on a path, or None."""
    return f"{path} {SECRET_READ_TAIL}" if secret_path(cwd, path) else None


def read_input_reason(cwd: Path, data: Mapping[str, object]) -> str | None:
    """The reason to block an AI tool's read or search tool, or None. `data`: the guard's input,
    `{"tool": "read", "path"}`, with (fix round 1, I6 and M7) more paths or patterns in "paths"
    (Qwen Code's read_many_files), and "search": true for a search tool, whose folder is
    judged too: not one that holds sign-ins, and (as ripgrep reads key files) its "glob", or
    with none, no key file right in it."""
    given, paths, glob_given = data.get("path"), data.get("paths"), data.get("glob")
    listed: list[object] = [given, *(paths if isinstance(paths, list) else [])]
    words = [each for each in listed if isinstance(each, str) and each]
    pattern = glob_given if isinstance(glob_given, str) else ""
    for word in words:
        if secret_path(cwd, word) or _pattern_secret(word):
            return f"{word} {SECRET_READ_TAIL}"
        if data.get("search") is not True:
            continue
        if holds_secrets(cwd, word):
            return f"{word} {HOLDS_TAIL}"
        full = posixpath.join(str(cwd), os.path.expanduser(word))
        if os.path.isdir(full) and (
                (secret_path(cwd, posixpath.join(full, pattern)) or _pattern_secret(pattern))
                if pattern else _key_folder(full)):
            return f"{posixpath.join(word, pattern) if pattern else word} {SECRET_READ_TAIL}"
    return None


def search_input(path: object, pattern: object) -> dict[str, object]:
    """A search tool's call in the guard's words (the adapters'): its folder, the agent's if
    it names none, and its pattern of file names."""
    found: dict[str, object] = {"tool": "read", "path": path if isinstance(path, str) and path
                                else ".", "search": True}
    if isinstance(pattern, str) and pattern:
        found["glob"] = pattern
    return found


def hook_read(cwd: Path, data: Mapping[str, object], note: str) -> tuple[int, str, str]:
    """The hook's answer to a read or search tool, judged in the hook itself, as these are
    called often (#344): exit 2 blocks."""
    why = read_input_reason(cwd, data)
    return (2, "", note + f"guard: {why}\n") if why else (0, "", note)


# gh's options that take no value, wherever they stand (the help and the version).
GH_BOOLS = {"--help", "-h", "--version"}


def gh_commands(args: list[str]) -> list[int]:
    """The places of gh's command words (the group, the action, ...) among the words after gh,
    found as gh (cobra) finds them (fix round 1, C1): an option before a command word takes the
    next word as its value (`-R o/r`, `--hostname h`), unless it has `=` in it, is a short one
    with more letters (`-XPATCH`), or takes none (GH_BOOLS); `--` ends the commands."""
    found: list[int] = []
    at = 0
    while at < len(args):
        word = args[at]
        if word == "--":
            break
        if word.startswith("-"):
            takes = "=" not in word and word not in GH_BOOLS and (
                word.startswith("--") or len(word) == 2)
            if takes and len(args) - at - 1 <= 1:
                break
            at += 2 if takes else 1
            continue
        if word:
            found.append(at)
        at += 1
    return found


def token_reason(program: str, args: list[str], gh: bool) -> str | None:
    """The reason to block a command that prints the GitHub token, or None. `gh`: the program
    is gh, in any case. A gh option may stand before `auth` or its action (fix round 1, C1)."""
    if gh:
        plain = [args[at].casefold() for at in gh_commands(args)]
        if plain[:1] == ["auth"] and {"token", "git-credential"} & set(plain[1:]):
            return TOKEN_REASON
        if plain[:1] == ["auth"] and "status" in plain[1:] and any(
                arg.startswith("--show-token") or re.fullmatch(r"-[A-Za-z]*t(?:[A-Za-z]*|=.*)", arg)
                for arg in args):
            return TOKEN_REASON
        return None
    if program == "git":
        sub = (git_parts(args)[0] or "").casefold()
        if sub == "credential" or sub.startswith("credential-"):
            return TOKEN_REASON
        return None
    if program == "printenv":
        names = [arg for arg in args if not arg.startswith("-")]
        if any(name in TOKEN_NAMES for name in names):
            return TOKEN_REASON
    return None


QUOTED_HEREDOC = re.compile(r"<<-?[ \t]*(['\"])([^'\"\n]+)\1[^\n]*\n")
LOCKED_NAMES = re.compile("|".join([*TOKEN_NAMES, "GIT_CONFIG", "CLAUDECODE"]), re.IGNORECASE)


def _expanded_text(command: str) -> str:
    """The line without what the shell leaves as it is: single-quoted text (outside double
    quotes) and the body of a heredoc with a quoted end word (fix round 1, M2)."""
    while (found := QUOTED_HEREDOC.search(command)) is not None:
        end = re.compile(r"^\t*" + re.escape(found[2]) + r"[ \t]*$", re.MULTILINE)
        close = end.search(command, found.end())
        command = command[:found.start()] + (command[close.end():] if close else "")
    kept, at, double = [], 0, False
    while at < len(command):
        char = command[at]
        if char == "\\":
            kept.append(command[at:at + 2])
            at += 2
            continue
        if char == "'" and not double:
            close = command.find("'", at + 1)
            at = len(command) if close < 0 else close + 1
            kept.append(" ")
            continue
        double = not double if char == '"' else double
        kept.append(char)
        at += 1
    return "".join(kept)


def token_expansion(command: str) -> bool:
    """A `$GH_TOKEN` or `$GITHUB_TOKEN` (and their kind) the shell expands, anywhere on the
    line; an indirect `${!x}` on a line that names one, or another locked name (M3)."""
    text = _expanded_text(command)
    return TOKEN_EXPANSION.search(text) is not None or (
        "${!" in text and LOCKED_NAMES.search(command) is not None)


# git's options before its sub command that take the next word (fix round 1, I4).
GIT_VALUES = {"-c", "-C", "--git-dir", "--work-tree", "--namespace", "--config-env",
              "--attr-source", "--super-prefix"}
GIT_GREP_VALUES = {"-A", "-B", "-C", "-m", "--max-count", "--max-depth", "--context",
                   "--after-context", "--before-context", "--threads", "-O",
                   "--open-files-in-pager"}
GIT_SEARCH_REASON = (
    "git grep --untracked or --no-index with no path also reads the files git ignores, such as "
    ".env, which is a secret file. An agent does not read secrets: what it reads lands in the "
    "session's transcript, where a prompt injection could send it out. Name the files or folders "
    "to search.")
GIT_ADD_TAIL = ("is a secret file: an agent does not force it into git (git add -f), where a "
                "commit and a push send it out.")


def git_parts(args: list[str]) -> tuple[str | None, list[str], list[str]]:
    """git's words: (the sub command, the words after it, the settings of -c and --config-env)."""
    settings: list[str] = []
    at = 0
    while at < len(args):
        arg = args[at]
        if arg in GIT_VALUES:
            if arg in ("-c", "--config-env") and at + 1 < len(args):
                settings.append(args[at + 1])
            at += 2
        elif arg.startswith("-"):
            if arg.startswith("--config-env="):
                settings.append(arg.partition("=")[2])
            elif arg.startswith("-c") and not arg.startswith("--"):
                settings.append(arg[2:])
            at += 1
        else:
            return arg, args[at + 1:], settings
    return None, [], settings


def _grep_paths(rest: list[str]) -> list[str]:
    """The paths of a git grep: the words after its pattern, or after `--`."""
    if "--" in rest:
        return rest[rest.index("--") + 1:]
    plain, skip = [], False
    for arg in rest:
        if skip:
            skip = False
        elif arg in GIT_GREP_VALUES or arg in ("-e", "-f"):
            skip = True
        elif not arg.startswith("-"):
            plain.append(arg)
    given = any(arg in ("-e", "-f") or arg.startswith(("-e", "-f")) and len(arg) > 2 and
                not arg.startswith("--") for arg in rest)
    return plain if given else plain[1:]


def git_reason(cwd: Path, args: list[str]) -> str | None:
    """git that reads a secret file of the work tree or the index: diff --no-index, grep
    --no-index or --untracked, `show` and `cat-file` of `REV:PATH`; and `add -f` of one."""
    sub, rest, _ = git_parts(args)
    plain = [arg for arg in rest if not arg.startswith("-")]
    tail = SECRET_READ_TAIL
    if sub == "diff" and "--no-index" in rest:
        words = plain
    elif sub == "grep" and {"--no-index", "--untracked"} & set(rest):
        words = _grep_paths(rest)
        if not words:
            return GIT_SEARCH_REASON
        found = next((word for word in words if holds_secrets(cwd, word)), None)
        if found:
            return f"{found} {HOLDS_TAIL}"
    elif sub in ("show", "cat-file"):
        words = [re.sub(r"^[0-3]:", "", arg.partition(":")[2]) for arg in plain if ":" in arg]
    elif sub == "add" and any(arg == "--force" or re.fullmatch(r"-[A-Za-z]*f[A-Za-z]*", arg)
                              for arg in rest):
        words, tail = plain, GIT_ADD_TAIL
    else:
        return None
    found = next((word for word in words if secret_path(cwd, word)), None)
    return f"{found} {tail}" if found else None


def runner_reason(cwd: Path, commands: list[list[str]]) -> str | None:
    """xargs running a reader (cat, grep, cp and the like) on a line that names a secret file
    or a folder of sign-ins anywhere: the files come in on its standard input (fix round 1)."""
    if not any(posixpath.basename(word).casefold() == "xargs" and any(
            posixpath.basename(each).casefold() in READERS for each in words[at + 1:])
               for words in commands for at, word in enumerate(words)):
        return None
    for words in commands:
        for word in words:
            if word.startswith("-"):
                continue
            if secret_path(cwd, word) or _pattern_secret(word):
                return f"{word} {SECRET_READ_TAIL}"
            if holds_secrets(cwd, word):
                return f"{word} {HOLDS_TAIL}"
    return None
