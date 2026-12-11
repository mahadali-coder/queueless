import subprocess

import install_tools
from tools import Tool


def fake_tool(tmp_path, name="demo", version="1.2", rule="minimum", installs="1.2.3", base=False):
    """A tool whose 'install' writes a version file and whose 'verify' reads it."""
    marker = tmp_path / f"{name}.version"
    install = f"echo '{name} {installs}' > '{marker}'"
    return Tool(
        name=name, kind="cli", version=version, version_rule=rule, purpose="A demo tool",
        added_in_phase=1, source="https://example.org/demo", verify=f"cat '{marker}'",
        licence="MIT", base=base, install={"linux": install, "macos": install},
    )


def setup(tmp_path, tools, **options):
    lines = []
    options.setdefault("ci", True)
    code = install_tools.run_setup(tools, "linux", tmp_path, out=lines.append, **options)
    return code, "\n".join(lines)


def test_installs_a_missing_tool(tmp_path):
    code, text = setup(tmp_path, [fake_tool(tmp_path)])
    assert code == 0
    assert "install   demo" in text
    assert (tmp_path / "demo.version").read_text().strip() == "demo 1.2.3"


def test_second_run_installs_nothing(tmp_path):
    tools = [fake_tool(tmp_path)]
    setup(tmp_path, tools)
    code, text = setup(tmp_path, tools)
    assert code == 0
    assert "install" not in text
    assert "ok        demo" in text


def test_a_missing_base_tool_fails_the_run(tmp_path):
    code, text = setup(tmp_path, [fake_tool(tmp_path, base=True)])
    assert code == 1
    assert "MISSING   demo" in text


def test_installs_what_it_can_before_it_reports_a_missing_base_tool(tmp_path):
    tools = [fake_tool(tmp_path, name="manual", base=True), fake_tool(tmp_path, name="auto")]
    code, text = setup(tmp_path, tools)
    assert code == 1
    assert (tmp_path / "auto.version").read_text().strip() == "auto 1.2.3"
    assert not (tmp_path / "manual.version").exists()
    assert text.index("install   auto") < text.index("Install these yourself")
    assert "manual" in text.split("Install these yourself")[1]


def test_lists_every_missing_base_tool_in_one_run(tmp_path):
    tools = [fake_tool(tmp_path, name="one", base=True), fake_tool(tmp_path, name="two", base=True),
             fake_tool(tmp_path, name="auto")]
    code, text = setup(tmp_path, tools)
    assert code == 1
    summary = text.split("Install these yourself")[1]
    assert "one:" in summary and "two:" in summary
    assert (tmp_path / "auto.version").exists()


def test_a_run_with_nothing_for_the_person_to_install_has_no_list(tmp_path):
    code, text = setup(tmp_path, [fake_tool(tmp_path)])
    assert code == 0
    assert "Install these yourself" not in text


def test_an_npm_install_tells_the_person_to_open_a_new_terminal(tmp_path):
    tool = fake_tool(tmp_path, base=True)
    npm = Tool(**{**tool.__dict__, "install": {"linux": "npm install -g demo",
                                               "macos": "npm install -g demo"}})
    code, text = setup(tmp_path, [npm])
    assert code == 1
    assert "Open a new terminal first" in text


def test_other_installs_do_not_mention_a_new_terminal(tmp_path):
    code, text = setup(tmp_path, [fake_tool(tmp_path, base=True)])
    assert "new terminal" not in text


def test_an_old_base_tool_says_the_system_package_may_be_too_old(tmp_path):
    (tmp_path / "demo.version").write_text("demo 1.0.0\n")
    code, text = setup(tmp_path, [fake_tool(tmp_path, base=True)])
    assert code == 1
    assert "found 1.0.0" in text
    assert "package from your system may be too old" in text


def test_fails_when_the_install_does_not_give_the_wanted_version(tmp_path):
    code, text = setup(tmp_path, [fake_tool(tmp_path, version="2.0", installs="1.2.3")])
    assert code == 1
    assert "FAILED    demo" in text


def test_in_ci_a_wrong_version_is_not_replaced(tmp_path):
    (tmp_path / "demo.version").write_text("demo 1.0.0\n")
    code, text = setup(tmp_path, [fake_tool(tmp_path)], ci=True)
    assert code == 1
    assert "WRONG     demo" in text
    assert (tmp_path / "demo.version").read_text().strip() == "demo 1.0.0"


