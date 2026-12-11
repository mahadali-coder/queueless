import textwrap

import pytest

from tools import ToolsListError, is_ci, load_tools, parse_version, version_ok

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


def write(tmp_path, text):
    path = tmp_path / "tools.yaml"
    path.write_text(textwrap.dedent(text))
    return path


def test_loads_a_good_list(tmp_path):
    tools = load_tools(write(tmp_path, GOOD))
    assert len(tools) == 1
    assert tools[0].name == "demo"
    assert tools[0].version == "1.2"
    assert tools[0].base is False
    assert tools[0].install["macos"] == "echo macos"


def test_missing_file(tmp_path):
    with pytest.raises(ToolsListError, match="not found"):
        load_tools(tmp_path / "nothing.yaml")


def test_empty_file(tmp_path):
    with pytest.raises(ToolsListError, match="non-empty list"):
        load_tools(write(tmp_path, ""))


def test_version_without_quotes_is_refused(tmp_path):
    with pytest.raises(ToolsListError, match="demo: version must be in quotes"):
        load_tools(write(tmp_path, GOOD.replace('"1.2"', "1.2")))


def test_missing_field_is_named(tmp_path):
    with pytest.raises(ToolsListError, match="demo: missing field.*licence"):
        load_tools(write(tmp_path, GOOD.replace("  licence: MIT\n", "")))


def test_unknown_kind(tmp_path):
    with pytest.raises(ToolsListError, match="demo: kind must be one of"):
        load_tools(write(tmp_path, GOOD.replace("kind: cli", "kind: gadget")))


def test_unknown_version_rule(tmp_path):
    with pytest.raises(ToolsListError, match="demo: version_rule must be one of"):
        load_tools(write(tmp_path, GOOD.replace("version_rule: minimum", "version_rule: latest")))


def test_duplicate_name(tmp_path):
    with pytest.raises(ToolsListError, match="demo: listed twice"):
        load_tools(write(tmp_path, GOOD + GOOD))


def test_install_command_needed_for_both_systems(tmp_path):
    with pytest.raises(ToolsListError, match="demo: no install command for: macos"):
        load_tools(write(tmp_path, GOOD.replace('    macos: "echo macos"\n', "")))


def test_library_group_needs_a_lock_file(tmp_path):
    with pytest.raises(ToolsListError, match="demo: a library-group needs lock_file"):
        load_tools(write(tmp_path, GOOD.replace("kind: cli", "kind: library-group")))


@pytest.mark.parametrize("text,expected", [
    ("git version 2.53.0", (2, 53, 0)),
    ("git version 2.39.5 (Apple Git-154)", (2, 39, 5)),
    ("GNU bash, version 5.3.9(1)-release (x86_64-pc-linux-gnu)", (5, 3, 9)),
    ("v26.8.1", (26, 8, 1)),
    ("uv 0.12.7 (x86_64-unknown-linux-gnu)", (0, 12, 7)),
    ("Python 3.13.1", (3, 13, 1)),
    ("command not found", None),
    ("", None),
])
def test_parse_version(text, expected):
    assert parse_version(text) == expected


@pytest.mark.parametrize("found,wanted,rule,expected", [
    ((0, 12, 7), "0.12.7", "exact", True),
    ((0, 12, 8), "0.12.7", "exact", False),
    ((3, 13, 1), "3.13", "exact", True),
    ((3, 14, 0), "3.13", "exact", False),
    ((22, 0, 0), "22", "minimum", True),
    ((26, 8, 1), "22", "minimum", True),
    ((20, 11, 0), "22", "minimum", False),
    ((2, 30), "2.30.1", "minimum", False),
    ((3, 81), "3.81", "minimum", True),
])
def test_version_ok(found, wanted, rule, expected):
    assert version_ok(found, wanted, rule) is expected


def test_needed_is_all_when_not_given(tmp_path):
    assert load_tools(write(tmp_path, GOOD))[0].needed == "all"


def test_needed_can_be_dev_or_optional(tmp_path):
    for value in ("dev", "optional"):
        text = GOOD.replace("  licence: MIT\n", f"  licence: MIT\n  needed: {value}\n")
        assert load_tools(write(tmp_path, text))[0].needed == value


