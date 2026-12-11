import shlex

import pytest

import system_tools
from machine_record import Program
from tools import Tool


def base_tool(tmp_path, name="demo", version="1.2", sudo=True, kind="cli", needed="all"):
    """A base tool whose check reads a version file in tmp_path."""
    marker = tmp_path / f"{name}.version"
    sudo_install = {"linux": ("apt-get update", f"apt-get install -y {name}")} if sudo else {}
    return Tool(
        name=name, kind=kind, version=version, version_rule="minimum", purpose="A demo tool",
        added_in_phase=1, source="https://example.org/demo", verify=f"cat '{marker}'",
        licence="MIT", base=True, needed=needed, sudo_install=sudo_install,
        install={"linux": f"sudo apt-get install -y {name}", "macos": f"brew install {name}"})


class Machine:
    """Stands in for the machine: no command is started, `apt-get install` writes the file."""

    def __init__(self, tmp_path, answer=True, works=True, version="1.2.3"):
        self.tmp_path, self.answer, self.works, self.version = tmp_path, answer, works, version
        self.ran: list[list[str]] = []
        self.asked: list[str] = []
        self.lines: list[str] = []

    def run(self, argv):
        self.ran.append(argv)
        words = argv[-1].split()
        if not self.works:
            return 1
        if words[:3] == ["apt-get", "install", "-y"]:
            (self.tmp_path / f"{words[3]}.version").write_text(f"{words[3]} {self.version}\n")
        return 0

    def confirm(self, question):
        self.asked.append(question)
        return self.answer

    def install(self, tools, platform="linux", **options):
        options = {"ci": False, "no_sudo": False, "as_root": False, "has_apt": True, **options}
        code, programs = system_tools.install(
            tools, platform, self.tmp_path, confirm=self.confirm, run=self.run,
            out=self.lines.append, **options)
        return code, programs, "\n".join(self.lines)


def test_nothing_missing_asks_nothing_and_runs_nothing(tmp_path):
    (tmp_path / "demo.version").write_text("demo 1.2.3\n")
    machine = Machine(tmp_path)
    assert machine.install([base_tool(tmp_path)]) == (0, [], "")
    assert machine.asked == [] and machine.ran == []


def test_every_missing_tool_is_shown_in_one_list_before_one_question(tmp_path):
    (tmp_path / "old.version").write_text("old 1.0.0\n")
    machine = Machine(tmp_path)
    tools = [base_tool(tmp_path, "one"), base_tool(tmp_path, "old"), base_tool(tmp_path, "two")]
    code, programs, text = machine.install(tools)
    assert code == 0 and machine.asked == ["Install these with sudo? [y/n, Enter = n] "]
    assert text.index("one (missing)") < text.index("old (found 1.0.0, wanted >= 1.2)")
    assert text.index("two (missing)") < text.index("install   one")
    assert "      sudo /bin/sh -c 'apt-get install -y two'" in text


def test_on_yes_the_commands_run_with_sudo_in_the_order_of_the_list(tmp_path):
    machine = Machine(tmp_path)
    code, programs, text = machine.install([base_tool(tmp_path)])
    assert code == 0
    assert machine.ran == [["sudo", "/bin/sh", "-c", "apt-get update"],
                           ["sudo", "/bin/sh", "-c", "apt-get install -y demo"]]
    assert programs == [Program(
        "demo", "sudo /bin/sh -c 'apt-get update'; sudo /bin/sh -c 'apt-get install -y demo'",
        True)]


def test_on_no_nothing_runs_and_the_list_stays_on_screen(tmp_path):
    machine = Machine(tmp_path, answer=False)
    code, programs, text = machine.install([base_tool(tmp_path)])
    assert (code, programs, machine.ran) == (1, [], [])
    assert "sudo /bin/sh -c 'apt-get install -y demo'" in text and "Nothing was run." in text
    assert "run ./install.sh again" in text


