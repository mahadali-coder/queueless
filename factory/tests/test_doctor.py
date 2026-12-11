import subprocess
from pathlib import Path

import pytest

import doctor
from tools import Tool


def tool(**changes):
    values = dict(
        name="demo", kind="cli", version="1.2", version_rule="minimum", purpose="A demo tool",
        added_in_phase=1, source="https://example.org/demo", verify="echo demo 1.2.3",
        licence="MIT", install={"linux": "install-demo", "macos": "install-demo"},
    )
    values.update(changes)
    return Tool(**values)


def test_a_tool_at_the_wanted_version_is_ok(tmp_path):
    result = doctor.check_tool(tool(), "linux", tmp_path)
    assert result.state == "ok"
    assert result.found == "1.2.3"
    assert result.wanted == ">= 1.2"
    assert result.action == ""


def test_a_missing_tool_points_to_make_setup(tmp_path):
    result = doctor.check_tool(tool(verify="no-such-command-xyz --version"), "linux", tmp_path)
    assert result.state == "missing"
    assert result.found == "missing"
    assert result.action == "run: make setup"


def test_a_missing_base_tool_gives_the_command_for_this_system(tmp_path):
    base = tool(base=True, verify="no-such-command-xyz --version",
                install={"linux": "sudo apt-get install -y demo", "macos": "brew install demo"})
    result = doctor.check_tool(base, "macos", tmp_path)
    assert result.action == "install it yourself: brew install demo"


def test_an_old_version_is_wrong(tmp_path):
    result = doctor.check_tool(tool(version="2.0"), "linux", tmp_path)
    assert result.state == "wrong"
    assert result.found == "1.2.3"
    assert "wanted >= 2.0" in result.action


def test_exact_rule_refuses_a_newer_version(tmp_path):
    result = doctor.check_tool(tool(version="1.2.2", version_rule="exact"), "linux", tmp_path)
    assert result.state == "wrong"
    assert result.wanted == "= 1.2.2"


def test_a_command_that_prints_no_version_is_missing(tmp_path):
    assert doctor.check_tool(tool(verify="echo sample"), "linux", tmp_path).state == "missing"


def test_library_group_in_sync(tmp_path):
    (tmp_path / "x.lock").write_text("lock")
    group = tool(kind="library-group", version="locked", version_rule="exact",
                 lock_file="x.lock", verify="true")
    result = doctor.check_tool(group, "linux", tmp_path)
    assert (result.state, result.found) == ("ok", "in sync")


def test_library_group_out_of_sync_says_how_to_update_the_lock_file(tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "x.lock").write_text("lock")
    group = tool(kind="library-group", version="locked", version_rule="exact",
                 lock_file="sub/x.lock", verify="false")
    result = doctor.check_tool(group, "linux", tmp_path)
    assert (result.state, result.found) == ("wrong", "out of sync")
    assert result.action == "run: uv lock --project sub, then commit sub/x.lock"


def test_a_library_group_with_a_pnpm_lock_file_gets_advice_that_is_true_for_pnpm(tmp_path):
    (tmp_path / "web").mkdir()
    (tmp_path / "web" / "pnpm-lock.yaml").write_text("lock")
    group = tool(kind="library-group", version="locked", version_rule="exact",
                 lock_file="web/pnpm-lock.yaml", verify="test -e no-such-file",
                 install={"linux": "test -e no-such-file", "macos": "test -e no-such-file"})
    result = doctor.check_tool(group, "linux", tmp_path)
    assert result.state == "wrong"
    assert result.action == "run: test -e no-such-file"
    assert "uv" not in result.action


def test_library_group_without_its_lock_file(tmp_path):
    group = tool(kind="library-group", version="locked", version_rule="exact",
                 lock_file="sub/x.lock", verify="true")
    result = doctor.check_tool(group, "linux", tmp_path)
    assert (result.state, result.found) == ("wrong", "no lock file")
    assert result.action == "run: uv lock --project sub, then commit sub/x.lock"


