import json
import re
import subprocess
from pathlib import Path

import doctor
from make_helpers import makefile_text
from tools import load_tools

ROOT = Path(__file__).resolve().parents[2]


def test_the_real_list_loads():
    tools = load_tools(ROOT / "factory" / "tools.yaml")
    assert [tool.name for tool in tools][:4] == ["git", "make", "bash", "curl"]


def test_base_tools_everyone_needs_are_the_first_four():
    """And libatomic, a system library (issue #412): no command, so bootstrap.sh does not
    look for it; ./install.sh installs it in its first step."""
    tools = load_tools(ROOT / "factory" / "tools.yaml")
    for_everyone = [t.name for t in tools if t.base and t.needed == "all"]
    assert for_everyone == ["git", "make", "bash", "curl", "libatomic"]
    assert [t.name for t in tools if t.base and t.kind == "library"] == ["libatomic"]


def test_every_source_is_a_link():
    for tool in load_tools(ROOT / "factory" / "tools.yaml"):
        if tool.kind == "ai-model":
            continue
        assert tool.source.startswith("https://"), tool.name


def test_uv_version_matches_the_makefile():
    tools = {tool.name: tool for tool in load_tools(ROOT / "factory" / "tools.yaml")}
    makefile = makefile_text()
    pinned = re.search(r"^UV_VERSION := (\S+)$", makefile, re.MULTILINE).group(1)
    assert tools["uv"].version == pinned
    assert tools["uv"].version_rule == "exact"


def test_bootstrap_checks_exactly_the_base_tools_everyone_needs():
    tools = load_tools(ROOT / "factory" / "tools.yaml")
    base = " ".join(t.name for t in tools if t.base and t.needed == "all" and t.kind == "cli")
    assert f"for tool in {base}; do" in (ROOT / "bootstrap.sh").read_text()


def test_setup_and_doctor_still_run_when_the_lock_file_is_out_of_date():
    """`uv run --locked` refuses to start with a stale lock, so doctor could never report it."""
    makefile = makefile_text()
    for target in ("setup", "doctor"):
        recipe = re.search(rf"^{target}:\n((?:\t.*\n)+)", makefile, re.MULTILINE).group(1)
        assert "$(FACTORY_RUN_ANY_LOCK)" in recipe, target
        assert "$(FACTORY_RUN)" not in recipe, target
    assert re.search(r"^FACTORY_RUN_ANY_LOCK := uv run --frozen --project factory$", makefile,
                     re.MULTILINE)
    tools = {tool.name: tool for tool in load_tools(ROOT / "factory" / "tools.yaml")}
    assert "--locked" not in tools["python"].verify


def test_ai_tool_and_gh_are_for_developers_and_installed_by_a_person():
    tools = {t.name: t for t in load_tools(ROOT / "factory" / "tools.yaml")}
    for name in ("gh", "claude-code"):
        assert tools[name].needed == "dev", name
        assert tools[name].base is True, name
    assert tools["claude-code"].kind == "ai-tool"


def test_claude_code_settings_file_matches_the_tool_list():
    tools = {t.name: t for t in load_tools(ROOT / "factory" / "tools.yaml")}
    settings = json.loads((ROOT / "factory" / "ai-tools" / "claude-code.json").read_text())
    assert settings["tool"] == "claude-code"
    assert settings["tested_version"] == tools["claude-code"].version
    assert [plugin["name"] for plugin in settings["plugins"]] == ["superpowers", "context7"]
    assert settings["mcp_servers"] == []


def test_the_eval_framework_is_optional():
    tools = {t.name: t for t in load_tools(ROOT / "factory" / "tools.yaml")}
    assert tools["eval-framework"].needed == "optional"


def test_eval_framework_check_never_runs_a_file_from_the_repository(tmp_path, monkeypatch):
    # With the command absent, the check must not fall back to ./python in the repository.
    planted = tmp_path / "python"
    planted.write_text("#!/bin/sh\necho 9.9.9\n")
    planted.chmod(0o755)
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    tools = {t.name: t for t in load_tools(ROOT / "factory" / "tools.yaml")}

    result = doctor.check_tool(tools["eval-framework"], "linux", tmp_path)

    assert result.state == "missing"