def test_with_no_sudo_nothing_is_asked_and_nothing_runs(tmp_path):
    machine = Machine(tmp_path)
    code, programs, text = machine.install([base_tool(tmp_path)], no_sudo=True)
    assert (code, programs, machine.ran, machine.asked) == (1, [], [], [])
    assert "sudo /bin/sh -c 'apt-get install -y demo'" in text and "--no-sudo" in text


def test_as_root_the_commands_run_without_sudo(tmp_path):
    machine = Machine(tmp_path)
    code, programs, text = machine.install([base_tool(tmp_path)], as_root=True)
    assert code == 0 and machine.asked == ["Install these? [y/n, Enter = n] "]
    assert machine.ran == [["/bin/sh", "-c", "apt-get update"],
                           ["/bin/sh", "-c", "apt-get install -y demo"]]
    assert "sudo" not in text and programs[0].command.startswith("/bin/sh -c ")


def test_on_macos_the_list_is_printed_and_nothing_runs(tmp_path):
    machine = Machine(tmp_path)
    code, programs, text = machine.install([base_tool(tmp_path)], platform="macos")
    assert (code, programs, machine.ran, machine.asked) == (1, [], [], [])
    assert "demo (missing): brew install demo" in text
    assert "only on Linux with apt-get" in text and "Nothing of this was tried" in text


def test_on_a_linux_without_apt_get_the_list_is_printed_and_nothing_runs(tmp_path):
    machine = Machine(tmp_path)
    code, programs, text = machine.install([base_tool(tmp_path)], has_apt=False)
    assert (code, machine.ran, machine.asked) == (1, [], [])
    assert "demo (missing): sudo apt-get install -y demo" in text
    assert "only on Linux with apt-get" in text


def test_a_tool_with_no_sudo_commands_is_left_to_the_person(tmp_path):
    machine = Machine(tmp_path)
    tools = [base_tool(tmp_path, "auto"), base_tool(tmp_path, "manual", sudo=False)]
    code, programs, text = machine.install(tools)
    assert code == 1 and [program.name for program in programs] == ["auto"]
    assert "manual (missing): sudo apt-get install -y manual" in text
    assert "only on Linux with apt-get" not in text


def test_a_command_that_fails_stops_the_run_and_records_nothing_for_that_tool(tmp_path):
    machine = Machine(tmp_path, works=False)
    code, programs, text = machine.install([base_tool(tmp_path), base_tool(tmp_path, "next")])
    assert (code, programs) == (1, []) and "FAILED    demo" in text
    assert "install   next" not in text


def test_a_run_after_a_failed_one_starts_again_from_the_first_command(tmp_path):
    # The commands of the tool list can be run twice: nothing is remembered about half a run.
    failing = Machine(tmp_path, works=False)
    failing.install([base_tool(tmp_path)])
    again = Machine(tmp_path)
    code, programs, _ = again.install([base_tool(tmp_path)])
    assert code == 0 and [program.name for program in programs] == ["demo"]
    assert again.ran[0] == ["sudo", "/bin/sh", "-c", "apt-get update"]


def test_commands_that_ran_but_left_the_tool_too_old_fail(tmp_path):
    machine = Machine(tmp_path, version="1.0.0")
    code, programs, text = machine.install([base_tool(tmp_path)])
    assert (code, programs) == (1, [])
    assert "FAILED    demo: the commands ran, but it is still not >= 1.2." in text


def test_a_tool_that_was_there_at_an_old_version_is_replaced_but_not_recorded(tmp_path):
    (tmp_path / "demo.version").write_text("demo 1.0.0\n")
    machine = Machine(tmp_path)
    code, programs, _ = machine.install([base_tool(tmp_path)])
    assert (code, programs) == (0, [])
    assert (tmp_path / "demo.version").read_text().strip() == "demo 1.2.3"


def test_an_ai_tool_and_a_developer_tool_in_ci_are_not_system_tools(tmp_path):
    machine = Machine(tmp_path)
    tools = [base_tool(tmp_path, "agent", kind="ai-tool"), base_tool(tmp_path, "dev", needed="dev")]
    assert machine.install(tools, ci=True) == (0, [], "")
    assert [tool.name for tool, _ in system_tools.wanted(tools, "linux", tmp_path, ci=False)] == [
        "dev"]