def test_table_has_one_line_per_tool_and_a_header(tmp_path):
    tools = [tool(), tool(name="other", verify="no-such-command-xyz")]
    results = doctor.check_all(tools, "linux", tmp_path)
    lines = doctor.format_table(results).splitlines()
    assert lines[0].split() == ["TOOL", "WANTED", "FOUND", "STATUS"]
    assert lines[1].startswith("demo")
    assert "OK" in lines[1]
    assert "run: make setup" in lines[2]


def test_a_dev_tool_is_skipped_in_ci(tmp_path):
    dev = tool(needed="dev", verify="no-such-command-xyz --version")
    result = doctor.check_needed(dev, "linux", tmp_path, ci=True)
    assert result.state == "skipped"
    assert result.action == "skipped: not needed in CI"


def test_a_dev_tool_is_checked_outside_ci(tmp_path):
    dev = tool(needed="dev", verify="no-such-command-xyz --version")
    assert doctor.check_needed(dev, "linux", tmp_path, ci=False).state == "missing"


def test_an_optional_tool_that_is_missing_is_skipped(tmp_path):
    optional = tool(needed="optional", verify="no-such-command-xyz --version")
    result = doctor.check_needed(optional, "linux", tmp_path, ci=False)
    assert result.state == "skipped"
    assert result.action == "optional: not installed"


def test_an_optional_tool_that_is_present_is_ok(tmp_path):
    assert doctor.check_needed(tool(needed="optional"), "linux", tmp_path, ci=False).state == "ok"


def test_skipped_tools_are_not_problems(tmp_path):
    tools = [
        tool(),
        tool(name="dev-tool", needed="dev", verify="no-such-command-xyz"),
        tool(name="extra", needed="optional", verify="no-such-command-xyz"),
        tool(name="broken", verify="no-such-command-xyz"),
    ]
    results = doctor.check_all(tools, "linux", tmp_path, ci=True)
    assert [r.state for r in results] == ["ok", "skipped", "skipped", "missing"]
    assert [r.name for r in doctor.problems(results)] == ["broken"]


def test_an_optional_tool_at_an_old_version_is_no_problem(tmp_path):
    old = tool(needed="optional", version="2.0")
    result = doctor.check_needed(old, "linux", tmp_path, ci=False)
    assert result.state == "skipped"
    assert doctor.problems([result]) == []


def _main_with(monkeypatch, tools, ci):
    monkeypatch.setattr(doctor, "load_tools", lambda path: tools)
    monkeypatch.setattr(doctor, "override_login_lines", lambda root, **kw: [])
    monkeypatch.setattr(doctor, "branch_cleanup_lines", lambda root, **kw: [])
    monkeypatch.setattr(doctor, "plugin_results", lambda environ, **kw: [])
    monkeypatch.setattr(doctor, "platform_key", lambda: "linux")
    if ci is None:
        monkeypatch.delenv("CI", raising=False)
    else:
        monkeypatch.setenv("CI", ci)
    return doctor.main([])


def test_main_skips_a_missing_dev_tool_only_in_ci(monkeypatch, capsys):
    missing_dev = [tool(needed="dev", verify="no-such-command-xyz --version")]
    assert _main_with(monkeypatch, missing_dev, "true") == 0
    assert _main_with(monkeypatch, missing_dev, "false") == 1
    assert _main_with(monkeypatch, missing_dev, None) == 1


def test_main_passes_when_only_an_optional_tool_is_missing(monkeypatch, capsys):
    missing_optional = [tool(needed="optional", verify="no-such-command-xyz --version")]
    assert _main_with(monkeypatch, missing_optional, None) == 0
    assert "All tools are ready." in capsys.readouterr().out


AI = dict(kind="ai-tool", base=True, verify="no-such-command-xyz --version")


def machine(tmp_path, setups_chosen, text=None):
    """A folder with the real list of setups and a record that names the chosen ones."""
    import shutil
    from pathlib import Path

    import machine_record
    real = Path(__file__).resolve().parents[2] / "factory" / "ai-tools" / "setups.yaml"
    (tmp_path / "factory" / "ai-tools").mkdir(parents=True)
    shutil.copyfile(real, tmp_path / "factory" / "ai-tools" / "setups.yaml")
    if text is not None:
        (tmp_path / ".factory").mkdir()
        (tmp_path / machine_record.FILE).write_text(text, encoding="utf-8")
    elif setups_chosen is not None:
        machine_record.save(tmp_path, machine_record.Record(setups=tuple(setups_chosen)))
    return tmp_path