def test_eval_framework_reached_through_a_link_is_found(tmp_path, monkeypatch):
    # Issue #43: the tool lives in its own virtual environment and its command is linked
    # into ~/.local/bin. The Python to ask is the one next to the real file, not the link.
    venv = tmp_path / "venv" / "bin"
    venv.mkdir(parents=True)
    (venv / "evalframework-offline").write_text("#!/bin/sh\nexit 0\n")
    (venv / "python").write_text("#!/bin/sh\necho 0.4.2\n")
    for name in ("evalframework-offline", "python"):
        (venv / name).chmod(0o755)
    links = tmp_path / "local-bin"
    links.mkdir()
    (links / "evalframework-offline").symlink_to(venv / "evalframework-offline")
    monkeypatch.setenv("PATH", f"{links}:/usr/bin:/bin")
    tools = {t.name: t for t in load_tools(ROOT / "factory" / "tools.yaml")}

    result = doctor.check_tool(tools["eval-framework"], "linux", tmp_path)

    assert (result.state, result.found) == ("ok", "0.4.2")


def test_the_scanners_are_downloaded_with_a_checksum():
    tools = {t.name: t for t in load_tools(ROOT / "factory" / "tools.yaml")}
    for name in ("gitleaks", "osv-scanner"):
        assert tools[name].needed == "all", name
        assert set(tools[name].checksum) == {"linux", "macos"}, name
        for command in tools[name].install.values():
            assert "fetch_tool.py" in command, name
            assert "| sh" not in command, name


def test_lint_and_type_check_are_in_the_locked_group():
    lock = (ROOT / "factory" / "uv.lock").read_text()
    assert 'name = "ruff"' in lock
    assert 'name = "pyright"' in lock


def test_the_backend_packages_are_a_locked_group():
    tools = {t.name: t for t in load_tools(ROOT / "factory" / "tools.yaml")}
    backend = tools["backend-packages"]
    assert backend.kind == "library-group"
    assert backend.lock_file == "backend/uv.lock"
    assert backend.verify == "uv lock --project backend --check"
    assert (ROOT / backend.lock_file).is_file()
    assert 'name = "fastapi"' in (ROOT / backend.lock_file).read_text()


def test_global_npm_installs_go_to_the_folder_the_shell_looks_in():
    """pnpm's Node puts a plain `npm install -g` in a folder that is on no path."""
    tools = load_tools(ROOT / "factory" / "tools.yaml")
    found = [(t.name, c) for t in tools for c in t.install.values() if "npm install" in c]
    assert len(found) == 6          # Claude Code: Anthropic's installer since #408
    for name, command in found:
        assert command.startswith('npm install -g --prefix "$HOME/.local" '), name
        # The shell must expand the quotes: the prefix is a real folder, not a literal "$HOME".
        done = subprocess.run(["sh", "-c", f"npm() {{ echo \"$@\"; }}; HOME=/h; {command}"],
                              capture_output=True, text=True)
        assert done.stdout.startswith("install -g --prefix /h/.local "), name


def test_the_system_tools_have_commands_for_linux_and_the_ai_tools_have_none():
    tools = load_tools(ROOT / "factory" / "tools.yaml")
    with_sudo = [t.name for t in tools if t.sudo_install]
    assert with_sudo == ["git", "make", "bash", "curl", "libatomic", "gh"]
    for tool in tools:
        if tool.sudo_install:
            assert set(tool.sudo_install) == {"linux"}, tool.name
            assert tool.kind != "ai-tool" and tool.base, tool.name
            assert tool.sudo_install["linux"][-1].startswith("apt-get install -y "), tool.name


def test_gh_comes_from_its_own_package_source_on_linux():
    tools = {t.name: t for t in load_tools(ROOT / "factory" / "tools.yaml")}
    commands = tools["gh"].sudo_install["linux"]
    assert any("cli.github.com/packages" in command and "keyring" in command
               for command in commands)
    assert commands[-2:] == ("apt-get update", "apt-get install -y gh")
    assert not any("| sh" in command or "| bash" in command for command in commands)


def test_the_tools_that_can_be_removed_again_are_the_ones_in_the_home_folder():
    tools = load_tools(ROOT / "factory" / "tools.yaml")
    assert [t.name for t in tools if t.uninstall] == [
        "pnpm", "claude-code", "qwen-code", "opencode", "codex", "gitleaks", "osv-scanner"]
    for tool in tools:
        for command in tool.uninstall.values():
            assert '"$HOME/.local' in command and "sudo" not in command, tool.name


def test_the_frontend_packages_are_a_locked_group():
    tools = {t.name: t for t in load_tools(ROOT / "factory" / "tools.yaml")}
    frontend = tools["frontend-packages"]
    assert frontend.kind == "library-group"
    assert frontend.lock_file == "frontend/pnpm-lock.yaml"
    assert frontend.verify == "pnpm --dir frontend install --frozen-lockfile"
    assert (ROOT / frontend.lock_file).is_file()
    assert '"next"' in (ROOT / "frontend" / "package.json").read_text()


