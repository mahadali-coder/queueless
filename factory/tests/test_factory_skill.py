"""The factory skill (issue #371): a map that names every factory make target and setting, and
whose links resolve. Targets a project adds to its own Makefile are never required."""
import re
from pathlib import Path

import cc_generate
import cx_generate
import pytest
import qc_generate

import generate_core
import install_repo
import local_models
from make_helpers import phony_targets

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / generate_core.FACTORY_SKILL_SOURCE
MAIN = SOURCE / "SKILL.md"
# The starter Makefile's targets that build or run the product, not the factory.
PRODUCT_TARGETS = {"test", "dev", "api-client", "proxy-check", "mutation", "user"}
SETTING = re.compile(r"^#? ?([A-Z][A-Z0-9_]+)=", re.MULTILINE)
LINK = re.compile(r"\]\(([^)#\s]+)(?:#[^)]*)?\)")
MAKE = re.compile(r"`make ([a-z][a-z-]*)")


def skill_files() -> list[Path]:
    return sorted(SOURCE.glob("*.md"))


def all_text() -> str:
    return "\n".join(path.read_text(encoding="utf-8") for path in skill_files())


def targets_of(path: Path) -> set[str]:
    return {word for line in path.read_text(encoding="utf-8").splitlines()
            if line.startswith(".PHONY:") for word in line.split()[1:]}


def named(text: str, word: str) -> bool:
    return re.search(rf"(?<![A-Za-z0-9_-]){re.escape(word)}(?![A-Za-z0-9_-])", text) is not None


def test_the_skill_has_a_short_main_file_with_its_front_matter():
    text = MAIN.read_text(encoding="utf-8")
    assert len(text.splitlines()) < 80
    front = text.split("---\n")[1]
    assert "name: factory\n" in front
    for word in ("configure", "customise", "how the factory works", "which setting",
                 "something failed", "I'm new", "what next", "explain"):
        assert word in front, word


def test_every_target_of_factory_mk_is_named_in_the_main_file():
    text = MAIN.read_text(encoding="utf-8")
    missing = [name for name in sorted(targets_of(ROOT / "factory/factory.mk"))
               if f"`make {name}`" not in text]
    assert not missing


@pytest.mark.starter_only      # a project may add targets of its own to its Makefile
def test_every_factory_target_of_the_starter_makefile_is_named_in_the_main_file():
    text = MAIN.read_text(encoding="utf-8")
    factory = targets_of(ROOT / "Makefile") - PRODUCT_TARGETS
    missing = [name for name in sorted(factory) if f"`make {name}`" not in text]
    assert not missing


def test_every_make_target_the_skill_names_exists():
    targets = phony_targets()
    for path in skill_files():
        for name in MAKE.findall(path.read_text(encoding="utf-8")):
            assert name in targets, f"{path.name}: make {name}"


def settings() -> set[str]:
    found: set[str] = set()
    sources = [ROOT / "factory/install-templates/config.env", ROOT / ".factory/local.env.example",
               *sorted((ROOT / "factory/profiles").glob("*.env"))]
    for path in sources:
        found |= set(SETTING.findall(path.read_text(encoding="utf-8")))
    return found


def test_every_setting_is_named_in_the_skill():
    found = settings()
    assert {"REQUIRED_STEPS", "LOCAL_BASE_URL", "ROUTE_T4_MODEL", "CHECKER_MODEL_URL"} <= found
    text = all_text()
    assert not [name for name in sorted(found) if not named(text, name)]


@pytest.mark.starter_only      # a project's own settings file may hold lines of its own
def test_every_line_of_the_starters_own_settings_is_named_in_the_skill():
    found = set(SETTING.findall((ROOT / ".factory/config.env").read_text(encoding="utf-8")))
    assert {"COMPARE_MODELS", "REPORT_DIR"} <= found
    text = all_text()
    assert not [name for name in sorted(found) if not named(text, name)]


def test_every_relative_link_of_the_skill_resolves():
    for path in skill_files():
        for target in LINK.findall(path.read_text(encoding="utf-8")):
            if "://" in target:
                continue
            assert (path.parent / target).is_file(), f"{path.name}: {target}"


def test_every_guide_the_skill_names_exists():
    for path in skill_files():
        for name in re.findall(r"`(docs/[a-z0-9/_.-]+\.md)`", path.read_text(encoding="utf-8")):
            assert (ROOT / name).is_file(), f"{path.name}: {name}"