def listed():
    return [tool(), tool(name="claude-code", needed="dev", **AI),
            tool(name="qwen-code", needed="optional", **AI),
            tool(name="codex", needed="optional", **AI)]


def needed(tools):
    return {item.name: item.needed for item in tools}


def test_follow_setups_asks_for_the_named_ai_tools_only():
    found = needed(doctor.follow_setups(listed(), {"qwen-code"}))
    assert found == {"demo": "all", "claude-code": "optional", "qwen-code": "dev",
                     "codex": "optional"}


def test_with_no_record_the_list_is_the_same_object(tmp_path):
    tools = listed()
    assert doctor.for_machine(tools, machine(tmp_path, None)) is tools


def test_a_record_with_no_setup_changes_nothing(tmp_path):
    tools = listed()
    assert doctor.for_machine(tools, machine(tmp_path, [])) is tools


def test_the_health_check_follows_the_chosen_setup(tmp_path):
    root = machine(tmp_path, ["qwen-code"])
    results = doctor.check_all(doctor.for_machine(listed(), root), "linux", root, ci=False)
    states = {result.name: (result.state, result.action) for result in results}
    assert states["qwen-code"][0] == "missing"
    assert states["claude-code"] == ("skipped", "optional: not installed")
    assert [result.name for result in doctor.problems(results)] == ["qwen-code"]


def test_two_setups_ask_for_both_tools_and_a_gateway_setup_for_its_tool(tmp_path):
    root = machine(tmp_path, ["codex-local", "claude-code-local"])
    assert needed(doctor.for_machine(listed(), root)) == {
        "demo": "all", "claude-code": "dev", "qwen-code": "optional", "codex": "dev"}


def test_a_setup_the_list_no_longer_has_is_passed_over(tmp_path):
    root = machine(tmp_path, ["gone", "qwen-code"])
    assert needed(doctor.for_machine(listed(), root))["qwen-code"] == "dev"


@pytest.mark.parametrize("text", ["not json {", '{"version": 99}', "[]"])
def test_a_record_that_cannot_be_read_is_named_and_the_check_runs_as_before(tmp_path, text):
    notes = []
    tools = listed()
    assert doctor.for_machine(tools, machine(tmp_path, None, text), notes.append) is tools
    assert len(notes) == 1 and ".factory/machine.json" in notes[0]
    assert "no chosen setup" in notes[0]


def test_a_broken_list_of_setups_is_named_and_the_check_runs_as_before(tmp_path):
    root = machine(tmp_path, ["qwen-code"])
    (root / "factory" / "ai-tools" / "setups.yaml").write_text("setups: 7\n", encoding="utf-8")
    notes = []
    tools = listed()
    assert doctor.for_machine(tools, root, notes.append) is tools
    assert "setups.yaml" in notes[0]


def test_in_ci_the_tool_of_the_chosen_setup_is_still_skipped(tmp_path):
    root = machine(tmp_path, ["qwen-code"])
    results = doctor.check_all(doctor.for_machine(listed(), root), "linux", root, ci=True)
    assert doctor.problems(results) == []


# --- Node.js, when the pnpm on this machine was not put there by make setup ----------------

def pnpm_at(monkeypatch, tmp_path, folder):
    """A `pnpm` program in this folder of the search path. PNPM_HOME is the factory's own."""
    where = tmp_path / folder
    where.mkdir(parents=True, exist_ok=True)
    program = where / "pnpm"
    program.write_text("#!/bin/sh\n")
    program.chmod(0o755)
    monkeypatch.setenv("PNPM_HOME", str(tmp_path / "own-pnpm"))
    monkeypatch.setenv("PATH", f"{where}:/usr/bin:/bin")


def old_node(**changes):
    values = dict(name="node", version="22", source="https://example.org/node",
                  verify="echo v18.19.1", install={"linux": "pnpm env use --global 22",
                                                   "macos": "pnpm env use --global 22"})
    return tool(**{**values, **changes})


