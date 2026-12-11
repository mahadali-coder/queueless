from pathlib import Path

import pytest

import doctor
import generate_core
import install_machine
import install_repo
import install_tools
import machine_record
import system_tools
from installer_helpers import GENERATED, LOCAL_ENV, PRIVATE, Run, has, have, make_project
from machine_record import Program
from make_helpers import makefile_text
from tools import load_tools

REAL = Path(__file__).resolve().parents[2]
SYSTEM = ("make", "gh")
OWN = ("uv", "scanner")


@pytest.fixture
def run(tmp_path):
    return Run(tmp_path, make_project(tmp_path))


def ready(run, *more):
    """The system tools and the factory's own tools are there already."""
    have(run.tmp_path, *SYSTEM, *OWN, *more)


# --- arguments ---------------------------------------------------------------------------

def test_an_unknown_setup_prints_every_key_and_exits_2(run):
    assert run.install("--setup", "nonsense") == 2
    assert run.lines == ["Unknown setup 'nonsense'. Use one of:", "  claude-code", "  qwen-code",
                         "  opencode", "  claude-code-local", "  codex-local", "  codex",
                         "  opencode-frontier"]
    assert run.commands.ran == [] and run.record is None


@pytest.mark.parametrize("argv", [["--nonsense"], ["--setup"], ["extra"], ["--set", "opencode"]])
def test_wrong_arguments_exit_2_and_change_nothing(run, argv, capsys):
    assert run.install(*argv) == 2
    assert run.commands.ran == [] and run.record is None
    assert "usage: ./install.sh" in capsys.readouterr().err


def test_a_broken_tool_list_exits_2(run):
    (run.root / "factory" / "tools.yaml").write_text("- name: x\n", encoding="utf-8")
    assert run.install() == 2 and "missing field" in run.text


def test_a_broken_list_of_setups_exits_2(run):
    (run.root / "factory" / "ai-tools" / "setups.yaml").write_text("setups: 7\n")
    assert run.install() == 2 and "setups.yaml" in run.text


def test_a_setup_that_needs_a_tool_the_list_does_not_have_exits_2(run):
    path = run.root / "factory" / "ai-tools" / "setups.yaml"
    path.write_text(path.read_text().replace("needs: opencode", "needs: no-such-tool"))
    assert run.install("--setup", "opencode") == 2
    assert "needs no-such-tool" in run.text and run.record is None


# --- the order of work -------------------------------------------------------------------

def test_the_default_setup_from_nothing(run):
    run.answers = {"Install these with sudo?": "y"}
    assert run.install() == 0
    assert run.asked == ["Install these with sudo? [y/n, Enter = n] "]
    assert run.sudo_lines() == ["apt-get update", "apt-get install -y make", "apt-get update",
                                "apt-get install -y gh"]
    assert all(has(run.tmp_path, name) for name in (*SYSTEM, *OWN, "claude-code"))
    assert not has(run.tmp_path, "qwen-code")       # no other AI tool is installed
    assert run.made("doctor")     # the gate only with --check (#376)
    order = [run.text.index(part) for part in (
        "These tools need administrator rights", "install   make", "install   uv",
        "install   claude-code", "New on this machine: make, gh, uv, scanner, claude-code",
        "Done. This machine is set up for claude-code.")]
    assert order == sorted(order)
    assert (run.root / ".env").read_text() == "NAME=\n" and "Files written: .env" in run.text
    assert "Setup finished. Next: make doctor" not in run.text
    assert "Sign in to Claude Code" in run.text


def test_what_the_run_did_is_in_the_record(run):
    run.answers = {"Install these with sudo?": "y"}
    run.install()
    record = run.record
    assert record.setups == ("claude-code",) and record.files == (".env",)
    assert [(program.name, program.sudo) for program in record.programs] == [
        ("make", True), ("gh", True), ("uv", False), ("scanner", False), ("claude-code", False)]
    assert record.programs[0].command == (
        "sudo /bin/sh -c 'apt-get update'; sudo /bin/sh -c 'apt-get install -y make'")
    assert record.programs[2].command.startswith("echo 'uv 1.2.3' > ")
    assert (record.hooks_known, record.hooks_before) == (True, None)


def test_a_program_that_was_already_there_is_not_in_the_record(run):
    ready(run, "claude-code")
    assert run.install() == 0
    assert run.asked == [] and run.sudo_lines() == [] and run.commands.shells == []
    assert run.record.programs == () and "New on this machine: nothing" in run.text


