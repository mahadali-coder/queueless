"""The installer's output per tool equals the golden files (spec 07, "How we prove it", 1).

FACTORY_UPDATE_GOLDEN=1 writes the golden files again; the test then fails in CI, so a
golden change is always a change a person committed. Golden copies end in `.golden`, so a
golden AGENTS.md or .gitignore is never read as a real one.

Copied files are left out of the goldens: they are the repository's own tracked files, which
a project made from the starter extends with its own (`test_install_repo.py` checks each
copied file against the repository instead). So the goldens hold in such a project too.
"""
from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path

import pytest

import install_repo
from install_helpers import ROOT, install, plain_project

GOLDEN = ROOT / "factory" / "tests" / "golden" / "install"
RECORD = ".factory/installed.json"


def rendered() -> dict[str, str]:
    return install_repo._cc_generate(ROOT).render(ROOT, by="factory/install")


def file_list(target: Path) -> str:
    """`path kind op` for each recorded path of a first install, sorted."""
    record = json.loads((target / RECORD).read_text(encoding="utf-8"))
    return "".join(f"{path} {entry['kind']} create\n" if entry["kind"] != "seed"
                   else f"{path} seed seed\n" for path, entry in sorted(record["files"].items())
                   if entry["kind"] != "copied")


def masked_record(target: Path) -> str:
    record = json.loads((target / RECORD).read_text(encoding="utf-8"))
    record["files"] = {path: entry for path, entry in record["files"].items()
                       if entry["kind"] != "copied"}
    text = json.dumps(record, indent=2, sort_keys=True) + "\n"
    text = re.sub(r'"[0-9a-f]{64}"', '"<sha256>"', text)
    return re.sub(r'"[0-9a-f]{40}"', '"<commit>"', text)


def compared(target: Path) -> dict[str, str]:
    """The files that must equal their golden copy: every generated, block and seed file,
    except those cc_generate.render gives, which are compared with render itself."""
    record = json.loads((target / RECORD).read_text(encoding="utf-8"))
    skip = set(rendered())
    # A key with `#` names a block of a file (the map of plan 7d): that file is compared.
    return {path: (target / path).read_text(encoding="utf-8")
            for path, entry in record["files"].items()
            if entry["kind"] != "copied" and path not in skip and "#" not in path}


@pytest.mark.parametrize("tool", install_repo.BUILT)
def test_golden_output_per_tool(tmp_path, tool):
    target = plain_project(tmp_path)
    code, _, err = install(target, tools=tool)
    assert code == 0, err
    files = {"files.txt": file_list(target), "installed.json": masked_record(target),
             **compared(target)}
    folder = GOLDEN / tool
    if os.environ.get("FACTORY_UPDATE_GOLDEN") == "1":
        shutil.rmtree(folder, ignore_errors=True)
        for name, text in files.items():
            path = folder / f"{name}.golden"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        assert os.environ.get("CI", "").lower() not in ("1", "true"), \
            "FACTORY_UPDATE_GOLDEN=1 in CI: the golden files must be committed, not made here"
    stored = {path.relative_to(folder).as_posix()[:-len(".golden")]:
              path.read_text(encoding="utf-8") for path in folder.rglob("*.golden")}
    assert sorted(stored) == sorted(files)
    for name, text in files.items():
        assert text == stored[name], name


def test_claude_files_equal_cc_generate_render(tmp_path):
    target = plain_project(tmp_path)
    install(target)
    for path, text in rendered().items():
        assert (target / path).read_text(encoding="utf-8") == text, path
    assert "factory/install" in (target / ".claude/agents/spec-checker.md").read_text()
    assert '"by": "factory/install"' in (target / "factory/ai-tools/claude-code.json").read_text()


def test_workflow_is_the_same_for_every_tool():
    # Plan 7b, Task 4: the CI half of the acceptance check is one workflow for every tool.
    texts = {folder.name: (folder / ".github/workflows/factory-check.yml.golden").read_bytes()
             for folder in GOLDEN.iterdir() if folder.is_dir()}
    assert len(texts) == 3 and len(set(texts.values())) == 1, sorted(texts)


# --- plan 7b, Task 2: one skill text, no bypass flag ---------------------------------------------

SKILLS = (".claude/skills/validate/SKILL.md", ".agents/skills/validate/SKILL.md")
BYPASS = ("--dangerously-bypass", "--yolo", "--dangerously-skip-permissions",
          "bypassPermissions", "danger-full-access")


def test_skill_is_identical_in_every_folder():
    parts = {tool: {item.path: item.content for item in install_repo.TOOL_PARTS[tool](ROOT).files}
             for tool in install_repo.BUILT}
    texts = [files[path] for files in parts.values() for path in SKILLS if path in files]
    assert SKILLS[0] in parts["claude-code"] and SKILLS[1] in parts["codex"]
    assert SKILLS[0] in parts["opencode"]
    assert len(texts) == 3 and len(set(texts)) == 1


def test_install_three_tools_writes_one_skill_text(tmp_path):
    items = install_repo.wanted(ROOT, tmp_path, ("claude-code", "codex", "opencode"), "@o")
    skills = {item.path: item.content for item in items if item.path in SKILLS}
    assert sorted(skills) == sorted(SKILLS) and len(set(skills.values())) == 1
    target = plain_project(tmp_path)
    code, _, err = install(target, tools="claude-code,codex,opencode")
    assert code == 0, err
    assert (target / SKILLS[0]).read_bytes() == (target / SKILLS[1]).read_bytes()


def test_no_bypass_flag_in_any_generated_file(tmp_path):
    import cx_generate
    import oc_generate

    from test_oc_generate import LOCAL
    target = plain_project(tmp_path)
    assert install(target, tools="claude-code,codex,opencode")[0] == 0
    record = json.loads((target / RECORD).read_text(encoding="utf-8"))
    texts = {path: (target / path).read_text(encoding="utf-8")
             for path, entry in record["files"].items()
             if entry["kind"] != "copied" and "#" not in path}
    texts.update(cx_generate.render_machine(target))
    texts.update(oc_generate.render(target, oc_generate.Local(LOCAL)))
    texts.update({f"frontier {path}": text for path, text in oc_generate.render(
        target, oc_generate.Frontier("anthropic/some-model")).items()})
    assert ".codex/config.toml" in texts and ".codex/hooks.json" in texts
    assert "opencode.json" in texts and ".claude/settings.json" in texts
    assert ".opencode/agents/spec-checker.md" in texts and "frontier opencode.json" in texts
    for path, text in texts.items():
        for flag in BYPASS:
            assert flag not in text, (path, flag)