def test_old_node_with_a_pnpm_that_make_setup_did_not_install_gets_advice_that_works(
        monkeypatch, tmp_path):
    pnpm_at(monkeypatch, tmp_path, "system-bin")
    result = doctor.check_tool(old_node(), "linux", tmp_path)
    assert (result.state, result.found) == ("wrong", "18.19.1")
    assert "pnpm env use" not in result.action
    assert "not installed by make setup" in result.action
    assert "https://example.org/node" in result.action
    assert "make doctor" in result.action


def test_node_that_is_missing_gets_the_same_advice(monkeypatch, tmp_path):
    pnpm_at(monkeypatch, tmp_path, "system-bin")
    result = doctor.check_tool(old_node(verify="no-such-command-xyz --version"), "linux",
                               tmp_path)
    assert result.state == "missing" and "not installed by make setup" in result.action


def test_old_node_with_the_pnpm_of_make_setup_keeps_the_pnpm_command(monkeypatch, tmp_path):
    pnpm_at(monkeypatch, tmp_path, "own-pnpm")
    result = doctor.check_tool(old_node(), "linux", tmp_path)
    assert result.state == "wrong" and "pnpm env use --global 22" in result.action


def test_old_node_with_no_pnpm_at_all_keeps_the_normal_advice(monkeypatch, tmp_path):
    monkeypatch.setenv("PNPM_HOME", str(tmp_path / "own-pnpm"))
    monkeypatch.setenv("PATH", "/usr/bin:/bin")         # no pnpm at all
    result = doctor.check_tool(old_node(), "linux", tmp_path)
    assert "pnpm env use --global 22" in result.action


def test_only_node_gets_this_advice(monkeypatch, tmp_path):
    pnpm_at(monkeypatch, tmp_path, "system-bin")
    result = doctor.check_tool(tool(version="2.0"), "linux", tmp_path)
    assert "install-demo" in result.action and "make setup" not in result.action


LIBRARIES = {"linux": "demo install-deps"}


def starts_or(code, text="cannot start: a library is missing"):
    return f"sh -c 'echo \"{text}\" >&2; exit {code}'"


def test_a_tool_that_cannot_start_for_its_libraries_gets_the_command_that_fixes_it(tmp_path):
    result = doctor.check_tool(tool(verify=starts_or(3), system_packages=LIBRARIES),
                               "linux", tmp_path)
    assert (result.state, result.found) == ("wrong", doctor.CANNOT_START)
    # The command needs a search path a person cannot type by hand. The installer builds
    # it and shows it before it runs it.
    hint = "./install.sh (it shows the command for the system packages before it runs it)"
    assert result.action == f"run: {hint}"
    assert "PATH" not in result.action
    assert doctor.libraries_missing(result)


def test_the_same_failure_on_another_system_or_without_libraries_is_just_missing(tmp_path):
    for changes in ({"system_packages": LIBRARIES, "platform": "macos"}, {}):
        platform = changes.pop("platform", "linux")
        result = doctor.check_tool(tool(verify=starts_or(3), **changes), platform, tmp_path)
        assert (result.state, result.action) == ("missing", "run: make setup")
        assert not doctor.libraries_missing(result)


def test_a_tool_that_is_not_there_is_missing_even_when_it_has_libraries(tmp_path):
    result = doctor.check_tool(tool(verify=starts_or(1), system_packages=LIBRARIES),
                               "linux", tmp_path)
    assert (result.state, result.action) == ("missing", "run: make setup")


def test_a_local_model_is_served_elsewhere_never_missing(tmp_path):
    from tools import load_tools
    path = tmp_path / "tools.yaml"
    path.write_text('- name: fast-model\n  kind: ai-model\n  role: fast\n  base: Gemma 4 26B A4B\n'
                    '  licence: Apache-2.0\n  checked: "2026-10-15"\n')
    results = doctor.check_all(load_tools(path), "linux", tmp_path)
    assert [(r.state, r.found) for r in results] == [("ok", "served elsewhere")]
    assert doctor.problems(results) == []


# --- Codex sandbox hint (issue 106) ---

class Fake:
    """A stand-in for subprocess.run that records the command and never starts codex."""

    def __init__(self, code=0, error=None):
        self.code, self.error, self.calls = code, error, []

    def __call__(self, command, **kwargs):
        import subprocess
        self.calls.append(command)
        if self.error:
            raise self.error
        return subprocess.CompletedProcess(command, self.code, "", "")