def test_a_second_run_installs_nothing_asks_nothing_and_rewrites_no_file(run):
    run.answers = {"Install these with sudo?": "y"}
    run.install()
    watched = [run.root / ".env", run.root / machine_record.FILE]
    before = [path.stat().st_mtime_ns for path in watched]
    run.asked.clear()
    run.commands.ran.clear()
    run.commands.shells.clear()
    assert run.install() == 0
    assert run.asked == [] and run.sudo_lines() == [] and run.commands.shells == []
    assert not any(line.startswith("install") for line in run.lines)
    assert [path.stat().st_mtime_ns for path in watched] == before
    assert "Files written" not in run.text and "New on this machine: nothing" in run.text


def test_with_no_sudo_no_system_command_runs_and_the_run_stops_with_1(run):
    assert run.install("--no-sudo") == 1
    assert run.sudo_lines() == [] and run.asked == [] and run.commands.shells == []
    assert "sudo /bin/sh -c 'apt-get install -y make'" in run.text
    assert "Still for you to do:" in run.text and run.made()
    assert not has(run.tmp_path, "uv")              # nothing after the stop was done


def test_on_the_answer_no_no_system_command_runs(run):
    run.answers = {"Install these with sudo?": "n"}
    assert run.install() == 1
    assert run.sudo_lines() == [] and not has(run.tmp_path, "make")
    assert "Install the system tools listed above" in run.lines[-1]


def test_a_terminal_closed_in_the_middle_of_the_question_is_a_no(run):
    run.answers = {"Install these with sudo?": "<closed>"}
    assert run.install() == 1
    assert run.sudo_lines() == [] and run.record == machine_record.Record()


def test_a_failed_sudo_step_can_be_run_again(run):
    run.answers = {"Install these with sudo?": "y"}
    run.commands.codes["sudo"] = 1
    assert run.install() == 1 and "FAILED    make" in run.text
    assert run.record.programs == ()
    run.commands.codes["sudo"] = 0
    assert run.install() == 0
    assert [program.name for program in run.record.programs][:2] == ["make", "gh"]


def test_yes_answers_the_sudo_question_without_asking(run):
    run.interactive = False
    assert run.install("--yes") == 0
    assert run.asked == [] and has(run.tmp_path, "make")


def test_without_a_terminal_a_step_that_needs_an_answer_stops_and_says_what_to_do(run):
    run.interactive = False
    assert run.install() == 1
    assert run.asked == [] and run.sudo_lines() == []
    assert "no terminal to ask in" in run.text and "--yes" in run.text


def test_as_root_the_system_commands_run_without_sudo(run):
    run.as_root = True
    run.answers = {"Install these?": "y"}
    assert run.install() == 0
    ran = [argv[0] for argv in run.commands.ran if argv[-1].startswith("apt-get")]
    assert ran == ["/bin/sh"] * 4


def test_on_macos_the_system_tools_are_listed_and_nothing_runs(run):
    run.platform = "macos"
    assert run.install() == 1
    assert run.sudo_lines() == [] and run.asked == []
    assert "only on Linux with apt-get" in run.text


def test_an_old_ai_tool_is_replaced_only_on_yes_and_is_not_recorded(run):
    ready(run)
    have(run.tmp_path, "claude-code", version="1.0.0")
    run.answers = {"Replace it?": "n"}
    assert run.install() == 1
    assert "skipped   claude-code (left at 1.0.0)" in run.text and run.made()
    run.answers = {"Replace it?": "y"}
    assert run.install() == 0
    assert run.record.programs == ()


def test_an_ai_tool_whose_install_fails_stops_the_run_with_its_command(run):
    ready(run)
    run.commands.codes["shell"] = 1
    assert run.install() == 1
    assert "FAILED    claude-code" in run.text and run.made()
    assert "Install claude-code yourself" in run.text and "echo 'claude-code 1.2.3'" in run.text
    # A setup is recorded only when its AI tool arrived (changed on purpose in P2-S34).
    assert run.record.setups == () and run.record.programs == ()


def test_a_failing_health_check_stops_before_the_checks(run):
    ready(run, "claude-code")
    run.commands.codes["doctor"] = 1
    assert run.install() == 1
    assert run.made("doctor") and "`make doctor` found a problem" in run.text