def test_the_skill_names_no_path_of_this_starter_checkout():
    for path in skill_files():
        text = path.read_text(encoding="utf-8")
        assert "/home/" not in text and "elevexai" not in text.lower(), path.name


def test_every_tool_gets_the_same_skill_files():
    claude = cc_generate.factory_skill(ROOT)
    codex = {name: text for name, text in cx_generate.render_committed(ROOT).items()
             if name.startswith(cx_generate.FACTORY_SKILL)}
    names = sorted(path.name for path in skill_files())
    assert sorted(Path(name).name for name in claude) == names
    assert sorted(claude.values()) == sorted(codex.values())
    rendered = cc_generate.render(ROOT)
    for name, text in claude.items():
        assert rendered[name] == text
        assert (ROOT / name).read_text(encoding="utf-8") == text, f"{name}: run make ai-tools"
    main = claude[f"{cc_generate.FACTORY_SKILL}/SKILL.md"]
    assert main.startswith("---\n# Generated by `make ai-tools` from ")
    assert "\nname: factory\n" in main.split("\n---\n")[0]
    local = qc_generate.render(ROOT, _local())
    assert {name for name in local if name.startswith(qc_generate.FACTORY_SKILL)} == {
        f"{qc_generate.FACTORY_SKILL}/{name}" for name in names}


def _local() -> local_models.Local:
    return local_models.Local(base_url="http://127.0.0.1:1/v1", coding="c", fast="f",
                              context_tokens=None, extra_body={}, gateway_claude_settings="",
                              codex_profile="")


def test_opencode_installs_the_skill_where_it_reads_it():
    paths = {item.path for item in install_repo.opencode_part(ROOT).files}
    assert f"{cc_generate.FACTORY_SKILL}/SKILL.md" in paths


def test_an_older_starter_without_the_skill_gives_no_files(tmp_path):
    assert generate_core.factory_skill(tmp_path, ".claude/skills/factory") == {}


def test_a_skill_folder_without_its_main_file_is_an_error(tmp_path):
    folder = tmp_path / generate_core.FACTORY_SKILL_SOURCE
    folder.mkdir(parents=True)
    (folder / "gate.md").write_text("# Gate\n")
    with pytest.raises(generate_core.GenerateError):
        generate_core.factory_skill(tmp_path, ".claude/skills/factory")
    (folder / "SKILL.md").write_text("# no front matter\n")
    with pytest.raises(generate_core.GenerateError):
        generate_core.factory_skill(tmp_path, ".claude/skills/factory")


def test_the_installed_agents_block_points_to_the_skill():
    block = (ROOT / "factory/install-templates/agents-block.md").read_text(encoding="utf-8")
    assert "`.claude/skills/factory/SKILL.md`" in block
    assert "`.agents/skills/factory/SKILL.md`" in block


# Issue #450: the pages that help a newcomer work alone.
NEWCOMER_PAGES = ("troubleshooting.md", "next-day.md", "first-day.md")
SCRIPT = re.compile(r"`(?:\./)?((?:factory/(?:scripts|setup|taskqueue)/)[a-z_./-]+|"
                    r"factory-setup|install\.sh)")
SEEN = re.compile(r"^\| `([^`]+)`", re.MULTILINE)
SOURCES = ("factory/scripts", "factory/setup", "factory/taskqueue", ".githooks")


def test_the_newcomer_pages_are_short_and_linked_from_the_question_table():
    table = MAIN.read_text(encoding="utf-8").split("## Which guide answers which question")[1]
    for name in NEWCOMER_PAGES:
        path = SOURCE / name
        assert len(path.read_text(encoding="utf-8").splitlines()) <= 120, name
        assert f"]({name})" in table, name


def test_every_script_the_skill_names_exists():
    for path in skill_files():
        for name in SCRIPT.findall(path.read_text(encoding="utf-8")):
            assert (ROOT / name).exists(), f"{path.name}: {name}"


def source_text() -> str:
    return "\n".join(file.read_text(encoding="utf-8") for folder in SOURCES
                     for file in sorted((ROOT / folder).rglob("*"))
                     if file.is_file() and file.suffix in ("", ".py", ".sh"))


def test_every_message_the_troubleshooting_page_shows_is_in_the_code():
    """A row's first cell is the text a person sees, word for word from the code."""
    text = (SOURCE / "troubleshooting.md").read_text(encoding="utf-8")
    code = source_text()
    seen = SEEN.findall(text)
    assert len(seen) >= 15
    assert not [line for line in seen if line not in code]
