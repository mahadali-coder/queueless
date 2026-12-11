"""The superpowers plugin for each AI tool on this machine (#453), and context7 for Claude Code.

Set-up (`./factory-setup`, `./install.sh`) installs what is missing, best effort: a tool that is
not on PATH is skipped, a plugin that is there is left alone, and a failure prints one line with
the command to run by hand. It is never a set-up failure. `make doctor` shows one optional row
per tool found. The AI tools and their plugins follow "AI tools always latest": no pin.

The commands, checked with --help on Claude Code 2.1.329, Codex 0.163.0, OpenCode 2.1.4 and
Qwen Code 0.25.0:
- Claude Code: `claude plugin install <name>@claude-plugins-official` (user scope, the default);
  `claude plugin list --json` says what is there.
- Codex: `codex plugin add superpowers@openai-curated` (the official Codex marketplace);
  `codex plugin list --json -m openai-curated`.
- OpenCode: no command. The entry goes in the person's own ~/.config/opencode/opencode.json,
  under `plugins` (OpenCode 2.0.4 or later) or `plugin` (OpenCode 1).
- Qwen Code: `qwen extensions install obra/superpowers:superpowers --consent`. The `:superpowers`
  picks the plugin of the marketplace, so nothing is asked; `--consent` answers the one
  confirmation (the person started set-up to get it). `qwen extensions list` says what is there.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

import child_env

# (argv, seconds) -> (exit code, what it printed). 124: it took longer. 127: no such program.
Runner = Callable[[list[str], int], "tuple[int, str]"]
LIST_TIMEOUT = 30           # a list call, and `opencode --version`
TIMEOUT = 120               # an install
NOTICE = ("Installing the superpowers plugin (github.com/obra/superpowers) for each AI tool "
          "found; for Qwen Code this answers its third-party extension prompt.")
SUPERPOWERS = "superpowers"
OPENCODE_ENTRY = "superpowers@git+https://github.com/obra/superpowers.git"
OPENCODE_V2 = (2, 0, 4)
CLAUDE_MARKETPLACE = "claude-plugins-official"
CODEX_MARKETPLACE = "openai-curated"


@dataclass(frozen=True)
class Plugin:
    tool: str               # the tool's name for people
    program: str            # its program on PATH
    name: str               # the plugin
    install: tuple[str, ...]    # the command; () for OpenCode (a config file)
    manual: str             # what a person runs, or does, by hand


def _claude(name: str) -> Plugin:
    command = ("claude", "plugin", "install", f"{name}@{CLAUDE_MARKETPLACE}")
    return Plugin("Claude Code", "claude", name, command, " ".join(command))


def opencode_file(environ: Mapping[str, str]) -> Path:
    """OpenCode's own config of this person (XDG_CONFIG_HOME, else ~/.config)."""
    base = environ.get("XDG_CONFIG_HOME") or str(Path(environ.get("HOME") or Path.home())
                                                 / ".config")
    return Path(base) / "opencode" / "opencode.json"


OPENCODE_MANUAL = (f'add "{OPENCODE_ENTRY}" to "plugins" (OpenCode 2.0.4 or later) or '
                   f'"plugin" (OpenCode 1) in ~/.config/opencode/opencode.json')


QWEN = ("qwen", "extensions", "install", "obra/superpowers:superpowers")
CODEX = ("codex", "plugin", "add", f"{SUPERPOWERS}@{CODEX_MARKETPLACE}")


def plugins() -> list[Plugin]:
    """Every plugin set-up installs, in order. Claude Code's are those that
    factory/ai-tools/claude-code.json lists (superpowers and context7)."""
    return [
        _claude(SUPERPOWERS), _claude("context7"),
        Plugin("Codex", "codex", SUPERPOWERS, CODEX, " ".join(CODEX)),
        Plugin("OpenCode", "opencode", SUPERPOWERS, (), OPENCODE_MANUAL),
        Plugin("Qwen Code", "qwen", SUPERPOWERS, (*QWEN, "--consent"), " ".join(QWEN)),
    ]


def _json(text: str) -> object:
    """The JSON in a command's output, which may have a warning line before or after it."""
    starts = [at for at in (text.find("["), text.find("{")) if at >= 0]
    if not starts:
        return None
    try:
        return json.loads(text[min(starts):max(text.rfind("]"), text.rfind("}")) + 1])
    except ValueError:
        return None


