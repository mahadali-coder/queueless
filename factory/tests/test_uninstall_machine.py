import pytest

import install_machine
import machine_record
import uninstall_machine
from gate_helpers import git
from installer_helpers import GENERATED, LOCAL_ENV, Run, has, have, make_project
from machine_record import Program, Record

ANSWERS = {"address of your model server": "http://marker-host.example:8000/v1",
           "name of the coding model": "marker-coding-model",
           "name of the fast model": "marker-fast-model", "address of the fast model": "",
           "profile in your Codex config": "marker-profile"}
YES = {"Install these with sudo?": "y", "Remove these?": "y"}


@pytest.fixture
def run(tmp_path):
    return Run(tmp_path, make_project(tmp_path))


def installed(run, *argv, before=()):
    """A finished install. `before` names the tools that were on the machine already."""
    have(run.tmp_path, *before)
    run.answers = {**YES, **ANSWERS}
    assert run.install(*argv) == 0
    run.asked.clear()
    run.commands.shells.clear()
    return run


def clean(root):
    return git(root, "status", "--porcelain") == ""


def hooks(root):
    return install_machine.hooks_path(root)[1]


# --- nothing to go on --------------------------------------------------------------------

def test_with_no_record_it_says_so_and_removes_nothing(run):
    (run.root / ".env").write_text("NAME=\n")
    assert run.install("--uninstall") == 0
    assert run.lines == ["There is no record of an install (.factory/machine.json). "
                         "Nothing was removed."]
    assert (run.root / ".env").exists() and run.asked == []


@pytest.mark.parametrize("text", ["not json {", '{"version": 99}', "[]"])
def test_a_record_that_cannot_be_read_removes_nothing(run, text):
    (run.root / ".env").write_text("NAME=\n")
    (run.root / machine_record.FILE).write_text(text)
    assert run.install("--uninstall", "--yes") == 1
    assert (run.root / ".env").exists() and (run.root / machine_record.FILE).read_text() == text
    assert "Nothing was removed." in run.text and ".factory/machine.json" in run.text


@pytest.mark.parametrize("argv", [["--tools"], ["--uninstall", "--setup", "opencode"],
                                  ["--uninstall", "--no-sudo"], ["--uninstall", "--smoke-test"]])
def test_arguments_that_do_not_go_together_exit_2(run, argv, capsys):
    assert run.install(*argv) == 2
    assert "usage: ./install.sh" in capsys.readouterr().err and run.lines == []


# --- the project files -------------------------------------------------------------------

def test_the_project_files_go_and_no_program_is_removed(run):
    installed(run)
    assert run.install("--uninstall") == 0
    assert run.asked == ["Remove these? [y/n, Enter = n] "]
    assert not (run.root / ".env").exists() and hooks(run.root) is None
    assert clean(run.root) and run.commands.shells == []
    assert all(has(run.tmp_path, name) for name in ("make", "gh", "uv", "scanner", "claude-code"))
    assert run.text.index("This will be removed") < run.text.index("removed   .env")
    assert "the git hooks setting (core.hooksPath), back to: not set" in run.text


def test_the_files_of_a_local_setup_go_and_the_committed_ones_stay(run):
    (run.root / ".claude").mkdir()
    (run.root / ".claude" / "settings.json").write_text("{}\n")
    git(run.root, "add", "-A")
    git(run.root, "commit", "-q", "-m", "The committed files of Claude Code")
    installed(run, "--setup", "qwen-code")
    assert (run.root / ".qwen" / "settings.json").exists()
    assert run.install("--uninstall") == 0
    for name in (".env", ".factory/local.env", ".qwen"):
        assert not (run.root / name).exists(), name
    assert (run.root / ".claude" / "settings.json").read_text() == "{}\n"
    assert clean(run.root) and has(run.tmp_path, "qwen-code")
    assert "removed   .qwen/settings.json" in run.text


def test_every_generated_folder_and_file_of_the_local_tools_goes(run):
    installed(run, "--setup", "opencode")
    installed(run, "--setup", "codex-local")
    assert run.install("--uninstall", "--yes") == 0
    for name in (".opencode", "opencode.json", ".codex"):
        assert not (run.root / name).exists(), name


def test_a_local_file_the_person_wrote_stays(run):
    (run.root / ".factory" / "local.env").write_text(LOCAL_ENV)
    installed(run, "--setup", "qwen-code")
    assert run.install("--uninstall") == 0
    assert (run.root / ".factory" / "local.env").read_text() == LOCAL_ENV
    assert not (run.root / ".qwen").exists()