def test_failing_checks_are_left_for_the_person(run):
    ready(run, "claude-code")
    run.commands.codes["check"] = 2
    assert run.install("--check") == 1
    assert run.made("doctor", "check") and "`make check` did not pass" in run.lines[-1]


def test_uv_is_recorded_when_the_shell_stage_installed_it(run):
    ready(run, "claude-code")
    run.environ[install_machine.UV_FLAG] = "1"
    assert run.install() == 0
    assert run.record.programs == (Program("uv", load_tools(
        run.root / "factory" / "tools.yaml")[2].install["linux"]),)
    assert "New on this machine: uv" in run.text


def test_an_existing_env_file_is_kept_and_not_recorded(run):
    ready(run, "claude-code")
    (run.root / ".env").write_text("NAME=mine\n")
    assert run.install() == 0
    assert (run.root / ".env").read_text() == "NAME=mine\n" and run.record.files == ()


def test_the_earlier_hooks_setting_is_recorded_once(run):
    ready(run, "claude-code")
    install_machine.subprocess.run(["git", "-C", str(run.root), "config", "core.hooksPath",
                                    "my-hooks"], check=True)
    run.install()
    run.install()
    assert run.record.hooks_before == "my-hooks"
    assert install_machine.hooks_path(run.root) == (True, ".githooks")


def test_a_folder_that_is_not_a_repository_has_no_hooks_setting(tmp_path):
    assert install_machine.hooks_path(tmp_path) == (False, None)


# --- the chosen setup --------------------------------------------------------------------

def test_a_local_setup_installs_its_tool_and_writes_its_files(run):
    ready(run)
    (run.root / ".factory" / "local.env").write_text(LOCAL_ENV)
    assert run.install("--setup", "qwen-code") == 0
    assert has(run.tmp_path, "qwen-code") and not has(run.tmp_path, "claude-code")
    assert run.commands.generated == ["qwen-code"]
    assert run.record.files == (".env", *GENERATED["qwen-code"])
    assert "wrote     .qwen/settings.json" in run.text
    assert "export LOCAL_API_KEY=<your key>" in run.text and "Sign in" not in run.text


def test_the_generator_gets_the_scripts_folder_and_only_its_own_script_runs(run):
    ready(run)
    (run.root / ".factory" / "local.env").write_text(LOCAL_ENV)
    seen = {}
    real = run.commands.output

    def output(argv, cwd, env=None):
        seen[tuple(argv[1:])] = env
        return real(argv, cwd, env)

    run.commands.output = output
    run.install("--setup", "opencode")
    script = str(run.root / "factory" / "ai-tools" / "opencode" / "oc_generate.py")
    assert list(seen) == [(script, "--check"), (script,)]
    assert seen[(script,)]["PYTHONPATH"] == str(run.root / "factory" / "scripts")


def test_after_a_local_setup_the_health_check_asks_for_its_tool_and_not_for_claude_code(run):
    ready(run)
    (run.root / ".factory" / "local.env").write_text(LOCAL_ENV)
    run.install("--setup", "qwen-code")
    (run.tmp_path / "state" / "qwen-code.version").unlink()
    tools = doctor.for_machine(load_tools(run.root / "factory" / "tools.yaml"), run.root)
    results = doctor.check_all(tools, "linux", run.root, ci=False)
    assert [result.name for result in doctor.problems(results)] == ["qwen-code"]
    states = {result.name: result.action for result in results}
    assert states["claude-code"] == "optional: not installed"


ANSWERS = {"address of your model server": "http://marker-host.example:8000/v1",
           "name of the coding model": "marker-coding-model",
           "name of the fast model": "marker-fast-model", "address of the fast model": ""}


def test_a_local_setup_with_no_local_file_asks_the_four_questions_and_writes_it(run):
    ready(run)
    run.answers = dict(ANSWERS)
    run.listed = ["marker-coding-model", "marker-fast-model"]
    assert run.install("--setup", "qwen-code") == 0
    assert len(run.asked) == 4 and all("key" not in question.lower() for question in run.asked)
    local = install_machine.local_models.load(run.root)
    assert (local.base_url, local.coding, local.fast, local.fast_base_url) == (
        "http://marker-host.example:8000/v1", "marker-coding-model", "marker-fast-model", "")
    assert run.record.files == (".env", ".factory/local.env", *GENERATED["qwen-code"])
    assert run.commands.generated == ["qwen-code"] and "Warnings:" not in run.text
    for word in PRIVATE:
        assert word not in run.text and word not in (run.root / machine_record.FILE).read_text()