def hint(tmp_path, chosen, fake, platform="linux", found="/usr/bin/codex"):
    root = machine(tmp_path, chosen)
    return doctor.codex_sandbox_lines(root, platform, run=fake, which=lambda name: found)


def test_a_failing_codex_sandbox_prints_one_line_that_names_the_guide(tmp_path):
    fake = Fake(code=1)
    lines = hint(tmp_path, ["codex"], fake)
    assert len(fake.calls) == 1
    command = fake.calls[0]
    assert command[:4] == ["codex", "sandbox", "-P", ":workspace"]
    assert command[-2:] == ["--", "/bin/true"] and command[4] == "-C"
    assert len(lines) == 1
    assert "docs/guides/ai-tool-setup.md" in lines[0] and "Codex on Ubuntu 24.04" in lines[0]


def test_a_working_codex_sandbox_prints_nothing(tmp_path):
    assert hint(tmp_path, ["codex-local"], Fake(code=0)) == []


def test_the_sandbox_check_names_a_profile_and_a_folder_that_exists_while_it_runs(tmp_path):
    # Issue #444: Codex 0.163 refuses `codex sandbox /bin/true` (no profile) with exit 2, so
    # doctor warned on every machine. The probe now names `:workspace` and a throwaway folder.
    seen = []

    def fake(command, **kwargs):
        import subprocess
        folder = command[command.index("-C") + 1]
        seen.append(Path(folder).is_dir())
        works = command[2:4] == ["-P", ":workspace"]
        return subprocess.CompletedProcess(command, 0 if works else 2, "", "")

    assert hint(tmp_path / "ok", ["codex"], fake) == []
    assert seen == [True]
    assert len(hint(tmp_path / "bad", ["codex"], Fake(code=2))) == 1


def test_a_codex_that_cannot_run_or_hangs_is_a_failed_sandbox_not_a_crash(tmp_path):
    import subprocess
    assert len(hint(tmp_path / "a", ["codex"], Fake(error=OSError("x")))) == 1
    slow = Fake(error=subprocess.TimeoutExpired("codex", 1))
    assert len(hint(tmp_path / "b", ["codex"], slow)) == 1


def test_no_hint_and_no_codex_call_when_codex_is_not_chosen_or_not_there_or_not_linux(tmp_path):
    for chosen, platform, found in ((["claude-code"], "linux", "/x/codex"),
                                    (["codex"], "macos", "/x/codex"),
                                    (["codex"], "linux", None), (None, "linux", "/x/codex")):
        fake = Fake(code=1)
        assert hint(tmp_path / platform / str(chosen), chosen, fake, platform, found) == []
        assert fake.calls == []


def test_a_broken_record_gives_no_hint(tmp_path):
    root = machine(tmp_path, None, text="not json {")
    fake = Fake(code=1)
    assert doctor.codex_sandbox_lines(root, "linux", run=fake, which=lambda n: "/x") == []
    assert fake.calls == []


def test_main_prints_the_sandbox_note_and_keeps_its_exit_code(monkeypatch, capsys):
    monkeypatch.setattr(
        doctor, "codex_sandbox_lines", lambda root, platform: [doctor.CODEX_SANDBOX_HINT]
    )
    clean = [tool()]
    broken = [tool(verify="no-such-command-xyz --version")]
    assert _main_with(monkeypatch, clean, None) == 0
    assert "(advice only)" in capsys.readouterr().out
    assert _main_with(monkeypatch, broken, None) == 1
    assert "(advice only)" in capsys.readouterr().out


def test_main_prints_the_agent_identity_and_fails_on_its_failure(monkeypatch, capsys):
    """Issue #340: `make doctor` says whether the agent's own login is set up, and fails when
    it is wrong (for example AGENT_LOGIN listed in QUEUE_APPROVERS)."""
    seen = {}

    def report(root, home, environ, *, ci):
        seen["ci"] = ci
        return ["\nagent identity: FAIL: a made-up problem."], seen.setdefault("fail", True)

    monkeypatch.setattr(doctor.agent_identity, "doctor_report", report)
    assert _main_with(monkeypatch, [tool()], "true") == 1
    assert seen["ci"] is True
    assert "agent identity: FAIL: a made-up problem." in capsys.readouterr().out
    seen["fail"] = False
    assert _main_with(monkeypatch, [tool()], None) == 0
    assert seen["ci"] is False