def test_an_env_file_the_installer_made_with_telemetry_off_is_removed(run):
    (run.root / ".env.example").write_text("OTEL_EXPORTER_OTLP_ENDPOINT=http://o:5080/x\n")
    installed(run)
    assert (run.root / ".env").read_text() == "OTEL_EXPORTER_OTLP_ENDPOINT=\n"
    assert run.install("--uninstall", "--yes") == 0
    assert not (run.root / ".env").exists()


def test_an_env_file_the_person_changed_is_kept_and_named(run):
    installed(run)
    (run.root / ".env").write_text("NAME=mine\n")
    assert run.install("--uninstall") == 0
    assert (run.root / ".env").read_text() == "NAME=mine\n"
    assert "  .env: it is no longer equal to .env.example, so it is yours" in run.lines


def test_an_env_file_that_was_there_before_is_not_touched(run):
    (run.root / ".env").write_text("NAME=\n")       # equal to the example, but not ours
    installed(run)
    assert run.install("--uninstall") == 0
    assert (run.root / ".env").exists()


def test_a_file_of_the_person_in_a_generated_folder_keeps_the_folder(run):
    installed(run, "--setup", "qwen-code")
    (run.root / ".qwen" / "notes.txt").write_text("mine\n")
    assert run.install("--uninstall") == 0
    assert (run.root / ".qwen" / "notes.txt").exists()
    assert not (run.root / ".qwen" / "settings.json").exists()
    assert not (run.root / ".qwen" / "agents").exists()
    assert "kept      .qwen/: it still holds files the installer did not write" in run.lines


def test_a_file_that_is_gone_already_is_passed_over(run):
    installed(run, "--setup", "codex-local")
    (run.root / ".codex" / "hooks.json").unlink()
    assert run.install("--uninstall") == 0
    assert ".codex/hooks.json" not in run.text and clean(run.root)


# --- the record cannot make it remove what is not the installer's --------------------------

def test_a_record_cannot_make_the_uninstall_remove_a_committed_or_a_foreign_file(run):
    (run.root / "notes.txt").write_text("mine\n")
    (run.root / ".codex").mkdir()
    (run.root / ".codex" / "hooks.json").write_text("committed by this team\n")
    git(run.root, "add", "-f", ".codex/hooks.json")
    git(run.root, "commit", "-q", "-m", "A team that commits its Codex file")
    machine_record.save(run.root, Record(files=(
        "factory/tools.yaml", ".gitignore", "notes.txt", ".codex/hooks.json", ".factory")))
    assert run.install("--uninstall", "--yes") == 0
    for name in ("factory/tools.yaml", ".gitignore", "notes.txt", ".codex/hooks.json"):
        assert (run.root / name).is_file(), name
    assert "  .codex/hooks.json: git tracks it, and a committed file is never removed" in run.lines
    assert "  factory/tools.yaml: not a file the installer writes" in run.lines
    assert "There was nothing to remove." in run.lines and run.asked == []


def test_only_places_where_the_installer_writes_are_ours():
    for name in (".env", ".factory/local.env", "opencode.json", ".qwen/settings.json",
                 ".opencode/plugins/factory-guard.js", ".codex/hooks.json"):
        assert uninstall_machine.ours(name), name
    for name in (".claude/settings.json", "Makefile", ".factory/config.env", ".env.example",
                 ".factory/machine.json", "factory/tools.yaml", ".git/config", ".qwenx/a"):
        assert not uninstall_machine.ours(name), name
    assert ".claude" not in uninstall_machine.OUR_FOLDERS


def test_a_folder_named_in_the_record_is_never_removed_whole(run):
    (run.root / ".qwen" / "agents").mkdir(parents=True)
    (run.root / ".qwen" / "agents" / "mine.md").write_text("mine\n")
    machine_record.save(run.root, Record(files=(".qwen", ".qwen/agents")))
    assert run.install("--uninstall", "--yes") == 0
    assert (run.root / ".qwen" / "agents" / "mine.md").exists()
    assert "  .qwen: it is a folder now" in run.lines


# --- the question ------------------------------------------------------------------------

@pytest.mark.parametrize("answer", ["n", "", "<closed>"])
def test_without_a_yes_nothing_is_removed(run, answer):
    installed(run)
    run.answers = {"Remove these?": answer}
    assert run.install("--uninstall") == 1
    assert (run.root / ".env").exists() and hooks(run.root) == ".githooks"
    assert run.lines[-1] == "Nothing was removed." and run.record.setups == ("claude-code",)


def test_without_a_terminal_nothing_is_removed_and_yes_is_named(run):
    installed(run)
    run.interactive = False
    assert run.install("--uninstall") == 1
    assert (run.root / ".env").exists() and run.asked == []
    assert "no terminal to ask in" in run.lines[-1] and "--yes" in run.lines[-1]
    assert run.install("--uninstall", "--yes") == 0 and not (run.root / ".env").exists()