def test_yes_does_not_answer_the_questions_about_a_model_server(run):
    ready(run)
    run.interactive = False
    assert run.install("--setup", "qwen-code", "--yes") == 1
    assert run.asked == [] and not (run.root / ".factory" / "local.env").exists()
    assert "local.env.example" in run.lines[-1] and run.commands.generated == []


def test_a_terminal_closed_in_the_middle_of_the_questions_writes_nothing(run):
    ready(run)
    run.answers = {**ANSWERS, "name of the fast model": "<closed>"}
    assert run.install("--setup", "qwen-code") == 1
    assert not (run.root / ".factory" / "local.env").exists()
    assert run.record.files == (".env",) and run.commands.generated == []
    assert "./install.sh --setup qwen-code" in run.lines[-1]


def test_a_server_that_does_not_answer_is_a_warning_and_the_setup_goes_on(run):
    ready(run)
    run.answers = dict(ANSWERS)
    run.listed = None
    assert run.install("--setup", "opencode") == 0
    warning = "LOCAL_BASE_URL: the server gave no list of models."
    assert sum(warning in line for line in run.lines) == 2      # when found, and in the last lines
    assert run.text.index("Warnings:") > run.text.index("New on this machine")
    assert run.commands.generated == ["opencode"] and run.made("doctor")


def test_a_second_run_of_a_local_setup_asks_nothing_and_does_not_call_the_server(run):
    ready(run)
    run.answers = dict(ANSWERS)
    run.install("--setup", "qwen-code")
    local = run.root / ".factory" / "local.env"
    before = local.stat().st_mtime_ns
    run.asked.clear()
    run.asked_servers.clear()
    assert run.install("--setup", "qwen-code") == 0
    assert run.asked == [] and run.asked_servers == [] and local.stat().st_mtime_ns == before


def test_a_local_file_the_person_wrote_is_used_as_it_is_and_never_recorded(run):
    ready(run)
    mine = "# my own notes\n" + LOCAL_ENV + "LOCAL_CONTEXT_TOKENS=4096\n"
    (run.root / ".factory" / "local.env").write_text(mine)
    assert run.install("--setup", "codex-local") == 0
    assert run.asked == [] and (run.root / ".factory" / "local.env").read_text() == mine
    assert ".factory/local.env" not in run.record.files


def test_a_gateway_setup_asks_only_for_the_value_that_is_missing(run, tmp_path):
    ready(run)
    theirs = tmp_path / "gateway.json"
    theirs.write_text("{}")
    start = LOCAL_ENV.replace("GATEWAY_CLAUDE_SETTINGS=/marker-folder/gateway.json\n",
                              "GATEWAY_CLAUDE_SETTINGS=\n")
    (run.root / ".factory" / "local.env").write_text(start)
    run.answers = {"Claude Code settings file": str(theirs)}
    assert run.install("--setup", "claude-code-local") == 0
    assert len(run.asked) == 1
    text = (run.root / ".factory" / "local.env").read_text()
    assert text == start.replace("GATEWAY_CLAUDE_SETTINGS=\n",
                                 f"GATEWAY_CLAUDE_SETTINGS={theirs}\n")
    assert ".factory/local.env" not in run.record.files     # the person made the file


def test_a_gateway_setup_on_claude_code_generates_nothing(run):
    ready(run)
    (run.root / ".factory" / "local.env").write_text(LOCAL_ENV)
    assert run.install("--setup", "claude-code-local") == 0
    assert has(run.tmp_path, "claude-code") and run.commands.generated == []
    assert "Start the gateway before you start the tool: make gateway" in run.text


def test_the_codex_setup_installs_codex_and_asks_nothing_about_a_model_server(run):
    ready(run)
    assert run.install("--setup", "codex") == 0
    assert has(run.tmp_path, "codex") and not has(run.tmp_path, "claude-code")
    assert run.asked == [] and run.asked_servers == [] and run.commands.generated == []
    assert not (run.root / ".factory" / "local.env").exists()
    assert run.record.setups == ("codex",) and run.record.files == (".env",)
    assert "Sign in to Codex, if you have not yet: run `codex login`" in run.text
    assert "model server" not in run.text and "gateway" not in run.text
    assert run.lines[-1] == "Done. This machine is set up for codex."