class Lists:
    """Each tool's list call, made once per run and reused; an install of that tool makes the
    next check ask again."""

    def __init__(self, run: Runner):
        self.run = run
        self.seen: dict[tuple[str, ...], tuple[int, str]] = {}

    def __call__(self, argv: list[str]) -> tuple[int, str]:
        key = tuple(argv)
        if key not in self.seen:
            self.seen[key] = self.run(argv, LIST_TIMEOUT)
        return self.seen[key]

    def forget(self, program: str) -> None:
        self.seen = {key: value for key, value in self.seen.items() if key[0] != program}


def _claude_has(run: Lists, name: str) -> bool:
    code, text = run(["claude", "plugin", "list", "--json"])
    found = _json(text) if code == 0 else None
    if isinstance(found, list):     # any marketplace counts: context7@anthropic-plugin-directory
        return any(isinstance(item, dict) and str(item.get("id", "")).split("@")[0] == name
                   for item in found)
    return code == 0 and re.search(rf"(?<![\w-]){re.escape(name)}@", text) is not None


def _codex_has(run: Lists) -> bool:
    code, text = run(["codex", "plugin", "list", "--json", "-m", CODEX_MARKETPLACE])
    found = _json(text) if code == 0 else None
    if isinstance(found, dict):
        return SUPERPOWERS in json.dumps(found.get("installed", []))
    return False


def _qwen_has(run: Lists) -> bool:
    code, text = run(["qwen", "extensions", "list"])
    return code == 0 and SUPERPOWERS in text.lower()


# --- OpenCode: its config file --------------------------------------------------------------

class ConfigProblem(Exception):
    """The config file cannot be changed safely. The message is the short reason."""


def opencode_key(run: Lists) -> str:
    """`plugins` from OpenCode 2.0.4, `plugin` before 2.0. A 2.0 before 2.0.4 has neither."""
    code, text = run(["opencode", "--version"])
    found = re.search(r"(\d+)\.(\d+)\.(\d+)", text) if code == 0 else None
    if found is None:
        raise ConfigProblem("its version cannot be read")
    version = tuple(int(part) for part in found.groups())
    if version >= OPENCODE_V2:
        return "plugins"
    if version[0] < 2:
        return "plugin"
    raise ConfigProblem("OpenCode 2.0.4 or later is needed")


def _read_config(path: Path) -> dict | None:
    """The config, None when there is no file. A symbolic link, a file that cannot be read
    or one that is not a JSON object is never changed."""
    if path.is_symlink():
        raise ConfigProblem(f"{path.name} is a symbolic link")
    if not path.exists():
        return None
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        raise ConfigProblem(f"{path.name} cannot be read") from None
    try:
        found = json.loads(text)
    except ValueError:
        raise ConfigProblem(f"{path.name} is not valid JSON") from None
    if not isinstance(found, dict):
        raise ConfigProblem(f"{path.name} is not a JSON object")
    return found


def _listed(config: dict) -> bool:
    return any(isinstance(config.get(key), list) and OPENCODE_ENTRY in config[key]
               for key in ("plugin", "plugins"))


def opencode_has(environ: Mapping[str, str]) -> bool:
    path = opencode_file(environ)
    jsonc = path.with_suffix(".jsonc")
    try:
        if jsonc.is_file() and OPENCODE_ENTRY in jsonc.read_text(encoding="utf-8"):
            return True
        config = _read_config(path)
    except (ConfigProblem, OSError, UnicodeDecodeError):
        return False
    return config is not None and _listed(config)


def opencode_add(environ: Mapping[str, str], key: str) -> None:
    """Add the entry under `key`, keep every other key and value. Written to a new file
    first, then moved in place, so a failure leaves the old file as it was."""
    path = opencode_file(environ)
    if path.with_suffix(".jsonc").exists():
        raise ConfigProblem("opencode.jsonc is in use; set-up does not change it")
    config = _read_config(path) or {}
    if _listed(config):
        return
    if key in config and not isinstance(config[key], list):
        raise ConfigProblem(f'"{key}" in {path.name} is not a list')
    config[key] = [*config.get(key, []), OPENCODE_ENTRY]
    temporary = ""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        mode = path.stat().st_mode & 0o777 if path.exists() else 0o644
        handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=".opencode-",
                                             suffix=".json")
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            file.write(json.dumps(config, indent=2) + "\n")
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    except OSError:
        if temporary:
            Path(temporary).unlink(missing_ok=True)
        raise ConfigProblem(f"{path.name} cannot be written") from None


# --- the step -------------------------------------------------------------------------------