def test_in_ci_the_uninstall_runs_with_yes_and_leaves_a_clean_folder(run):
    have(run.tmp_path, "make")
    run.environ["CI"] = "1"
    run.interactive = False
    assert run.install() == 0
    assert run.install("--uninstall", "--yes") == 0
    assert clean(run.root) and not (run.root / ".env").exists() and hooks(run.root) is None


# --- the git hooks setting ---------------------------------------------------------------

def test_the_hooks_setting_goes_back_to_the_value_it_had(run):
    git(run.root, "config", "core.hooksPath", "my-hooks")
    installed(run)
    assert hooks(run.root) == ".githooks"
    assert run.install("--uninstall") == 0
    assert hooks(run.root) == "my-hooks" and "back to: my-hooks" in run.text


def test_a_hooks_setting_changed_after_the_install_is_kept_and_named(run):
    installed(run)
    git(run.root, "config", "core.hooksPath", "changed-later")
    assert run.install("--uninstall") == 0
    assert hooks(run.root) == "changed-later"
    assert any("the git hooks setting (core.hooksPath): it was changed after" in line
               for line in run.lines)


def test_a_hooks_setting_that_was_ours_before_is_left_alone(run):
    git(run.root, "config", "core.hooksPath", ".githooks")
    installed(run)
    assert run.install("--uninstall") == 0
    assert hooks(run.root) == ".githooks" and "git hooks setting" not in run.text


# --- the programs ------------------------------------------------------------------------

def test_without_tools_the_programs_are_named_and_the_record_keeps_them(run):
    installed(run)
    assert run.install("--uninstall") == 0
    assert any("system packages installed with sudo (make, gh)" in line for line in run.lines)
    assert any("programs in your home folder (uv, scanner, claude-code)" in line
               and "./install.sh --uninstall --tools" in line for line in run.lines)
    record = run.record
    assert (record.setups, record.files, record.hooks_known) == ((), (), False)
    assert [program.name for program in record.programs] == [
        "make", "gh", "uv", "scanner", "claude-code"]
    assert "The record stays (.factory/machine.json)" in run.text


def test_with_tools_the_programs_of_the_record_go_last_installed_first(run):
    installed(run)
    assert run.install("--uninstall", "--tools") == 0
    assert [line.split("/")[-1] for line in run.commands.shells] == [
        "claude-code.version'", "scanner.version'"]
    assert not has(run.tmp_path, "claude-code") and not has(run.tmp_path, "scanner")
    assert "removed   claude-code" in run.lines and "removed   scanner" in run.lines
    assert run.record is None and clean(run.root)


def test_with_tools_a_program_that_was_there_before_is_still_there(run):
    installed(run, before=("scanner", "make"))
    assert run.install("--uninstall", "--tools") == 0
    assert has(run.tmp_path, "scanner") and has(run.tmp_path, "make")
    assert not has(run.tmp_path, "claude-code")
    assert "scanner" not in " ".join(run.commands.shells)


def test_a_program_with_no_uninstall_command_and_a_system_package_are_only_named(run):
    installed(run)
    assert run.install("--uninstall", "--tools") == 0
    assert has(run.tmp_path, "uv") and has(run.tmp_path, "make") and has(run.tmp_path, "gh")
    assert ("  uv: the tool list has no uninstall command for it; see https://example.org/demo"
            in run.lines)
    assert any("system packages installed with sudo (make, gh)" in line for line in run.lines)
    assert not any(word in " ".join(run.commands.shells) for word in ("sudo", "apt-get"))


def test_tools_after_a_plain_uninstall_still_knows_the_programs(run):
    installed(run)
    run.install("--uninstall")
    assert run.install("--uninstall", "--tools") == 0
    assert not has(run.tmp_path, "claude-code") and run.record is None


def test_a_program_that_cannot_be_removed_fails_and_stays_in_the_record(run):
    installed(run)
    run.commands.codes["shell"] = 1
    assert run.install("--uninstall", "--tools") == 1
    assert "FAILED    claude-code: it is still there." in run.text
    assert [program.name for program in run.record.programs] == ["claude-code", "scanner"][::-1]
    assert run.lines[-1] == "Not everything was removed. Read the lines above."


def test_a_program_that_left_the_tool_list_is_named(run):
    machine_record.save(run.root, Record(programs=(Program("old-tool", "echo"),)))
    assert run.install("--uninstall", "--tools", "--yes") == 0
    assert "  old-tool: the tool list has no uninstall command for it; it is no longer in the " \
           "tool list" in run.lines


# --- what is always said, and what comes after -------------------------------------------

