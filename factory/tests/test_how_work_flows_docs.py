"""Release 1.0.5 docs (issue #335): the agent knows the commands, and the page on how work flows."""
import re
import subprocess
from pathlib import Path

import pytest
from setup.summary import summary_lines

ROOT = Path(__file__).resolve().parents[2]


def read(path):
    return (ROOT / path).read_text(encoding="utf-8")


def test_agents_md_has_the_section_with_every_command():
    text = read("AGENTS.md")
    assert "## What a person says, and what you run" in text
    section = text.split("## What a person says, and what you run", 1)[1].split("\n## ", 1)[0]
    for words in ("I have an idea", "make it an issue", "what is ready", "why is #n not offered",
                  "I approve #n", "I approve the spec on #n", "build #n now", "give #n back",
                  "status", "make next WHY=yes", "make next N=<n>", "make next FREE=<n>",
                  "gh issue edit n --add-label ready-for-factory",
                  "spec-approved", "one per task"):
        assert words in section, words
    assert "Only a person sets ready-for-factory" in text
    assert "the agent never sets it" not in text


@pytest.mark.starter_only
def test_the_page_exists_and_is_linked_from_the_four_places():
    assert (ROOT / "docs/guides/how-work-flows.md").is_file()
    assert "](docs/guides/how-work-flows.md)" in read("README.md")
    assert read("docs/README.md").count("](guides/how-work-flows.md)") == 1
    for name in ("how-we-work.md", "next.md", "tasks.md"):
        assert "](how-work-flows.md)" in read(f"docs/guides/{name}"), name
    page = read("docs/guides/how-work-flows.md")
    for words in ("make next N=<n>", "spec-first", "spec-approved", "judgment", "claim"):
        assert words in page.lower() or words in page, words


@pytest.mark.starter_only
def test_the_docs_describe_one_label_and_no_step_on_a_project():
    tasks, nxt = read("docs/guides/tasks.md"), read("docs/guides/next.md")
    assert "Only `ready-for-factory` is needed" in tasks
    assert "no kind label means `routine`" in nxt.lower() or "no kind label" in nxt
    assert "N=<n>" in nxt
    assert "STEP_RECORD=on" in read("docs/guides/recording-progress.md")
    first = read("README.md").split("\n## Your first change\n", 1)[1].split("\n## ", 1)[0]
    assert "make next N=<n>" in first      # the record rule is in recording-progress.md (#370)


def test_teammate_line_and_start_text_match_the_new_flow():
    from setup.main import TEAMMATE
    assert "make next N=<n>" in TEAMMATE and TEAMMATE.endswith(".")
    board = read("docs/guides/issues-and-board.md")
    assert "Where `STEP_RECORD=on`" in board
    assert "STEP_RECORD" in read("docs/guides/how-we-work.md")


def test_setup_next_lines_talk_to_the_agent():
    nxt = "\n".join(summary_lines({"name": "d", "repo": "o/d", "issue": "1",
                                   "owner_type": "Organization"})).split("Next:")[1]
    assert "Tell the agent your idea" in nxt
    assert "I approve #" in nxt
    assert "make next N=<n>" in nxt
    assert "ready-for-factory and routine" not in nxt


# --- text an agent follows asks for a record only where the setting is on (#330 review I2) -------

ADDS_CHANGELOG = re.compile(r"(?i)\b(add|adds|needs)\b[^.]*?(changelog entry"
                            r"|entry file(?! in `factory/)|(?<!factory/)changelog\.d/<)")
WANTS_STEP_LINE = re.compile(r"(?i)(with|carries|carry|ends with|end with|holds?) (a |the |"
                             r"its )?(line )?`Step:")


def _agent_texts():
    tracked = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True,
                             check=True).stdout.split()
    for path in tracked:
        if path.startswith(("progress/", "docs/superpowers/", "factory/tests/")):
            continue
        if not (ROOT / path).exists():       # deleted, not yet committed: `make new-project`
            continue                          # removes the example module before its gate
        if (path.endswith("AGENTS.md") or re.fullmatch(r"docs/(guides|specs)/[^/]+\.md", path)
                or re.fullmatch(r"examples/[^/]+/README\.md", path)
                or re.fullmatch(r"factory/(install-templates|next)/[^/]+\.md", path)):
            yield path


