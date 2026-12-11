import re
from pathlib import Path

import pytest
import yaml

import install_machine
import local_questions
import setups

ROOT = Path(__file__).resolve().parents[2]
GUIDE = ROOT / "docs" / "guides" / "installing.md"
WORKFLOW = ROOT / ".github" / "workflows" / "setup-check.yml"


def read(*parts):
    return ROOT.joinpath(*parts).read_text(encoding="utf-8")


def section(text, heading):
    """The text under one heading of level 2, up to the next heading of level 2."""
    return text.split(f"\n## {heading}\n", 1)[1].split("\n## ", 1)[0]


def commands(text):
    """The lines a person types: the indented lines of a Markdown text."""
    return [line.strip() for line in text.splitlines() if line.startswith("    ")]


@pytest.mark.starter_only
def test_the_readme_start_is_get_the_repository_then_set_up():
    # #370: one way to start; ./factory-setup runs the installer when tools are missing
    start = section(read("README.md"), "Start here")
    typed = [line.strip() for line in start.splitlines() if line.startswith("        ")]
    # #374: lines a person can paste as they are: the real address, the name typed once
    # #396: gh comes from GitHub's own package source (Ubuntu's own is too old), and one
    # sign-in has the scopes set-up needs, so no `gh auth refresh` follows.
    assert typed[0] == "sudo apt-get install -y git curl"
    # #403: the latest release, found when the lines run: no version number in them
    assert typed[-7:] == ["sudo apt-get update && sudo apt-get install -y gh",
                          "gh auth login -s workflow,project",
                          "NAME=my-project",
                          "TAG=$(gh release view -R ElevexAISystems/factory-starter "
                          "--json tagName -q .tagName)",
                          'gh repo clone ElevexAISystems/factory-starter "$NAME" -- '
                          '--branch "$TAG"',
                          'cd "$NAME"',
                          './factory-setup --new "$NAME"']
    assert not re.search(r"\bv?\d+\.\d+\.\d+\b", "\n".join(typed[-5:]))
    assert "apt-get install -y git curl gh" not in start
    assert not any("<" in line for line in typed)
    # #374: `gh auth login` asks questions, so it is a block of its own
    blocks = [block for block in start.split("\n\n") if block.startswith("        ")]
    assert [len(block.splitlines()) for block in blocks] == [6, 1, 5]
    assert blocks[1].strip() == "gh auth login -s workflow,project"
    assert start.count("gh auth login") == 1
    # #375: ./factory-setup starts the installer itself, so the README has no installer line
    assert "./install.sh" in start


def test_the_guide_names_every_option_of_the_installer():
    # #370: the option table moved from the README to installing.md
    options = section(GUIDE.read_text(encoding="utf-8"), "The options")
    for action in install_machine.parser()._actions:
        option = action.option_strings[0]
        if option not in ("-h", "--tools"):
            assert f"`{option}" in options, option


def test_the_guide_says_where_system_commands_run_and_what_was_not_tried():
    where = section(GUIDE.read_text(encoding="utf-8"), "Where system commands run")
    # #384: the installer was tried on one Mac; the guide says what was and what was not.
    assert "Only on Linux with `apt-get`" in where and "Tried on one Mac" in where
    assert "Not tried: the installer on a Mac with no tools yet" in where


def test_the_guide_names_the_steps_the_options_and_every_setup():
    guide = GUIDE.read_text(encoding="utf-8")
    for heading in ("What it does, in order", "The options", "A local setup: the questions",
                    "Run it again", "What it writes down", "Undo", "How it ends", "Not verified"):
        assert f"\n## {heading}\n" in guide, heading
    for key in setups.needs(ROOT):
        assert f"`{key}`" in guide, key
    for option in ("--setup", "--no-sudo", "--yes", "--smoke-test", "--uninstall", "--tools"):
        assert option in guide, option
    assert install_machine.machine_record.FILE in guide


def test_the_guide_says_a_key_is_never_asked_and_names_the_variable():
    asked = section(GUIDE.read_text(encoding="utf-8"), "A local setup: the questions")
    assert "A key is never asked and never written." in asked
    assert f"export {local_questions.local_models.KEY_VARIABLE}=" in asked
    assert "warning" in asked and "never opens your settings file" in asked