def has(plugin: Plugin, run: Lists, environ: Mapping[str, str]) -> bool:
    if plugin.program == "claude":
        return _claude_has(run, plugin.name)
    if plugin.program == "codex":
        return _codex_has(run)
    if plugin.program == "opencode":
        return opencode_has(environ)
    return _qwen_has(run)


def found(which: Callable[[str], object]) -> list[Plugin]:
    """The plugins of the tools on PATH."""
    return [plugin for plugin in plugins() if which(plugin.program)]


def missing(run: Lists, which: Callable[[str], object], environ: Mapping[str, str]
            ) -> list[Plugin]:
    """The plugins to install. A check that fails in any way counts as missing."""
    def there(plugin: Plugin) -> bool:
        try:
            return has(plugin, run, environ)
        except Exception:      # noqa: BLE001 - a plugin check never stops set-up
            return False
    return [plugin for plugin in found(which) if not there(plugin)]


def _reason(code: int) -> str:
    return {124: f"no answer in {TIMEOUT} s", 127: "it could not start"}.get(
        code, f"exit code {code}")


def fallback(plugin: Plugin, reason: str) -> str:
    return (f"{plugin.name} for {plugin.tool}: not installed ({reason}). "
            f"Run it yourself: {plugin.manual}")


def install_one(plugin: Plugin, run: Lists, environ: Mapping[str, str]) -> str:
    """Install one plugin. The line to show: done, or the fallback."""
    if plugin.program == "opencode":
        try:
            key = opencode_key(run)
            opencode_add(environ, key)
        except ConfigProblem as problem:
            return fallback(plugin, str(problem))
        return f"added     {plugin.name} for {plugin.tool} ({opencode_file(environ)}, \"{key}\")"
    code, _ = run.run(list(plugin.install), TIMEOUT)
    run.forget(plugin.program)
    if code != 0 or not has(plugin, run, environ):
        return fallback(plugin, _reason(code) if code else "not listed after the install")
    return f"installed {plugin.name} for {plugin.tool}"


def install_missing(run: Lists, which: Callable[[str], object], environ: Mapping[str, str],
                    out: Callable[[str], object]) -> list[str]:
    """Install every missing plugin of the tools found. The fallback lines, for the last
    lines of set-up; each line is also said as it comes. Never raises: any error of one
    plugin is its fallback line."""
    left: list[str] = []
    told = False
    for plugin in found(which):
        try:
            if has(plugin, run, environ):
                out(f"ok        {plugin.name} for {plugin.tool}")
                continue
            if not told:
                out(NOTICE)
                told = True
            line = install_one(plugin, run, environ)
        except Exception as error:      # noqa: BLE001 - a plugin never stops set-up
            line = fallback(plugin, f"an unexpected {type(error).__name__}")
        out(line)
        if line.startswith(f"{plugin.name} for "):
            left.append(line)
    return left


def doctor_rows(run: Lists, which: Callable[[str], object], environ: Mapping[str, str]
                ) -> list[tuple[str, bool, str]]:
    """One row per tool found: (name, installed, the command to install it by hand)."""
    return [(f"superpowers ({plugin.tool})", has(plugin, run, environ), plugin.manual)
            for plugin in found(which) if plugin.name == SUPERPOWERS]


def runner(environ: Mapping[str, str], most: int | None = None) -> Runner:
    """The real runner: the person's environment (without set-up's own notes), no input, so
    nothing waits for an answer. Each tool starts in a session of its own: at its time limit
    (`most` caps it) the whole group is killed, its children too, so set-up never waits on a
    child that holds the output open. Output that is not UTF-8 is read with replacements."""
    env = child_env.without_notes(environ)

    def run(argv: list[str], timeout: int) -> tuple[int, str]:
        try:
            child = subprocess.Popen(argv, env=env, stdin=subprocess.DEVNULL,
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     text=True, encoding="utf-8", errors="replace",
                                     start_new_session=True)
        except OSError:
            return 127, ""
        try:
            output, _ = child.communicate(timeout=min(timeout, most or timeout))
        except subprocess.TimeoutExpired:
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except OSError:
                pass
            child.communicate()
            return 124, ""
        return child.returncode, output
    return run


def lists(environ: Mapping[str, str], most: int | None = None) -> Lists:
    return Lists(runner(environ, most))


def finder(environ: Mapping[str, str]) -> Callable[[str], object]:
    return lambda program: shutil.which(program, path=environ.get("PATH", ""))