def test_a_person_can_say_no(tmp_path):
    (tmp_path / "demo.version").write_text("demo 1.0.0\n")
    code, text = setup(tmp_path, [fake_tool(tmp_path)], ci=False, ask=lambda question: "n")
    assert code == 1
    assert "skipped   demo" in text
    assert (tmp_path / "demo.version").read_text().strip() == "demo 1.0.0"


def test_a_person_can_say_yes(tmp_path):
    (tmp_path / "demo.version").write_text("demo 1.0.0\n")
    code, _ = setup(tmp_path, [fake_tool(tmp_path)], ci=False, ask=lambda question: "y")
    assert code == 0
    assert (tmp_path / "demo.version").read_text().strip() == "demo 1.2.3"


def test_enter_replaces_a_tool_below_the_minimum_and_the_question_says_so(tmp_path):
    (tmp_path / "demo.version").write_text("demo 1.0.0\n")
    asked = []
    code, _ = setup(tmp_path, [fake_tool(tmp_path)], ci=False,
                    ask=lambda question: asked.append(question) or "")
    assert code == 0 and (tmp_path / "demo.version").read_text().strip() == "demo 1.2.3"
    assert asked == ["demo: found 1.0.0, wanted >= 1.2. Replace it? [y/n, Enter = y] "]


def test_no_terminal_to_answer_counts_as_no(tmp_path):
    def no_terminal(question):
        raise EOFError

    (tmp_path / "demo.version").write_text("demo 1.0.0\n")
    code, text = setup(tmp_path, [fake_tool(tmp_path)], ci=False, ask=no_terminal)
    assert code == 1
    assert "skipped   demo" in text


def test_is_ci_accepts_one_and_true():
    assert install_tools.is_ci({"CI": "1"}) is True
    assert install_tools.is_ci({"CI": "true"}) is True
    assert install_tools.is_ci({"CI": "TRUE"}) is True
    assert install_tools.is_ci({"CI": "0"}) is False
    assert install_tools.is_ci({"CI": ""}) is False
    assert install_tools.is_ci({}) is False


def test_env_file_is_created_from_the_example(tmp_path):
    (tmp_path / ".env.example").write_text("NAME=\n")
    assert install_tools.ensure_env_file(tmp_path) is True
    assert (tmp_path / ".env").read_text() == "NAME=\n"


def test_a_new_env_file_leaves_the_docker_only_telemetry_address_empty(tmp_path):
    """Issue #258: the example's OpenObserve address works only inside Docker; `make dev` reads
    .env, so a fresh .env must leave telemetry off."""
    (tmp_path / ".env.example").write_text(
        "# a comment\nOTEL_EXPORTER_OTLP_ENDPOINT=http://openobserve:5080/api/default\nNAME=\n")
    assert install_tools.ensure_env_file(tmp_path) is True
    assert (tmp_path / ".env").read_text() == "# a comment\nOTEL_EXPORTER_OTLP_ENDPOINT=\nNAME=\n"


def test_an_existing_env_file_is_never_overwritten(tmp_path):
    (tmp_path / ".env.example").write_text("NAME=\n")
    (tmp_path / ".env").write_text("NAME=mine\n")
    assert install_tools.ensure_env_file(tmp_path) is False
    assert (tmp_path / ".env").read_text() == "NAME=mine\n"


def test_git_is_pointed_at_the_hooks_folder(tmp_path):
    subprocess.run(["git", "-C", str(tmp_path), "init", "-q"], check=True)
    assert install_tools.point_git_hooks(tmp_path) is True
    done = subprocess.run(["git", "-C", str(tmp_path), "config", "core.hooksPath"],
                          capture_output=True, text=True)
    assert done.stdout.strip() == ".githooks"


def test_a_folder_that_is_not_a_git_repository_is_left_alone(tmp_path):
    assert install_tools.point_git_hooks(tmp_path) is False


class FakeStdin:
    def __init__(self, tty):
        self.tty = tty

    def isatty(self):
        return self.tty


def test_without_a_terminal_no_question_is_asked():
    def must_not_be_called(question):
        raise AssertionError("asked a question with no terminal")

    ask = install_tools.choose_ask(FakeStdin(tty=False), must_not_be_called)
    assert ask("Replace it? [y/n, Enter = y] ") == "n"     # not Enter: that would be a yes


def test_with_a_terminal_the_person_is_asked():
    ask = install_tools.choose_ask(FakeStdin(tty=True), lambda question: "y")
    assert ask("Replace it? [y/n, Enter = y] ") == "y"