def test_the_guide_says_what_an_uninstall_never_removes():
    undo = section(GUIDE.read_text(encoding="utf-8"), "Undo")
    for part in ("system packages installed with `sudo`", "sign-ins", "shell's start file",
                 "A file that git tracks is never removed", "`.claude/` is committed"):
        assert part in undo, part


def test_the_guides_hold_no_price_and_no_duration():
    for name in ("README.md", "docs/guides/installing.md"):
        # One duration is allowed (issue #258): how long the first ./install.sh takes.
        text = read(name).lower().replace("about 10 to 15 minutes", "")
        for word in ("dollar", "us $", " minutes", " seconds", "cents"):
            assert word not in text, (name, word)


def test_the_other_guides_point_at_the_installer():
    assert "./install.sh --setup qwen-code" in read("docs", "guides", "choosing-a-setup.md")
    assert "Run `./install.sh`" in read("docs", "guides", "ai-tool-setup.md")
    adding = read("docs", "guides", "adding-a-tool.md")
    assert "`sudo_install`" in adding and "`uninstall`" in adding and "`needs`" in adding
    assert "guides/installing.md" in read("docs", "README.md")


def linux_steps():
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["linux"]["steps"]


def test_ci_runs_the_installer_on_the_empty_container():
    runs = [step.get("run", "") for step in linux_steps()]
    # #376: the gate is no longer the installer's default, so CI asks for it with --check
    first = "./install.sh --check"
    assert first in runs and "make setup" not in " ".join(runs)
    assert runs.index("./bootstrap.sh") < runs.index(first) < runs.index("make doctor")


def test_ci_checks_that_a_second_run_installs_nothing():
    step = next(step for step in linux_steps() if step.get("name") == "Second run changes nothing")
    # Issue #54: the first run ends with `make check`; the second only shows it installs nothing.
    assert "./install.sh >" in step["run"] and "grep -q '^install'" in step["run"]
    assert "mktemp" in step["run"]      # the output is not left in the checked-out folder


def test_ci_uninstalls_and_ends_with_a_clean_git_status():
    steps = linux_steps()
    names = [step.get("name", "") for step in steps]
    plain = steps[names.index("Uninstall leaves a clean folder and removes no program")]
    assert "./install.sh --uninstall --yes" in plain["run"]
    assert 'git status --porcelain' in plain["run"] and "core.hooksPath" in plain["run"]
    tools = steps[-1]
    assert "./install.sh --uninstall --tools --yes" in tools["run"]
    assert "command -v git && command -v make && command -v curl" in tools["run"]
    assert names.index("Progress check") < names.index(plain["name"]) < len(steps) - 1


def test_the_macos_job_is_left_on_make_setup():
    text = WORKFLOW.read_text(encoding="utf-8")
    macos = yaml.safe_load(text)["jobs"]["macos"]["steps"]
    assert [step.get("run") for step in macos if "run" in step] == [
        "./bootstrap.sh", "make setup", "make doctor",
        "uv run --frozen --project factory pyright -p factory/pyproject.toml",  # issue #421
        "make test-factory"]
    assert "./install.sh was tried on one Mac that had every tool" in text


# --- parked by the final review of plan 2i, closed in the clean-up (P2-S34) ----------------

def test_the_guide_says_what_the_code_does():
    guide = GUIDE.read_text(encoding="utf-8")
    assert "the installer takes the setup you chose last time" in guide
    assert "Replace it? [y/n, Enter = y]" in guide
    assert "Install these with sudo? [y/n, Enter = n]" in guide
    assert "`claude install latest`" in guide and "~/.zshrc" in guide        # #432
    assert "claude update" not in guide and "install.sh | bash" not in guide
    steps = section(guide, "What it does, in order")
    assert "`install.sh` itself gets `uv`" in steps
    assert "6. **`.env`" not in steps


def test_the_guide_says_what_stays_after_an_uninstall_with_tools():
    undo = section(GUIDE.read_text(encoding="utf-8"), "Undo")
    assert "rm ~/.local/bin/uv ~/.local/bin/uvx" in undo
    assert "/etc/apt/sources.list.d/github-cli.list" in undo
    assert "/etc/apt/keyrings/githubcli-archive-keyring.gpg" in undo
    assert "The record goes" in undo