def _scoped_lines(text: str, setting: str):
    """Each line, with whether it is scoped to `setting`: the line names it, or the first
    paragraph of its section or of the page does."""
    page_head = text.split("\n\n", 2)[:2]
    page_scoped = any(setting in part for part in page_head)
    section_scoped = False
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("#"):
            following = "\n".join(lines[i + 1:i + 4])
            section_scoped = setting in following
            continue
        yield line, page_scoped or section_scoped or setting in line


@pytest.mark.parametrize("pattern,setting", [(ADDS_CHANGELOG, "CHANGELOG_RECORD"),
                                             (WANTS_STEP_LINE, "STEP_RECORD")])
def test_every_record_instruction_names_its_setting(pattern, setting):
    unscoped = []
    for path in _agent_texts():
        for line, scoped in _scoped_lines(read(path), setting):
            if pattern.search(line) and not scoped:
                unscoped.append(f"{path}: {line[:90]}")
    assert unscoped == []


def test_the_merge_upgrade_names_the_three_settings_and_the_project_values():
    upgrade = read("docs/guides/upgrade.md")
    part = upgrade.split("**A setting that arrives with the merge.**", 1)[1]
    part = part.split("**Why not", 1)[0]
    for words in ("STEP_RECORD=on", "CHANGELOG_RECORD=on", "FACTORY_TESTS=always",
                  "STEP_RECORD=off", "CHANGELOG_RECORD=off", "FACTORY_TESTS=when-changed"):
        assert words in part, words
    assert "end with your step ID, as usual" not in upgrade
    spec = read("docs/designs/factory-setup.md")
    line = next(x for x in spec.splitlines() if "made from the starter: merge" in x)
    for name in ("STEP_RECORD", "CHANGELOG_RECORD", "FACTORY_TESTS"):
        assert name in line, name


def test_the_changelog_rule_is_not_inside_the_step_record_section():
    # Review M2 (#330): a project may turn on CHANGELOG_RECORD alone.
    text = read("AGENTS.md")
    progress = text.split("## Progress", 1)[1].split("\n## ", 1)[0]
    assert "changelog.d/" not in progress
    line = next(x for x in text.splitlines() if "`changelog.d/<issue>-<short-name>.md`" in x)
    assert "CHANGELOG_RECORD=on" in line


def test_the_issue_command_is_one_gh_runs_without_a_prompt():
    # Review M7 (#330): `--template` does not go with a body and asks for input alone.
    text = read("AGENTS.md")
    assert "--template task" not in text
    assert "--body-file" in text and ".github/ISSUE_TEMPLATE/task.md" in text


def test_a_pull_request_is_not_asked_for_a_step_line():
    # Review M8 (#330): the commits carry the step; the PR template has no Step line.
    assert "Step:" not in read(".github/pull_request_template.md")
    assert "carries the `Step:` line" not in read("AGENTS.md")
    assert "names its step too" not in read("docs/guides/tasks.md")


def test_who_adds_the_kind_and_risk_labels_is_said_once_the_same_way():
    # Review M6 (#330): the agent adds the labels the person agrees to, before the approval.
    assert "An agent never sets it" not in read("docs/guides/tasks.md")
    for path in ("AGENTS.md", "docs/guides/tasks.md"):
        assert "the labels the person agrees to" in read(path), path


def test_nightly_due_runs_under_the_system_python():
    # Review M5 (#330): the nightly step runs it with the container's python3, before setup.
    system = Path("/usr/bin/python3")
    if not system.is_file():
        pytest.skip("no /usr/bin/python3 here")
    import tempfile
    with tempfile.TemporaryDirectory() as folder:
        config = Path(folder) / "config.env"
        config.write_text("FACTORY_TESTS=when-changed\n"
                          "TEST_CMD=uv run pytest factory/tests -q && make test\n")
        done = subprocess.run([str(system), "factory/scripts/nightly_due.py", str(config)],
                              cwd=ROOT, capture_output=True, text=True, check=False,
                              env={"PATH": "/usr/bin:/bin"})
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "run=yes"