def test_a_tool_that_is_not_base_is_left_to_the_next_step(tmp_path):
    plain = Tool(**{**base_tool(tmp_path).__dict__, "base": False, "sudo_install": {}})
    assert system_tools.wanted([plain], "linux", tmp_path, ci=False) == []


def test_in_ci_nothing_runs_even_when_the_answer_would_be_yes(tmp_path):
    machine = Machine(tmp_path, answer=True)
    code, programs, text = machine.install([base_tool(tmp_path)], ci=True)
    assert (code, programs, machine.ran, machine.asked) == (1, [], [], [])
    assert "sudo /bin/sh -c 'apt-get install -y demo'" in text
    assert "System tools are not installed in CI" in text and "job" in text


def test_in_ci_with_nothing_missing_the_run_goes_on(tmp_path):
    (tmp_path / "demo.version").write_text("demo 1.2.3\n")
    machine = Machine(tmp_path)
    assert machine.install([base_tool(tmp_path)], ci=True) == (0, [], "")
    assert machine.ran == [] and machine.asked == []


# --- the system packages of a tool the factory installs itself (the browser) --------------

SYSTEM_FOLDERS = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"


def person_path(tmp_path):
    """The search path of a person, with every kind of entry the administrator must not get.

    Returns the path and the two folders that hold pnpm and node.
    """
    folders = {}
    for name in ("tools-of-pnpm", "tools-of-node", "other-tools", "first"):
        folders[name] = tmp_path / "home" / name
        folders[name].mkdir(parents=True, exist_ok=True)
    for folder, program in (("tools-of-pnpm", "pnpm"), ("tools-of-node", "node"),
                            ("other-tools", "sh"), ("other-tools", "apt-get"),
                            ("other-tools", "env")):
        (folders[folder] / program).write_text("#!/bin/sh\n")
        (folders[folder] / program).chmod(0o755)
    (folders["first"] / "pnpm").write_text("not a program: it cannot be run\n")
    path = ":".join(["", ".", "relative/bin", str(folders["first"]), str(folders["other-tools"]),
                     str(folders["tools-of-pnpm"]), "", str(folders["tools-of-node"]),
                     "/usr/bin"])
    return path, folders["tools-of-pnpm"], folders["tools-of-node"]


def library_tool(tmp_path):
    """A tool whose check fails with exit 3 until its libraries file is there."""
    marker, libs = tmp_path / "demo.version", tmp_path / "libs"
    verify = (f"sh -c 'test -f \"{libs}\" || {{ echo cannot start >&2; exit 3; }}; "
              f"cat \"{marker}\"'")
    marker.write_text("demo 1.2.3\n")
    return Tool(
        name="demo", kind="cli", version="1.2", version_rule="minimum", purpose="A demo tool",
        added_in_phase=1, source="https://example.org/demo", verify=verify, licence="MIT",
        install={"linux": "install-demo", "macos": "install-demo"},
        system_packages={"linux": f"touch {libs}"})


class LibraryMachine(Machine):
    def libraries(self, tools, platform="linux", **options):
        options = {"ci": False, "no_sudo": False, "as_root": False, "has_apt": True, **options}
        code = system_tools.libraries(
            tools, platform, self.tmp_path, confirm=self.confirm, run=self.run,
            out=self.lines.append, path=person_path(self.tmp_path)[0], **options)
        return code, "\n".join(self.lines)

    def run(self, argv):
        self.ran.append(argv)
        if not self.works:
            return 1
        (self.tmp_path / "libs").write_text("")
        return 0


def test_libraries_there_ask_nothing_and_run_nothing(tmp_path):
    (tmp_path / "libs").write_text("")
    machine = LibraryMachine(tmp_path)
    assert machine.libraries([library_tool(tmp_path)]) == (0, "")
    assert machine.asked == [] and machine.ran == []