def test_another_setup_is_added_and_the_first_one_stays(run):
    ready(run)
    (run.root / ".factory" / "local.env").write_text(LOCAL_ENV)
    run.install()
    run.install("--setup", "codex-local")
    assert run.record.setups == ("claude-code", "codex-local")
    assert has(run.tmp_path, "claude-code") and has(run.tmp_path, "codex")
    assert run.record.files == (".env", ".codex/hooks.json")


def test_without_a_setup_the_last_recorded_one_is_used_again(run):
    ready(run)
    (run.root / ".factory" / "local.env").write_text(LOCAL_ENV)
    run.install("--setup", "opencode")
    assert run.install() == 0
    assert "set up for opencode" in run.text and not has(run.tmp_path, "claude-code")


def test_a_generator_that_fails_stops_the_run_and_shows_its_message(run):
    ready(run)
    (run.root / ".factory" / "local.env").write_text(LOCAL_ENV)
    run.commands.codes["generate"] = 2
    assert run.install("--setup", "qwen-code") == 1
    assert "the local file is wrong" in run.text and run.made()
    assert "make ai-tools-local" in run.lines[-1]


def test_nothing_private_reaches_the_record_or_the_output(run):
    ready(run)
    (run.root / ".factory" / "local.env").write_text(LOCAL_ENV)
    run.install("--setup", "qwen-code")
    record = (run.root / machine_record.FILE).read_text()
    for word in PRIVATE:
        assert word not in record and word not in run.text


# --- CI ----------------------------------------------------------------------------------

def test_in_ci_no_ai_tool_is_installed_and_steps_3_to_5_are_skipped(run):
    have(run.tmp_path, "make")
    run.environ["CI"] = "1"
    run.interactive = False
    assert run.install() == 0
    assert run.asked == [] and run.sudo_lines() == []       # gh is for developers
    assert has(run.tmp_path, "uv") and not has(run.tmp_path, "claude-code")
    assert run.made("doctor")
    assert "Skipped: the AI tool and its files (not installed in CI)" in run.text
    assert "no terminal" not in run.text and "Next:" not in run.text


def test_in_ci_a_second_run_prints_no_install_line(run):
    have(run.tmp_path, "make")
    run.environ["CI"] = "true"
    run.interactive = False
    run.install()
    assert run.install() == 0
    assert not any(line.startswith("install") for line in run.lines)


def test_in_ci_a_missing_system_tool_stops_the_run(run):
    run.environ["CI"] = "1"
    run.interactive = False
    assert run.install() == 1
    assert run.sudo_lines() == [] and "no terminal" not in run.text


# --- the smoke test ----------------------------------------------------------------------

def test_the_smoke_test_runs_only_on_request_after_the_checks(run):
    ready(run, "claude-code")
    assert run.install() == 0 and run.made("doctor")
    run.commands.ran.clear()
    assert run.install("--smoke-test", "--check") == 0
    assert run.made("doctor", "check", "compat TOOL=claude-code")
    assert install_machine.SMOKE_LINE in run.lines
    assert "spends tokens" in install_machine.SMOKE_LINE


def test_a_smoke_test_that_was_not_tried_is_reported_as_it_is_and_not_repeated(run):
    ready(run, "claude-code")
    run.commands.codes["compat"] = 2
    run.commands.compat_result = "not complete"
    assert run.install("--smoke-test") == 1
    assert sum(argv[:2] == ["make", "compat"] for argv in run.commands.ran) == 1
    assert "not complete" in run.lines[-1] and "make compat TOOL=claude-code" in run.lines[-1]
    assert "Sign in" not in run.lines[-1]


def test_a_failed_smoke_test_says_to_sign_in_and_gives_the_command(run):
    ready(run, "claude-code")
    run.commands.codes["compat"] = 2
    assert run.install("--smoke-test") == 1
    assert "run `claude`, then type /login" in run.lines[-1]
    assert "make compat TOOL=claude-code" in run.lines[-1]


