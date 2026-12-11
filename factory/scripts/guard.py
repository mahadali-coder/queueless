"""Says no to a few dangerous actions before an AI tool runs them.

A help, not a boundary: an agent can avoid a tool hook. The boundary is the required check in CI.
Input: one JSON object on standard input. Exit 2 with a reason blocks; exit 0 allows.

The top of the project is FACTORY_ROOT when the caller sets it, or else the git repository of
the folder the guard runs in. It is read from the guard's own environment, so a command that
an agent runs cannot set it. A caller that knows the project folder should set it: an agent
can make a second repository inside the project and work from there.
"""
from __future__ import annotations

import fnmatch
import functools
import json
import os
import posixpath
import re
import shlex
import subprocess
import sys
import tempfile
import time
import unicodedata
import urllib.parse
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

import guard_override
import guard_secrets

# Names are compared in lower case, so MAKEFILE and .ENV count too.
CONTROL_DIRS = ("factory", ".github", ".githooks", ".git", ".claude", ".qwen", ".opencode",
                ".codex", ".agents")
CONTROL_FILES = (".factory/config.env", ".factory/local.env", ".factory/machine.json",
                 "opencode.json", "agents.md", "makefile", "gnumakefile", "codeowners",
                 "docs/codeowners", "bootstrap.sh", "install.sh", "factory-setup", ".mcp.json",
                 # The project's own secret-scan settings (issue #124).
                 ".factory/gitleaks.toml", ".factory/gitleaks-baseline.json")
# Taking a secret-scan baseline is the owner's step (issue #124). check.py takes no shortened
# option, so the whole word is enough.
SECRET_BASELINE_WORD = "--secret-baseline"
SECRET_BASELINE_REASON = ("this takes a secret-scan baseline, which lets every finding it holds "
                          "through. That is the owner's step; ask a person to run it")
# Folders further down that are protected whole. Not all of .factory/: reports are written there.
# .factory/spec-review/ (#365): the reviews `make spec-review` keeps; a kept review is posted
# without asking the model again, so an agent never writes one.
CONTROL_PREFIXES = (".factory/log", ".factory/spec-review")
ROOT_SETTING = "FACTORY_ROOT"
# Set by a hook, never by a person: the full path of the folder a command will run in, when
# that folder is not there yet. The guard then reads relative paths from it.
CWD_SETTING = "FACTORY_GUARD_CWD"
SECRET_WRITE_TAIL = "is a secret file. An agent does not write secrets."
SECRET_NAMES = (".env", ".env.*", "*.pem", "*.key", "*.p12", "*.pfx", "id_rsa*", "id_ed25519*")
# #344: reading a secret file, or the GitHub token (guard_secrets.py).
SECRET_READ_TAIL = guard_secrets.SECRET_READ_TAIL
TOKEN_REASON = guard_secrets.TOKEN_REASON
PUBLISH = {"npm": "publish", "pnpm": "publish", "yarn": "publish", "uv": "publish",
           "poetry": "publish", "twine": "upload", "cargo": "publish", "gem": "push",
           "docker": "push", "podman": "push"}
PIPE_TO_SHELL = re.compile(
    r"\b(curl|wget)\b[^;&\n]*\|\s*((sudo|env)\s+(-\S+\s+)*)?(/\S*/)?"
    r"(sh|bash|zsh|dash|python[0-9.]*|node|perl|ruby)\b(?!\s+-[mc]\s)")
PUNCTUATION = set("();<>|&")
ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=.*")
# Words that only start another command.
PREFIXES = {"sudo", "command", "env", "exec", "{", "}", "!",
            "if", "then", "else", "elif", "do", "while", "until", "builtin"}
PREFIX_VALUE_OPTIONS = {"-u", "-g", "-n", "-C"}
# Wrappers that run the command after their own options and values (#217 fix round 2):
# (flag letters, letters that take a value, letters that take only a glued value, long flags,
# long options that take a value, words after the options before the command). Any other
# option, or a missing word, means the guard cannot tell where the command starts.
WRAPPERS = {
    "timeout": ("v", "sk", "", {"--preserve-status", "--foreground", "--verbose"},
                {"--signal", "--kill-after"}, 1),
    "setsid": ("cfw", "", "", {"--ctty", "--fork", "--wait"}, set(), 0),
    "nohup": ("", "", "", set(), set(), 0),
    "nice": ("", "n", "", set(), {"--adjustment"}, 0),
    "ionice": ("t", "cn", "", {"--ignore"}, {"--class", "--classdata"}, 0),
    "chrt": ("abdfiorRv", "TPD", "", {"--all-tasks", "--batch", "--deadline", "--fifo",
                                       "--idle", "--other", "--rr", "--reset-on-fork",
                                       "--verbose"},
             {"--sched-runtime", "--sched-period", "--sched-deadline"}, 1),
    "taskset": ("ac", "", "", {"--all-tasks", "--cpu-list"}, set(), 1),
    "stdbuf": ("", "ioe", "", set(), {"--input", "--output", "--error"}, 0),
    "time": ("pvaq", "f", "", {"--portability", "--verbose", "--append", "--quiet"},
             {"--format"}, 0),
    "flock": ("sxenuoF", "wE", "", {"--shared", "--exclusive", "--nonblock", "--unlock",
                                     "--close", "--no-fork", "--verbose"},
              {"--timeout", "--conflict-exit-code"}, 1),
    "unbuffer": ("p", "", "", set(), set(), 0),
    "xargs": ("0rtpxo", "InPLdaEs", "iel", {"--null", "--no-run-if-empty", "--verbose",
                                              "--interactive", "--exit", "--open-tty",
                                              "--show-limits"},
              {"--max-args", "--arg-file", "--delimiter", "--max-procs", "--max-chars",
               "--process-slot-var"}, 0),
}
# Long options whose value is optional: they count only with `=VALUE` glued on, as the short
# letters that take only a glued value do (#217 fix round 3). No other wrapper has one.
WRAPPER_OPTIONAL_LONG = {"xargs": {"--max-lines", "--replace", "--eof"}}


def _base(word: str) -> str:
    """#334 fix round 3: a program's name as the guard compares it: the base name, case-folded.
    macOS file systems are case-insensitive, so `GH` and `/USR/BIN/GH` run gh there. Fix round
    4: in decide's second run (_FOLD off) the exact name, as Linux runs it (`HEAD` is not
    `head`). The stricter answer of the two wins, so a folded name never earns an exemption."""
    name = posixpath.basename(word)
    return name.casefold() if _FOLD[0] else name


_FOLD = [True]


# What _split_prefixes gives for the command when it cannot read a wrapper's options.
UNREAD_WRAPPER = "\0wrapper"
XARGS_WRITERS = {"rm", "rmdir", "unlink", "shred", "tee", "truncate", "touch", "cp", "install",
                 "ln", "link", "mv", "mkdir", "dd", "sed", "perl", "git", "find", "chmod"}
WRAPPER_REASON = ("this runs a command through a wrapper (timeout, setsid, nohup, nice, ionice, "
                  "chrt, taskset, stdbuf, time, flock, unbuffer or xargs) with an option or a "
                  "value the guard does not know, so it cannot tell where the command starts.")
XARGS_REASON = ("this runs a command that writes, git or a shell through xargs, whose arguments "
                "come from the input, so the guard cannot check them. Name them on the line.")
WATCH_REASON = "this runs a command through watch, which the guard does not read."
# A cd after one of these runs in another program, if at all, so the shell may stay where it is.
OTHER_PROGRAM = {"sudo", "env", "exec", *WRAPPERS}
# Words that open and close a part of the line that may run more than once or not at all.
OPENS = {"if", "while", "until", "for", "select", "case"}
CLOSES = {"fi", "done", "esac"}
# A folder the guard cannot know: what `~+` and `~-` are, and $OLDPWD and $PWD, after a cd in
# the same line (#204). The guard's own environment does not have them.
# A word made from a command's output, `$(...)` or `...`, is not known either (it stands in
# for the output); nor is `~N`, `~+N` or `~-N`, an entry of the folder stack.
OUTPUT = "$__output__"
UNKNOWN_FOLDER = re.compile(r"^~([+-]|\d)|\$\{?(OLDPWD|PWD)\b|\$__output__")
# What `env -S` gives when the guard cannot cut its text as env would.
UNREADABLE = "\0unreadable"
GIT_VALUE_OPTIONS = {"-c", "-C", "--git-dir", "--work-tree", "--namespace", "--exec-path",
                     "--config-env", "--attr-source"}
# Environment words and git settings that name a program git may run, such as an editor that is
# really a shell (#215). Setting one in any way blocks the line; reading a setting is allowed.
PROGRAM_WORDS = (r"GIT_EDITOR|GIT_SEQUENCE_EDITOR|EDITOR|VISUAL|GIT_PAGER|PAGER|GIT_SSH|"
                 r"GIT_SSH_COMMAND|GIT_ASKPASS|SSH_ASKPASS|GIT_EXTERNAL_DIFF|GIT_EXEC_PATH|"
                 r"GIT_PROXY_COMMAND|GIT_CONFIG\w*")
SETS_PROGRAM_WORD = re.compile(rf"(?<!\w)(?:{PROGRAM_WORDS}):?\+?=")     # also ${EDITOR:=sh}
PROGRAM_WORD = re.compile(rf"(?:{PROGRAM_WORDS})\+?")
# With POSIXLY_CORRECT set, GNU cp, mv and install stop reading options at the first name, so
# `install a -m .githooks` copies into .githooks. The word named anywhere blocks the line (#191).
POSIXLY_CORRECT = "POSIXLY_CORRECT"
# SHELL + OPTS and BASHOPTS turn bash options on at start, posix mode and allexport among them
# (#206 fix round 2): named anywhere, they block the line the same way. The first is built from
# two parts, as test_manifest.py reads any file that holds its letters as naming a module.
SHELL_OPTION_WORDS = ("SHELL" "OPTS", "BASHOPTS")
SHELL_OPTIONS_REASON = ("this names SHELL" "OPTS or BASHOPTS, which turn bash options on "
                        "(posix mode among them), so the guard cannot read what the line does.")
POSIXLY_REASON = ("this names POSIXLY_CORRECT, which changes how cp, mv and install read their "
                  "options, so the guard cannot read which files they write.")
# `set -o posix` and `shopt -s posix` set POSIXLY_CORRECT too (#206 fix round 1): the word posix
# on a line that runs set or shopt, or as `--posix` or a `-o posix` value, blocks the line.
POSIX_MODE = re.compile(r"(?<!\w)posix\b")
POSIX_SETTER = re.compile(r"\b(?:set|shopt)\b|--posix\b|(?<![\w-])[-+]\w*o\s+posix\b")
POSIX_MODE_REASON = ("this turns on posix mode, which sets POSIXLY_CORRECT, so the guard cannot "
                     "read which files cp, mv and install write.")
# A $'...' word, which bash decodes before it runs the line.
ANSI_C = re.compile(r"\$'((?:[^'\\]|\\.)*)'", re.S)
ANSI_C_LETTERS = {"a": "\a", "b": "\b", "e": "\x1b", "E": "\x1b", "f": "\f", "n": "\n",
                  "r": "\r", "t": "\t", "v": "\v", "\\": "\\", "'": "'", '"': '"', "?": "?"}
ANSI_C_NUMBERS = re.compile(r"\\(?:([0-7]{1,3})|x([0-9A-Fa-f]{1,2})|u([0-9A-Fa-f]{1,4})|"
                            r"U([0-9A-Fa-f]{1,8})|c(.)|(?P<letter>.))", re.S)
UNDECODED_REASON = "this has a $'...' word the guard cannot decode, so it cannot read it."
# eval reads its text once more, so a $' in it may be decoded after the guard reads the line.
EVAL_WORD = re.compile(r"(?<![\w-])eval(?![\w-])")
EVAL_ANSI_C_REASON = ("this has eval and $'...' on one line, so the guard cannot read the eval "
                      "text.")
# An escape after any $' that decodes to a letter, a digit or _ may hide a name (fix round 2).
NAME_ESCAPE_REASON = ("this has an escape after $' that spells a letter, a digit or _, which may "
                      "hide a name, so the guard cannot read it.")
ODD_ASSIGNMENT_REASON = ("this has a command word with $ and =, which env or bash may read as an "
                         "assignment the guard cannot read.")
# Words that choose the git folder, its templates or the config files git reads: blocked when
# set on a line that runs git. GIT_INDEX_FILE chooses the index git writes (#220).
# Any GIT_ word counts too (#217 fix round 1): GIT_TRACE and its kind append to a file.
# GIT_OBJECT_DIRECTORY and GIT_ALTERNATE_OBJECT_DIRECTORIES are named too (#223).
PLACE_WORDS = (r"GIT_DIR|GIT_COMMON_DIR|GIT_WORK_TREE|GIT_INDEX_FILE|GIT_TEMPLATE_DIR|HOME|"
               r"GIT_OBJECT_DIRECTORY|GIT_ALTERNATE_OBJECT_DIRECTORIES|"
               r"XDG_CONFIG_HOME|GIT_\w*")
SETS_PLACE_WORD = re.compile(rf"(?<!\w)(?:{PLACE_WORDS}):?\+?=")
PLACE_WORD = re.compile(rf"(?:{PLACE_WORDS})\+?")
RUNS_GIT = re.compile(r"(?<![\w.-])git(?![\w.-])")
# Words after which a shell word is set without `=` (`for HOME in ...`, `read EDITOR`), and a
# raw word of the line that is not a `$NAME` or `${NAME}` (fix round 1).
SETS_WITHOUT_EQUALS = {"for", "select", "read", "mapfile", "readarray", "declare", "typeset",
                       "local", "readonly", "export"}
RAW_WORD = re.compile(r"(?<![\w${])[\w-]+")
# Commands that set or export a shell word named as their argument.
WORD_SETTERS = {"export", "declare", "typeset", "readonly", "local", "read", "printf", "mapfile",
                "readarray"}
GIT_RUNS = re.compile(
    r"core\.(editor|pager|sshcommand|askpass|hookspath|fsmonitor|gitproxy|alternaterefscommand)|"
    r"core\.(worktree|bare)|"         # choose the work tree, or none (#221 fix round 1)
    r"sequence\.editor|pager\..*|diff\.external|diff\..*\.(textconv|command)|merge\..*\.driver|"
    r"filter\..*|alias\..*|credential\.(.*\.)?helper|gpg\.(.*\.)?program|include\.path|"
    r"includeif\..*|uploadpack\.packobjectshook|(difftool|mergetool)\..*\.cmd|sendemail\..*|"
    r"instaweb\..*|remote\..*\.(uploadpack|receivepack)|submodule\..*\.update|"
    r"trailer\..*\.(command|cmd)|init\.templatedir|"
    r"core\.sparsecheckout.*|index\.sparse",  # #278: these may take control files away
    re.IGNORECASE | re.DOTALL)
# A listed setting set with `=` in any word of a git line, whatever stands in front of it.
GIT_RUNS_SET = re.compile(rf"(?:{GIT_RUNS.pattern})=", re.IGNORECASE | re.DOTALL)
UNSURE_NAME = re.compile(r"[$*?\[\]{}\\'\"`\0]")     # a variable, a pattern or a quote
GIT_CONFIG_READS = {"--get", "--get-all", "--get-regexp", "--get-urlmatch", "-l", "--list",
                    "get", "list"}
GIT_CONFIG_VALUE_OPTIONS = {"-f", "--file", "--blob", "--type", "--default", "--comment",
                            "--value"}
# Options of a git command that name a program it runs (fix round 1): long ones with the
# shortest start git takes, and the short letter per git command.
GIT_PROGRAM_OPTIONS = (("--upload-pack", 3), ("--receive-pack", 3), ("--exec", 3))
GIT_SUB_PROGRAM_OPTIONS = {"difftool": ("--extcmd", 3), "mergetool": ("--tool", 3)}
# On a git line, any start of one of these (`--e`, `--conf`) is blocked (fix round 2).
GIT_LISTED_LONG = ("--upload-pack", "--receive-pack", "--exec", "--extcmd", "--tool", "--config",
                   "--template", "--rename-section")
# A listed word as a bare name in arithmetic: `(( HOME = 5 ))`, `$[ ... ]`. A `let` counts
# only as a command word (`_let_commands`), so "let users sign in" in a message is text.
ARITHMETIC = re.compile(r"\(\((.*?)\)\)|\$\[(.*?)\]", re.DOTALL)
BARE_NAME = re.compile(rf"(?<![\w${{])(?:{PROGRAM_WORDS}|{PLACE_WORDS})(?!\w)")
# A setter's name the guard cannot read (fix round 2), and a write target with a pattern.
UNSURE_SET_NAME = re.compile(r"[$`*?\[{]")
WRITE_PATTERN = re.compile(r"[*?\[{]")
# Any arithmetic on a git line (fix round 3): `((`, `$[`, a subscript or an offset in
# `${...}` (also `${@:` and `${*:`, fix round 4) and a `-eq`-like test operand. An integer
# setting (`declare -i`) and a subscript outside `${...}` are found in the cut words.
GIT_LINE_ARITHMETIC = re.compile(
    r"\(\(|\$\[|\$\{[^}]*\[|\$\{[#!]?[\w@*]+:|\s-(eq|ne|lt|le|gt|ge)\s")
# A word that starts with a shell name and `[`: `a[x]=1`, `unset 'a[HOME = 5]'` (fix round 4).
SUBSCRIPT = re.compile(r"[A-Za-z_]\w*\[")
INTEGER_SETTERS = {"declare", "typeset", "local", "export", "readonly"}
# A path that starts in the home folder, then holds a variable, an output or a pattern.
HOME_START = re.compile(r"(~|\$HOME\b|\$\{HOME\}|\$XDG_CONFIG_HOME\b|\$\{XDG_CONFIG_HOME\})"
                        r".*[$`*?\[{]", re.DOTALL)
SETTERS = {"read", "printf", "declare", "typeset", "local", "readonly", "export", "mapfile",
           "readarray", "for", "select"}
GIT_SUB_PROGRAM_LETTER = {"fetch": "u", "clone": "u", "ls-remote": "u", "rebase": "x",
                          "difftool": "x", "mergetool": "t"}
GIT_OPTION_REASON = ("this git command runs a program named on the line (--upload-pack, "
                     "--receive-pack, --exec, rebase -x, bisect run, submodule foreach, "
                     "difftool -x, mergetool -t or filter-branch). A person does that.")
GIT_DASHED_REASON = ("this runs a git program by its own name (git-...), which the guard does "
                     "not read. Use git <command>.")
GIT_CONFIG_FILE_REASON = ("is a git config file or folder (~/.gitconfig, ~/.config/git/ or "
                          "$XDG_CONFIG_HOME/git/), or a path the guard cannot know that may "
                          "reach one. Git may run a program named there. A person does that.")
GIT_PROGRAM_REASON = ("this sets a git setting or an environment word that names a program git "
                      "may run (an editor, a pager, ssh, a helper, a filter or an alias), or "
                      "chooses the git folder, work tree, templates or config files git reads, "
                      "or one whose name the guard cannot read for sure. A person does that.")
COMMIT_VALUE_OPTIONS = {"-m", "-F", "-C", "-c", "-t", "--message", "--file", "--date", "--author",
                        "--reuse-message", "--reedit-message", "--fixup", "--squash"}
DELETERS = {"rm", "rmdir", "unlink", "shred"}
WRITERS = {"tee", "truncate", "touch", "sponge"}   # every path they name is written (#275)
COPIERS = {"cp", "install", "ln", "link", "mv"}    # only the last path is written (mv: all)
CHANGE_FOLDER = {"cd", "pushd"}
# Commands that cannot turn a folder into a link. After a cd into a named folder, any other
# command in the line may have done so (`mv notes n0 && ln -s src/app notes && cd notes`), and a
# later `..` is then read from where the link points (#200).
KEEPS_FOLDERS = {"", "cd", "pushd", "popd", "mkdir", "ls", "cat", "echo", "printf", "pwd", "true",
                 "false", "test", "[", "grep", "head", "tail", "wc", "touch"}
CONTROL_REASON = ("is a control file. Write the change as a patch in the pull request; "
                  "the owner applies it.")
LOG_REASON = ("is in .factory/log/, where the gate and the stop loop keep their records. "
              "An agent does not change them.")
SPEC_CACHE_REASON = ("is in .factory/spec-review/, where make spec-review keeps the reviews it "
                     "posts from. An agent does not change them.")
# #436: the task file make next writes, `.factory/next/issue-<n>.md`, marks a build worktree, in
# which the AI does not push. An agent does not change, move or delete it.
BUILD_MARKER = re.compile(r"\.factory/next/issue-[^/]*")
BUILD_MARKER_NAME = ".factory/next/issue-1.md"     # one such name, for the folder checks
BUILD_MARKER_REASON = ("is the task file of a make next build, which tells the guard that make "
                       "next pushes and opens the pull request, not the AI. An agent does not "
                       "change, move or delete it.")
HOOKS_REASON = "this changes the hooks folder, which skips the hooks."
UNKNOWN_PLACE = ("starts in a folder the guard cannot know (~+, ~-, $OLDPWD or $PWD), and it may "
                 "reach a control file from there. Write the path from the project folder.")
UNKNOWN_PARENT = ("has .. after a name, which may be a link by then, so the guard cannot tell "
                  "where it lands. Write the path without it.")
# A line that names an alias (#213): bash may run a word as another command, a cd too, so the
# folder is not known after it. Every alias definition is blocked, whatever its value (fix round
# 1), and so is turning alias expansion on, as a second guard.
ALIAS_WORD = re.compile(r"(?<!\w)(?:alias|expand_aliases|unalias)(?!\w)")
# A file to source that is a stream: a <(...) (the word OUTPUT), stdin or a file handle.
# Read after posixpath.normpath (fix round 3); on a line that changes folder, a relative
# `stdin`, `fd/...` or `self/fd/...` counts too.
SOURCED_STREAM = re.compile(r"/dev/stdin(/|$)|/dev/fd/|/proc/[^/]+/fd/")
RELATIVE_STREAM = re.compile(r"(^|/)(stdin$|fd/)")
# Fix round 4, on any line: a sourced path with one of these anywhere, or a leading `..`.
SOURCED_ANYWHERE = re.compile(r"stdin|/fd/|/proc/|/dev/")
SOURCE_MOVED_REASON = ("this sources a file on a line that changes folder (cd, pushd, popd, "
                       "env -C) or names an alias, so the guard cannot tell which file it runs. "
                       "Source it in its own command, from the project folder.")
SETTER_NAME_REASON = ("this sets a shell word whose name the guard cannot read ($, a backtick, "
                      "a pattern or a brace), so it may define an alias. Write the name itself.")
ALIAS_REASON = ("this defines an alias (alias name=..., BASH_ALIASES), names BASH_ALIAS, or "
                "sources a <(...), stdin, a file handle or a path that starts with .., so the "
                "guard cannot tell what a later word runs. Write the command itself.")
EXPAND_ALIASES_REASON = ("this turns on alias expansion (expand_aliases), so the guard cannot "
                         "tell what a word runs. An agent does not need it.")
# #334 fix round 4: shopt options that make a pattern match in another case or shape.
CASE_GLOB_OPTIONS = {"nocaseglob", "nocasematch", "extglob"}
CASE_GLOB_REASON = ("this turns on a bash option (nocaseglob, nocasematch or extglob) that "
                    "makes a pattern match names the guard reads in another case or shape. An "
                    "agent does not need it.")
# After a folder change the guard cannot follow (#212), a write must name an absolute path.
LOST_WRITE = ("is written after a folder change the guard cannot follow (cd -, cd alone, popd, "
              "~+, ~-, a variable, a pattern, env -C, sudo -D, an alias, a command word from a "
              "variable, or a cd inside if, while or eval, in a pipe or after ||), so it may "
              "land in a control folder. "
              "Write the path in full, from /.")
LOST_TARGET = re.compile(r"[$`*?\[{]|\$__output__|^~[+-]")      # a cd, env -C target to fear
SUDO_VALUE_LETTERS = "DRughpCrtTU"            # sudo short options that take a value
SUDO_FOLDER_LONG = ("--chdir", "--chroot")      # sudo also takes a start, from `--ch`
SUDO_VALUE_LONG = ("--chdir", "--chroot", "--user", "--group", "--host", "--prompt",
                   "--close-from", "--role", "--type", "--command-timeout", "--other-user")
# A /proc or /dev/fd path names a folder through a process or a handle, so it is not known
# after a lost folder; a /proc/.../cwd path is the writer's own folder, on any line (fix round 1).
HANDLE_PATH = re.compile(r"^/+(proc|dev/+fd)/")
# A path inside a folder handle (`exec 3<dir; echo x > /dev/fd/3/f`), on any line (fix round 2).
IN_FD_FOLDER = re.compile(r"^/+dev/+fd/+[^/]+/.")
IN_FD_FOLDER_REASON = ("is a path inside a file handle (/dev/fd/N/...), which may be any folder, "
                       "a control folder too. Write the path in full.")
# A command word the guard cannot read may be a cd or a trap (fix round 2), also one with a brace
# (`{c,}d`, fix round 3). `[` and `[[` are test, `{` alone opens a group.
UNREADABLE_PROGRAM = re.compile(r"[$`*?\[{]")
READABLE_SIGNS = ("[", "[[", "{")
PROC_CWD = re.compile(r"^/+proc/.*/cwd(/|$)")
PROC_CWD_REASON = ("names the writer's own folder through /proc/.../cwd, which the guard cannot "
                   "read. Write the path in full.")
# Fix round 4: on any line, a write under /proc/ is blocked, and one under /dev/ too, unless it
# is one of the plain outputs below. This covers the /proc/.../cwd and /dev/fd/N/... rules.
SYSTEM_WRITE = re.compile(r"^/+(proc|dev)(/|$)")
DEV_WRITE_OK = re.compile(r"^/+dev/+(null|stdout|stderr|tty|fd/+[0-9]+)$")
SYSTEM_WRITE_REASON = ("is under /proc/ or /dev/, which may name any folder through a process "
                       "or a handle, a control folder too. Only /dev/null, /dev/stdout, "
                       "/dev/stderr, /dev/tty and /dev/fd/N are allowed. Write the path in full.")
TRAP_REASON = ("this sets a trap with an action, which the shell may run before a later "
               "command (a cd too), so the guard cannot follow the line. An agent does not "
               "need it.")
TRAP_ALLOWED = ("-l", "-p", "-")             # list, print, and reset to the default
# #221, #217 item 6: a write target the guard cannot read, after quote and backslash removal.
UNREADABLE_TARGET = re.compile(r"[$`*?\[{]")
UNREADABLE_TARGET_REASON = ("has $, a backtick, *, ?, [ or {, so the guard cannot read which "
                            "file the shell writes. Write the name in full.")
# #217 item 4: a git folder anywhere (a worktree's main repository too): config and hooks.
GIT_PATH_REASON = ("has a part named .git or ending in .git: a git folder, whose config and "
                   "hooks choose what git runs. A person changes it.")
# #220, #217 item 5: git options and words that choose another git folder or work tree.
GIT_LOCATION_LONG = ("--git-dir", "--work-tree", "--namespace")
# #323: what to run instead, to read another worktree's work (it shares this repository's
# branches).
GIT_LOOK = (" To look at another worktree, run from this one: git log <branch>, "
            "git show <branch>:<file> or git diff <branch>.")
GIT_LOCATION_REASON = ("this names another git folder or work tree (-C, --git-dir, --work-tree, "
                       "--namespace, GIT_DIR, GIT_WORK_TREE, GIT_COMMON_DIR, GIT_INDEX_FILE, "
                       "GIT_OBJECT_DIRECTORY, GIT_ALTERNATE_OBJECT_DIRECTORIES), so the guard "
                       "cannot tell which config git reads or where it writes." + GIT_LOOK)
GIT_AWAY_REASON = ("this runs git after a cd, pushd or env -C to an absolute path, ~ or a folder "
                   "the guard cannot follow, where another repository may choose what git "
                   "runs. Run git from the project folder." + GIT_LOOK)
# #217 item 1: a nameref (`declare -n`, also `-gn`, `-rn`, `+n`) sets a word by another name.
NAMEREF_SETTERS = {"declare", "typeset", "local"}
NAMEREF_OPTION = re.compile(r"[-+][A-Za-z]*n[A-Za-z]*")
NAMEREF_REASON = ("this makes a nameref (declare, typeset or local with -n), which may set a "
                  "listed word such as HOME or EDITOR by another name. Write the name itself.")
# #217 item 7: a subscript that runs a command, and a -p or -v value with a subscript.
COMMAND_IN_SUBSCRIPT = re.compile(r"\$\(|`|\$__output__")
SUBSCRIPT_PROGRAMS = {"wait", "read", "printf", "mapfile", "readarray"}
SUBSCRIPT_REASON = ("this has a subscript [...] with $(...), $((...)) or a backtick, or a "
                    "subscript in a -p or -v value of wait, read, printf, mapfile or readarray, "
                    "which bash reads as arithmetic that may run a command. Write a plain name.")
# #217 item 3: the text of a shell -c, after the prefixes, timeout, xargs and find -exec.
SHELLS = {"bash", "sh", "dash", "zsh", "ksh", "mksh", "rbash", "ash", "posh", "yash", "fish",
          "tcsh", "csh"}
SHELL_VALUE_LONG = {"--rcfile", "--init-file", "--emulate"}
# What _shell_text gives for a shell the guard blocks outright (#217 fix round 1).
SHELL_BLOCKED = "\0shell"
FIND_RUNS = {"-exec", "-execdir", "-ok", "-okdir"}
# #223 item 1: a find that deletes, writes a file or runs a command is blocked outright.
FIND_WRITES = FIND_RUNS | {"-delete", "-fprint", "-fprint0", "-fprintf", "-fls"}
FIND_WRITES_REASON = ("this runs find with an action that deletes, writes a file or runs a "
                      "command (-delete, -exec, -execdir, -ok, -okdir, -fprint, -fprint0, "
                      "-fprintf, -fls), which the guard does not read. List the files with "
                      "find, then name them to the command itself.")
# #225 items 1 and 3: programs that run a text or another command the guard does not read, as
# another user, in a sandbox or under a tracer. Blocked outright wherever a program word can
# stand: after the prefixes and wrappers, and under xargs.
TEXT_RUNNERS = {"su", "runuser", "doas", "sudo", "script"}
BLOCKED_WRAPPERS = {"unshare", "prlimit", "setpriv", "systemd-run", "strace", "ltrace", "chroot",
                    "nsenter", "firejail", "bwrap", "busybox",
                    # Fix round 1: setarch and its link names, sg, newgrp, choom, uclampset, gdb,
                    # valgrind, expect, tclsh and wish.
                    "setarch", "linux32", "linux64", "x86_64", "i386", "sg", "newgrp", "choom",
                    "uclampset", "gdb", "valgrind", "expect", "tclsh", "wish",
                    # #231 item 3, #233 item 1; beyond the ruling: the other vim names, ed, sem.
                    "tmux", "screen", "at", "batch", "parallel", "docker", "podman", "faketime",
                    "fakeroot", "eatmydata", "cgexec", "numactl", "ssh", "pkexec", "sudoedit",
                    "vim", "vi", "nvim", "emacs", "coproc", "ex", "view", "vimdiff", "rvim",
                    "gvim", "ed", "sem",
                    # Fix round 1: remote copies and timed runs; beyond it, sshpass, autossh,
                    # slogin.
                    "scp", "sftp", "crontab", "sshpass", "autossh", "slogin",
                    # #236 items 8 and 9: lldb and toybox, as gdb and busybox; nano and the
                    # other editors, as vim and emacs.
                    "lldb", "toybox", "nano", "rnano", "pico", "micro", "joe", "jed", "mcedit",
                    "kak", "hx", "emacsclient", "evim", "rview", "red", "mg", "zile", "nvi",
                    # Review of #236: more editors, rlwrap.
                    "helix", "jstar", "jmacs", "jpico", "xemacs", "vile", "elvis", "ne", "dte",
                    "sensible-editor", "editor", "vipe", "gview", "eview", "nano-tiny",
                    "rlwrap"}
# Fix round 1: the program loader under any name, and a program word that is a shared library.
LOADER = re.compile(r"ld-linux|ld\.so|ld-musl|\.so(\.[0-9][0-9.]*)?$")
RUNNER_REASON = ("this runs a command through su, runuser, doas, sudo, script, a sandbox, a "
                 "tracer, a debugger, setarch, sg, newgrp, expect, tclsh, tmux, screen, at, "
                 "batch, parallel, docker, podman, ssh, pkexec, an editor (vim, vi, emacs, nano), "
                 "coproc, another wrapper or the program loader, which the guard does not read. "
                 "A person does that.")
# #225 item 2, fix round 1: a language runner may carry only the options of its allow list
# before its script word or module; the options after the script word are the script's own. A
# `-` script word, a stream, or no script word at all (it reads the input) blocks, except for
# the version and help options alone (and `node --test`). The runner names are read with
# RUNNER_NAME (#231 item 2), below.
ALONE_OPTIONS = {"-v", "-V", "--version", "-h", "--help"}
PYTHON_OPTIONS = {"-m", "-u", "-B", "-O", "-OO", "-I", "-s", "-S", "-q", "-V", "--version", "-h",
                  "--help"}
NODE_OPTIONS = {"--test", "-v", "--version", "-h", "--help"}
OTHER_RUNNER_OPTIONS = {"-v", "--version", "-h", "--help"}
# #231 item 6: python -m is allowed only with these modules (pip only with a reading word); it
# replaces the #225 list of modules that run code.
PYTHON_MODULES = {"pytest", "venv", "unittest"}       # unittest: fix round 1
PIP_READS = {"list", "show", "freeze", "check"}
PYTHON_MODULE_REASON = ("this runs python -m with a module outside its short allow list (pytest, "
                        "unittest, venv, and pip with list, show, freeze or check), which may "
                        "write files or run code the guard does not read. Run the tool itself.")
# #231 item 2: runners with no safe option (any use but `--version` alone blocks), and the
# runner names a program word is read as, after a version or a pattern (`perl5.3?.?`).
NO_OPTION_RUNNERS = {"pypy", "pypy3", "ipython", "R", "r", "luajit", "tsx", "ts-node", "julia",
                     "sqlite3", "osascript", "guile", "racket", "sbcl", "clisp",
                     "ghci", "runghc", "scala", "kotlinc", "groovy", "jshell",
                     # #236 item 8 (tclsh and wish: blocked wrappers, item 12).
                     "irb", "erb", "pry", "runhaskell", "ghc", "stack", "cabal", "jruby",
                     "truffleruby", "bb", "qjs", "rhino", "gjs", "octave", "gnuplot", "dc", "m4",
                     "elixir", "iex", "mix", "erl", "escript", "swipl", "ocaml", "crystal",
                     "nim", "clojure", "clj", "hy", "java", "kotlin", "dart", "zx",
                     "babel-node", "vite-node", "esno", "jiti",
                     # Review of #236: more of them.
                     "nbb", "quickjs", "js", "d8", "jjs", "coffee", "lsc", "texlua", "psysh",
                     "utop", "lein", "gst", "ptpython", "bpython"}
LANGUAGE_BASES = {"python", "perl", "ruby", "lua", "php", "node", "nodejs", "Rscript", "rscript",
                  "deno", "bun"}
# Fix round 1: also a `-` ending (`perl5.38-x86_64-linux-gnu`, `python3.12-config`).
RUNNER_SUFFIX = r"(?:[0-9.?*]|\[[^\]]*\])*(?:-[\w.-]*)?"
RUNNER_NAME = re.compile(
    "(" + "|".join(sorted(map(re.escape, LANGUAGE_BASES | NO_OPTION_RUNNERS), key=len,
                          reverse=True)) + ")" + RUNNER_SUFFIX)
# Fix round 2: after a run-through tool, only a real program ending counts (a package such as
# python-multipart or a test file such as view.test.ts is not a program): for runners digits,
# dots, a pattern, then -<arch>-linux-gnu..., -config or -dbg; for wrappers .basic, .tiny, .nox,
# .gtk..., .appimage, .real, or digits and dots.
TOOL_RUNNER_SUFFIX = r"(?:[0-9.?*]|\[[^\]]*\])*(?:-[A-Za-z0-9_]+-linux-gnu.*|-config|-dbg)?"
TOOL_RUNNER_NAME = re.compile(RUNNER_NAME.pattern.removesuffix(RUNNER_SUFFIX) + TOOL_RUNNER_SUFFIX)
ARCH_ENDING = re.compile(r"-(?:[A-Za-z0-9_]+-linux-gnu.*|x86_64|i[3-6]86|amd64|aarch64|arm\w*|"
                         r"riscv\w*|mips\w*|ppc\w*|powerpc\w*|s390x|multiarch|static)$")
SCRIPT_ENDINGS = (".sh", ".bash", ".py", ".js", ".mjs", ".cjs", ".ts", ".rb", ".pl", ".php",
                  ".lua", ".tcl", ".r", ".R", ".jl")
PROGRAM_ENDING = re.compile(
r"\.(?:basic|tiny|nox|gtk).*$|\.(?:appimage|real)$|[-_]?[0-9.]+$")  # #278: tclsh-8.6
NO_OPTION_RUNNER_REASON = ("this runs a language or a tool that runs code (pypy, ipython, R, "
                           "luajit, tsx, ts-node, julia, sqlite3, osascript and the like), which "
                           "the guard does not read. Only --version alone is allowed.")
# #231 item 1: a data: URL holds code for a language runner.
DATA_URL_REASON = ("this gives a language runner a word with data:, which may hold code the "
                   "guard does not read. Write the code in a script file and run that.")
INLINE_CODE_REASON = ("this runs a language (python, node, perl, ruby, php, lua, Rscript, deno or "
                      "bun) with an option outside its short allow list, on code from the input "
                      "or a stream, or a python module that runs code from the line, which the "
                      "guard does not read. Write the code in a script file and run that.")
# Fix round 1: awk runs a program text.
AWKS = {"awk", "gawk", "mawk", "nawk"}
# #236 item 9: also @, which gawk reads as a call of a function named at run time (`@f()`),
# @include and @load; and gawk's options that write a file (-d, -p, -o) or read debugger
# commands (-D), in a short group too (`-bf`).
AWK_CODE = re.compile(r"system|getline|[|>]")
AWK_BLOCKED_LETTERS = "fileEWdDop"
AWK_VALUE_LETTERS = "vF"
AWK_BLOCKED_LONG = ("--exec", "--include", "--load", "--source", "--file", "--dump-variables",
                    "--profile", "--pretty-print", "--debug")
AWK_REASON = ("this runs awk with system, getline, |, > or @, with a program from a file or a "
              "library (-f, -i, -l, -E, -e and their long forms), with an option that writes a "
              "file or reads debugger commands (-d, -p, -o, -D), or with a program text the "
              "guard cannot read. Write it as a script file a person checks.")
# Fix round 2: tools that may run their words as a command (`uv run`, `npx`, `yarn node`). Every
# word after one is read, with no reading of its sub words or options.
TOOL_RUNS = {"uv", "uvx", "poetry", "pipenv", "pdm", "hatch", "rye", "conda", "mamba",
             "micromamba", "pixi", "npx", "npm", "pnpm", "pnpx", "yarn", "bun", "bunx",
             "corepack", "pyenv", "mise", "asdf", "direnv", "nix", "nix-shell", "devbox",
             "pipx"}                                                    # pipx: #275 review
# Review of #236: bundle exec, gem exec and rbenv exec run their words as a command too.
TOOL_RUNS |= {"bundle", "bundler", "gem", "rbenv"}
# Fix round 3: after a tool, a word with $ or a backtick, or a pattern that may name one of
# these, blocks; a program word with a pattern blocks on any line.
# Round 3: lower-case spellings added only for a folded program name (`R` reads as `r`). A
# pattern keeps its case, so these are not read in one (`require*` is not `r*`).
FOLDED_ONLY = {"r", "rscript"}
RISKY_NAMES = sorted(SHELLS | AWKS | TEXT_RUNNERS | BLOCKED_WRAPPERS | TOOL_RUNS | set(WRAPPERS)
                     | {"make", "xargs", "env", "nodejs", "node", "Rscript", "rscript", "deno",
                        "bun"}
                     | NO_OPTION_RUNNERS
                     | {base + suffix for base in ("python", "perl", "ruby", "lua", "php")
                        for suffix in ("", "2", "3", "5", "7", "8", "3.12", "3.13", "5.4", "8.3")})
TOOL_WORD_REASON = ("this runs a tool (uv, npx, pnpm and the like) with a word that has $ or a "
                    "backtick, or a pattern that may name a runner, a shell or a wrapper, which "
                    "the guard cannot read. Write the words themselves.")
# #231 fix round 4: after a tool, a word with a brace group outside quotes that holds `,` or
# `..`, which the shell turns into more words (`{perl,-e}` is `perl -e`).
TOOL_BRACE_REASON = ("this runs a tool (uv, npx, pnpm and the like) with a word that has a "
                     "brace group with , or .. outside quotes, which the shell turns into other "
                     "words the guard cannot read. Quote it or write the words themselves.")
PATTERN_PATH_REASON = ("this gives a word with *, ? or [ (a path, or one that may match claude) "
                       "to a program the guard does not know as a file tool, which may run it "
                       "as a program. Write the word itself.")
PATTERN_PROGRAM_REASON = ("this has a command word with *, ?, [ or {, which may be any program, a "
                          "runner or sudo too. Write the command word itself.")
# A python -m module word the guard cannot read (fix round 2).
UNREAD_MODULE = re.compile(r"[$`'\"\\*?\[{]")
MAKE_REASON = ("this runs make with a recipe from the line or the input (--eval, -E, -f - or a "
               "-f stream), which the guard does not read.")
# Fix round 1: builtins that change what a name runs.
NAME_BUILTINS = {"hash", "enable", "alias"}
NAME_BUILTIN_REASON = ("this runs hash, enable or alias with an argument, or shopt with "
                       "expand_aliases, which may make a name run another program. An agent "
                       "does not need it.")
# #225 item 4: the only commands xargs may run; any other blocks the line. #231 item 4: only as
# a bare word with no `/` (`xargs ./grep` blocks), and file is off the list (`file -C` writes).
XARGS_RUNS = {"echo", "printf", "grep", "wc", "cat", "ls", "head", "tail", "basename", "dirname"}
XARGS_ONLY_REASON = ("this runs a command through xargs that is not one of the bare words echo, "
                     "printf, grep, wc, cat, ls, head, tail, basename or dirname (with no /). "
                     "Name the files to the command itself.")
# #231 item 3: tar and rsync options that run a program: (the long option, its shortest start).
TAR_RUNS_LONG = (("--checkpoint-action", 13), ("--to-command", 6), ("--use-compress-program", 5),
                 ("--rsh-command", 5), ("--info-script", 6), ("--new-volume-script", 6))
TAR_RSYNC_REASON = ("this runs tar or rsync with an option that runs a program (tar "
                    "--checkpoint-action, --to-command, --use-compress-program, -I, "
                    "--rsh-command, --info-script, -F; rsync -e, --rsh, --rsync-path), which the "
                    "guard does not read. A person does that.")
# #225 item 5: a link with a word under /dev/ or /proc/ (`ln -s /dev/stdin s`) may make a
# script that reads the input.
STREAM_LINK_REASON = ("this makes a link with a word under /dev/ or /proc/, or a symbolic link "
                      "to an absolute path, a .. path, a word the guard cannot read or a dev, "
                      "proc, fd or stdin part, which may make a file that reads the input or a "
                      "handle. Link to a plain path inside the project.")
# #225 item 7: integer setters, whose values bash reads as arithmetic.
INTEGER_FLAG = re.compile(r"-[a-zA-Z]*i[a-zA-Z]*")
# #225 item 8: `wait -p NAME` and `getopts OPTS NAME` set NAME; `{name}>` and `{name}<` set name.
LISTED_NAME = re.compile(rf"(?:{PROGRAM_WORDS}|{PLACE_WORDS})")
NAME_SETTING_BUILTINS = {"wait", "getopts"}
NAMED_HANDLE = re.compile(r"(?<![$\w])\{[A-Za-z_]\w*\}(?=[<>])")
NAMED_HANDLE_REASON = ("this has a {name}> or {name}< redirect, which sets the shell word name, "
                       "a listed word such as HOME too. Use a number: 3> or 3<.")
# #223 item 2: a word the guard cannot read ($, a backtick or a backslash) that holds git in
# any case makes the line a git line; so does a command word the guard cannot read whose
# plain letters are a part of git (`${X}it`). On a git line, such a command word is blocked:
# it may be git, whose words the guard then does not read.
UNREAD_SIGNS = re.compile(r"[$`\\]")
UNREAD_PARTS = re.compile(r"\$\{[^}]*\}|\$\w+|[$`*?\[\]{}\\'\"]")
UNREAD_GIT_REASON = ("this runs a command word the guard cannot read (a pattern) on a line that "
                     "runs git, and it may be git, so the guard cannot read what git runs. "
                     "Write the command word itself.")
# #223 fix round 1: a command word with $, a backtick, a quote or a backslash, read as written
# (the cut words have lost their quotes and backslashes), is blocked outright, on any line.
UNREAD_COMMAND_SIGNS = re.compile(r"[$`'\"\\]")
# #223 fix round 2: `<`, `<<` and `<&` with their word (a file, a handle or a heredoc end word)
# are read inside the command and take no part in its words, as bash reads them. The here-string
# `<<<` still cuts the line, so its word stays a command word.
INPUT_SIGNS = {"<", "<<", "<&"}
# The signs a redirect may be; a sign group that holds `<` or `>` and is none of them after its
# separators (`;>`, `&&<`) is not read for sure.
REDIRECT_SIGN = re.compile(r"<<<|<<|<&|<>|<|>>|>&|>\||>|&>>|&>")
# Words that only start a command: a redirect after them, or after a lone number (`2>f`), is
# the first word of the command, and that command is blocked outright (fix round 2).
LEAD_WORDS = {"{", "!", "if", "then", "else", "elif", "do", "while", "until", "time"}
LEADING_REDIRECT = "\0redirect"
LEADING_REDIRECT_REASON = ("this has a command that starts with a redirect (`< f cmd`, `> f cmd`, "
                           "`2>f cmd`), which hides its command word from the guard. Put the "
                           "redirect after the command.")
# Fix round 3: after a redirect, only redirects and their targets may follow in the command; a
# number or {name} glued to a sign is part of the redirect (#229 item 1); a here-string word
# with $, a backtick, a quote or a backslash is not read (it was a command word before fix round
# 3), unless it is wholly in double quotes with no $(, backtick or backslash (#229 item 6).
FD_WORD = re.compile(r"(?:\d+|\{[A-Za-z_]\w*\})\x01")      # glued: the reader marks it
AFTER_REDIRECT = "\0after"
AFTER_REDIRECT_REASON = ("this has a word after a redirect in the same command (`git 2>&1 push`, "
                         "`cat < f rm x`), which may be its program or a git command the guard "
                         "does not read. Put every redirect last.")
HERE_WORD = "\0here"
HERE_WORD_REASON = ("this has a here-string word (<<<) with $, a backtick, a quote or a "
                    "backslash, which the guard does not read for sure. Use a heredoc with a "
                    "quoted end word.")
RAW_TOKEN = re.compile(r"\s*(?:([();<>|&]+)|((?:[^\s;&|<>()'\"\\]|'[^']*'|"
                       r"\"(?:[^\"\\]|\\.)*\"|\\.)+))", re.S)
UNREAD_COMMAND_REASON = ("this has a command word the guard cannot read ($, a backtick, a quote "
                         "or a backslash), which may be any program, git or cd too. Write the "
                         "command word itself.")
# #223 item 3: a command word that starts with $( or a backtick (also `<(`, `>(`), with or
# without arguments, here-string words too.
OUTPUT_WORD_REASON = ("this runs the output of a $(...) or `...` as a command word, which the "
                      "guard cannot read. Write the command itself.")
SHELL_TEXT_SIGNS = re.compile(r"[$`\\]")
SHELL_TEXT_REASON = ("this runs a shell on text the guard cannot read for sure: a -c text that is "
                     "missing, empty, {} or holds $, a backtick, a \\ or a .. part; its input "
                     "(-s, a pipe, a file, or no script); or a shell run by xargs or find. Run "
                     "the commands themselves, or a script file.")
SHELL_MOVED_REASON = ("this runs a shell -c text after a folder change the guard cannot follow, "
                      "so it cannot tell where the text runs. Run it from the project folder.")
# #227 item 3: one of these set in the guard's own environment blocks every shell line.
GUARD_ENV_REASON = ("is set in the guard's own environment, which changes how bash, cp, mv and "
                    "install read the line, so the guard cannot read it. Unset it where the "
                    "guard runs.")
# #227 item 1: env with a word that has $ or a backtick, and a setter whose name part has $, a
# backtick, a quote or a backslash, may set a name built from parts (POSIXLY_CORRECT too).
NAME_SETTERS = {"export", "declare", "typeset", "local", "readonly"}
BUILT_NAME_REASON = ("this runs env with a word that has $ or a backtick, or export, declare, "
                     "typeset, local or readonly with a name that has $, a backtick, a quote or "
                     "a backslash, which may set a name built from parts. Write the name itself.")
# #227 item 2: set with a -o or +o value, or shopt with a word, that the guard cannot read.
UNREAD_OPTION_REASON = ("this runs set with a -o or +o value, or shopt with a word, that has $, "
                        "a backtick, a quote or a backslash, which may turn posix mode on. Write "
                        "the option itself.")
# #229 item 2: eval is blocked outright, in any program place (it replaces the eval-text rules).
EVAL_REASON = ("this runs eval, which reads its text once more, so the guard cannot read what it "
               "runs. Run the commands themselves.")
# #229 item 1: the reader marks a number or {name} glued to a redirect sign; only a marked word
# is part of the redirect (`2>f`), a spaced one is a word of the command (`1 > f`).
GLUE = "\x01"
# #229 item 6: a `<` or `>` inside `[[ ... ]]` compares; the reader puts this word in its place.
COMPARISON = "\x03"
# #229 item 6: a here-string word wholly in double quotes with no $(, $((, backtick or backslash
# is data (`read a b <<< "$line"`).
DATA_HERE_WORD = re.compile(r'"[^"\\`$]*(?:\$(?!\()[^"\\`$]*)*"')
# #231 item 1: names that make a runner, a shell, git, make or the loader take code from their
# value; beyond the ruling, RSYNC_RSH and TAR_OPTIONS (#231 item 3). Set in any way (an
# assignment, env, export, a setter, make's `:=`, `+=`, `?=` and `!=`, also glued to env -S, or
# a setter without `=`), quoted or not, on any line, they block it. Fix round 1: GNUMAKEFLAGS
# (make reads it as MAKEFLAGS), and any npm_config_ name in any case (npm turns it into a
# setting such as node-options or script-shell).
ENV_CODE_WORDS = (r"PERL5OPT|PERL5LIB|PERLLIB|NODE_OPTIONS|NODE_PATH|PYTHONINSPECT|PYTHONSTARTUP|"
                  r"PYTHONPATH|PYTHONHOME|RUBYOPT|RUBYLIB|LD_PRELOAD|LD_LIBRARY_PATH|LD_AUDIT|"
                  r"BASH_ENV|ENV|PROMPT_COMMAND|GIT_SSH_COMMAND|GIT_EXEC_PATH|MAKEFLAGS|"
                  r"RSYNC_RSH|TAR_OPTIONS|GNUMAKEFLAGS|(?i:npm_config_\w*)|"     # fix round 1
                  r"PS[0-4]|PYTEST_ADDOPTS|PYTEST_PLUGINS|"                      # #236 items 9, 10
                  r"GOFLAGS|JAVA_TOOL_OPTIONS|JDK_JAVA_OPTIONS|_JAVA_OPTIONS|"   # #278
                  r"CURL_HOME|WGETRC|"                                           # #278 fix 1
                  r"PIP_USER|PIP_PREFIX|PIP_TARGET|PIP_CONFIG_FILE|UV_TOOL_BIN_DIR|"  # fix 3
                  r"UV_INSTALL_DIR|PIPX_BIN_DIR|PIPX_HOME")
SETTING_START = r"(?:(?<![\w$])|(?<=S))"          # `env -SNAME=1` sets NAME too
SETS_ENV_CODE = re.compile(rf"{SETTING_START}(?:{ENV_CODE_WORDS})[:+?!]*=")
# Review of #236: PS0 to PS4 named without a value are read on their own (_named_after_setter):
# export and readonly keep the value they have.
ENV_CODE_NAME = re.compile(rf"(?!PS[0-4]$)(?:{ENV_CODE_WORDS})")
PROMPT_NAME = re.compile(r"PS[0-4]")
ENV_CODE_REASON = ("this sets a name that makes a program load or run code from its value "
                   "(PERL5OPT, NODE_OPTIONS, PYTHONPATH, PYTHONSTARTUP, RUBYOPT, LD_PRELOAD, "
                   "BASH_ENV, ENV, PROMPT_COMMAND, MAKEFLAGS and the like), which the guard does "
                   "not read. A person does that.")
# #231 item 8: make settings that choose the recipe shell or the makefiles read first.
SETS_MAKE_SETTING = re.compile(rf"{SETTING_START}(?:SHELL|\.SHELLFLAGS|MAKEFILES)\s*[:+?!]*=")
MAKE_SETTING_NAME = re.compile(r"SHELL|MAKEFILES")
MAKE_SETTING_REASON = ("this sets SHELL, .SHELLFLAGS or MAKEFILES, on a make line or in the "
                       "environment, which choose the shell make runs its recipes with or the "
                       "makefiles it reads first. A person does that.")
# #233 item 2: a ${...@P}, @E, @A or @K transform expands the value once more.
TRANSFORM = re.compile(r"\$\{[^}]*@[PEAK]")
TRANSFORM_REASON = ("this has a ${...@P}, @E, @A or @K transform, which reads the value once more "
                    "(as a prompt, with escapes, or as a command that sets it), so the guard "
                    "cannot read what it runs. Write the value itself.")
# #231 item 5: a listed name set (`=`, `+=`, `:=`, `++` and the like) after a `[` or a `${`
# anywhere on the line: in [[ ]], ${...} or a subscript, bash reads it as arithmetic.
LISTED_NAMES = rf"(?:{PROGRAM_WORDS}|{PLACE_WORDS})(?!\w)"
LISTED_SET = re.compile(rf"(?<![\w$])(?:(?:\+\+|--)\s*{LISTED_NAMES}|"
                        rf"{LISTED_NAMES}\s*(?:(?:[-+*/%&|^:]|<<|>>)?=|\+\+|--))")
LISTED_OPENER = re.compile(r"\[|\$\{")
LISTED_SET_REASON = ("this sets a listed name (HOME, EDITOR, PAGER, a GIT_ name and the rest) "
                     "inside [[ ]], ${...} or a subscript [...], which bash reads as arithmetic "
                     "or a default. Write the name itself.")
# #231 item 7: a tool's own option that writes, on a line that names a control file or folder.
TOOL_WRITE_OPTIONS = {"--write", "-w", "--fix", "--in-place", "-i", "--output", "-o",
                      "--out-file"}
TOOL_WRITE_REASON = ("this runs a tool (npx, pnpm exec, uvx and the like) with an option that "
                     "writes (--write, -w, --fix, --in-place, -i, --output, -o, --out-file) on a "
                     "line that names a control file or folder, which the tool may write. "
                     "Write the change as a patch in the pull request.")
# #236 item 3: options that hold `fix` by accident and write nothing (pytest's --fixtures lists
# fixtures). --prefix is not here: npm, pip and uv install into its folder.
NOT_WRITE_OPTIONS = {"--suffix", "--fixtures", "--fixtures-per-test"}
# #236 item 1: on a line that is only `git commit` with plain options and -m or --message texts
# in single quotes, or in double quotes with no $, backtick or backslash, the shell passes each
# text to git as it is, so the whole-line rules of #231 and #233 do not read the texts.
DATA_TEXT = r"""'[^']*'|"[^"$`\\]*\""""
COMMIT_START = re.compile(r"[ \t]*git[ \t]+commit")
COMMIT_WORD = re.compile(rf"[ \t]+(?:(-[A-Za-z]*m[ \t]*|--message(?:=|[ \t]+))({DATA_TEXT})"
                         r"|-[A-Za-z]+|--[a-z][a-z-]*)(?=[ \t]|\Z)")
# #236 item 2: python -m with the project's own package (`make user` runs `python -m app.user`):
# its code is a file of the project, as a script word is.
PROJECT_MODULE = re.compile(r"app(?:\.[A-Za-z_][A-Za-z0-9_]*)*")
# #236 item 4: a package with extras after a tool (`python-jose[cryptography]`, quoted or not):
# one [...] group of letters, digits, `_`, `.` or `,` at the end, then a version or nothing. The
# shell may turn it into the name with one sign of the group in place of the group, or leave it.
EXTRAS_WORD = re.compile(r"([A-Za-z0-9][A-Za-z0-9._-]*)\[([A-Za-z0-9_.,]+)\]([<>=!~][\w.,<>=!~]*)?")
# #275 item 1: after a tool, a program word with a version (`node@20`, `python==3.12`) is the
# program itself. A scoped package (`@types/node`) keeps its first `@`.
PROGRAM_VERSION = re.compile(r"(?<=.)[@<>=!~].*$")
# #275 item 2: tools that write files in place. They write the paths they name; ruff, eslint,
# biome and dprint write the folder they run in when they name none. Each writes only in some
# forms (_formatter_writes).
FORMATTERS = {"ruff", "black", "isort", "prettier", "eslint", "biome", "autopep8", "yapf",
              "autoflake", "stylelint", "dprint", "docformatter"}
FORMATTER_SUBS = {"ruff": {"format", "check"}, "biome": {"format", "check", "lint", "ci"},
                  "dprint": {"fmt", "check"}}
TREE_DEFAULT = {"ruff", "eslint", "biome", "dprint"}
# Control files a formatter may read: a folder that holds only others (CODEOWNERS, Makefile,
# .sh) is not held for one (review item 10).
FORMATTED_ENDINGS = (".json", ".md", ".env", ".yaml", ".yml", ".toml", ".py", ".js", ".ts")
# Review item 8: a git source that is the committed content itself.
GIT_HEAD = {"HEAD", "@"}
TOP_CONTROL_NAMES = {*CONTROL_DIRS, ".factory",
                     *(name for name in CONTROL_FILES if "/" not in name)}
FORMATTER_READS = {"black": {"--check", "--diff", "-c", "--code"},
                   "isort": {"--check", "--check-only", "-c", "--diff", "--df", "--show-files"}}
# Options of these tools that take no value, so the word after one is a path.
FORMATTER_FLAGS = {"--write", "-w", "--fix", "--fix-only", "--unsafe-fixes", "--check", "--diff",
                   "-q", "--quiet", "-v", "--verbose", "--cache", "--no-cache", "--preview",
                   "-i", "--in-place", "--apply", "--apply-unsafe", "--unsafe", "--show-fixes",
                   "--no-fix", "--fast", "--safe", "-u", "--ignore-unknown", "-l",
                   "--list-different", "--exit-non-zero-on-fix", "-y", "--yes", "--"}
TREE_WRITE_REASON = ("this runs a tool that writes files in place (ruff format, ruff check "
                     "--fix, black, isort, prettier --write, eslint --fix, biome and the like) "
                     "on a control file, the top of the project, a folder that holds control "
                     "files, a pattern or a word the guard cannot read, or with no path from "
                     "such a folder or from a folder a tool option chose. Name the files or "
                     "folders outside the control folders (`ruff format backend`).")
PATCH_REASON = ("this applies a patch (git apply, git am, patch), whose file names the guard does "
                "not read. Make the change with the write tool; `git apply --check` and "
                "`--stat` only read it.")
GIT_RESTORE_REASON = ("this writes files from git into the tree (git checkout or git restore "
                      "with a path, git checkout-index, git read-tree -u) on a control file, the "
                      "top of the project, a folder that holds control files, or a pattern, "
                      "a pathspec with : or a word the guard cannot read. Name the files outside "
                      "the control folders.")
# Review 2, item 2: the long options of the git commands the guard reads. git takes the start of
# one (`--sou` is --source); a start that fits several is read as each of them.
GIT_LONG = {
    "restore": ("--source", "--staged", "--worktree", "--patch", "--ours", "--theirs", "--merge",
                "--conflict", "--ignore-unmerged", "--ignore-skip-worktree-bits",
                "--recurse-submodules", "--no-recurse-submodules", "--overlay", "--no-overlay",
                "--quiet", "--progress", "--no-progress", "--pathspec-from-file",
                "--pathspec-file-nul"),
    "checkout": ("--quiet", "--progress", "--no-progress", "--force", "--ours", "--theirs",
                 "--track", "--no-track", "--guess", "--no-guess", "--detach", "--orphan",
                 "--ignore-skip-worktree-bits", "--merge", "--conflict", "--patch",
                 "--ignore-other-worktrees", "--overwrite-ignore", "--no-overwrite-ignore",
                 "--recurse-submodules", "--no-recurse-submodules", "--overlay", "--no-overlay",
                 "--pathspec-from-file", "--pathspec-file-nul"),
    "reset": ("--quiet", "--no-quiet", "--soft", "--mixed", "--hard", "--merge", "--keep",
              "--patch", "--intent-to-add", "--recurse-submodules", "--no-recurse-submodules",
              "--pathspec-from-file", "--pathspec-file-nul", "--refresh", "--no-refresh"),
    "apply": ("--stat", "--numstat", "--summary", "--check", "--index", "--intent-to-add",
              "--3way", "--ours", "--theirs", "--union", "--apply", "--no-add",
              "--build-fake-ancestor", "--reverse", "--reject", "--unidiff-zero", "--include",
              "--exclude", "--ignore-space-change", "--ignore-whitespace", "--whitespace",
              "--inaccurate-eof", "--verbose", "--quiet", "--recount", "--directory",
              "--unsafe-paths", "--allow-empty", "--cached", "--allow-binary-replacement",
              "--binary"),
}
GIT_VALUE_LONG = {"--source", "--conflict", "--orphan", "--pathspec-from-file"}
GIT_VALUE_SHORT = {"restore": "s", "checkout": "bB", "reset": "", "apply": ""}
GIT_RESET_MODES = {"--soft", "--mixed", "--hard", "--merge", "--keep"}
# Review 2, item 4: git commands that write objects, the index or a ref by hand. After one, the
# index and HEAD are no longer the committed content, so `git checkout .` may write anything.
GIT_OBJECT_WRITERS = {"commit-tree", "update-ref", "read-tree", "fast-import", "replace",
                      "filter-branch",
                      # #278: objects from the input, which a later commit-tree, stash store
                      # or read-tree may name.
                      "mktree", "mktag", "unpack-objects", "index-pack"}
UPDATE_INDEX_SAFE = {"--refresh", "--really-refresh", "-q", "--ignore-missing", "--unmerged",
                     "--ignore-submodules", "--assume-unchanged", "--no-assume-unchanged",
                     "--verbose", "--"}
GIT_OBJECTS_REASON = ("this writes git objects, the index or a ref by hand (git update-index "
                      "with --cacheinfo, --index-info, --add or the like, git hash-object -w, "
                      "git commit-tree, git update-ref, git read-tree, git fast-import, git "
                      "replace, git symbolic-ref, git filter-branch, git mktree, git mktag, git "
                      "unpack-objects, git index-pack, git stash store), so the index or HEAD may "
                      "hold any content, which a later `git checkout .` writes into the tree. "
                      "A person does that.")
MODE_CHANGERS = {"chmod", "chown", "chgrp", "chattr", "setfacl"}
MODE_REASON = ("this changes the mode or owner (chmod, chown, chgrp, chattr, setfacl) of a "
               "control file, the top of the project, a folder that holds control files, or a "
               "word the guard cannot read, which may switch the guard or a hook off. A person "
               "does that.")
ARCHIVES = {"unzip", "7z", "7za", "7zr", "7zz", "7zzs", "p7zip"}
UNZIP_READS = set("ltvpcZz")
UNZIP_VALUES = set("dP")         # -d DIR and -P PASSWORD, also glued (`-dfactory`)
ARCHIVE_REASON = ("this unpacks an archive (unzip, 7z, cpio -i or -p, ar x, jar x), whose file "
                  "names the guard does not read, into any folder: a link one archive leaves "
                  "may lead the next one into the project. List it (`unzip -l`) or let a person "
                  "unpack it.")
RENAMERS = {"rename", "prename", "perl-rename", "file-rename", "mmv", "vidir", "qmv"}
# The other names of mmv. `mcp` is also the command of the Python MCP package (`uv run mcp dev
# server.py`), so these block only with a `#`, a pattern or a held word (_held_word).
MMV_NAMES = {"mcp", "mln", "mad"}
RENAME_REASON = ("this runs rename (or prename, file-rename, mmv and its names, vidir, qmv), "
                 "whose expression is perl code, a pattern or an editor text that may move any "
                 "file, which the guard does not read. Use mv with each name.")
# #275 item 3: an option that picks the shell a tool runs its scripts with. npm takes the start
# of a long option too.
TOOL_SHELL_OPTIONS = ("--script-shell",)
# --shell is the shell of npx, npm exec and npm explore. After npm, pnpm, yarn or bun it blocks
# everywhere but after `ls` (review 2, item 6), which runs nothing; after another tool, only with
# exec, x, dlx or explore.
SHELL_RUNS = {"exec", "x", "dlx", "explore"}
NPM_LISTS = {"ls", "list", "la", "ll"}
CALL_TOOLS = {"npx", "pnpx", "bunx", "npm", "pnpm", "yarn", "bun"}
TOOL_SHELL_REASON = ("this names the shell a tool runs its scripts with (--script-shell, "
                     "--shell, or a config set of one), or gives npx, npm exec or pnpm a shell "
                     "text (-c, --call, --shell-mode), which the guard does not read. Leave the "
                     "default shell, and write the command itself.")
# #275 item 2: tools that pack or unpack each file they name in place, beside it.
COMPRESSORS = {"gzip", "gunzip", "bzip2", "bunzip2", "xz", "unxz", "lzma", "unlzma", "zstd",
               "unzstd", "lz4", "brotli", "compress", "uncompress", "pigz", "unpigz"}
COMPRESS_READS = {"-c", "--stdout", "--to-stdout", "-t", "--test", "-l", "--list", "-h",
                  "--help", "-V", "--version"}
# Review: lz4 -l packs (the legacy format), and lz4 writes a second file word even with -c.
NO_READ_COMPRESSORS = {"lz4"}
COMPRESS_REASON = ("this packs or unpacks files in place (gzip, gunzip, xz, zstd and the like) "
                   "in a control file, the top of the project, a folder that holds control "
                   "files, or a word the guard cannot read. Use -c and a redirect, or name "
                   "files outside the control folders.")
# #275 item 2: tool options that run the command in another folder, from where the guard cannot
# read its relative paths.
TOOL_FOLDER_LONG = ("--dir", "--directory", "--cwd", "--prefix", "--cd", "--workspace",
                    "--workspaces", "--filter", "--recursive", "--project", "--root",
                    "--manifest-path")
TOOL_FOLDER_SHORT = ("-C", "-w", "-r", "-F", "-ws")
# The programs #275 reads by name, which a pattern word after a tool must not turn into.
NEW_READ_PROGRAMS = (FORMATTERS | MODE_CHANGERS | ARCHIVES | RENAMERS | COMPRESSORS
                     | {"patch", "sponge"})
# The programs the guard reads by name, which a word after a tool must not turn into.
READ_PROGRAMS = (DELETERS | WRITERS | COPIERS | AWKS | NAME_BUILTINS
                 | {"git", "find", "mkdir", "sed", "perl", "dd", "tar", "rsync", "ln", "link",
                    "make", "watch", "trap", "eval", "xargs", "flock", "shopt", "patch"}
                 | MODE_CHANGERS | ARCHIVES | RENAMERS | COMPRESSORS)         # #275
# #236 item 5: a scoped npm package (`@types/node`, `@types/node@20`) is a package, not a runner,
# only after `add`, `install` or `i` as the very first word after npm, pnpm, yarn or bun.
SCOPED_PACKAGE = re.compile(r"@[a-z0-9][a-z0-9._~-]*/[a-z0-9][a-z0-9._~-]*(?:@[\w.-]+)?")
PACKAGE_TOOLS = {"npm", "pnpm", "yarn", "bun"}
PACKAGE_ADDS = {"add", "install", "i"}
# #236 item 7: programs that delete or write the files they are given with no write option
# (`npx rimraf .github`). Each word that is not an option, and an option's value (`--glob=x`,
# `-fx`), is read as a path they write; the deleters' words as deleted too. A package version
# (`rimraf@5`) is taken off the name. Blunt: a word they only read counts too.
PLAIN_DELETERS = {"rimraf", "del", "del-cli", "trash", "trash-cli", "trash-put", "premove", "srm",
                  "wipe",
                  # Review of #236: more of them; gio and kioclient by any sub command.
                  "rmrf", "rimraf-cli", "gio", "kioclient", "kioclient5", "kfmclient"}
PLAIN_WRITERS = PLAIN_DELETERS | {
    "mkdirp", "make-dir", "make-dir-cli", "cpy", "cpy-cli", "cpx", "cpx2", "copyfiles", "ncp",
    "cpr", "move-cli", "mv-cli", "move-file-cli", "mkfifo", "mknod", "mktemp", "uniq", "split",
    "csplit", "xxd", "zip", "rsync",               # rename, sponge, gzip and its kind: #275
    "cp-cli", "copy-cli", "fs-cp", "sync-directory", "degit", "tiged", "giget",
    "replace-in-file"}
# A package version, and what follows it (`rimraf@5`, `rimraf@5.0.0/x`); a scope keeps its `@`.
PACKAGE_VERSION = re.compile(r"(?<=[^/])@.*$")
# Review of #236: options that run a command or code: split --filter, sort --compress-program,
# zip -TT and --unzip-command, cmake -P and -E (but its commands that only read), json -I, -e
# and -c.
CMAKE_READS = {"capabilities", "cat", "compare_files", "echo", "echo_append", "environment",
               "md5sum", "sha1sum", "sha224sum", "sha256sum", "sha384sum", "sha512sum", "sleep",
               "true", "false", "help"}
COMMAND_OPTION_REASON = ("this runs a program with an option that runs a command or code (split "
                         "--filter, sort --compress-program, zip -TT or --unzip-command, cmake -P "
                         "or -E, json -I or -e, go -exec or -toolexec, go env -w, rg --pre, "
                         "mysql -e or psql -c with a shell escape), which the guard does not "
                         "read. Run the commands themselves.")
WRITER_FOLDER_REASON = ("is the top of the project or a folder that holds control files, which "
                        "this program writes or deletes as a whole. Name the files or folders "
                        "outside the control folders.")

# sort writes the value of -o (--output) and -T (--temporary-directory); -k, -t and -S take a
# value too, so a letter after them in a group is that value.
SORT_WRITES_LONG = ("--output", "--temporary-directory")
# #236 item 8: sed runs a command with e (and the s///e flag) and writes a file with w and W
# (and the s///w flag). Its script is read command by command; a script from a file, with $ or
# a backtick, or one the guard cannot read, is blocked.
SED_REASON = ("this runs sed with a script that runs a command or writes a file (e, w, W, or "
              "the s///e and s///w flags), a script from a file (-f), or a script the guard "
              "cannot read. Write the change with the edit tool.")
SED_NAMES = {"sed", "gsed", "ssed"}
SED_PLAIN = set(
"=dDgGhHnNpPxzF")             # commands with no argument
SED_NUMBER = set("lLqQ")                       # commands with a number or nothing
SED_TO_END = set("aicrR")       # a text or a file name: read here up to `;` or a new line
SED_LABEL = set(":btT")
# #236 item 9: pytest's own options whose value is a file or folder it writes (--basetemp is
# deleted first); -o or --override-ini with addopts adds options the guard does not read.
PYTEST_NAME = re.compile(r"py\.?test(?:-?[0-9.]+)?")
PYTEST_WRITES = {"--junitxml", "--junit-xml", "--basetemp", "--log-file", "--report-log",
                 "--result-log", "--resultlog", "--html", "--json-report-file", "--rootdir",
                 "--cov-report", "-c", "--config-file", "--inifile", "--debug", "--alluredir",
                 "--benchmark-json", "--benchmark-storage", "--md-report-output"}
PYTEST_INI = {"-o", "--override-ini"}
PYTEST_VALUE_LETTERS = "kmcopWrn"              # short options that take a value (-n: xdist)
PYTEST_INI_PATHS = {"cache_dir", "log_file"}
PYTEST_OPTION_REASON = ("this runs pytest with -o addopts (or --override-ini), which adds options "
                        "the guard does not read. Write the options themselves.")
# coverage run reads its words as python does; html, xml, json and lcov write -d, -o and
# --data-file.
COVERAGE_WRITES_LONG = ("--directory", "--output", "--data-file")
COVERAGE_NAME = re.compile(r"coverage(?:-?[0-9.]+)?")
# #236 item 8: a runner's own sub command that reads code from the input or the line.
# #236 item 7, beyond it, and its review: mise -c (or --command) before `--`, nix-shell --run
# or --command, and yarn exec (yarn 2 and later join its words into a shell text) with a word
# that is not plain run a text in a shell, which the words after the tool do not show (npx -c,
# npm exec --call and pnpm --shell-mode: #275). Also for a tool after another (`corepack pnpm`).
TOOL_TEXT_REASON = ("this runs a tool with an option that runs a text in a shell (mise -c, "
                    "nix-shell --run or --command, yarn exec with a word that is not plain), "
                    "which the guard does not read. Run the commands themselves.")
PLAIN_SHELL_WORD = re.compile(r"[\w./@:,+%=-]+")
RUNNER_CODE_WORDS = {"deno": {"repl"}, "bun": {"repl"}, "node": {"inspect"},
                     "nodejs": {"inspect"}}
UNSURE = ("the guard cannot cut a $(...), `...`, <(...), >(...), ${...}, heredoc or quote out of "
          "this line for sure (open, a case pattern inside $(...), \\` or a \\ inside `...`, a "
          "<< that is not a plain heredoc, $(...) in $((...)) or in a heredoc without quotes, "
          "or a body fed to xargs), so it cannot check what it runs.")


def temp_dirs() -> set[Path]:
    """Scratch folders where an agent may delete."""
    return {Path(tempfile.gettempdir()), Path("/tmp"), Path("/var/tmp")}


def places(cwd: Path, path: str) -> tuple[Path, Path]:
    """Where a path really is: (the entry itself, what it points at).

    Links are followed, and `..` is read after them, as the system reads it. The two differ
    only when the last part is a link. A path that does not exist yet works too.
    """
    full = Path(os.path.expanduser(os.path.expandvars(path)))
    if not full.is_absolute():
        full = cwd / full
    target = Path(os.path.realpath(full))
    if full.name in ("", ".", ".."):
        return target, target
    return Path(os.path.realpath(full.parent)) / full.name, target


def _up_after_name(path: str) -> bool:
    """`x/..` anywhere in a path: x may be a link made or changed earlier in the same line
    (`mv notes n0 && ln -s src/app notes && echo x > notes/../../Makefile`), and `..` is then
    read from where it points. The guard cannot know that place, whatever x is now. Leading
    `..` parts (`../a`) are read as before (#200)."""
    named = False
    for part in path.split("/"):
        if part == ".." and named:
            return True
        named = named or part not in ("", ".", "..")
    return False


def _unknown_reaches(root: Path, path: str) -> bool:
    """A path that starts in a folder the guard cannot know, which may be the top of the project
    or a folder above it. It may reach a control file when it is that folder itself, or when a
    later part is `..`, a name in a control path or the name of the project or a folder above
    it. `~-/notes.txt` may not (#204)."""
    parts = path.split("/")
    starts = [at for at, part in enumerate(parts)
              if UNKNOWN_FOLDER.search(part) and (at == 0 or "$" in part)]
    if not starts:
        return False
    rest = [part.lower() for part in parts[starts[0] + 1:] if part not in ("", ".")]
    above = {folder.name.lower() for folder in (root, *root.parents)}
    return not rest or any(part in CONTROL_NAMES | above | {".."} for part in rest)


def _inside(root: Path, place: Path) -> str | None:
    """The path relative to the repository, or None when it is outside."""
    try:
        return place.relative_to(root).as_posix()
    except ValueError:
        return None


def _control_match(inside: str) -> str | None:
    """A path in lower case, from the top of the repository, that is a control file, in a
    control folder or in .factory/log/ (#236 item 11: _control_word reads it too)."""
    if inside in CONTROL_FILES or inside.split("/")[0] in CONTROL_DIRS:
        return CONTROL_REASON
    if BUILD_MARKER.fullmatch(inside):
        return BUILD_MARKER_REASON
    for prefix in CONTROL_PREFIXES:
        if inside == prefix or inside.startswith(prefix + "/"):
            return SPEC_CACHE_REASON if prefix == ".factory/spec-review" else LOG_REASON
    return None


def _control_reason(inside: str) -> str | None:
    """Why a path, given from the top of the repository, is not written. None: it may be."""
    inside = inside.lower()
    reason = _control_match(inside)
    if reason:
        return reason
    # A folder that holds one of them: moving or deleting it takes the control file along.
    if any(name.startswith(inside + "/")
           for name in CONTROL_FILES + CONTROL_PREFIXES + (BUILD_MARKER_NAME,)):
        return "holds a control file. " + CONTROL_REASON.split(". ", 1)[1]
    return None


def _git_config_reaches(cwd: Path, path: str, found: tuple[Path, Path]) -> bool:
    """The path is ~/.gitconfig, in ~/.config/git/ or $XDG_CONFIG_HOME/git/, or starts in a
    folder the guard cannot know and may reach one (fix round 1 of #215). The project's own
    .git/ is a control folder already."""
    home = Path.home()
    folders = {Path(os.path.realpath(base / "git")) for base in (
        home / ".config", Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config"))}
    if "xdg_config_home" in path.lower() or HOME_START.match(path):
        return True
    # The folders that hold them: ~, ~/.config, $XDG_CONFIG_HOME and the git folders, and any
    # folder above (fix round 2), as the control rule for a folder that holds a control file.
    holders = {Path(os.path.realpath(base)) for base in (
        home, home / ".config", os.environ.get("XDG_CONFIG_HOME") or home / ".config")} | folders
    for place in found:
        if place.name.lower() == ".gitconfig" or any(
                place == folder or folder in place.parents for folder in folders):
            return True
        if any(place == holder or place in holder.parents for holder in holders):
            return True
    # A variable, an output or a pattern after a folder that holds the git config (fix round 3).
    parts = path.split("/")
    unsure = next((at for at, part in enumerate(parts) if re.search(r"[$`*?\[{]", part)), None)
    if unsure:
        known = Path(os.path.realpath(places(cwd, "/".join(parts[:unsure]) or "/")[1]))
        if known in holders or any(folder == known or folder in known.parents
                                   for folder in folders):
            return True
    parts = os.path.expandvars(path).split("/")
    # As in #204: a folder the guard cannot know, or a variable at the start (it may hold any
    # folder); `notes/$f` stays in notes/.
    starts = [at for at, part in enumerate(parts)
              if UNKNOWN_FOLDER.search(part) or (at == 0 and "$" in part)]
    if not starts:
        return False
    rest = [part.lower() for part in parts[starts[0] + 1:] if part not in ("", ".")]
    return not rest or any(part in (".gitconfig", ".config", "git", "config", "..")
                           for part in rest)


def check_write(root: Path, cwd: Path, path: str, allow_control: bool) -> str | None:
    found = places(cwd, path)
    for name in {Path(path).name.lower(), found[1].name.lower()}:
        secret = any(fnmatch.fnmatch(name, pattern) for pattern in SECRET_NAMES)
        if secret and name != ".env.example" and not name.endswith(".pub"):
            return f"{path} {SECRET_WRITE_TAIL}"
    if allow_control:
        return None
    if _git_config_reaches(cwd, path, found):
        return f"{path} {GIT_CONFIG_FILE_REASON}"
    if _hook_reaches(root, found):
        return f"{path} {HOOK_PLACE_REASON}"
    if _unknown_reaches(root, path):
        return f"{path} {UNKNOWN_PLACE}"
    for place in found:
        inside = _inside(root, place)
        reason = _control_reason(inside) if inside is not None else None
        if reason:
            return f"{path} {reason}"
    if _up_after_name(path):
        return f"{path} {UNKNOWN_PARENT}"
    return None


def _hook_folders() -> tuple[set[str], set[str]]:
    """#278 fix round 1: (the folders on the hook's PATH, where a new program file would be found
    first; the folders whose whole tree the hook reads: uv's settings, its Pythons and cache, and
    the guard's own interpreter)."""
    home = os.path.expanduser("~")
    path = {entry for entry in os.environ.get("PATH", "").split(":") if entry.startswith("/")}
    path |= {f"{home}/.local/bin", f"{home}/.cargo/bin"}
    xdg = os.environ.get("XDG_CONFIG_HOME", "")
    trees = {f"{home}/.config/uv", "/etc/uv", "/etc/xdg/uv", f"{home}/.local/share/uv",
             f"{home}/.config/pip", f"{home}/.pip", "/etc/pip.conf",
             f"{home}/.cache/uv", os.path.realpath(sys.base_prefix)}
    trees |= {f"{xdg}/uv"} if xdg.startswith("/") else set()
    claude = _claude_folder()
    trees |= {f"{claude}/hooks", f"{claude}/plugins"}     # fix round 2: Claude Code's hooks
    return ({os.path.realpath(entry) for entry in path},
            {os.path.realpath(entry) for entry in trees})


def _claude_folder() -> str:
    """Claude Code's own settings folder: CLAUDE_CONFIG_DIR, or ~/.claude."""
    named = os.environ.get("CLAUDE_CONFIG_DIR", "")
    return os.path.realpath(named if named.startswith("/") else os.path.expanduser("~/.claude"))


def _claude_settings(place: Path) -> bool:
    """#278 fix round 2: Claude Code's settings (settings*.json in its folder, ~/.claude.json)
    and the folder itself, as ~/.gitconfig: they set the hooks and what an agent may run."""
    claude = _claude_folder()
    text = str(place)
    if text in (claude, os.path.realpath(os.path.expanduser("~/.claude.json"))):
        return True
    return str(place.parent) == claude and fnmatch.fnmatch(place.name.lower(), "settings*.json")


def _protected_places(root: Path) -> set[str]:
    """#278 fix round 3: the places the hook reads, and the folders that hold them by name:
    $HOME, ~/.local, ~/.cargo, ~/.config, Claude Code's folder, the project and factory/."""
    folders, trees = _hook_folders()
    home = os.path.realpath(os.path.expanduser("~"))
    named = {home, f"{home}/.local", f"{home}/.cargo", f"{home}/.config", _claude_folder(),
             os.path.realpath(os.path.expanduser("~/.claude.json")), str(root),
             str(root / "factory")}
    return folders | trees | {os.path.realpath(place) for place in named}


def _moves_hook(root: Path, cwd: Path, word: str, copies: bool = False) -> bool:
    """A word that names a protected place or a folder above one (`~/.local`, `~`, `..`).
    `copies`: a program that copies into a folder; the top of the project itself does not
    count for it (the older rules read what it writes there)."""
    if not word:
        return False
    entry, target = places(cwd, word)
    for place in {str(entry), os.path.realpath(target)}:
        inside = _inside(root, Path(place))
        if inside not in (None, ".") or (copies and inside == "."):
            continue                   # inside the project the control rules decide
        top = place.rstrip("/") or "/"
        if any(known == top or known.startswith(top.rstrip("/") + "/")
               for known in _protected_places(root)):
            return True
    return False


def _mover_words(args: list[str]) -> list[str]:
    """Every word of a mover that may be a path: the plain words, and the values of long
    options given with `=` (`--target-directory=x`)."""
    found = []
    for arg in args:
        if not arg.startswith("-"):
            found.append(arg)
        elif arg.startswith("--") and "=" in arg:
            found.append(arg.partition("=")[2])
    return found


def _hook_reaches(root: Path, found: tuple[Path, Path]) -> bool:
    """#278 fix round 1, the fail-closed hook: a write of a program in a PATH folder, into uv's
    settings or the interpreter, or of uv.toml, pyproject.toml or .python-version(s) in the top
    of the project or a folder above it (uv reads them for the hook's `uv run`)."""
    folders, trees = _hook_folders()
    above = {str(root), *map(str, root.parents)}
    for place in found:
        text = str(place)
        if text in folders or str(place.parent) in folders:
            return True
        if any(text == tree or text.startswith(tree.rstrip("/") + "/") for tree in trees):
            return True
        if str(place.parent) in above and place.name.lower() in UV_SETTING_FILES:
            return True
        if _claude_settings(place):
            return True
        venv = str(root / ".venv")               # fix round 3: the top .venv (a .pth runs code)
        if text == venv or text.startswith(venv + "/"):
            return True
        # Fix round 3: a file in place of a folder the hook reads (the Write tool, `cp x ~`).
        if text in _protected_places(root) - {str(root), str(root / "factory")}:
            return True
    return False


def check_delete(root: Path, cwd: Path, path: str) -> str | None:
    place = places(cwd, path)[0]       # the entry itself: deleting a link leaves its target
    if "$" in str(place) or UNKNOWN_FOLDER.search(path):
        return (f"{path} has a variable, ~+ or ~-, which the guard cannot read, so it cannot "
                "tell what is deleted.")
    inside = _inside(root, place)
    if inside == ".":
        return "this deletes the whole repository."
    temps = temp_dirs() | {Path(os.path.realpath(temp)) for temp in temp_dirs()}
    if inside is not None or any(temp in place.parents for temp in temps):
        return None
    return f"{path} is outside the repository. An agent deletes only inside it."


def _short_form(option: str, full: str, least: int) -> bool:
    """git accepts the start of a long option, such as --no-verif."""
    return len(option) >= least and full.startswith(option)


def _runs_program(name: str) -> bool:
    """A git setting name that names a program git may run, or one the guard cannot read."""
    return bool(GIT_RUNS.fullmatch(name) or UNSURE_NAME.search(name))


def _config_sets_program(options: list[str]) -> bool:
    """`git config ...` sets, adds, changes or removes such a setting. Reading one is allowed."""
    words, plain = list(options), []
    while words:
        word = words.pop(0)
        if word == "--":
            plain += words
            break
        if word in GIT_CONFIG_READS and word.startswith("-") and not plain:
            return False                # a read flag counts only before the first name
        if _short_form(word, "--rename-section", 3):
            return True
        if word.startswith("-"):
            if word in GIT_CONFIG_VALUE_OPTIONS and words:
                words.pop(0)
            continue
        plain.append(word)
    if plain[:1] in (["get"], ["list"]):
        return False
    if plain[:1] == ["rename-section"]:
        return True
    if plain[:1] in (["set"], ["unset"]):
        plain = plain[1:]
    return bool(plain) and (_runs_program(plain[0])
                            or any(GIT_RUNS.fullmatch(word) for word in plain))


def _sets_program_word(lead: list[str], bare: list[str]) -> bool:
    """The command sets or exports an environment word that names a program git may run, or one
    that chooses the git folder or config files: on any line, in front of any command, since
    that command may run git (#217 item 3)."""
    sets = [SETS_PROGRAM_WORD, SETS_PLACE_WORD]
    named = [PROGRAM_WORD, PLACE_WORD]
    if any(rule.match(word) for word in [*lead, *bare] for rule in sets):
        return True
    # env reads a word with = as a setting, also one whose name the guard cannot read.
    if any(_base(word) == "env" for word in lead) and "=" in (bare or [""])[0]:
        return True
    program = _base((bare or [""])[0])
    if program not in WORD_SETTERS:
        return False
    names = [arg.partition("=")[0] for arg in _unglue(bare)[1:] if not arg.startswith("-")]
    exports = program in ("export", "declare", "typeset", "readonly", "local")
    return any(any(rule.fullmatch(name) for rule in named)
               or (exports and UNSURE_NAME.search(name)) for name in names)


def _new_repo_config(sub: str, options: list[str]) -> bool:
    """`git clone -c`, `--config` or `--template`, or `git init --template`: settings or hooks
    for the new repository, whatever they name."""
    for option in options:
        if option == "--":
            return False
        name = option.partition("=")[0]
        if _short_form(name, "--template", 3):
            return True
        if sub == "clone" and (_short_form(name, "--config", 3)
                               or re.fullmatch(r"-[a-zA-Z]*c.*", option)):
            return True
    return False


def _option_runs_program(sub: str, options: list[str]) -> bool:
    """A git command with an option or a form that runs a program named on the line."""
    if sub == "filter-branch" or (sub == "bisect" and options[:1] == ["run"]):
        return True
    if sub == "submodule" and "foreach" in options:
        return True
    longs = [*GIT_PROGRAM_OPTIONS, *filter(None, [GIT_SUB_PROGRAM_OPTIONS.get(sub)])]
    letter = GIT_SUB_PROGRAM_LETTER.get(sub)
    for option in options:
        if option == "--":
            return False
        name = option.partition("=")[0]
        if any(_short_form(name, full, least) for full, least in longs):
            return True
        if letter and re.fullmatch(rf"-[a-zA-Z]*{letter}.*", option, re.DOTALL):
            return True
    return False


def _unglue(words: list[str]) -> list[str]:
    """`printf -vNAME` read as `printf -v NAME` (fix round 3)."""
    if "printf" not in (_base(word) for word in words):
        return words
    return [part for word in words for part in (
        ["-v", word[2:]] if word.startswith("-v") and len(word) > 2 else [word])]


def _named_after_setter(words: list[str], names: list[re.Pattern],
                        setters: set[str] = SETS_WITHOUT_EQUALS) -> bool:
    """A listed word after `for`, `select`, `read`, `export`, `printf -v`, `set -a` and the
    rest (or the given `setters`), anywhere later on the line: it may be set without `=`."""
    words = _unglue(words)
    armed = False
    for at, word in enumerate(words):
        before = words[at - 1] if at else ""
        if armed and any(name.fullmatch(word) for name in names):
            return True
        armed = armed or word in setters or (before, word) in (
            ("printf", "-v"), ("-o", "allexport")) or (
            before == "set" and re.fullmatch(r"-[a-zA-Z]*a[a-zA-Z]*", word) is not None)
    return False


def _allexport(words: list[str]) -> bool:
    """`set -a` (or a flag group with a), `set -o allexport` or `shopt -os allexport` (also
    `-so` and `-o -s`): every later setting is exported."""
    def shopt(after: list[str]) -> bool:
        flags = "".join(word for word in after[:2] if word.startswith("-"))
        return "allexport" in after[:3] and "s" in flags and "o" in flags
    return any(word == "set" and (re.fullmatch(r"-[a-zA-Z]*a[a-zA-Z]*", " ".join(after[:1]))
                                  or after[:2] == ["-o", "allexport"])
               or (word == "shopt" and shopt(after))
               for word, after in ((word, words[at + 1:]) for at, word in enumerate(words)))


def _let_commands(commands: list[list[str]]) -> list[list[str]]:
    """The arguments of each `let` that is a command word: the program word of a cut command,
    after the prefixes, as `cd` is found in #204."""
    found = [_split_prefixes(words)[1] for words in commands]
    return [bare[1:] for bare in found if bare[:1] == ["let"]]


def _integer_setting(commands: list[list[str]]) -> bool:
    """`declare`, `typeset`, `local`, `export` or `readonly` with an `-i` flag (also in a group
    like `-ix`) as a command word, found as `_let_commands` finds `let` (fix round 4)."""
    found = [_split_prefixes(words)[1] for words in commands]
    return any(bare[:1] and bare[0] in INTEGER_SETTERS and any(
        re.fullmatch(r"-[a-zA-Z]*i[a-zA-Z]*", arg) for arg in bare[1:]) for bare in found)


def _integer_commands(commands: list[list[str]]) -> list[list[str]]:
    """The arguments of each `declare`, `typeset` or `local` command word with an `-i` flag
    (also in a group like `-ix`), whose values bash reads as arithmetic (#225 item 7)."""
    found = [_split_prefixes(words)[1] for words in commands]
    return [bare[1:] for bare in found if bare[:1] and bare[0] in NAMEREF_SETTERS
            and any(INTEGER_FLAG.fullmatch(arg) for arg in bare[1:])]


def _plain_words(command: str) -> list[str]:
    """The words of the line split at blanks, with quotes and backslashes taken out."""
    return [re.sub(r"[\"'\\]", "", word) for word in command.split()]


def _array_setting(command: str, words: list[str]) -> bool:
    """A word that may set an array with a subscript bash reads as arithmetic: one that starts
    with `name[` (also after a glued `printf -v`), one that starts with `[` and holds `]=`, or
    a compound assignment with `=(` once quotes are removed (fix rounds 4 and 5)."""
    plain = _plain_words(command)
    return (any(SUBSCRIPT.match(word) for word in _unglue(words))
            or any(word.startswith("[") and "]=" in word for word in words)
            or any("=(" in word for word in [*words, *plain]))


def _arithmetic_sets(command: str, words: list[str], commands: list[list[str]]) -> bool:
    """A listed word as a bare name in `((...))`, `$((...))`, `$[...]` or after a `let` command,
    which may set it without a glued `=` (`(( HOME = 5 ))`), on any line (fix round 2)."""
    spans = [text for found in ARITHMETIC.finditer(command) for text in found.groups() if text]
    spans += [" ".join(args) for args in _let_commands(commands)]
    spans += [" ".join(args) for args in _integer_commands(commands)]       # #225 item 7
    if any(BARE_NAME.search(text) for text in spans):
        return True
    # The words without quotes, when the line has arithmetic at all: a listed word inside any
    # word or value, as bash reads a value as arithmetic too (#225 fix round 1).
    arithmetic = (bool(spans) or bool(_let_commands(commands))
                  or bool(_integer_commands(commands)))
    return arithmetic and any(BARE_NAME.search(word)
                              for word in [*words, *_plain_words(command)])


def _unsure_setter(words: list[str], subscript: bool = False) -> bool:
    """A setter whose name the guard cannot read: it holds `$`, a backtick or a pattern. With
    `subscript`, a `[...]` after a plain name is read as a subscript, not a pattern (#213)."""
    bare = _unglue(_split_prefixes(words)[1])
    program = _base((bare or [""])[0])
    if program not in SETTERS:
        return False
    args = bare[1:]
    if program == "printf":
        names = args[args.index("-v") + 1:][:1] if "-v" in args else []
    elif program in ("for", "select"):
        names = args[:1]
    else:
        names = [arg.partition("=")[0] for arg in args if not arg.startswith("-")]
    if subscript:
        names = [re.sub(r"^([A-Za-z_]\w*)\[[^\]]*\]\+?$", r"\1", name) for name in names]
    return any(UNSURE_SET_NAME.search(name) for name in names)


def _git_line_reason(command: str, views: list) -> tuple[str | None, bool]:
    """(a reason to block, whether the line runs git). The line runs git when its text has the
    word git, or a program word, without quotes and backslashes, is git or git-..."""
    commands = [words for view in views if view for _, words in view]
    programs = [_base((_split_prefixes(words)[1] or [""])[0]) for words in commands]
    words = [word for each in commands for word in each]
    git_line = RUNS_GIT.search(command) is not None or any(
        name == "git" or name.startswith("git-")
        for name in [*programs, *(_base(word) for word in words)])
    # #223 item 2: an unread word with git in any case, or an unread command word that may
    # spell git.
    git_line = git_line or any("git" in word.lower() for word in [*command.split(), *words]
                               if UNREAD_SIGNS.search(word)) or any(map(_may_be_git, programs))
    # A listed word set by for, select, read and the rest, on any line (#217 fix round 1).
    names = [PROGRAM_WORD, PLACE_WORD]
    raw = RAW_WORD.findall(command)
    if any(_named_after_setter(found, names) for found in (words, raw)):
        return GIT_PROGRAM_REASON, git_line
    if _arithmetic_sets(command, words, commands) or (git_line and (
            GIT_LINE_ARITHMETIC.search(command) or _let_commands(commands)
            or _integer_setting(commands) or _array_setting(command, words))):
        return GIT_PROGRAM_REASON, git_line
    allexport = _allexport(words) or _allexport(raw)
    if (git_line or allexport) and any(_unsure_setter(each) for each in commands):
        return GIT_PROGRAM_REASON, git_line
    if git_line and any(_short_form(word.partition("=")[0], full, 3)
                        and word.partition("=")[0] != full
                        for word in words for full in GIT_LISTED_LONG):
        return GIT_OPTION_REASON, git_line
    # #220, #217 item 5: -C, --git-dir, --work-tree and --namespace in any spelling (`-Cx`,
    # `=` forms, a start of the name), on any word of a git line, quoted parts too.
    if git_line and any(_git_location_option(word) for word in [*words, *(
            re.sub(r"[\"'\\]", "", raw_word) for raw_word in command.split())]):
        return GIT_LOCATION_REASON, git_line
    if git_line and (SETS_PLACE_WORD.search(command) or any(
            GIT_RUNS_SET.search(word) for word in [*words, *command.split()])):
        return GIT_PROGRAM_REASON, git_line
    return None, git_line


def _may_be_git(program: str) -> bool:
    """A command word the guard cannot read whose plain letters, with each `$NAME`, `${...}`,
    backtick, pattern sign and quote taken out, are a part of git in any case (#223)."""
    if not UNREADABLE_PROGRAM.search(program):
        return False
    left = UNREAD_PARTS.sub("", program).lower()
    return bool(left) and (left in "git" or "git" in left)


def _raw_cut(command: str) -> list[tuple[str, list[str]]]:
    """The commands of the line as written, with each word's quotes and backslashes (#223 fix
    round 1). The line is rendered and cut as split_commands does, with each $(...) read in
    place, but not shlex-unquoted."""
    text, bodies = _render(command, True, False)
    if bodies and not _only_data_readers(text):
        text = _render(command, True, True)[0]
    return _cut_tokens(_raw_tokens(text.replace("\n", " ; ")), raw=True)


def _program_word(words: list[str]) -> str:
    """The command word, after the redirects and prefixes."""
    return (_split_prefixes(_redirects(words)[1])[1] or [""])[0]


def _marked_reason(commands: list[list[str]]) -> str | None:
    """The reason for a mark _cut_tokens puts in the words of a command (fix rounds 2 and 3)."""
    for words in commands:
        for mark, reason in ((LEADING_REDIRECT, LEADING_REDIRECT_REASON),
                             (AFTER_REDIRECT, AFTER_REDIRECT_REASON),
                             (HERE_WORD, HERE_WORD_REASON)):
            if mark in words:
                return reason
    return None


def _raw_tokens(text: str) -> list[str]:
    """The words and sign groups of a rendered line as bash splits them, with each word's quotes
    and backslashes kept (`"R"EADME.md` and `a\\ b` are one word each; fix round 2)."""
    tokens, at, text = [], 0, text.rstrip()
    while at < len(text):
        found = RAW_TOKEN.match(text, at)
        if not found or found.end() == at:
            raise _Unsure
        tokens.append(found[1] or found[2])
        at = found.end()
    return tokens


def _split_sign(token: str) -> tuple[str, str]:
    """A sign group as (its separators, its redirect sign or ""): `;>` is `;` and `>`, `&>` is a
    redirect, `)>` is `)` and `>`. A group that is not read for sure raises _Unsure."""
    at = next((at for at, char in enumerate(token) if char in "<>"), len(token))
    separators, sign = token[:at], token[at:]
    if separators.endswith("&") and not separators.endswith("&&") and sign.startswith(">"):
        separators, sign = separators[:-1], "&" + sign
    if sign and not REDIRECT_SIGN.fullmatch(sign):
        raise _Unsure
    return separators, sign


def _leads(before: str) -> bool:
    """A sign after this rendered text starts its command: only LEAD_WORDS and assignments
    follow the last separator, with a number or {name} glued to the sign, and that separator is
    not the `)` of a subshell (fix rounds 2 and 3)."""
    found = list(re.finditer(r"[;&|()\n]", before))
    if found and found[-1][0] == ")":
        return False
    lead = before[found[-1].end():].split() if found else before.split()
    if lead and FD_WORD.fullmatch(lead[-1]):        # `0<<<`: part of the redirect
        lead = lead[:-1]
    return all(word in LEAD_WORDS or ASSIGNMENT.fullmatch(word) for word in lead)


def _cut_tokens(tokens: list[str], raw: bool = False) -> list[tuple[str, list[str]]]:
    """Cut tokens into commands, each with the signs in front of it. A `>` redirect stays in as
    a word with its target; `<`, `<<`, `<&` and `<<<` with their word are left out (fix rounds 2
    and 3). A number or {name} glued to a sign (marked by the reader) is part of the redirect;
    a spaced one is a word (#229). Marks in the words:
    LEADING_REDIRECT for a redirect that comes first (after LEAD_WORDS and assignments, not
    after the `)` of a subshell; a `<<<` is found by `_leads`), AFTER_REDIRECT for a word that
    is no redirect or target after a redirect, HERE_WORD for a here-string word with $, a
    backtick, a quote or a backslash, read in the raw cut only (`raw`: the words keep their
    quotes), where a word wholly in double quotes with no $(, backtick or backslash is data
    (#229 item 6)."""
    found: list[tuple[str, list[str]]] = []
    signs, words, closed, target = "", [], False, ""
    redirected = out_target = last_extra = False
    extra = 0                             # words after a redirect that are no target
    for token in tokens:
        if target:
            if (raw and target == "<<<" and UNREAD_COMMAND_SIGNS.search(token)
                    and not DATA_HERE_WORD.fullmatch(token)):
                words.append(HERE_WORD)
            target, last_extra = "", False
            continue
        if not set(token) <= PUNCTUATION:
            words.append(token)
            last_extra = redirected and not out_target
            extra += last_extra
            out_target = False
            continue
        separators, sign = _split_sign(token)
        if separators:
            if extra:
                words.append(AFTER_REDIRECT)
            if words:
                found.append((signs, words))
                signs, words = "", []
            signs += " " + separators
            closed = separators.endswith(")")
            redirected = out_target = last_extra = False
            extra = 0
        if not sign:
            continue
        if words and FD_WORD.fullmatch(words[-1]) and (last_extra or not redirected):
            words.pop()
            extra -= last_extra
        if sign != "<<<" and not closed and all(
                word in LEAD_WORDS or ASSIGNMENT.fullmatch(word) for word in words):
            words.append(LEADING_REDIRECT)
        redirected, last_extra = True, False
        if sign in INPUT_SIGNS or sign == "<<<":
            target = sign
        else:
            words.append(sign)
            out_target = True
    if extra:
        words.append(AFTER_REDIRECT)
    return [*found, (signs, words)] if words else found


def _git_location_option(word: str) -> bool:
    """`-C`, `-CDIR`, or a start of --git-dir, --work-tree or --namespace, with or without `=`."""
    name = word.partition("=")[0]
    return word.startswith("-C") or any(_short_form(name, full, 3) for full in GIT_LOCATION_LONG)


def _builtin_reason(command: str, views: list) -> str | None:
    """On any line, after quote and backslash removal: a nameref (#217 item 1); a word with `[`
    and `$(`, `$((` or a backtick, and a -p or -v value with `[` of wait, read, printf, mapfile
    or readarray, glued or not (#217 item 7)."""
    commands = [words for view in views if view for _, words in view]
    if any("[" in word and COMMAND_IN_SUBSCRIPT.search(word) for word in [
            *_plain_words(command), *(word for each in commands for word in each)]):
        return SUBSCRIPT_REASON
    for each in commands:
        bare = _split_prefixes(each)[1]
        program, args = _base((bare or [""])[0]), bare[1:]
        if program in NAMEREF_SETTERS and any(NAMEREF_OPTION.fullmatch(arg) for arg in args):
            return NAMEREF_REASON
        # #225 item 8: `wait -p HOME` (also `-pHOME`, `-fp HOME`), `getopts ab HOME`.
        if program in NAME_SETTING_BUILTINS and any(LISTED_NAME.fullmatch(
                re.sub(r"^-[A-Za-z]*p", "", arg) if program == "wait" else arg) for arg in args):
            return GIT_PROGRAM_REASON
        # Fix round 1: a setter option the guard cannot read (`declare -$N`) may be -n.
        if program in INTEGER_SETTERS and any(
                arg[:1] in ("-", "+") and UNREADABLE_TARGET.search(arg) for arg in args):
            return NAMEREF_REASON
        if program not in SUBSCRIPT_PROGRAMS:
            continue
        for at, arg in enumerate(args):
            letters = re.match(r"-[A-Za-z]*", arg)
            if not letters or not set(letters[0]) & set("pv"):
                continue
            after = args[at + 1] if at + 1 < len(args) else ""
            if "[" in arg or (letters[0] == arg and "[" in after):
                return SUBSCRIPT_REASON
    return None


def _shell_text(words: list[str]) -> str | None:
    """The text a shell runs with -c, SHELL_BLOCKED, or None for no shell or a shell that runs a
    script file. The shell may come after the prefixes (env, nice, nohup, sudo, command, exec),
    timeout, and as `busybox sh` (#217 item 3). A shell anywhere after xargs, or after a find
    -exec, -execdir, -ok or -okdir, is blocked outright (fix round 1)."""
    lead, rest, _ = _split_prefixes(words)
    xargs = any(_base(word) == "xargs" for word in lead)
    while rest:
        name = _base(rest[0])
        if name == "busybox" and _base((rest[1:] or [""])[0]) in SHELLS:
            rest = rest[1:]
        elif name in SHELLS:
            return SHELL_BLOCKED if xargs else _shell_args(rest[1:])
        elif name in ("xargs", "find"):
            start = 1 if name == "xargs" else next(
                (at + 1 for at, word in enumerate(rest) if word in FIND_RUNS), len(rest))
            runs = any(_base(word) in SHELLS for word in rest[start:])
            return SHELL_BLOCKED if runs else None
        else:
            return None
    return None


def _shell_args(args: list[str]) -> str | None:
    """Read a shell's options (fix round 1). With an option group that holds `c`, the text is
    the next word: one literal word with no $, backtick or \\, not empty and not {}, or
    SHELL_BLOCKED. A group with `s`, `-`, /dev/stdin or no script word reads the input:
    SHELL_BLOCKED. Each `o` or `O` in a group takes one more word, as do --rcfile, --init-file
    and --emulate. None: a script file."""
    given = stdin = False
    at = 0
    while at < len(args):
        word = args[at]
        if word in ("--", "-"):
            stdin = stdin or word == "-"
            at += 1
            break
        if word in SHELL_VALUE_LONG:
            at += 2
        elif word.startswith("--"):
            at += 1
        elif re.fullmatch(r"[-+][A-Za-z]+", word):
            given = given or "c" in word
            stdin = stdin or (word[0] == "-" and "s" in word)
            at += 1 + word.count("o") + word.count("O")
        else:
            break
    rest = args[at:]
    if stdin:
        return SHELL_BLOCKED
    if given:
        text = (rest or [""])[0]
        unsure = not text or "{}" in text or SHELL_TEXT_SIGNS.search(text) is not None
        return SHELL_BLOCKED if unsure else text
    # Fix round 2: a script word that is a stream, a <(...) or >(...), under /dev/ or /proc/,
    # or holds $ or a backtick.
    if not rest or rest[0] == "-" or _stream(rest[0], False) or rest[0].startswith(
            ("/dev/", "/proc/", "<(", ">(")) or re.search(r"[$`]", rest[0]):
        return SHELL_BLOCKED
    return None


def _git_word(word: str) -> bool:
    """A word that names git: `git`, `/usr/bin/git`, or a dashed git program."""
    return RUNS_GIT.search(word) is not None or _base(word).startswith("git-")


def _stream(arg: str, moves: bool) -> bool:
    """A file to source that is a <(...) (the word OUTPUT), stdin or a file handle, in any
    spelling; a relative one only on a line that changes folder. On any line, a path that
    holds stdin, /fd/, /proc/ or /dev/ anywhere, or starts with .. (fix round 4), ~- or ~+
    (fix round 5)."""
    path = re.sub(r"^/+", "/", posixpath.normpath(arg))
    return (OUTPUT in arg or SOURCED_STREAM.match(path) is not None
            or any(SOURCED_ANYWHERE.search(each) or each.startswith(("..", "~-", "~+"))
                   for each in (arg, path))
            or (moves and RELATIVE_STREAM.search(path) is not None))


def _alias_reason(command: str, views: list) -> tuple[str | None, bool]:
    """(a reason to block, whether the line names an alias) (#213). Blocked: any `BASH_ALIAS`
    text once quotes and backslashes are taken out; an `alias` command word (after the prefixes,
    in an eval text and in a substitution too) with a word that holds `=`, `$`, a backtick, a
    pattern or a brace; a `source` or `.` of a <(...), stdin or a file handle (fix round 2); a
    setter whose name the guard cannot read, and a command word with a brace before `=`, on
    any line (fix round 3)."""
    commands = [words for view in views if view for _, words in view]
    words = [*_plain_words(command), *(word for each in commands for word in each)]
    if any("BASHOPTS" in word and "expand_aliases" in word for word in words) or (
            "expand_aliases" in words
            and any(re.fullmatch(r"-[A-Za-z]*[sO][A-Za-z]*", word) for word in words)):
        return EXPAND_ALIASES_REASON, True
    if any("BASH_ALIAS" in word for word in words):
        return ALIAS_REASON, True
    split = [_split_prefixes(each) for each in commands]
    moves = any(env_folder is not None or bare[:1] and bare[0] in CHANGE_FOLDER | {"popd"}
                for _, bare, env_folder in split)
    # Fix round 5: on a line that changes folder, or names an alias, any source is blocked.
    lost = moves or any(ALIAS_WORD.search(word) for word in words)
    for each, (lead, bare, _) in zip(commands, split, strict=True):
        program, args = _base((bare or [""])[0]), bare[1:]
        if program in ("source", ".") and lost:
            return SOURCE_MOVED_REASON, True
        if program == "alias" and any("=" in arg or UNSURE_SET_NAME.search(arg) for arg in args):
            return ALIAS_REASON, True
        if program in ("source", ".") and any(_stream(arg, moves) for arg in args):
            return ALIAS_REASON, True
        if _unsure_setter(each, subscript=True) or any(
                "=" in word and "{" in word.partition("=")[0] for word in [*lead, *bare[:1]]):
            return SETTER_NAME_REASON, True
    return None, any(ALIAS_WORD.search(word) for word in words)


def check_git(args: list[str], branch: str) -> tuple[str | None, str, list[str]]:
    """Return (a reason to block, the git command, its arguments)."""
    rest = list(args)
    while rest and rest[0].startswith("-"):
        option = rest.pop(0)
        value = rest.pop(0) if option in GIT_VALUE_OPTIONS and rest else ""
        if option == "-c" and value.lower().startswith("core.hookspath"):
            return HOOKS_REASON, "", []
        if option.startswith("--config-env="):
            option, value = "--config-env", option.partition("=")[2]
        if option in ("-c", "--config-env") and _runs_program(value.partition("=")[0]):
            return GIT_PROGRAM_REASON, "", []
        # `--exec-path` alone only prints the folder; with a value git runs its programs there.
        if option.startswith("--exec-path=") or (option == "--exec-path" and value):
            return GIT_PROGRAM_REASON, "", []
    if not rest:
        return None, "", []
    sub, options = rest[0], rest[1:]
    if sub == "config" and any(option.lower() == "core.hookspath" for option in options):
        return HOOKS_REASON, sub, options
    if sub == "config" and _config_sets_program(options):
        return GIT_PROGRAM_REASON, sub, options
    if sub in ("clone", "init") and _new_repo_config(sub, options):
        return GIT_PROGRAM_REASON, sub, options
    if _option_runs_program(sub, options):
        return GIT_OPTION_REASON, sub, options
    if sub == "push":
        for option in options:
            if _short_form(option, "--no-verify", 6):
                return "this push skips the hooks.", sub, options
            # #278 fix round 2: --force-with-lease and --force-if-includes are force pushes too.
            forced = (_short_form(option, "--force", 4) or option.startswith("--force")
                      or option == "--mirror")
            if forced or re.fullmatch(r"-[a-zA-Z]*f[a-zA-Z]*", option):
                reason = f"git push {option} is not allowed (a force push or a mirror)."
                return reason, sub, options
            if option.startswith("+"):
                return f"git push {option} is a force push.", sub, options
    if sub == "commit":
        previous = ""
        for option in options:
            if option == "--":
                break
            skips = (_short_form(option, "--no-verify", 6)
                     or re.fullmatch(r"-[a-zA-Z]*n[a-zA-Z]*", option))
            if previous not in COMMIT_VALUE_OPTIONS and skips:
                return "this commit skips the hooks.", sub, options
            previous = option
    if sub == "reset" and "--hard" in options and branch == "main":
        return "git reset --hard on main is not allowed.", sub, options
    return None, sub, options


class _Unsure(Exception):
    """A part of the line that the guard cannot cut out for sure."""


# A heredoc end word the guard reads for sure: plain, or wholly in one pair of quotes.
END_WORD = re.compile(r"[ \t]*('[\w-]+'|\"[\w-]+\"|[\w-]+)(?=[\s;&|<>()]|$)", re.ASCII)
WORD = re.compile(r"[ \t]*((?:[^\s;&|<>()'\"\\]|'[^']*'|\"[^\"]*\"|\\.)+)")
MARK = re.compile(r"\0(\d+)\0")


@dataclass
class _Reader:
    """Reads a line as bash does, to find every `$(...)`, `...`, `<(...)` and `>(...)`, in
    double quotes or not, nested too (#211). Each becomes the word OUTPUT; with `subshells` its
    commands follow as `( ... )`. Text in single quotes and comments stay out. A heredoc or
    here-string body is kept apart in `bodies`, with a mark in its place."""
    text: str
    subshells: bool
    bodies: list[str] = field(default_factory=list)

    def line_end(self, at: int) -> int:
        end = self.text.find("\n", at)
        return len(self.text) if end < 0 else end

    def output(self, inner: str) -> str:
        if re.search(r"(^|[\s;&|(])case\s", inner):      # its `)` may end $( too early
            raise _Unsure
        return OUTPUT + (f" ( {inner} ) " if self.subshells else "")

    def substitution(self, at: int) -> tuple[str, int]:
        """The `$(...)`, `<(...)`, `>(...)` or `...` at `at`, and the place after it."""
        if self.text[at] != "`":
            inner, at = self.part(at + 2, ")")
            return self.output(inner), at
        end = self.text.find("`", at + 1)
        if end < 0 or "\\" in self.text[at:end]:      # `\` in `...` changes what it runs
            raise _Unsure
        inner = _Reader(self.text[at + 1:end], self.subshells, self.bodies).part(0, "")[0]
        return self.output(inner), end + 1

    def arithmetic(self, at: int) -> int:
        """The place after the `$((...))` at `at`. It may not hold a command or a `<<`."""
        depth, end = 2, at + 3
        while depth > 1 and end < len(self.text):
            depth += (self.text[end] == "(") - (self.text[end] == ")")
            end += 1
        inside = self.text[at + 3:end]
        if depth > 1 or self.text[end:end + 1] != ")" or re.search(r"\$\(|`|<<", inside):
            raise _Unsure
        return end + 1

    def braces(self, at: int) -> int:
        """The place after the `${...}` at `at`. It may not hold a `)`, a quote, a `\\`, a
        command or a `<<`, which bash reads in ways the guard does not follow."""
        depth, end = 1, at + 2
        while depth and end < len(self.text):
            if self.text[end] in ")\"'`\\" or self.text.startswith(("$(", "<<"), end):
                raise _Unsure
            depth += (self.text[end] == "{") - (self.text[end] == "}")
            end += 1
        if depth:
            raise _Unsure
        return end

    def escape(self, at: int, out: list[str]) -> int:
        """A `\\`: a line break after it is taken out; `\\`` is not read for sure."""
        if self.text[at + 1:at + 2] in ("`", ""):
            raise _Unsure
        out.append("" if self.text[at + 1] == "\n" else self.text[at:at + 2])
        return at + 2

    def double(self, at: int) -> tuple[str, int]:
        """The "..." text that starts after `at`; each command in it is cut out of the quotes."""
        text, out, at = self.text, ['"'], at + 1
        while at < len(text):
            if text[at] == '"':
                return "".join(out) + '"', at + 1
            if text[at] == "\\":
                at = self.escape(at, out)
            elif text.startswith(("$((", "${"), at):
                end = (self.arithmetic if text[at + 1] == "(" else self.braces)(at)
                out.append(text[at:end])
                at = end
            elif text.startswith("$(", at) or text[at] == "`":
                piece, at = self.substitution(at)
                if text[at:at + 1] == '"':        # it ends the text: no empty word after it
                    return "".join(out) + '"' + piece, at + 1
                out.append(f'"{piece}"')
            else:
                out.append(text[at])
                at += 1
        raise _Unsure

    def single(self, at: int) -> int:
        """The place after the '...' or $'...' text at `at`."""
        ansi = self.text[at] == "$"           # in $'...', \' does not end it
        end = at + ansi + 1
        while end < len(self.text) and self.text[end] != "'":
            end += 1 + (ansi and self.text[end] == "\\")
        if end >= len(self.text):
            raise _Unsure
        return end + 1

    def comparison(self, at: int, out: list[str]) -> bool:
        """#229 item 6, fix round 1: the `<` or `>` at `at` compares only when the text, after
        leading spaces, starts with `[[ `, and the text before the sign holds no separator sign,
        backslash, `$(`, `$((` or `]]` (an escaped `\\;` or the `)` of a `$((...))` is no
        separator), and its `]]` follows on the same line with no separator or sign between.
        Any other line reads the sign as a redirect, as before (`x && [[ a < b ]]` blocks)."""
        if self.text[at + 1:at + 2] in ("<", ">", "&", "|", "("):
            return False
        before = "".join(out)
        after = re.match(r"[^;&|()<>\n]*?(?<!\S)\]\](?=[\s;&|)]|$)", self.text[at + 1:])
        return (before.lstrip().startswith("[[ ") and "]]" not in before.split()
                and not re.search(r"[;&|()\n\\]|\$\(", before) and after is not None)

    @staticmethod
    def glue(out: list[str]) -> None:
        """#229 item 1: a lone number or {name} glued to the redirect sign that starts here is
        part of the redirect: it gets the GLUE mark (FD_WORD)."""
        if re.search(r"(?:^|[\s;&|()])(?:\d+|\{[A-Za-z_]\w*\})$", "".join(out)):
            out.append(GLUE)

    def mark(self, body: str) -> str:
        self.bodies.append(body)
        return f"\0{len(self.bodies) - 1}\0"

    def heredoc(self, at: int, pending: list[tuple[str, bool, bool]]) -> int:
        """Reads the end word of the `<<` before `at`; the body comes after the line. A `<<`
        in `((...))` or `$[...]` is a shift, and an end word that is not plain may end the
        body elsewhere than the guard thinks: both block the line."""
        strip = self.text.startswith("-", at)
        word = END_WORD.match(self.text, at + strip)
        if not word or re.search(r"\(\(|\$\[", self.text):
            raise _Unsure
        bare = word[1].strip("'\"")
        pending.append((bare, bare != word[1], strip))
        return word.end()

    def here_string(self, at: int) -> str:
        """A mark for the word after the `<<<` before `at`, as its program reads it."""
        word = WORD.match(self.text, at)
        try:
            return self.mark(" ".join(shlex.split(word[1])) if word else "")
        except ValueError:
            raise _Unsure from None

    def read_bodies(self, at: int, pending: list[tuple[str, bool, bool]]) -> tuple[str, int]:
        marks = ""
        for end_word, quoted, strip in pending:
            lines = []
            while True:
                if at > len(self.text):
                    raise _Unsure                     # no end line
                end = self.line_end(at)
                line, at = self.text[at:end], end + 1
                if (line.lstrip("\t") if strip else line) == end_word:
                    break
                lines.append(line)
            body = "\n".join(lines)
            # Without quotes, the shell runs these in the body, and a `\` joins two lines.
            if not quoted and re.search(r"\$\(|`|\\$", body, re.MULTILINE):
                raise _Unsure
            marks += self.mark(body)
        pending.clear()
        return marks, min(at, len(self.text))

    def part(self, at: int, closer: str) -> tuple[str, int]:
        """The text from `at` up to `closer` (`)`, or "" for the end), and the place after it."""
        text, out, depth = self.text, [], 0
        pending: list[tuple[str, bool, bool]] = []
        word_start = True             # a `#` here starts a comment
        while at < len(text):
            char = text[at]
            if char == closer and depth == 0:
                return "".join(out), at + 1
            joined = text.startswith("\\\n", at)
            if char == "\\":
                at = self.escape(at, out)
            elif char == "'" or text.startswith("$'", at):
                end = self.single(at)
                out.append(text[at:end])
                at = end
            elif char == '"':
                piece, at = self.double(at)
                out.append(piece)
            elif char == "#" and word_start:
                at = self.line_end(at)
            elif text.startswith(("$((", "${"), at):
                end = (self.arithmetic if text[at + 1] == "(" else self.braces)(at)
                out.append(text[at:end])
                at = end
            elif text.startswith(("$(", "<(", ">("), at) or char == "`":
                piece, at = self.substitution(at)
                out.append(piece)
            elif char in "<>" and self.comparison(at, out):
                out.append(f" {COMPARISON} ")
                at += 1
            elif text.startswith("<<<", at):
                self.glue(out)
                if _leads("".join(out)):         # `<<< x cmd` (#223 fix round 2)
                    out.append(f" {LEADING_REDIRECT} ")
                out.append(self.here_string(at + 3) + "<<<")
                at += 3
            elif text.startswith("<<", at):
                self.glue(out)
                end = self.heredoc(at + 2, pending)
                out.append(text[at:end])
                at = end
            elif char == "\n" and pending:
                marks, at = self.read_bodies(at + 1, pending)
                out.append("\n" + marks)
                char = "\n"
            else:
                if char in "<>":
                    self.glue(out)
                depth += (char == "(") - (char == ")")
                out.append(char)
                at += 1
            # Only a plain separator starts a word: not the `)` that ends a $(...) or $((...)).
            word_start = word_start if joined else char in " \t\n;&|()"
        if closer or pending:
            raise _Unsure
        return "".join(out), at


# Programs that only read their input as data, so a heredoc fed to them is not commands. `git`
# counts only as `git commit`, with `commit` as the very next word.
DATA_READERS = {"cat", "tee", "wc", "head", "tail", "grep", "git", "read"}     # read: #229
RUNS_SOMETHING = re.compile(r"program|command|exec|shell|--pager")     # an option that may run one
# A git commit that may run an editor, a template or a cleanup on the message.
GIT_EDITS = re.compile(r"^(-[A-Za-z]*[et]|--[etc])|EDITOR|VISUAL|GIT_")


def _render(command: str, subshells: bool, read_bodies: bool) -> tuple[str, bool]:
    """The line with each command substitution cut out (see _Reader), and whether it has a
    heredoc or here-string. With `read_bodies`, each body is read as commands in its place."""
    if re.search(r"[\0\x01\x03]", command):        # the marks of the reader (#229)
        raise _Unsure
    reader = _Reader(command, subshells)
    text = reader.part(0, "")[0]
    # A body not read leaves no sign, so a here-string does not cut its command (fix round 3).
    return MARK.sub(lambda mark: " ; " + _render(reader.bodies[int(mark[1])], subshells,
                                                  True)[0] + " ; " if read_bodies else " ",
                    text), bool(reader.bodies)


def _tokens(text: str) -> list[str]:
    lexer = shlex.shlex(text.replace("\n", " ; "), posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    lexer.commenters = ""                   # _render took the comments out
    return list(lexer)


def _cut(text: str) -> list[tuple[str, list[str]]]:
    return _cut_tokens(_tokens(text))


def _reads_data(words: list[str], git_edits: bool) -> bool:
    """The command only reads its input as data: its program word is on the list itself, with
    no assignment or prefix (env, exec, `!`) in front, and no word may run a program. git counts
    only as `git commit` in a line that sets no editor or template (`git_edits`)."""
    if not words or ASSIGNMENT.fullmatch(words[0]):
        return False
    if any(RUNS_SOMETHING.search(word) for word in words):
        return False
    if words[0] == "git":
        return words[1:2] == ["commit"] and not git_edits
    return words[0] in DATA_READERS


def _only_data_readers(text: str) -> bool:
    """Every command of the line only reads data (_reads_data). The words are read as written
    (quotes kept). Each redirect is left out with its target, wherever it stands (`<<'EOF' sh`
    runs sh). A separator glued to a redirect (`;<<`, `|>`) is not trusted, nor is `$'...'`:
    then no command counts. A line with xargs, or a program word that bash may still change
    (a pattern, a quote or `\\`), is not sure."""
    if "$'" in text:
        return False
    if any(_base(token) == "xargs" for token in _tokens(text)):
        raise _Unsure
    lexer = shlex.shlex(text.replace("\n", " ; "), posix=False, punctuation_chars=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    tokens = list(lexer)
    git_edits = any(GIT_EDITS.search(token.strip("\"'")) for token in tokens)
    commands, words, target = [], [], False
    for token in [*tokens, ";"]:
        if target:
            target = False
        elif set(token) <= PUNCTUATION:
            target = "<" in token or ">" in token
            if target and set(token) & set(";|&()"):
                return False
            if not target and words:
                commands.append(words)
                words = []
        else:
            words.append(token)
    for words in commands:
        named = [next((word for word in words if not ASSIGNMENT.fullmatch(word)), ""),
                 (_strip_prefixes(words) or [""])[0]]
        if any(re.search(r"[*?\[\\\"']", word) for word in named):
            raise _Unsure
    return all(_reads_data(words, git_edits) for words in commands)


def split_commands(command: str, subshells: bool = True) -> list[tuple[str, list[str]]] | None:
    """Cut a command line into its single commands, each with the signs in front of it (`;`,
    `&&`, `||`, `|`, `&`, `(`, `)`, "" for the first). Redirect signs stay in as their own word.
    A `$(...)`, `...`, `<(...)` or `>(...)` part, in double quotes or not, stays in its command
    as the word OUTPUT, which the guard cannot know. With `subshells`, its commands follow it as
    a subshell `( ... )`. A heredoc or here-string body is read as commands too, unless every
    command of the line only reads data (_only_data_readers). None when the guard cannot cut
    the line for sure, or when the line has xargs and a body."""
    try:
        text, bodies = _render(command, subshells, False)
        if bodies and not _only_data_readers(_render(command, True, False)[0]):
            text = _render(command, subshells, True)[0]
        return _cut(text)
    except (ValueError, _Unsure):
        return None


def _is_redirect(word: str) -> bool:
    return set(word) <= PUNCTUATION and ">" in word


def _env_options(words: list[str]) -> tuple[str | None, list[str], list[str]]:
    """Read the options of `env` as GNU getopt does: (the folder of `-C DIR`, `-iCDIR`,
    `--chdir[=]DIR` or a short form such as `--ch`, the option words, the words after them).
    env runs the command in that folder (#209). `-S TEXT` (`--split-string`) is cut into words
    with its quotes taken off, which env then reads as more options and the command; a text with
    `${` or one the guard cannot cut gives the command UNREADABLE."""
    folder, used = None, []
    while words and words[0].startswith("-") and words[0] != "--":
        word, words = words[0], words[1:]
        used.append(word)
        name, equals, value = word.partition("=")
        if word.startswith("--"):
            option = next((full for full in ("--chdir", "--unset", "--split-string", "--argv0")
                           if _short_form(name, full, 3)), "")
            takes = bool(option) and not equals
        else:
            at = next((at for at, flag in enumerate(word) if flag in "uCSa"), 0)
            option = {"C": "--chdir", "S": "--split-string"}.get(word[at], "")
            value = word[at + 1:]
            takes = at > 0 and not value
        if takes:
            value, words = (words[0], words[1:]) if words else ("", words)
            used.append(value)
        if option == "--chdir":
            folder = posixpath.join(folder or "", value)
        elif option == "--split-string":
            try:
                words = [*shlex.split(value), *words]
            except ValueError:
                return folder, used, [UNREADABLE]
            # env also reads ${...}, `\_` (a word break) and `#` (a comment); shlex does not.
            if any(sign in value for sign in ("${", "\\", "#")):
                return folder, used, [UNREADABLE]
    if words[:1] == ["--"]:
        used, words = [*used, "--"], words[1:]
    return folder, used, words


def _sudo_options(words: list[str]) -> tuple[str | None, list[str]]:
    """(the folder of `sudo -D DIR`, `-DDIR`, `--chdir[=]DIR` or `-R`/`--chroot`, the words
    after the options). sudo runs the command in that folder (#212)."""
    folder = None
    while words and words[0].startswith("-") and words[0] != "--":
        word, words = words[0], words[1:]
        name, equals, value = word.partition("=")
        if word.startswith("--"):
            # getopt_long takes any start of a long name: `--chd`, `--ch` (fix round 1).
            moves = any(_short_form(name, full, 4) for full in SUDO_FOLDER_LONG)
            takes = moves or any(_short_form(name, full, 3) for full in SUDO_VALUE_LONG)
            if takes and not equals:
                value, words = (words[0], words[1:]) if words else ("", words)
            if moves:
                folder = posixpath.join(folder or "", value)
            continue
        # Index 0 is the dash, so 0 means no letter that takes a value.
        at = next((at for at, flag in enumerate(word) if flag in SUDO_VALUE_LETTERS), 0)
        if not at:
            continue
        value = word[at + 1:]
        if not value:
            value, words = (words[0], words[1:]) if words else ("", words)
        if word[at] in "DR":
            folder = posixpath.join(folder or "", value)
    if words[:1] == ["--"]:
        words = words[1:]
    return folder, words


def _split_prefixes(words: list[str]) -> tuple[list[str], list[str], str | None]:
    """(the words in front of the command, the command and its arguments, the folder env
    runs it in, or None)."""
    lead: list[str] = []
    folder = None
    while words:
        word, name = words[0], _base(words[0])    # /usr/bin/env is env too
        if ASSIGNMENT.fullmatch(word):
            used, rest = [word], words[1:]
        elif name == "env":
            found, used, rest = _env_options(words[1:])
            folder = folder if found is None else posixpath.join(folder or "", found)
            used = [word, *used]
        elif name == "sudo":
            found, rest = _sudo_options(words[1:])
            folder = folder if found is None else posixpath.join(folder or "", found)
            used = words[:len(words) - len(rest)]
        elif name in WRAPPERS:
            found = _wrapped(name, words[1:])
            used, rest = ((words, [UNREAD_WRAPPER]) if found is None
                          else (words[:len(words) - len(found)], found))
        elif name in PREFIXES:
            rest = words[1:]
            while rest and rest[0].startswith("-"):
                # exec -a NAME (also -la, -ca): NAME is not the program (#217 fix round 1).
                exec_name = name == "exec" and re.fullmatch(r"-[cl]*a", rest[0]) is not None
                skip = 2 if rest[0] in PREFIX_VALUE_OPTIONS or exec_name else 1
                rest = rest[skip:]
            used = words[:len(words) - len(rest)]
        else:
            break
        lead, words = lead + used, rest
    return lead, words, folder


def _wrapped(name: str, words: list[str]) -> list[str] | None:
    """The command a wrapper runs, after its options, their values and the words before the
    command (the timeout duration, the chrt priority, the taskset mask, the flock lock file), or
    None when an option is not known or a word is missing (#217 fix round 2)."""
    flags, values, glued, long_flags, long_values, before = WRAPPERS[name]
    rest = list(words)
    while rest and rest[0].startswith("-") and rest[0] != "-":
        word = rest.pop(0)
        if word == "--":
            break
        if word.startswith("--"):
            option, equals, _ = word.partition("=")
            if option in WRAPPER_OPTIONAL_LONG.get(name, set()):
                if not equals:
                    return None
            elif option in long_values and not equals:
                if not rest:
                    return None
                rest.pop(0)
            elif option not in long_values and option not in long_flags:
                return None
            continue
        if name == "nice" and re.fullmatch(r"-\d+", word):
            continue
        for at, letter in enumerate(word[1:], 1):
            if letter in values:
                if at == len(word) - 1:
                    if not rest:
                        return None
                    rest.pop(0)
                break
            if letter in glued:          # a bare -l, -i or -e: the value is not glued on
                if at == len(word) - 1:
                    return None
                break
            if letter not in flags:
                return None
    if len(rest) < before:
        return None
    if name == "timeout" and not re.fullmatch(r"[0-9.]+[smhd]?", rest[0]):
        return None
    if name == "chrt" and not rest[0].isdigit():
        return None
    # An option after the words before the command (`flock FILE -c TEXT`) is not known either.
    if rest[before:before + 1] and rest[before].startswith("-"):
        return None
    return rest[before:]


def _strip_prefixes(words: list[str]) -> list[str]:
    return _split_prefixes(words)[1]


@dataclass
class _Link:
    """What `ln`, `link`, `cp`, `mv` or `install` was asked, read as GNU getopt reads it: a long
    option may be shortened to any unique start (`--lin` is `--link`), short flags may be joined
    (`-st DIR`), and the folder may come as `-t DIR`, `-tDIR` or `--target-directory[=]DIR`."""
    symbolic: bool = False
    hard: bool = False
    writes_all: bool = False                # every name is written (mv; install -d)
    backup: bool = False                    # -b, --backup or -S: the old target is kept
    suffix: str | None = None               # -S or --suffix
    sure_names: bool = True                 # False: --backup=CONTROL may make ~N~ names
    recursive: bool = False                 # cp -r, -R, -a, --recursive, --archive
    no_folder: bool = False                 # -T, --no-target-directory: the last name is it
    parents: bool = False                   # cp --parents: folder + the whole source path
    dashes: int | None = None               # how many names came before `--`
    options: list[str] = field(default_factory=list)   # option words and their values
    folder: str | None = None
    names: list[str] = field(default_factory=list)


# The long options of GNU ln and cp, and what the guard needs to know of each.
_LONG = {
    "ln": {"symbolic": "symbolic", "target-directory": "folder", "suffix": "suffix",
           "backup": "backup", "no-target-directory": "no_folder",
           **dict.fromkeys(("directory", "force", "interactive", "logical",
                            "no-dereference", "physical", "relative",
                            "verbose", "help", "version"), "")},
    "mv": {"target-directory": "folder", "suffix": "suffix", "backup": "backup",
           "no-target-directory": "no_folder",
           **dict.fromkeys(("context", "debug", "exchange", "force", "interactive",
                            "no-clobber", "no-copy",
                            "strip-trailing-slashes", "update", "verbose", "help", "version"),
                           "")},
    "install": {"target-directory": "folder", "suffix": "suffix", "backup": "backup",
                "group": "value", "no-target-directory": "no_folder",
                "mode": "value", "directory": "all", "owner": "value", "strip-program": "value",
                **dict.fromkeys(("compare", "context", "create-leading", "debug",
                                 "preserve-context",
                                 "preserve-timestamps", "strip", "verbose", "help", "version"),
                                "")},
    "cp": {"link": "hard", "symbolic-link": "symbolic", "target-directory": "folder",
           "suffix": "suffix", "backup": "backup", "archive": "recursive",
           "recursive": "recursive", "no-target-directory": "no_folder", "parents": "parents",
           **dict.fromkeys(("attributes-only", "copy-contents", "debug",
                            "dereference", "force", "interactive", "keep-directory-symlink",
                            "no-clobber", "no-dereference", "no-preserve",
                            "one-file-system", "preserve", "reflink",
                            "remove-destination", "sparse", "strip-trailing-slashes", "update",
                            "verbose", "context", "help", "version"), "")},
}


def _long_kinds(program: str, name: str) -> set[str]:
    """What a long option means. A start of a name counts as the name; a start that fits
    several names counts as all of them (the tool refuses it, but the guard stays safe)."""
    known = _LONG.get(program, {})
    if name in known:
        return {known[name]}
    return {kind for option, kind in known.items() if option.startswith(name) and name}


def _link(program: str, args: list[str]) -> _Link:
    found = _Link(hard=program == "link", writes_all=program == "mv")
    value_flags = "tSmog" if program == "install" else "tS"   # short options that take a value
    words = iter(args)
    for word in words:
        if word == "--":
            found.dashes = len(found.names)
            found.names += list(words)
            break
        if word.startswith("-") and len(word) > 1:
            found.options.append(word)
        if word.startswith("--"):
            name, given, value = word[2:].partition("=")
            kinds = _long_kinds(program, name)
            found.symbolic |= "symbolic" in kinds
            found.hard |= "hard" in kinds
            found.writes_all |= "all" in kinds
            found.recursive |= "recursive" in kinds
            found.no_folder |= "no_folder" in kinds
            found.parents |= "parents" in kinds
            if "backup" in kinds:               # the control is optional, and only joined
                found.backup = True
                found.sure_names &= not given or value.lower() in SIMPLE_BACKUPS
            if kinds & {"folder", "value", "suffix"}:
                if not given:
                    value = next(words, "")
                    found.options.append(value)
                if "folder" in kinds:
                    found.folder = value
                if "suffix" in kinds:
                    found.backup, found.suffix = True, value
        elif word.startswith("-") and len(word) > 1:
            for at, flag in enumerate(word[1:], 1):
                if flag == "s" and program in ("ln", "cp"):
                    found.symbolic = True
                elif flag == "d" and program == "install":
                    found.writes_all = True
                elif flag == "l" and program == "cp":
                    found.hard = True
                elif flag in "rRa" and program == "cp":
                    found.recursive = True
                elif flag == "T":
                    found.no_folder = True
                elif flag == "b":
                    found.backup = True
                elif flag in value_flags:
                    value = word[at + 1:]
                    if not value:
                        value = next(words, "")
                        found.options.append(value)
                    if flag == "t":
                        found.folder = value
                    if flag == "S":
                        found.backup, found.suffix = True, value
                    break
        else:
            found.names.append(word)
    if program == "ln" and not found.symbolic:
        found.hard = True                   # ln without -s makes a hard link
    return found


def _written(link: _Link) -> tuple[str, list[str], list[str]]:
    """(the folder, the sources, every name the call may write). The target is the last name, or
    folder + the name of each source when it is a folder; the guard does not tell which. A source
    named `.` or `..` (as `d/.`) lands on the folder itself, as GNU cp copies it (#196)."""
    if link.folder is not None:
        folder, sources = link.folder, link.names
    elif len(link.names) > 1:
        folder, sources = link.names[-1], link.names[:-1]
    else:
        folder, sources = ".", link.names
    landed = (_landing(folder, source, link.parents) for source in sources)
    return folder, sources, [folder, *landed]


def _landing(folder: str, source: str, parents: bool) -> str:
    if parents:                          # GNU drops the leading / of an absolute source
        return posixpath.join(folder, source.lstrip("/"))
    name = posixpath.basename(source.rstrip("/"))
    return folder if name in ("", ".", "..") else posixpath.join(folder, name)


# The shell fills these in after the guard has read the command (`x/*`, `x/{a,b}`, `x/@(a)`).
# Quoting does not clear them: the guard reads them as patterns either way (#196).
PATTERN = re.compile(r"[*?\[{()]")
PATTERN_SIGNS = "*, ?, [, {, ( or )"
# What _held means, for the messages.
HELD = "holds control files, or is the top of the project or a folder above it"


def _may_start_with_dash(word: str) -> bool:
    """A pattern word that the shell may fill in as a name starting with `-`, which cp, mv,
    install and ln then read as an option (`-t..` names a new target folder): the word starts with
    `*`, `?` or `[`, or with an extglob group (`@(`, `!(`, `+(`; the guard reads `(` as `*`)."""
    known = re.split(r"[*?\[]", word, maxsplit=1)[0]
    return PATTERN.search(word) is not None and known in ("", "@", "!", "+")


def _pattern_reason(root: Path, cwd: Path, link: _Link, args: list[str]) -> str | None:
    """A pattern lands on names the guard cannot see. A word with a brace is blocked, always: it
    may become the target or an option. So is a target with a pattern, a single name with a
    pattern (the shell may make the target from it), a pattern that may start with `-` before
    `--`, an option word or option value with a pattern, and a source with a pattern under
    --parents. Any other source with a pattern may not
    land in a folder that holds control files."""
    brace = next((arg for arg in args if "{" in arg), None)
    if brace is not None:
        return (f"{brace} has a brace {{...}}, which the shell may turn into the target or an "
                "option, so the guard cannot check it. Write each name out.")
    option = next(filter(PATTERN.search, link.options), None)
    if option is not None:
        return (f"{option} is an option or an option value with a pattern ({PATTERN_SIGNS}); the "
                "shell may turn it into other options or names. Write it out.")
    before = link.names if link.dashes is None else link.names[:link.dashes]
    early = next(filter(_may_start_with_dash, before), None)
    if early is not None:
        return (f"{early} is a pattern that may fill in a name starting with -, which is read as "
                f"an option. Write ./{early} or put -- before it.")
    folder, sources, _ = _written(link)
    if PATTERN.search(folder):
        return (f"the target {folder} has a pattern ({PATTERN_SIGNS}) that the shell fills in "
                "later, so the guard cannot check it. Name the folder or the file itself.")
    if link.folder is None and len(link.names) == 1 and PATTERN.search(link.names[0]):
        return (f"{link.names[0]} is the only name and has a pattern ({PATTERN_SIGNS}), so the "
                "shell may make the target from it. Name the target itself.")
    for source in filter(PATTERN.search, sources):
        if link.parents:
            return (f"{source} has a pattern ({PATTERN_SIGNS}); with --parents the copy lands on "
                    "the whole path, which the guard cannot check. Name the files themselves.")
        if _held(root, cwd, folder):
            return (f"{source} has a pattern ({PATTERN_SIGNS}), so the guard cannot see the names "
                    f"it lands on in {folder}, and that folder {HELD}. Name the files "
                    "themselves.")
    return None


def _parens_as_patterns(command: str) -> str:
    """The command with each `(` and `)` that bash reads as part of a word turned into `*`: an
    extglob group (`x/@(a|b)`, nested or with quoted parts) and any quoted or escaped one.
    shlex would cut the word at `(`. A `(` at the start of a word (a subshell) stays."""
    out: list[str] = []
    depth, quote, escaped = 0, "", False
    for at, char in enumerate(command):
        if escaped or (quote and char != quote):
            escaped = not escaped and char == "\\" and quote == '"'
            out.append("*" if char in "()" else char)
            continue
        if char == "\\" and not quote:
            escaped = True
        elif char in "'\"":
            quote = "" if quote == char else char
        elif char == "(":
            before = command[at - 1] if at else " "
            if depth or not (before.isspace() or before in ";&|<>()$`"):
                depth += 1
                char = "*"
        elif char == ")" and depth:
            depth -= 1
            char = "*"
        elif char == "|" and depth:             # `@(a|b)`: one word, not a pipe
            char = "*"
        out.append(char)
    return "".join(out)


def _held(root: Path, cwd: Path, path: str) -> bool:
    """The folder is a control folder, holds a control file, or is the top of the project. A folder
    above the project counts too: a tree or a pattern copied there may land in the project
    (`cp -r d/. ..` from the top). Another folder outside the project does not. A path whose
    `..` the guard cannot read counts too (#200), and so does one that starts in a folder the
    guard cannot know and may reach a control file (#204)."""
    if _up_after_name(path) or _unknown_reaches(root, path):
        return True
    place = places(cwd, path)[1]
    if place in root.parents:
        return True
    inside = _inside(root, place)
    if inside is None:
        return False
    top = "" if inside == "." else inside
    return bool(
        _control_reason(inside) or any(posixpath.dirname(known) == top
                                       for known in (*CONTROL_FILES, BUILD_MARKER_NAME)))


def _tree_reason(root: Path, cwd: Path, link: _Link) -> str | None:
    """A recursive copy writes names inside the source that the command does not show, and their
    backups too. So the top of each copied tree may not be a folder that holds control files.
    The last name itself is that top only when it is not a folder already (or with -T)."""
    folder, sources, kept = _written(link)
    is_folder = link.folder is not None or (not link.no_folder
                                            and places(cwd, folder)[1].is_dir())
    tops = kept[1:] if is_folder else kept
    for top in dict.fromkeys(tops):
        if _held(root, cwd, top):
            return (f"this copies a whole tree into {top}, whose names the guard cannot see, "
                    f"and that folder {HELD}.")
    return None


def _link_targets(cwd: Path, link: _Link) -> list[tuple[Path, str]]:
    """What a symbolic link points at, each read from the folder of the call and from the
    folder the link is made in (a relative target is read from there)."""
    folder, sources, _ = _written(link)
    made_in = places(cwd, folder)[1]
    made_in = made_in if link.folder is not None or made_in.is_dir() else made_in.parent
    return [(base, source) for source in sources for base in (cwd, made_in)]


# Every name in a control path (`.factory`, `log`, `config.env`, `docs`, `codeowners`, ...).
CONTROL_NAMES = {name for known in CONTROL_DIRS + CONTROL_FILES + CONTROL_PREFIXES
                 for name in known.split("/")}


def _moved_link_reaches(root: Path, text: str) -> bool:
    """`mv` and `cp -d` keep a symbolic link's text, so a relative link points somewhere new
    after a move (`../.githooks` from `a/b/L` moved to `c/L`). Judged on the text alone: it may
    have no `..` part at all, and it may not end in `.`, a control name, the name of the project
    or of a folder above it, or in a control path (`factory/x` moved to the top)."""
    names = text.split("/")
    if ".." in names:
        return True
    last = text.rstrip("/").split("/")[-1].lower()
    above = {folder.name.lower() for folder in (root, *root.parents)}
    if last in ("", ".") or last in CONTROL_NAMES or last in above:
        return True
    parts = [part for part in names if part not in ("", ".")]
    return any(_control_reason("/".join(parts[at:])) for at in range(len(parts)))


def _link_folder_reason(root: Path, cwd: Path, link: _Link) -> str | None:
    """A link to a folder that holds control files is a way to write them: after `ln -s . L`,
    `cp x/Makefile L/` writes ./Makefile, and the guard cannot see that L leads there (#200).
    So the link target (what the link points at) may not be such a folder, and it must be
    known for sure: no variable, no `~+` or `~-`, no pattern, nothing under /proc or /dev
    (`/proc/self/cwd` is the folder of whichever process writes through the link)."""
    sources = _written(link)[1]
    pairs = _link_targets(cwd, link) if link.symbolic else [(cwd, source) for source in sources]
    for source in sources if link.symbolic else []:
        if _moved_link_reaches(root, source):
            return (f"the link target {source} has .., or ends in . or the name of a control "
                    "file, a folder that holds them, the project or a folder above it; once the "
                    "link is moved or copied it may point there.")
    for base, source in pairs:
        system = {Path(posixpath.normpath(base / source)), places(base, source)[1]}
        if ("$" in source or UNKNOWN_FOLDER.search(source) or PATTERN.search(source)
                or any(place.parts[1:2] in (("proc",), ("dev",)) for place in system)):
            return (f"the link target {source} has a variable, ~+, ~- or a pattern, or is under "
                    "/proc or /dev, so the guard cannot tell what the link points at. Name it "
                    "in full.")
        if _held(root, base, source):
            return (f"this makes a link to {source}, and that folder {HELD}. Writes through the "
                    "link would reach them.")
    return None


# --backup=CONTROL values that keep the simple name (target + suffix). Others may make ~N~.
SIMPLE_BACKUPS = {"simple", "never", "none", "off"}
BACKUP_SETTINGS = re.compile(r"SIMPLE_BACKUP_SUFFIX|VERSION_CONTROL")


def _backup_reason(root: Path, cwd: Path, link: _Link, env_backup: bool,
                   allow_control: bool) -> str | None:
    """A backup keeps an old target under target + suffix, so that is a written name too.
    -S, --suffix, -b and --backup turn it on. When the name is not known for sure (the suffix or
    the kind of backup comes from the environment, or --backup=numbered and the like), the
    target may not be in a folder that holds control files."""
    if not link.backup:
        return None
    kept = _written(link)[2]
    suffix = "~" if link.suffix is None else link.suffix
    if link.sure_names and not env_backup or link.suffix is not None:
        reason = _first(check_write(root, cwd, name + suffix, allow_control) for name in kept)
        if reason:
            return reason + " (a backup name)"
    if link.sure_names and not env_backup:
        return None
    for name in kept:
        if _held(root, cwd, posixpath.dirname(name) or ".") and not allow_control:
            return (f"{name} may get a backup name that the guard cannot work out, "
                    f"and its folder {HELD}.")
    return None


def _first(reasons) -> str | None:
    return next((reason for reason in reasons if reason), None)


def _pattern_target(target: str) -> str | None:
    """A redirect, tee or dd target with a pattern may be any file it matches (fix round 2)."""
    if WRITE_PATTERN.search(target):
        return (f"{target} has *, ?, [ or {{, so the shell may write to any file it matches. "
                "Write the name in full.")
    return None


def _new_target_reason(root: Path, path: str, allow_control: bool,
                       unreadable: bool = True) -> str | None:
    """On any line, after quote and backslash removal: a write target with $, a backtick, a
    pattern or a brace (#221, #217 item 6), and one with a part named .git or ending in .git,
    wherever it is (#217 item 4; off with FACTORY_GUARD_CONTROL=allow, as the control rule).
    `unreadable=False` skips the first rule, for a name cp, mv, ln or install makes from a
    source in the target folder: #196 reads a source pattern there. An absolute path inside the
    project is read from the project root, as the write tool reads it (#229 item 5), so a project
    folder may end in .git."""
    if unreadable and UNREADABLE_TARGET.search(path):
        return f"{path} {UNREADABLE_TARGET_REASON}"
    parts = [*path.split("/"), *posixpath.normpath(path).split("/")]
    top = str(root).rstrip("/") + "/"
    inside = _inside(root, Path(posixpath.normpath(path))) if path.startswith(top) else None
    if inside is not None:
        parts = [*path[len(top):].split("/"), *inside.split("/")]
    if not allow_control and any(part.lower().endswith(".git") for part in parts):
        return f"{path} {GIT_PATH_REASON}"
    return None


def _script_words(program: str, args: list[str]) -> set[int]:
    """The places in `args` of each sed or perl script word, which is not a file: the word after
    `-e`, `--expression` (sed) or `-E` (perl), or after a cluster of flags that ends in that
    letter (`-ne`, `-pe`, `-le`); with no script option at all, the first word that is not an
    option. A word the guard is not sure of counts as a file, which only blocks more."""
    flags = r"-[nrsuz]*e" if program == "sed" else r"-[nplaswWtTuUcSXv]*[eE]"
    found = {at + 1 for at, arg in enumerate(args[:-1])
             if arg == "--expression" or re.fullmatch(flags, arg)}
    letters = "ef" if program == "sed" else "eE"
    given = any(arg.startswith(("--e", "--f")) or (
        arg.startswith("-") and not arg.startswith("--") and set(arg) & set(letters))
        for arg in args)
    if not given:
        found |= {next((at for at, arg in enumerate(args) if not arg.startswith("-")), -1)}
    return found


def _wrapper_commands(name: str, lead: list[str],
                      words: list[str]) -> list[tuple[list[str], list[str]]]:
    """For each `name` wrapper among the prefix words (xargs, flock) whose options the guard
    reads: (the command it runs, its words before that command: the flock lock file is the
    last)."""
    found = []
    for at, word in enumerate(lead):
        if _base(word) != name:
            continue
        given = [*lead, *words][at + 1:]
        command = _wrapped(name, given)
        if command is not None:
            found.append((command, given[:len(given) - len(command)]))
    return found


def _stream_word(cwd: Path, word: str) -> bool:
    """A script word that is the input or a stream: under /dev/ or /proc/, a <(...) or >(...), or
    with $ or a backtick (#225 fix round 1)."""
    full = posixpath.normpath(posixpath.join(str(cwd), word))
    return (re.search(r"[$`]", word) is not None or word.startswith(("<(", ">("))
            or SYSTEM_WRITE.search(full) is not None)


def _runner_base(word: str, tool: bool = False) -> str:
    """The runner name a program word is read as, after its path and a version or pattern
    suffix (`python3.12`, `perl5.3?.?`), or "" (#231 item 2). `tool`: a word after a run-through
    tool, where only a real program ending counts (fix round 2)."""
    name = _base(word)
    found = (TOOL_RUNNER_NAME if tool else RUNNER_NAME).fullmatch(name)
    # Review of #236: a name with an ending that is not a script's (`irb.ruby3.2`).
    if not found and not tool and "." in name and not name.endswith(SCRIPT_ENDINGS):
        found = RUNNER_NAME.fullmatch(name.split(".")[0])
    # Fix round 4: `r` and `rscript` are names only a folded run reads (`R`, as macOS runs it).
    return found[1] if found and (_FOLD[0] or found[1] not in FOLDED_ONLY) else ""


def _wrapper_name(word: str, tool: bool = False) -> str:
    """A program word's name read for the wrapper and editor lists: up to the first `.`
    (fix round 1), or after a run-through tool without a real program ending only (fix round
    2: `vim.basic` is vim, `view.test.ts` stays itself)."""
    # #236 item 12 and its review: also without an arch ending and a version (`tclsh8.6`,
    # `tclsh8.6-x86_64-linux-gnu`, `gdb-multiarch` are tclsh and gdb), after a tool too.
    name = ARCH_ENDING.sub("", _base(word))
    return (PROGRAM_ENDING.sub("", name, count=1) if tool
            else re.sub(r"[-_]?[0-9]+$", "", name.split(".")[0]))


def _runner_reason(cwd: Path, program: str, args: list[str]) -> str | None:
    """For a language runner `program` (its base name): a word with data: (#231 item 1); an
    option outside its allow list before the script word or module, a `-` or stream script word,
    no script word (only the version and help options, and node --test, alone stay allowed)
    (#225 item 2, fix round 1); python -m with an unread module word (fix round 2) or one
    outside its allow list (#231 item 6). The words after the script word are the script's
    own."""
    if any("data:" in arg for arg in args):
        return DATA_URL_REASON
    python = program.startswith("python")
    allowed = (PYTHON_OPTIONS if python else NODE_OPTIONS if program in ("node", "nodejs")
               else OTHER_RUNNER_OPTIONS)
    if program == "deno" and "eval" in args:
        return INLINE_CODE_REASON
    if set(args[:1]) & RUNNER_CODE_WORDS.get(program, set()):       # #236 item 8: `deno repl`
        return INLINE_CODE_REASON
    options = []
    for at, arg in enumerate(args):
        if arg == "-" or (arg.startswith("-") and arg not in allowed):
            return INLINE_CODE_REASON
        if python and arg == "-m":
            module, rest = (args[at + 1:] or [""])[0], args[at + 2:]
            if not module or UNREAD_MODULE.search(module):
                return INLINE_CODE_REASON
            reads = module == "pip" and rest[:1] and rest[0] in PIP_READS
            own = PROJECT_MODULE.fullmatch(module) is not None          # #236 item 2
            return None if module in PYTHON_MODULES or reads or own else PYTHON_MODULE_REASON
        if not arg.startswith("-"):
            return INLINE_CODE_REASON if _stream_word(cwd, arg) else None
        options.append(arg)
    alone = ALONE_OPTIONS | ({"--test"} if program in ("node", "nodejs") else set())
    return INLINE_CODE_REASON if not options or not set(options) <= alone else None


def _tar_rsync_blocked(program: str, args: list[str]) -> bool:
    """tar with an option that runs a program: a start of a TAR_RUNS_LONG option, or -I or -F
    in a short group (also the old-style first word without a dash); rsync with -e in a short
    group or any long option that starts with --rs (--rsh, --rsync-path) (#231 item 3)."""
    for at, arg in enumerate(args):
        dashed = arg.startswith("-") and not arg.startswith("--")
        if program == "rsync":
            if arg.startswith("--rs") or (dashed and "e" in arg):
                return True
            continue
        short = dashed or (at == 0 and not arg.startswith("-"))
        name = arg.partition("=")[0]
        if arg.startswith("--") and any(_short_form(name, full, least)
                                        for full, least in TAR_RUNS_LONG):
            return True
        if short and set(arg) & set("IF"):
            return True
    return False


def _awk_program(args: list[str]) -> tuple[bool, int | None]:
    """(an option that takes the program from a file or a library, the place of the program text
    word or None) for awk, gawk, mawk and nawk (#225 fix round 1)."""
    at = 0
    while at < len(args):
        arg = args[at]
        if arg == "--":
            at += 1
            break
        if not arg.startswith("-") or arg == "-":
            break
        name, equals, _ = arg.partition("=")
        if arg.startswith("--"):
            if any(_short_form(name, full, 3) for full in AWK_BLOCKED_LONG):
                return True, None
            takes = not equals and any(_short_form(name, full, 3)
                                       for full in ("--field-separator", "--assign"))
            at += 2 if takes else 1
            continue
        # #236 item 9: each letter of a short group, up to one that takes a value.
        group = arg[1:]
        first = next((i for i, letter in enumerate(group)
                      if letter in AWK_BLOCKED_LETTERS + AWK_VALUE_LETTERS), None)
        if first is not None and group[first] in AWK_BLOCKED_LETTERS:
            return True, None
        takes = first is not None and first == len(group) - 1
        at += 2 if takes else 1
    return False, at if at < len(args) else None


def _awk_blocked(args: list[str]) -> bool:
    """awk with a program from a file or a library, no program text, or a text with system,
    getline, | or > (#225 fix round 1)."""
    option, at = _awk_program(args)
    return (option or at is None or AWK_CODE.search(args[at]) is not None or OUTPUT in args[at]
            or "@" in _awk_code_part(args[at]))


def _awk_code_part(text: str) -> str:
    """Review of #236: an awk program text without its "..." strings and /.../ regexes, where an
    `@` is only text. A `/` opens a regex only where a value may stand (at the start, after an
    operator sign, `(`, `,`, `{`, `;`, `!` or `~`), as awk reads it, so a division does not hide
    code (`1/2; @f(); 3/4`). A string or regex that does not end keeps the rest."""
    kept, at, last = [], 0, ""
    while at < len(text):
        sign = text[at]
        regex = sign == "/" and (last == "" or last in "(,{;!~&|=<>?:+-*%^\n")
        if sign == '"' or regex:
            end = _awk_end(text, at + 1, sign)
            if end is None:
                return "".join(kept) + text[at:]
            at, last = end, "x"
            continue
        kept.append(sign)
        if not sign.isspace():
            last = sign
        at += 1
    return "".join(kept)


def _awk_end(text: str, at: int, closer: str) -> int | None:
    """The place after the `closer` of an awk string or regex from `at` (a `\\` escapes the next
    sign; in a regex a `[...]` group may hold the closer), or None."""
    while at < len(text):
        sign = text[at]
        if sign == "\\":
            at += 2
            continue
        if sign == "\n":
            return None
        if sign == closer:
            return at + 1
        if closer == "/" and sign == "[":
            start = at + 1 + (text[at + 1:at + 2] == "^")
            end = text.find("]", start + (text[start:start + 1] == "]"))
            if end < 0:
                return None
            at = end + 1
            continue
        at += 1
    return None



def _awk_unread(words: list[str]) -> bool:
    """In the raw cut, an awk program text that is not one plain word: wholly in single quotes,
    or with no $, backtick, quote or backslash (#225 fix round 1)."""
    bare = _split_prefixes(_redirects(words)[1])[1]
    if not bare or _base(bare[0]) not in AWKS:
        return False
    at = _awk_program(bare[1:])[1]
    if at is None:
        return True
    text = bare[1 + at]
    return not (re.fullmatch(r"'[^']*'", text) or not UNREAD_COMMAND_SIGNS.search(text))


def _brace_group(word: str) -> bool:
    """A raw word (quotes kept) with a `{...}` group outside quotes that holds `,` or `..`
    outside quotes, at any depth (#231 fix round 4). A `\\` outside single quotes escapes."""
    depth, quote, escaped, last = 0, "", False, ""
    for char in word:
        if escaped:
            escaped, last = False, ""
            continue
        if char == "\\" and quote != "'":
            escaped = True
            continue
        if quote:
            quote, last = ("" if char == quote else quote), ""
            continue
        if char in "'\"":
            quote, last = char, ""
            continue
        if char == "{":
            depth += 1
        elif char == "}" and depth:
            depth -= 1
        elif depth and (char == "," or (char == "." and last == ".")):
            return True
        last = char
    return False


def _tool_brace_blocked(words: list[str]) -> bool:
    """In the raw cut: a run-through tool in the program place (after the prefixes), and after
    it a word with a brace group outside quotes that holds `,` or `..` (#231 fix round 4)."""
    lead, bare, _ = _split_prefixes(_redirects(words)[1])
    chain = [*lead, *bare]
    for at, word in enumerate(chain[:len(lead) + 1]):
        if _base(re.sub(r"[\"'\\]", "", word)) in TOOL_RUNS:
            return any(_brace_group(after) for after in chain[at + 1:])
    return False


def _make_blocked(cwd: Path, args: list[str]) -> bool:
    """make with --eval, -E, or a -f, --file or --makefile value that is the input or a stream
    (#225 fix round 1). A short group with E counts too."""
    for at, arg in enumerate(args):
        after = args[at + 1] if at + 1 < len(args) else ""
        name, equals, value = arg.partition("=")
        if arg.startswith("--"):
            if _short_form(name, "--eval", 3):
                return True
            if any(_short_form(name, full, 3) for full in ("--file", "--makefile")):
                value = value if equals else after
                if value == "-" or not value or _stream_word(cwd, value):
                    return True
            continue
        if not arg.startswith("-") or arg == "-":
            continue
        if "E" in arg[1:]:
            return True
        if "f" in arg[1:]:
            value = arg[arg.index("f", 1) + 1:] or after
            if value == "-" or not value or _stream_word(cwd, value):
                return True
    return False


def _tool_commands(args: list[str]) -> list[list[str]]:
    """Every suffix of the words after a run-through tool, each read as its own command (#225 fix
    rounds 1 to 3): the tool's sub words and options are not read, as an option value may stand
    first. A suffix whose command word is another tool is left out, as its own suffixes are here
    already."""
    return [args[at:] for at in range(len(args)) if _base(
        _tool_program((_strip_prefixes(args[at:]) or [""])[0])) not in TOOL_RUNS]


# Fix round 4 (R3-C2): the words before the program a runner starts. An option not listed as
# a flag may take the next word as its value, so that word and the one after it may be it.
RUNNER_SUBS = {"run", "exec", "x", "dlx", "tool"}
RUNNER_FLAGS = {"-y", "--yes", "--no", "-q", "--quiet", "-s", "--silent", "--no-install",
                "--offline", "--frozen", "--locked", "--no-sync", "--isolated", "--no-project",
                "--all-extras", "--dev", "--no-dev", "-v", "--verbose", "-A", "--allow-all"}


def _pattern_program(args: list[str]) -> tuple[bool, int | None]:
    """(a word with *, ? or [ stands where the program a runner (npx, npm exec, uv run, node and
    their kind) starts may stand, the place of that program or None) (#334 fix round 4). Fix
    round 5: a sub word in any case (`UV RUN`) counts as one, which only reads further."""
    value, ended = False, False
    for at, word in enumerate(args):
        if word == "--" and not ended:
            value, ended = False, True
        elif word.startswith("-") and not ended:
            value = word not in RUNNER_FLAGS and "=" not in word
        elif re.search(r"[*?\[]", word):
            return True, at
        elif _base(word) in TOOL_RUNS | CLAUDE_RUNNERS and not value:
            found, place = _pattern_program(args[at + 1:])      # `corepack pnpm dlx cl*`
            return found, None if place is None else at + 1 + place
        elif not (value or (word.casefold() in RUNNER_SUBS and not ended)):
            return False, at
        else:
            value = False
    return False, None


def _file_tool(word: str) -> bool:
    """#334 fix round 5: a program the guard knows that takes its pattern words as files, by its
    exact name in the exact run: not a runner, a wrapper, a shell or a prefix."""
    program = _base(word)
    if program in FILE_TOOLS or _is_gh(program):
        return True
    return _runs_rest_exempt(program, _runner_base(program)) and program not in (
        TOOL_RUNS | CLAUDE_RUNNERS | SHELLS | set(WRAPPERS) | TEXT_RUNNERS | BLOCKED_WRAPPERS
        | NO_OPTION_RUNNERS | PREFIXES | {".", "source"})


def _program_pattern(word: str) -> bool:
    """A word with *, ? or [ that may name a program (#334 fix round 5): with a `/`
    (`~/.local/bin/cla*`; not an address with `://`), or one that may match claude
    (`cl*de`). After a program that is no file tool it may be the program that runs."""
    if re.search(r"[*?\[]", word) is None or "://" in word:
        return False
    name = posixpath.basename(word).casefold()
    return "/" in word or any(fnmatch.fnmatchcase(each, name) for each in CLAUDE_PROGRAMS)


# Test runners and checkers that take pattern words as files (fix round 5), besides the
# programs the guard reads by name.
FILE_TOOLS = {"vitest", "jest", "mocha", "ava", "tap", "karma", "playwright", "cypress", "tsc",
              "mypy", "pyright", "pylint", "flake8", "bandit", "pydocstyle", "codespell",
              "markdownlint", "markdownlint-cli2", "shellcheck", "shfmt", "hadolint", "yamllint",
              "actionlint", "twine", "vite", "webpack", "rollup", "esbuild", "pre-commit",
              "just"}


def _tool_word_blocked(word: str) -> bool:
    """After a run-through tool: a word with $ or a backtick, or a word with a pattern whose
    basename may match a runner, shell, wrapper, blocked or tool name (#225 fix round 3)."""
    if re.search(r"[$`]", word):
        return True
    # Round 3: a plain name is read in any case; a pattern keeps its case (bash matches it so).
    name = posixpath.basename(word) if re.search(r"[*?\[]", word) else _base(word)
    # #231 item 2: also without a version or pattern suffix (`pyth?n3.10` is read as `pyth?n`).
    stem = re.sub(TOOL_RUNNER_SUFFIX + "$", "", name, count=1)
    if WRITE_PATTERN.search(word) is None:
        return False
    # #236 item 4: a package with extras is read by each name the shell may make of it.
    extras = EXTRAS_WORD.fullmatch(word)
    if extras:
        name, group, version = extras[1], extras[2], extras[3] or ""
        # Review A1: uvx reads `python[x]==3.12` as the package python, whose command is the
        # bare name, so the name and each made name are read without the version too.
        made = {name + sign + end for sign in group for end in (version, "")}
        names = {word, name, *made}
        # #275: a name the shell may make may also be a tool that writes in place.
        return any(map(_risky_after_tool, names)) or bool(made & FORMATTERS)
    # #231 fix round 3: a pattern word (*, ? or [) whose fixed start, after its path, begins
    # with a runner or blocked wrapper name (`perl5.38-*`, `node-*`, `vi[m]`), or that holds
    # linux-gn (`pe*-linux-gnu`). An empty fixed start (`src/**`) is left to the rule below.
    if re.search(r"[*?\[]", word):
        start = re.split(r"[*?\[]", word, maxsplit=1)[0].rpartition("/")[2]
        if "linux-gn" in word or (start and start.startswith(tuple(
                (LANGUAGE_BASES | NO_OPTION_RUNNERS | BLOCKED_WRAPPERS) - FOLDED_ONLY))):
            return True
    return any(fnmatch.fnmatchcase(known, each) for each in {name, stem} if each
               for known in [*RISKY_NAMES, *NEW_READ_PROGRAMS]           # #275
               if known not in FOLDED_ONLY or not re.search(r"[*?\[]", word))


def _risky_after_tool(name: str) -> bool:
    """#236 item 4: a word after a tool that reads as a runner, wrapper, shell, tool or a
    program the guard reads by name, also without a version ending (`bash5.` as bash)."""
    stem = re.sub(TOOL_RUNNER_SUFFIX + "$", "", name, count=1)
    # A wrapper whose own name ends in digits, then an ending (`i3863.12`, `linux643`).
    ended = any(name.startswith(wrapper) and PROGRAM_ENDING.fullmatch(name[len(wrapper):])
                for wrapper in BLOCKED_WRAPPERS)
    return bool(_runner_base(name, tool=True) or "linux-gn" in name or LOADER.search(name)
                or name.startswith("git-") or _wrapper_name(name, tool=True) in BLOCKED_WRAPPERS
                or ended or {name, stem} & (set(RISKY_NAMES) | TEXT_RUNNERS | READ_PROGRAMS))


def _tool_program(word: str) -> str:
    """#275 item 1: the program a word after a tool names, without an extras group or a version
    (`node@20`, `python==3.12`, `black[jupyter]`). A scoped package keeps its first `@`."""
    extras = EXTRAS_WORD.fullmatch(word)
    word = extras[1] if extras else word
    if word.startswith("-"):
        return word
    head, slash, name = word.rpartition("/")
    return head + slash + PROGRAM_VERSION.sub("", name)


def _option_named(word: str, names: tuple[str, ...], short: tuple[str, ...] = ()) -> bool:
    """A word that is one of the long options `names`, or the start of one (npm and git take
    it), with or without `=`, or one of the `short` options (#275)."""
    name = word.partition("=")[0]
    return name in short or (name.startswith("--") and any(
        _short_form(name, full, 5) for full in names))


def _moves_folder(words: list[str]) -> bool:
    """A tool option that runs the command in another folder (`--dir`, `-C x`, `-Cx`), #275."""
    return any(_option_named(word, TOOL_FOLDER_LONG, TOOL_FOLDER_SHORT)
               or (word.startswith("-C") and not word.startswith("--")) for word in words)


def _formatter_writes(program: str, args: list[str]) -> bool:
    """Whether a run of a tool that formats or fixes files writes them (#275 item 2)."""
    names = {arg.partition("=")[0] for arg in args}
    if names & {"-h", "--help", "--version", "-V"}:
        return False
    if program in FORMATTER_READS:
        return not names & FORMATTER_READS[program]
    sub = next((arg for arg in args if not arg.startswith("-")), "")
    if program == "ruff":
        if names & {"--check", "--diff"}:
            return False
        # A config file may turn fix on, for every file it is given for.
        return sub == "format" or "--config" in names or any(
            "fix" in arg for arg in args
            if arg not in ("--no-fix", "--show-fixes", "--no-show-fixes"))
    if program == "dprint":
        return sub == "fmt"
    return any(_tool_write_option(arg) or arg.startswith("--apply") or arg == "--unsafe"
               or re.fullmatch(r"-[A-Za-z]*[wi][A-Za-z]*", arg) for arg in args
               if not (program == "eslint" and arg == "--fix-dry-run"))


def _tool_shell_reason(program: str, args: list[str]) -> str | None:
    """#275 item 3: an option that picks the shell a tool runs its scripts with, a setting of
    one (`npm config set script-shell x`), or a shell text given to npx, npm exec, pnpm exec
    or pnpm dlx (`-c`, `--call`, `--shell-mode`), read up to the first word that is not an
    option, a value of -p, --package or a folder option, or exec, x or dlx."""
    if any(_option_named(arg, TOOL_SHELL_OPTIONS) for arg in args):
        return TOOL_SHELL_REASON
    shells = [at for at, arg in enumerate(args) if _option_named(arg, ("--shell",))]
    if shells and program in CALL_TOOLS:
        # The command word, with each option taken to have a value (`--workspace foo explore`).
        at, sub = 0, None
        while at < len(args):
            if not args[at].startswith("-"):
                sub = at
                break
            at += 1 if "=" in args[at] or args[at] == "--" else 2
        if program in ("npx", "pnpx", "bunx") or sub is None or args[sub] not in NPM_LISTS or (
                min(shells) < sub):
            return TOOL_SHELL_REASON
    first = next((arg for arg in args if not arg.startswith("-")), "")
    if shells and program not in CALL_TOOLS and first in SHELL_RUNS:
        return TOOL_SHELL_REASON
    if program in CALL_TOOLS and "set" in args and any(
            "shell" in arg.lower() for arg in args if not arg.startswith("-")):
        return TOOL_SHELL_REASON
    rest = list(args) if program in CALL_TOOLS else []
    while rest:
        word = rest.pop(0)
        if word == "-c" or _option_named(word, ("--call", "--shell-mode")):
            return TOOL_SHELL_REASON
        if word in ("-p", "--package") or word in TOOL_FOLDER_SHORT or (
                word.startswith("--") and "=" not in word
                and _option_named(word, TOOL_FOLDER_LONG)):
            rest = rest[1:]
        elif not word.startswith("-") and word not in ("exec", "x", "dlx"):
            return None
    return None


def _fixed_part(path: str) -> str:
    """The folder a pattern word starts in: its parts before the first one with a pattern sign
    or a brace."""
    fixed = []
    for part in path.split("/"):
        if WRITE_PATTERN.search(part) or "}" in part:
            break
        fixed.append(part)
    return "/".join(fixed) or ("/" if path.startswith("/") else ".")


def _held_word(root: Path, cwd: Path, word: str, formatter: bool = False) -> bool:
    """A path word of a tool that writes many files: a word with $, a backtick or an output, a
    control file, the top of the project, a folder that holds control files, or a pattern that
    starts in one (#275 item 2). `formatter`: a folder that holds only control files no
    formatter reads (`docs/` with `docs/CODEOWNERS`) is not held (review item 10)."""
    if re.search(r"[$`]", word) or OUTPUT in word:
        return True
    if (WRITE_PATTERN.search(word) or "}" in word) and _pattern_reaches_control(root, cwd, word):
        return True
    folder = _fixed_part(word) if WRITE_PATTERN.search(word) or "}" in word else word
    if not (_held(root, cwd, folder) or check_write(root, cwd, folder, False) is not None):
        return False
    if not formatter or _up_after_name(folder) or _unknown_reaches(root, folder):
        return True
    inside = _inside(root, places(cwd, folder)[1])
    if inside in (None, ".") or _control_path(inside):
        return True
    held = [name for name in CONTROL_FILES + CONTROL_PREFIXES + (BUILD_MARKER_NAME,)
            if name.startswith(inside.lower() + "/")]
    return not held or any(name in CONTROL_PREFIXES or name.endswith(FORMATTED_ENDINGS)
                           for name in held)


def _pattern_reaches_control(root: Path, cwd: Path, word: str) -> bool:
    """Review 2, items 3 and 5: a pattern word that may match a control file or folder. Its fixed
    folder is read from the project top, and the pattern matched against each control name as
    git does, where `*` crosses `/` (`docs/CODE*`, `d*`, `*/CODEOWNERS`, `*.md`); a fixed start
    that may begin a control folder blocks too (`.factory/l*`, `fac*`). A pattern that starts
    with a sign matches files inside control folders too (`*.py`); that is left open."""
    found = WRITE_PATTERN.search(word) or re.search(r"}", word)
    if not found:
        return False
    head = word[:found.start()].rpartition("/")[0]
    base = head or ("/" if word.startswith("/") else ".")
    if _up_after_name(word) or _unknown_reaches(root, base):
        return True
    inside = _inside(root, places(cwd, base)[1])
    if inside is None:
        return _held(root, cwd, base)                  # a folder above the project
    tail = word[len(head):].lstrip("/") if head else word
    pattern = ((inside + "/" if inside != "." else "") + tail).lower()
    sign = WRITE_PATTERN.search(pattern)
    start = pattern[:sign.start()] if sign else pattern
    names = (*CONTROL_FILES, *CONTROL_PREFIXES, *CONTROL_DIRS, BUILD_MARKER_NAME)
    # A first part with a sign that may be a control name at the top (`*/*.py`, `**/guard.py`).
    first = pattern.split("/")[0]
    if "/" in pattern and WRITE_PATTERN.search(first) and any(
            fnmatch.fnmatchcase(name, first) for name in TOP_CONTROL_NAMES):
        return True
    return any(fnmatch.fnmatchcase(name, pattern) for name in names) or bool(start) and any(
        name.startswith(start) or start.startswith(name + "/")
        for name in (*CONTROL_DIRS, *CONTROL_PREFIXES)) or BUILD_MARKER.match(pattern) is not None


def _control_path(inside: str) -> bool:
    """A path from the top of the project that is a control file, or inside a control folder or
    .factory/log/, itself (not a folder that only holds one)."""
    inside = inside.lower()
    return (inside in CONTROL_FILES or inside.split("/")[0] in CONTROL_DIRS
            or BUILD_MARKER.fullmatch(inside) is not None
            or any(inside == prefix or inside.startswith(prefix + "/")
                   for prefix in CONTROL_PREFIXES))


def _formatter_reason(root: Path, cwd: Path, program: str, args: list[str],
                      lost: bool) -> str | None:
    """A tool that formats or fixes files in place (#275 item 2): each path it names, and the
    folder it runs in when it names none surely (a word after an option that may take a value
    may be that value), may not be held (_held_word). A folder the guard cannot follow blocks."""
    if not _formatter_writes(program, args):
        return None
    if lost:
        return TREE_WRITE_REASON
    rest = list(args)
    sub = next((at for at, arg in enumerate(rest) if not arg.startswith("-")), None)
    if sub is not None and rest[sub] in FORMATTER_SUBS.get(program, set()):
        del rest[sub]
    sure = after_option = False
    for arg in rest:
        if arg.startswith("-") and arg != "-":
            after_option = "=" not in arg and arg not in FORMATTER_FLAGS
            continue
        if arg != "-" and _held_word(root, cwd, arg, formatter=True):
            return TREE_WRITE_REASON
        sure, after_option = sure or not after_option, False
    if program in TREE_DEFAULT and not sure and _held(root, cwd, "."):
        return TREE_WRITE_REASON
    return None


def _git_tree_reason(root: Path, cwd: Path, sub: str, options: list[str], lost: bool,
                     allow_control: bool) -> str | None:
    """#275 item 2: git apply and git am (a patch, unless only read); git checkout, git restore
    and git reset with a path, git checkout-index and git read-tree -u, which write files from a
    commit or the index into the tree or the index. Review 2, item 4: commands that write
    objects, the index or a ref by hand."""
    if sub == "apply":
        names = _git_words(sub, options)[0]
        if names & {"--check", "--stat", "--numstat", "--summary"} and "--apply" not in names:
            return None
        return PATCH_REASON
    if sub == "am":
        if {option.partition("=")[0] for option in options} == {"--show-current-patch"}:
            return None                               # review item 12: reads
        return PATCH_REASON
    if allow_control:
        return None
    shorts = "".join(option[1:] for option in options
                     if option.startswith("-") and not option.startswith("--"))
    if sub == "checkout-index" or (sub == "read-tree" and "u" in shorts):
        return GIT_RESTORE_REASON
    if sub in GIT_OBJECT_WRITERS or (sub == "hash-object" and "w" in shorts) or (
            sub == "update-index" and any(option.startswith("-") and option.partition("=")[0]
                                          not in UPDATE_INDEX_SAFE for option in options)):
        return GIT_OBJECTS_REASON
    if sub == "symbolic-ref" and ("d" in shorts or any(
            option.startswith("--d") for option in options) or len(
            [option for option in options if not option.startswith("-")]) > 1):
        return GIT_OBJECTS_REASON
    if sub not in ("checkout", "restore", "reset"):
        return None
    names, source, plain, after = _git_words(sub, options)
    if any(name.startswith("--pathspec") for name in names):
        return GIT_RESTORE_REASON
    patch = bool(names & {"--patch", "-p"})
    if sub == "restore":
        source, paths = source or "HEAD", plain + (after or [])
        if (names & {"--staged", "-S"} and not names & {"--worktree", "-W"}
                and source in GIT_HEAD):
            return None                               # the index, from HEAD
    elif sub == "reset" and names & GIT_RESET_MODES and after is None and len(plain) < 2:
        return None              # moves HEAD: not read here (--mixed with paths still runs)
    elif after is not None:
        source = next((word for word in plain if word not in GIT_HEAD), "HEAD")
        paths = after
    elif patch and len(plain) == 1 and sub == "checkout":
        source, paths = plain[0], []                  # `git checkout -p HEAD~3`
    elif len(plain) > 1 or (patch and plain):
        source, paths = plain[0], plain[1:]
    elif sub == "reset":
        return None                       # one word: a commit to move to, or a path from HEAD
    else:
        source, paths = "HEAD", plain
    if patch:                                         # -p with no path: the whole tree
        paths = paths or ["."]
    if sub == "reset" and source in GIT_HEAD:
        return None                                   # the index, from HEAD
    for word in paths:
        if (lost or word.startswith(":") or re.search(r"[$`]", word) or OUTPUT in word
                or ("{" in word and ("," in word or ".." in word))):
            return GIT_RESTORE_REASON
        pattern = bool(WRITE_PATTERN.search(word))
        # A pattern matches at any depth (`*` crosses `/`): one that may match a control file
        # or folder blocks (review 2, item 3).
        if pattern and _pattern_reaches_control(root, cwd, word):
            return GIT_RESTORE_REASON
        target = _fixed_part(word) if pattern else word
        if source not in GIT_HEAD:                    # another commit: an older control file
            if _held_word(root, cwd, target):
                return GIT_RESTORE_REASON
            continue
        # Review item 8: the index or HEAD only brings back committed or staged content, for
        # the top named `.` and for a folder whose only control file no formatter reads (docs/).
        # A control path, a folder that holds others (.factory), or the top named another way
        # (its full path, `..`) blocks.
        if _up_after_name(target) or _unknown_reaches(root, target):
            return GIT_RESTORE_REASON
        if pattern:
            continue
        inside = _inside(root, places(cwd, target)[1])
        if posixpath.normpath(word) == "." and inside == ".":
            continue
        if _held_word(root, cwd, target, formatter=True):
            return GIT_RESTORE_REASON
    return None


def _git_words(sub: str, options: list[str]) -> tuple[set[str], str | None, list[str],
                                                       list[str] | None]:
    """The options of git checkout, restore, reset or apply, each long one read as every option
    its start may be (review 2, item 2), the value of --source or -s, the plain words (option
    values left out: --conflict, --orphan, -b), and the words after `--` (None without one)."""
    known, value_short = GIT_LONG[sub], GIT_VALUE_SHORT[sub]
    names: set[str] = set()
    source, plain, rest = None, [], list(options)
    while rest:
        word = rest.pop(0)
        if word == "--":
            return names, source, plain, rest
        if word.startswith("--"):
            name, equals, value = word.partition("=")
            full = {name} if name in known else {
                option for option in known if option.startswith(name)} or {name}
            names |= full
            if full & GIT_VALUE_LONG and not equals and rest:
                value = rest.pop(0)
            if "--source" in full:
                source = value
        elif word.startswith("-") and word != "-":
            for at, letter in enumerate(word[1:], 1):
                names.add("-" + letter)
                if letter in value_short:
                    value = word[at + 1:] or (rest.pop(0) if rest else "")
                    source = value if letter == "s" else source
                    break
        else:
            plain.append(word)
    return names, source, plain, None


def _mode_reason(root: Path, cwd: Path, args: list[str], lost: bool) -> str | None:
    """#275 item 2: chmod, chown, chgrp, chattr or setfacl on a held word (_held_word), or with a
    folder the guard cannot follow. The mode word is read as a path too, which only blocks
    more."""
    if any(not arg.startswith("-") and (lost or _held_word(root, cwd, arg)) for arg in args):
        return MODE_REASON
    return None


def _archive_reason(program: str, args: list[str]) -> str | None:
    """unzip that does not only list, test or print, into any folder: a link a first archive
    leaves in a temp folder may lead a second one into the project (review 2, item 1); 7z and
    its names unless with l, t, i or h (#275 item 2). A -d or -P value, glued too (`-dfactory`),
    is not read as options (review item 1)."""
    if program != "unzip":
        first = next((arg for arg in args if not arg.startswith("-")), "")
        return None if first in ("l", "t", "i", "h") else ARCHIVE_REASON
    reads, rest = False, list(args)
    while rest:
        word = rest.pop(0)
        if not word.startswith("-") or word.startswith("--") or word == "-":
            continue
        for at, letter in enumerate(word[1:], 1):
            if letter in UNZIP_VALUES:
                if not word[at + 1:] and rest:
                    rest.pop(0)
                break
            reads = reads or letter in UNZIP_READS
    return None if reads else ARCHIVE_REASON


def _compress_reason(root: Path, cwd: Path, program: str, args: list[str],
                     lost: bool) -> str | None:
    """gzip and its kind (#275 item 2): each file word, the name it is unpacked to, and each
    output value (-o, glued too, --output, --output-dir-flat and the rest, review items 2 and 3)
    may not be held. Without an output, -c, -t or -l only read, except for lz4."""
    outputs, files, rest = [], [], list(args)
    while rest:
        word = rest.pop(0)
        if word.startswith("--"):
            name, equals, value = word.partition("=")
            if name.startswith("--out"):
                outputs.append(value if equals else (rest.pop(0) if rest else ""))
            continue
        if word.startswith("-") and word != "-":
            at = word.find("o", 1)
            if at > 0:
                outputs.append(word[at + 1:] or (rest.pop(0) if rest else ""))
            continue
        files.append(word)
    reads = program not in NO_READ_COMPRESSORS and any(
        arg in COMPRESS_READS or re.fullmatch(r"-[A-Za-z0-9]*[ctl][A-Za-z0-9]*", arg)
        for arg in args)
    if reads and not outputs:
        return None
    names = [*outputs, *files, *(posixpath.splitext(word)[0] for word in files)]
    if any(lost or _held_word(root, cwd, name) for name in names if name):
        return COMPRESS_REASON
    return None


def _link_source_blocked(cwd: Path, program: str, args: list[str]) -> bool:
    """For ln -s, ln --symbolic, link and cp -s: a source (what the link points at) that is
    absolute, has a `..` part, $, a backtick or a pattern sign, or a part dev, proc, fd or stdin
    (#225 fix round 1)."""
    link = _link(program, args)
    if program != "link" and not link.symbolic:
        return False
    sources = _written(link)[1] if program != "link" else link.names[:1]
    return any(source.startswith("/") or ".." in source.split("/")
               or UNREADABLE_TARGET.search(source) is not None or OUTPUT in source
               or bool({"dev", "proc", "fd", "stdin"} & set(source.split("/")))
               for source in sources)


def _system_word(cwd: Path, arg: str) -> bool:
    """A word of a link command under /dev/ or /proc/, read from the folder, also as the value
    of an option (`-t/dev`, `--target-directory=/proc`), or a `..` path that names dev or proc
    (#225 item 5)."""
    if arg.startswith("--"):
        value = arg.partition("=")[2]
    else:
        value = arg[2:] if arg.startswith("-") else arg
    parts = value.split("/")
    full = posixpath.normpath(posixpath.join(str(cwd), value))
    return bool(value) and (SYSTEM_WRITE.search(full) is not None
                            or (".." in parts and bool({"dev", "proc"} & set(parts))))


def _plain_writer_words(args: list[str]) -> list[str]:
    """#236 item 7: each word that is not an option, and each option's value (`--x=v`, `-xv`)."""
    found = []
    for arg in args:
        if arg.startswith("--"):
            found.append(arg.partition("=")[2])
        elif arg.startswith("-"):
            found.append(arg[2:])
        else:
            found.append(arg)
    return [word for word in found if word]


def _shell_text_reason(program: str, args: list[str]) -> str | None:
    """#236 item 7 and its review: a shell text given to mise (-c, a short group with c, or the
    start of --command, before `--`), nix-shell (--run, --command) or yarn exec (a word that is
    not plain)."""
    if program == "nix-shell":
        found = any(arg.partition("=")[0] in ("--run", "--command") for arg in args)
    elif program == "mise":
        before = args[:args.index("--")] if "--" in args else args
        found = any(_short_form(arg.partition("=")[0], "--command", 3)
                    or (arg[:1] == "-" and arg[1:2] not in ("-", "") and "c" in arg)
                    for arg in before)
    elif program == "yarn":
        sub = next((at for at, arg in enumerate(args) if not arg.startswith("-")), None)
        found = sub is not None and args[sub] == "exec" and not all(
            map(PLAIN_SHELL_WORD.fullmatch, args[sub + 1:]))
    else:
        return None
    return TOOL_TEXT_REASON if found else None


def _tool_shell_reasons(program: str, args: list[str]) -> str | None:
    """#275 item 3 and #236 item 7 for a tool and for each tool word after it (review of #236:
    `corepack pnpm exec -c ...`, `npx -y yarn exec ...`)."""
    for at in range(-1, len(args)):
        name = program if at < 0 else _base(_tool_program(args[at]))
        if name in TOOL_RUNS:
            rest = args[at + 1:]
            reason = _tool_shell_reason(name, rest) or _shell_text_reason(name, rest)
            if reason:
                return reason
    return None


def _sort_writes(args: list[str]) -> list[str]:
    """#236 item 7: the files sort writes: the value of -o and -T (also in a short group, after
    any letter that takes no value) and of --output and --temporary-directory, or a start of
    them."""
    found = []
    for at, arg in enumerate(args):
        after = args[at + 1] if at + 1 < len(args) else ""
        if arg.startswith("--"):
            name, equals, value = arg.partition("=")
            if any(_short_form(name, full, 3) for full in SORT_WRITES_LONG):
                found.append(value if equals else after)
            continue
        for place, letter in enumerate(arg[1:] if arg.startswith("-") else ""):
            if letter in "ktSTo":                  # the rest, or the next word, is its value
                if letter in "oT":
                    found.append(arg[place + 2:] or after)
                break
    return [word for word in found if word]


def _sed_skip(text: str, at: int, closer: str, brackets: bool) -> int | None:
    """The place after `closer` in a sed regex or replacement from `at`, or None. A `\\` escapes
    the next sign; with `brackets`, a `[...]` group may hold the closer (GNU sed reads it so)."""
    while at < len(text):
        sign = text[at]
        if sign == "\\":
            at += 2
            continue
        if sign == "\n":
            return None
        if sign == closer:
            return at + 1
        if brackets and sign == "[":
            start = at + 1 + (text[at + 1:at + 2] == "^")
            end = text.find("]", start + (text[start:start + 1] == "]"))
            if end < 0:
                return None
            at = end + 1
            continue
        at += 1
    return None


def _lead(pattern: str, text: str) -> str:
    """The start of `text` that `pattern` matches, or ""."""
    found = re.match(pattern, text)
    return found[0] if found else ""


def _sed_std_file(text: str) -> str:
    """The file name of a sed w command or flag when it is /dev/stdout or /dev/stderr, which
    only print (review of #236), up to the end of the command; or ""."""
    return _lead(r"[ \t]*/dev/std(?:out|err)[ \t]*(?=;|\n|$)", text)


def _sed_text_blocked(text: str, brackets: bool) -> bool:
    """#236 item 8: a sed script with e, w or W, an s command with the e or w flag, or a part the
    guard cannot read. Every command ends at `;` or a new line here, also where sed reads on (a
    text after a, i, c, a file name after r), which only blocks more; a label at a space too."""
    at = 0
    while at < len(text):
        sign = text[at]
        if sign in " \t\n;{}!":
            at += 1
            continue
        if sign == "#":                # review of #236: a new line is ` ; ` here, so `;` ends it
            found = re.search(r"[;\n]", text[at:])
            at = len(text) if found is None else at + found.start()
            continue
        # The address: numbers, $, first~step, +N, ~N, a /regex/ or \cregexc, with I or M.
        while at < len(text) and (text[at] in "0123456789$~+, \t!/\\"):
            if text[at] in "/\\":
                closer = text[at] if text[at] == "/" else text[at + 1:at + 2]
                start = at + 1 if text[at] == "/" else at + 2
                if not closer or closer == "\n":
                    return True
                found = _sed_skip(text, start, closer, brackets)
                if found is None:
                    return True
                at = found
                while at < len(text) and text[at] in "IM":
                    at += 1
                continue
            at += 1
        if at >= len(text):
            return False
        command = text[at]
        at += 1
        if command in "Ww" and _sed_std_file(text[at:]):
            at += len(_sed_std_file(text[at:]))
            continue
        if command in "eWw":
            return True
        if command == "{":                         # a group after an address
            continue
        if command in "sy":
            closer = text[at:at + 1]
            if not closer or closer in "\n\\":
                return True
            for part in range(2):                  # a [...] group only in the s regex
                found = _sed_skip(text, at + 1, closer, brackets and command == "s" and not part)
                if found is None:
                    return True
                at = found - 1
            at += 1
            if command == "y":
                continue
            flags = _lead(r"[^;\nw}\s#]*", text[at:])        # then a space, a comment
            at += len(flags)
            if "e" in flags:
                return True
            if text[at:at + 1] == "w":
                printed = _sed_std_file(text[at + 1:])
                if not printed:
                    return True
                at += 1 + len(printed)
        elif command in SED_TO_END:
            found = re.search(r"[;\n]", text[at:])
            at = len(text) if found is None else at + found.start()
        elif command in SED_LABEL:            # GNU sed ends a label at a space (`:x e id`)
            at += len(_lead(r"[ \t]*[^\s;}]*", text[at:]))
        elif command == "v":                  # an optional version, then a space (`v 4.2 e id`)
            at += len(_lead(r"[ \t]*[0-9.]*", text[at:]))
        elif command in SED_NUMBER:
            at += len(_lead(r"[ \t]*[0-9]*", text[at:]))
        elif command not in SED_PLAIN:
            return True
    return False


def _sed_scripts(args: list[str]) -> list[tuple[int, int]] | None:
    """#236 item 8: where sed's script texts are, as (the word, the place in it): each -e or
    --expression value, or the first word that is not an option when there is none; None for
    -f or --file. A word is read with its quotes taken off, so the raw cut reads it too."""
    found: list[tuple[int, int]] = []
    given, at, words = False, 0, []
    while at < len(args):
        arg = re.sub(r"[\"'\\]", "", args[at])
        at += 1
        if arg == "--":
            words += range(at, len(args))
            break
        if arg.startswith("--"):
            name, equals, _ = arg.partition("=")
            if _short_form(name, "--file", 3):
                return None
            if _short_form(name, "--expression", 3):
                given = True
                found.append((at - 1, args[at - 1].index("=") + 1) if equals else (at, 0))
                at += 0 if equals else 1
            elif _short_form(name, "--line-length", 3) and not equals:
                at += 1
            continue
        if not arg.startswith("-") or arg == "-":
            words.append(at - 1)
            continue
        for place, letter in enumerate(arg[1:]):
            glued = place + 2 < len(arg)
            if letter == "f":
                return None
            if letter == "e":
                given = True
                found.append((at - 1, place + 2) if glued else (at, 0))
            if letter in "eli":                  # -i takes a glued suffix, -l a number
                at += 0 if glued or letter == "i" else 1
                break
    if not given:
        found += [(words[0], 0)] if words else [(len(args), 0)]
    return found


def _sed_blocked(args: list[str]) -> bool:
    """#236 item 8: sed with -f or --file, no script, or a script text the guard reads, either
    way of reading a `[` in a regex, as running a command or writing a file."""
    if args and set(args) <= {"--version", "--help"}:          # review of #236
        return False
    found = _sed_scripts(args)
    if found is None or any(word >= len(args) for word, _ in found):
        return True
    texts = [args[word][place:] for word, place in found]
    return any(OUTPUT in text or _sed_text_blocked(text, True) or _sed_text_blocked(text, False)
               for text in texts)


def _sed_unread(words: list[str]) -> bool:
    """#236 item 8: in the raw cut, a sed script text with $ or a backtick outside single quotes
    (`sed "$s"`, `sed -n "${n}e x"`), which the shell may turn into any script."""
    bare = _split_prefixes(_redirects(words)[1])[1]
    if not bare or _base(re.sub(r"[\"'\\]", "", bare[0])) not in SED_NAMES:
        return False
    args = bare[1:]
    return any(re.search(r"[$`]", re.sub(r"'[^']*'", "", args[word][place:]))
               for word, place in _sed_scripts(args) or [] if word < len(args))


def _coverage_writes(args: list[str]) -> list[str]:
    """#236 item 9 and its review: the values of coverage's -d, -o (in a short group too), and
    of --directory, --output and --data-file or a start of them (optparse takes it)."""
    found = []
    for at, arg in enumerate(args):
        after = args[at + 1] if at + 1 < len(args) else ""
        if arg.startswith("--"):
            name, equals, value = arg.partition("=")
            if any(_short_form(name, full, 3) for full in COVERAGE_WRITES_LONG):
                found.append(value if equals else after)
            continue
        for place, letter in enumerate(arg[1:] if arg.startswith("-") else "", 2):
            if letter in "do":
                found.append(arg[place:] or after)
                break
    return [word for word in found if word]


def _java_version(args: list[str]) -> bool:
    """Review of #236: java with -version (or --version) and only -XshowSettings beside it."""
    return bool({"-version", "--version"} & set(args)) and all(
        re.fullmatch(r"--?version|-XshowSettings(?::\w+)?", arg) for arg in args)


def _plain_writer_reason(root: Path, cwd: Path, program: str, args: list[str], write,
                         lost: bool) -> str | None:
    """#236 item 7 and its review: a program that writes or deletes the files it is given. An
    option that runs a command or code blocks (split --filter, zip -TT or --unzip-command, cmake
    -P or -E with a command that writes or runs, json -I, -e or -c); then each word is read as
    a path it writes (deleted too, for the deleters and zip -m); with --cwd, a word not from /
    is lost; a word that is the top of the project or a folder holding control files blocks
    (cmake reads `.` as its source only)."""
    names = {arg.partition("=")[0] for arg in args}
    shorts = "".join(arg[1:] for arg in args if arg[:1] == "-" and arg[1:2] != "-")
    if any(arg.startswith(("--fi", "-TT", "--unz")) for arg in args if program in ("split", "zip")):
        return COMMAND_OPTION_REASON
    if program == "cmake" and "-E" in args and args[args.index("-E") + 1:][:1] != [] and (
            args[args.index("-E") + 1] in CMAKE_COPIES):
        # #278: cmake -E make_directory and copy write their later words; open outside the
        # control folders.
        if any(write(word) or _held_word(root, cwd, word)
               for word in args[args.index("-E") + 2:] if not word.startswith("-")):
            return COMMAND_OPTION_REASON
        return None
    if program == "cmake" and ("-P" in names or (
            "-E" in args and args[args.index("-E") + 1:][:1] != []
            and args[args.index("-E") + 1] not in CMAKE_READS)):
        return COMMAND_OPTION_REASON
    if program == "json":
        return COMMAND_OPTION_REASON if set(shorts) & set("IeEc") or "--in-place" in names else None
    if program in COPY_TOOLS:
        found = _copy_tool_reason(root, cwd, args, write)                # #278
        if found is not False:
            return found if isinstance(found, str) else None
    deletes = program in PLAIN_DELETERS or (program == "zip" and (
        "m" in shorts or "--move" in names))
    moved = any(name.startswith("--cw") for name in names)
    for word in _plain_writer_words(args):
        reason = ((deletes and check_delete(root, cwd, word)) or write(word)
                  or (moved and not word.startswith("/") and f"{word} {LOST_WRITE}")
                  or (program != "cmake" and not lost and _held_word(root, cwd, word)
                      and f"{word} {WRITER_FOLDER_REASON}"))
        if reason:
            return reason
    return None


def _pytest_reason(write, args: list[str], delete) -> str | None:
    """#236 item 9: pytest's write options, with their value glued (`=`, or after a short
    option) or the next word; -o and --override-ini with addopts, or with a value that is a
    path pytest writes or names a control file or folder."""
    for at, arg in enumerate(args):
        after = args[at + 1] if at + 1 < len(args) else ""
        name, equals, value = arg.partition("=")
        if arg[:1] == "-" and arg[1:2] not in ("-", ""):
            # A short group: up to the first letter that takes a value (`-qocache_dir=x`).
            first = next((place for place, letter in enumerate(arg[1:], 1)
                          if letter in PYTEST_VALUE_LETTERS), None)
            name = "-" + arg[first] if first else arg
            value, equals = (arg[first + 1:], "=") if first and arg[first + 1:] else ("", "")
        value = value if equals else after
        if name in PYTEST_INI:
            key, _, setting = value.partition("=")
            if key.strip() == "addopts":
                return PYTEST_OPTION_REASON
            if setting and (key.strip() in PYTEST_INI_PATHS or _control_word(setting)):
                reason = write(setting.strip())
                if reason:
                    return reason
        elif name in PYTEST_WRITES and value:
            path = value.partition(":")[2] if name == "--cov-report" else value
            path = path.removeprefix("file://")
            reason = path and ((name == "--basetemp" and delete(path)) or write(path))
            if reason:
                return reason
    return None


# #278 item 1: output options. A long option whose name, in lower case, starts with one of these
# writes its value (`--output=x`, `--outDir x`, `--target-dir x`), glued after `=` or the next
# word; so do the single-dash words of OUTPUT_SINGLE (`openssl -out x`), and `-o` in a short group
# (`-sSo x`, `-ox`), but for the programs of NO_OUTPUT_O, where -o means something else.
OUTPUT_LONG = ("--out", "--target", "--dest", "--pack-destination", "--directory-prefix",
               "--log-file", "--logfile", "--declarationdir", "--tsbuildinfofile", "--cache-dir",
               "--wheel-dir", "--download-dir", "--artifact-dir")
OUTPUT_SINGLE = {"-out", "-keyout", "-certout", "-outdir", "-outputdir", "-coverprofile",
                 "-cpuprofile", "-memprofile", "-blockprofile", "-mutexprofile", "-trace",
                 "-writerand"}
NO_OUTPUT_O = (SHELLS | SED_NAMES | {
    "grep", "egrep", "fgrep", "zgrep", "rg", "ag", "ack", "ls", "find", "test", "[", "ps",
    "pgrep", "pkill", "lsblk", "lsof", "ip", "mount", "make", "tar", "bsdtar", "cpio", "unzip",
    "uname", "set", "shopt", "git", "od", "rsync", "ssh", "scp", "sftp", "xargs", "top", "ss",
    "column", "pr", "free", "install"})
# Letters that write their value, per program, beside -o; letters that take a value and end a
# short group (`curl -XPOST` is not -O).
OUTPUT_LETTERS = {"wget": "OPoa", "curl": "oDc", "aria2c": "odl", "pip": "tdw", "ssh-keygen": "f",
                  "gh": "DO", "javac": "dsh", "less": "oO"}
VALUE_LETTERS = {"curl": "XHduAeFmwbTxrKEyYzCE", "wget": "eUtTwBQiY", "aria2c": "xsjk",
                 "pip": "rceibf", "ssh-keygen": "tbCNIZnOVsmaDEgGJKMPrSWz", "gh": "Rp"}
OUTPUT_PROGRAM_LONG = {
    "curl": ("--dump-header", "--cookie-jar", "--trace", "--trace-ascii", "--stderr",
             "--etag-save", "--libcurl", "--hsts", "--alt-svc"),
    "aria2c": ("--dir", "--log", "--save-session"),
    "wget": ("--save-cookies", "--warc-file"),
    "pip": ("--prefix", "--root", "--src", "--log", "--report"),
    "gh": ("--dir",)}
PIP_NAME = re.compile(r"pip[0-9.]*")
# #278 fix round 1: C compilers (-Wl,-o,x, -Xlinker, -MF) and programs that write every plain
# word they are given (objcopy in out, strip).
COMPILER_NAME = re.compile(r"(?:.*-)?(?:gcc|g\+\+|cc|c\+\+|clang|clang\+\+)(?:-[0-9.]+)?")
ALL_WORDS_WRITERS = {"objcopy", "strip"}
OUTPUT_SETTING_REASON = ("this gives curl or wget a settings file or a setting (-K, --config, -e, "
                         "--execute, -w with %output), or an output name made from the URL (# "
                         "or a [..] or {..} list), which may name a file the guard does not read. "
                         "Name the output file.")
REMOTE_NAME_OPTIONS = ("--remote-name", "--remote-name-all")
OUTPUT_FOLDER_REASON = ("this downloads into the top of the project or a folder that holds "
                        "control files, under names the server chooses. Name the output file or a "
                        "folder outside the control folders (-O, -D, --dir).")
# #278 item 1: programs that write the paths they are given by place, not by an option.
POSITIONAL_WRITERS = {"logsave", "virtualenv"}
# #278 item 3: a wrapper the guard does not know runs the rest of its words, so each run of its
# words from a name the guard reads, and each word with spaces that holds such a name or a shell
# sign, is read as a command line. These programs only read their words, or have their own rules.
QUIET_PROGRAMS = {
    "echo", "printf", "grep", "egrep", "fgrep", "zgrep", "rg", "ag", "ack", "cat", "ls", "head",
    "tail", "wc", "cut", "tr", "diff", "cmp", "stat", "file", "which", "type", "whereis", "man",
    "info", "help", "test", "[", "[[", "true", "false", ":", "date", "ps", "kill", "pkill",
    "pgrep", "jq", "yq", "less", "more", "curl", "wget", "aria2c", "gh", "git", "cd", "pushd",
    "popd", "pwd", "export", "unset", "set", "shopt", "read", "local", "declare", "typeset",
    "readonly", "return", "exit", "shift", "wait", "trap", "alias", "unalias", "hash", "enable",
    "source", ".", "pip", "pip3", "brew", "apt", "apt-get", "dnf", "yum", "pacman", "apk", "snap",
    "ssh", "scp", "sftp", "docker", "podman", "kubectl", "sort", "shuf", "uniq", "basename",
    "dirname", "realpath", "readlink", "cmake", "json", "logsave", "virtualenv", "fd", "fdfind",
    "go", "mysql", "mariadb", "psql", "bsdtar", "cpio", "ar", "jar", "java", "javac", "sleep",
    "seq", "yes", "tput", "clear", "history", "fc", "jobs", "fg", "bg", "disown", "umask",
    "ulimit", "getopts", "let", "printenv", "id", "whoami", "hostname", "uptime", "df", "du",
    "free", "env", "openssl", "ssh-keygen"}
OWN_RULE_HEADS = {"exec", "command", "builtin", "eval", "source", ".", "cmake", "json", "logsave",
                  "virtualenv", "fd", "fdfind", "entr", "cpio", "ar", "jar", "bsdtar", "go",
                  "mysql", "mariadb", "psql", "sort", "shuf", "gh", "curl", "wget", "aria2c",
                  "java", "javac", "pytest", "coverage"}
SHELL_SIGNS = re.compile(r"[;&|<>\n`]|\$\(")
RUNS_LOST_REASON = ("this runs a command through another program after a folder change the guard "
                    "cannot follow, so it cannot tell where the command writes. Run it from the "
                    "project folder.")
FD_REASON = ("this runs fd with -x, -X, --exec or --exec-batch, which runs a command on each "
             "file found; the guard does not read it. List the files, then run the command.")
ENTR_REASON = ("this runs entr with /_, which hands the changed file to the command; the guard "
               "cannot tell which file that is. Name the file.")
# #278 item 4: npm settings that load code or another settings file.
NPM_SETTING_KEYS = ("--userconfig", "--globalconfig", "--node-options", "--onload-script",
                    "--init-module")
NPM_SETTING_REASON = ("this sets an npm setting that loads code or another settings file "
                      "(userconfig, globalconfig, node-options, onload-script, init-module), or "
                      "edits the settings. A person does that.")
# #278 item 4: names in the environment that name a file or folder a program writes (TMPDIR,
# COVERAGE_FILE, CARGO_TARGET_DIR, PIP_TARGET, HISTFILE, DESTDIR).
OUTPUT_ENV_NAME = re.compile(
    r"(?i)(?:^|_)(?:TMPDIR|TMP|TEMP|TEMPDIR|DIR|FILE|PREFIX|TARGET|CACHE|OUT|OUTPUT|LOG|LOGFILE|"
    r"HISTFILE|HISTORY|DEST|DESTDIR|ENVIRONMENT|VIRTUAL_ENV|PROJECT|PYTHON)")   # PROJECT on: #278
# #278 item 4: archive tools beside unzip and 7z.
TAR_NAMES = {"tar", "bsdtar"}
TAR_VALUE_LETTERS = "fCTXbKNgLVHIF"
TAR_VALUE_LONG = {"--file", "--directory", "--files-from", "--exclude", "--exclude-from",
                  "--blocking-factor", "--label", "--newer", "--tape-length", "--format",
                  "--use-compress-program", "--owner", "--group", "--mode", "--mtime",
                  "--transform", "--xform", "--strip-components", "--suffix", "--newer-mtime",
                  "--after-date", "--record-size", "--volno-file", "--info-script",
                  "--new-volume-script", "--rsh-command", "--to-command", "--checkpoint-action"}
TAR_EXTRACT = {"--extract", "--get"}
TAR_CREATE = {"--create", "--append", "--update", "--catenate", "--concatenate", "--delete"}
CPIO_VALUE_LETTERS = "HFEMRIODC"
MYSQL_ESCAPE = re.compile(r"(?i)(?:^|[;\s(])(?:system|tee|pager)\b|\\[!Tt]|\binto\s+(?:out|dump)"
                          r"file\b")
PSQL_ESCAPE = re.compile(r"(?i)\\(?:!|o|w|g|copy)|\bprogram\b")
GO_COMMAND_OPTIONS = {"exec", "toolexec", "vettool"}
JAVA_SAFE = re.compile(r"-Xm[sx]\d+[kKmMgG]?|-Xss\d+[kKmMgG]?|-ea|-server")
CMAKE_COPIES = {"make_directory", "copy", "copy_if_different", "copy_directory",
                "copy_directory_if_different"}
COPY_TOOLS = {"cpy", "cpy-cli", "cpx", "cpx2", "copyfiles", "ncp", "cpr", "cp-cli", "copy-cli",
              "fs-cp"}
# #278 item 1 and the review of #275: git.
GIT_OUTPUT_SHORT = {"archive", "format-patch", "bugreport", "diagnose"}
GIT_CLONE_VALUES = {"-o", "--origin", "-b", "--branch", "-u", "--upload-pack", "--reference",
                    "--reference-if-able", "--separate-git-dir", "--depth", "--shallow-since",
                    "--shallow-exclude", "-c", "--config", "--template", "-j", "--jobs",
                    "--filter", "--server-option", "--bundle-uri", "--ref-format"}
GIT_INIT_VALUES = {"--template", "--separate-git-dir", "-b", "--initial-branch",
                   "--object-format", "--ref-format"}
GIT_CONFIG_READS = {"--get", "--get-all", "--get-regexp", "--get-urlmatch", "--get-color",
                    "--get-colorbool", "--list", "-l"}
SPARSE_READS = {"list", "check-rules", "disable", "help"}
BISECT_READS = {"reset", "log", "view", "visualize", "terms", "help"}
GIT_GOING_ON = {"--abort", "--continue", "--quit", "--skip", "--edit-todo",
                "--show-current-patch"}
GIT_MERGE_VALUES = {"-m", "-F", "-s", "-X", "--strategy", "--strategy-option", "--file",
                    "--message", "--into-name", "--onto", "-x", "--exec", "-C", "--mainline",
                    "--depth", "-j", "--jobs", "--upload-pack", "--shallow-since",
                    "--shallow-exclude", "--negotiation-tip", "--server-option", "-o",
                    "--push-option", "--recurse-submodules-default"}
GIT_SWITCH_VALUES = {"-c", "-C", "--create", "--force-create", "--orphan"}
GIT_MOVES = {"switch", "checkout", "reset", "merge", "rebase", "pull", "cherry-pick", "revert"}
SPARSE_REASON = ("this changes the sparse checkout (git sparse-checkout set, add, init or "
                 "reapply), which may take control files out of the tree. A person does that.")
BISECT_REASON = ("this runs git bisect, which checks out other commits, with other control "
                 "files. Only reset, log, view and terms are open; a person runs a bisect.")
ORPHAN_REASON = ("this starts a branch with no history (--orphan), which empties the index of "
                 "the control files. A person does that.")
CLEAN_REASON = ("this deletes untracked files, and the files it may delete hold a control file "
                "or folder (git clean, or git stash -u or --all; with -x or --all the ignored "
                "ones too, such as .factory/log/ and .factory/local.env). Name the paths, or "
                "leave out -x.")
GIT_MOVE_REASON = ("this moves the work to a commit whose control files are not those of HEAD, "
                   "or one the guard cannot tell for sure (git switch, checkout, reset, merge, "
                   "rebase, cherry-pick, revert, stash apply or pop, or a pull that is not a "
                   "bare `git pull` from origin's branch of the same name), so the guard and the "
                   "gate would run in an older or changed form. Name one commit or branch, "
                   "without `--`, or ask a person.")
GIT_MOVE_LINE_REASON = ("this moves the work to another commit after another git command on the "
                        "same line, which may change what the guard reads first (a fetch, a "
                        "stash). Run the move on its own line.")


DECIDE_BUDGET = 20         # seconds for the whole check (fix round 2); the hook has 30
_DEADLINE = [float("inf")]
TIME_REASON = "the check took longer than the guard allows, so it blocks. Try again."
GIT_TIMEOUT = 5            # seconds for each git call of the guard; the hook has 30 (fix round 1)
GIT_PULL_REASON = ("this runs git pull, which fetches and merges a commit the guard does not "
                   "check first. Run git fetch, then git merge of the branch: the guard checks "
                   "the merge.")
GIT_PUSH_REASON = ("this push names a refspec, another remote or a path, or deletes, prunes or "
                   "pushes all branches or tags; a push into a branch the work later pulls may "
                   "bring older control files back. Push the current branch: git push -u origin "
                   "<branch>.")
PUSH_OPTIONS = {"-u", "--set-upstream", "-q", "--quiet", "-v", "--verbose", "-n", "--dry-run",
                "--porcelain", "--progress", "--no-progress", "-o", "--push-option", "--atomic"}
GIT_SETTING_REASON = ("this changes a git setting that decides how a push, a merge or a "
                      "checkout writes files (receive.*, push.*, merge.*, filter.*, "
                      "diff.*.textconv, core.autocrlf, core.eol, core.safecrlf, "
                      "core.attributesFile), or opens the settings in an editor. A person does "
                      "that.")
GIT_HARMLESS_SETTINGS = {"merge.conflictstyle", "push.autosetupremote"}     # fix round 3
GIT_WRITE_SETTINGS = re.compile(r"(?i)(?:receive|push|merge|filter)\.|core\.(?:autocrlf|eol|"
                                r"safecrlf|attributesfile)$|diff\..*\.textconv$")
UV_SETTING_FILES = {"uv.toml", "pyproject.toml", ".python-version", ".python-versions"}
HOOK_PLACE_REASON = ("is a place the guard's own hook reads before it runs: a folder on its PATH, "
                     "Claude Code's settings and hooks (~/.claude), uv's settings, Pythons or "
                     "cache, the interpreter, or uv.toml, "
                     "pyproject.toml or .python-version at the top of the project or above it. "
                     "A person changes these.")
_GIT_STALLED = [False]     # a git call ran out of time in this check: the later ones fail
GIT_REFS_REASON = ("this changes a ref, a remote or an upstream that a later move or pull reads "
                   "(git fetch into a named ref or with --update-head-ok, git remote add, "
                   "rename, remove, set-url or set-head, an upstream other than origin's branch "
                   "of the same name, git config of remote.* or branch.*). A person does that.")
GIT_BACKGROUND_REASON = ("this runs git on a line that puts a command in the background (`&`), "
                         "so what the guard reads may change before git runs. Run git in the "
                         "foreground, on its own line.")
UNPACKERS = {"tar", "bsdtar", "unzip", "7z", "7za"}
MOVE_COPIERS = {"cp", "rsync", "install", "ditto"} | UNPACKERS
MOVERS = {"mv", "cp", "rm", "rmdir", "rsync", "ln", "link", "rename", "install", "unlink",
          "tar", "bsdtar", "unzip", "7z", "7za", "ditto", "shred", "trash", "trash-put"}
HOOK_MOVE_REASON = ("this moves, copies, deletes or unpacks a place the guard's hook reads, or a "
                    "folder above one ($HOME, ~/.local, ~/.cargo, ~/.config, ~/.claude, a PATH "
                    "folder, the project, factory/). Name a path inside it, or ask a person.")
LENGTH_LIMIT = 16384
LENGTH_REASON = ("this command is longer than 16 KB, which the guard does not read. Split it, "
                 "or put the data in a file.")
FIFO_REASON = ("this makes a FIFO or a device node in the project, which may hold git or a "
               "tool that reads it. Make it in a temp folder.")


def _git_config_writes(options: list[str]) -> bool:
    """git config that may write: not only a read (--get, --list and the like, or `get` and
    `list`), with a read option turned off by --no-... anywhere counted as a write (fix round
    1: `-l --no-list`), and a key with a value, or a write option."""
    names, plain = _plain_git_words(options, {"-f", "--file", "--blob", "--type", "--default",
                                              "--comment"})
    if any(name.startswith("--no-") for name in names):
        return True
    if names & GIT_CONFIG_READS or plain[:1] in (["get"], ["list"]):
        return False
    return len(plain) != 1 or bool(names & {"--unset", "--unset-all", "--add", "--replace-all",
                                            "--rename-section", "--remove-section", "-e",
                                            "--edit"})


def _control_specs() -> list[str]:
    """#278: the control files and folders as git pathspecs from the top, in any case."""
    names = [name for name in (*CONTROL_DIRS, *CONTROL_FILES, *CONTROL_PREFIXES) if name != ".git"]
    return [f":(top,icase){name}" for name in names] + [":(top,icase,glob).factory/next/issue-*"]


def _git_out(cwd: Path, *args: str) -> tuple[int, str]:
    """git in the folder of the command: (its exit code, its output). Fix round 1: each call
    may take GIT_TIMEOUT seconds; after one runs out, every later call of the same check fails
    at once (a FIFO in the tree may hold git), so the check blocks well before the hook's own
    time is up."""
    left = _DEADLINE[0] - time.monotonic()
    if _GIT_STALLED[0] or left <= 0:
        return 124, ""
    try:
        done = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True,
                              check=False, timeout=min(GIT_TIMEOUT, left),
                              stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        _GIT_STALLED[0] = True
        return 124, ""
    except (OSError, subprocess.SubprocessError):
        return 128, ""
    return done.returncode, done.stdout.strip()


def _git_commit(cwd: Path, word: str) -> str | None:
    code, out = _git_out(cwd, "rev-parse", "--verify", "--quiet", "--end-of-options",
                         word + "^{commit}")
    return out if code == 0 and out else None


def _git_changes(cwd: Path, *args: str) -> bool:
    """A git diff or diff-tree over the control files lists a name (or fails)."""
    code, out = _git_out(cwd, *args, "--", *_control_specs())
    return code != 0 or bool(out)


def _git_targets(cwd: Path, word: str, guess: bool) -> set[str]:
    """Fix round 1: every commit git may read the word as: the word itself, the branch and the
    tag of that name (a name may be both), and, when `guess` and no branch of that name is
    here, the branch of that name on any remote, which git switch and checkout would make."""
    word = "@{-1}" if word == "-" else word
    found = {commit for commit in [_git_commit(cwd, word)] if commit}
    if re.fullmatch(r"[\w./@{}~^-]+", word) and not word.startswith("-"):
        branch = _git_commit(cwd, f"refs/heads/{word}")
        found |= {commit for commit in (branch, _git_commit(cwd, f"refs/tags/{word}")) if commit}
        if guess and not branch:
            code, out = _git_out(cwd, "for-each-ref", "--format=%(objectname)",
                                 f"refs/remotes/*/{word}")
            if code != 0:
                return set()
            found |= set(out.split())
    return found


def _move_ok(cwd: Path, word: str, guess: bool = False, merged: bool = False) -> bool:
    """Fix round 1, blunt: a move is open only when every commit git may read the word as is
    found and changes no control file compared with HEAD (`merged`: what the other side
    changed since it parted from HEAD, for a merge or a rebase). There is no allowance for the
    main branch: its refs can be set with commands the guard lets through."""
    head = _git_commit(cwd, "HEAD")
    targets = _git_targets(cwd, word, guess)
    if not head or not targets:
        return False
    return not any(_git_changes(cwd, "diff", "--name-only",
                                *([f"{head}...{target}"] if merged else [head, target]))
                   for target in targets)


def _pick_ok(cwd: Path, word: str) -> bool:
    """cherry-pick or revert of one commit that changes no control file. A range, `^!`, `^@`,
    `^-` or a `^` word blocks: the guard does not list what it names."""
    if word.startswith("^") or ".." in word or re.search(r"\^[!@-]", word):
        return False
    targets = _git_targets(cwd, word, False)
    return bool(targets) and not any(
        _git_changes(cwd, "diff-tree", "-r", "--root", "-m", "--name-only", "--no-commit-id",
                     target) for target in targets)


def _stash_ok(cwd: Path, word: str) -> bool:
    """A stash brings back its tree, its index and its untracked files."""
    word = f"stash@{{{word}}}" if word.isdigit() else word
    if not _git_commit(cwd, word):
        return False
    if (_git_changes(cwd, "diff", "--name-only", f"{word}^1", word)
            or _git_changes(cwd, "diff", "--name-only", f"{word}^1", f"{word}^2")):
        return False
    untracked = _git_commit(cwd, f"{word}^3")
    return not untracked or not _git_changes(cwd, "diff-tree", "-r", "--root", "--name-only",
                                             "--no-commit-id", untracked)


def _plain_git_words(options: list[str], values: set[str]) -> tuple[set[str], list[str]]:
    """The option names (the part before `=`) and the plain words, with the values of `values`
    (given as the next word) left out, up to `--`."""
    names: set[str] = set()
    plain: list[str] = []
    rest = list(options)
    while rest:
        word = rest.pop(0)
        if word == "--":
            break
        if word.startswith("-") and word != "-":
            name = word.partition("=")[0]
            names.add(name)
            if name in values and "=" not in word and rest:
                rest.pop(0)
            elif not name.startswith("--") and len(name) > 2:
                names |= {"-" + letter for letter in name[1:]}
            continue
        plain.append(word)
    return names, plain


def _move_values(sub: str) -> set[str]:
    """The options of a move command that take the next word as their value. For switch and
    checkout, -m and --merge take none (fix round 1)."""
    if sub in ("switch", "checkout"):
        return GIT_SWITCH_VALUES | {"-b", "-B"}
    return GIT_MERGE_VALUES


def _git_move(sub: str, options: list[str]) -> bool:
    """A git command that may move the tree to another commit, read from its words alone."""
    if sub == "stash":
        first = next((word for word in options if not word.startswith("-")), "")
        return first in ("apply", "pop", "branch")
    if sub not in GIT_MOVES:
        return False
    names, plain = _plain_git_words(options, _move_values(sub))
    if names & GIT_GOING_ON:
        return False
    if sub in ("switch", "checkout", "reset", "cherry-pick", "revert"):
        return bool(plain) and (sub != "reset" or len(plain) == 1)
    return True


def _pull_ok(cwd: Path, options: list[str]) -> bool:
    """Fix round 1: only a bare `git pull` (no remote, path or --all), when the upstream is the
    branch of the same name on origin."""
    names, plain = _plain_git_words(options, GIT_MERGE_VALUES)
    if plain or "--" in options or any(name.startswith("--a") for name in names):
        return False
    code, current = _git_out(cwd, "branch", "--show-current")
    up_code, upstream = _git_out(cwd, "rev-parse", "--abbrev-ref", "--symbolic-full-name",
                                 "@{upstream}")
    return code == 0 == up_code and bool(current) and upstream == f"origin/{current}"


def _git_move_reason(cwd: Path, sub: str, options: list[str]) -> str | None:
    """#278 item 2, made blunt in fix round 1: a move to another commit is open only when the
    guard can tell what git moves to and it changes no control file (_move_ok). A `--` in a
    move blocks, but in checkout and reset with paths after it (the restore rules read those)."""
    values = _move_values(sub)
    names, plain = _plain_git_words(options, values)
    if names & GIT_GOING_ON:
        return None
    after = options[options.index("--") + 1:] if "--" in options else None
    if after is not None and not (sub in ("checkout", "reset") and after):
        return GIT_MOVE_REASON
    ok = True
    if sub == "switch":
        ok = all(_move_ok(cwd, word, guess=True) for word in plain[:1])
    elif sub in ("checkout", "reset"):
        if after or len(plain) != 1:
            return None                       # paths, or a path and its source: _git_tree_reason
        word = plain[0]
        exists = os.path.lexists(places(cwd, word)[1])
        if exists and not _git_targets(cwd, word, False):
            return None                       # a path from the index
        ok = _move_ok(cwd, word, guess=sub == "checkout")
    elif sub == "merge":
        ok = all(_move_ok(cwd, word, merged=True) for word in plain or ["@{upstream}"])
    elif sub == "rebase":
        onto = next((options[at + 1] for at, word in enumerate(options[:-1])
                     if word == "--onto"), None)
        onto = onto or next((word.partition("=")[2] for word in options
                             if word.startswith("--onto=")), None)
        ok = (_move_ok(cwd, onto or (plain[:1] or ["@{upstream}"])[0], merged=True)
              and (not onto or not plain or _move_ok(cwd, plain[0], merged=True))
              and all(_move_ok(cwd, word) for word in plain[1:2]))
    elif sub == "pull":
        ok = _pull_ok(cwd, options)
    elif sub in ("cherry-pick", "revert"):
        ok = bool(plain) and "--stdin" not in names and all(_pick_ok(cwd, word) for word in plain)
    elif sub == "stash":
        first = next((word for word in options if not word.startswith("-")), "")
        _, words = _plain_git_words(options[options.index(first) + 1:] if first else [], set())
        if first in ("apply", "pop"):
            ok = _stash_ok(cwd, (words or ["stash@{0}"])[0])
        elif first == "branch":
            stash = (words[1:] or ["stash@{0}"])[0]
            stash = f"stash@{{{stash}}}" if stash.isdigit() else stash
            ok = _stash_ok(cwd, stash) and _move_ok(cwd, f"{stash}^1")
    return None if ok else GIT_MOVE_REASON


def _push_reason(options: list[str], branch: str) -> str | None:
    """#278 fix round 2, blunt: a push is open only as `git push`, `git push origin`, or `git
    push origin <the current branch or HEAD>`, with -u and quiet or report options. A refspec,
    another remote or a path (`.`), --all, --tags, --delete, --prune or --repo block: a push into
    a branch the work later pulls or merges may bring older control files back."""
    names, plain = _plain_git_words(options, {"-o", "--push-option"})
    singles = {name for name in names if not name.startswith("--") and len(name) == 2}
    longs = {name for name in names if name.startswith("--")}
    if "--" in options or (singles | longs) - PUSH_OPTIONS:
        return GIT_PUSH_REASON
    if not plain:
        return None
    if plain[0] != "origin" or len(plain) > 2:
        return GIT_PUSH_REASON
    if plain[1:] and plain[1] not in ("HEAD", branch or "HEAD"):
        return GIT_PUSH_REASON
    return None


def _git_refs_reason(cwd: Path, sub: str, options: list[str], branch: str = "") -> str | None:
    """Fix round 1: commands that set what a later move or pull reads: a fetch into a named ref
    (`x:refs/remotes/origin/main`, `. old:main`) or with --update-head-ok or --refmap, a change
    of a remote (add, rename, remove, set-url, set-head, set-branches), an upstream that is not
    origin's branch of the same name, and git config of remote.* or branch.*."""
    if sub == "pull":
        return GIT_PULL_REASON
    if sub == "push":
        return _push_reason(options, branch)
    if sub == "config":
        names, plain = _plain_git_words(options, {"-f", "--file", "--blob", "--type",
                                                  "--default", "--comment"})
        if names & {"-e", "--edit"}:
            return GIT_SETTING_REASON
        if any(GIT_WRITE_SETTINGS.match(word) and word.lower() not in GIT_HARMLESS_SETTINGS
               for word in plain) and _git_config_writes(options):
            return GIT_SETTING_REASON
    names, plain = _plain_git_words(options, {"-o", "--server-option", "--depth", "-j",
                                              "--jobs", "--upload-pack", "--shallow-since",
                                              "--shallow-exclude", "--negotiation-tip",
                                              "--refmap", "--recurse-submodules-default"})
    if sub == "fetch":
        if any(":" in word for word in plain[1:]) or "-u" in names or any(
                name.startswith(("--up", "--refm")) for name in names):
            return GIT_REFS_REASON
    if sub == "remote":
        first = plain[0] if plain else ""
        if first not in ("", "show", "get-url"):
            return GIT_REFS_REASON
    if sub == "branch":
        value = None
        for at, word in enumerate(options):
            if word in ("-u", "--set-upstream-to"):
                value = options[at + 1] if at + 1 < len(options) else ""
            elif word.startswith("--set-u"):
                value = word.partition("=")[2]
            elif word.startswith("-u") and not word.startswith("--"):
                value = word[2:]
        if value is not None:
            _, rest = _plain_git_words(options, {"-u", "--set-upstream-to"})
            code, current = _git_out(cwd, "branch", "--show-current")
            target = rest[0] if rest else (current if code == 0 else "")
            if not target or value != f"origin/{target}":
                return GIT_REFS_REASON
    if sub == "config" and any(re.match(r"(?i)(remote|branch)\.", word) for word in plain) and (
            _git_config_writes(options)):
        return GIT_REFS_REASON
    return None


def _clean_reason(cwd: Path, sub: str, options: list[str], lost: bool) -> str | None:
    """#278 item 3: git clean, and git stash with -u or --all, delete untracked files; with -x,
    -X or --all the ignored ones too. Blocks when such a file is a control file."""
    names, plain = _plain_git_words(options, {"-e", "--exclude", "-m", "--message",
                                              "--pathspec-from-file"})
    if sub == "clean":
        dry = False                       # fix round 1: the last dry-run flag wins
        for word in options:
            if word == "--":
                break
            name = word.partition("=")[0]
            if name.startswith("--no-") and _short_form("--" + name[5:], "--dry-run", 5):
                dry = False
            elif name.startswith("--") and _short_form(name, "--dry-run", 5):
                dry = True
            elif name.startswith("-") and not name.startswith("--") and "n" in name[1:]:
                dry = True
        if dry:
            return None
        kind = "all" if "-x" in names else "ignored" if "-X" in names else "standard"
    else:
        first = plain[0] if plain else "push"
        if first not in ("push", "save"):
            return None
        if names & {"-a"} or any(_short_form(name, "--all", 4) for name in names):
            kind = "all"
        elif names & {"-u"} or any(_short_form(name, "--include-untracked", 5) for name in names):
            kind = "standard"
        else:
            return None
    if lost:
        return CLEAN_REASON
    shown = {"all": [], "ignored": ["-i", "--exclude-standard"],
             "standard": ["--exclude-standard"]}[kind]
    code, out = _git_out(cwd, "ls-files", "-o", *shown, "--", *_control_specs())
    return CLEAN_REASON if code != 0 or out else None


def _git_path_value(options: list[str], names: tuple[str, ...], short: str = "") -> list[str]:
    """The values of the long options that start with `names` (`--output=x`, `--outp x`) and of
    the short letter `short` (`-ox`, `-o x`)."""
    found = []
    for at, word in enumerate(options):
        after = options[at + 1] if at + 1 < len(options) else ""
        if word == "--":
            break
        name, equals, value = word.partition("=")
        if word.startswith("--") and name.lower().startswith(names):
            found.append(value if equals else after)
        elif short and word.startswith("-" + short) and not word.startswith("--"):
            found.append(word[2:] or after)
    return [word for word in found if word and word != "-"]


def _repo_name(url: str) -> str:
    """The folder git clone or submodule add makes from a URL when none is named."""
    name = re.split(r"[/:]", url.rstrip("/").removesuffix("/.git"))[-1]
    return name.removesuffix(".git") or name


def _git_more_reason(root: Path, cwd: Path, sub: str, options: list[str], write,
                     lost: bool, branch: str = "") -> str | None:
    """#278: git commands that write a named path (an output option, clone, init, worktree,
    submodule add, bundle create, merge-file, config --file), change the sparse checkout,
    write objects (stash store), bisect, start an orphan branch, delete untracked control
    files, or move the work to other control files."""
    def made(path: str) -> str | None:
        return write(path) or (_held(root, cwd, path) and posixpath.normpath(path) != "."
                               and f"{path} {WRITER_FOLDER_REASON}") or None

    outputs = _git_path_value(options, ("--out",), "o" if sub in GIT_OUTPUT_SHORT else "")
    reason = _first(map(made, outputs)) or _git_refs_reason(cwd, sub, options, branch)
    if reason:
        return reason
    first = next((word for word in options if not word.startswith("-")), "")
    if sub == "clone":
        _, plain = _plain_git_words(options, GIT_CLONE_VALUES)
        paths = plain[1:2] or [_repo_name(plain[0])] if plain else []
        return _first(map(made, [*paths, *_git_path_value(options, ("--separate-git-dir",))]))
    if sub == "init":
        _, plain = _plain_git_words(options, GIT_INIT_VALUES)
        return _first(map(made, [*plain[:1], *_git_path_value(options, ("--separate-git-dir",))]))
    if sub == "worktree" and first in ("add", "move"):
        _, plain = _plain_git_words(options[options.index(first) + 1:], {"-b", "-B", "--reason"})
        return _first(map(made, plain[:1] if first == "add" else plain[1:2]))
    if sub == "submodule" and first == "add":
        _, plain = _plain_git_words(options[options.index(first) + 1:],
                                    {"-b", "--branch", "--name", "--reference", "--depth"})
        return _first(map(made, plain[1:2] or [_repo_name(plain[0])] if plain else []))
    if sub == "bundle" and first == "create":
        _, plain = _plain_git_words(options[options.index(first) + 1:], set())
        return _first(map(made, plain[:1]))
    if sub == "merge-file":
        names, plain = _plain_git_words(options, {"-L", "--diff-algorithm"})
        return None if names & {"-p", "--stdout"} else _first(map(write, plain[:1]))
    if sub == "config":
        files = _git_path_value(options, ("--file",), "f")
        return _first(map(write, files)) if _git_config_writes(options) else None
    if sub == "sparse-checkout":
        return None if first in SPARSE_READS or not first else SPARSE_REASON
    if sub == "stash" and first == "store":
        return GIT_OBJECTS_REASON
    if sub == "bisect":
        _, plain = _plain_git_words(options, {"--term-old", "--term-new", "--term-bad",
                                              "--term-good"})
        if not first or first in BISECT_READS or plain == ["start"]:
            return None                    # `git bisect start` alone checks nothing out
        return BISECT_REASON
    if sub in ("switch", "checkout") and any(word.partition("=")[0] == "--orphan"
                                             for word in options):
        return ORPHAN_REASON
    if sub in ("clean", "stash"):
        reason = _clean_reason(cwd, sub, options, lost)
        if reason:
            return reason
    if _git_move(sub, options):
        return GIT_MOVE_REASON if lost else _git_move_reason(cwd, sub, options)
    return None


def _letters(program: str, arg: str) -> list[tuple[str, str]]:
    """Each letter of a short group up to the first one that takes a value, with the rest of the
    word after it (`-sSofile`: s, S, then o with `file`)."""
    found = []
    stops = OUTPUT_LETTERS.get(program, "o") + VALUE_LETTERS.get(program, "")
    for at, letter in enumerate(arg[1:], 1):
        if not letter.isalpha():
            break
        found.append((letter, arg[at + 1:]))
        if letter in stops:
            break
    return found


def _output_words(program: str, args: list[str]) -> list[str]:
    """#278 item 1: the values of the output options of `args` (OUTPUT_LONG, OUTPUT_SINGLE, -o
    and the letters of OUTPUT_LETTERS)."""
    letters = OUTPUT_LETTERS.get(program, "" if program in NO_OUTPUT_O else "o")
    longs = OUTPUT_LONG + OUTPUT_PROGRAM_LONG.get(program, ())
    found = []
    for at, arg in enumerate(args):
        after = args[at + 1] if at + 1 < len(args) else ""
        if arg == "--":
            break
        name, equals, value = arg.partition("=")
        lower = name.lower()
        if lower.startswith("--") and (lower.startswith(longs) or (
                lower in ("--o", "--ou") and program not in NO_OUTPUT_O)):
            found.append(value if equals else after)
        elif lower in OUTPUT_SINGLE or (lower.startswith("-out") and program not in NO_OUTPUT_O
                                        and "o" in letters):
            found.append(value if equals else after)
        elif arg.startswith("-") and not arg.startswith("--"):
            for letter, rest in _letters(program, arg):
                if letter in letters:
                    value = rest or after
                    value = value[1:] if rest.startswith("=") else value     # go -o=x
                    # `-o key=value`, `-o jsonpath={...}`, `-o pid,cmd`: a setting, not a path.
                    if program in OUTPUT_LETTERS or not re.search(r"[={,]", value):
                        found.append(value)
                    break
    return [word for word in found if word and word != "-" and not word.startswith("-")]


def _folder_value_reason(root: Path, cwd: Path, value: str, write) -> str | None:
    """A path a program writes: written itself, or a folder it writes into that holds control
    files or is the top of the project."""
    reason = write(value)
    if reason:
        return reason
    full = places(cwd, value)[1]
    if os.path.realpath(full) == str(root):
        return None                    # fix round 1: `go build -o .`, `javac -d .` are open
    if (value.endswith("/") or os.path.isdir(full)) and _held(root, cwd, value):
        return f"{value} {WRITER_FOLDER_REASON}"
    return None


def _more_output_words(program: str, args: list[str]) -> list[str]:
    """#278 fix round 1: C compilers' linker outputs (-Wl,-o,x, -Wl,--output=x, -Xlinker) and
    -MF, rustc --emit=kind=path, and every plain word of objcopy and strip."""
    found: list[str] = []
    if COMPILER_NAME.fullmatch(program):
        items: list[str] = []
        for at, arg in enumerate(args):
            after = args[at + 1] if at + 1 < len(args) else ""
            if arg.startswith("-Wl,"):
                items += arg[4:].split(",")
            elif arg == "-Xlinker":
                items.append(after)
            elif arg.startswith("-MF"):
                found.append(arg[3:] or after)
        for at, item in enumerate(items):
            after = items[at + 1] if at + 1 < len(items) else ""
            name, equals, value = item.partition("=")
            if item == "-o" or (name.startswith("--o") and "--output".startswith(name)):
                found.append(value if equals else after)
            elif item.startswith("-o") and not item.startswith("--"):
                found.append(item[2:].lstrip("="))
    if program == "rustc":
        for at, arg in enumerate(args):
            emit = arg[7:] if arg.startswith("--emit=") else (
                args[at + 1] if arg == "--emit" and at + 1 < len(args) else "")
            found += [item.partition("=")[2] for item in emit.split(",") if "=" in item]
    if program in ALL_WORDS_WRITERS:
        found += [arg for arg in args if not arg.startswith("-")]
    return [word for word in found if word and word != "-"]


def _output_setting_reason(program: str, args: list[str]) -> str | None:
    """#278 fix round 1: curl -K or --config, -w with %output, and an output name made from a
    URL list (#1, [1-2], {a,b}); wget -e, --execute or --config."""
    names = [arg.partition("=")[0] for arg in args if arg.startswith("-")]
    if program == "curl":
        shorts = "".join(letter for arg in args if arg.startswith("-") and not arg.startswith("--")
                         for letter, _ in _letters(program, arg))
        if "K" in shorts or any(_short_form(name, "--config", 5) for name in names):
            return OUTPUT_SETTING_REASON
        if any("%output" in arg for arg in args):
            return OUTPUT_SETTING_REASON
        outputs = _output_words(program, args)
        if any("#" in word for word in outputs):
            return OUTPUT_SETTING_REASON
        globbed = any("://" in arg and re.search(r"[\[{]", arg) for arg in args)
        if globbed and (outputs or "O" in shorts or any(
                name.startswith(REMOTE_NAME_OPTIONS) for name in names)):
            return OUTPUT_SETTING_REASON
    if program == "wget":
        shorts = "".join(letter for arg in args if arg.startswith("-") and not arg.startswith("--")
                         for letter, _ in _letters(program, arg))
        if "e" in shorts or any(_short_form(name, "--execute", 4)
                                or _short_form(name, "--config", 5) for name in names):
            return OUTPUT_SETTING_REASON
    return None


def _remote_names(args: list[str]) -> list[str]:
    """The file name each URL of the words names."""
    names = []
    for arg in args:
        if "://" in arg and not arg.startswith("-"):
            path = re.split(r"[?#]", arg.partition("://")[2], maxsplit=1)[0]
            names.append(posixpath.basename(path.partition("/")[2]) or "index.html")
    return names


def _download_reason(root: Path, cwd: Path, program: str, args: list[str],
                     write) -> str | None:
    """#278 item 1: curl -O and wget and aria2c without an output name write the name of the URL,
    in their output folder or here; a name the server chooses blocks in a held folder."""
    names = {arg.partition("=")[0] for arg in args}
    shorts = "".join(letter for arg in args if arg.startswith("-") and not arg.startswith("--")
                     for letter, _ in _letters(program, arg))
    if program == "curl":
        folder = next(iter(_git_path_value(args, ("--output-dir",))), ".")
        remote = "O" in shorts or any(name.startswith(REMOTE_NAME_OPTIONS) for name in names)
        server = "J" in shorts or any(name.startswith("--remote-header") for name in names)
    elif program == "wget":
        folder = next(iter(_git_path_value(args, ("--directory-prefix",), "P")), ".")
        remote = "O" not in shorts and not any(name.startswith("--output-d") for name in names)
        server = bool(set(shorts) & {"r", "m"} or names & {"--recursive", "--mirror",
                                                          "--content-disposition",
                                                          "--trust-server-names"})
    else:
        folder = next(iter(_git_path_value(args, ("--dir",), "d")), ".")
        remote = "o" not in shorts and not any(name.startswith("--out") for name in names)
        server = remote
    if server and _held(root, cwd, folder):
        return OUTPUT_FOLDER_REASON
    if not remote:
        return None
    return _first(write(posixpath.join(folder, name)) for name in _remote_names(args))


def _positional_reason(root: Path, cwd: Path, program: str, args: list[str], write,
                       recheck) -> str | None:
    """#278 item 1: the paths some programs write by place: logsave's file (then the command it
    runs), uv venv's and virtualenv's folders, gh repo or gist clone's folder, and gh release or
    run download into this folder with no output named."""
    plain = [arg for arg in args if not arg.startswith("-")]
    if program == "logsave":
        if not plain:
            return None
        at = args.index(plain[0])
        return _folder_value_reason(root, cwd, plain[0], write) or recheck(args[at + 1:])
    if program == "virtualenv" or (program == "uv" and plain[:1] == ["venv"]):
        words = plain[1:] if program == "uv" else plain
        return _first(_folder_value_reason(root, cwd, word, write) for word in words)
    if program == "gh" and plain[1:2] == ["clone"] and plain[:1] in (["repo"], ["gist"]):
        path = plain[3:4] or ([_repo_name(plain[2])] if plain[2:3] else [])
        return _first(_folder_value_reason(root, cwd, word, write) for word in path)
    if program == "gh" and plain[1:2] == ["download"] and plain[:1] in (["release"], ["run"]):
        named = any(arg.startswith(("-D", "-O", "--dir", "--output")) for arg in args)
        if not named and _held(root, cwd, "."):
            return OUTPUT_FOLDER_REASON
    return None


UV_VALUES = {"--project", "--directory", "-p", "--python", "--config-file", "--cache-dir",
             "--color", "--index-url", "-i", "--extra-index-url", "--index", "--default-index",
             "--with", "--with-editable", "--with-requirements", "--extra", "--group",
             "--package", "-P", "--upgrade-package", "--env-file", "-C", "--config-setting",
             "--find-links", "-f", "--python-preference", "--allow-insecure-host",
             "--keyring-provider", "--resolution", "--prerelease", "--exclude-newer",
             "--link-mode", "--refresh-package", "--reinstall-package", "--no-binary-package",
             "--no-build-package", "--only-group", "--no-group", "--target", "--prefix", "-r",
             "--requirements", "-c", "--constraints", "-o", "--output-file", "--script",
             "--from", "-w", "--root", "-t", "-e", "--editable", "--src"}
UV_PROJECT_COMMANDS = {"add", "remove", "lock", "sync", "run", "init", "export", "tree",
                       "version", "build"}
UV_STATE_CHANGES = {"--upgrade", "-U", "--upgrade-package", "-P", "--reinstall",
                    "--reinstall-package", "-p", "--python"}
PIPX_INSTALLS = {"install", "install-all", "inject", "upgrade", "upgrade-all", "upgrade-shared",
                 "reinstall", "reinstall-all", "uninject", "ensurepath", "pin", "unpin"}
INSTALL_REASON = ("this installs a program where the guard's hook may find it before uv (uv "
                  "tool, uv self, uv python, pipx, pip --user, cargo install, go install, a "
                  "global npm package), or changes the factory's own Python project or the "
                  "interpreter the guard runs on. A person does that.")


# #323: flags of uv (no value) the guard knows, so that `uv run`'s own options can be told from
# the command's (`uv run pytest -p no:cacheprovider`: that -p is pytest's).
UV_FLAGS = {"--frozen", "--locked", "--offline", "--no-sync", "-q", "--quiet", "-v", "--verbose",
            "--isolated", "--no-dev", "--dev", "--all-extras", "--all-groups", "--no-project",
            "--active", "--native-tls", "--no-config", "-n", "--no-cache", "--exact",
            "--no-env-file", "--no-default-groups", "--no-editable", "--compile-bytecode",
            "--no-sources", "--no-progress", "--no-python-downloads"}


def _uv_own_args(args: list[str]) -> list[str]:
    """For `uv run`: the words up to and with the command word; what follows is the command's.
    When a word before the command is an option the guard does not know (it may take a value,
    so the command word is not sure), all the words, as before."""
    plain: list[str] = []
    at = 0
    while at < len(args):
        word = args[at]
        if word == "--":
            return args[:at + 2] if plain == ["run"] else args
        if word.startswith("-") and word != "-":
            name, equals, _ = word.partition("=")
            if name in UV_VALUES and not equals:
                at += 1                          # its value is the next word
            elif not (name in UV_VALUES or name in UV_FLAGS
                      or (not name.startswith("--") and name[:2] in UV_VALUES)):
                return args
        else:
            plain.append(word)
            if plain[0] != "run":
                return args
            if len(plain) == 2:
                return args[:at + 1]
        at += 1
    return args


def _option_words(args: list[str], values: set[str]) -> tuple[dict[str, list[str]], list[str]]:
    """The options (name: its values, `-pX` and `--x=y` too) and the plain words of `args`."""
    found: dict[str, list[str]] = {}
    plain: list[str] = []
    rest = list(args)
    while rest:
        word = rest.pop(0)
        if word == "--":
            plain += rest
            break
        if not word.startswith("-") or word == "-":
            plain.append(word)
            continue
        name, equals, value = word.partition("=")
        if not equals and not name.startswith("--") and len(name) > 2 and name[:2] in values:
            name, value = name[:2], name[2:]
        elif not equals and name in values and rest:
            value = rest.pop(0)
        elif not equals and not name.startswith("--") and len(name) > 2:
            for letter in name[1:]:
                found.setdefault("-" + letter, []).append("")
        found.setdefault(name, []).append(value)
    return found, plain


def _reaches_hook(cwd: Path, value: str) -> bool:
    """An install folder that is, or holds, a place the hook reads (`--prefix ~/.local`)."""
    if not value:
        return False
    top = os.path.realpath(places(cwd, value)[1])
    folders, trees = _hook_folders()
    return any(place == top or place.startswith(top.rstrip("/") + "/")
               for place in folders | trees)


def _install_reason(root: Path, cwd: Path, program: str, args: list[str],
                    write) -> str | None:
    """#278 fix round 2: installers onto the hook's PATH, and uv on the factory's project or on
    the guard's interpreter."""
    pip = bool(PIP_NAME.fullmatch(program))
    if program == "uv":
        args = _uv_own_args(args)
    found, plain = _option_words(args, UV_VALUES)
    if program == "pipx":
        return INSTALL_REASON if plain[:1] and plain[0] in PIPX_INSTALLS else None
    if program == "cargo":
        return INSTALL_REASON if "install" in plain[:2] else None
    if program == "go":
        return INSTALL_REASON if plain[:1] == ["install"] else None
    if program in PACKAGE_TOOLS:
        is_global = ("-g" in found or "--global" in found or "global" in plain[:1]
                     or "global" in found.get("--location", []))
        return INSTALL_REASON if is_global else None
    if program == "uv" and plain[:1] == ["pip"]:
        pip, plain = True, plain[1:]
    if pip:
        if plain[:1] not in (["install"], ["sync"], ["uninstall"]):
            return None
        if found.keys() & {"--user", "--system", "--break-system-packages"}:
            return INSTALL_REASON
        folders = [value for name in ("--prefix", "--root", "--target", "-t")
                   for value in found.get(name, [])]
        pythons = [value for name in ("-p", "--python") for value in found.get(name, [])
                   if "/" in value]
        if any(_reaches_hook(cwd, value) for value in folders) or any(
                write(value) for value in pythons):
            return INSTALL_REASON
        return None
    if program != "uv" or not plain:
        return None
    sub, after = plain[0], plain[1:2]
    if sub == "self" or (sub == "tool" and after not in (["run"], ["list"], ["dir"])):
        return INSTALL_REASON
    if sub == "python":
        return None if after in (["list"], ["find"], ["dir"]) else INSTALL_REASON
    if sub not in UV_PROJECT_COMMANDS:
        return None
    folder = ([*found.get("--project", []), *found.get("--directory", [])] or ["."])[-1]
    if "--workspace" in found:
        return INSTALL_REASON                  # fix round 3: a workspace may take factory in
    if sub == "init":
        full = os.path.realpath(places(cwd, folder)[1])
        if full == str(root) or str(root).startswith(full.rstrip("/") + "/"):
            return INSTALL_REASON              # a pyproject.toml at the top may be a workspace
    if write(folder) or _held(root, cwd, folder) and folder not in (".", "./"):
        if sub == "run" and not found.keys() & UV_STATE_CHANGES:
            return None                # syncs to the lock file, a control file itself
        return INSTALL_REASON
    return None


def _no_secret_rule(write):
    """`write` without the secret-file rule: openssl and ssh-keygen make keys, they copy none."""
    def outputs(path: str) -> str | None:
        reason = write(path)
        return None if reason and reason.endswith(SECRET_WRITE_TAIL) else reason
    return outputs


def _output_reason(root: Path, cwd: Path, program: str, args: list[str], write,
                   recheck) -> str | None:
    """#278 item 1: every output option of any program but git (the generic rule), the names
    downloads take, and the paths some programs write by place."""
    if program == "git" or program.startswith("git-") or PYTEST_NAME.fullmatch(program) or (
            COVERAGE_NAME.fullmatch(program)):            # their own rules read -o
        return None
    name = "pip" if PIP_NAME.fullmatch(program) else program
    if name in ("openssl", "ssh-keygen"):
        write = _no_secret_rule(write)    # a key they make is not a secret copied (fix round 1)
    reason = _output_setting_reason(name, args) or _first(
        _folder_value_reason(root, cwd, word, write)
        for word in [*_output_words(name, args), *_more_output_words(name, args)])
    if reason:
        return reason
    if name in ("curl", "wget", "aria2c"):
        reason = _download_reason(root, cwd, name, args, write)
        if reason:
            return reason
    return _positional_reason(root, cwd, name, args, write, recheck)


def _risky_head(word: str) -> bool:
    """A word that names a program the guard has a rule for."""
    name = _base(word)
    return bool(name and not name.startswith("-") and (
        _risky_after_tool(name) or name in FORMATTERS | PLAIN_WRITERS | NEW_READ_PROGRAMS
        | READ_PROGRAMS | OWN_RULE_HEADS | POSITIONAL_WRITERS or PYTEST_NAME.fullmatch(name)
        or COVERAGE_NAME.fullmatch(name)))


def _run_texts(args: list[str]) -> list[str]:
    """Each word (or an option's value) with a space that holds a name the guard reads or a
    shell sign: a command text a program may run (`hyperfine 'touch x'`)."""
    found = []
    for arg in args:
        text = arg.partition("=")[2] if arg.startswith("-") and "=" in arg else arg
        if re.search(r"\s", text) and (SHELL_SIGNS.search(text)
                                       or any(map(_risky_head, text.split()))):
            found.append(text)
    return found


def _runs_rest_reason(root: Path, cwd: Path, program: str, args: list[str], branch: str,
                      allow_control: bool, lost: bool, texts_only: bool = False) -> str | None:
    """#278 item 3: a program the guard does not know may run the rest of its words. Each run of
    words from a name the guard reads, and each command text (_run_texts), is read as a line."""
    lines = [] if texts_only else [shlex.join(args[at:]) for at in range(len(args))
                                   if _risky_head(args[at])]
    lines += _run_texts(args)
    if lines and lost:
        return RUNS_LOST_REASON
    return _first(check_command(root, cwd, line, branch, allow_control) for line in lines)


def _runs_rest_exempt(program: str, base: str) -> bool:
    return bool(program in QUIET_PROGRAMS | READ_PROGRAMS | NEW_READ_PROGRAMS | PLAIN_WRITERS
                | SHELLS | TOOL_RUNS | set(WRAPPERS) | TEXT_RUNNERS | BLOCKED_WRAPPERS
                | LANGUAGE_BASES | NO_OPTION_RUNNERS | TAR_NAMES | PREFIXES
                or base or PYTEST_NAME.fullmatch(program) or COVERAGE_NAME.fullmatch(program)
                or program.startswith("git-"))


def _special_runner_reason(program: str, args: list[str]) -> str | None:
    """#278 items 3 and 4: fd -x or -X, entr with /_, rg --pre, go -exec, -toolexec, -vettool and
    go env -w, mysql -e and psql -c with a shell escape."""
    if program in ("fd", "fdfind") and any(
            arg.partition("=")[0] in ("--exec", "--exec-batch")
            or (arg[:1] == "-" and arg[1:2] != "-" and ("x" in arg[1:] or "X" in arg[1:]))
            for arg in args):
        return FD_REASON
    if program == "entr" and any("/_" in arg for arg in args):
        return ENTR_REASON
    if program == "rg" and any(arg.partition("=")[0] == "--pre" for arg in args):
        return COMMAND_OPTION_REASON
    if program == "go":
        if any(arg.lstrip("-").partition("=")[0] in GO_COMMAND_OPTIONS
               for arg in args if arg.startswith("-")):
            return COMMAND_OPTION_REASON
        if args[:1] == ["env"] and any(arg in ("-w", "-u") for arg in args):
            return COMMAND_OPTION_REASON
    if program in ("mysql", "mariadb", "psql"):
        letter, long, rule = (("c", "--command", PSQL_ESCAPE) if program == "psql"
                              else ("e", "--execute", MYSQL_ESCAPE))
        texts = [*_git_path_value(args, (long,), letter)]
        if any(rule.search(text) for text in texts):
            return COMMAND_OPTION_REASON
    return None


def _npm_setting_reason(args: list[str]) -> str | None:
    """#278 item 4: npm settings that load code or a settings file, as options (`--userconfig`,
    `--config.node-options`) or through npm config set or edit."""
    for arg in args:
        name = arg.partition("=")[0]
        name = "--" + name[len("--config."):] if name.startswith("--config.") else name
        if name.lower() in NPM_SETTING_KEYS:          # not a start: `--glob` is rimraf's
            return NPM_SETTING_REASON
    plain = [arg for arg in args if not arg.startswith("-")]
    if plain[:1] in (["config"], ["c"]):
        if plain[1:2] == ["edit"]:
            return NPM_SETTING_REASON
        if plain[1:2] == ["set"] and any("--" + word.partition("=")[0].lower() in NPM_SETTING_KEYS
                                         for word in plain[2:]):
            return NPM_SETTING_REASON
    return None


def _output_env_reason(root: Path, cwd: Path, words: list[str], write) -> str | None:
    """#278 item 4: a name that names a file or folder a program writes (OUTPUT_ENV_NAME), set
    in front of a command, through env, or by a setter, to a control path or a held folder."""
    for word in words:
        if not ASSIGNMENT.fullmatch(word):
            continue
        name, _, value = word.partition("=")
        name = name.rstrip("+")
        if not OUTPUT_ENV_NAME.search(name) or not value or re.search(r"[$`]", value) or (
                OUTPUT in value):
            continue
        for part in filter(None, value.split(":")):
            reason = write(part) or (_held(root, cwd, part) and posixpath.normpath(part) != "."
                                     and f"{part} {WRITER_FOLDER_REASON}")
            if reason:
                return reason
    return None


def _tar_reason(program: str, args: list[str], write) -> str | None:
    """#278 item 4: tar and bsdtar. Extracting into a named folder (-C) or naming members: each
    path written; creating: the archive file."""
    words = list(args)
    mode, folder, archive = "", ".", None
    folders: list[str] = []
    members: list[str] = []
    strip = 0
    if words and not words[0].startswith("-"):            # the old form: `tar xzf a.tgz`
        key, words = words[0], words[1:]
        for letter in key:
            if letter in "xcrutAd":
                mode = mode or letter
            if letter in TAR_VALUE_LETTERS and words:
                value, words = words[0], words[1:]
                archive = value if letter == "f" else archive
                if letter == "C":
                    folder = value
                    folders.append(value)
    while words:
        word = words.pop(0)
        if word.startswith("--"):
            name, equals, value = word.partition("=")
            if name in TAR_VALUE_LONG and not equals and words:
                value = words.pop(0)
            if name in TAR_EXTRACT:
                mode = mode or "x"
            elif name in TAR_CREATE:
                mode = mode or "c"
            elif name == "--list":
                mode = mode or "t"
            elif name == "--file":
                archive = value
            elif name == "--directory":
                folder = value
                folders.append(value)
            elif name == "--strip-components" and value.isdigit():
                strip = int(value)
        elif word.startswith("-") and word != "-":
            for at, letter in enumerate(word[1:], 1):
                if letter in "xcrutAd":
                    mode = mode or letter
                if letter in TAR_VALUE_LETTERS:
                    value = word[at + 1:] or (words.pop(0) if words else "")
                    archive = value if letter == "f" else archive
                    if letter == "C":
                        folder = value
                        folders.append(value)
                    break
        else:
            members.append(posixpath.join(folder, word))
            if strip:
                rest = word.split("/")[strip:]
                if rest:
                    members.append(posixpath.join(folder, "/".join(rest)))
    if mode == "x":
        return _first(map(write, [*folders, *members]))
    if mode in ("c", "r", "u", "A") and archive and archive != "-":
        return write(archive)
    return None


def _unpacker_reason(program: str, args: list[str], write) -> str | None:
    """#278 item 4: cpio -i or -p, ar x and jar x unpack names the guard does not read; ar and jar
    that make or change an archive write it."""
    if program == "cpio":
        letters = ""
        for arg in args:
            if arg.startswith("--"):
                letters += {"--extract": "i", "--pass-through": "p", "--list": "t"}.get(
                    arg.partition("=")[0], "")
            elif arg.startswith("-"):
                for letter in arg[1:]:
                    letters += letter
                    if letter in CPIO_VALUE_LETTERS:
                        break
        return ARCHIVE_REASON if set(letters) & {"i", "p"} and "t" not in letters else None
    if not args:
        return None
    if program == "jar" and args[0].startswith("--"):
        if any(arg.partition("=")[0] == "--extract" for arg in args):
            return ARCHIVE_REASON
        return _first(map(write, _git_path_value(args, ("--file",))))
    key, rest = args[0].lstrip("-"), args[1:]
    if "x" in key:
        return ARCHIVE_REASON
    plain = [arg for arg in rest if not arg.startswith("-")]
    if program == "ar" and set(key) & set("rqmds"):
        return _first(map(write, plain[1:2] if set(key) & set("abi") else plain[:1]))
    if program == "jar" and set(key) & set("cu") and "f" in key:
        values = [letter for letter in key if letter in "fme"]
        at = values.index("f")
        return _first(map(write, plain[at:at + 1]))
    return None


def _java_jar(args: list[str]) -> bool:
    """#278, the review of #236: `java [-Xmx...] -jar app.jar ...` runs a jar, with no option that
    runs other code."""
    at = 0
    while at < len(args) and JAVA_SAFE.fullmatch(args[at]):
        at += 1
    return (args[at:at + 1] == ["-jar"] and at + 1 < len(args)
            and re.fullmatch(r"[\w./-]+\.jar", args[at + 1]) is not None)


def _copy_tool_reason(root: Path, cwd: Path, args: list[str], write) -> str | None | bool:
    """#278, the review of #236: cpy and its kind write a folder, read from --cwd. Fix round 1,
    blunt: a value option after the folder (`-u 0`, `--limit 16`, `-t x`) hides which word it
    is, so every plain word counts as the folder. False: the guard reads it the blunt way
    (_plain_writer_reason)."""
    plain = [arg for arg in args if not arg.startswith("-")]
    if (len(plain) < 2 or "--cwd" in args or any(arg.startswith("--rename") for arg in args)
            or any(re.search(r"[$`]", arg) for arg in args)):
        return False
    moved = next((arg.partition("=")[2] for arg in args if arg.startswith("--cwd=")), "")
    for word in plain:
        target = posixpath.normpath(posixpath.join(moved, word)) if moved else word
        if WRITE_PATTERN.search(target) or "}" in target:
            reason = (_held_word(root, cwd, target)
                      and f"{word} {WRITER_FOLDER_REASON}") or None
        else:
            reason = write(target) or (_held(root, cwd, target)
                                       and f"{target} {WRITER_FOLDER_REASON}") or None
        if reason:
            return f"{word} {LOST_WRITE}" if moved else reason
    return None


def check_words(root: Path, cwd: Path, words: list[str], branch: str,
                allow_control: bool, env_backup: bool = False,
                git_line: bool = False, lost: bool = False, tool: bool = False,
                package: bool = False) -> str | None:
    """One single command, already cut out of the command line (`git_line`: a line that runs
    git; `lost`: the folder is not known, so every write must be absolute, #212; `tool`: the
    words after a run-through tool, where names are read with real program endings only;
    `package`: the words after npm, pnpm, yarn or bun add, install or i, #236 item 5)."""
    def write(path: str, handle: bool = False, script: bool = False,
              landed: bool = False) -> str | None:
        """`script`: a sed or perl script word, which the #221 rules do not read as a path;
        `landed`: a name made from a source in the target folder (_new_target_reason)."""
        normal = posixpath.normpath(path)
        reason = (None if script
                  else _new_target_reason(root, path, allow_control, unreadable=not landed))
        if reason:
            return reason
        if not allow_control and PROC_CWD.search(normal):
            return f"{path} {PROC_CWD_REASON}"
        if not allow_control and IN_FD_FOLDER.search(normal):
            return f"{path} {IN_FD_FOLDER_REASON}"
        full = posixpath.normpath(posixpath.join(str(cwd), path))
        if not allow_control and any(SYSTEM_WRITE.search(name) and not DEV_WRITE_OK.search(name)
                                     for name in (normal, full)):
            return f"{path} {SYSTEM_WRITE_REASON}"
        unplaced = not path.startswith("/") or HANDLE_PATH.search(normal)
        if lost and not allow_control and unplaced and not handle:
            return f"{path} {LOST_WRITE}"
        return check_write(root, cwd, path, allow_control)

    # `2>&1` and `>&-` copy or close a file handle; they write no file.
    targets = [(words[i + 1], word.endswith("&") and re.fullmatch(r"\d*-?", words[i + 1]))
               for i, word in enumerate(words[:-1]) if _is_redirect(word)]
    reason = _first(_pattern_target(target) or write(target, bool(handle))
                    for target, handle in targets)
    if reason:
        return reason
    words = [word for word in words if not _is_redirect(word)]
    if tool and words and ASSIGNMENT.fullmatch(words[0]):    # #275 item 1: `python==3.12`
        words = [_tool_program(words[0]), *words[1:]]
    lead, words, _ = _split_prefixes(words)
    if words[:1] == [UNREAD_WRAPPER]:            # #275 item 4: `npx flock` with no command
        return WRAPPER_REASON
    named = words[0] if words else ""
    if tool and words:                           # #275 item 1: `node@20` is node
        words = [_tool_program(words[0]), *words[1:]]
    if _sets_program_word(lead, words):
        return GIT_PROGRAM_REASON
    # #278 item 4: TMPDIR, COVERAGE_FILE and their kind set to a control path or a held folder.
    setter = words[1:] if words and _base(words[0]) in NAME_SETTERS else []
    reason = None if allow_control else _output_env_reason(root, cwd, [*lead, *setter], write)
    if reason:
        return reason
    # #225 items 1, 3, 4 and 6: blocked runners in any program place, what xargs runs, and the
    # flock lock file as a write target.
    chain = [*lead, *words[:1]]
    # #231 fix rounds 1 and 2: a wrapper or editor is also read by its name without an ending
    # (`vim.basic`, `vim.tiny`, `nvim.appimage`).
    # Review of #236: an editor or wrapper with --version alone only prints it (`nano
    # --version`).
    alone = words[1:] == ["--version"]
    if any(_base(word) in TEXT_RUNNERS | BLOCKED_WRAPPERS
           or _wrapper_name(word, tool) in BLOCKED_WRAPPERS
           or LOADER.search(_base(word)) for word in (lead if alone else chain)):
        return RUNNER_REASON
    if any(_base(word) == "eval" for word in chain):      # #229 item 2
        return EVAL_REASON
    commands = _wrapper_commands("xargs", lead, words)
    if any(found and found[0] not in XARGS_RUNS for found, _ in commands):   # #231 item 4
        return XARGS_ONLY_REASON
    reason = _first(write(before[-1]) for _, before in _wrapper_commands("flock", lead, words)
                    if before)
    if reason:
        return reason
    if not words:
        return None
    program, args = _base(words[0]), words[1:]
    program_word = words[0]
    # #344: a secret file read, the GitHub token shown; #340: a change of settings or access.
    reason = (guard_secrets.read_reason(cwd, program, args)
              or guard_secrets.token_reason(program, args, _is_gh(program_word))
              or _sign_in_reason(program, args, _is_gh(program_word))
              or (_gh_identity_reason(args) if _is_gh(program_word) else None)
              or _build_push_reason(root, program, args, _is_gh(program_word))     # #436
              or (_gh_target_reason(root, cwd, lead, args, lost) if _is_gh(program_word)
                  else None)
              or (guard_secrets.git_reason(cwd, args) if program == "git" else None))
    if reason:
        return reason
    if program in MOVERS - UNPACKERS and not allow_control:
        movable = _mover_words(args)           # #278 fix round 3; `mv x/a .` puts a into the top
        last = len(movable) - 1 if program == "mv" and len(movable) > 1 else -1
        if any(_moves_hook(root, cwd, word, program in MOVE_COPIERS or at == last)
               for at, word in enumerate(movable)):
            return HOOK_MOVE_REASON
    program = "sed" if program in SED_NAMES else program      # review of #236: gsed, ssed
    base = _runner_base(program, tool)                  # #231 item 2: `perl5.3?.?` is perl
    if package and SCOPED_PACKAGE.fullmatch(named):      # #236 item 5: `@types/node`
        base = ""
    if base in NO_OPTION_RUNNERS and args != ["--version"] and not (
            base == "java" and (_java_version(args) or _java_jar(args))):     # #278: java -jar
        return NO_OPTION_RUNNER_REASON
    # Review of #236: a sub command that reads code from the input (`dotnet fsi`, `php artisan
    # tinker`).
    if (program == "dotnet" and args[:1] == ["fsi"]) or (
            base == "php" and args[:1] and _base(args[0]) == "artisan"
            and any(arg.startswith("tinker") for arg in args[1:])):
        return NO_OPTION_RUNNER_REASON
    if base in LANGUAGE_BASES:                    # #225 item 2, #231 items 1 and 6
        reason = _runner_reason(cwd, base, args)
        if reason:
            return reason
        # #275: a script of node_modules, a bin/ folder (`.venv/bin/black`) or an absolute one
        # named as a program the guard reads (`node node_modules/.bin/prettier`, `perl
        # /usr/bin/rename`) is read as that program.
        script = next((at for at, arg in enumerate(args) if not arg.startswith("-")), None)
        if script is not None and ("node_modules/" in args[script] or "/bin/" in "/" + args[
                script] or args[script].startswith("/")):
            # Review of #236: also the package a node_modules script is in
            # (`node_modules/rimraf/dist/esm/bin.mjs`), and the writers of #236 item 7.
            home = re.search(r"node_modules/((?:@[^/]+/)?[^/]+)/", args[script])
            name = next((each for each in (
                _base(args[script]).split(".")[0],
                _base(home[1]) if home and home[1] != ".bin" else "")
                if each in NEW_READ_PROGRAMS | PLAIN_WRITERS), None)
            if name:
                return check_words(root, cwd, [name, *args[script + 1:]], branch,
                                   allow_control, env_backup, git_line, lost, tool)
    if program in ("tar", "rsync") and _tar_rsync_blocked(program, args):   # #231 item 3
        return TAR_RSYNC_REASON
    if program in ("ln", "link") or (program == "cp" and _link(program, args).symbolic):
        if any(_system_word(cwd, arg) for arg in args):                      # #225 item 5
            return STREAM_LINK_REASON
        if _link_source_blocked(cwd, program, args):                     # fix round 1
            return STREAM_LINK_REASON
    # #225 fix round 1: awk, make, hash, enable, alias, and the words a tool runs.
    if program in AWKS and _awk_blocked(args):
        return AWK_REASON
    if program == "make" and _make_blocked(cwd, args):
        return MAKE_REASON
    if (program in NAME_BUILTINS and args) or (program == "shopt" and "expand_aliases" in args):
        return NAME_BUILTIN_REASON
    if program in TOOL_RUNS:
        if program in CALL_TOOLS | {"corepack"}:
            reason = _npm_setting_reason(args)                         # #278 item 4
            if reason:
                return reason
        if any(map(_tool_word_blocked, args)):
            return TOOL_WORD_REASON
        reason = _tool_shell_reasons(program, args)             # #275 item 3, #236 item 7
        if reason:
            return reason
        # #278 item 4: a command text the tool runs (`pixi run 'touch x'`).
        reason = _runs_rest_reason(root, cwd, program, args, branch, allow_control, lost,
                                   texts_only=True)
        if reason:
            return reason

        inners = _tool_commands(args)
        if any(_base(_tool_program((_strip_prefixes(inner) or [""])[0])) in SHELLS
               for inner in inners):
            return SHELL_TEXT_REASON          # a shell through a tool is not read
        package = program in PACKAGE_TOOLS and args[:1] != [] and args[0] in PACKAGE_ADDS
        # #275 item 2: after an option such as --dir, the command runs in another folder.
        reason = _first(check_words(root, cwd, inner, branch, allow_control, env_backup,
                                    git_line, lost or _moves_folder(args[:len(args) - len(inner)]),
                                    tool=True, package=package)
                        for inner in inners)
        if reason:
            return reason
    if program in TOOL_RUNS or base in CLAUDE_RUNNERS:
        found, place = _pattern_program(args)
        if found:
            return PATTERN_PROGRAM_REASON          # #334 fix round 4: `uv run ~/.local/bin/cl*`
        started = args[place] if place is not None else ""
        script = program in PACKAGE_TOOLS and args[:1] in (["run"], ["run-script"])  # a script
        if not (script or _file_tool(started)) and any(
                map(_program_pattern, args[(place or 0) + 1:])):
            return PATTERN_PATH_REASON             # fix round 5: `direnv exec . ~/x/cl*`
    # #278 items 1, 3 and 4: output options, programs that run a command, unpackers.
    reason = _special_runner_reason(program, args)
    if reason:
        return reason
    if not allow_control:
        reason = _install_reason(root, cwd, program, args, write)
        if reason:
            return reason
    nodes = [arg for arg in args if not arg.startswith("-")][:1]
    if program in ("mkfifo", "mknod") and not allow_control and any(
            _inside(root, places(cwd, arg)[1]) is not None for arg in nodes):
        return _first(map(write, nodes)) or FIFO_REASON     # fix round 1: a FIFO may hold git
    if program in TAR_NAMES and not allow_control:
        reason = _tar_reason(program, args, write)
        if reason:
            return reason
    if program in ("cpio", "ar", "jar"):
        reason = _unpacker_reason(program, args, write)
        if reason:
            return reason
    # #275 item 2: tools that write in place, patches, modes, archives and rename.
    if program in FORMATTERS and not package and not allow_control:
        reason = _formatter_reason(root, cwd, program, args, lost)
        if reason:
            return reason
    if program == "patch":
        return PATCH_REASON
    if program in RENAMERS or program.split(".")[0] in RENAMERS:
        return RENAME_REASON
    if program in ARCHIVES:
        reason = _archive_reason(program, args)
        if reason:
            return reason
    # Review 2, item 7: with no from and to words, mmv reads its pairs from stdin; `;` is one of
    # its patterns.
    words = [arg for arg in args if not arg.startswith("-")]
    if program in MMV_NAMES and (len(words) < 2 or any(
            "#" in arg or ";" in arg or WRITE_PATTERN.search(arg) or _held_word(root, cwd, arg)
            for arg in words)):
        return RENAME_REASON
    if program in MODE_CHANGERS and not allow_control:
        reason = _mode_reason(root, cwd, args, lost)
        if reason:
            return reason
    if program in COMPRESSORS and not allow_control:
        reason = _compress_reason(root, cwd, program, args, lost)
        if reason:
            return reason
    if program in UNPACKERS and not allow_control and any(        # fix round 3, after theirs
            _moves_hook(root, cwd, word, True) for word in _mover_words(args)):
        return HOOK_MOVE_REASON
    if not allow_control and not package:          # #278 item 1, after the rules of its own
        reason = _output_reason(root, cwd, program, args, write, lambda rest: check_words(
            root, cwd, rest, branch, allow_control, env_backup, git_line, lost, tool))
        if reason:
            return reason
    plain = [arg for arg in args if not arg.startswith("-")]
    if program == "watch":
        return WATCH_REASON
    # Fix round 2: under xargs, a command that writes, git or a shell takes its input as words.
    if any(_base(word) == "xargs" for word in lead) and (
            program in XARGS_WRITERS or program.startswith("git-") or program in SHELLS):
        return XARGS_REASON
    if program == "trap" and args and args[0] not in TRAP_ALLOWED:
        return TRAP_REASON
    if program.startswith("git-"):
        return GIT_DASHED_REASON
    if program == "git":
        reason, sub, options = check_git(args, branch)
        reason = reason or _git_tree_reason(root, cwd, sub, options, lost, allow_control)
        if not reason and not allow_control:                              # #278
            reason = _git_more_reason(root, cwd, sub, options, write, lost, branch)
        if reason or sub not in ("rm", "mv"):
            return reason
        return _first(write(arg) for arg in options if not arg.startswith("-"))
    if program in DELETERS:
        return _first(check_delete(root, cwd, arg) or write(arg) for arg in plain)
    # #236 item 7: `npx rimraf@5 .github`, `npx rimraf@5.0.0/x .github`, `@scope/rimraf`.
    plain_name = _base(PACKAGE_VERSION.sub("", program_word))
    if plain_name == "cmake" or plain_name in PLAIN_WRITERS or program == "json":
        return _plain_writer_reason(root, cwd, plain_name if program != "json" else program,
                                    args, write, lost)
    if program == "sort":
        if any(arg.partition("=")[0].startswith("--co") for arg in args):    # review of #236
            return COMMAND_OPTION_REASON
        return _first(map(write, _sort_writes(args)))
    if program == "sed" and _sed_blocked(args):                       # #236 item 8
        return SED_REASON
    if PYTEST_NAME.fullmatch(program):                                # #236 item 9
        reason = _pytest_reason(write, args, lambda path: check_delete(root, cwd, path))
        if reason:
            return reason
    if COVERAGE_NAME.fullmatch(program):          # review of #236: coverage3, coverage-3.12
        reason = _first(map(write, _coverage_writes(args)))
        if reason or args[:1] != ["run"]:
            return reason
        # From -m (a short group with m, or the start of --module: optparse takes it), or (an
        # option's value may come first) the first word that is not an option.
        module = next((at for at, arg in enumerate(args) if (
            arg.startswith("-") and not arg.startswith("--") and "m" in arg)
            or _short_form(arg.partition("=")[0], "--module", 3)), None)
        start = next(
            (at for at, arg in enumerate(args[1:], 1) if not arg.startswith("-") or arg == "-"),
            len(args))
        inner = ["-m", *args[module + 1:]] if module is not None else args[start:]
        return check_words(root, cwd, ["python", *inner], branch, allow_control,
                           env_backup, git_line, lost, tool)
    if program == "find" and FIND_WRITES & set(args):        # #223 item 1, wherever it points
        return FIND_WRITES_REASON
    if program == "mkdir" and lost:
        return _first(write(arg) for arg in plain)
    if program == "mkdir":               # the #221 and #217 item 4 rules hold on any line
        return _first(_new_target_reason(root, arg, allow_control) for arg in plain)
    in_place = any(arg.startswith("--in-place") or re.fullmatch(r"-[a-zA-Z]*i[a-zA-Z.]*", arg)
                   for arg in args)
    if program in WRITERS or (program in ("sed", "perl") and in_place):
        scripts = _script_words(program, args) if program in ("sed", "perl") else set()
        return _first((program == "tee" and _pattern_target(arg))
                      or write(arg, script=at in scripts)
                      for at, arg in enumerate(args) if not arg.startswith("-"))
    link = _link(program, args) if program in COPIERS else _Link()
    if program in COPIERS and (link.folder or link.names):
        reason = _backup_reason(root, cwd, link, env_backup, allow_control)
        if link.recursive and not allow_control:
            reason = reason or _tree_reason(root, cwd, link)
        if not allow_control:
            reason = reason or _pattern_reason(root, cwd, link, args)
        if (link.symbolic or link.hard) and not allow_control:
            reason = reason or _link_folder_reason(root, cwd, link)
        if reason:
            return reason
        # The target, the sources, and each name the call may write (the target, or each name
        # it lands on in a folder).
        destination, sources, landed = _written(link)
        # #221: the target itself (the folder, or the last name) must be readable.
        reason = _new_target_reason(root, destination, allow_control)
        if reason:
            return reason
        # Fix round 1: a source with $, a backtick, a pattern or a brace may land on any name,
        # so not in ., the top of the project, or a folder that holds control files.
        unreadable = next(filter(UNREADABLE_TARGET.search, sources), None)
        if unreadable is not None and not allow_control and (
                posixpath.normpath(destination) == "." or _held(root, cwd, destination)):
            return (f"{unreadable} has $, a backtick, *, ?, [ or {{, so the guard cannot read the "
                    f"name it lands on in {destination}, and that folder {HELD}. Name the file "
                    "itself.")
        if link.hard or link.writes_all:                   # the same file under a second name
            return _first(write(arg, landed=True)
                          for arg in [*link.names, *filter(None, [link.folder]), *landed])
        if link.symbolic:                 # a link to a control file is a way to write it
            reason = _first(check_write(root, base, source, allow_control)
                            for base, source in _link_targets(cwd, link))
            if reason:
                return reason
        return _first(write(name, landed=True) for name in landed)
    if program == "dd":
        return _first(_pattern_target(arg[3:]) or write(arg[3:]) for arg in args
                      if arg.startswith("of="))
    if base == "python" and "-m" in args[:-1]:
        module = args[args.index("-m") + 1:]
        if module[0] == "venv":               # #231 item 6: each folder it makes is written
            return _first(write(arg) for arg in module[1:] if not arg.startswith("-"))
        return check_words(root, cwd, module, branch, allow_control, env_backup, git_line, lost,
                           tool)
    if PUBLISH.get(program) in plain[:3] or (program in ("docker", "podman") and "--push" in args):
        return f"{program} {PUBLISH[program]} publishes outside this machine. A person does that."
    # #334 fix round 5: a program that is no file tool may run a pattern word as a program.
    # Usability patch: the words after `for NAME in` are data, not programs; UP-I1: but not a
    # word outside the project (`~`, `/`, a `..` part) or one that may match claude.
    looped = [arg for arg in args if arg.startswith(("~", "/")) or ".." in arg.split("/")
              or _program_pattern(posixpath.basename(arg))] if program == "for" else args
    pattern = not (tool or program in TOOL_RUNS or base in CLAUDE_RUNNERS
                   or _file_tool(program_word)) and any(map(_program_pattern, looped))
    # #278 item 3. After a tool, each run of words is read by the tool rule already.
    if not _runs_rest_exempt(program, base):
        reason = _runs_rest_reason(root, cwd, program, args, branch, allow_control, lost,
                                   texts_only=tool)
        if reason:
            return reason
    return PATTERN_PATH_REASON if pattern else None


def _union(*groups: list[Path]) -> list[Path]:
    return list(dict.fromkeys(place for group in groups for place in group))


def _operators(signs: str) -> set[str]:
    return {sign.strip("()") for sign in signs.split()}


@dataclass
class _Folders:
    """Where the shell may be while the guard reads a line, one command at a time. More than one
    folder only when the guard cannot be sure."""
    now: list[Path]
    seen: list[Path]                 # every folder the line has been in
    in_list: list[Path] = field(default_factory=list)       # each folder since the last ; or &
    opened: list[list[Path]] = field(default_factory=list)  # the folders before each open (
    depth: int = 0       # open if, while, until, for, select and case parts
    odd: bool = False    # a ) without a (, or a function: a cd in it may run later or never
    lost: bool = False   # there was a folder change the guard cannot follow (#209)

    def read_signs(self, signs: str) -> None:
        """A list ends at `;` or `&`, and then any folder of the list may be the one: after
        `false && cd sub; ...` the shell is where it was. The same after `||`. A subshell
        `( ... )` ends where it began; the guard keeps both."""
        if re.search(r"\(\s*\)", signs):
            self.odd = True
        for sign in signs.split():
            for _ in range(sign.count(")")):
                if self.opened:        # a folder change inside it may not have stayed
                    before = self.opened.pop()
                    self.lost = self.lost or self.now != before
                    self.now = _union(self.now, before)
                else:
                    self.odd = True
            operator = sign.strip("()")
            if operator == "||" or operator.startswith(";") or operator == "&":
                self.now = _union(self.in_list, self.now)
                self.in_list = self.in_list if operator == "||" else []
            self.opened += [list(self.now)] * sign.count("(")

    def change(self, new: list[Path], sure: bool) -> None:
        self.now = new if sure else _union(self.now, new)


def _redirects(words: list[str]) -> tuple[list[str], list[str]]:
    """(each redirect sign with its target, the other words)."""
    taken = {at + step for at, word in enumerate(words[:-1]) if _is_redirect(word)
             for step in (0, 1)}
    return ([word for at, word in enumerate(words) if at in taken],
            [word for at, word in enumerate(words) if at not in taken])


def _unfold(commands: list[tuple[str, list[str]]]) -> list[tuple[str, list[str]]]:
    """The commands, with `function f { ...` read as `f() { ...`. eval is blocked outright
    before this (#229), so no eval text is cut here."""
    found: list[tuple[str, list[str]]] = []
    for signs, words in commands:
        lead, bare, _ = _split_prefixes(words)
        if bare[:1] == ["function"] and len(bare) > 2:
            found += [(signs, lead + bare[:2]), (" ( )", bare[2:])]
            continue
        found.append((signs, words))
    return found


def _decode_escape(found: re.Match[str]) -> str:
    """One ANSI_C_NUMBERS escape as bash decodes it; ValueError when a number names no
    character."""
    octal, hexa, short, long, control, letter = found.groups()
    if control is not None:
        return chr(ord(control.upper()) ^ 0x40) if control != "?" else "\x7f"
    if letter is not None:
        return ANSI_C_LETTERS.get(letter, "\\" + letter)
    number = int(octal, 8) if octal else int(hexa or short or long, 16)
    if octal:
        number &= 0xFF
    if number > 0x10FFFF:
        raise ValueError(number)
    return chr(number)


def _decode_ansi_c(body: str) -> str | None:
    """The text of a $'...' word as bash decodes it, or None when a number names no character."""
    try:
        return ANSI_C_NUMBERS.sub(_decode_escape, body)
    except ValueError:
        return None


def _name_escape(command: str) -> str | None:
    """After the first $' on the line, wherever it sits and with no pairing of quotes, a reason
    when an escape (not a one-letter one) starting at any backslash spells a letter, a digit or
    _, or names no character (#206 fix rounds 2 and 3)."""
    first = command.find("$'")
    if first < 0:
        return None
    # Each backslash on its own (fix round 3): a `\\` in front cannot hide the next escape.
    for at in (found.start() for found in re.finditer(r"\\", command[first:])):
        found = ANSI_C_NUMBERS.match(command, first + at)
        if found is None or found["letter"] is not None:
            continue
        try:
            text = _decode_escape(found)
        except ValueError:
            return UNDECODED_REASON
        if re.fullmatch(r"\w", text, re.ASCII):
            return NAME_ESCAPE_REASON
    return None


def _posix_reason(command: str) -> str | None:
    """POSIXLY_CORRECT named anywhere in the line, in any form, quoted or not (#191), SHELL +
    OPTS or BASHOPTS named, an escape that may hide a name, or posix mode turned on, read after
    each $'...' is decoded and quotes, backslashes and line continuations are taken out (#206 fix
    rounds 1 and 2). A $'...' that cannot be decoded blocks."""
    reason = _name_escape(command)
    if reason:
        return reason
    if "$'" in command and EVAL_WORD.search(command):
        return EVAL_ANSI_C_REASON
    if any(_decode_ansi_c(found[1]) is None for found in ANSI_C.finditer(command)):
        return UNDECODED_REASON
    for plain in _plain_texts(command):
        if POSIXLY_CORRECT in plain:
            return POSIXLY_REASON
        if any(word in plain for word in SHELL_OPTION_WORDS):
            return SHELL_OPTIONS_REASON
        if POSIX_MODE.search(plain) and POSIX_SETTER.search(plain):
            return POSIX_MODE_REASON
    return None


def _plain_texts(command: str) -> list[str]:
    """The line, and the line with each $'...' decoded (one that cannot be decoded left out),
    each with quotes, backslashes and line continuations taken out (#206)."""
    words = [_decode_ansi_c(found[1]) for found in ANSI_C.finditer(command)]
    parts = iter(words)
    return [re.sub(r"\\\n|[\"'\\]", "", text)
            for text in (command, ANSI_C.sub(lambda _: next(parts) or "", command))]


def _line_setting_reason(command: str) -> str | None:
    """On any line, as written and in its plain texts: a name that loads code set with `=` and
    its kin (#231 item 1); SHELL, .SHELLFLAGS or MAKEFILES set (#231 item 8); a ${...@P}, @E, @A
    or @K transform (#233 item 2); a listed name set after a `[` or `${` (#231 item 5)."""
    texts = [command, *_plain_texts(command)]
    for rule, reason in ((SETS_ENV_CODE, ENV_CODE_REASON),
                         (SETS_MAKE_SETTING, MAKE_SETTING_REASON),
                         (TRANSFORM, TRANSFORM_REASON)):
        if any(rule.search(text) for text in texts):
            return reason
    for text in texts:
        opener = LISTED_OPENER.search(text)
        if opener and LISTED_SET.search(text, opener.start()):
            return LISTED_SET_REASON
    return None


def _message_free(command: str) -> str:
    """#236 item 1: a line that is only `git commit` with plain option words and -m or --message
    texts the shell reads as data, with each such text made empty; any other line as it is."""
    start = COMMIT_START.match(command)
    if not start:
        return command
    parts, at = [start[0]], start.end()
    while command[at:].strip(" \t"):
        found = COMMIT_WORD.match(command, at)
        if not found:
            return command
        parts.append(found[0] if found[2] is None else found[0][:found.start(2) - at] + "''")
        at = found.end()
    return "".join(parts)


def _control_word(word: str) -> bool:
    """A word, its value after `=`, or a short option's glued value, that names a control file
    or folder (#231 item 7): read by _control_match from each of its parts on (#236 item 11),
    and a .git or x.git part; a pattern or a longer name that starts with .factory/log too
    (`.factory/logs`, `.factory/log*`)."""
    values = {word, word.partition("=")[2], word[2:] if word[:1] == "-" else ""}
    for value in filter(None, values):
        path = posixpath.normpath(value.lower())
        parts = path.split("/")
        if (any(part.endswith(".git") for part in parts)
                or any(prefix in path for prefix in CONTROL_PREFIXES)
                or any(_control_match("/".join(parts[at:])) for at in range(len(parts)))):
            return True
    return False


def _tool_write_option(word: str) -> bool:
    """A listed write option, a short -w, -i or -o group, or (fix round 1) any option whose name
    starts with --out or holds write, fix or in-place in any case (`--outfile`, `--outDir`)."""
    name = word.partition("=")[0]
    lower = name.lower()
    if lower in NOT_WRITE_OPTIONS:                      # #236 item 3
        return False
    return (name in TOOL_WRITE_OPTIONS or word[:2] in ("-w", "-i", "-o")
            or (name.startswith("-") and (lower.startswith("--out")
                                          or any(part in lower
                                                 for part in ("write", "fix", "in-place")))))


def _tool_write_reason(command: str, commands: list[list[str]]) -> str | None:
    """A run-through tool with a write option after it (`npx prettier --write`), on a line where
    any word names a control file or folder (#231 item 7)."""
    for words in commands:
        bare = _split_prefixes(_redirects(words)[1])[1]
        if not bare or _base(bare[0]) not in TOOL_RUNS:
            continue
        if any(map(_tool_write_option, bare[1:])) and any(map(_control_word, [
                   *_plain_words(command), *(word for each in commands for word in each)])):
            return TOOL_WRITE_REASON
    return None


def _unread_set_word(args: list[str]) -> bool:
    """#227 item 2, fix round 1: a `set` option word with $, a backtick, a quote or a backslash,
    or such a word anywhere after a -o or +o group (each `o` takes a later word: `-oo a "$M"`),
    up to `--`."""
    armed = False
    for arg in args:
        if arg == "--":
            return False
        if UNREAD_COMMAND_SIGNS.search(arg) and (armed or arg[:1] in ("-", "+")):
            return True
        armed = armed or (arg[:1] in ("-", "+") and "o" in arg)
    return False


def _built_name_reason(commands: list[list[str]]) -> str | None:
    """eval in any program place (#229 item 2); env with a later word that has $ or a backtick,
    a setter name part with $, a backtick, a quote or a backslash (#227 item 1); and set with
    such a -o or +o value or option word, and shopt with such a word (#227 item 2). The raw cut
    keeps the quotes and backslashes of each word."""
    for words in commands:
        lead, bare, _ = _split_prefixes(_redirects(words)[1])
        chain = [_base(word) for word in [*lead, *bare[:1]]]
        if "eval" in chain:
            return EVAL_REASON
        rest = [*lead, *bare]
        if "env" in chain and any(re.search(r"[$`]", word)
                                  for word in rest[chain.index("env") + 1:]):
            return BUILT_NAME_REASON
        program, args = _base(bare[0]) if bare else "", bare[1:]
        if program in NAME_SETTERS and any(UNREAD_COMMAND_SIGNS.search(arg.partition("=")[0])
                                           for arg in args):
            return BUILT_NAME_REASON
        if program == "shopt" and any(map(UNREAD_COMMAND_SIGNS.search, args)):
            return UNREAD_OPTION_REASON
        if program == "set" and _unread_set_word(args):
            return UNREAD_OPTION_REASON
    return None


def check_command(root: Path, cwd: Path, command: str, branch: str,
                  allow_control: bool) -> str | None:
    # #227 item 3: a setting in the guard's own environment that changes how the line is read.
    found = next((name for name in (POSIXLY_CORRECT, *SHELL_OPTION_WORDS) if name in os.environ),
                 None)
    if found:
        return f"{found} {GUARD_ENV_REASON}"
    if guard_secrets.token_expansion(command):        # #344: $GH_TOKEN and its kind
        return TOKEN_REASON
    reason = guard_secrets.redirect_reason(cwd, command) or (     # #344: `< .env`, `| xargs cat`
        guard_secrets.runner_reason(cwd, [words for view in (split_commands(command, False),
                                                             split_commands(command, True))
                                          if view for _, words in view]))
    if reason:
        return reason
    if PIPE_TO_SHELL.search(command):
        return "this pipes a download into a shell. Download, check, then run."
    if SETS_PROGRAM_WORD.search(command):       # anywhere in the line, quoted or not (#215)
        return GIT_PROGRAM_REASON
    # #236 item 1: the texts of a plain `git commit -m '...'` are not read by the #231 and #233
    # whole-line rules.
    text = _message_free(command)
    reason = _posix_reason(command) or _line_setting_reason(text)           # #231, #233
    if reason:
        return reason
    if NAMED_HANDLE.search(command):          # #225 item 8: `exec {HOME}>/dev/null`
        return NAMED_HANDLE_REASON
    # With extglob on, `x/@(Makefile)` is a pattern; with it off, `!(cmd)` runs cmd. Check both.
    globbed = _parens_as_patterns(command)
    if globbed != command:
        reason = check_command(root, cwd, globbed, branch, allow_control)
        if reason:
            return reason
    # Each $(...) and `...` is read twice: in place as a subshell, from the folder it runs in,
    # and as one word OUTPUT, so the words of its command after it stay in that command (#211).
    views = [split_commands(command, subshells) for subshells in (True, False)]
    if None in views:
        return UNSURE
    if not allow_control and any(word.partition("=")[0] == SECRET_BASELINE_WORD
                                 for cut in views for _, words in cut or [] for word in words):
        return SECRET_BASELINE_REASON
    try:
        raw = _raw_cut(command)
    except (ValueError, _Unsure):
        return UNSURE
    reason = _marked_reason([words for cut in [*views, raw] for _, words in cut or []])
    if reason:
        return reason
    if any(UNREAD_COMMAND_SIGNS.search(_program_word(words)) for _, words in raw):
        return UNREAD_COMMAND_REASON
    if any(_awk_unread(words) for _, words in raw):          # #225 fix round 1
        return AWK_REASON
    if any(_sed_unread(words) for _, words in raw):          # #236 item 8
        return SED_REASON
    if any(_tool_brace_blocked(words) for _, words in raw):   # #231 fix round 4
        return TOOL_BRACE_REASON
    reason = _built_name_reason([words for cut in [*views, raw] for _, words in cut or []])
    if reason:
        return reason
    # #231 items 1 and 8: a code or make name set without `=` (`read PERL5LIB`, `export SHELL`).
    text_views = views if text == command else [split_commands(text, s) for s in (True, False)]
    cut_words = [word for view in text_views for _, words in view or [] for word in words]
    for name, why, setters in ((ENV_CODE_NAME, ENV_CODE_REASON, SETS_WITHOUT_EQUALS),
                               (MAKE_SETTING_NAME, MAKE_SETTING_REASON, SETS_WITHOUT_EQUALS),
                               (PROMPT_NAME, ENV_CODE_REASON,
                                SETS_WITHOUT_EQUALS - {"export", "readonly"})):
        if any(_named_after_setter(found, [name], setters)
               for found in (cut_words, RAW_WORD.findall(text))):
            return why
    reason = _tool_write_reason(command, [words for view in views for _, words in view or []])
    if reason:
        return reason
    unfolded = [_unfold(view or []) for view in views]
    reason, git_line = _git_line_reason(command, unfolded)
    if reason:
        return reason
    reason, aliased = _alias_reason(command, unfolded)
    if reason:
        return reason
    reason = _builtin_reason(command, unfolded)
    if reason:
        return reason
    for subshells, commands in ((True, views[0]), (False, views[1])):
        if not subshells and commands == views[0]:       # no $(...): one view is enough
            break
        reason = _check_commands(root, cwd, command, unfolded[not subshells], branch,
                                 allow_control, git_line, aliased)
        if reason:
            return reason
    return None


def _check_commands(root: Path, cwd: Path, command: str,
                    commands: list[tuple[str, list[str]]], branch: str,
                    allow_control: bool, git_line: bool = False,
                    aliased: bool = False) -> str | None:
    """The commands of one view of the line, in order, with the folders the shell may be in.
    On a line that names an alias, any word may be a cd: the folder is not known (#213)."""
    where = _Folders([cwd], [cwd], lost=aliased)
    made: set[Path] = set()      # folders that this command line makes with mkdir
    named = changed = False      # a cd into a named folder; a command that may change folders
    # A cd, pushd, popd or env -C to anything but a plain relative path, or to a folder outside
    # the project, or an unreadable command word, before git (#217, #221 fix round 1). A line
    # that starts outside the project starts away too.
    away = _inside(root, cwd) is None
    # The suffix or the kind of backup may come from the environment, set anywhere in the line.
    env_backup = bool(BACKUP_SETTINGS.search(command) or BACKUP_SETTINGS.search(
        " ".join(os.environ)))
    # A line that names CDPATH or cdable_vars may send a cd somewhere else than the name says.
    cdpath = "CDPATH" in command or "cdable_vars" in command
    git_before = False
    # Fix round 1, blunt: a line that puts any command in the background (`&`, also at the
    # end) may run git while a later check reads the refs: every git command on it blocks.
    background = (any(re.search(r"(?<![&|>])&(?![&>])", signs) for signs, _ in commands)
                  or re.search(r"(?<![&|>])&\s*(?:$|[)}])", command) is not None)
    for at, (signs, words) in enumerate(commands):
        redirects, plain = _redirects(words)
        lead, bare, env_folder = _split_prefixes(plain)
        # A { } group runs in this shell, but in a subshell when it is piped or put in the
        # background: the guard reads it as ( ), and keeps the folders from before it too.
        where.read_signs(signs + " " + " ".join({"{": "(", "}": ")"}.get(word, "")
                                                for word in lead))
        program = (bare or [""])[0]
        if program == UNREAD_WRAPPER:
            return WRAPPER_REASON
        if program == UNREADABLE:
            return ("this has an env -S text the guard cannot read (${...}, \\, # or an open "
                    "quote), so it cannot check what it runs.")
        # `$C sub` with C=cd, `` `echo cd` sub ``: the folder is lost from here (fix round 2).
        # `env $'A=1' ls`, `$X=1 ls`: env or bash may read it as an assignment (#206 fix 1).
        if "$" in program and "=" in program:
            return ODD_ASSIGNMENT_REASON
        # #223 item 3: `$(echo cd)`, `` `echo ls` ``, with or without words after it.
        if program.startswith(OUTPUT):
            return OUTPUT_WORD_REASON
        # #223 fix round 1: a command word with $ or a backtick, an eval text's too.
        reason = _marked_reason([words])            # an eval text's too (fix rounds 2, 3)
        if reason:
            return reason
        if re.search(r"[$`]", program):
            return UNREAD_COMMAND_REASON
        # #223 item 2: on a git line, a command word the guard cannot read may be git.
        if git_line and UNREADABLE_PROGRAM.search(program) and program not in READABLE_SIGNS:
            return UNREAD_GIT_REASON
        # #225 fix rounds 3 and 4: a program word with a pattern, on any line and in every view,
        # may be any runner; also right after a `)` (`echo $(date) [info]` blocks, accepted).
        if UNREADABLE_PROGRAM.search(program) and program not in READABLE_SIGNS:
            return PATTERN_PROGRAM_REASON
        where.depth += sum(word in OPENS for word in lead) + (program in OPENS)
        where.depth = max(where.depth - (program in CLOSES), 0)
        here, env_lost, sure = where.now, False, True
        if env_folder is not None:             # env -C DIR runs the command in DIR (#209)
            if _up_after_name(env_folder):
                return f"env -C {env_folder} {UNKNOWN_PARENT}"
            # sudo -D is a cd through another program, never followed for sure (#212).
            env_lost = (LOST_TARGET.search(env_folder) is not None
                        or UNKNOWN_FOLDER.search(env_folder) is not None
                        or any(_base(word) == "sudo" for word in lead))
            # As for cd: a folder that is not there yet may be made, or made a link, by a
            # command the guard does not read; then the old folder counts too.
            new = [places(folder, env_folder)[1] for folder in where.now]
            sure = all(os.path.isdir(folder) or folder in made for folder in new)
            here = where.seen if env_lost else new if sure else _union(where.now, new)
        # #217 item 5: a cd, pushd or env -C to an absolute path, ~ or an unsure folder before
        # a git word: another repository there may choose the config git reads.
        away = away or (env_folder is not None and (
            env_lost or not sure or not _plain_folder(env_folder)
            or any(_inside(root, folder) is None for folder in here)))
        if away and any(_git_word(word) for word in words):
            return GIT_AWAY_REASON
        # An unreadable command word may be a cd: a later git counts as away. (A $(...) command
        # word, a here-string word too, is blocked above: #223.)
        away = away or (UNREADABLE_PROGRAM.search(program) is not None
                        and program not in READABLE_SIGNS)
        up = next((word for word in [*redirects, *lead, *bare]
                   if ".." in re.split(r"[/=]", word)), None)
        if up is not None and not allow_control and (where.lost or env_lost):
            return (f"{up}: this line changes folder in a way the guard cannot follow (cd -, "
                    "~+, ~-, a variable, env -C, an alias, or a cd inside if, while or eval, "
                    "in a pipe or after ||), so it cannot tell where .. leads. Write the path "
                    "from the project folder.")
        named_here = named or (env_folder is not None and _up_after_name(env_folder + "/.."))
        if named_here and changed and up is not None and not allow_control:
            return (f"{up}: this line goes into a folder and also runs a command that may turn a "
                    "folder into a link, so the guard cannot tell where .. leads.")
        # #278 item 2: a move to another commit after another git command on the line.
        if _base(program) == "git":
            if background and not allow_control:
                return GIT_BACKGROUND_REASON
            if git_before and not allow_control and _git_move(*check_git(bare[1:], branch)[1:]):
                return GIT_MOVE_LINE_REASON
            git_before = True
        # The shell opens a redirect in its own folder, before env -C runs the command.
        reason = (_first(check_words(root, folder, redirects, branch, allow_control, env_backup,
                                     lost=where.lost)
                         for folder in where.now)
                  or _first(check_words(root, folder, plain, branch, allow_control, env_backup,
                                        git_line, where.lost or env_lost)
                            for folder in here))
        if reason:
            return reason
        # #217 item 3: a shell -c text is read as its own line, from each folder it may run in.
        text = _shell_text(plain)
        # A `..` part in the text is blocked too, to block the brief's row; it adds no
        # protection beyond it, as the text is read from the real folder below.
        if text is not None and (text == SHELL_BLOCKED or any(
                ".." in re.split(r"[/=]", word) for word in text.split())):
            return SHELL_TEXT_REASON
        if text is not None and (where.lost or env_lost):
            return SHELL_MOVED_REASON
        if text is not None:
            reason = _first(check_command(root, folder, text, branch, allow_control)
                            for folder in here)
            if reason:
                return reason
        changed = changed or program not in KEEPS_FOLDERS
        if words[0] == "mkdir":
            made |= {places(folder, word)[1] for folder in where.now for word in words[1:]
                     if not word.startswith("-")}
        target = next((word for word in bare[1:] if word == "-" or not word.startswith("-")),
                      None)
        # A cd the guard cannot be sure runs, or stays: inside if, while, a function or a pipe,
        # after ||, in the background, through another program (`env cd`), or in an eval text.
        after = commands[at + 1][0] if at + 1 < len(commands) else ""
        names = {_base(word) for word in lead}
        # A cd with a $(...) word: the guard reads the $(...) after the cd, but it runs before.
        follow = not (where.depth or where.odd or OTHER_PROGRAM & names
                      or any(OUTPUT in word for word in words)
                      or _operators(signs) & {"||", "|", "|&"}
                      or _operators(after) & {"|", "|&", "&"})
        # A cd alone goes home; a target with $, a backtick or a pattern is not known (#212).
        # So is the folder after an env -C or sudo -D the guard cannot follow.
        where.lost = where.lost or env_lost
        if program in CHANGE_FOLDER | {"popd"}:
            named = named or target is None or _up_after_name(target + "/..")
            # The cd's own folder is unsure, or it goes to /, ~ or back (#217 item 5).
            away = (away or not follow or not _plain_folder(target)
                    or _goes_back(program, target))
            where.lost = (where.lost or not follow or (program == "cd" and target is None)
                          or LOST_TARGET.search(target or "") is not None)
        if _goes_back(program, target):        # an earlier folder, but which one is not known
            rest = target.partition("/")[2] if target and UNKNOWN_FOLDER.match(target) else ""
            where.now = _union(where.seen, [places(f, rest)[1] for f in where.seen if rest])
            where.lost = True
        elif program in CHANGE_FOLDER and target is not None:
            if _up_after_name(target):
                return f"cd {target} {UNKNOWN_PARENT}"
            # Later paths are read from the new folder. If that folder is not there, the
            # change may fail and the command goes on in the old one: then both count.
            # A folder that is not there may be found through CDPATH or cdable_vars.
            new = [places(folder, target)[1] for folder in where.now]
            there = all(os.path.isdir(f) or f in made for f in new)
            where.lost = where.lost or not there or cdpath
            away = (away or not there or cdpath      # or a link that leads out of the project
                    or any(_inside(root, folder) is None for folder in new))
            where.change(new, follow and there)
        where.in_list = _union(where.in_list, where.now)
        where.seen = _union(where.seen, where.now)
    return None


def _plain_folder(target: str | None) -> bool:
    """A cd target the guard reads for sure (#221 fix round 1): a relative path with no `..`
    part and no `$`, backtick, pattern, brace or `~`."""
    return (target is not None and target != "-" and not target.startswith("/")
            and "~" not in target and ".." not in target.split("/")
            and UNREADABLE_TARGET.search(target) is None)


def _goes_back(program: str, target: str | None) -> bool:
    """`popd`, `cd -`, `cd ~-`, `cd ~+/..`, `cd $OLDPWD`, `pushd` alone and `pushd +1` go to a
    folder that the shell remembers. The guard does not keep that list."""
    if program == "popd" or (program == "pushd" and target is None):
        return True
    if program not in CHANGE_FOLDER or target is None:
        return False
    numbered = program == "pushd" and re.fullmatch(r"[+-]\d+", target) is not None
    return target == "-" or UNKNOWN_FOLDER.search(target) is not None or numbered


# #334: approve in chat. Adding `ready-for-factory` or `spec-approved` to an issue or a pull
# request is a person's approval. A plain gh command that adds one gets the answer "ask": the
# guard exits ASK_CODE and prints ASK_MARK and a question, and the hook turns that into a
# permission prompt, or blocks where no prompt is sure (factory/scripts/hook_core.py). Every
# form the guard cannot read for sure is blocked. Fix round 1: removing a hold label, and
# changing or deleting an approval or a hold label, are asked the same way; a label created or
# renamed to an approval name is blocked. Removing an approval label, and adding any other
# label, stay as they were.
APPROVAL_LABELS = ("ready-for-factory", "spec-approved")
# #347: an override of the spec review is a person's comment; the rules (also for a body from a
# file or a substitution, final review I1) are in guard_override.py.
# The labels that stop or slow the factory (factory/scripts/labels.sh): removing one lets work
# go ahead without the person. `judgment` no longer keeps an issue out of `make next` (#414), but
# it still decides the level a task runs at, so it stays guarded with them.
HOLD_LABELS = ("judgment", "spec-first", "blocked", "needs-person", "factory-hold")
GUARDED_LABELS = APPROVAL_LABELS + HOLD_LABELS
ASK_CODE = 3
ASK_MARK = "ask: "
APPROVE_ON_GITHUB = ("Only a person approves: set the label on GitHub yourself (open the issue "
                     "or pull request, then Labels).")
_ASKS: list[str] = []           # the questions of the last decide(), for main
APPROVAL_UNREAD = re.compile(r"[$`*?\[\]{}~\\\0]")
GH_PLACEHOLDER = re.compile(r"\{(?:owner|repo|branch)\}")
GH_SETTING = re.compile(r"(?<![A-Za-z0-9_])GH_[A-Za-z0-9_]")
SPLIT_SIGNS = re.compile(r"[$`*?\[{]")         # a word with one may become more words
QUOTED_OUTPUT = "$__quoted_output__"     # a $(...) or `...` inside double quotes: one word
# gh's own commands (gh 2.102) with their other names, and its help topics. Any other first
# word is an alias or an extension, which the guard cannot read. Fix round 1: no `co`, which
# is only an alias in gh's config.yml.
GH_COMMANDS = frozenset({
    "agent-task", "agent-tasks", "agent", "agents", "alias", "api", "attestation", "at", "auth",
    "browse", "cache", "codespace", "cs", "completion", "config", "copilot", "discussion",
    "extension", "extensions", "ext", "gist", "gpg-key", "help", "issue", "label", "licenses",
    "org", "pr", "preview", "project", "release", "repo", "ruleset", "rs", "run", "search",
    "secret", "skill", "skills", "ssh-key", "status", "variable", "version", "workflow"})
# Fix round 1: the actions of `gh issue`, `gh pr` and `gh label` (gh 2.102), each other name
# mapped to gh's own (gh's ALIASES sections). An action not here is blocked when it has a label.
GH_ACTIONS = {
    "issue": {name: name for name in (
        "create", "list", "status", "close", "comment", "delete", "develop", "edit", "lock",
        "pin", "reopen", "transfer", "unlock", "unpin", "view")} | {"new": "create",
                                                                     "ls": "list"},
    "pr": {name: name for name in (
        "create", "list", "status", "checkout", "checks", "close", "comment", "diff", "edit",
        "lock", "merge", "ready", "reopen", "revert", "review", "unlock", "update-branch",
        "view")} | {"new": "create", "ls": "list", "co": "checkout"},
    "label": {name: name for name in ("clone", "create", "delete", "edit", "list")}
    | {"ls": "list"}}
# The option words of `gh issue|pr edit|create`, `gh label` and `gh api` that take no value.
GH_BOOL_LONG = frozenset({
    "--remove-milestone", "--remove-parent", "--remove-type", "--editor", "--web", "--draft",
    "--dry-run", "--fill", "--fill-first", "--fill-verbose", "--no-maintainer-edit", "--help",
    "--include", "--paginate", "--silent", "--slurp", "--verbose", "--allow-escape-sequences",
    "--force", "--yes"})
GH_BOOL_SHORT = {"edit": "h", "create": "defwh", "api": "ih", "label": "fhy"}
GH_API_VALUE_LONG = frozenset({
    "--method", "--field", "--raw-field", "--header", "--hostname", "--input", "--jq",
    "--template", "--preview", "--cache"})
GH_API_SHORT = {"X": "--method", "F": "--field", "f": "--raw-field", "H": "--header",
                "q": "--jq", "t": "--template", "p": "--preview"}
# A repository as gh takes it ([HOST/]OWNER/REPO), and an issue or pull request as the question
# may show it: a number, an address, or (a pull request) a branch name. Fix round 1 (M2).
REPO_SHAPE = re.compile(r"(?:[\w.-]+/)?[\w.-]+/[\w.-]+")
TARGET_SHAPE = re.compile(r"#?\d+|https?://[\w.-]+(?::\d+)?/[\w.-]+/[\w.-]+/(?:issues|pull)/\d+"
                          r"(?:[/#?][\w./#?=&-]*)?")
BRANCH_SHAPE = re.compile(r"[\w./+-]+")
NO_REMOTE = " in this folder's repository (no GitHub remote found)"
# An API path (after the host, `api/v3`, doubled slashes and the query): the repository part,
# by name or by numeric ID, and the rest. Fix round 1 (C2).
API_REPO = re.compile(r"(?:repos/(?P<owner>[^/]+)/(?P<name>[^/]+)|repositories/(?P<id>[^/]+))"
                      r"(?:/(?P<rest>.*))?")
LABEL_ENDPOINT = re.compile(
    r"issues(?:/[^/]+(?:/labels(?:/.*)?)?)?|labels(?:/.*)?|pulls(?:/.*)?", re.IGNORECASE)
ISSUE_ENDPOINT = re.compile(r"issues(?:/(?P<item>\d+)(?P<sub>/labels(?:/(?P<label>[^/]+))?)?)?",
                            re.IGNORECASE)
LABELS_ENDPOINT = re.compile(r"labels(?:/(?P<label>[^/]+))?", re.IGNORECASE)
API_HOST = re.compile(r"api\.github\.com|/api/v3(?:/|$)|/api/graphql", re.IGNORECASE)
# A git remote's address: https, ssh or scp-like (git@host:owner/repo.git).
REMOTE_URL = re.compile(r"(?:[a-z][a-z0-9+.-]*://)?(?:[^@/\s]+@)?(?P<host>[\w.-]+)(?::\d+)?"
                        r"[:/](?P<owner>[\w.-]+)/(?P<name>[\w.-]+?)(?:\.git)?/?", re.IGNORECASE)
# Programs that only show or search text: a word with an approval label or the API's address is
# data to them.
TEXT_READERS = frozenset({"grep", "egrep", "fgrep", "rg", "ag", "ack", "git", "echo", "printf",
                          "cat", "less", "head", "tail", "wc", "ls", "which"})
# curl and wget options that send data or read options from a file, as the start of the long
# name (curl's --expand-<name> too) and as short letters. Fix round 1 (M1): every spelling.
CURL_SENDS = ("--data", "--json", "--form", "--upload", "--request", "--config", "--url-query",
              "--variable", "--next", "--post", "--put")
WGET_SENDS = ("--post", "--method", "--body", "--execute", "--config", "--input")
# A Claude Code run inside the agent's command (fix round 2, A9): blocked unless it is one of the
# read-only forms the starter itself uses (cc_compat.py runs `claude --version`). Its flags
# that load plugins, hooks, settings, agents or MCP servers keep changing, so no flag list.
CLAUDE_PROGRAMS = ("claude", "claude-code")
CLAUDE_PACKAGE = "@anthropic-ai/claude-code"
CLAUDE_READ_ONLY = (["--version"], ["-v"], ["--help"], ["-h"])
# Programs that run a package or a script given as a word: `npx claude`, `node .../cli.js`,
# and (fix round 3) `npm exec|x`, `uv run`, `uvx`, `pipx run`, `pnpm|yarn dlx`, `corepack`.
CLAUDE_RUNNERS = frozenset({"npx", "bunx", "pnpx", "pnpm", "yarn", "bun", "deno", "node",
                            "nodejs", "npm", "uv", "uvx", "pipx", "corepack"})


def _approval_reason(detail: str) -> str:
    return (f"this may add an approval label (ready-for-factory or spec-approved), or remove "
            f"a hold label, in a way the guard cannot read for sure: {detail}. To approve in "
            f"chat, the agent runs the plain command, `gh issue edit <number> --add-label "
            f"<label>`, and you are asked. {APPROVE_ON_GITHUB}")


APPROVAL_UNREAD_REASON = _approval_reason(
    "a label, an issue number, a repository or an option word has $, a backtick, a pattern, ~ "
    "or a backslash, or a value without quotes that the shell may split into more words")
SHAPE_REASON = _approval_reason(
    "the repository is not written as OWNER/REPO or HOST/OWNER/REPO, or the issue is not a "
    "number or an issue address (the question you are asked must name them plainly)")
GH_THROUGH_REASON = _approval_reason(
    "gh runs through another program or has words in front of it (a setting, env, timeout, "
    "xargs and the like). Write the gh command alone")
GH_UNKNOWN_REASON = (
    "gh extensions and aliases are blocked: the guard cannot read what they run, and one may "
    "add an approval label (ready-for-factory or spec-approved) with no prompt. Run the gh "
    "command it stands for, written out.")
GH_ACTION_REASON = _approval_reason("this action of gh issue, gh pr or gh label is not one the "
                                    "guard knows")
GH_ALIAS_REASON = _approval_reason(
    "gh alias set, gh alias import, gh extension exec and gh config set of a program (editor, "
    "pager, browser) make or run a command the guard does not see")
GH_PROGRAM_SETTINGS = frozenset({"editor", "pager", "browser"})
GH_RECOVER_REASON = _approval_reason("--recover reads the labels from a file")
GH_INPUT_REASON = _approval_reason(
    "the request comes from a file, from standard input, or has a value or a path the guard "
    "cannot read")
GH_GRAPHQL_REASON = _approval_reason("a GraphQL change of labels names them by ID, not by name")
GH_RENAME_REASON = _approval_reason(
    "it creates a label with an approval name, renames a label to one, or sets an approval "
    "label through a GitHub API call that is not an issue's labels. Create the labels with "
    "factory/scripts/labels.sh")
GH_SETTING_REASON = _approval_reason("a GH_ setting on the line changes what gh does")
SHELL_APPROVAL_REASON = _approval_reason("a shell text runs it")
OTHER_API_REASON = _approval_reason(
    "a program other than gh sends a request to the GitHub API. Use gh, so the guard can read "
    "the request")
APPROVAL_WORD_REASON = _approval_reason(
    "a word holds an approval or a hold label together with gh, a label or the API, where no gh "
    "command reads it (a text another program may run)")


NESTED_CLAUDE_REASON = (
    "a nested Claude Code session could answer the guard's prompts: a person starts it. Only "
    "`claude --version` and `claude --help` run inside the agent's commands.")


@dataclass
class _QuoteReader(_Reader):
    """_Reader that marks a $(...) or `...` inside double quotes as QUOTED_OUTPUT: the shell
    keeps its output as one word. One without quotes stays OUTPUT: it may become many words."""
    in_double: bool = False

    def double(self, at: int) -> tuple[str, int]:
        before, self.in_double = self.in_double, True
        try:
            return super().double(at)
        finally:
            self.in_double = before

    def substitution(self, at: int) -> tuple[str, int]:
        quoted, self.in_double = self.in_double, False
        try:
            piece, end = super().substitution(at)
        finally:
            self.in_double = quoted
        return (QUOTED_OUTPUT if quoted else piece), end


def _quote_cut(command: str) -> list[tuple[str, list[str]]]:
    """The commands of split_commands(command, False), with each word as written (quotes kept,
    QUOTED_OUTPUT for a substitution in double quotes)."""
    def render(read_bodies: bool) -> tuple[str, bool]:
        reader = _QuoteReader(command, False)
        text = reader.part(0, "")[0]
        return MARK.sub(lambda mark: " ; " + _render(reader.bodies[int(mark[1])], False,
                                                     True)[0] + " ; " if read_bodies else " ",
                        text), bool(reader.bodies)
    text, bodies = render(False)
    if bodies and not _only_data_readers(_render(command, True, False)[0]):
        text = render(True)[0]
    return _cut_tokens(_raw_tokens(text.replace("\n", " ; ")), raw=True)


def _one_word(raw: str) -> bool:
    """The shell keeps this word as one word: no $, backtick or pattern outside quotes."""
    text, quote, at = raw.replace(QUOTED_OUTPUT, "").replace("[]", ""), "", 0
    while at < len(text):
        sign = text[at]
        if quote:
            quote = "" if sign == quote else quote
        elif sign in "'\"":
            quote = sign
        elif sign == "\\":
            at += 1
        elif sign in "$`*?[{":
            return False
        at += 1
    return True


def _fold(name: str) -> str:
    """A label name as gh and GitHub compare it, or wider (fix round 1, C3): NFKC, then full
    case folding, which holds Go's simple folds too (U+017F to s, the Kelvin sign to k), and no
    spaces around it."""
    folded = unicodedata.normalize("NFKC", unicodedata.normalize("NFKC", name).casefold())
    return folded.strip()


def _label_values(value: str | None, names: tuple[str, ...] = APPROVAL_LABELS
                  ) -> tuple[bool, list[str]]:
    """(the value is unreadable, the labels of `names` in a comma list of labels). gh reads the
    list as CSV, so quotes are dropped too."""
    if value is None:
        return False, []
    if APPROVAL_UNREAD.search(value):
        return True, []
    given = {_fold(part.replace('"', "")) for part in value.split(",")}
    return False, [name for name in names if name in given]


def _in_text(text: str, names: tuple[str, ...] = APPROVAL_LABELS) -> list[str]:
    """The labels of `names` anywhere in a text, folded."""
    folded = _fold(text)
    return [name for name in names if name in folded]


def _joined(names: list[str]) -> str:
    return " and ".join(names)


def _shown(targets: list[str]) -> str:
    return (", ".join(f"#{target.lstrip('#')}" if target.lstrip("#").isdigit() else target
                      for target in targets) or "the pull request of this branch")


def _approval_question(labels: list[str], targets: list[str], where: str,
                       new: str | None) -> str:
    """`where`: " in OWNER/REPO" or the words for the folder's repository."""
    names = [name for name in APPROVAL_LABELS if name in labels]
    adds = (f"(adds the label {names[0]})" if len(names) == 1
            else f"(adds the labels {_joined(names)})")
    factory, spec = "ready-for-factory" in names, "spec-approved" in names
    if new:
        what = ("is already approved for the factory and has an approved spec" if factory and spec
                else "is already approved for the factory" if factory
                else "already has an approved spec")
        return f"Create a new {new}{where} that {what} {adds}?"
    shown = _shown(targets)
    if factory and spec:
        return f"Approve {shown}{where} for the factory and approve its spec {adds}?"
    if factory:
        return f"Approve {shown}{where} for the factory {adds}?"
    return f"Approve the spec of {shown}{where} {adds}?"


def _hold_question(holds: list[str], targets: list[str], where: str) -> str:
    # `judgment` decides the level of a task but holds nothing back (#414, #419): not a hold label.
    kind = ("the label" if "judgment" in holds else "the hold label") if len(holds) == 1 \
        else ("the labels" if "judgment" in holds else "the hold labels")
    return f"Remove {kind} {_joined(holds)} from {_shown(targets)}{where}?"


def _remote_repo(url: str) -> str | None:
    found = REMOTE_URL.fullmatch(url.strip())
    if not found:
        return None
    host = found["host"].lower()
    name = f"{found['owner']}/{found['name']}"
    return name if host in ("github.com", "www.github.com") else f"{host}/{name}"


def _gh_remotes(cwd: Path) -> tuple[dict[str, str], list[tuple[str, str]]]:
    """The folder's GitHub remotes as gh reads them: ({remote: repository}, [(remote, the value
    `gh repo set-default` left in remote.<name>.gh-resolved)])."""
    code, out = _git_out(cwd, "config", "--get-regexp", r"^remote\..*\.(url|gh-resolved)$")
    remotes: dict[str, str] = {}
    chosen: list[tuple[str, str]] = []
    for line in out.splitlines() if code == 0 else []:
        key, _, value = line.partition(" ")
        found = re.fullmatch(r"remote\.(.+)\.(url|gh-resolved)", key)
        if not found:
            continue
        if found[2] == "url":
            repo = _remote_repo(value)
            if repo and found[1] not in remotes:
                remotes[found[1]] = repo
        else:
            chosen.append((found[1], value.strip()))
    return remotes, chosen


def _folder_repo(cwd: Path) -> str:
    """Fix round 1 (A12): the words for the repository gh uses in this folder, from the git
    remotes as the guard reads them: the one `gh repo set-default` chose, the only GitHub
    remote, or all of them."""
    given = os.environ.get("GH_REPO", "")
    if given:               # fix round 2: gh takes GH_REPO before the remotes
        return f" in {given}" if REPO_SHAPE.fullmatch(given) else ""
    remotes, chosen = _gh_remotes(cwd)
    for remote, value in chosen:
        if value == "base" and remote in remotes:
            return f" in {remotes[remote]}"
        if REPO_SHAPE.fullmatch(value):
            return f" in {value}"
    repos = sorted(set(remotes.values()))
    if len(repos) == 1:
        return f" in {repos[0]}"
    if repos:
        return f" in the repository gh picks for this folder (one of {', '.join(repos)})"
    return NO_REMOTE


def _gh_action(words: list[str]) -> int | None:
    """The place of the first word after `gh <group>` that is no option (`-R` and `--repo`
    take a value)."""
    at = 0
    while at < len(words):
        if words[at] in ("-R", "--repo"):
            at += 2
        elif words[at].startswith("-"):
            at += 1
        else:
            return at
    return None


def _gh_options(words: list[str], whole: list[bool], bools: str,
                value: Callable[[str, str | None, bool], None]) -> tuple[bool, list[str], bool]:
    """Walk the words of a gh command (no action word): `value(name, given, one word)` for each
    option with a value. (an option name is unreadable, the other words, --recover is there)."""
    targets: list[str] = []
    unread = recover = False
    at = 0
    while at < len(words):
        word, whole_word = words[at], whole[at]
        following = words[at + 1] if at + 1 < len(words) else None
        following_whole = whole[at + 1] if at + 1 < len(words) else True
        if word.startswith("--") and len(word) > 2:
            name, equals, inline = word.partition("=")
            unread = unread or bool(APPROVAL_UNREAD.search(name))
            recover = recover or name == "--recover"
            if equals:
                value(name, inline, whole_word)
                at += 1
            elif name in GH_BOOL_LONG:
                at += 1
            else:
                value(name, following, following_whole)
                at += 2
        elif word.startswith("-") and len(word) > 1 and word != "--":
            letters, at = word[1:], at + 1
            for place, letter in enumerate(letters):
                if letter in bools:
                    continue
                if APPROVAL_UNREAD.search(letter):
                    unread = True
                    break
                rest = letters[place + 1:]
                rest = rest[1:] if rest.startswith("=") else rest
                if rest:
                    value("-" + letter, rest, whole_word)
                else:
                    value("-" + letter, following, following_whole)
                    at += 1
                break
        else:
            if word != "--":
                targets.append(word)
            at += 1
    return unread, targets, recover


def _gh_edit(group: str, action: str, words: list[str], whole: list[bool], here: str
             ) -> tuple[str | None, list[str]]:
    """`gh issue|pr edit|create` (`words`: the words after `gh`, but the action word)."""
    adding = ("--add-label",) if action == "edit" else ("--label", "-l")
    removing = ("--remove-label",) if action == "edit" else ()
    adds: list[str | None] = []
    removes: list[str | None] = []
    repos: list[str | None] = []
    hidden = [False]

    def value(name: str, given: str | None, one_word: bool) -> None:
        if name in adding:
            adds.append(given)
        elif name in removing:
            removes.append(given)
        elif name in ("--repo", "-R"):
            repos.append(given)
            hidden[0] = hidden[0] or given is None or bool(APPROVAL_UNREAD.search(given))
        elif given is not None and APPROVAL_UNREAD.search(given) and not one_word:
            hidden[0] = True

    unread, targets, recover = _gh_options(words, whole, GH_BOOL_SHORT[action], value)
    if recover:
        return GH_RECOVER_REASON, []
    unread = unread or hidden[0] or any(APPROVAL_UNREAD.search(word) for word in targets)
    # A label value an unknown option word took (the second walk below) is no target.
    taken = {words[at + 1] for at, word in enumerate(words[:-1])
             if word in adding or word in removing}
    targets = [word for word in targets if word not in taken]
    # Also each label option where an option the guard reads wrong may have taken it as its
    # value: then the guard asks where gh would not change the label, never the other way.
    for at, word in enumerate(words):
        following = words[at + 1] if at + 1 < len(words) else None
        name, equals, inline = word.partition("=")
        if name in adding or name in removing:
            (adds if name in adding else removes).append(inline if equals else following)
    found: list[str] = []
    holds: list[str] = []
    for given in adds:
        hide, names = _label_values(given)
        unread, found = unread or hide, found + [name for name in names if name not in found]
    for given in removes:
        hide, names = _label_values(given, HOLD_LABELS)
        unread, holds = unread or hide, holds + [name for name in names if name not in holds]
    if unread:
        return APPROVAL_UNREAD_REASON, []
    if not found and not holds:
        return None, []
    shapes = TARGET_SHAPE if group == "issue" else BRANCH_SHAPE
    if (any(given is None or not REPO_SHAPE.fullmatch(given) for given in repos)
            or not all(shapes.fullmatch(target) or TARGET_SHAPE.fullmatch(target)
                       for target in targets)):
        return SHAPE_REASON, []
    # An address names its own repository (gh takes it from there).
    named = sorted({_remote_repo(target.split("/issues/")[0].split("/pull/")[0])
                    or "" for target in targets if "://" in target})
    where = (f" in {named[0]}" if len(named) == 1 else f" in {', '.join(named)}" if named
             else f" in {repos[-1]}" if repos else here)
    asks = []
    if found:
        new = None if action == "edit" else ("issue" if group == "issue" else "pull request")
        asks.append(_approval_question(found, targets, where, new))
    if holds:
        asks.append(_hold_question(holds, targets, where))
    return None, asks


def _gh_label(action: str, words: list[str], whole: list[bool], here: str
              ) -> tuple[str | None, list[str]]:
    """Fix round 1 (A7, C2): `gh label create|edit|delete`. Creating a label with an approval
    name, or renaming one to it, is blocked; changing or deleting an approval or a hold label
    is asked."""
    renames: list[str | None] = []
    repos: list[str | None] = []
    hidden = [False]

    def value(name: str, given: str | None, one_word: bool) -> None:
        if name in ("--name", "-n"):
            renames.append(given)
        elif name in ("--repo", "-R"):
            repos.append(given)
        if given is None or APPROVAL_UNREAD.search(given) and not one_word:
            hidden[0] = True

    unread, names, _ = _gh_options(words, whole, GH_BOOL_SHORT["label"], value)
    labelled = [_label_values(word, GUARDED_LABELS) for word in names]
    unread = unread or hidden[0] or any(hide for hide, _ in labelled)
    guarded = [name for _, found in labelled for name in found]
    for given in renames + (names if action == "create" else []):
        hide, found = _label_values(given)
        unread = unread or hide
        if found:
            return GH_RENAME_REASON, []
    if unread:
        return APPROVAL_UNREAD_REASON, []
    if action == "create" or not guarded:
        return None, []
    if any(given is None or not REPO_SHAPE.fullmatch(given) for given in repos):
        return SHAPE_REASON, []
    where = f" in {repos[-1]}" if repos else here
    label = guarded[0]
    if action == "delete":
        return None, [f"Delete the label {label}{where}? It comes off every issue and pull "
                      f"request."]
    return None, [f"Change the label {label}{where} (its name, color or description)?"]


def _api_path(endpoint: str) -> str:
    """The path of a `gh api` endpoint: no scheme and host, no `api/v3`, no query, no doubled
    or outer slashes (fix round 1, C2)."""
    path = re.sub(r"^https?://[^/]*", "", endpoint, flags=re.IGNORECASE)
    path = path.partition("?")[0].partition("#")[0]
    path = re.sub(r"/+", "/", path).strip("/")
    return re.sub(r"^api/v3(?:/|$)", "", path, flags=re.IGNORECASE)


def _api_fields(words: list[str], whole: list[bool]
                ) -> tuple[str | None, str | None, list[tuple[str, str | None, bool]], bool, bool]:
    """(method, endpoint, fields as (option, key=value, one word), --input, an unknown option
    or a second endpoint) of the words after `gh api`."""
    method: str | None = None
    endpoint: str | None = None
    fields: list[tuple[str, str | None, bool]] = []
    from_input = unsure = False
    at = 0
    while at < len(words):
        word = words[at]
        following = words[at + 1] if at + 1 < len(words) else None
        one = whole[at + 1] if at + 1 < len(words) else True
        name, given, step = word, None, 1
        if word.startswith("--") and len(word) > 2:
            name, equals, inline = word.partition("=")
            if name in GH_BOOL_LONG:
                at += 1
                continue
            if name not in GH_API_VALUE_LONG:
                unsure = True
            given, one, step = (inline, whole[at], 1) if equals else (following, one, 2)
        elif word.startswith("-") and len(word) > 1 and word != "--":
            letters = word[1:].lstrip(GH_BOOL_SHORT["api"])
            if not letters:
                at += 1
                continue
            name = GH_API_SHORT.get(letters[0], "")
            unsure = unsure or not name
            rest = letters[1:]
            rest = rest[1:] if rest.startswith("=") else rest
            given, one, step = (rest, whole[at], 1) if rest else (following, one, 2)
        else:
            if endpoint is None:
                endpoint = word
            else:
                unsure = True
            at += 1
            continue
        if name == "--method":
            method = given
        elif name in ("--field", "--raw-field"):
            fields.append((name, given, one))
        elif name == "--input":
            from_input = True
        at += step
    return method, endpoint, fields, from_input, unsure


def _gh_api(words: list[str], whole: list[bool], here: str) -> tuple[str | None, list[str]]:
    """`gh api` (`words`: the words after `api`). Fix round 1 (C2): any path to the labels of an
    issue or a repository, by name or ID, is read the same; a write to a path the guard cannot
    place that names a label is blocked."""
    method, endpoint, fields, from_input, unsure = _api_fields(words, whole)
    method_unread = method is not None and bool(APPROVAL_UNREAD.search(method))
    verb = (method or "").upper()
    if _status_write(endpoint, method, verb, fields, from_input, unsure):
        return STATUS_REASON, []
    writes = (method_unread or (verb not in ("GET", "HEAD") if method else bool(fields))
              or from_input)
    if not writes:
        return None, []
    verb = verb or "POST"
    path = _api_path(endpoint or "")
    path_unread = (unsure or endpoint is None
                   or bool(APPROVAL_UNREAD.search(GH_PLACEHOLDER.sub("x", path))))
    texts = [given or "" for _, given, _ in fields]
    keys = [_fold(text.partition("=")[0]) for text in texts]
    # A value with $ or a backtick, a word the shell may split, -F key=@file or @- (a file or
    # standard input), or a key that is not a plain name.
    field_unread = from_input or any(
        given is None or not one or re.search(r"[$`\0]", given) is not None
        or (name == "--field" and given.partition("=")[2].startswith("@"))
        or re.fullmatch(r"[\w.\-\[\]]+", given.partition("=")[0]) is None
        for name, given, one in fields)
    approvals = [name for name in APPROVAL_LABELS if any(_in_text(text, (name,)) for text in texts)]
    named = approvals or any(_in_text(text, HOLD_LABELS) or "label" in key
                             for text, key in zip(texts, keys, strict=True))
    folded_path = _fold(urllib.parse.unquote(path))
    if folded_path == "graphql" or folded_path.endswith("/graphql"):
        joined = " ".join(_fold(text) for text in texts)
        if field_unread:
            return GH_INPUT_REASON, []
        if "mutation" in joined and "label" in joined:
            return GH_GRAPHQL_REASON, []
        return None, []
    if path_unread or method_unread:
        if field_unread or named or "label" in folded_path or any(
                "label" in _fold(text) or "mutation" in _fold(text) for text in texts):
            return GH_INPUT_REASON, []
        return None, []
    place = API_REPO.fullmatch(path)
    rest = (place["rest"] or "") if place else ""
    head, _, last = path.rpartition("/")
    last = urllib.parse.unquote(last)
    plain = (place is not None and "%" not in head and "/" not in last
             and not re.search(r"(?:^|/)\.\.?(?:/|$)", f"{head}/{last}")
             and (place["id"] is None or place["id"].isdigit()))
    if not plain:
        # Fix round 1: a path the guard cannot place fails closed when it may touch labels.
        if field_unread or named or "label" in folded_path or _in_text(folded_path,
                                                                       GUARDED_LABELS):
            return GH_INPUT_REASON, []
        return None, []
    if not LABEL_ENDPOINT.fullmatch(rest):
        # A path near the labels (`issues/40/labelz`) or a labels field: fail closed.
        if "label" in folded_path or any("label" in key for key in keys):
            return GH_INPUT_REASON, []
        return None, []
    if field_unread:
        return GH_INPUT_REASON, []
    assert place is not None
    if place["id"] is not None:
        where = f" in the repository with ID {place['id']}"
    elif GH_PLACEHOLDER.search(f"{place['owner']}/{place['name']}"):
        where = here
    elif REPO_SHAPE.fullmatch(f"{place['owner']}/{place['name']}"):
        where = f" in {place['owner']}/{place['name']}"
    else:
        return SHAPE_REASON, []
    return _api_labels(verb, rest, texts, keys, approvals, where)


STATUS_REASON = (
    "this posts a commit status, such as factory/spec-review. A status is posted by CI or by a "
    "person's own make spec-review, never by the agent: the person runs it in a terminal of "
    "their own")
STATUS_PATH = re.compile(r"(?:^|/)statuses(?:/|$)")


def _status_write(endpoint: str | None, method: str | None, verb: str,
                  fields: list[tuple[str, str | None, bool]], from_input: bool,
                  unsure: bool) -> bool:
    """#365: a `gh api` write to a `statuses/` path: -X or --method other than GET or HEAD, or
    any -f, -F, --field, --raw-field or --input (with -X GET too). A path the guard cannot read
    ($, a backtick, a pattern) with a `context` field counts as one."""
    sends = bool(method and verb not in ("GET", "HEAD")) or bool(fields) or from_input
    if not sends:
        return False
    path = _fold(urllib.parse.unquote(_api_path(endpoint or "")))
    if STATUS_PATH.search(path):
        return True
    unread = (unsure or endpoint is None
              or bool(APPROVAL_UNREAD.search(GH_PLACEHOLDER.sub("x", path))))
    keys = [_fold((given or "").partition("=")[0]) for _, given, _ in fields]
    return unread and (from_input or "context" in keys or "status" in path)


def _api_labels(verb: str, rest: str, texts: list[str], keys: list[str], approvals: list[str],
                where: str) -> tuple[str | None, list[str]]:
    """The answer to a readable write to an issue's or a repository's labels."""
    issue, labels = ISSUE_ENDPOINT.fullmatch(rest), LABELS_ENDPOINT.fullmatch(rest)
    asks: list[str] = []
    if issue and issue["item"] is None and verb == "POST":
        if approvals:
            asks.append(_approval_question(approvals, [], where, "issue"))
        return None, asks
    if issue and issue["item"] is not None:
        targets = [issue["item"]]
        if issue["sub"] is None and verb == "PATCH":
            if approvals:
                asks.append(_approval_question(approvals, targets, where, None))
            elif any(key.startswith("labels") for key in keys):
                asks.append(f"Set the labels of {_shown(targets)}{where}? This may remove a hold "
                            f"label such as blocked, or the label judgment.")
            return None, asks
        if (issue["sub"] is not None and issue["label"] is None
                and not (approvals and verb not in ("POST", "PUT"))):
            if verb in ("POST", "PUT") and approvals:
                asks.append(_approval_question(approvals, targets, where, None))
            if verb == "PUT":
                asks.append(f"Replace the labels of {_shown(targets)}{where}? This may remove a "
                            f"hold label such as blocked, or the label judgment.")
            elif verb == "DELETE":
                asks.append(f"Remove every label from {_shown(targets)}{where}? This removes "
                            f"any hold label such as blocked, or the label judgment.")
            if asks or verb in ("POST", "DELETE"):
                return None, asks
        if issue["label"] is not None and verb == "DELETE" and not approvals:
            holds = _label_values(urllib.parse.unquote(issue["label"]), HOLD_LABELS)[1]
            return None, [_hold_question(holds, targets, where)] if holds else []
    if labels and not approvals:
        name = urllib.parse.unquote(labels["label"] or "")
        guarded = _label_values(name, GUARDED_LABELS)[1] if labels["label"] else []
        if guarded and verb in ("PATCH", "DELETE"):
            if verb == "DELETE":
                return None, [f"Delete the label {guarded[0]}{where}? It comes off every issue "
                              f"and pull request."]
            return None, [f"Change the label {guarded[0]}{where} (its name, color or "
                          f"description)?"]
        return None, []
    if not approvals:
        return None, []
    return GH_RENAME_REASON, []


def _gh_without(words: list[str], whole: list[bool], places: list[int]
                ) -> tuple[list[str], list[bool]]:
    """gh's words and their wholeness without the command words at `places`."""
    kept = [at for at in range(len(words)) if at not in places]
    return [words[at] for at in kept], [whole[at] for at in kept]


def _gh_approval(words: list[str], whole: list[bool], program: bool, here: str = NO_REMOTE
                 ) -> tuple[str | None, list[str]]:
    """The words after a gh: (a reason to block, the questions to ask). `program`: gh is the
    command word; otherwise it is a word another program may run, read only for labels.
    `here`: the words for the folder's repository, for the question."""
    places = guard_secrets.gh_commands(words)      # #344 fix round 1 (C1): `gh -R o/r issue`
    if not places:
        return None, []
    group = words[places[0]]
    if APPROVAL_UNREAD.search(group):
        return (GH_UNKNOWN_REASON if program else None), []
    if group not in GH_COMMANDS:
        return (GH_UNKNOWN_REASON if program else None), []
    if group == "api":
        return _gh_api(*_gh_without(words, whole, places[:1]), here)
    if len(places) < 2:
        return None, []
    action = words[places[1]]
    rest, rest_whole = _gh_without(words, whole, places[:2])
    if APPROVAL_UNREAD.search(action):
        return (APPROVAL_UNREAD_REASON if group in ("issue", "pr", "label", "alias") or
                group.startswith("ext") else None), []
    if group == "alias" and action in ("set", "import"):
        return GH_ALIAS_REASON, []
    if group == "config" and action == "set" and any(
            word in GH_PROGRAM_SETTINGS or APPROVAL_UNREAD.search(word) for word in rest):
        return GH_ALIAS_REASON, []
    if group in ("extension", "extensions", "ext") and action == "exec":
        return GH_ALIAS_REASON, []
    if group not in GH_ACTIONS:
        return None, []
    known = GH_ACTIONS[group].get(action)
    if known is None:
        # Fix round 1 (C1): an action the guard does not know, with a label in it.
        if any("label" in _fold(word) or _in_text(word, GUARDED_LABELS) for word in rest):
            return GH_ACTION_REASON, []
        return None, []
    if group == "label":
        if known in ("create", "edit", "delete"):
            return _gh_label(known, rest, rest_whole, here)
        return None, []
    if known in ("edit", "create"):
        return _gh_edit(group, known, rest, rest_whole, here)
    return None, []


ADMIN_MERGE_REASON = (
    "gh pr merge --admin merges past the repository's rules, as the person whose login gh uses. "
    "Merge without --admin, or ask a person (#340: until the agent has a GitHub identity of its "
    "own, the guard stops this).")
REPO_SETTINGS_REASON = (
    "this changes a repository's settings or who has access (gh repo edit, delete, rename, "
    "archive, create or fork, a deploy or SSH key, gh secret, gh variable, gh ruleset, gh "
    "workflow disable or enable, or a gh api write to the repository itself, its protection, "
    "rulesets, collaborators, teams, hooks, keys, secrets, variables, Actions permissions, "
    "workflows, environments, Pages or security alerts, to an organization or user, or a merge "
    "or a branch write through the API: merge with gh pr merge, push with git push). "
    "That is a person's step: ask a person (#340: until the agent has a GitHub identity of its "
    "own, the guard stops this). A gh api call that only reads (GET) passes.")
# gh actions that change a repository's settings or access, by group (gh 2.102). Every action of
# `gh ruleset` counts: the lane's rule, and a later gh may add writes there.
GH_SETTINGS_ACTIONS = {
    "repo": {"edit", "delete", "rename", "archive", "unarchive", "create", "new", "fork"},
    "workflow": {"disable", "enable"},
    "secret": {"set", "delete", "remove"}, "variable": {"set", "delete", "remove"},
    "ssh-key": {"add", "delete"}, "gpg-key": {"add", "delete"}}
GH_SETTINGS_GROUPS = {"ruleset", "rs"}
# The parts after `repos/OWNER/REPO` (or `repositories/ID`) of the API that hold settings or
# access. An empty part is the repository itself (PATCH changes it, DELETE removes it).
SETTINGS_REST = re.compile(
    r"(?:branches/[^/]+/(?:protection|rename)(?:/.*)?|rulesets(?:/.*)?|collaborators(?:/.*)?"
    r"|invitations(?:/.*)?|teams(?:/.*)?|hooks(?:/.*)?|keys(?:/.*)?"
    r"|actions/(?:secrets|variables|permissions|runners|oidc)(?:/.*)?"
    r"|(?:dependabot|codespaces)/secrets(?:/.*)?|environments(?:/.*)?|pages(?:/.*)?|transfer"
    r"|topics|vulnerability-alerts|automated-security-fixes|private-vulnerability-reporting"
    r"|autolinks(?:/.*)?|properties(?:/.*)?|interaction-limits"
    # Fix round 1 (I1, I2): a merge or a write of a branch, its files or a tag; the gate's
    # workflow turned off; the security alerts and scans; the Actions cache.
    r"|pulls/[^/]+/merge|merges|git/refs(?:/.*)?|contents(?:/.*)?|tags/protection(?:/.*)?"
    r"|actions/workflows/[^/]+/(?:disable|enable)|actions/caches?(?:/.*)?"
    r"|code-scanning(?:/.*)?|secret-scanning(?:/.*)?|dependabot/alerts(?:/.*)?)?",
    re.IGNORECASE)
SETTINGS_FIRST = frozenset({"branches", "rulesets", "collaborators", "invitations", "teams",
                            "hooks", "keys", "actions", "dependabot", "codespaces",
                            "environments", "pages", "transfer", "topics", "vulnerability-alerts",
                            "automated-security-fixes", "private-vulnerability-reporting",
                            "autolinks", "properties", "interaction-limits", "merges", "git",
                            "contents", "tags", "code-scanning", "secret-scanning"})
ACCOUNT_PATH = re.compile(r"(?:orgs|organizations|user|users|enterprises|teams)(?:/.*)?",
                          re.IGNORECASE)
SETTINGS_MUTATION = re.compile(
    r"(?:update|archive|unarchive|delete|create|transfer|add|remove|set|enable|disable|clone)"
    r"\w*(?:repository|repositories|ruleset|branchprotection|protectionrule|environment"
    r"|deploykey|collaborator|team|secret|webhook|visibility|pages)"
    r"|mergepullrequest|enablepullrequestautomerge|mergebranch|(?:create|update|delete)refs?\b"
    r"|createcommitonbranch", re.IGNORECASE)


def _settings_path(path: str) -> bool:
    """Does a write to this API path (after _api_path) change settings or access? A path with a
    part the guard cannot read counts, unless its readable start already places it under a part
    of a repository that holds none (`repos/o/r/issues/$N/comments`)."""
    found = APPROVAL_UNREAD.search(GH_PLACEHOLDER.sub("x", path))
    if found:
        start = GH_PLACEHOLDER.sub("x", path)[:found.start()]
        placed = re.match(r"(?:repos/[^/]+/[^/]+|repositories/\d+)/([^/]+)/", start,
                          re.IGNORECASE)
        return (placed is None or placed[1].casefold() in SETTINGS_FIRST
                or re.search(r"/merge(?:$|[/?#])", path, re.IGNORECASE) is not None)
    path = posixpath.normpath("/" + urllib.parse.unquote(path)).strip("/")
    if ACCOUNT_PATH.fullmatch(path):
        return True
    place = API_REPO.fullmatch(path)
    return place is not None and SETTINGS_REST.fullmatch(place["rest"] or "") is not None


def _gh_identity_reason(args: list[str]) -> str | None:
    """#340: the gh commands that merge past the rules or change settings or access, which the
    agent does not run with the person's login. `args`: the words after gh."""
    places = guard_secrets.gh_commands(args)       # fix round 1 (C1): `gh -R o/r repo delete`
    if not places:
        return None
    group = args[places[0]].casefold()
    if group in GH_SETTINGS_GROUPS:
        return REPO_SETTINGS_REASON
    if group == "api":
        rest = _gh_without(args, [True] * len(args), places[:1])[0]
        method, endpoint, fields, from_input, unsure = _api_fields(rest, [True] * len(rest))
        method_unread = method is not None and bool(APPROVAL_UNREAD.search(method))
        verb = (method or "").upper()
        writes = (method_unread or (verb not in ("GET", "HEAD") if method else bool(fields))
                  or from_input)
        if not writes:
            return None
        path = _api_path(endpoint or "")
        if path.casefold().endswith("graphql"):
            texts = " ".join(given or "" for _, given, _ in fields)
            unread = from_input or any(given is None or given.partition("=")[2].startswith("@")
                                       for name, given, _ in fields if name == "--field")
            return REPO_SETTINGS_REASON if unread or SETTINGS_MUTATION.search(texts) else None
        if unsure or endpoint is None or method_unread or _settings_path(path):
            return REPO_SETTINGS_REASON
        return None
    if len(places) < 2:
        return None
    action = args[places[1]]
    if group == "pr" and GH_ACTIONS["pr"].get(action) == "merge" and any(
            arg == "--admin" or arg.startswith("--admin=") for arg in args):
        return ADMIN_MERGE_REASON
    if action in GH_SETTINGS_ACTIONS.get(group, ()):
        return REPO_SETTINGS_REASON
    if group == "repo" and action == "deploy-key" and any(
            args[at] in ("add", "delete") for at in places[2:]):
        return REPO_SETTINGS_REASON
    return None


# #442: gh writes to GitHub only on the project's origin; gh pr create only from the current
# branch. The origin is read from the project root, not from the folder gh runs in.
GH_WRITE_REASON = ("gh {what} may write only to this project's origin, {origin}. This names "
                   "{given} (with --repo, -R, GH_REPO or an address). Leave it out, or name "
                   "{origin}.")
GH_NO_ORIGIN_REASON = ("gh {what} may write only to this project's origin, and the guard finds "
                       "no origin on GitHub for this project. Add a GitHub origin first.")
GH_FOLDER_REASON = ("gh {what} with no --repo writes to the repository of the folder it runs in, "
                    "and there {why}, not this project's origin {origin}. Add --repo {origin}, or "
                    "run it from the project.")
PR_HEAD_REASON = ("gh pr create may open a pull request only from the current branch, {branch}. "
                  "--head names {given}: another branch, or a branch of another owner "
                  "(owner:branch). Leave --head out.")
PR_BASE_REASON = ("gh pr create --base takes a branch of this repository only, and {given} has a "
                  "repository part (owner:branch). Name the branch alone.")
GH_PREFIX_REASON = ("GH_HOST or GH_CONFIG_DIR in front of a gh command that writes may point gh "
                    "at another host or other settings. Leave it out.")
SET_DEFAULT_REASON = ("gh repo set-default {given} makes gh write there by default, not to this "
                      "project's origin {origin}. Leave the default as it is.")
GH_OUTSIDE_REASON = ("gh {what} writes outside this project's repository (a gist, a project board "
                     "or a codespace), so the guard blocks it. Only list and view pass.")
API_WRITE_REASON = ("gh api may write only to this project's origin, {origin} "
                    "(repos/{origin}/...). This call sends data (a method other than GET or HEAD, "
                    "-f, -F, --field, --raw-field or --input) to {given}. A plain read passes.")
GRAPHQL_WRITE_REASON = ("gh api graphql with a mutation, or with a query the guard cannot read "
                        "(from a file, --input or a variable), may write to any repository, so it "
                        "is blocked. Use gh's own commands, or gh api on repos/OWNER/REPO of the "
                        "origin.")
GH_TARGET_REASON = ("GH_REPO and GH_HOST choose the repository gh works on. Set them only right "
                    "in front of gh (`GH_REPO=owner/repo gh ...`), so the guard can read them.")
GH_TARGET_NAMES = frozenset({"gh_repo", "gh_host"})
# The actions that only read, of the gh groups that work on one repository. Any other action of
# these groups writes (or may: a later gh may add one), so it is pinned to the origin.
GH_READ_ACTIONS = {
    "issue": {"list", "ls", "view", "status"},
    "pr": {"list", "ls", "view", "status", "checks", "diff", "checkout", "co"},
    "release": {"list", "ls", "view", "download", "verify", "verify-asset"},
    "label": {"list", "ls"},
    "repo": {"view", "list", "ls", "clone", "gitignore", "license"},
    "run": {"list", "ls", "view", "watch", "download"},
    "workflow": {"list", "ls", "view"},
    "cache": {"list", "ls"},
    "discussion": {"list", "ls", "view"},
    **{name: {"list", "ls", "view"} for name in ("agent-task", "agent-tasks", "agent", "agents")}}
# Groups that write outside the repository: only these actions pass.
GH_OUTSIDE_READS = {
    "gist": {"list", "ls", "view", "clone"},
    "project": {"list", "ls", "view", "item-list", "field-list"},
    "codespace": {"list", "ls", "view"}, "cs": {"list", "ls", "view"}}
GH_TARGET_LONG = {"--repo": "repo", "--branch-repo": "repo", "--head": "head", "--base": "base"}


# #436: in a make next build, make next pushes and opens the pull request after the person's yes.
BUILD_PUSH_REASON = ("In a make next build, make next pushes and opens the pull request after you "
                     "say yes; the AI does not push.")
GIT_PUSHES = frozenset({"push", "send-pack", "http-push"})


def _in_build(root: Path) -> bool:
    """A make next build worktree holds its task file, `.factory/next/issue-<n>.md`
    (next_task.py's TASK_DIR)."""
    folder = root / ".factory" / "next"
    try:
        return any(re.fullmatch(r"issue-\d+\.md", path.name) for path in folder.iterdir())
    except OSError:
        return False


def _build_push_reason(root: Path, program: str, args: list[str], gh: bool) -> str | None:
    """#436: in a build worktree, no git push in any form (a git alias for one too), no gh pr
    create, and no gh api write that opens a pull request."""
    if program.casefold() == "git":
        sub, rest, settings = guard_secrets.git_parts(args)
        if sub is None:
            return None
        sub = sub.casefold()
        words = {word.casefold() for word in rest}
        # A sub command the shell makes (`git $x`, `git $(echo push)`), and the other ways git
        # pushes: `git subtree push`, `git p4 submit`, with options before them (`-P a push`).
        if (re.search(r"[$`]", sub) or (sub == "subtree" and "push" in words)
                or (sub == "p4" and "submit" in words)) and _in_build(root):
            return BUILD_PUSH_REASON
        aliases = [value for setting in settings
                   for name, _, value in [setting.partition("=")]
                   if name.casefold() == f"alias.{sub}"]
        code, alias = _git_out(root, "config", "--get", f"alias.{sub}")
        aliases += [alias] if code == 0 else []
        pushes = sub in GIT_PUSHES or any(
            re.search(r"(?<![\w-])(?:push|send-pack|http-push)(?![\w-])", each, re.IGNORECASE)
            for each in aliases)
        if pushes and _in_build(root):
            return BUILD_PUSH_REASON
        return None
    if not gh:
        return None
    places = guard_secrets.gh_commands(args)
    words = [args[at].casefold() for at in places]
    opens = words[:1] == ["pr"] and len(words) > 1 and GH_ACTIONS["pr"].get(words[1]) == "create"
    if words[:1] == ["api"]:
        rest = _gh_without(args, [True] * len(args), places[:1])[0]
        method, endpoint, fields, from_input, _ = _api_fields(rest, [True] * len(rest))
        writes = ((method is not None and method.upper() not in ("GET", "HEAD")) or fields
                  or from_input)
        path = urllib.parse.unquote(_api_path(endpoint or "")).casefold()
        opens = bool(writes) and (re.search(r"(?:^|/)pulls/?$", path) is not None
                                  or (path == "graphql" and _graphql_writes(fields, from_input)))
    return BUILD_PUSH_REASON if opens and _in_build(root) else None


def _gh_target_name(name: str) -> bool:
    return name.casefold() in GH_TARGET_NAMES


def _repo_key(value: str | None) -> str | None:
    """A repository as gh takes it (OWNER/REPO, HOST/OWNER/REPO or an address), in one spelling
    to compare: lower case, without github.com. None: the guard cannot read it."""
    value = (value or "").strip()
    if REPO_SHAPE.fullmatch(value):
        parts = value.split("/")
        if len(parts) == 3 and parts[0].lower() in ("github.com", "www.github.com"):
            parts = parts[1:]
        return "/".join(parts).lower()
    found = _remote_repo(value) if ("://" in value or "@" in value) else None
    return found.lower() if found else None


def _shown_value(value: str | None) -> str:
    return "no value" if value is None else value or "an empty value"


def _origin(root: Path) -> str | None:
    found = _gh_remotes(root)[0].get("origin")
    return found.lower() if found else None


def _folder_reason(what: str, origin: str, cwd: Path, lost: bool) -> str | None:
    """With no --repo and no GH_REPO, gh writes to the repository it picks in the folder it runs
    in: the one `gh repo set-default` chose, or else one of the GitHub remotes (a fork clone may
    have its parent as `upstream`). The guard must know the folder, and each of them must be the
    project's origin."""
    if lost:
        return GH_FOLDER_REASON.format(what=what, origin=origin,
                                       why="the guard cannot tell which folder that is")
    remotes, chosen = _gh_remotes(cwd)
    if chosen:
        targets = [(remotes.get(remote) if value == "base" else _repo_key(value)) or value
                   for remote, value in chosen]
        why = "gh repo set-default chose {}"
    else:
        targets = list(remotes.values())
        why = "the GitHub remotes are {}"
    if not targets:
        return GH_FOLDER_REASON.format(what=what, origin=origin, why="is no GitHub remote")
    others = sorted({target.lower() for target in targets} - {origin})
    if others or remotes.get("origin", "").lower() != origin:
        shown = ", ".join(sorted({target.lower() for target in targets}))
        return GH_FOLDER_REASON.format(what=what, origin=origin, why=why.format(shown))
    return None


def _gh_values(rest: list[str], bools: str, pr_create: bool
               ) -> tuple[dict[str, list[str | None]], list[str]]:
    """The --repo (and --branch-repo), --head and --base values of a gh command (`rest`: its
    words but the group and the action), and its other words. --head and --base count for
    gh pr create only."""
    found: dict[str, list[str | None]] = {"repo": [], "head": [], "base": []}
    shorts = {"R": "repo", **({"H": "head", "B": "base"} if pr_create else {})}

    def kind(name: str) -> str | None:
        if name.startswith("--"):
            # gh takes no shortened option, but a later one may: `--rep` counts as --repo.
            hit = next((each for long, each in GH_TARGET_LONG.items()
                        if name == long or (len(name) >= 4 and long.startswith(name))), None)
            return hit if hit == "repo" or pr_create else None
        return shorts.get(name[1:2]) if len(name) == 2 else None

    def value(name: str, given: str | None, _one_word: bool) -> None:
        hit = kind(name)
        if hit:
            found[hit].append(given)

    _, targets, _ = _gh_options(rest, [True] * len(rest), bools, value)
    # Also each such option where an option the guard reads wrong may have taken it as its value,
    # and each short letter in a group (`-cR x`): the guard blocks where gh would not, never the
    # other way.
    for at, word in enumerate(rest):
        following = rest[at + 1] if at + 1 < len(rest) else None
        if word.startswith("--"):
            name, equals, inline = word.partition("=")
            hit = kind(name)
            if hit:
                found[hit].append(inline if equals else following)
        elif word.startswith("-") and len(word) > 1:
            for place, letter in enumerate(word[1:], 2):
                if letter in shorts:
                    glued = word[place:].removeprefix("=")
                    found[shorts[letter]].append(glued or following)
    return found, targets


def _gh_target_reason(root: Path, cwd: Path, lead: list[str], args: list[str],
                      lost: bool) -> str | None:
    """#442: a gh command that writes to GitHub writes only to the project's origin (by
    --repo, -R, GH_REPO in front of gh or in the session, an address, or the default gh picks in
    the folder it runs in); gh pr create only from the current branch and with a --base that
    names no repository; gists, project boards and codespaces are not written at all."""
    places = guard_secrets.gh_commands(args)
    if not places:
        return None
    group = args[places[0]].casefold()
    action = args[places[1]].casefold() if len(places) > 1 else ""
    settings = [word.partition("=") for word in lead if ASSIGNMENT.fullmatch(word)]
    origin = _origin(root)
    if group in GH_OUTSIDE_READS:
        return (GH_OUTSIDE_REASON.format(what=f"{group} {action}")
                if action and action not in GH_OUTSIDE_READS[group] else None)
    if group == "api":
        reason = _gh_api_target_reason(root, cwd, args, places, settings, lost)
    elif group == "repo" and action == "set-default":
        start = places[1] + 1
        words = [word for word in args[start:] if word != "--"]
        named = [word for word in words if not word.startswith("-")]
        given = next((word for word in named if _repo_key(word) != origin or origin is None),
                     None)
        return given and SET_DEFAULT_REASON.format(given=given, origin=origin or "(none)")
    elif group not in GH_READ_ACTIONS or not action or action in GH_READ_ACTIONS[group]:
        return None
    else:
        reason = _gh_write_reason(root, cwd, group, action, args, places, settings, lost)
    if reason and any(name.casefold() in ("gh_host", "gh_config_dir") for name, _, _ in settings):
        return GH_PREFIX_REASON
    return reason


def _gh_write_reason(root: Path, cwd: Path, group: str, action: str, args: list[str],
                     places: list[int], settings: list[tuple[str, str, str]],
                     lost: bool) -> str | None:
    what = f"{group} {GH_ACTIONS.get(group, {}).get(action, action)}"
    origin = _origin(root)
    if origin is None:
        return GH_NO_ORIGIN_REASON.format(what=what)
    if any(name.casefold() in ("gh_host", "gh_config_dir") for name, _, _ in settings):
        return GH_PREFIX_REASON
    pr_create = group == "pr" and GH_ACTIONS["pr"].get(action) == "create"
    rest = _gh_without(args, [True] * len(args), places[:2])[0]
    bools = GH_BOOL_SHORT["create"] if pr_create else ""
    found, targets = _gh_values(rest, bools, pr_create)

    def other(given: str | None) -> str | None:
        if _repo_key(given) != origin:
            return GH_WRITE_REASON.format(what=what, origin=origin, given=_shown_value(given))
        return None

    # An address names its own repository; so does the repository of `gh issue transfer`.
    urls = [word.split("/issues/")[0].split("/pull/")[0].split("/releases/")[0]
            for word in targets if "://" in word or word.lower().startswith("github.com/")]
    named = urls + ([word for word in targets if "/" in word and word not in urls]
                    if group == "issue" and action == "transfer" else [])
    in_front = [given for name, _, given in settings if name.casefold() == "gh_repo"]
    session = os.environ.get("GH_REPO")
    repos = found["repo"] + in_front + named
    reason = _first(map(other, repos))
    if reason:
        return reason
    if not found["repo"] and not in_front:
        if session is not None:
            reason = other(session)
        elif not urls:
            reason = _folder_reason(what, origin, cwd, lost)
        if reason:
            return reason
    if found["head"]:
        code, branch = _git_out(cwd, "branch", "--show-current")
        branch = branch if code == 0 else ""
        for given in found["head"]:
            if not branch or given != branch:
                return PR_HEAD_REASON.format(
                    branch=branch or "(none: no branch is checked out)", given=_shown_value(given))
    for given in found["base"]:
        if given is None or ":" in given:
            return PR_BASE_REASON.format(given=_shown_value(given))
    return None


def _graphql_writes(fields: list[tuple[str, str | None, bool]], from_input: bool) -> bool:
    """A GraphQL call that may write: a mutation, or a query the guard cannot read (from a file,
    --input, a `$`, a backtick or a backslash)."""
    return from_input or any(given is None or "mutation" in given.casefold()
                             or given.partition("=")[2].startswith("@")
                             or re.search(r"[$`\\]", given) is not None
                             for _, given, _ in fields)


def _gh_api_target_reason(root: Path, cwd: Path, args: list[str], places: list[int],
                          settings: list[tuple[str, str, str]], lost: bool) -> str | None:
    """`gh api` that sends data (a method other than GET or HEAD, or any field or --input) only
    to repos/<origin>/..., or to repos/{owner}/{repo}/... where gh picks the origin; a GraphQL
    call only when the guard reads its query and it holds no mutation."""
    rest = _gh_without(args, [True] * len(args), places[:1])[0]
    method, endpoint, fields, from_input, _ = _api_fields(rest, [True] * len(rest))
    verb = (method or "").upper()
    path = _api_path(endpoint or "")
    moved = any(name.casefold() in ("gh_host", "gh_config_dir") for name, _, _ in settings)
    if path.casefold() == "graphql" and moved:
        return GH_PREFIX_REASON          # review 2: no other host for GraphQL, read or write
    if not ((method is not None and verb not in ("GET", "HEAD")) or fields or from_input):
        return None
    if moved:
        return GH_PREFIX_REASON
    if path.casefold() == "graphql":
        return GRAPHQL_WRITE_REASON if _graphql_writes(fields, from_input) else None
    if STATUS_PATH.search(_fold(urllib.parse.unquote(path))):
        return STATUS_REASON           # #365: a commit status, wherever it goes
    origin = _origin(root)
    if origin is None:
        return GH_NO_ORIGIN_REASON.format(what="api")
    host = re.match(r"https?://([^/]*)", endpoint or "", re.IGNORECASE)
    if any(word == "--hostname" or word.startswith("--hostname=") for word in rest) or (
            host and host[1].lower() not in ("api.github.com", "github.com")):
        return API_WRITE_REASON.format(origin=origin, given="another host")
    path = urllib.parse.unquote(path)
    place = API_REPO.fullmatch(path)
    owner, name = (place["owner"], place["name"]) if place and place["owner"] else ("", "")
    if (owner, name) == ("{owner}", "{repo}"):
        in_front = [given for key, _, given in settings if key.casefold() == "gh_repo"]
        session = (in_front or [os.environ.get("GH_REPO")])[-1]
        if session is not None:
            return None if _repo_key(session) == origin else API_WRITE_REASON.format(
                origin=origin, given=session)
        return _folder_reason("api", origin, cwd, lost)
    if f"{owner}/{name}".lower() == origin and ".." not in path.split("/"):
        return None
    return API_WRITE_REASON.format(origin=origin, given=path or "an endpoint it cannot read")


def _sends(program: str, words: list[str], whole: list[bool]) -> bool:
    """curl or wget with an option that sends data or reads options from a file, in any
    spelling, or a word the shell may split into options."""
    sends = CURL_SENDS if program == "curl" else WGET_SENDS
    letters = "XdFTK:" if program == "curl" else "ei"
    reads = ("GET", "HEAD")
    skip = False
    for at, (word, one) in enumerate(zip(words, whole, strict=True)):
        following = words[at + 1] if at + 1 < len(words) else ""
        if skip:
            skip = False
            continue
        if not one:
            return True
        # Fix rounds 2 and 3: curl's -X GET or HEAD reads, as gh api does, in each spelling
        # (`-X GET`, `-XGET`, `-sXGET`, `-sX GET`, `--request GET`, `--request=HEAD`).
        if program == "curl" and word.startswith("--request"):
            name, equals, method = word.partition("=")
            if name == "--request" and (method if equals else following).upper() in reads:
                skip = not equals
                continue
        elif program == "curl" and word.startswith("-") and "X" in word[1:]:
            before, _, method = word[1:].partition("X")
            if not set(before) & set(letters) and (method or following).upper() in reads:
                skip = not method
                continue
        if word.startswith("--"):
            name = word.partition("=")[0]
            if ("--" + name[2:].removeprefix("expand-")).startswith(sends):
                return True
        elif word.startswith("-") and set(word[1:]) & set(letters):
            return True
    return False


def _other_api_reason(plain: list[str], whole: list[bool]) -> str | None:
    """A program other than gh with the GitHub API's address in its words. Fix round 1 (M1):
    curl and wget that only read pass, whatever the address names."""
    if not any(API_HOST.search(word) for word in plain):
        return None
    _, bare, _ = _split_prefixes(plain)
    program = _base((bare or [""])[0])
    if _is_gh(program) or program in TEXT_READERS:
        return None
    if program in ("curl", "wget"):
        tail = whole[len(plain) - len(bare) + 1:] if plain[len(plain) - len(bare):] == bare \
            else [False] * (len(bare) - 1)
        if not _sends(program, bare[1:], tail):
            return None
    if any(STATUS_PATH.search(_fold(urllib.parse.unquote(word))) for word in plain):
        return STATUS_REASON           # #365: a commit status, by any program
    return OTHER_API_REASON


def _is_gh(word: str) -> bool:
    """gh in any case, in both runs of decide (fix round 4): gh's words go to _gh_approval,
    which asks or blocks, in place of the word rule."""
    return posixpath.basename(word).casefold() == "gh"


def _is_claude(word: str) -> bool:
    """Claude Code by name, by its package, or (fix round 3) by the native install's binary,
    `.../claude/versions/<version>`."""
    folded = word.casefold()
    return (_base(word) in CLAUDE_PROGRAMS or CLAUDE_PACKAGE in folded
            or re.search(r"(?:^|/)claude/versions(?:/|$)", folded) is not None)


def _nested_claude(plain: list[str], whole: list[bool]) -> str | None:
    """Fix round 2 (A9): a Claude Code run, by any name or path the guard resolves (after env,
    command, timeout and the like, or run by npx, bunx, node and their kind), is blocked unless
    it is exactly a read-only form of CLAUDE_READ_ONLY."""
    _, bare, _ = _split_prefixes(plain)
    program = _base((bare or [""])[0])
    if program in TEXT_READERS:
        return None
    if bare and _is_claude(bare[0]):
        place: int | None = 0
    elif program in CLAUDE_RUNNERS:
        place = next((at for at, word in enumerate(bare) if _is_claude(word)), None)
    else:
        place = next((at for at, word in enumerate(bare) if CLAUDE_PACKAGE in word.casefold()),
                     None)
    if place is None:
        return None
    rest = bare[place + 1:]
    tail = whole[len(whole) - len(rest):] if rest else []
    if rest in CLAUDE_READ_ONLY and all(tail):
        return None
    return NESTED_CLAUDE_REASON


def _case_glob_reason(command: str) -> str | None:
    """#334 fix round 4 (R3-I1): shopt -s|-o or bash -O with nocaseglob, nocasematch or
    extglob, read after the other rules, so their reasons come first."""
    views = [split_commands(command, False), split_commands(command, True)]
    words = [*_plain_words(command), *(word for view in views if view for _, each in view
                                       for word in each)]
    # Fix round 5 (R4-M2): the words of a text too (`bash -c 'shopt -s nocaseglob; ls'`).
    words = [part for word in words for part in re.split(r"[\s;&|()'\"`]+", word) if part]
    if CASE_GLOB_OPTIONS & {word.rpartition("=")[2] for word in words} and any(
            re.fullmatch(r"-[A-Za-z]*[sOo][A-Za-z]*", word) for word in words):
        return CASE_GLOB_REASON
    return None


def judge_approval(command: str, here: str = NO_REMOTE) -> tuple[str | None, list[str]]:
    """(a reason to block, the questions to ask the person) for the approval labels of a
    command line that check_command allows. ([], None): nothing to do with them. `here`: the
    words for the folder's repository (_folder_repo), for the questions."""
    flat, nested = split_commands(command, False), split_commands(command, True)
    if flat is None or nested is None:
        return UNSURE, []
    views = [flat, nested]
    try:
        quoted = _quote_cut(command)
    except (ValueError, _Unsure):
        quoted = []
    asks: list[str] = []
    aligned = (len(quoted) == len(views[0])
               and all(len(a) == len(b) for (_, a), (_, b) in zip(quoted, views[0], strict=True)))
    seen = [words for _, words in views[0]]
    for view, commands in enumerate(views):
        for at, (_, words) in enumerate(commands):
            if view and words in seen:
                continue
            # A command only in the second view runs in a $(...): its $(...) words were read
            # in the first view, as words of the command around it.
            if view == 0 and aligned:
                whole = [_one_word(word) for word in quoted[at][1]]
            else:
                whole = [(view == 1 and word == OUTPUT) or not SPLIT_SIGNS.search(word)
                         for word in words]
            taken = {place + step for place, word in enumerate(words[:-1])
                     if _is_redirect(word) for step in (0, 1)}
            plain = [word for place, word in enumerate(words) if place not in taken]
            whole = [one for place, one in enumerate(whole) if place not in taken]
            for place, word in enumerate(plain):
                if not _is_gh(word):
                    continue
                program = place == 0
                reason, found = _gh_approval(plain[place + 1:], whole[place + 1:], program, here)
                if reason:
                    return reason, []
                if found and not program:
                    return GH_THROUGH_REASON, []
                asks += [question for question in found if question not in asks]
            text = _shell_text(plain)
            if text is not None and text != SHELL_BLOCKED:
                reason, found = judge_approval(text)
                if reason or found:
                    return SHELL_APPROVAL_REASON if found else reason, []
            reason = _other_api_reason(plain, whole) or _nested_claude(plain, whole)
            if reason:
                return reason, []
    free = _message_free(command)
    for _, words in (split_commands(free, True) if free != command else views[1]) or []:
        reason, ask = _claude_word_reason(words)         # fix round 5 (R4-C1)
        made, make_ask = _make_next_reason(words)         # final review I4, check 2
        reason = (_marker_reason(words) or _marker_reason(words, _token_name, TOKEN_ENV_REASON)
                  or _marker_reason(words, _gh_target_name, GH_TARGET_REASON, True)   # #442
                  or reason or made)
        if reason:
            return reason, []
        for question in [CLAUDE_QUESTION] * ask + [MAKE_QUESTION] * make_ask:
            if question not in asks:
                asks.append(question)
        # gh as the command word was read above; in front of it may stand a setting
        # (`BROWSER=...`) that gh runs.
        if (words and _is_gh(words[0])
                or _base(_program_word(words)) in TEXT_READERS):
            continue
        for word in words:
            reason = _word_reason(word)
            if reason:
                return reason, []
    if any(ask not in PLAIN_QUESTIONS for ask in asks) and GH_SETTING.search(command):
        return GH_SETTING_REASON, []
    return None, asks


# Fix round 5: commands whose words are only read as text, by exact name. git only with one
# of these sub commands right after it (`git -c core.pager=claude log` is not one).
CLAUDE_TEXT_READERS = frozenset({"grep", "egrep", "fgrep", "zgrep", "rg", "ag", "ack", "echo",
                                 "printf", "cat", "less", "more", "head", "tail", "wc", "ls",
                                 "which", "type", "whereis", "stat", "file", "diff", "cmp", "cd",
                                 "pushd", "test", "[", "[[", ":", "true", "false"})
GIT_TEXT_SUBS = {"log", "grep", "show", "diff", "status", "add", "rm", "mv", "ls-files", "blame",
                 "commit", "restore"}
_HERE: list[Path | None] = [None]         # the folder decide judges in, for _a_folder


def _reads_only(bare: list[str]) -> bool:
    """A command that only reads its words as text (#334 fix round 5): a known reader, `sed -n`
    with no e or w command, git with a reading sub command, or gh (its own reader judges it)."""
    program, args = (_base(bare[0]), bare[1:]) if bare else ("", [])
    if program in CLAUDE_TEXT_READERS or _is_gh(program):
        return True
    if program == "sed":
        return "-n" in args and not _sed_blocked(args)
    return program == "git" and args[:1] != [] and args[0] in GIT_TEXT_SUBS and not (
        args[0] == "grep" and any(arg.startswith(("-O", "--open-files")) for arg in args))


def _claude_word(part: str) -> bool:
    """A word that names Claude Code (fix round 5): by its name, as a path's last part, a
    package (`claude-code@1`, `nixpkgs#claude-code`, `npm:@anthropic-ai/claude-code`), or the
    native install's `.../claude/versions/...`."""
    folded = part.casefold()
    if _is_claude(folded):
        return True
    name = re.split(r"[/#:]", folded.rstrip("/"))[-1]
    name = name if name.startswith("@") else name.split("@")[0]
    return name in CLAUDE_PROGRAMS          # a pattern word: _program_pattern, by its place


def _a_folder(part: str, bare: list[str]) -> bool:
    """A path that is a folder there now, given to a program that cannot run a folder."""
    here = _HERE[0]
    if here is None or "/" not in part or re.search(r"[*?\[$`~]", part) or (
            bare and (_base(bare[0]) in TOOL_RUNS | CLAUDE_RUNNERS or _runner_base(bare[0]))):
        return False
    return os.path.isdir(os.path.join(here, part)) and not os.path.islink(
        os.path.join(here, part.rstrip("/")))


# Usability patch after round 5: programs whose words are data, by exact name. A Claude Code
# word among them is asked, not blocked (it may be a test filter, a jq value, a repository).
DATA_TOOLS = ((FORMATTERS | FILE_TOOLS) - {"just", "pre-commit"}) | {
    "jq", "yq", "mkdir", "touch", "cp", "mv", "rm", "rmdir", "chmod"}
GIT_DATA_SUBS = GIT_TEXT_SUBS | {"clone", "checkout", "switch", "branch", "tag", "fetch", "push"}
CLAUDE_GIT_OPTIONS = ("-c", "--config", "--template", "-u", "--upload-pack", "--receive-pack",
                       "--exec", "-x", "-O", "--open-files", "--ext-diff", "--textconv")
CLAUDE_QUESTION = ("This command names Claude Code: allow it only if it does not start a "
                   "Claude Code session.")


def _data_tool(bare: list[str]) -> bool:
    """A program whose words are data: a Claude Code word there is no program (the patch)."""
    program, args = (_base(bare[0]), bare[1:]) if bare else ("", [])
    if program == "git":
        return args[:1] != [] and args[0] in GIT_DATA_SUBS and not any(
            arg.startswith(CLAUDE_GIT_OPTIONS) for arg in args)
    return program in DATA_TOOLS or PYTEST_NAME.fullmatch(program) is not None


def _claude_word_reason(words: list[str]) -> tuple[str | None, bool]:
    """#334 fix round 5 (R4-C1): (a reason to block, whether to ask) for a word that names Claude
    Code, wherever it stands, whatever the program, so no wrapper the guard does not know can
    start it. It passes as the exact read-only form (`claude --version`), as a word a reader
    only reads, and in a shell's -c text (read as commands of its own). Usability patch: as a
    word of a data tool (`pytest -k claude`) it is asked; in front of the command
    (`GIT_PAGER=claude`), as a value after `=`, or for any other program it blocks."""
    lead, bare, _ = _split_prefixes(_redirects(words)[1])
    text = _shell_text(bare) if bare and _base(bare[0]) in SHELLS else None
    data = _data_tool(bare)
    checked = [*lead, *([] if _reads_only(bare) else [
        word for word in bare if text in (None, SHELL_BLOCKED) or word != text])]
    ask = False
    for at, word in enumerate(checked):
        raw = [part.strip("'\"();&|`{}") for part in word.split()]
        parts = [part.rpartition("=")[2] for part in raw]
        for place, part in enumerate(parts):
            if not _claude_word(part) or _a_folder(part, bare):
                continue
            rest = parts[place + 1:] if len(parts) > 1 else checked[at + 1:]
            if rest in CLAUDE_READ_ONLY:
                continue
            if not data or at < len(lead) or word == bare[0] or "=" in raw[place]:
                return NESTED_CLAUDE_REASON, False
            ask = True
    return None, ask


MAKE_NEXT_REASON = ("make next starts a build session: the person runs it in a terminal of "
                    "their own. The agent may run make next WHY=yes or make next FREE=<n>.")
# #365: the spec review and the drift check on the person's machine post with the person's
# login and use the checker's key.
MACHINE_REVIEW_REASON = ("make spec-review and make drift post the spec review's status or the "
                         "drift issues with the person's own login and use the checker model's "
                         "key: the person runs them in a terminal of their own")
MACHINE_TARGETS = ("spec-review", "drift")
MACHINE_FILES = ("spec_review_machine", "spec_review_machine.py", "spec_review_machine.pyc",
                 "spec_review_machine.cpython-313.pyc")
MAKE_VALUE_OPTIONS = {"-C", "-f", "-I", "-o", "-W", "--file", "--makefile", "--directory",
                      "--include-dir", "--old-file", "--assume-old", "--what-if", "--new-file",
                      "--assume-new", "--eval"}
NEXT_TASK_OPTIONS = ("why", "free", "show-help")


def _make_next_take(args: list[str]) -> bool:
    """`make ... next ...` that takes an issue (final review I4): N= in any case, or no WHY=yes,
    FREE=<n> or HELP= on the command line (make reads only those; the last one counts)."""
    targets, sets, skip = [], {}, False
    for arg in (arg.strip("'\"") for arg in args):
        if skip or arg in MAKE_VALUE_OPTIONS or arg.startswith("-"):
            skip = not skip and arg in MAKE_VALUE_OPTIONS
            continue
        name, equal, value = arg.partition("=")
        if equal:
            sets[name.rstrip(":+?!")] = value
        else:
            targets.append(arg.casefold())
    if any(name.casefold() == ".default_goal" for name in sets):    # check 2: the goal
        return True
    if "next" not in targets:
        return False
    plain = {name: value for name, value in sets.items() if re.search(r"[$`\\]", value) is None}
    return any(name.casefold() == "n" for name in sets) or not (
        plain.get("WHY") == "yes" or re.fullmatch(r"[1-9][0-9]*", plain.get("FREE", ""))
        or plain.get("HELP"))


def _next_task_take(args: list[str]) -> bool:
    """next_task.py run with no --why=yes, --free=<n> or --show-help (argparse prefixes too)."""
    found: dict[str, str] = {}
    for at, arg in enumerate(arg.strip("'\"") for arg in args):
        name, equal, value = arg[2:].partition("=")
        options = [each for each in NEXT_TASK_OPTIONS if arg.startswith("--") and name
                   and each.startswith(name)]
        if len(options) == 1:
            found[options[0]] = value if equal else (args[at + 1:] or [""])[0].strip("'\"")
    found = {name: value for name, value in found.items() if re.search(r"[$`\\]", value) is None}
    return not (found.get("why") == "yes" or re.fullmatch(r"[1-9][0-9]*", found.get("free", ""))
                or found.get("show-help"))


MAKE_NAMES = {"make", "gmake", "bmake", "remake", "pmake"}
MAKE_QUESTION = ("This make command has a word the shell may change ($, a backtick, a pattern "
                 "or a brace group), so the guard cannot tell what make runs: allow it only if "
                 "it does not start a build session (make next).")
PLAIN_QUESTIONS = (CLAUDE_QUESTION, MAKE_QUESTION)
SHELL_CHANGES = re.compile(r"[$`*?\[]|\{[^{}]*(,|\.\.)[^{}]*\}")
NEXT_TASK_FILES = ("next_task", "next_task.py", "next_task.pyc", "next_task.cpython-313.pyc")


def _next_task_word(name: str) -> bool:
    """next_task by the name before the first `.` (`next_task.cpython-313.pyc`), or a pattern that
    may match it but not any file (`next_task*.py`, `nex?_task.py`; not `*.py`)."""
    if re.search(r"[*?\[]", name) is None:
        return name.split(".")[0] == "next_task"
    return any(fnmatch.fnmatchcase(each, name) for each in NEXT_TASK_FILES) and not any(
        fnmatch.fnmatchcase(each, name) for each in ("x", "x.py", "x.pyc"))


def _make_machine(args: list[str]) -> bool:
    """`make ... spec-review|drift ...` in any case, or a goal set on the command line."""
    targets, skip = [], False
    for arg in (arg.strip("'\"") for arg in args):
        if skip or arg in MAKE_VALUE_OPTIONS or arg.startswith("-"):
            skip = not skip and arg in MAKE_VALUE_OPTIONS
            continue
        name, equal, _ = arg.partition("=")
        if equal:
            if name.rstrip(":+?!").casefold() == ".default_goal":
                return True
            continue
        targets.append(arg.casefold())
    return any(target in MACHINE_TARGETS for target in targets)


def _machine_word(name: str) -> bool:
    """spec_review_machine by the name before the first `.`, or a pattern that may match it."""
    if re.search(r"[*?\[]", name) is None:
        return name.split(".")[0] == "spec_review_machine"
    return any(fnmatch.fnmatchcase(each, name) for each in MACHINE_FILES) and not any(
        fnmatch.fnmatchcase(each, name) for each in ("x", "x.py", "x.pyc"))


def _make_next_reason(words: list[str]) -> tuple[str | None, bool]:
    """Final review I4: (a reason, whether to ask). `make next` that takes an issue, or
    next_task.py run for one, in any case, after any wrapper, blocks; a reader's or a data
    tool's words are only words. Check 2: on a make line a word the shell may change is asked."""
    bare = _split_prefixes(_redirects(words)[1])[1]
    if _reads_only(bare):
        return None, False
    ask = False
    for at, word in enumerate(bare):
        name = posixpath.basename(word.strip("'\"")).casefold()
        if at and _data_tool(bare):
            break
        if name in MAKE_NAMES:
            if _make_next_take(bare[at + 1:]):
                return MAKE_NEXT_REASON, False
            if _make_machine(bare[at + 1:]):
                return MACHINE_REVIEW_REASON, False
            ask = ask or any(SHELL_CHANGES.search(each) for each in words)
        if _next_task_word(name) and _next_task_take(bare[at + 1:]):
            return MAKE_NEXT_REASON, False
        if _machine_word(name):
            return MACHINE_REVIEW_REASON, False
    return None, ask


AGENT_MARKERS = ("claudecode",)          # as next_task.py's AGENT_MARKERS, in any case
MARKER_REASON = ("the agent marker tells make next an agent is running: it stays as it is. Do "
                 "not unset, empty or change CLAUDECODE, and do not clear the environment.")
MARKER_SETTERS = {"unset", "export", "declare", "typeset", "local", "readonly"}
# #344 fix round 1 (I5): builtins that bind a name given as a word, wherever it stands.
MARKER_BINDERS = {"read", "mapfile", "readarray", "getopts"}
NAME_OPTION = re.compile(r"[-+][A-Za-z]*n[A-Za-z]*")       # export -n, declare -n (a nameref)
NAME_EXPANSION = re.compile(r"[$`*?\[]")                  # ${!GH_*}, $(compgen -v GH_), a glob


# #340 with lane 345: an agent session uses the agent's token (GH_TOKEN) and a git credential
# helper set through GIT_CONFIG_* names. The person's own sign-in stays on the machine, so these
# names stay as they are, as the agent marker does.
TOKEN_ENV_REASON = (
    "the agent works with its own GitHub token (GH_TOKEN) and the git settings of its session "
    "(GIT_CONFIG_*): they stay as they are. Do not unset, empty or set them, do not clear the "
    "environment, and do not change gh's sign-in (gh auth switch, login, logout, setup-git, "
    "refresh) or git's credential settings (credential.*). Ask a person.")
TOKEN_ENV_GH = {"switch", "login", "logout", "setup-git", "refresh"}
SIGN_IN_READS = {"--get", "--get-all", "--get-regexp", "--get-urlmatch", "-l", "--list", "get",
                 "list"}
# git settings that say who a push is (fix round 1, M6): credential.* (the section too), a
# rewrite of the remote's address, an extra header, the program that answers for a password.
CREDENTIAL_SETTING = re.compile(
    r"(?:credential(?:\.|=|$)|url\..*\.(?:push)?insteadof(?:=|$)|http\..*extraheader(?:=|$)"
    r"|core\.askpass(?:=|$))", re.IGNORECASE | re.DOTALL)
GH_SIGN_IN_SETTINGS = {"oauth_token", "user"}


def _marker_name(name: str) -> bool:
    return name.casefold() in AGENT_MARKERS


def _token_name(name: str) -> bool:
    folded = name.casefold()
    return (folded in {each.casefold() for each in guard_secrets.TOKEN_NAMES}
            or folded == "git_config" or folded.startswith("git_config_"))


def _sign_in_reason(program: str, args: list[str], gh: bool) -> str | None:
    """`gh auth switch|login|logout|setup-git|refresh` and `gh config set` of the sign-in, with
    gh's options anywhere (fix round 1, C1); a git setting of who a push is."""
    if gh:
        plain = [args[at].casefold() for at in guard_secrets.gh_commands(args)]
        if plain[:1] == ["auth"] and TOKEN_ENV_GH & set(plain[1:]):
            return TOKEN_ENV_REASON
        if plain[:2] == ["config", "set"] and GH_SIGN_IN_SETTINGS & {
                arg.casefold() for arg in args}:
            return TOKEN_ENV_REASON
        return None
    if program != "git":
        return None
    sub, rest, settings = guard_secrets.git_parts(args)
    if any(CREDENTIAL_SETTING.match(setting) for setting in settings):
        return TOKEN_ENV_REASON
    # Reading the setting stays open (`git config --get credential.<url>.helper`, #278).
    if sub == "config" and not SIGN_IN_READS & set(rest) and any(
            CREDENTIAL_SETTING.match(arg) for arg in rest if not arg.startswith("-")):
        return TOKEN_ENV_REASON
    return None


def _env_clears(args: list[str], named: Callable[[str], bool] = _marker_name) -> bool:
    """env's options before its program: -i, -, --ignore-environment, or -u/--unset of a
    marker (`named`)."""
    for at, arg in enumerate(args):
        if arg == "-" or (len(arg) > 3 and "--ignore-environment".startswith(arg)):
            return True
        if arg.startswith("--unset"):
            value = arg.partition("=")[2] or (args[at + 1:] or [""])[0]
            if named(value):
                return True
        elif arg.startswith("-") and not arg.startswith("--"):
            for place, letter in enumerate(arg[1:], 2):
                if letter == "i":
                    return True
                if letter in "uCS":
                    value = arg[place:] or (args[at + 1:] or [""])[0]
                    if letter == "u" and named(value):
                        return True
                    break
        elif "=" not in arg:
            return False
    return False


def _marker_reason(words: list[str], named: Callable[[str], bool] = _marker_name,
                   reason: str = MARKER_REASON, clearing_ok: bool = False) -> str | None:
    """Usability check 2: a command that removes or changes the agent marker (CLAUDECODE), which
    next_task.py reads to refuse a take: an assignment to it, env -i, -u or -, unset, export,
    declare, typeset; also inside a shell or env -S text. A reader's words are only words.
    `clearing_ok`: unset and env -i, -u or - pass (#442: GH_REPO and GH_HOST)."""
    setters = MARKER_SETTERS - {"unset"} if clearing_ok else MARKER_SETTERS
    lead, bare, _ = _split_prefixes(_redirects(words)[1])
    if bare and _base(bare[0]) == "printf" and any(       # #344 fix round 1 (I5): printf -v
            named(word[2:] or (bare[at + 2:] or [""])[0])
            for at, word in enumerate(bare[1:]) if word.startswith("-v")):
        return reason
    if _reads_only(bare):
        if not (named is _token_name and bare and _is_gh(bare[0])):
            return None
        bare = []       # gh reads its words, but takes GH_TOKEN from the words before it (#340)
    parts = [part.strip("'\"();&|`{}") for word in [*lead, *bare] for part in word.split()]
    for at, part in enumerate(parts):
        name, equal, _ = part.partition("=")
        if equal and named(name.rstrip("+")):
            return reason
        program = posixpath.basename(part).casefold()
        after = parts[at + 1:]
        if program == "env" and not clearing_ok and _env_clears(after, named):
            return reason
        if program in setters | MARKER_BINDERS and any(
                named(each.partition("=")[0]) for each in after):
            return reason
        if program == "for" and after and named(after[0]):
            return reason
        # unset, export -n and declare -n with a name the shell makes, or a nameref to one.
        if (program == "unset" and not clearing_ok) or (program in setters and any(
                NAME_OPTION.fullmatch(each) for each in after)):
            if any(NAME_EXPANSION.search(each.partition("=")[0]) or named(
                    each.partition("=")[2]) for each in after if not each.startswith(("-", "+"))):
                return reason
    return None


def _word_reason(word: str) -> str | None:
    """A word another program may run as a command: an approval label with gh, an added label or
    the API; a hold label with gh and a label; a Claude Code run with an option. Fix
    round 1 (M1): a word like `LABEL=ready-for-factory` alone passes."""
    folded = _fold(word)
    gh = re.search(r"(?<![\w-])gh(?![\w-])", folded) is not None
    if _in_text(folded) and (gh or re.search(r"add-label|labels|--label|api", folded)):
        return APPROVAL_WORD_REASON
    if _in_text(folded, HOLD_LABELS) and gh and "label" in folded:
        return APPROVAL_WORD_REASON
    # Fix round 2: a Claude Code run in a text, with any option but the read-only ones.
    parts, exact = ([part.strip("'\"();&|`").rpartition("=")[2] for part in text.split()]
                    for text in (folded, word))
    for at, part in enumerate(parts[:-1]):        # fix round 4: the read-only form as written
        if _is_claude(part) and parts[at + 1].startswith("-") and (
                len(exact) != len(parts) or [exact[at + 1]] not in CLAUDE_READ_ONLY):
            return NESTED_CLAUDE_REASON
    return None


def asked(out: str) -> str:
    """The question in the guard's output for ASK_CODE, or "" (fix round 1: an empty question
    is no answer, so the hook blocks)."""
    return out[len(ASK_MARK):].strip() if out.startswith(ASK_MARK) else ""


def approval_answer(tool: str, ask: Callable[[Mapping[str, object], str], tuple[str, str]] | None,
                    payload: Mapping[str, object], question: str, note: str
                    ) -> tuple[int, str, str]:
    """The hook's answer (exit code, output, message) to an approval label: the AI tool's own
    "ask" (`ask(payload, question)`: its output, or "" and why it cannot ask), or a block that
    tells the person to set the label on GitHub. A tool with no `ask` blocks."""
    out, why = ask(payload, question) if ask else ("", f"{tool} has no way for the hook to ask "
                                                       "you")
    if out:
        return 0, out, note
    if not functools.reduce(lambda rest, each: rest.replace(each, ""), PLAIN_QUESTIONS,
                            question).strip():    # the usability patch: no label is added
        who = ("A person starts Claude Code sessions." if CLAUDE_QUESTION in question else
               "A person runs make next in a terminal of their own.")
        return 2, "", note + (f"guard: {question} The guard cannot tell, {why}, so it is "
                              f"blocked. {who}\n")
    return 2, "", note + (f"guard: {question} This adds an approval label, and {why}, so it is "
                          f"blocked. {APPROVE_ON_GITHUB}\n")


def decide(data: dict, root: Path, branch: str, allow_control: bool,
           cwd: Path | None = None) -> str | None:
    """A reason to block, or None to allow. `cwd` is the folder the action runs in. #278 fix
    round 2: the whole check has DECIDE_BUDGET seconds; past that it blocks. #334: an allowed
    command that adds an approval label leaves its questions in _ASKS."""
    _DEADLINE[0] = time.monotonic() + DECIDE_BUDGET
    _ASKS.clear()
    command = data.get("command", "")
    if isinstance(command, str) and len(command) > LENGTH_LIMIT:
        return LENGTH_REASON                   # fix round 3
    reason = _decide(data, root, branch, allow_control, cwd)
    texts = [value for value in (command, data.get("path", "")) if isinstance(value, str)]
    if reason is None and any(text != text.casefold() for text in texts):
        # Fix round 4 (R3-C1): again with the exact names. A block or an ask of either run
        # stands; an allow needs both.
        asks, stalled = list(_ASKS), _GIT_STALLED[0]
        _ASKS.clear()
        _FOLD[0] = False
        try:
            reason = _decide(data, root, branch, allow_control, cwd)
        finally:
            _FOLD[0] = True
        _GIT_STALLED[0] = _GIT_STALLED[0] or stalled
        _ASKS[:0] = [question for question in asks if question not in _ASKS]
    return TIME_REASON if time.monotonic() >= _DEADLINE[0] else reason


def _decide(data: dict, root: Path, branch: str, allow_control: bool,
            cwd: Path | None = None) -> str | None:
    root = Path(os.path.realpath(root))
    cwd = Path(os.path.realpath(cwd)) if cwd else root
    tool, command, path = data.get("tool", ""), data.get("command", ""), data.get("path", "")
    if not all(isinstance(value, str) for value in (tool, command, path)):
        return "the input values must be text."
    _GIT_STALLED[0] = False                # each check gets its own git time (fix round 1)
    _HERE[0] = cwd
    if command:
        reason = check_command(root, cwd, command, branch, allow_control) or (
            _case_glob_reason(command))
        if reason:
            return reason
        reason = guard_override.reason(command, cwd)            # #347
        if reason:
            return reason
        reason, asks = judge_approval(command)      # #334, also with FACTORY_GUARD_CONTROL
        if any(ask not in PLAIN_QUESTIONS for ask in asks):    # fix round 1 (A12): the questions
            # name the folder's repository
            here = _folder_repo(cwd)
            reason, asks = judge_approval(command, here) if here else (SHAPE_REASON, [])
        if reason:
            return reason
        _ASKS.extend(asks)
    if tool == "read":
        return guard_secrets.read_input_reason(cwd, data)      # #344: the read tools
    if path and tool != "read":
        return _tool_git_part(root, cwd, path, allow_control) or check_write(
            root, cwd, path, allow_control)
    return None


def _tool_git_part(root: Path, cwd: Path, path: str, allow_control: bool) -> str | None:
    """#223 item 5, fix round 1: a write or edit tool path with a part equal to .git, in any
    case. Inside the project only the parts after its root count (a project may sit in
    `app.git/`); outside it, every part. Off with FACTORY_GUARD_CONTROL=allow, as the control
    rule and #217 item 4 are. The path as given and its real path are both read (#229)."""
    if allow_control:
        return None
    full = posixpath.normpath(posixpath.join(str(cwd), path))
    # #229 item 4: the real path too, so a link cannot lead into a .git folder.
    for place in (full, os.path.realpath(full)):
        inside = _inside(root, Path(place))
        parts = (inside if inside is not None else place).split("/")
        if any(part.lower() == ".git" for part in parts):
            return f"{path} {GIT_PATH_REASON}"
    return None


def _git(root: Path, *args: str) -> str:
    """git for the root and the branch. A call that runs out of time raises: main blocks."""
    done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True,
                          check=False, timeout=GIT_TIMEOUT, stdin=subprocess.DEVNULL)
    return done.stdout.strip()


def main() -> int:
    try:
        data = json.loads(sys.stdin.read())
    except ValueError:
        data = None
    if not isinstance(data, dict):
        print("guard: the input is not a JSON object.", file=sys.stderr)
        return 2
    cwd = Path.cwd()
    given = os.environ.get(ROOT_SETTING, "")
    try:
        if given and os.path.isdir(given):
            root = Path(given).resolve()
        else:
            root = Path(_git(cwd, "rev-parse", "--show-toplevel") or cwd).resolve()
        named = os.environ.get(CWD_SETTING, "")
        if os.path.isabs(named):
            cwd = Path(named)
        branch = _git(root, "branch", "--show-current")
    except subprocess.TimeoutExpired:
        print("guard: git did not answer in time, so the guard cannot check this.",
              file=sys.stderr)
        return 2
    reason = decide(data, root, branch,
                    os.environ.get("FACTORY_GUARD_CONTROL") == "allow", cwd=cwd.resolve())
    if _GIT_STALLED[0] and not reason:
        reason = "git did not answer in time, so the guard cannot check this."
    if reason:
        print(f"guard: {reason}", file=sys.stderr)
        return 2
    if _ASKS:          # #334: the hook asks the person, or blocks where it cannot ask
        print(ASK_MARK + " ".join(_ASKS))
        return ASK_CODE
    return 0


if __name__ == "__main__":
    sys.exit(main())