def test_what_is_never_removed_is_always_named(run):
    installed(run)
    run.install("--uninstall")
    said = run.text.split("Never removed by the installer:")[1]
    assert "sign-ins" in said and "shell's start file" in said and "factory/.venv" in said


def test_a_second_uninstall_finds_nothing_to_remove(run):
    installed(run, before=("make", "gh", "uv", "scanner", "claude-code"))
    assert run.install("--uninstall") == 0 and run.record is None
    assert run.install("--uninstall") == 0
    assert "There is no record of an install" in run.text


def test_an_install_after_an_uninstall_starts_a_new_record(run):
    installed(run, "--setup", "qwen-code")
    run.install("--uninstall", "--tools")
    installed(run, "--setup", "qwen-code")
    assert run.record.setups == ("qwen-code",)
    assert run.record.files == (".env", ".factory/local.env", *GENERATED["qwen-code"])
    assert [program.name for program in run.record.programs] == ["scanner", "qwen-code"]


def test_after_an_uninstall_the_health_check_is_as_on_a_machine_with_no_record(run):
    import doctor
    from tools import load_tools
    installed(run, "--setup", "qwen-code")
    run.install("--uninstall")
    tools = load_tools(run.root / "factory" / "tools.yaml")
    assert doctor.for_machine(tools, run.root) is tools


# --- found by the final review (P2-S33): links, odd names, and a git that cannot answer -----

def test_a_link_inside_a_generated_folder_cannot_lead_the_uninstall_to_a_committed_file(run):
    (run.root / ".qwen").mkdir()
    (run.root / ".qwen" / "sub").symlink_to("../factory")
    machine_record.save(run.root, Record(files=(".qwen/sub/tools.yaml",)))
    assert run.install("--uninstall", "--yes") == 0
    assert (run.root / "factory" / "tools.yaml").is_file()
    assert "  .qwen/sub/tools.yaml: a link leads out of its folder" in run.lines


def test_a_generated_folder_that_is_a_link_cannot_lead_the_uninstall_outside(run):
    outside = run.tmp_path / "outside"
    outside.mkdir()
    (outside / "mine.txt").write_text("mine\n")
    (run.root / ".qwen").symlink_to(outside)
    machine_record.save(run.root, Record(files=(".qwen/mine.txt",)))
    assert run.install("--uninstall", "--yes") == 0
    assert (outside / "mine.txt").read_text() == "mine\n"


@pytest.mark.parametrize("name", [".qwen/./a.json", ".qwen//a.json", "./.env", ".qwen/a.json/"])
def test_a_name_in_the_record_that_is_not_in_its_plain_form_removes_nothing(run, name):
    (run.root / ".qwen").mkdir()
    (run.root / ".qwen" / "a.json").write_text("committed\n")
    git(run.root, "add", "-f", ".qwen/a.json")
    git(run.root, "commit", "-q", "-m", "A team that commits this file")
    text = machine_record.to_text(Record()).replace('"files": []', f'"files": ["{name}"]')
    (run.root / machine_record.FILE).write_text(text)
    assert run.install("--uninstall", "--yes") == 1
    assert (run.root / ".qwen" / "a.json").read_text() == "committed\n"
    assert "Nothing was removed." in run.text


def test_tracked_does_not_guess_when_git_cannot_answer(tmp_path):
    with pytest.raises(uninstall_machine.GitError):
        uninstall_machine.tracked(tmp_path, [".env"])          # not a repository


def test_when_git_cannot_answer_nothing_is_removed(run, monkeypatch):
    installed(run)

    def no_answer(root, names):
        raise uninstall_machine.GitError

    monkeypatch.setattr(uninstall_machine, "tracked", no_answer)
    assert run.install("--uninstall", "--yes") == 1
    assert (run.root / ".env").exists() and hooks(run.root) == ".githooks"
    assert run.record.setups == ("claude-code",)
    assert "git could not say which files are committed. Nothing was removed." in run.lines


# --- parked by the final review of plan 2i, closed in the clean-up (P2-S34) ----------------

def test_a_hooks_setting_that_git_did_not_change_is_not_called_restored(run, monkeypatch):
    installed(run)
    monkeypatch.setattr(uninstall_machine, "restore_hooks", lambda root, before: False)
    assert run.install("--uninstall") == 1
    assert "FAILED    the git hooks setting: git did not change it." in run.lines
    assert "restored  the git hooks setting" not in run.lines


def test_a_program_that_went_with_another_one_is_said_to_be_gone(run):
    installed(run)
    (run.tmp_path / "state" / "uv.version").unlink()      # as Node goes with pnpm's folder
    assert run.install("--uninstall", "--tools") == 0
    assert "removed   uv (it went with another program)" in run.lines