def test_an_old_saved_result_is_not_read_as_the_result_of_this_run(run):
    ready(run, "claude-code")
    saved = run.root / ".factory" / "reports" / "compat-claude-code.json"
    saved.parent.mkdir(parents=True)
    saved.write_text('{"result": "not complete"}')
    run.commands.codes["compat"] = 2
    assert run.install("--smoke-test") == 1
    assert "did not pass" in run.lines[-1]


def test_in_ci_the_smoke_test_is_skipped(run):
    have(run.tmp_path, "make")
    run.environ["CI"] = "1"
    run.interactive = False
    assert run.install("--smoke-test") == 0
    assert run.made("doctor") and "the smoke test (no AI tool in CI)" in run.text


# --- the last lines ----------------------------------------------------------------------

def test_a_terminal_that_does_not_look_in_the_home_folder_gets_a_hint(run):
    ready(run, "claude-code")
    run.environ[install_machine.ORIGINAL_PATH] = "/usr/bin:/bin"
    run.environ["SHELL"] = "/bin/zsh"
    (run.tmp_path / "home").mkdir()
    run.install()
    assert "Open a new terminal" in run.text        # #432: ~/.zshrc now puts it on PATH
    run.environ[install_machine.ORIGINAL_PATH] = run.environ["PATH"]
    run.install()
    assert "Open a new terminal" not in run.text


# --- records that cannot be used, and odd folders -----------------------------------------

@pytest.mark.parametrize("text", ["not json {", '{"version": 99}', '{"setups": []}'])
def test_a_record_that_cannot_be_read_stops_the_run_and_changes_nothing(run, text):
    path = run.root / machine_record.FILE
    path.write_text(text)
    assert run.install() == 1
    assert path.read_text() == text and run.commands.ran == [] and run.commands.shells == []
    assert ".factory/machine.json" in run.text and "Move it away" in run.text


def test_a_path_with_spaces_works(tmp_path):
    spaced = tmp_path / "my projects"
    spaced.mkdir()
    run = Run(spaced, make_project(spaced, "the repo"))
    (run.root / ".factory" / "local.env").write_text(LOCAL_ENV)
    run.answers = {"Install these with sudo?": "y"}
    assert run.install("--setup", "codex-local") == 0
    assert has(spaced, "codex") and run.record.files == (".env", ".codex/hooks.json")


# --- what the installer relies on in other files ------------------------------------------

def test_the_lines_of_make_setup_that_the_installer_reads_are_the_ones_it_prints(tmp_path):
    from test_install_tools import fake_tool
    lines = []
    install_tools.run_setup([fake_tool(tmp_path)], "linux", tmp_path, ci=True, out=lines.append)
    assert lines[0] == install_machine.INSTALL_LINE + "demo"
    assert lines[-1] == install_machine.SETUP_DONE
    lines.clear()
    install_tools.run_setup([fake_tool(tmp_path, name="bad", version="2.0")], "linux", tmp_path,
                            ci=True, out=lines.append)
    assert lines[1].startswith(install_machine.FAILED_LINE + "bad")


def test_the_line_of_a_generator_that_the_installer_reads_is_the_one_it_prints(tmp_path, capsys):
    generate_core.write_or_check(tmp_path, {"a/b.txt": "x\n"}, (), False)
    assert capsys.readouterr().out == install_machine.WROTE + "a/b.txt\n"


def test_the_generators_are_the_ones_of_make_ai_tools_local():
    # make ai-tools-local runs install_repo.py machine-files: with no record, these scripts.
    assert "install_repo.py machine-files" in makefile_text()
    listed = [install_repo.GENERATORS[tool] for tool in install_repo.NO_RECORD_TOOLS]
    assert sorted(install_machine.GENERATORS.values()) == sorted(listed)
    for key, script in install_machine.GENERATORS.items():
        assert (REAL / "factory" / "ai-tools" / script).is_file(), key
    assert set(install_machine.NEXT) == set(install_machine.setups.needs(REAL))


def test_the_real_commands_give_127_for_a_program_that_is_not_there(tmp_path):
    commands = install_machine.Commands()
    assert commands.run(["no-such-program-xyz"], tmp_path) == 127
    code, out, err = commands.output(["no-such-program-xyz"], tmp_path)
    assert (code, out) == (127, "") and "could not start" in err


# --- fix round 1 -------------------------------------------------------------------------

