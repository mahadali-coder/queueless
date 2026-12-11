"""STEP_RECORD and CHANGELOG_RECORD (issue #333): the starter keeps its own build journal (both
on); a project made by the reset or by the installer has neither (both off)."""
from pathlib import Path

import pytest

import check
import progress_check

ROOT = Path(__file__).resolve().parents[2]
GOLDEN = ROOT / "factory" / "tests" / "golden" / "install"


@pytest.mark.starter_only
def test_the_starter_keeps_both_records_on():
    config = check.read_config(ROOT / ".factory" / "config.env")
    assert config["STEP_RECORD"] == "on" and config["CHANGELOG_RECORD"] == "on"


@pytest.mark.parametrize("path", [ROOT / "factory" / "install-templates" / "config.env",
                                  *sorted(GOLDEN.glob("*/.factory/config.env.golden"))])
def test_an_installed_project_has_both_records_off(path):
    config = check.read_config(path)
    assert config["STEP_RECORD"] == "off" and config["CHANGELOG_RECORD"] == "off"


@pytest.mark.parametrize("text, expected", [
    ("STEP_RECORD=on\n", "on"), ("STEP_RECORD=off\n", "off"), ("STEP_RECORD=yes\n", "off"),
    ("STEP_RECORD=onn\n", "off"), ("STEP_RECORD=ON\n", "on"), ("STEP_RECORD=On\n", "on"),
    ("", "off"),
    ("STEP_RECORD='on'\n", "on"), ("STEP_RECORD= on \n", "on")])
def test_the_reader_gives_on_only_for_on(tmp_path, text, expected):
    # As next_task.py's QueueConfig reads it: `on` in any case is on; anything else is off.
    (tmp_path / ".factory").mkdir()
    (tmp_path / ".factory" / "config.env").write_text(text)
    assert progress_check.record_setting(tmp_path, "STEP_RECORD") == expected


def test_a_missing_file_means_off(tmp_path):
    assert progress_check.record_setting(tmp_path, "CHANGELOG_RECORD") == "off"


def test_this_tree_has_a_valid_value_for_each_record():
    # The project-side twin of the starter test: runs in the starter and in every project.
    for name in ("STEP_RECORD", "CHANGELOG_RECORD"):
        raw = progress_check.raw_record(ROOT, name)
        assert progress_check.record_problem(name, raw) is None, raw


@pytest.mark.parametrize("value, on", [("on", True), (" ON ", True), ("On", True),
                                       ("'on'", True), ("off", False), ("", False),
                                       (None, False), ("yes", False), ("onn", False)])
def test_one_shared_reader_says_on_or_not(value, on):
    assert progress_check.record_is_on(value) is on


@pytest.mark.parametrize("value, problem", [
    ("on", None), ("OFF", None), ("", None), (None, None), ("  off ", None),
    ("yes", "STEP_RECORD=yes is not on or off: read as off"),
    ("true", "STEP_RECORD=true is not on or off: read as off"),
    ("onn", "STEP_RECORD=onn is not on or off: read as off")])
def test_a_value_that_is_not_on_or_off_is_named(value, problem):
    assert progress_check.record_problem("STEP_RECORD", value) == problem


def config(root, text):
    (root / ".factory").mkdir(exist_ok=True)
    (root / ".factory" / "config.env").write_text(text)