def test_the_frontend_packages_come_after_pnpm_and_node():
    names = [t.name for t in load_tools(ROOT / "factory" / "tools.yaml")]
    assert names.index("frontend-packages") > names.index("pnpm")
    assert names.index("frontend-packages") > names.index("node")


def test_the_browser_comes_after_the_frontend_packages_and_asks_for_system_packages():
    tools = load_tools(ROOT / "factory" / "tools.yaml")
    names = [t.name for t in tools]
    browser = tools[names.index("browser")]
    assert names.index("browser") > names.index("frontend-packages")
    assert browser.needed == "all" and not browser.base
    for command in (*browser.install.values(), *browser.system_packages.values(),
                    browser.verify):
        assert "sudo" not in command                     # the installer adds it
        assert "pnpm --dir frontend exec" in command     # the locked Playwright
    assert set(browser.system_packages) == {"linux"}     # macOS needs none
    assert "install-deps chromium" in browser.system_packages["linux"]
    assert "launch" in browser.verify                    # it proves that Chromium starts


def test_the_two_local_models_are_listed_by_role_and_base_only():
    models = {t.role: t for t in load_tools(ROOT / "factory" / "tools.yaml")
              if t.kind == "ai-model"}
    assert {role: m.base_model for role, m in models.items()} == {
        "coding": "Qwen 3.8 Flash", "fast": "Gemma 4 26B A4B"}
    assert all(m.licence and m.checked and not m.install for m in models.values())


def test_the_coding_licence_does_not_name_the_private_fine_tune_licence():
    models = {t.role: t for t in load_tools(ROOT / "factory" / "tools.yaml")
              if t.kind == "ai-model"}
    licence = models["coding"].licence
    assert "Qwen Community License 1.0" in licence
    assert "fine-tune's own licence" in licence and "read it" in licence
    assert "Swift" not in licence


FAKE_DOCKER = """#!/bin/sh
# Like `docker image inspect`: with --format it prints the format; without, JSON with a time.
while [ $# -gt 0 ]; do
  if [ "$1" = "--format" ]; then echo "$2"; exit 0; fi
  shift
done
echo '[{"Created": "2026-10-23T10:11:33.967060949Z"}]'
"""


def test_every_image_check_prints_its_own_version_only():
    # Issue #338: caddy's check printed docker's JSON, and doctor took a number from a time.
    for tool in load_tools(ROOT / "factory" / "tools.yaml"):
        if tool.verify.startswith("docker image inspect"):
            flag, shown = tool.verify.split()[3:5]
            assert flag == "--format", tool.name
            found = doctor.parse_version(shown)
            assert found and doctor.version_ok(found, tool.version, tool.version_rule), tool.name


def test_doctor_shows_a_pulled_image_with_its_version(tmp_path, monkeypatch):
    docker = tmp_path / "docker"
    docker.write_text(FAKE_DOCKER)
    docker.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    for tool in load_tools(ROOT / "factory" / "tools.yaml"):
        if tool.verify.startswith("docker image inspect"):
            result = doctor.check_tool(tool, "linux", ROOT)
            assert (result.found, result.state) == (tool.verify.split()[4], "ok"), tool.name


# The owner's exception to the seven-day rule (#432): these three AI tools install their newest
# release. Every other install line keeps its pin.
LATEST = {"codex": "@openai/codex@latest", "opencode": "opencode-ai@latest",
          "claude-code": "install latest;"}


def test_the_three_ai_tools_install_their_newest_release_and_keep_their_minimum():
    tools = {tool.name: tool for tool in load_tools(ROOT / "factory" / "tools.yaml")}
    for name, part in LATEST.items():
        tool = tools[name]
        assert tool.version_rule == "minimum" and tool.version, name
        for line in tool.install.values():
            assert part in line and f"@{tool.version}" not in line, name
    assert (tools["codex"].version, tools["opencode"].version,
            tools["claude-code"].version) == ("0.163.0", "1.18.35", "2.1.309")


def test_no_other_install_line_takes_an_unpinned_latest():
    for tool in load_tools(ROOT / "factory" / "tools.yaml"):
        if tool.name in LATEST:
            continue
        for line in [*tool.install.values(), *tool.sudo_install.get("linux", [])]:
            assert "@latest" not in line and "install latest" not in line, tool.name
