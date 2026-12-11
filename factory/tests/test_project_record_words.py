"""Issue #414: in a project (STEP_RECORD and CHANGELOG_RECORD off), nothing an agent reads asks
for a step ID, a step file or a changelog file without saying it is only where the setting is
on. An AI in a hand-run session once asked a person for a step ID a project does not use.

Two kinds of project:
- `factory/install` (an existing repository): the factory is installed into the sample project
  for every tool, and what an agent reads there is checked: AGENTS.md and CLAUDE.md, the
  skills, the agents, the `make next` prompts, the checkers' instructions, the READMEs of the two
  record folders and the make targets (`make start`'s usage).
- `./factory-setup --new`: the project keeps the starter's own tree, so the starter's
  agent-read files are checked as they are here (the folder AGENTS.md files, the skills, the
  prompts, the issue and pull request templates; the top AGENTS.md on its own).

A line that names a step ID, a `Step:` or Step line, a step file, `progress/steps/`,
`changelog.d` or `STEP=` must name STEP_RECORD or CHANGELOG_RECORD itself. Only the two record
READMEs may say it once in their opening lines for the whole file.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

import install_repo
from install_helpers import ROOT, install, plain_project

# `Step: `, `Step line` and `STEP=` in their own case: "the next step: ..." and `--step=` ask for
# nothing.
ASKS = re.compile(r"Step: |\bStep line\b|(?i:\bstep IDs?\b|step file)|progress/steps/"
                  r"|changelog\.d\b|\bSTEP=")
SETTING = re.compile(r"STEP_RECORD|CHANGELOG_RECORD")
# The files an agent reads in an installed project (factory/CHANGELOG.md is the history of
# the factory layer, not an instruction).
READ = ("AGENTS.md", "CLAUDE.md", ".claude/**/*.md", ".agents/**/*.md", ".codex/**/*.md",
        ".codex/**/*.toml", "factory/next/*.md", "factory/validators/*.md",
        "factory/ai-tools/**/*.md", "factory/README.md", "progress/steps/README.md",
        "changelog.d/README.md", "factory/factory.mk")
# What a `./factory-setup --new` project keeps of the starter and an agent reads, besides the top
# AGENTS.md (checked on its own below).
KEPT = ("CLAUDE.md", "*/AGENTS.md", ".claude/**/*.md", ".agents/**/*.md", ".codex/**/*.md",
        ".codex/**/*.toml", "factory/next/*.md", "factory/validators/*.md",
        "factory/ai-tools/**/*.md", ".github/ISSUE_TEMPLATE/*.md",
        ".github/pull_request_template.md", "progress/steps/README.md",
        "changelog.d/README.md", "factory/factory.mk")
# Only these may name the setting once, in their opening lines, for the whole file.
RECORD_READMES = ("progress/steps/README.md", "changelog.d/README.md")
OPENING_LINES = 5
# Lines that name the words but ask for nothing, each with its reason.
ASKS_NOTHING = (
    # The setting of the weekly report: which file's step IDs it counts.
    "the file whose step IDs count per phase",
    # The comment of `make changelog-release`, which a release runs.
    "Moves every entry file of changelog.d/",
    # The folder map of the starter's AGENTS.md: it names the folder, it asks for nothing.
    "one file per product change |",
)


def unconditional(target: Path, patterns: tuple[str, ...] = READ) -> list[str]:
    found = []
    for pattern in patterns:
        for path in sorted(target.glob(pattern)):
            if not path.is_file() or "node_modules" in path.parts:
                continue
            name = path.relative_to(target).as_posix()
            lines = path.read_text(encoding="utf-8").splitlines()
            if name in RECORD_READMES and any(SETTING.search(line)
                                              for line in lines[:OPENING_LINES]):
                continue
            for number, line in enumerate(lines, 1):
                if (ASKS.search(line) and not SETTING.search(line)
                        and not any(words in line for words in ASKS_NOTHING)):
                    found.append(f"{name}:{number}: {line.strip()[:160]}")
    return found


@pytest.mark.parametrize("tool", install_repo.BUILT)
def test_an_installed_project_asks_for_no_step_or_changelog_file_unconditionally(tmp_path, tool):
    target = plain_project(tmp_path)
    code, out, err = install(target, tools=tool)
    assert code == 0, out + err
    assert (target / "AGENTS.md").is_file()
    assert unconditional(target) == []


@pytest.mark.starter_only
def test_what_a_new_project_keeps_asks_for_no_step_or_changelog_file_unconditionally():
    assert unconditional(ROOT, KEPT) == []


@pytest.mark.starter_only
def test_the_starters_agents_md_asks_for_no_step_unconditionally():
    # A guard file: the owner makes lines 46-47 conditional. Then this passes, the strict xfail
    # fails the run, and the mark goes in the same pull request.
    assert unconditional(ROOT, ("AGENTS.md",)) == []


@pytest.mark.parametrize("line", [
    "- Every commit ends with `Step: <ID>`.",
    "- Every commit carries the Step line of the issue.",
    "- Add an entry file under changelog.d for the change.",
    "- Ask the person for the step ID.",
    "- Write the step file.",
    "- make start ISSUE=1 NAME=x STEP=P1-S1",
])
def test_the_check_finds_an_unconditional_line(tmp_path, line):
    (tmp_path / "AGENTS.md").write_text(f"# Rules\n\n{line}\n")
    assert unconditional(tmp_path) == [f"AGENTS.md:3: {line}"]


def test_only_the_record_readmes_may_name_the_setting_once_at_the_top(tmp_path):
    skill = tmp_path / ".claude" / "skills" / "x" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("Only where `STEP_RECORD=on`: steps.\n\n- Every commit ends with `Step: x`.\n")
    readme = tmp_path / "progress" / "steps" / "README.md"
    readme.parent.mkdir(parents=True)
    readme.write_text("# Steps\n\nOnly where `STEP_RECORD=on`.\n\nAdd `<step ID>.md` here.\n")
    assert unconditional(tmp_path) == [
        ".claude/skills/x/SKILL.md:3: - Every commit ends with `Step: x`."]
