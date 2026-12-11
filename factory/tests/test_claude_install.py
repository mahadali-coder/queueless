"""Issue #408: Claude Code is updated the way it was installed, never by a second installer."""
import os
from pathlib import Path

import doctor
import install_machine
from installer_helpers import Run, have, make_project
from tools import Tool, load_tools

REAL = Path(__file__).resolve().parents[2]
NATIVE = "fetch_tool.py --name claude-2.1.309-setup ... install latest"     # a stand-in line


def claude_tool(install=NATIVE) -> Tool:
    return Tool(name="claude-code", kind="ai-tool", version="2.1.309", version_rule="minimum",
                purpose="The main AI coding tool", added_in_phase=1,
                source="https://code.claude.com/docs/en/setup", verify="claude --version",
                licence="Anthropic Commercial Terms", base=True,
                install={"linux": install, "macos": install},
                uninstall={"linux": "rm -f launcher", "macos": "rm -f launcher"})


def program(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\necho '2.1.104 (Claude Code)'\n", encoding="utf-8")
    path.chmod(0o755)
    return path


def link(launcher: Path, target: Path) -> dict[str, str]:
    """`launcher` points at `target`; the environment of a machine with only that on PATH."""
    launcher.parent.mkdir(parents=True, exist_ok=True)
    launcher.symlink_to(target)
    return {"PATH": str(launcher.parent), "HOME": str(launcher.parents[2])}


def native(tmp_path: Path) -> dict[str, str]:
    home = tmp_path / "home"
    target = program(home / ".local/share/claude/versions/2.1.104")
    return link(home / ".local/bin/claude", target)


def npm(tmp_path: Path, prefix: Path | None = None) -> dict[str, str]:
    home = tmp_path / "home"
    prefix = prefix or home / ".local"
    target = program(prefix / "lib/node_modules/@anthropic-ai/claude-code/bin/claude.exe")
    environ = link(prefix / "bin/claude", target)
    return {**environ, "HOME": str(home)}


def test_a_native_install_is_found_and_updated_by_its_own_pinned_install(tmp_path):
    environ = native(tmp_path)
    found = doctor.find_claude(environ)
    assert found is not None and found.kind == "native"
    assert doctor.change_command(claude_tool(), "macos", environ) == "claude install latest"


def test_a_failed_native_update_points_to_anthropics_installer_not_to_npm(tmp_path):
    environ = native(tmp_path)
    todo = doctor.failed_todo(claude_tool(), "macos", environ)
    assert NATIVE in todo and "npm" not in todo and "claude install" not in todo


def test_an_npm_install_in_the_home_folder_is_updated_by_npm_there(tmp_path):
    environ = npm(tmp_path)
    found = doctor.find_claude(environ)
    assert found is not None and found.kind == "npm"
    assert doctor.change_command(claude_tool(), "linux", environ) == (
        'npm install -g --prefix "$HOME/.local" @anthropic-ai/claude-code@latest')
    # The uninstall follows what the factory recorded, not what the PATH finds (review M5).
    recorded = 'npm install -g --prefix "$HOME/.local" @anthropic-ai/claude-code'
    assert doctor.uninstall_command(claude_tool(), "linux", recorded) == (
        'npm uninstall -g --prefix "$HOME/.local" @anthropic-ai/claude-code')


def test_an_npm_install_elsewhere_is_updated_with_its_own_prefix(tmp_path):
    environ = npm(tmp_path, prefix=tmp_path / "node global")
    command = doctor.change_command(claude_tool(), "linux", environ)
    assert command == (f"npm install -g --prefix '{tmp_path / 'node global'}' "
                       "@anthropic-ai/claude-code@latest")


def test_a_failed_npm_update_offers_the_move_to_anthropics_installer(tmp_path):
    environ = npm(tmp_path)
    todo = doctor.failed_todo(claude_tool(), "linux", environ)
    uninstall = 'npm uninstall -g --prefix "$HOME/.local" @anthropic-ai/claude-code'
    assert uninstall in todo and NATIVE in todo
    assert todo.index(uninstall) < todo.index(NATIVE)
    assert "npm install" not in todo


def test_a_homebrew_install_is_upgraded_by_homebrew(tmp_path):
    target = program(tmp_path / "opt/homebrew/Caskroom/claude-code@latest/2.1.104/claude")
    environ = link(tmp_path / "opt/homebrew/bin/claude", target)
    assert doctor.find_claude(environ).kind == "homebrew"
    assert doctor.change_command(claude_tool(), "macos", environ) == (
        "brew upgrade --cask claude-code@latest")
    todo = doctor.failed_todo(claude_tool(), "macos", environ)
    assert "brew uninstall --cask claude-code@latest" in todo and NATIVE in todo


def test_a_cask_name_is_quoted_for_the_shell(tmp_path):
    target = program(tmp_path / "opt/homebrew/Caskroom/odd cask;x/2.1.104/claude")
    environ = link(tmp_path / "opt/homebrew/bin/claude", target)
    assert doctor.change_command(claude_tool(), "macos", environ) == (
        "brew upgrade --cask 'odd cask;x'")


def test_an_npm_package_with_no_known_prefix_is_another_kind(tmp_path):
    """Review M3: bun's global folder has no lib/ before node_modules, and another scope
    that starts with the same letters is not Anthropic's."""
    bun = program(tmp_path / "home/.bun/install/global/node_modules/@anthropic-ai/claude-code/"
                             "bin/claude.exe")
    environ = link(tmp_path / "home/.bun/bin/claude", bun)
    assert doctor.find_claude(environ).kind == "other"
    assert doctor.change_command(claude_tool(), "linux", environ) is None
    other = program(tmp_path / "p/lib/node_modules/@anthropic-ai-fork/claude-code/claude")
    assert doctor.find_claude(link(tmp_path / "p/bin/claude", other)).kind == "other"


def test_an_install_of_another_kind_is_left_to_the_person(tmp_path):
    program(tmp_path / "usr/bin/claude")
    environ = {"PATH": str(tmp_path / "usr/bin"), "HOME": str(tmp_path / "home")}
    assert doctor.find_claude(environ).kind == "other"
    assert doctor.change_command(claude_tool(), "linux", environ) is None
    assert str(tmp_path / "usr/bin/claude") in doctor.failed_todo(
        claude_tool(), "linux", environ)


def test_with_no_claude_the_tool_list_line_installs_it(tmp_path):
    environ = {"PATH": str(tmp_path), "HOME": str(tmp_path)}
    assert doctor.find_claude(environ) is None
    assert doctor.change_command(claude_tool(), "linux", environ) == NATIVE
    assert doctor.uninstall_command(claude_tool(), "linux", NATIVE) == "rm -f launcher"
    todo = doctor.failed_todo(claude_tool(), "linux", environ)
    assert NATIVE in todo and "troubleshoot" in todo


def test_another_tool_keeps_its_own_lines(tmp_path):
    environ = native(tmp_path)
    other = claude_tool(install="echo qwen")
    other = Tool(**{**other.__dict__, "name": "qwen-code"})
    assert doctor.change_command(other, "linux", environ) == "echo qwen"
    assert doctor.failed_todo(other, "linux", environ) == (
        "Install qwen-code yourself, then run ./install.sh again: echo qwen")


# From Anthropic's manifest.json of 2.1.309; its GPG signature was checked (reviews I1, N2).
SIGNED = {
    "linux": {"x86_64": ("linux-x64",
                         "4d704a8aecbe038affa3000f498ae17c1b4f753add8facb8764120affc99b658"),
              "aarch64": ("linux-arm64",
                          "9796dd26899337f687739a0b39a7353b639f062a3436a7b941fcf19a1b757a9b")},
    "macos": {"arm64": ("darwin-arm64",
                        "5eadc0009cdcdbc0d06e58110d7b2baf88ced6088b1c33a60a21217fe410619c"),
              "x86_64": ("darwin-x64",
                         "200e0d775ae55c040db3bb8db8de3e22efcddbd7e0abff5ab50dd10f6853425d")}}
SETUP = '"$HOME/.local/bin/claude-2.1.309-setup"'


def claude_line(platform: str) -> str:
    tool = next(t for t in load_tools(REAL / "factory/tools.yaml") if t.name == "claude-code")
    return tool.install[platform]


def test_the_tool_list_fetches_the_pinned_binary_and_runs_only_that():
    """Review I1: no installer script piped to a shell; the release binary of 2.1.309,
    checked against a SHA-256 pinned here, runs `install latest` (#432: Anthropic's installer
    then fetches and checks the newest release) and is deleted.
    Review N2: x64 and arm64 on both systems. Review N1: all in ( ), so `exit` ends only it."""
    tool = next(t for t in load_tools(REAL / "factory/tools.yaml") if t.name == "claude-code")
    assert tool.version == "2.1.309"
    for platform, machines in SIGNED.items():
        line = tool.install[platform]
        for folder, sha in machines.values():
            assert f"p={folder} s={sha} ;;" in line
        assert line.startswith("( case \"$(uname -m)\" in ") and line.endswith("; exit $code )")
        assert ("uv run --frozen --project factory python factory/scripts/fetch_tool.py "
                "--name claude-2.1.309-setup --sha256 \"$s\" --url \"https://downloads.claude.ai/"
                f"claude-code-releases/2.1.309/$p/claude\" && {SETUP} install latest; "
                f"code=$?; rm -f {SETUP}; exit $code )") in line
        # #432: the pinned binary installs the newest release, never a fixed one.
        assert "install 2.1.309" not in line
        assert "curl" not in line and "| bash" not in line and "npm" not in line
        assert "docs/guides/troubleshooting.md" in line
        assert "$HOME/.local/share/claude" in tool.uninstall[platform]
    assert "ld-musl" in tool.install["linux"] and "ld-musl" not in tool.install["macos"]
    # Re-review 2 R1: one file, no glob (an unmatched glob is an error in zsh).
    assert '[ -e "/lib/ld-musl-$(uname -m).so.1" ]' in tool.install["linux"]
    assert "ld-musl-*" not in tool.install["linux"]


def fake_machine(tmp_path, machine="x86_64", code="0"):
    """A home, a uv that writes a stand-in binary, and a uname that says `machine`."""
    home, bin_dir = tmp_path / "home", tmp_path / "bin"
    (home / ".local/bin").mkdir(parents=True, exist_ok=True)
    bin_dir.mkdir(exist_ok=True)
    setup = home / ".local/bin/claude-2.1.309-setup"
    uv = bin_dir / "uv"
    uv.write_text(f"#!/bin/sh\necho \"$*\" > {tmp_path}/uv-args\n"
                  f"printf '#!/bin/sh\\necho \"$*\" > {tmp_path}/ran; "
                  f"exit $CODE\\n' > '{setup}'\nchmod +x '{setup}'\n")
    uname = bin_dir / "uname"
    uname.write_text(f"#!/bin/sh\necho {machine}\n")
    for program in (uv, uname):
        program.chmod(0o755)
    env = {"HOME": str(home), "PATH": f"{bin_dir}:/usr/bin:/bin", "CODE": code}
    return env, setup


def test_the_install_line_runs_the_fetched_binary_and_always_deletes_it(tmp_path):
    """The line itself, with stand-ins for uv and the binary: exit code of the install, and no
    download left behind, also when the install fails."""
    import subprocess
    for code in ("0", "3"):
        env, setup = fake_machine(tmp_path, "x86_64", code)
        done = subprocess.run(claude_line("macos"), shell=True, cwd=tmp_path, check=False,
                              env=env)
        assert done.returncode == int(code)
        assert (tmp_path / "ran").read_text().strip() == "install latest"
        assert "--sha256 " + SIGNED["macos"]["x86_64"][1] in (tmp_path / "uv-args").read_text()
        assert "/darwin-x64/claude" in (tmp_path / "uv-args").read_text()
        assert not setup.exists()


def test_pasted_in_a_shell_the_line_leaves_that_shell_running(tmp_path):
    """Review N1: `exit $code` ends only the ( ) of the line, not the person's shell."""
    import subprocess
    env, _ = fake_machine(tmp_path, "aarch64", "3")
    done = subprocess.run(["bash", "-c", claude_line("macos") + "\necho still-here $?"],
                          cwd=tmp_path, env=env, capture_output=True, text=True, check=False)
    assert done.stdout.strip() == "still-here 3"
    assert "/darwin-arm64/claude" in (tmp_path / "uv-args").read_text()


def test_on_a_machine_with_no_pinned_binary_the_line_says_so_and_downloads_nothing(tmp_path):
    """Review N2: another processor gets a sentence and the troubleshooting guide."""
    import subprocess
    env, _ = fake_machine(tmp_path, "riscv64")
    done = subprocess.run(claude_line("linux"), shell=True, cwd=tmp_path, env=env,
                          capture_output=True, text=True, check=False)
    assert done.returncode == 3
    assert "does not cover this machine (riscv64)" in done.stderr
    assert "docs/guides/troubleshooting.md" in done.stderr
    assert not (tmp_path / "uv-args").exists()


def test_the_still_to_do_line_never_repeats_the_line_on_such_a_machine(tmp_path, monkeypatch):
    environ = native(tmp_path)
    for machine, musl in (("riscv64", False), ("x86_64", True)):
        monkeypatch.setattr(doctor, "this_machine", lambda m=machine, x=musl: (m, x))
        todo = doctor.failed_todo(real_claude(), "linux", environ)
        assert "has no binary for this machine" in todo and "troubleshooting.md" in todo
        assert "fetch_tool.py" not in todo
    monkeypatch.setattr(doctor, "this_machine", lambda: ("arm64", False))
    todo = doctor.failed_todo(real_claude(), "macos", {"PATH": ""})
    assert "the pinned release binary, in the project folder, in bash or zsh: ( case" in todo


def real_claude():
    return next(t for t in load_tools(REAL / "factory/tools.yaml") if t.name == "claude-code")


# --- ./install.sh, step 3 -------------------------------------------------------------------

def installer_run(tmp_path, environ) -> Run:
    run = Run(tmp_path, make_project(tmp_path))
    have(run.tmp_path, "make", "gh", "uv", "scanner")
    run.environ = {**run.environ, "PATH": environ["PATH"] + os.pathsep + run.environ["PATH"]}
    return run


def test_install_sh_updates_a_native_claude_with_its_pinned_install(tmp_path, monkeypatch):
    run = installer_run(tmp_path, native(tmp_path))
    have(run.tmp_path, "claude-code", version="1.0.0")
    ran = []
    monkeypatch.setattr(run.commands, "shell", lambda line, cwd: ran.append(line) or 1)
    run.answers = {"Replace it?": ""}               # Enter: yes
    assert run.install() == 1
    assert ran == ["claude install latest"]
    assert run.asked == ["claude-code: found 1.0.0, wanted >= 1.2. "
                         "Replace it? [y/n, Enter = y] "]
    assert "update    claude-code: claude install latest" in run.text
    todo = run.text.split("Still for you to do:")[1]
    assert "echo 'claude-code 1.2.3'" in todo and "claude install" not in todo


def test_install_sh_asks_nothing_for_a_claude_it_cannot_update(tmp_path, monkeypatch):
    program(tmp_path / "usr/bin/claude")
    run = installer_run(tmp_path, {"PATH": str(tmp_path / "usr/bin")})
    have(run.tmp_path, "claude-code", version="1.0.0")
    monkeypatch.setattr(run.commands, "shell", lambda line, cwd: 1 / 0)
    assert run.install() == 1
    assert run.asked == []
    assert str(tmp_path / "usr/bin/claude") in run.text.split("Still for you to do:")[1]


def test_install_sh_says_no_without_a_terminal_even_where_enter_means_yes(tmp_path):
    run = installer_run(tmp_path, native(tmp_path))
    have(run.tmp_path, "claude-code", version="1.0.0")
    run.interactive = False
    assert run.install() == 1
    assert run.asked == [] and "skipped   claude-code (left at 1.0.0)" in run.text
    assert "To change it: claude install latest" in run.text


def test_the_installer_prompt_wording_matches_set_up():
    assert install_machine.REPLACE.endswith("Replace it? [y/n, Enter = y] ")


def test_make_doctor_says_the_command_that_fits_the_install(tmp_path, monkeypatch):
    environ = native(tmp_path)
    monkeypatch.setenv("PATH", environ["PATH"] + os.pathsep + "/usr/bin:/bin")
    tool = Tool(**{**claude_tool().__dict__, "verify": "echo '2.1.104 (Claude Code)'"})
    result = doctor.check_tool(tool, "macos", tmp_path)
    assert result.state == "wrong"
    assert result.action.endswith("to change it: claude install latest")
    program(tmp_path / "usr/bin/claude")
    monkeypatch.setenv("PATH", str(tmp_path / "usr/bin") + os.pathsep + "/usr/bin:/bin")
    result = doctor.check_tool(tool, "macos", tmp_path)
    assert "was not installed by Anthropic's installer" in result.action