def test_doctor_reports_that_spec_rules_is_off(tmp_path):
    (tmp_path / ".factory").mkdir()
    (tmp_path / ".factory" / "config.env").write_text("SPEC_RULES=off\n")
    assert any("SPEC_RULES is off" in line for line in doctor.spec_lines(tmp_path))
    (tmp_path / ".factory" / "config.env").write_text("SPEC_RULES=on\n")
    assert doctor.spec_lines(tmp_path) == []


class _Done:
    def __init__(self, code, out, err=""):
        self.returncode, self.stdout, self.stderr = code, out, err


def _gh_variable(code, out, seen=None, err=""):
    def run(command, **kw):
        if seen is not None:
            seen.append(command)
        return _Done(code, out, err)
    return run


NOT_FOUND = "variable SPEC_REVIEW_ENABLED was not found\n"


def test_doctor_notes_a_spec_review_left_off_while_the_spec_rules_are_on(tmp_path):
    """#360: SPEC_RULES=on checks specs locally; with the CI review off, say so once."""
    (tmp_path / ".factory").mkdir()
    (tmp_path / ".factory" / "config.env").write_text("SPEC_RULES=on\nAGENT_LOGIN=bot\n")
    for answer in (_gh_variable(1, "", err=NOT_FOUND), _gh_variable(0, "no\n")):
        lines = doctor.override_login_lines(tmp_path, run=answer)
        assert len(lines) == 1 and "SPEC_REVIEW_ENABLED" in lines[0]
        assert "docs/guides/checkers.md" in lines[0] and "advice only" in lines[0]


def test_doctor_says_nothing_of_an_off_review_when_github_cannot_be_read_or_rules_are_off(
        tmp_path):
    (tmp_path / ".factory").mkdir()
    config = tmp_path / ".factory" / "config.env"
    config.write_text("SPEC_RULES=on\nAGENT_LOGIN=bot\n")
    assert doctor.override_login_lines(tmp_path, run=_gh_variable(1, "", err="HTTP 401")) == []
    assert doctor.override_login_lines(tmp_path, run=_gh_variable(1, "", err=NOT_FOUND),
                                       ci=True) == []
    assert doctor.override_login_lines(tmp_path, run=_gh_variable(0, "yes\n")) == []
    config.write_text("SPEC_RULES=off\nAGENT_LOGIN=bot\n")
    seen = []
    assert doctor.override_login_lines(tmp_path, run=_gh_variable(1, "", seen, NOT_FOUND)) == []
    assert seen == []


def test_doctor_warns_when_the_spec_review_is_on_without_an_agent_login(tmp_path):
    """Final review I1 (b): with the person's own login, the override rests on the guard."""
    (tmp_path / ".factory").mkdir()
    (tmp_path / ".factory" / "config.env").write_text("AGENT_LOGIN=\n")
    seen = []
    lines = doctor.override_login_lines(tmp_path, run=_gh_variable(0, "yes\n", seen))
    assert seen == [["gh", "variable", "get", "SPEC_REVIEW_ENABLED"]]
    assert len(lines) == 1 and "AGENT_LOGIN" in lines[0] and "guard" in lines[0]
    assert "advice only" in lines[0]


def test_doctor_says_nothing_when_the_review_is_off_or_an_agent_login_is_set(tmp_path):
    (tmp_path / ".factory").mkdir()
    config = tmp_path / ".factory" / "config.env"
    config.write_text("AGENT_LOGIN=\n")
    assert doctor.override_login_lines(tmp_path, run=_gh_variable(0, "no\n")) == []
    assert doctor.override_login_lines(tmp_path, run=_gh_variable(1, "")) == []
    assert doctor.override_login_lines(tmp_path, run=_gh_variable(0, "yes"), ci=True) == []
    config.write_text("AGENT_LOGIN=factory-bot\n")
    seen = []
    assert doctor.override_login_lines(tmp_path, run=_gh_variable(0, "yes", seen)) == []
    assert seen == []