def test_missing_libraries_are_shown_asked_once_and_run_with_sudo(tmp_path):
    machine = LibraryMachine(tmp_path)
    code, text = machine.libraries([library_tool(tmp_path)])
    assert code == 0 and machine.asked == ["Install these with sudo? [y/n, Enter = n] "]
    command = f"touch {tmp_path}/libs"
    _, pnpm, node = person_path(tmp_path)
    assert machine.ran == [["sudo", "/usr/bin/env", f"PATH={pnpm}:{node}:{SYSTEM_FOLDERS}",
                            "/bin/sh", "-c", command]]
    assert "administrator rights" in text and command in text


def test_the_line_that_is_shown_is_the_line_that_is_run(tmp_path):
    machine = LibraryMachine(tmp_path)
    code, text = machine.libraries([library_tool(tmp_path)])
    assert code == 0
    (ran,) = machine.ran
    assert f"      {shlex.join(ran)}" in text.splitlines()


@pytest.mark.parametrize("as_root", [False, True])
def test_the_line_is_built_once_so_what_runs_cannot_differ_from_what_was_shown(
        tmp_path, monkeypatch, as_root):
    # A search path that changes between the two moments (a program installed meanwhile).
    answers = iter(["/first", "/second", "/third"])
    monkeypatch.setattr(system_tools, "administrator_path", lambda path: next(answers))
    machine = LibraryMachine(tmp_path)
    code, text = machine.libraries([library_tool(tmp_path)], as_root=as_root)
    assert code == 0
    (ran,) = machine.ran
    assert "PATH=/first" in ran and f"      {shlex.join(ran)}" in text.splitlines()


def test_the_administrator_gets_only_the_folders_of_pnpm_and_node_and_the_system_folders(
        tmp_path):
    # pnpm and node come first: a system Node.js that is too old must not be found first.
    path, pnpm, node = person_path(tmp_path)
    given = system_tools.administrator_path(path)
    assert given == f"{pnpm}:{node}:{SYSTEM_FOLDERS}"
    entries = given.split(":")
    assert "" not in entries and "." not in entries
    assert all(entry.startswith("/") for entry in entries)
    assert not any("other-tools" in entry or "first" in entry for entry in entries)


def test_a_folder_that_is_already_a_system_folder_is_not_added_twice(tmp_path):
    assert system_tools.administrator_path("/usr/bin:/bin") == SYSTEM_FOLDERS
    assert system_tools.administrator_path("") == SYSTEM_FOLDERS


def test_pnpm_in_a_relative_folder_is_not_taken(tmp_path, monkeypatch):
    (tmp_path / "rel").mkdir()
    (tmp_path / "rel" / "pnpm").write_text("#!/bin/sh\n")
    (tmp_path / "rel" / "pnpm").chmod(0o755)
    monkeypatch.chdir(tmp_path)
    assert system_tools.administrator_path("rel:.:") == SYSTEM_FOLDERS


def test_the_shell_and_env_are_named_by_their_full_path(tmp_path):
    line = system_tools.administrator_line("demo", as_root=False, path="/usr/bin")
    assert line == ["sudo", "/usr/bin/env", f"PATH={SYSTEM_FOLDERS}", "/bin/sh", "-c", "demo"]
    assert system_tools.administrator_line("demo", as_root=True, path="/usr/bin") == line[1:]
    assert system_tools.administrator_line("demo", as_root=False) == [
        "sudo", "/bin/sh", "-c", "demo"]
    assert system_tools.administrator_line("demo", as_root=True) == ["/bin/sh", "-c", "demo"]


def test_on_no_nothing_runs_and_the_command_to_run_later_is_printed(tmp_path):
    machine = LibraryMachine(tmp_path, answer=False)
    code, text = machine.libraries([library_tool(tmp_path)])
    assert (code, machine.ran) == (1, [])
    assert "Nothing was run." in text and "run ./install.sh again" in text
    # The hint points at the line that was shown. It does not make a second form of it.
    assert "Run the command shown above yourself" in text
    assert '"PATH=$PATH"' not in text
    assert text.count(f"touch {tmp_path}/libs") == 1