def test_the_progress_check_names_a_bad_value(tmp_path, capsys):
    config(tmp_path, "STEP_RECORD=yes\n")
    assert progress_check.main(["--repo", str(tmp_path), "--range", "HEAD"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("progress check: not run: no step record on this project")
    assert "STEP_RECORD=yes is not on or off: read as off" in out


def test_doctor_names_a_bad_record_value(tmp_path):
    import doctor
    config(tmp_path, "STEP_RECORD=yes\nCHANGELOG_RECORD=off\n")
    lines = doctor.record_lines(tmp_path)
    assert any("STEP_RECORD=yes is not on or off: read as off" in line for line in lines)
    assert not any("CHANGELOG_RECORD" in line for line in lines)
    config(tmp_path, "STEP_RECORD=ON\n")
    assert doctor.record_lines(tmp_path) == []
    assert doctor.record_lines(tmp_path / "nowhere") == []


TEMPLATES = ROOT / "factory" / "install-templates"


def test_the_installed_agents_block_asks_for_steps_and_entries_only_where_on():
    block = (TEMPLATES / "agents-block.md").read_text()
    step_line = next(line for line in block.splitlines() if "`Step: <step ID>`" in line)
    assert step_line.startswith("- Only where `STEP_RECORD=on` in `.factory/config.env`")
    entry = next(line for line in block.splitlines() if "changelog.d/" in line)
    assert entry.startswith("- Only where `CHANGELOG_RECORD=on` in `.factory/config.env`")
    for golden in sorted(GOLDEN.glob("*/AGENTS.md.golden")):
        assert step_line in golden.read_text(), golden


@pytest.mark.parametrize("name, setting", [("steps-readme.md", "STEP_RECORD"),
                                           ("changelog-entries-readme.md", "CHANGELOG_RECORD")])
def test_the_seeded_readmes_say_the_folder_is_used_only_where_on(name, setting):
    text = (TEMPLATES / name).read_text()
    assert f"Only where `{setting}=on` in `.factory/config.env`" in text


def test_the_build_prompt_asks_for_a_changelog_entry_only_for_product_code():
    build = (ROOT / "factory" / "next" / "build-prompt.md").read_text()
    line = next(line for line in build.splitlines() if line.startswith("{if CHANGELOG_RECORD}"))
    assert "product code" in line


def test_the_task_template_says_how_the_starter_names_a_step():
    text = (ROOT / ".github" / "ISSUE_TEMPLATE" / "task.md").read_text()
    assert "STEP_RECORD=on" in text and "Step: P<n>-S<n>" in text


def test_an_upgrade_says_plainly_what_stops_when_the_records_are_not_set(tmp_path):
    import install_repo
    config(tmp_path, "LINT_CMD=x\n")
    lines = install_repo.new_settings(ROOT, tmp_path)
    assert install_repo.RECORDS_NOT_SET in lines
    assert install_repo.RECORDS_NOT_SET == (
        "STEP_RECORD and CHANGELOG_RECORD are not set, so they read as off: the progress check "
        "and the changelog rule of the product code no longer run. To keep them, add "
        "STEP_RECORD=on and CHANGELOG_RECORD=on.")
    config(tmp_path, "STEP_RECORD=off\nCHANGELOG_RECORD=off\n")
    assert install_repo.RECORDS_NOT_SET not in install_repo.new_settings(ROOT, tmp_path)


@pytest.mark.parametrize("value", ['"on', "on'", "'on", '"on"', "'on'", "\"on'", " 'ON' ", "on"])
def test_the_queue_and_the_gate_read_a_quoted_record_the_same_way(value):
    # Review M3 (#330): one pair of matching quotes is taken off; a lone quote stays.
    from queue_rules import QueueConfig
    queue = QueueConfig.from_env_text(f"STEP_RECORD={value}\n").step_record
    assert queue is progress_check.record_is_on(value), value


def test_doctor_names_a_bad_factory_tests_value(tmp_path):
    # Review M4 (#330): the gate stops on it, so doctor names it first.
    import doctor
    config(tmp_path, "FACTORY_TESTS=Always\n")
    lines = doctor.factory_tests_lines(tmp_path)
    assert any("FACTORY_TESTS is 'Always'" in line for line in lines)
    for good in ("FACTORY_TESTS=always\n", "FACTORY_TESTS=when-changed\n", ""):
        config(tmp_path, good)
        assert doctor.factory_tests_lines(tmp_path) == []
    assert doctor.factory_tests_lines(tmp_path / "nowhere") == []


def test_the_installed_agents_block_knows_the_talk_flow():
    # Review M1 (#330): an installed project's agent knows approve-in-chat and `make next N=`.
    block = (TEMPLATES / "agents-block.md").read_text()
    for words in ("gh issue edit <n> --add-label ready-for-factory", "make next N=<n>",
                  "Never build a plan in the same session"):
        assert words in block, words
        for golden in sorted(GOLDEN.glob("*/AGENTS.md.golden")):
            assert words in golden.read_text(), golden