def test_unknown_needed_value_is_refused(tmp_path):
    text = GOOD.replace("  licence: MIT\n", "  licence: MIT\n  needed: developer\n")
    with pytest.raises(ToolsListError, match="demo: needed must be one of: all, dev, optional"):
        load_tools(write(tmp_path, text))


def test_is_ci_is_false_for_other_values():
    for value in ("false", "0", "", "no"):
        assert is_ci({"CI": value}) is False, value
    assert is_ci({}) is False


CHECKSUMS = "\n  checksum:\n    linux: \"" + "a" * 64 + "\"\n    macos: \"" + "b" * 64 + "\"\n"


def test_a_checksum_is_given_for_each_system(tmp_path):
    path = tmp_path / "tools.yaml"
    path.write_text(textwrap.dedent(GOOD).rstrip() + CHECKSUMS)
    tool = load_tools(path)[0]
    assert tool.checksum == {"linux": "a" * 64, "macos": "b" * 64}


def test_a_tool_without_a_checksum_has_an_empty_one(tmp_path):
    path = tmp_path / "tools.yaml"
    path.write_text(textwrap.dedent(GOOD))
    assert load_tools(path)[0].checksum == {}


def test_a_checksum_that_is_not_sha256_is_refused(tmp_path):
    path = tmp_path / "tools.yaml"
    path.write_text(textwrap.dedent(GOOD).rstrip() + CHECKSUMS.replace("a" * 64, "abc"))
    with pytest.raises(ToolsListError, match="checksum"):
        load_tools(path)


BASE = GOOD.replace("  licence: MIT\n", "  licence: MIT\n  base: true\n")
SUDO = '  sudo_install:\n    linux:\n      - "apt-get update"\n      - "apt-get install -y demo"\n'
UNINSTALL = '  uninstall:\n    linux: "rm -f demo"\n    macos: "rm -f demo"\n'


def test_a_tool_without_the_two_new_fields_has_them_empty(tmp_path):
    tool = load_tools(write(tmp_path, GOOD))[0]
    assert tool.sudo_install == {} and tool.uninstall == {}


def test_sudo_install_is_a_list_of_commands_per_system(tmp_path):
    tool = load_tools(write(tmp_path, BASE + SUDO))[0]
    assert tool.sudo_install == {"linux": ("apt-get update", "apt-get install -y demo")}


def test_sudo_install_is_only_for_a_base_tool(tmp_path):
    with pytest.raises(ToolsListError, match="demo: sudo_install is only for a tool with base"):
        load_tools(write(tmp_path, GOOD + SUDO))


@pytest.mark.parametrize("bad", [
    '  sudo_install: "apt-get install -y demo"\n',
    "  sudo_install: {}\n",
    '  sudo_install:\n    windows:\n      - "x"\n',
    '  sudo_install:\n    linux: "apt-get install -y demo"\n',
    "  sudo_install:\n    linux: []\n",
    '  sudo_install:\n    linux:\n      - ""\n',
    "  sudo_install:\n    linux:\n      - 7\n",
])
def test_a_sudo_install_of_another_shape_is_refused(tmp_path, bad):
    with pytest.raises(ToolsListError, match="demo: sudo_install"):
        load_tools(write(tmp_path, BASE + bad))


def test_a_sudo_install_command_is_written_without_sudo(tmp_path):
    text = BASE + '  sudo_install:\n    linux:\n      - "sudo apt-get install -y demo"\n'
    with pytest.raises(ToolsListError, match="written without sudo"):
        load_tools(write(tmp_path, text))


def test_uninstall_is_one_command_per_system(tmp_path):
    tool = load_tools(write(tmp_path, GOOD + UNINSTALL))[0]
    assert tool.uninstall == {"linux": "rm -f demo", "macos": "rm -f demo"}


@pytest.mark.parametrize("bad", [
    '  uninstall: "rm -f demo"\n',
    '  uninstall:\n    linux: "rm -f demo"\n',
    '  uninstall:\n    linux: "rm -f demo"\n    macos: ""\n',
    '  uninstall:\n    linux: "rm -f demo"\n    macos:\n      - "rm -f demo"\n',
])
def test_an_uninstall_of_another_shape_is_refused(tmp_path, bad):
    with pytest.raises(ToolsListError, match="demo: uninstall needs one command for each of"):
        load_tools(write(tmp_path, GOOD + bad))