def test_ci_runs_the_factory_tests_once_in_the_first_install():
    # Issue #54: the first install ends with `make check`, whose test step runs the factory
    # tests, so the job runs no `make test-factory` of its own.
    runs = [step.get("run", "") for step in linux_steps()]
    assert "make test-factory" not in runs
    assert "pytest factory/tests" in (ROOT / ".factory" / "config.env").read_text()


def test_setup_check_runs_on_a_pull_request_only_when_the_install_can_change():
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    on = workflow[True]                  # YAML reads the key `on` as true
    paths = on["pull_request"]["paths"]
    for path in ("install.sh", "bootstrap.sh", "factory/tools.yaml",
                 "factory/scripts/install_machine.py", "Makefile", "factory/uv.lock",
                 "backend/uv.lock", "frontend/pnpm-lock.yaml",
                 ".github/workflows/setup-check.yml", ".factory/**"):
        assert path in paths, path
    assert on["push"] == {"branches": ["main"]}
    assert on["schedule"] == [{"cron": "0 3 * * *"}]          # nightly


def test_every_setup_script_the_installer_runs_is_on_the_paths_list():
    paths = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))[True]["pull_request"]["paths"]
    imported = [line.split()[1].split(".")[0] for line in
                (ROOT / "factory" / "scripts" / "install_machine.py").read_text().splitlines()
                if line.startswith(("import ", "from ")) and "__future__" not in line]
    # compat_*: only the smoke test uses them, CI never runs it, and no workflow may name them.
    for name in imported:
        if (ROOT / "factory" / "scripts" / f"{name}.py").is_file() and \
                not name.startswith("compat"):
            assert f"factory/scripts/{name}.py" in paths, name


def test_the_gate_guide_says_when_the_empty_machine_job_runs():
    guide = read("docs", "guides", "the-gate.md")
    for words in ("`setup-check`", "only when", "push to `main`", "every night",
                  "./install.sh --check"):
        assert words in guide, words



def test_setup_check_runs_on_a_pull_request_that_changes_the_factory_tests_or_setup():
    # Issue #323: a fix to a setup-check failure in factory/tests/ was checked only after merge.
    paths = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))[True]["pull_request"]["paths"]
    for path in ("factory/tests/**", "factory/setup/**", "factory-setup"):
        assert path in paths, path
    header = WORKFLOW.read_text(encoding="utf-8").split("\non:", 1)[0]
    assert "factory tests" in header and "factory-setup" in header
    guide = read("docs", "guides", "the-gate.md")
    assert "`factory/tests/`, `factory/setup/` or `factory-setup`" in guide

# --- issue #258: the newcomer audit ---------------------------------------------------------

@pytest.mark.starter_only
def test_the_readme_says_how_long_the_gate_takes_and_the_guide_names_check():
    # #376: the first install does not run the gate; the time is the time of `make check`
    assert "about 10 to 15 minutes" in section(read("README.md"), "Before you start")
    assert "docs/guides/installing.md" in read("README.md")
    machine = section(read("docs", "guides", "accounts-and-costs.md"), "Your machine")
    assert "about 10 to 15 minutes" in machine and "`./install.sh --check`" in machine


@pytest.mark.starter_only
def test_the_readme_has_a_before_you_start_list_above_start():
    text = read("README.md")
    assert text.index("\n## Before you start\n") < text.index("\n## Start here\n")
    before = section(text, "Before you start").lower()
    for word in ("github", "sudo", "claude", "disk", "time", "accounts-and-costs.md"):
        assert word in before, word
    assert "3 GB" in read("docs", "guides", "accounts-and-costs.md")


@pytest.mark.starter_only
def test_the_readme_and_the_status_page_agree():
    status = section(read("README.md"), "Status")
    page = read("docs", "STATUS.md")
    # The README and the status page name the version being released; factory/VERSION follows
    # in the release pull request, so it is this version or the one before (#370).
    version = re.search(r"Version (\d+)\.(\d+)\.(\d+)\.", status)
    assert version and f"Version {version.group(0)[8:]}" in page
    named = tuple(int(part) for part in version.groups())
    released = tuple(int(part) for part in read("factory", "VERSION").strip().split("."))
    assert named == released or (named[:2] == released[:2] and named[2] == released[2] + 1)
    assert "Early" not in status
    assert "Ubuntu 24.04" in status and "macOS is not checked by CI" in status
    assert "macOS is not checked by CI" in page and "macOS 14" not in status