def test_docs_too_large_for_the_spec_review_is_a_note(tmp_path):
    """#363: a new project from 1.0.7 kept DOCS_PATHS=README.md docs/guides (the starter's
    guides, four times the review's limit)."""
    import spec_review_read
    assert doctor.REVIEW_LIMIT == spec_review_read.MAX_INPUT_CHARS
    config = tmp_path / ".factory" / "config.env"
    config.parent.mkdir()
    config.write_text("SPEC_RULES=on\nDOCS_PATHS=README.md docs/guides\n")
    (tmp_path / "README.md").write_text("# demo\n")
    assert doctor.spec_lines(tmp_path) == []
    (tmp_path / "docs" / "guides").mkdir(parents=True)
    (tmp_path / "docs" / "guides" / "big.md").write_text("x" * (doctor.REVIEW_LIMIT + 1))
    lines = doctor.spec_lines(tmp_path)
    assert len(lines) == 1 and "more than the spec review can send" in lines[0]


def test_doctor_notes_the_review_on_this_machine_instead_of_an_off_ci_review(tmp_path):
    """#365: SPEC_REVIEW_WHERE=machine means the CI review is meant to be off: no GitHub call,
    no off note, a note on the review on this machine."""
    (tmp_path / ".factory").mkdir()
    (tmp_path / ".factory" / "config.env").write_text(
        "SPEC_RULES=on\nAGENT_LOGIN=bot\nSPEC_REVIEW_WHERE=machine\n")
    seen = []
    lines = doctor.override_login_lines(tmp_path, run=_gh_variable(1, "", seen, NOT_FOUND))
    assert lines == [doctor.MACHINE_NOTE] and seen == []
    assert doctor.REVIEW_OFF_NOTE not in lines and "make spec-review" in lines[0]


@pytest.mark.parametrize(("value", "problem"), [("", False), ("ci", False), ("machine", False),
                                                ("off", False), ("laptop", True)])
def test_doctor_reports_a_where_value_that_is_none_of_the_three(tmp_path, value, problem):
    (tmp_path / ".factory").mkdir()
    (tmp_path / ".factory" / "config.env").write_text(f"SPEC_REVIEW_WHERE={value}\n")
    lines = doctor.where_lines(tmp_path)
    assert bool(lines) is problem
    if problem:
        assert "ci, machine, off" in lines[0] and "SPEC_REVIEW_WHERE" in lines[0]


def test_full_local_with_a_hosted_checker_is_one_warning(tmp_path):
    # #371: advice only, and never in CI
    (tmp_path / ".factory").mkdir()
    (tmp_path / ".factory/config.env").write_text("MODEL_PROFILE=local\n")
    (tmp_path / ".factory/local.env").write_text("CHECKER_MODEL_URL=https://203.0.113.5/v1\n")
    lines = doctor.leaves_lines(tmp_path, {})
    assert len(lines) == 1 and lines[0].startswith("\nwarning: MODEL_PROFILE is local")
    assert lines[0].endswith("(advice only).") and "203.0.113.5" not in lines[0]
    assert doctor.leaves_lines(tmp_path, {}, ci=True) == []
    (tmp_path / ".factory/local.env").write_text("CHECKER_MODEL_URL=http://127.0.0.1:8/v1\n")
    assert doctor.leaves_lines(tmp_path, {}) == []


# --- #383: the person's AI tool (AI_TOOL in .factory/local.env) ---------------------------------


def with_tool(root, value):
    (root / ".factory").mkdir(exist_ok=True)
    (root / ".factory" / "local.env").write_text(f"AI_TOOL={value}\n", encoding="utf-8")
    return root


def test_ai_tool_alone_asks_for_its_tool_and_not_claude_code(tmp_path, monkeypatch):
    monkeypatch.delenv("FACTORY_LOCAL_ENV", raising=False)
    root = with_tool(machine(tmp_path, None), "codex")
    assert needed(doctor.for_machine(listed(), root)) == {
        "demo": "all", "claude-code": "optional", "qwen-code": "optional", "codex": "dev"}


