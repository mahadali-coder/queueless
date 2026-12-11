"""A small project and a stand-in for the machine, for the tests of the installer.

No test here starts sudo, apt-get, npm, curl or make, and none uses the network. A tool is a
version file under `state/`: its install line writes the file, its check reads it.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import install_machine
import machine_record
from gate_helpers import git

REAL = Path(__file__).resolve().parents[2]
GENERATED = {"qwen-code": [".qwen/settings.json", ".qwen/agents/spec-checker.md"],
             "opencode": ["opencode.json", ".opencode/plugins/factory-guard.js"],
             "codex-local": [".codex/hooks.json"]}
LOCAL_ENV = ("LOCAL_BASE_URL=http://marker-host.example:8000/v1\n"
             "LOCAL_CODING_MODEL=marker-coding-model\nLOCAL_FAST_MODEL=marker-fast-model\n"
             "GATEWAY_CLAUDE_SETTINGS=/marker-folder/gateway.json\nCODEX_PROFILE=marker-profile\n")
PRIVATE = ("marker-host", "marker-coding-model", "marker-fast-model", "marker-folder",
           "marker-profile")


def entry(state: Path, name: str, *, kind: str = "cli", base: bool = False,
          needed: str = "all", sudo: bool = False, uninstall: bool = False) -> str:
    """One tool of a tool list, as YAML text."""
    marker = state / f"{name}.version"
    lines = [f"- name: {name}", f"  kind: {kind}", '  version: "1.2"', "  version_rule: minimum",
             "  purpose: A demo tool", "  added_in_phase: 1",
             '  source: "https://example.org/demo"', f"  verify: \"cat '{marker}'\"",
             "  licence: MIT", f"  base: {str(base).lower()}", f"  needed: {needed}", "  install:"]
    install = f"echo '{name} 1.2.3' > '{marker}'"
    lines += [f'    linux: "{install}"', f'    macos: "{install}"']
    if sudo:
        lines += ["  sudo_install:", "    linux:", '      - "apt-get update"',
                  f'      - "apt-get install -y {name}"']
    if uninstall:
        lines += ["  uninstall:", f"    linux: \"rm -f '{marker}'\"",
                  f"    macos: \"rm -f '{marker}'\""]
    return "\n".join(lines) + "\n"


def tool_list(state: Path) -> str:
    """Two system tools, two tools the factory installs itself, and the four AI tools."""
    parts = [entry(state, "make", base=True, sudo=True),
             entry(state, "gh", base=True, needed="dev", sudo=True),
             entry(state, "uv"), entry(state, "scanner", uninstall=True)]
    parts += [entry(state, name, kind="ai-tool", base=True, uninstall=True,
                    needed="dev" if name == "claude-code" else "optional")
              for name in ("claude-code", "qwen-code", "opencode", "codex")]
    return "".join(parts)


def make_project(tmp_path: Path, folder: str = "repo") -> Path:
    """A git repository with a tool list, the real list of setups and the real ignore file."""
    root, state = tmp_path / folder, tmp_path / "state"
    (root / "factory" / "ai-tools").mkdir(parents=True)
    state.mkdir(exist_ok=True)
    (root / "factory" / "tools.yaml").write_text(tool_list(state), encoding="utf-8")
    shutil.copyfile(REAL / "factory" / "ai-tools" / "setups.yaml",
                    root / "factory" / "ai-tools" / "setups.yaml")
    shutil.copyfile(REAL / ".gitignore", root / ".gitignore")
    (root / ".env.example").write_text("NAME=\n", encoding="utf-8")
    (root / ".factory").mkdir()
    (root / ".factory" / "local.env.example").write_text(LOCAL_ENV, encoding="utf-8")
    subprocess.run(["git", "init", "-q", "-b", "main", str(root)], check=True)
    git(root, "config", "user.email", "dev@example.org")
    git(root, "config", "user.name", "Dev")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "Start")
    return root


def have(tmp_path: Path, *names: str, version: str = "1.2.3") -> None:
    """These tools are already on the machine."""
    (tmp_path / "state").mkdir(exist_ok=True)
    for name in names:
        (tmp_path / "state" / f"{name}.version").write_text(f"{name} {version}\n",
                                                            encoding="utf-8")


def has(tmp_path: Path, name: str) -> bool:
    return (tmp_path / "state" / f"{name}.version").exists()


class FakeCommands(install_machine.Commands):
    """Starts nothing but the harmless install lines of the test tool list."""

    def __init__(self, tmp_path: Path, **codes: int):
        self.state = tmp_path / "state"
        self.codes = codes                      # exit codes by name: doctor, check, compat, sudo
        self.ran: list[list[str]] = []
        self.shells: list[str] = []
        self.generated: list[str] = []          # the generator scripts that wrote files
        self.compat_result: str | None = None   # what a smoke test saves, when it saves one

    def run(self, argv, cwd, env=None):
        self.ran.append(list(argv))
        if argv[0] in ("sudo", "/bin/sh", "/usr/bin/env"):
            words = argv[-1].split()
            if self.codes.get("sudo", 0) == 0 and words[:3] == ["apt-get", "install", "-y"]:
                (self.state / f"{words[3]}.version").write_text(f"{words[3]} 1.2.3\n")
            return self.codes.get("sudo", 0)
        if argv[:2] == ["make", "compat"] and self.compat_result is not None:
            key = argv[2].removeprefix("TOOL=")
            saved = Path(cwd) / ".factory" / "reports" / f"compat-{key}.json"
            saved.parent.mkdir(parents=True, exist_ok=True)
            saved.write_text(json.dumps({"result": self.compat_result}), encoding="utf-8")
        return self.codes.get(argv[1], 0) if argv[0] == "make" else 0

    def shell(self, line, cwd):
        assert not any(word in line.split() for word in ("sudo", "npm", "curl", "apt-get")), line
        self.shells.append(line)
        if self.codes.get("shell", 0) != 0:
            return self.codes["shell"]
        return subprocess.run(line, shell=True, cwd=cwd, check=False).returncode

    def output(self, argv, cwd, env=None):
        """Stands in for a generator: `--check` compares, a plain call writes the files."""
        self.ran.append(list(argv))
        key = next(key for key, script in install_machine.GENERATORS.items()
                   if argv[1].endswith(script))
        files = GENERATED[key]
        if "--check" in argv:
            same = all((Path(cwd) / name).is_file() for name in files)
            return (0, "", "") if same else (2, "", "ai-tools: a file differs\n")
        if self.codes.get("generate", 0) != 0:
            return self.codes["generate"], "", "ai-tools-local: the local file is wrong\n"
        for name in files:
            (Path(cwd) / name).parent.mkdir(parents=True, exist_ok=True)
            (Path(cwd) / name).write_text("generated\n", encoding="utf-8")
        self.generated.append(key)
        return 0, "".join(f"wrote {name}\n" for name in files), ""


class Run:
    """One machine to run the installer on, and what it printed."""

    def __init__(self, tmp_path: Path, root: Path, **codes: int):
        self.tmp_path, self.root = tmp_path, root
        self.commands = FakeCommands(tmp_path, **codes)
        self.lines: list[str] = []
        self.asked: list[str] = []
        # A part of a question -> the answer, or the answers in turn when it is asked again.
        self.answers: dict[str, str | list[str]] = {}
        self.environ = {"HOME": str(tmp_path / "home"),
                        "PATH": f"{tmp_path / 'home' / '.local' / 'bin'}:/usr/bin:/bin"}
        self.interactive, self.as_root, self.has_apt, self.platform = True, False, True, "linux"
        self.listed: list[str] | None = None    # what a model server answers; None: nothing
        self.asked_servers: list[tuple[str, str]] = []
        self.plugin_runs = 0                    # the AI tool plugins step: no test installs one
        self.plugins_left: list[str] = []       # its fallback lines

    def plugins(self, environ, out) -> list[str]:
        self.plugin_runs += 1
        for line in self.plugins_left:
            out(line)
        return list(self.plugins_left)

    def models(self, address: str, key: str) -> list[str] | None:
        self.asked_servers.append((address, key))
        return self.listed

    def ask(self, question: str) -> str:
        self.asked.append(question)
        for part, answer in self.answers.items():
            if part in question:
                if isinstance(answer, list):
                    answer = answer.pop(0)
                if answer == "<closed>":
                    raise EOFError
                return answer
        raise AssertionError(f"a question nobody planned for: {question}")

    def machine(self) -> install_machine.Machine:
        return install_machine.Machine(
            root=self.root, platform=self.platform, environ=self.environ,
            interactive=self.interactive, as_root=self.as_root, has_apt=self.has_apt,
            ask=self.ask, out=self.lines.append, commands=self.commands, models=self.models,
            plugins=self.plugins)

    def install(self, *argv: str) -> int:
        self.lines.clear()
        return install_machine.main(list(argv), self.machine())

    @property
    def text(self) -> str:
        return "\n".join(self.lines)

    @property
    def record(self) -> machine_record.Record | None:
        return machine_record.load(self.root)

    def sudo_lines(self) -> list[str]:
        return [argv[-1] for argv in self.commands.ran
                if argv[0] in ("sudo", "/bin/sh", "/usr/bin/env")]

    def made(self, *targets: str) -> bool:
        """Did exactly these make targets run, in this order? No argument: none ran."""
        return [argv for argv in self.commands.ran if argv[0] == "make"] == [
            ["make", *target.split()] for target in targets]