def test_system_packages_is_one_command_per_system(tmp_path):
    text = GOOD + '  system_packages:\n    linux: "demo install-deps"\n'
    (tool,) = load_tools(write(tmp_path, text))
    assert tool.system_packages == {"linux": "demo install-deps"}
    assert load_tools(write(tmp_path, GOOD))[0].system_packages == {}


@pytest.mark.parametrize("bad", [
    '  system_packages: "demo install-deps"\n',
    "  system_packages: {}\n",
    '  system_packages:\n    windows: "x"\n',
    '  system_packages:\n    linux: "sudo demo install-deps"\n',
])
def test_a_mistake_in_system_packages_is_named(tmp_path, bad):
    with pytest.raises(ToolsListError, match="demo: system_packages"):
        load_tools(write(tmp_path, GOOD + bad))


MODEL = """
- name: coding-model
  kind: ai-model
  role: coding
  base: Qwen 3.8 Flash
  licence: Apache-2.0
  checked: "2026-10-15"
"""


def test_an_ai_model_has_nothing_to_install(tmp_path):
    (tool,) = load_tools(write(tmp_path, MODEL))
    assert (tool.kind, tool.role, tool.base_model, tool.licence) == (
        "ai-model", "coding", "Qwen 3.8 Flash", "Apache-2.0")
    assert tool.checked == "2026-10-15"
    assert tool.install == {} and tool.verify == ""


@pytest.mark.parametrize("field", ["role", "base", "licence", "checked"])
def test_an_ai_model_needs_role_base_licence_and_date(tmp_path, field):
    lines = [line for line in MODEL.splitlines() if not line.strip().startswith(f"{field}:")]
    with pytest.raises(ToolsListError, match=f"coding-model: missing field.*{field}"):
        load_tools(write(tmp_path, "\n".join(lines)))


@pytest.mark.parametrize("extra", ['verify: "x --version"', "install:\n    linux: a\n    macos: b"])
def test_an_ai_model_has_no_install_or_verify_command(tmp_path, extra):
    with pytest.raises(ToolsListError, match="coding-model: an ai-model has nothing to install"):
        load_tools(write(tmp_path, MODEL + "  " + extra.replace("\n", "\n  ") + "\n"))


BAD = ["http" + "://x", "box" + ":" + "8000", ".".join(["1", "2", "3", "4"]), "org/name"]


@pytest.mark.parametrize("field", ["role", "base", "licence"])
@pytest.mark.parametrize("bad", BAD + ["x" * 161])
def test_an_ai_model_text_field_that_is_not_plain_words_is_refused(tmp_path, field, bad):
    value = {"role": "coding", "base": "Qwen 3.8 Flash", "licence": "Apache-2.0"}[field]
    text = MODEL.replace(f"{field}: {value}", f"{field}: {bad}")
    with pytest.raises(ToolsListError, match=f"coding-model: {field} "):
        load_tools(write(tmp_path, text))


@pytest.mark.parametrize("field", ["role", "base"])
def test_a_role_or_base_that_is_a_host_name_is_refused(tmp_path, field):
    value = {"role": "coding", "base": "Qwen 3.8 Flash"}[field]
    with pytest.raises(ToolsListError, match=f"coding-model: {field} "):
        load_tools(write(tmp_path, MODEL.replace(f"{field}: {value}", f"{field}: box.local")))


def test_a_role_or_base_longer_than_its_cap_is_refused(tmp_path):
    with pytest.raises(ToolsListError, match="role "):
        load_tools(write(tmp_path, MODEL.replace("role: coding", "role: " + "c" * 21)))
    with pytest.raises(ToolsListError, match="base "):
        load_tools(write(tmp_path, MODEL.replace("base: Qwen 3.8 Flash", "base: " + "q" * 41)))


@pytest.mark.parametrize("bad", BAD + ["2026-13-01", "2026-1-5", "yesterday"])
def test_checked_must_be_a_date(tmp_path, bad):
    with pytest.raises(ToolsListError, match="coding-model: checked "):
        load_tools(write(tmp_path, MODEL.replace("2026-10-15", bad)))