def test_an_out_of_date_lock_file_is_never_fixed_by_setup(tmp_path):
    (tmp_path / "x.lock").write_text("lock")
    marker = tmp_path / "installed"
    group = Tool(
        name="libs", kind="library-group", version="locked", version_rule="exact",
        purpose="Libraries", added_in_phase=1, source="https://example.org", verify="false",
        licence="MIT", lock_file="x.lock",
        install={"linux": f"touch '{marker}'", "macos": f"touch '{marker}'"},
    )
    code, text = setup(tmp_path, [group], ci=False, ask=lambda question: "y")
    assert code == 1
    assert "WRONG     libs" in text
    assert "uv lock --project ." in text
    assert not marker.exists()


def checked_by_installing(tmp_path):
    """A library group whose check is its own install command, like the pnpm packages.

    The stand-in command fails the first time it runs, as pnpm does before it is installed,
    and passes from the second time on.
    """
    (tmp_path / "pnpm-lock.yaml").write_text("lock")
    marker = tmp_path / "node_modules"
    command = f"if [ -e '{marker}' ]; then true; else touch '{marker}'; false; fi"
    group = Tool(
        name="jslibs", kind="library-group", version="locked", version_rule="exact",
        purpose="Libraries", added_in_phase=1, source="https://example.org", verify=command,
        licence="MIT", lock_file="pnpm-lock.yaml",
        install={"linux": command, "macos": command},
    )
    return group, marker


def test_a_library_group_that_is_checked_by_installing_is_installed_by_setup(tmp_path):
    group, marker = checked_by_installing(tmp_path)
    code, text = setup(tmp_path, [group])
    assert code == 0, text
    assert "install   jslibs" in text


def test_the_second_run_installs_no_library_group(tmp_path):
    group, _ = checked_by_installing(tmp_path)
    setup(tmp_path, [group])
    code, text = setup(tmp_path, [group])
    assert code == 0
    assert "install   " not in text
    assert "ok        jslibs" in text


def test_a_dev_tool_is_not_installed_in_ci(tmp_path):
    dev = fake_tool(tmp_path)
    dev = Tool(**{**dev.__dict__, "needed": "dev"})
    code, text = setup(tmp_path, [dev], ci=True)
    assert code == 0
    assert "skipped   demo" in text
    assert not (tmp_path / "demo.version").exists()


def test_an_optional_tool_is_never_installed(tmp_path):
    optional = fake_tool(tmp_path)
    optional = Tool(**{**optional.__dict__, "needed": "optional"})
    code, text = setup(tmp_path, [optional], ci=False, ask=lambda question: "y")
    assert code == 0
    assert "skipped   demo (optional: not installed)" in text
    assert not (tmp_path / "demo.version").exists()


def test_main_tells_setup_when_it_runs_in_ci(monkeypatch):
    seen = []
    monkeypatch.setattr(install_tools, "load_tools", lambda path: [])
    monkeypatch.setattr(install_tools, "platform_key", lambda: "linux")
    monkeypatch.setattr(install_tools, "run_setup",
                        lambda tools, platform, root, *, ci, ask: seen.append(ci) or 0)
    monkeypatch.setenv("CI", "1")
    install_tools.main([])
    monkeypatch.setenv("CI", "false")
    install_tools.main([])
    assert seen == [True, False]


def test_the_install_command_gets_the_checksum_for_this_system(tmp_path):
    seen = tmp_path / "seen.txt"
    command = f'echo "demo 1.0 $TOOL_CHECKSUM" > {seen}'
    missing = Tool(
        name="demo", kind="cli", version="1.0", version_rule="minimum", purpose="A demo tool",
        added_in_phase=1, source="https://example.org/demo", verify=f"cat {seen}", licence="MIT",
        checksum={"linux": "a" * 64, "macos": "b" * 64},
        install={"linux": command, "macos": command},
    )
    code = install_tools.run_setup([missing], "linux", tmp_path, ci=True, out=lambda line: None)
    assert code == 0
    assert "a" * 64 in seen.read_text()


# --- Node.js, when the pnpm on this machine was not put there by make setup ----------------

def foreign_pnpm(monkeypatch, tmp_path):
    where = tmp_path / "system-bin"
    where.mkdir()
    (where / "pnpm").write_text("#!/bin/sh\n")
    (where / "pnpm").chmod(0o755)
    monkeypatch.setenv("PNPM_HOME", str(tmp_path / "own-pnpm"))
    monkeypatch.setenv("PATH", f"{where}:/usr/bin:/bin")