@pytest.mark.starter_only
def test_the_readme_links_the_glossary():
    assert "docs/glossary.md" in read("README.md")


def test_the_glossary_names_the_inside_words():
    glossary = read("docs", "glossary.md")
    for word in ("Gate", "Guard", "Control files", "Setup key", "Step ID", "Parts",
                 "The watch", "The deployer", "`coding`", "`fast`"):
        assert f"**{word}" in glossary or word in glossary, word


@pytest.mark.starter_only
def test_the_readme_names_make_dev_and_the_guide_its_ports_and_dot_env():
    assert "`make dev`" in section(read("README.md"), "Start here")
    guide = read("docs", "guides", "code-skeleton.md")
    assert "make dev API_PORT=" in guide and "WEB_PORT=" in guide and "`.env`" in guide


# --- issue #384: the macOS start, and what is checked on macOS -----------------------------------

@pytest.mark.starter_only
def test_the_readme_gives_the_macos_start_next_to_the_ubuntu_one():
    text = read("README.md")
    assert "Homebrew" in section(text, "Before you start")
    start = section(text, "Start here")
    assert "On a Mac these lines are one: `brew install git gh`" in start
    # The Homebrew line is not a block of its own: the two blocks to paste stay as they are.
    assert not [line for line in start.splitlines() if line.startswith("        brew")]


def test_the_setup_guide_gives_the_macos_start():
    guide = read("docs", "guides", "setup.md")
    assert "`sudo apt-get install -y git curl`" in guide and "`brew install git gh`" in guide
    assert "apt-get install -y git curl gh" not in guide


def test_the_installer_guide_says_what_was_tried_on_macos():
    part = section(GUIDE.read_text(encoding="utf-8"), "Where system commands run")
    for words in ("On macOS", "`brew install git gh`", "Tried on one Mac", "Not tried",
                  "Intel chip"):
        assert words in part, words
    assert "Nothing of the installer was tried on macOS" not in GUIDE.read_text(encoding="utf-8")


@pytest.mark.starter_only
def test_the_status_page_says_what_is_checked_on_macos():
    page = read("docs", "STATUS.md")
    line = next(line for line in page.splitlines() if line.startswith("Version "))
    for words in ("macOS is not checked by CI", "What was checked on macOS by hand",
                  "`make doctor`", "`make check`", "Not checked on macOS"):
        assert words in line, words
    assert "the installer was not tried on macOS" not in page


@pytest.mark.parametrize(("guide", "words"), [
    ("ci-runner.md", "Linux only"),
    ("ai-tool-setup.md", "Linux only (macOS has no AppArmor)"),
    ("local-models.md", "On macOS your home folder is `/Users/you`"),
    ("what-runs-where.md", "`release` runs it on the release pull request only"),
    ("the-gate.md", "`CI_MACOS` with the value `release`"),
])
def test_a_linux_only_guide_says_so_or_gives_the_macos_form(guide, words):
    assert words in read("docs", "guides", guide)


# --- issue #396: gh installed once, signed in once ----------------------------------------------

@pytest.mark.starter_only
def test_the_readme_installs_gh_from_the_source_install_sh_uses():
    """The README's gh lines use the package source of factory/tools.yaml, so ./install.sh
    finds a gh new enough and does not install it again."""
    from tools import load_tools
    gh = {tool.name: tool for tool in load_tools(ROOT / "factory" / "tools.yaml")}["gh"]
    start = section(read("README.md"), "Start here")
    for command in gh.sudo_install["linux"]:
        for word in command.split():
            if word.startswith(("https://", "/etc/apt/")):
                assert word.strip('"') in start, word


def test_the_readme_and_the_setup_guide_give_the_sign_in_of_set_up():
    from setup import machine
    assert machine.LOGIN == "gh auth login -s workflow,project"
    guide = read("docs", "guides", "setup.md")
    assert f"`{machine.LOGIN}`" in guide
    assert "gh auth login`" not in guide.replace(f"`{machine.LOGIN}`", "")
