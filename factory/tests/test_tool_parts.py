"""A tool that only a product part needs (`part:` in tools.yaml) is not needed in a project
whose PRODUCT_PARTS does not name that part: a project the installer set up has its own code,
not the starter's backend and frontend."""
import textwrap
from pathlib import Path

import pytest

import doctor
import install_tools
from tools import Tool, ToolsListError, load_tools

ROOT = Path(__file__).resolve().parents[2]

GOOD = """
- name: demo
  kind: cli
  version: "1.2"
  version_rule: minimum
  purpose: A demo tool
  added_in_phase: 1
  source: "https://example.org/demo"
  verify: "demo --version"
  licence: MIT
  install:
    linux: "echo linux"
    macos: "echo macos"
"""


def tool(**changes):
    values = dict(
        name="demo", kind="cli", version="1.2", version_rule="minimum", purpose="A demo tool",
        added_in_phase=1, source="https://example.org/demo",
        verify="no-such-command-xyz --version", licence="MIT",
        install={"linux": "install-demo", "macos": "install-demo"},
    )
    values.update(changes)
    return Tool(**values)


def config(root, parts):
    (root / ".factory").mkdir(exist_ok=True)
    (root / ".factory" / "config.env").write_text(f"# settings\nPRODUCT_PARTS={parts}\n")


def write(tmp_path, text):
    path = tmp_path / "tools.yaml"
    path.write_text(textwrap.dedent(text))
    return path


def test_part_is_empty_when_not_given(tmp_path):
    assert load_tools(write(tmp_path, GOOD))[0].part == ""


def test_part_can_be_backend_or_frontend(tmp_path):
    for value in ("backend", "frontend"):
        text = GOOD.replace("  licence: MIT\n", f"  licence: MIT\n  part: {value}\n")
        assert load_tools(write(tmp_path, text))[0].part == value


def test_unknown_part_is_refused(tmp_path):
    text = GOOD.replace("  licence: MIT\n", "  licence: MIT\n  part: mobile\n")
    with pytest.raises(ToolsListError, match="demo: part must be one of: backend, frontend"):
        load_tools(write(tmp_path, text))


def test_the_product_tools_name_their_part():
    parts = {t.name: t.part for t in load_tools(ROOT / "factory" / "tools.yaml")}
    assert parts["backend-packages"] == "backend"
    assert parts["frontend-packages"] == "frontend"
    assert parts["browser"] == "frontend"
    assert parts["git"] == "" and parts["uv"] == ""


def test_a_part_tool_is_skipped_when_product_parts_does_not_name_it(tmp_path):
    config(tmp_path, "")
    result = doctor.check_needed(tool(part="backend"), "linux", tmp_path, ci=False)
    assert result.state == "skipped"
    assert result.action == "not needed: PRODUCT_PARTS names no backend"


def test_a_part_tool_is_checked_when_product_parts_names_it(tmp_path):
    config(tmp_path, "backend frontend")
    assert doctor.check_needed(tool(part="frontend"), "linux", tmp_path, ci=False).state \
        == "missing"


def test_a_part_tool_is_checked_with_no_settings_file(tmp_path):
    assert doctor.check_needed(tool(part="backend"), "linux", tmp_path, ci=False).state \
        == "missing"


def test_a_tool_of_no_part_is_checked_whatever_the_parts(tmp_path):
    config(tmp_path, "")
    assert doctor.check_needed(tool(), "linux", tmp_path, ci=False).state == "missing"


def test_setup_skips_a_part_tool_and_installs_nothing(tmp_path):
    config(tmp_path, "frontend")
    lines: list[str] = []
    code = install_tools.run_setup([tool(part="backend")], "linux", tmp_path, ci=False,
                                   ask=lambda question: "n", out=lines.append)
    assert code == 0
    assert lines[0] == "skipped   demo (not needed: PRODUCT_PARTS names no backend)"
    assert not any("install-demo" in line for line in lines)


def test_a_skipped_part_tool_hints_when_the_parts_folder_exists(tmp_path):
    # Review of #85, M5: a project that cleared PRODUCT_PARTS by mistake is told.
    config(tmp_path, "")
    (tmp_path / "backend").mkdir()
    result = doctor.check_needed(tool(part="backend"), "linux", tmp_path, ci=False)
    assert result.state == "skipped"
    assert result.action == ("not needed: PRODUCT_PARTS names no backend (backend/ exists: "
                             "name it in PRODUCT_PARTS if it is a product part)")


def test_a_settings_file_with_no_product_parts_line_names_no_part(tmp_path):
    (tmp_path / ".factory").mkdir()
    (tmp_path / ".factory" / "config.env").write_text("# settings\nLINT_CMD=x\n")
    assert doctor.product_parts(tmp_path) == set()