def test_in_ci_yes_does_not_run_a_system_command(run):
    run.environ["CI"] = "1"
    run.interactive = False
    assert run.install("--yes") == 1
    assert run.sudo_lines() == [] and not has(run.tmp_path, "make")
    assert "System tools are not installed in CI" in run.text
    assert "Still for you to do:" in run.text


def test_not_in_ci_yes_still_runs_the_system_commands(run):
    run.interactive = False
    assert run.install("--yes") == 0
    assert run.sudo_lines()[:2] == ["apt-get update", "apt-get install -y make"]


def test_uv_from_the_shell_stage_is_recorded_when_the_run_stops_at_the_sudo_question(run):
    run.environ[install_machine.UV_FLAG] = "1"
    run.answers = {"Install these with sudo?": "n"}
    assert run.install() == 1
    assert [program.name for program in run.record.programs] == ["uv"]
    assert "New on this machine: uv" in run.text


def test_a_second_run_keeps_that_uv_once(run):
    run.environ[install_machine.UV_FLAG] = "1"
    run.answers = {"Install these with sudo?": "n"}
    run.install()
    del run.environ[install_machine.UV_FLAG]
    run.answers = {"Install these with sudo?": "y"}
    assert run.install() == 0
    names = [program.name for program in run.record.programs]
    assert names.count("uv") == 1 and names[0] == "uv"
    run.environ[install_machine.UV_FLAG] = "1"
    run.install()
    assert [program.name for program in run.record.programs].count("uv") == 1


# --- parked by the final review of plan 2i, closed in the clean-up (P2-S34) ----------------

def test_a_setup_whose_ai_tool_did_not_arrive_is_not_recorded(run):
    have(run.tmp_path, "make", "gh", "uv", "scanner")
    run.answers = {"Install these with sudo?": "y"}
    run.commands.codes["shell"] = 1                 # the install of the AI tool fails
    assert run.install("--setup", "codex-local") == 1
    assert run.record is None or "codex-local" not in run.record.setups


def test_ctrl_c_ends_with_one_line_and_no_python_error(run, monkeypatch):
    def stopped(options, machine):
        raise KeyboardInterrupt

    monkeypatch.setattr(install_machine, "install", stopped)
    assert run.install() == 130
    assert run.lines == ["Stopped. Run ./install.sh again to go on."]


# --- the system packages of the browser ----------------------------------------------------

BROWSER = """- name: browser
  kind: cli
  version: "1.0"
  version_rule: minimum
  purpose: A demo browser
  added_in_phase: 3
  source: "https://example.org/browser"
  verify: >-
    sh -c 'test -f "{state}/browser.version" || exit 1;
    test -f "{state}/libs.version" || {{ echo cannot start >&2; exit 3; }};
    cat "{state}/browser.version"'
  licence: MIT
  install:
    linux: "echo 'browser 1.2.3' > '{state}/browser.version'"
    macos: "echo 'browser 1.2.3' > '{state}/browser.version'"
  system_packages:
    linux: "apt-get install -y libs"
"""


def with_browser(run, *, downloaded=False, libraries=False):
    state = run.tmp_path / "state"
    path = run.root / "factory" / "tools.yaml"
    path.write_text(path.read_text(encoding="utf-8") + BROWSER.format(state=state),
                    encoding="utf-8")
    ready(run, "claude-code", *(["browser"] if downloaded else []),
          *(["libs"] if libraries else []))


def test_the_installer_asks_for_the_system_packages_of_the_browser_and_the_check_can_pass(run):
    with_browser(run)
    run.answers = {"Install these with sudo?": "y"}
    assert run.install("--check") == 0
    assert has(run.tmp_path, "browser") and has(run.tmp_path, "libs")
    (command,) = [argv for argv in run.commands.ran if argv[-1] == "apt-get install -y libs"]
    assert command[:2] == ["sudo", "/usr/bin/env"] and command[3:5] == ["/bin/sh", "-c"]
    assert command[2] == "PATH=" + system_tools.administrator_path(run.environ["PATH"])
    assert run.made("doctor", "check")


def test_when_the_person_says_no_the_command_is_printed_and_the_run_ends_as_for_a_system_tool(run):
    with_browser(run, downloaded=True)
    run.answers = {"Install these with sudo?": "n"}
    assert run.install() == 1
    assert run.sudo_lines() == [] and not has(run.tmp_path, "libs")
    assert "Nothing was run." in run.text
    assert "/bin/sh -c 'apt-get install -y libs'" in run.text
    assert "Run the command shown above yourself" in run.text
    assert "Still for you to do:" in run.text and run.made()    # no check ran


