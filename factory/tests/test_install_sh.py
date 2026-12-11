import os
import re
import shutil
import subprocess
from pathlib import Path

from make_helpers import makefile_text
from tools import load_tools

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "install.sh"
REAL_COMMANDS = ("sh", "dirname", "sed", "cat", "mkdir", "chmod")
FAKE_UV = """#!/bin/sh
{
  for word in "$@"; do echo "arg:$word"; done
  echo "folder:$(pwd)"
  echo "installed-uv:${FACTORY_INSTALLED_UV:-}"
  echo "original-path:$FACTORY_ORIGINAL_PATH"
  echo "path:$PATH"
  echo "pnpm-home:$PNPM_HOME"
  echo "unbuffered:${PYTHONUNBUFFERED:-}"
} > "$SEEN"
exit 7
"""


class Stage:
    """A copy of install.sh next to a Makefile, a home folder, and a PATH that holds only
    stand-ins. No download, no real uv: the stand-in for curl prints a tiny installer."""

    def __init__(self, tmp_path, *, uv=False, curl="works", system="Linux", folder="repo",
                 makefile="UV_VERSION := 9.9.9\n"):
        self.repo, self.home, self.bin = tmp_path / folder, tmp_path / "home", tmp_path / "bin"
        for path in (self.repo, self.home, self.bin):
            path.mkdir()
        shutil.copy(SCRIPT, self.repo / "install.sh")
        (self.repo / "factory").mkdir()
        (self.repo / "factory" / "factory.mk").write_text(makefile, encoding="utf-8")
        self.seen, self.curl_seen = tmp_path / "seen.txt", tmp_path / "curl.txt"
        for name in REAL_COMMANDS:
            (self.bin / name).symlink_to(shutil.which(name))
        self._command("uname", f"#!/bin/sh\necho {system}\n")
        if uv:
            self._command("uv", FAKE_UV)
        if curl != "missing":
            installer = tmp_path / "uv-installer.sh"
            installer.write_text(
                'mkdir -p "$HOME/.local/bin"\n'
                f'cat > "$HOME/.local/bin/uv" <<\'END\'\n{FAKE_UV}END\n'
                'chmod +x "$HOME/.local/bin/uv"\n' if curl == "works" else "", encoding="utf-8")
            self._command("curl", f'#!/bin/sh\necho "$@" > "{self.curl_seen}"\n'
                                  f'cat "{installer}"\n')

    def _command(self, name, text):
        (self.bin / name).write_text(text, encoding="utf-8")
        (self.bin / name).chmod(0o755)

    def run(self, *args, **more):
        env = {"PATH": str(self.bin), "HOME": str(self.home), "SEEN": str(self.seen), **more}
        return subprocess.run(["/bin/sh", str(self.repo / "install.sh"), *args], env=env,
                              cwd=self.home, capture_output=True, text=True, check=False)

    def saw(self):
        lines = self.seen.read_text(encoding="utf-8").splitlines()
        args = [line[4:] for line in lines if line.startswith("arg:")]
        rest = dict(line.split(":", 1) for line in lines if not line.startswith("arg:"))
        return args, rest


HANDOVER = ["run", "--frozen", "--project", "factory", "python",
            "factory/scripts/install_machine.py"]


def test_every_argument_is_handed_to_the_python_stage_from_the_top_of_the_repository(tmp_path):
    stage = Stage(tmp_path, uv=True)
    done = stage.run("--setup", "qwen-code", "--yes")
    args, rest = stage.saw()
    assert args == [*HANDOVER, "--setup", "qwen-code", "--yes"]
    assert rest["folder"] == str(stage.repo)
    assert done.returncode == 7             # the exit code of the python stage is the answer


def test_a_folder_and_an_argument_with_a_space_arrive_whole(tmp_path):
    stage = Stage(tmp_path, uv=True, folder="my repo")
    stage.run("--setup", "two words")
    args, rest = stage.saw()
    assert args[-2:] == ["--setup", "two words"] and rest["folder"] == str(stage.repo)


def test_the_folders_of_the_makefile_are_put_on_the_path_and_the_old_path_is_kept(tmp_path):
    stage = Stage(tmp_path, uv=True)
    stage.run()
    _, rest = stage.saw()
    home = stage.home
    assert rest["path"] == (f"{home}/.local/bin:{home}/.local/share/pnpm:"
                            f"{home}/.local/share/pnpm/bin:{stage.bin}")
    assert rest["original-path"] == str(stage.bin)
    assert rest["pnpm-home"] == f"{home}/.local/share/pnpm"
    makefile = makefile_text()
    assert "export PNPM_HOME := $(HOME)/.local/share/pnpm" in makefile
    assert "export PATH := $(HOME)/.local/bin:$(PNPM_HOME):$(PNPM_HOME)/bin:$(PATH)" in makefile