def test_ai_tool_joins_the_recorded_setups(tmp_path, monkeypatch):
    # the record and AI_TOOL disagree: both tools are checked (one was installed, one is used)
    monkeypatch.delenv("FACTORY_LOCAL_ENV", raising=False)
    root = with_tool(machine(tmp_path, ["claude-code"]), "qwen")
    assert needed(doctor.for_machine(listed(), root)) == {
        "demo": "all", "claude-code": "dev", "qwen-code": "dev", "codex": "optional"}


def test_with_no_ai_tool_the_record_alone_decides_as_before(tmp_path, monkeypatch):
    monkeypatch.delenv("FACTORY_LOCAL_ENV", raising=False)
    tools = listed()
    assert doctor.for_machine(tools, machine(tmp_path, None)) is tools


def test_an_unknown_ai_tool_is_a_problem_line_and_checked_without_it(tmp_path, monkeypatch):
    monkeypatch.delenv("FACTORY_LOCAL_ENV", raising=False)
    root = with_tool(machine(tmp_path, None), "cursor")
    notes: list[str] = []
    tools = listed()
    assert doctor.for_machine(tools, root, notes.append) is tools
    assert len(notes) == 1 and "AI_TOOL" in notes[0] and "cursor" not in notes[0]
    lines = doctor.ai_tool_lines(root)
    assert len(lines) == 1 and lines[0].startswith("\nproblem: AI_TOOL")
    assert doctor.ai_tool_lines(with_tool(machine(tmp_path / "b", None), "codex")) == []


def test_the_codex_sandbox_note_follows_ai_tool_too(tmp_path, monkeypatch):
    monkeypatch.delenv("FACTORY_LOCAL_ENV", raising=False)
    root = with_tool(machine(tmp_path, None), "codex")
    fake = Fake(code=1)
    assert len(doctor.codex_sandbox_lines(root, "linux", run=fake, which=lambda n: "/x")) == 1


# --- #413: merged branches are deleted on GitHub ------------------------------------------------

def own_repository(root, origin="https://github.com/demo-org/demo.git", starter=True):
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    subprocess.run(["git", "-C", str(root), "remote", "add", "origin", origin], check=True)
    if starter:
        subprocess.run(["git", "-C", str(root), "remote", "add", "starter",
                        "https://github.com/demo-org/factory-starter.git"], check=True)


def test_doctor_notes_when_merged_branches_are_kept_on_github(tmp_path):
    own_repository(tmp_path)
    seen: list[list[str]] = []
    lines = doctor.branch_cleanup_lines(tmp_path, run=_gh_variable(0, "false\n", seen))
    assert seen == [["gh", "repo", "view", "--json", "deleteBranchOnMerge",
                     "-q", ".deleteBranchOnMerge"]]
    assert len(lines) == 1 and "gh repo edit --delete-branch-on-merge" in lines[0]
    assert "advice only" in lines[0]


def test_doctor_says_nothing_when_branch_cleanup_is_on_unknown_or_in_ci(tmp_path):
    own_repository(tmp_path)
    assert doctor.branch_cleanup_lines(tmp_path, run=_gh_variable(0, "true\n")) == []
    assert doctor.branch_cleanup_lines(tmp_path, run=_gh_variable(1, "", err="HTTP 401")) == []
    seen: list[list[str]] = []
    assert doctor.branch_cleanup_lines(tmp_path, run=_gh_variable(0, "false", seen),
                                       ci=True) == []
    assert seen == []


def test_doctor_says_nothing_of_branch_cleanup_before_the_projects_own_repository(tmp_path):
    """#413 re-review N2: a clone whose origin is still the starter (set-up not past the
    repository yet, or the starter itself) gets no note and no GitHub call."""
    seen: list[list[str]] = []
    own_repository(tmp_path, "https://github.com/ElevexAISystems/factory-starter.git",
                   starter=False)
    assert doctor.branch_cleanup_lines(tmp_path, run=_gh_variable(0, "false\n", seen)) == []
    assert seen == []
    installed = tmp_path / "installed"         # an installed project: its own origin
    own_repository(installed, starter=False)
    assert len(doctor.branch_cleanup_lines(installed, run=_gh_variable(0, "false\n"))) == 1