def test_as_root_the_browser_libraries_are_installed_without_sudo_and_without_a_question(run):
    with_browser(run)
    run.as_root = True
    run.answers = {"Install these?": "y"}      # the tools of the list; the browser asks nothing
    assert run.install() == 0
    assert has(run.tmp_path, "libs")
    assert not any(argv[0] == "sudo" for argv in run.commands.ran)
    assert not any("administrator" in q for q in run.asked)


def test_on_macos_the_browser_asks_for_nothing(run):
    with_browser(run)
    run.platform = "macos"
    run.install()
    assert not any("libs" in line for line in run.sudo_lines())
    assert not has(run.tmp_path, "libs")


def test_a_second_run_with_the_libraries_there_asks_and_installs_nothing(run):
    with_browser(run, downloaded=True, libraries=True)
    assert run.install() == 0
    assert run.asked == [] and run.sudo_lines() == []
    assert not any(line.startswith("install") for line in run.lines)


# --- --check (issue #376): the whole gate runs only when asked. A fresh clone holds tested
# code and the first push runs the gate. --no-check (issue #54) stays as the default's name. ---

def two_runs(tmp_path, *argv):
    """The same machine twice, once plain and once with `argv`; their texts with the folder."""
    texts, made = [], []
    for name, words in (("plain", ()), ("other", argv)):
        here = tmp_path / name
        here.mkdir()
        run = Run(here, make_project(here))
        have(run.tmp_path, *SYSTEM, *OWN, "claude-code")
        assert run.install(*words) == 0, run.text
        texts.append(run.text.replace(str(here), "<here>"))
        made.append([argv for argv in run.commands.ran if argv[0] == "make"])
    return texts, made


def test_check_adds_make_check_and_changes_nothing_else(tmp_path):
    (plain, other), (plain_make, other_make) = two_runs(tmp_path, "--check")
    assert plain_make == [["make", "doctor"]]
    assert other_make == [["make", "doctor"], ["make", "check"]]
    skipped = install_machine.CHECK_SKIPPED
    assert "./install.sh --check" in skipped and "first push" in skipped
    assert skipped in plain and skipped not in other
    other = other.replace(install_machine.CHECK_LINE + "\n", "")
    assert plain.replace(f"; {skipped}", "").replace(f"Skipped: {skipped}\n", "") == other


def test_no_check_is_the_default_by_another_name(tmp_path):
    (plain, other), (plain_make, other_make) = two_runs(tmp_path, "--no-check")
    assert plain_make == other_make == [["make", "doctor"]] and plain == other


def test_check_does_not_go_with_no_check(run, capsys):
    assert run.install("--check", "--no-check") == 2
    assert "--check does not go with --no-check" in capsys.readouterr().err


def test_a_line_before_make_check_gives_its_time_and_the_checks_say_each_step(tmp_path):
    """Issue #258: `make check` ran for many minutes with no line on screen."""
    run = Run(tmp_path, make_project(tmp_path))
    have(run.tmp_path, *SYSTEM, *OWN, "claude-code")
    envs = []
    plain_run = run.commands.run

    def remember(argv, cwd, env=None):
        envs.append((list(argv), env))
        return plain_run(argv, cwd, env)
    run.commands.run = remember
    assert run.install("--check") == 0, run.text
    line = install_machine.CHECK_LINE
    assert "10 to 15 minutes" in line and "--no-check" not in line
    assert run.lines.index(line) >= 0
    (env,) = [env for argv, env in envs if argv == ["make", "check"]]
    assert env is not None and env["FACTORY_PROGRESS"] == "1"
    assert env["HOME"] == run.environ["HOME"]


@pytest.mark.parametrize("option", ["--check", "--no-check"])
def test_check_options_do_not_go_with_uninstall(run, capsys, option):
    assert run.install("--uninstall", option) == 2
    assert "--uninstall takes only --tools and --yes" in capsys.readouterr().err


def test_check_is_in_the_help_and_the_usage_line():
    assert "--check" in install_machine.parser().format_help().replace("--no-check", "")
    assert "--no-check" in install_machine.parser().format_help()
    assert "[--check]" in (REAL / "install.sh").read_text(encoding="utf-8").splitlines()[2]