def test_with_uv_there_nothing_is_downloaded_and_no_install_line_is_printed(tmp_path):
    stage = Stage(tmp_path, uv=True)
    done = stage.run()
    assert not stage.curl_seen.exists() and "install" not in done.stdout
    assert stage.saw()[1]["installed-uv"] == ""


def test_a_missing_uv_is_installed_at_the_version_of_factory_mk(tmp_path):
    stage = Stage(tmp_path)
    done = stage.run("--yes")
    assert stage.curl_seen.read_text().split()[-1] == "https://astral.sh/uv/9.9.9/install.sh"
    assert done.stdout.splitlines()[0] == "install   uv"
    args, rest = stage.saw()
    assert args == [*HANDOVER, "--yes"] and rest["installed-uv"] == "1"


def test_install_sh_and_the_makefile_cannot_disagree_on_the_version_of_uv(tmp_path):
    # One source: factory/factory.mk. install.sh holds no version number of its own.
    assert re.search(r"\d+\.\d+\.\d+", SCRIPT.read_text(encoding="utf-8")) is None
    stage = Stage(tmp_path, makefile="SHELL := /bin/sh\nUV_VERSION := 1.2.3\n\nsetup:\n")
    stage.run()
    assert "/uv/1.2.3/install.sh" in stage.curl_seen.read_text()
    makefile = makefile_text()
    pinned = re.search(r"^UV_VERSION := (\S+)$", makefile, re.MULTILINE).group(1)
    tools = {tool.name: tool for tool in load_tools(ROOT / "factory" / "tools.yaml")}
    assert tools["uv"].version == pinned


def test_a_factory_mk_without_the_version_line_stops_with_2(tmp_path):
    stage = Stage(tmp_path, makefile="setup:\n")
    done = stage.run()
    assert done.returncode == 2 and "UV_VERSION" in done.stdout
    assert not stage.curl_seen.exists() and not stage.seen.exists()


def test_without_curl_the_install_command_is_printed_and_the_run_stops(tmp_path):
    stage = Stage(tmp_path, curl="missing")
    done = stage.run()
    assert done.returncode == 1 and not stage.seen.exists()
    assert "curl is missing" in done.stdout
    assert "sudo apt-get install -y curl ca-certificates" in done.stdout


def test_on_macos_the_hint_for_curl_is_the_one_of_bootstrap(tmp_path):
    done = Stage(tmp_path, curl="missing", system="Darwin").run()
    assert done.returncode == 1 and "xcode-select --install" in done.stdout


def test_a_download_that_installs_nothing_fails_clearly(tmp_path):
    stage = Stage(tmp_path, curl="broken")
    done = stage.run()
    assert done.returncode == 1 and "FAILED    uv" in done.stdout and not stage.seen.exists()


def test_another_system_stops_as_in_bootstrap(tmp_path):
    done = Stage(tmp_path, uv=True, system="Windows_NT").run()
    assert done.returncode == 1 and "On Windows, use WSL." in done.stdout
    assert "On Windows, use WSL." in (ROOT / "bootstrap.sh").read_text(encoding="utf-8")


def test_an_uninstall_does_not_install_uv_first(tmp_path):
    stage = Stage(tmp_path)
    done = stage.run("--uninstall", "--yes")
    assert done.returncode == 1 and "Nothing was removed." in done.stdout
    assert not stage.curl_seen.exists() and not stage.seen.exists()


def test_the_file_can_be_run_and_is_plain_sh():
    assert os.access(SCRIPT, os.X_OK)
    assert SCRIPT.read_text(encoding="utf-8").startswith("#!/bin/sh\n")
    assert subprocess.run(["/bin/sh", "-n", str(SCRIPT)], check=False).returncode == 0
    assert "[[" not in SCRIPT.read_text(encoding="utf-8")


def test_the_lines_of_the_installer_are_not_held_back_when_the_output_is_a_pipe(tmp_path):
    # Found on a fresh machine (P2-S32): through `tee`, a line came after the output of the
    # command it announced. Python holds its lines back when the output is not a terminal.
    stage = Stage(tmp_path, uv=True)
    stage.run()
    assert stage.saw()[1]["unbuffered"] == "1"


def test_the_path_before_factory_setup_added_its_folder_is_kept_432(tmp_path):
    """./factory-setup puts ~/.local/bin in front before it starts ./install.sh, and hands over
    the person's PATH from before that: the installer reads that one to know whether a new
    terminal finds the AI tools (#432)."""
    stage = Stage(tmp_path, uv=True)
    stage.run(FACTORY_ORIGINAL_PATH="/the/persons/own:/usr/bin")
    assert stage.saw()[1]["original-path"] == "/the/persons/own:/usr/bin"