def test_as_root_no_question_is_asked_and_sudo_is_not_used_even_in_ci(tmp_path):
    machine = LibraryMachine(tmp_path)
    _, pnpm, node = person_path(tmp_path)
    code, _ = machine.libraries([library_tool(tmp_path)], as_root=True, ci=True)
    assert code == 0 and machine.asked == []
    assert machine.ran == [["/usr/bin/env", f"PATH={pnpm}:{node}:{SYSTEM_FOLDERS}", "/bin/sh",
                            "-c", f"touch {tmp_path}/libs"]]


def test_as_root_the_command_is_printed_before_it_runs(tmp_path):
    machine = LibraryMachine(tmp_path)
    seen_before_the_run: list[str] = []
    real_run = machine.run
    machine.run = lambda argv: (seen_before_the_run.extend(machine.lines), real_run(argv))[1]
    code, text = machine.libraries([library_tool(tmp_path)], as_root=True)
    assert code == 0
    (ran,) = machine.ran
    assert f"      {shlex.join(ran)}" in seen_before_the_run      # shown is run, and shown first
    assert "sudo" not in text and machine.asked == []


def test_as_root_no_sudo_still_installs_the_packages_and_shows_the_command(tmp_path):
    # --no-sudo means: never ask for sudo and never use it. Root needs neither.
    machine = LibraryMachine(tmp_path)
    code, text = machine.libraries([library_tool(tmp_path)], as_root=True, no_sudo=True)
    assert code == 0 and len(machine.ran) == 1 and machine.ran[0][0] == "/usr/bin/env"
    assert f"      {shlex.join(machine.ran[0])}" in text.splitlines()


def test_in_ci_without_root_and_with_no_sudo_nothing_runs(tmp_path):
    for options in ({"ci": True}, {"no_sudo": True}):
        machine = LibraryMachine(tmp_path)
        code, text = machine.libraries([library_tool(tmp_path)], **options)
        assert (code, machine.ran, machine.asked) == (1, [], [])
        assert f"touch {tmp_path}/libs" in text


def test_on_macos_nothing_is_asked(tmp_path):
    machine = LibraryMachine(tmp_path)
    assert machine.libraries([library_tool(tmp_path)], platform="macos") == (0, "")
    assert machine.asked == [] and machine.ran == []


def test_a_failed_command_and_a_command_that_does_not_help_are_reported(tmp_path):
    code, text = LibraryMachine(tmp_path, works=False).libraries([library_tool(tmp_path)])
    assert code == 1 and "FAILED    demo" in text
    machine = LibraryMachine(tmp_path)
    machine.run = lambda argv: 0            # runs, but the libraries file never appears
    code, text = machine.libraries([library_tool(tmp_path)])
    assert code == 1 and "still cannot start" in text


# --- issue #396: Ubuntu's own gh (2.45) is too old, so ./install.sh installs gh once -----------

def test_a_gh_older_than_the_list_wants_is_installed_from_its_own_source(tmp_path):
    import dataclasses
    from pathlib import Path

    from tools import load_tools
    real = {tool.name: tool for tool in load_tools(
        Path(__file__).resolve().parents[2] / "factory" / "tools.yaml")}["gh"]
    marker = tmp_path / "gh.version"
    marker.write_text("gh version 2.45.0 (2024-03-04)\n")
    gh = dataclasses.replace(real, verify=f"cat '{marker}'")
    machine = Machine(tmp_path, version="2.83.0")
    code, _, text = machine.install([gh])
    assert code == 0, text
    assert "gh (found 2.45.0, wanted >= 2.60)" in text
    assert len(machine.asked) == 1
    ran = [argv[-1] for argv in machine.ran]
    assert ran == list(real.sudo_install["linux"])
    assert any("cli.github.com/packages" in line for line in ran)