def test_node_is_not_installed_with_a_pnpm_that_cannot_do_it_and_the_person_is_told_what_to_do(
        monkeypatch, tmp_path):
    foreign_pnpm(monkeypatch, tmp_path)
    node = fake_tool(tmp_path, name="node", version="22", installs="18.19.1")
    code, text = setup(tmp_path, [node])
    assert code == 1
    assert not (tmp_path / "node.version").exists()          # its install command did not run
    assert "FAILED" not in text
    assert "MISSING   node" in text
    listed = text.split("Install these yourself")[1]
    assert "node:" in listed and "not installed by make setup" in listed
    assert "https://example.org/demo" in listed


def test_old_node_with_such_a_pnpm_is_not_replaced_and_no_question_is_asked(
        monkeypatch, tmp_path):
    foreign_pnpm(monkeypatch, tmp_path)
    node = fake_tool(tmp_path, name="node", version="22", installs="18.19.1")
    (tmp_path / "node.version").write_text("node 18.19.1\n")
    asked = []
    code, text = setup(tmp_path, [node], ci=False,
                       ask=lambda question: asked.append(question) or "")
    assert code == 1 and asked == []
    assert "WRONG     node: found 18.19.1" in text and "not installed by make setup" in text
    assert (tmp_path / "node.version").read_text() == "node 18.19.1\n"


def test_node_is_installed_as_before_when_the_pnpm_is_the_one_of_make_setup(
        monkeypatch, tmp_path):
    monkeypatch.setenv("PNPM_HOME", str(tmp_path / "own-pnpm"))
    monkeypatch.setenv("PATH", "/usr/bin:/bin")         # no pnpm at all
    node = fake_tool(tmp_path, name="node", version="22", installs="22.1.0")
    code, text = setup(tmp_path, [node])
    assert code == 0 and "install   node" in text


# --- issue #408: the shell whose start file an installer writes to (pnpm) --------------------

def test_the_installer_shell_is_the_persons_own():
    assert install_tools.installer_shell({"SHELL": "/bin/zsh"}, "macos") == "/bin/zsh"
    assert install_tools.installer_shell({"SHELL": "/usr/bin/bash"}, "linux") == "/usr/bin/bash"
    assert install_tools.installer_shell({"SHELL": "/opt/homebrew/bin/fish"}, "macos") == (
        "/opt/homebrew/bin/fish")


def test_with_no_shell_or_an_unknown_one_the_systems_default_is_taken():
    assert install_tools.installer_shell({}, "macos") == "/bin/zsh"
    assert install_tools.installer_shell({}, "linux") == "/bin/bash"
    assert install_tools.installer_shell({"SHELL": "/bin/tcsh"}, "macos") == "/bin/zsh"
    assert install_tools.installer_shell({"SHELL": "/bin/sh"}, "linux") == "/bin/bash"


def test_an_install_line_runs_with_the_persons_shell(tmp_path):
    marker = tmp_path / "shell.txt"
    tool = fake_tool(tmp_path)
    line = f"echo \"$SHELL\" > '{marker}' && {tool.install['linux']}"
    tool = Tool(**{**tool.__dict__, "install": {"linux": line, "macos": line}})
    code, _ = setup(tmp_path, [tool], environ={"PATH": "/usr/bin:/bin", "SHELL": "/bin/zsh"})
    assert code == 0 and marker.read_text().strip() == "/bin/zsh"


def test_the_pnpm_line_leaves_the_shell_to_the_installer():
    from pathlib import Path

    from tools import load_tools
    tools = load_tools(Path(__file__).resolve().parents[2] / "factory" / "tools.yaml")
    pnpm = next(tool for tool in tools if tool.name == "pnpm")
    assert all("SHELL" not in line for line in pnpm.install.values())


def test_with_a_shell_pnpm_does_not_know_the_lines_to_add_are_said(tmp_path):
    """Review M6: pnpm writes the start file of the stand-in shell, which tcsh never reads."""
    pnpm = fake_tool(tmp_path, name="pnpm")
    code, text = setup(tmp_path, [pnpm], environ={"PATH": "/usr/bin:/bin", "SHELL": "/bin/tcsh"})
    assert code == 0
    assert "note      your shell (/bin/tcsh)" in text
    assert 'PNPM_HOME="$HOME/.local/share/pnpm"' in text and 'PATH="$PNPM_HOME:$PATH"' in text
    (tmp_path / "pnpm.version").unlink()
    _, text = setup(tmp_path, [pnpm], environ={"PATH": "/usr/bin:/bin", "SHELL": "/bin/zsh"})
    assert "note      your shell" not in text
