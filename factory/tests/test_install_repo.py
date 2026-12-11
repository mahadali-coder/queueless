"""factory/install: the command, the record, the shared blocks, the seeds (plan 7a, P7-S1)."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

import context_files
import install_record
import install_repo
import marked_blocks
from gate_helpers import MAKE_FROZEN
from install_helpers import OWNER, ROOT, git, install, plain_project, snapshot

RECORD = ".factory/installed.json"
CHECKERS = [f".claude/agents/{name}-checker.md"
            for name in ("architecture", "security", "spec", "test")]
SKILL = ".claude/skills/validate/SKILL.md"


def record_of(target: Path) -> dict:
    return json.loads((target / RECORD).read_text(encoding="utf-8"))


# --- what is placed --------------------------------------------------------------------------

def test_copied_files_equal_the_starter_and_keep_their_mode(tmp_path):
    target = plain_project(tmp_path)
    install(target, tools="claude-code,codex,opencode")
    copied = [path for path, entry in record_of(target)["files"].items()
              if entry["kind"] == "copied"]
    assert "factory/scripts/check.py" in copied and "factory/factory.mk" in copied
    assert ".githooks/pre-commit" in copied and "factory/VERSION" in copied
    for path in copied:
        assert (target / path).read_bytes() == (ROOT / path).read_bytes(), path
        mode = (ROOT / path).stat().st_mode & 0o111
        assert (target / path).stat().st_mode & 0o111 == mode, path
    for never in ("factory/tests/", "factory/evals/", "factory/gateway/", "backend/",
                  "frontend/", "docs/", "install.sh", "bootstrap.sh", "factory/install-templates/"):
        assert not any(path.startswith(never) for path in copied), never


def test_a_group_writable_file_is_not_a_change(tmp_path):
    """git under umask 002 checks files out as 664: only the executable bit counts (#95)."""
    target = plain_project(tmp_path)
    install(target)
    (target / "factory/VERSION").chmod(0o664)
    (target / ".githooks/pre-commit").chmod(0o775)
    code, out, _ = install(target)
    assert code == 0 and out.strip() == "nothing to change"
    assert (target / "factory/VERSION").stat().st_mode & 0o777 == 0o664


def test_a_lost_executable_bit_prints_a_mode_line(tmp_path):
    target = plain_project(tmp_path)
    install(target)
    (target / ".githooks/pre-commit").chmod(0o644)
    code, out, _ = install(target)
    assert code == 0 and "update .githooks/pre-commit: mode" in out.splitlines()
    assert (target / ".githooks/pre-commit").stat().st_mode & 0o111
    assert install(target)[1].strip() == "nothing to change"


def test_a_world_writable_owned_file_is_reset(tmp_path):
    target = plain_project(tmp_path)
    install(target)
    (target / "factory/VERSION").chmod(0o666)
    code, out, _ = install(target)
    assert code == 0 and "update factory/VERSION: mode" in out.splitlines()
    assert (target / "factory/VERSION").stat().st_mode & 0o777 == 0o644


def test_an_extra_executable_bit_prints_a_mode_line(tmp_path):
    target = plain_project(tmp_path)
    install(target)
    (target / "factory/VERSION").chmod(0o755)
    code, out, _ = install(target)
    assert code == 0 and "update factory/VERSION: mode" in out.splitlines()
    assert (target / "factory/VERSION").stat().st_mode & 0o111 == 0


def test_a_mode_only_rewrite_is_a_would_line_in_a_dry_run(tmp_path):
    target = plain_project(tmp_path)
    install(target)
    (target / ".githooks/pre-commit").chmod(0o644)
    code, out, _ = install(target, "--dry-run")
    assert code == 0 and "would update .githooks/pre-commit: mode" in out.splitlines()
    assert not (target / ".githooks/pre-commit").stat().st_mode & 0o111


def test_record_hashes_match_the_written_files(tmp_path):
    target = plain_project(tmp_path)
    install(target)
    for path, entry in record_of(target)["files"].items():
        if path == install_repo.MAP_KEY:      # the map block's own text (plan 7d)
            found = context_files.map_text((target / "AGENTS.md").read_text())
            assert install_record.sha256(found.encode()) == entry["sha256"]
            continue
        data = (target / path).read_bytes()
        if entry["kind"] == "block":
            style = install_repo.STYLE_OF[path]
            data = marked_blocks.block_of(data.decode(), style).encode()
        assert install_record.sha256(data) == entry["sha256"], path


def test_seed_files_are_recorded_as_seed(tmp_path):
    target = plain_project(tmp_path)
    install(target)
    files = record_of(target)["files"]
    assert files[".factory/config.env"]["kind"] == "seed"
    assert files["progress/steps/README.md"]["kind"] == "seed"
    assert "progress/step-index.txt" not in files


def test_record_has_version_tools_owner_and_no_time(tmp_path):
    target = plain_project(tmp_path)
    install(target, tools="codex,claude-code")
    record = record_of(target)
    assert record["version"] == (ROOT / "factory/VERSION").read_text().strip()
    assert record["tools"] == ["claude-code", "codex"]
    assert record["owner"] == OWNER
    assert not re.search(r"\d{4}-\d{2}-\d{2}", (target / RECORD).read_text())


CODEX_SKILL = ".agents/skills/validate/SKILL.md"
CODEX_CONFIG = ".codex/config.toml"


def test_codex_part_has_the_skill_and_no_checker_files(tmp_path):
    # Plan 7b, Task 2, branch F: the skill and the project config, and no checker files.
    target = plain_project(tmp_path)
    code, out, _ = install(target, tools="codex")
    assert code == 0
    assert not (target / ".claude").exists() and not (target / ".codex/agents").exists()
    assert (target / "factory/ai-tools/codex/hook.sh").is_file()
    files = record_of(target)["files"]
    assert files[CODEX_SKILL]["kind"] == "generated"
    assert files[CODEX_CONFIG]["kind"] == "generated"
    assert sorted(path for path in files if path.startswith((".agents/", ".codex/"))
                  and not path.startswith(".agents/skills/factory/")) == [
        CODEX_SKILL, CODEX_CONFIG]
    assert files[".agents/skills/factory/SKILL.md"]["kind"] == "generated"
    assert "factory/install" in (target / CODEX_SKILL).read_text(encoding="utf-8")
    ignore = (target / ".gitignore").read_text().splitlines()
    assert ".codex/hooks.json" in ignore and ".codex/" not in ignore
    owners = (target / "CODEOWNERS").read_text()
    assert "/.agents/ " in owners and "/.codex/ " in owners
    assert "until plan 7b" not in out


CODEX_LACKS = ("- codex has no checkers inside the session: run them with validate.sh ask "
               "<checker>, outside Codex; a new read-only Codex session answers, or --setup "
               "<key> picks a setup of another family, which is stronger")
OPENCODE_STEP = ("- opencode: set OPENCODE_MODEL (frontier) or fill .factory/local.env (local), "
                 "then make ai-tools-local")


def test_next_steps_for_codex_names_the_second_setup():
    for tools in (("codex",), ("claude-code", "codex")):
        lines = install_repo.next_steps(tools, OWNER, [])
        text = "\n".join(lines)
        assert CODEX_LACKS in lines, tools
        assert "./install.sh --setup claude-code" in text, tools
        assert "trust" in text and "Codex TUI" in text, tools
        # Review I2: an untrusted hook entry does not run, so the guard is off until trusted.
        assert "until you trust the hook, the guard does not run" in text, tools
        assert "trust it again" in text, tools
        assert "until plan 7b" not in text, tools
    assert not hasattr(install_repo, "LACKS")


def test_next_steps_for_codex_alone_says_to_add_claude_code():
    """Issue #151: the reviewer driver of the second setup is in its own adapter folder."""
    add = ("- codex: for a reviewer of another family, run factory/install again with --tool "
           "codex,claude-code")
    assert any(line.startswith(add) for line in install_repo.next_steps(("codex",), OWNER, []))
    for tools in (("claude-code", "codex"), ("claude-code",), ("opencode",)):
        lines = install_repo.next_steps(tools, OWNER, [])
        assert not any(line.startswith(add) for line in lines), tools


def test_next_steps_for_opencode_names_both_ways_and_nothing_it_lacks():
    for tools in (("opencode",), ("claude-code", "opencode"), ("claude-code", "codex", "opencode")):
        lines = install_repo.next_steps(tools, OWNER, [])
        assert OPENCODE_STEP in lines, tools
        assert not any(line.startswith("- opencode has") for line in lines), tools
        assert "until plan 7b" not in "\n".join(lines), tools


def test_opencode_only_install_has_the_skill_and_no_committed_checker_agents(tmp_path):
    target = plain_project(tmp_path)
    code, out, _ = install(target, tools="opencode")
    assert code == 0
    assert (target / SKILL).is_file()
    assert not (target / ".claude/agents").exists()       # OpenCode's are made per machine
    assert (target / ".factory/local.env.example").is_file()
    assert OPENCODE_STEP in out.splitlines() and "until plan 7b" not in out


def test_local_agent_file_is_ignored_by_git(tmp_path):
    """In local mode an agent file names a local model, so git must never see it."""
    target = plain_project(tmp_path)
    assert install(target, tools="opencode")[0] == 0
    block = marked_blocks.block_of((target / ".gitignore").read_text(), "hash")
    assert ".opencode/agents/\n" in block
    assert ".opencode/agents/" in (ROOT / ".gitignore").read_text().splitlines()
    agent = ".opencode/agents/spec-checker.md"
    for root in (target, ROOT):
        done = subprocess.run(["git", "-C", str(root), "check-ignore", "-q", "--no-index", agent],
                              check=False)
        assert done.returncode == 0, root


def test_claude_code_and_opencode_share_one_skill_file(tmp_path):
    one, both = plain_project(tmp_path, "one"), plain_project(tmp_path, "both")
    install(one, tools="claude-code")
    install(both, tools="claude-code,opencode")
    assert (one / SKILL).read_bytes() == (both / SKILL).read_bytes()
    assert all((both / path).is_file() for path in CHECKERS)


def test_tools_can_be_combined(tmp_path):
    target = plain_project(tmp_path)
    code, _, _ = install(target, tools="claude-code,codex")
    assert code == 0
    assert (target / "factory/ai-tools/codex/hook.sh").is_file()
    assert (target / "factory/ai-tools/claude-code/hook.sh").is_file()
    ignore = (target / ".gitignore").read_text()
    assert ".codex/hooks.json\n" in ignore and ".claude/settings.local.json\n" in ignore


# --- runs ------------------------------------------------------------------------------------

def test_second_run_changes_nothing(tmp_path):
    target = plain_project(tmp_path)
    assert install(target, tools="claude-code,codex,opencode")[0] == 0
    before = snapshot(target)
    code, out, _ = install(target, tools="claude-code,codex,opencode")
    assert code == 0
    assert out.strip() == "nothing to change"
    assert snapshot(target) == before


def test_dry_run_writes_nothing(tmp_path):
    target = plain_project(tmp_path)
    before = snapshot(target)
    code, out, _ = install(target, "--dry-run")
    assert code == 0
    assert "would create factory/scripts/check.py" in out
    assert "would update AGENTS.md" in out and "would seed .factory/config.env" in out
    assert snapshot(target) == before


def test_never_commits_or_stages(tmp_path):
    target = plain_project(tmp_path)
    head = git(target, "rev-parse", "HEAD")
    install(target, tools="claude-code,codex,opencode")
    assert git(target, "rev-parse", "HEAD") == head
    assert git(target, "diff", "--cached", "--name-only") == ""


def test_the_last_lines_say_what_a_person_does_next(tmp_path):
    target = plain_project(tmp_path)
    _, out, _ = install(target, tools="claude-code,codex")
    for line in ("fill in each command in .factory/config.env",
                 "git config core.hooksPath .githooks", "make setup", "make doctor",
                 "make ai-tools-local", "git status", "commit them yourself"):
        assert line in out, line


# --- refusals --------------------------------------------------------------------------------

def test_unknown_tool_lists_the_known_and_exits_2(tmp_path):
    target = plain_project(tmp_path)
    code, _, err = install(target, tools="vim")
    assert code == 2
    assert "claude-code, codex, opencode" in err and "copilot, cursor" in err
    assert not (target / "factory").exists()


@pytest.mark.parametrize("tool", ["copilot", "cursor"])
def test_roadmap_tool_says_roadmap_and_exits_2(tmp_path, tool):
    target = plain_project(tmp_path)
    code, _, err = install(target, tools=f"claude-code,{tool}")
    assert code == 2 and "Roadmap: not built yet" in err
    assert not (target / "factory").exists()


def test_repo_missing_is_refused(tmp_path):
    code, _, err = install(tmp_path / "nowhere")
    assert code == 2 and "no such folder" in err


def test_repo_subfolder_is_refused(tmp_path):
    target = plain_project(tmp_path)
    (target / "sub").mkdir()
    code, _, err = install(target / "sub")
    assert code == 2 and "inside a repository" in err
    assert not (target / "sub" / "factory").exists() and not (target / "factory").exists()


def test_repo_not_git_is_refused(tmp_path):
    folder = tmp_path / "plain"
    shutil.copytree(install_repo.STARTER / "factory/tests/fixtures/install/plain-project", folder)
    code, _, err = install(folder)
    assert code == 2 and "not a git repository" in err
    assert not (folder / "factory").exists()


def test_repo_is_the_starter_is_refused():
    code, _, err = install(ROOT)
    assert code == 2 and "the starter itself" in err


def test_repo_path_with_space_works(tmp_path):
    target = plain_project(tmp_path, "my project")
    code, _, err = install(target, tools="claude-code,codex")
    assert code == 0, err
    assert (target / "factory/scripts/check.py").is_file()


@pytest.mark.parametrize("bad", ["../x", "/etc/x", "a\\b", "factory/../../x"])
def test_record_with_a_path_outside_the_repo_is_refused(tmp_path, bad):
    target = plain_project(tmp_path)
    install(target)
    record = record_of(target)
    record["files"][bad] = {"kind": "copied", "sha256": "0" * 64}
    (target / RECORD).write_text(json.dumps(record), encoding="utf-8")
    before = snapshot(target)
    code, _, err = install(target)
    assert code == 2 and "inside the repository" in err or "outside the repository" in err
    assert snapshot(target) == before


def test_record_new_files_paths_are_checked_too(tmp_path):
    target = plain_project(tmp_path)
    install(target)
    record = record_of(target)
    record["new_files"]["../x.new"] = "0" * 64
    (target / RECORD).write_text(json.dumps(record), encoding="utf-8")
    assert install(target)[0] == 2


def test_record_may_name_a_block_of_a_file(tmp_path):
    # Plan 7d records its map as AGENTS.md#map: a key with a block name is a valid path.
    install_record.check_key(tmp_path, "AGENTS.md#map")
    with pytest.raises(install_record.RecordError):
        install_record.check_key(tmp_path, "../AGENTS.md#map")


def test_an_unreadable_record_is_refused(tmp_path):
    target = plain_project(tmp_path)
    install(target)
    (target / RECORD).write_text("{not json", encoding="utf-8")
    code, _, err = install(target)
    assert code == 2 and RECORD in err


# --- what is already there -------------------------------------------------------------------

def test_identical_existing_file_is_taken_into_the_record(tmp_path):
    target = plain_project(tmp_path)
    (target / "factory/scripts").mkdir(parents=True)
    shutil.copy2(ROOT / "factory/scripts/check.py", target / "factory/scripts/check.py")
    code, out, _ = install(target)
    assert code == 0
    assert "factory/scripts/check.py" not in out.split("\n\n")[0]
    assert record_of(target)["files"]["factory/scripts/check.py"]["kind"] == "copied"


def test_different_existing_file_is_a_conflict(tmp_path):
    # Task 2 changed this: a different file in the way is a conflict, not a stop. The name is
    # the plan's; the file survives and the rest is written.
    target = plain_project(tmp_path)
    (target / "factory/scripts").mkdir(parents=True)
    (target / "factory/scripts/check.py").write_text("# ours\n")
    code, out, _ = install(target)
    assert code == 1 and "conflict factory/scripts/check.py" in out
    assert (target / "factory/scripts/check.py").read_text() == "# ours\n"
    assert (target / "factory/scripts/guard.py").is_file()


def test_temp_file_never_replaces_a_project_file(tmp_path, monkeypatch):
    target = plain_project(tmp_path)
    planted = target / ".AGENTS.md.factory-0000000000000000.tmp"
    planted.write_text("ours\n")
    monkeypatch.setattr(install_repo.secrets, "token_hex", lambda n: "0" * (2 * n))
    with pytest.raises(FileExistsError):
        install_repo.write_file(target, "AGENTS.md", b"new\n", 0o644)
    assert planted.read_text() == "ours\n"
    assert (target / "AGENTS.md").read_text() == "# Our rules\n\nUse tabs.\n"


def test_a_failed_write_leaves_no_temp_file(tmp_path, monkeypatch):
    target = plain_project(tmp_path)

    def boom(*_):
        raise OSError("disk full")
    monkeypatch.setattr(install_repo.os, "replace", boom)
    with pytest.raises(OSError):
        install_repo.write_file(target, "AGENTS.md", b"new\n", 0o644)
    assert not list(target.glob(".AGENTS.md.factory-*"))


# --- shared files ------------------------------------------------------------------------------

def test_agents_md_keeps_the_projects_text_and_gets_one_block(tmp_path):
    target = plain_project(tmp_path)
    install(target)
    text = (target / "AGENTS.md").read_text()
    # The map (plan 7d) goes after the first line; the project's own lines stay as they were.
    assert text.startswith("# Our rules\n\n<!-- factory map: begin")
    assert "<!-- factory map: end -->\n\nUse tabs.\n\n" in text
    assert text.count(marked_blocks.STYLES["md"][0]) == 1
    assert "make check" in marked_blocks.block_of(text, "md")
    assert "docs/guides" not in text and "make start" not in text


def test_claude_md_points_to_agents_md(tmp_path):
    target = plain_project(tmp_path)
    install(target)
    assert marked_blocks.block_of((target / "CLAUDE.md").read_text(), "md") == "@AGENTS.md\n"
    codex = plain_project(tmp_path, "codex")
    install(codex, tools="codex")
    assert not (codex / "CLAUDE.md").exists()


def test_makefile_gets_the_include_in_a_block(tmp_path):
    target = plain_project(tmp_path)
    install(target)
    text = (target / "Makefile").read_text()
    assert text.startswith("build:\n\t@echo built\n\n")
    assert marked_blocks.block_of(text, "hash") == "include factory/factory.mk\n"


def test_a_project_without_a_makefile_gets_one(tmp_path):
    target = plain_project(tmp_path)
    (target / "Makefile").unlink()
    git(target, "commit", "-qam", "no Makefile\n\nStep: P0-S1")
    install(target)
    assert marked_blocks.block_of((target / "Makefile").read_text(), "hash") == \
        "include factory/factory.mk\n"


def test_gitignore_keeps_the_projects_lines(tmp_path):
    target = plain_project(tmp_path)
    install(target, tools="opencode")
    text = (target / ".gitignore").read_text()
    assert text.startswith("dist/\n")
    block = marked_blocks.block_of(text, "hash")
    for line in (".factory/log/", "factory/.venv/", ".opencode/", "opencode.json",
                 ".factory/local.env"):
        assert f"{line}\n" in block, line


def test_codeowners_only_with_owner(tmp_path):
    target = plain_project(tmp_path)
    code, out, _ = install(target, owner=None)
    assert code == 0 and not (target / "CODEOWNERS").exists()
    assert "--owner" in out
    install(target, owner=OWNER)
    assert OWNER in (target / "CODEOWNERS").read_text()


@pytest.mark.parametrize("tools, more", [("claude-code", ["/.claude/", "/CLAUDE.md"]),
                                         ("opencode", ["/.claude/"]), ("codex", [])])
def test_codeowners_block_covers_every_r1_control_file(tmp_path, tools, more):
    target = plain_project(tmp_path)
    install(target, tools=tools)
    block = marked_blocks.block_of((target / "CODEOWNERS").read_text(), "hash")
    owned = {line.split()[0] for line in block.splitlines() if line and not line.startswith("#")}
    assert all(line.split()[1] == OWNER for line in block.splitlines()
               if line and not line.startswith("#"))
    for path in ("/factory/", "/.github/", "/.githooks/", "/.factory/config.env",
                 "/.factory/installed.json", "/.factory/gitleaks.toml",
                 "/.factory/gitleaks-baseline.json", "/AGENTS.md", "/Makefile", "/GNUmakefile",
                 "/makefile",
                 "/CODEOWNERS", *more):
        assert path in owned, path


def test_broken_markers_refuse_the_whole_run(tmp_path):
    target = plain_project(tmp_path)
    (target / "AGENTS.md").write_text(f"# Ours\n{marked_blocks.STYLES['md'][0]}\nno end\n")
    before = snapshot(target)
    code, _, err = install(target)
    assert code == 2 and "AGENTS.md" in err and "line 2" in err
    assert snapshot(target) == before


# --- seeds -----------------------------------------------------------------------------------

def test_config_env_is_seeded_with_commented_guesses(tmp_path):
    target = plain_project(tmp_path)
    install(target)
    lines = (target / ".factory/config.env").read_text().splitlines()
    guess = "# guess (package.json has a lint script): LINT_CMD=npm run lint"
    assert guess in lines and lines[lines.index(guess) + 1] == "LINT_CMD="
    assert "# guess (package.json has a test script): TEST_CMD=npm run test" in lines
    assert any(line.startswith("# guess (lock files: package-lock.json): DEP_AUDIT_CMD=")
               for line in lines)
    assert "SECRET_SCAN_CMD=gitleaks" in lines


def test_an_existing_config_env_is_never_changed(tmp_path):
    target = plain_project(tmp_path)
    (target / ".factory").mkdir()
    (target / ".factory/config.env").write_text("LINT_CMD=ours\n")
    install(target)
    assert (target / ".factory/config.env").read_text() == "LINT_CMD=ours\n"
    assert ".factory/config.env" not in record_of(target)["files"]
    (target / ".factory/config.env").write_text("LINT_CMD=changed\n")
    install(target)
    assert (target / ".factory/config.env").read_text() == "LINT_CMD=changed\n"


def test_a_seed_a_person_removed_is_not_written_again(tmp_path):
    target = plain_project(tmp_path)
    install(target)
    (target / "progress/steps/README.md").unlink()
    code, out, _ = install(target)
    assert code == 0
    assert "seed progress/steps/README.md: kept out (removed by a person)" in out
    assert not (target / "progress/steps/README.md").exists()


def test_config_template_has_none_of_the_starters_values():
    template = (ROOT / "factory/install-templates/config.env").read_text()
    values = dict(line.split("=", 1) for line in template.splitlines()
                  if "=" in line and not line.startswith("#"))
    assert values["BOARD_OWNER"] == "" and values["BOARD_PROJECT"] == ""
    assert "ISSUE_LINK" in values
    for name in ("PRODUCT_PARTS", "GATE_FILES", "DEP_AUDIT_CMD"):
        assert "backend" not in values[name] and "frontend" not in values[name], name
    assert "backend" not in template and "frontend" not in template
    assert "PROGRESS_FILE" not in values
    assert values["SECRET_SCAN_CMD"] == "gitleaks"
    for name in ("LINT_CMD", "TYPECHECK_CMD", "TEST_CMD", "DEP_AUDIT_CMD"):
        assert values[name] == "", name


# --- the workflow template ---------------------------------------------------------------------

def test_workflow_template_pins_match_the_starter():
    template = (ROOT / "factory/install-templates/factory-check.yml").read_text()
    starter = (ROOT / ".github/workflows/factory-check.yml").read_text()
    uses = [line.strip() for line in template.splitlines() if line.strip().startswith(("uses:",
                                                                                       "- uses:"))]
    assert uses
    for line in uses:
        assert line in starter, line
        assert re.search(r"@[0-9a-f]{40}", line), line


def test_workflow_template_takes_the_gate_from_the_default_branch():
    template = (ROOT / "factory/install-templates/factory-check.yml").read_text()
    assert ("ref: ${{ github.event_name == 'pull_request' && "
            "github.event.repository.default_branch || github.sha }}") in template
    assert "../gate/factory/scripts/check.sh --full" in template
    assert "bootstrap.sh" not in template and "playwright" not in template
    assert "make setup" in template


# --- machine files -------------------------------------------------------------------------------

def run_machine_files(root: Path) -> subprocess.CompletedProcess[str]:
    env = {key: value for key, value in os.environ.items() if key != "VIRTUAL_ENV"}
    return subprocess.run(["make", "-s", "ai-tools-local", MAKE_FROZEN], cwd=root,
                          capture_output=True, text=True, env=env, check=False)


def test_machine_files_for_opencode_without_local_env_says_what_to_do(tmp_path):
    target = plain_project(tmp_path)
    install(target, tools="opencode")
    done = run_machine_files(target)
    assert done.returncode == 2
    assert ("ai-tools-local: set OPENCODE_MODEL in .factory/config.env, or fill "
            ".factory/local.env") in done.stderr.splitlines()
    assert not (target / "opencode.json").exists()


def test_machine_files_for_opencode_on_a_frontier_model_needs_no_local_env(tmp_path):
    target = plain_project(tmp_path)
    install(target, tools="opencode")
    config = target / ".factory" / "config.env"
    config.write_text(config.read_text().replace("OPENCODE_MODEL=",
                                                 "OPENCODE_MODEL=anthropic/some-model"))
    done = run_machine_files(target)
    assert done.returncode == 0, done.stderr
    assert json.loads((target / "opencode.json").read_text())["model"] == "anthropic/some-model"
    assert (target / ".opencode/agents/spec-checker.md").is_file()
    assert not (target / ".factory/local.env").exists()


def starter_shape(tmp_path: Path) -> Path:
    """A copy of the starter's generators and prompts, with no install record (as the starter)."""
    root = tmp_path / "starter"
    skip = shutil.ignore_patterns("__pycache__", ".venv", "tests")
    for folder in ("scripts", "ai-tools", "validators"):
        shutil.copytree(ROOT / "factory" / folder, root / "factory" / folder, ignore=skip)
    (root / ".factory").mkdir()
    return root


def test_no_record_frontier_opencode_needs_no_local_env(tmp_path, capfd):
    """Review I1: in the starter (no record) qwen-code stopped the run without a local.env, so
    opencode-frontier never got its files."""
    root = starter_shape(tmp_path)
    (root / ".factory" / "config.env").write_text("OPENCODE_MODEL=anthropic/some-model\n")
    assert install_repo.machine_files(root, check=False) == 0
    err = capfd.readouterr().err
    assert "machine-files: qwen-code skipped: no .factory/local.env" in err.splitlines()
    assert json.loads((root / "opencode.json").read_text())["model"] == "anthropic/some-model"
    assert sorted(path.name for path in (root / ".opencode/agents").iterdir()) == [
        f"{name}-checker.md" for name in ("architecture", "docs", "security", "spec", "test")]
    assert not (root / ".qwen").exists() and not (root / ".factory/local.env").exists()


def test_no_record_and_no_local_env_and_no_opencode_model_still_stops(tmp_path, capfd):
    root = starter_shape(tmp_path)
    assert install_repo.machine_files(root, check=False) == 2
    assert ("ai-tools-local: set OPENCODE_MODEL in .factory/config.env, or fill "
            ".factory/local.env") in capfd.readouterr().err.splitlines()


def test_machine_files_writes_only_the_tools_of_the_record(tmp_path):
    target = plain_project(tmp_path)
    install(target, tools="codex")
    done = run_machine_files(target)
    assert done.returncode == 0, done.stderr
    assert (target / ".codex/hooks.json").is_file()
    assert not (target / ".qwen").exists() and not (target / "opencode.json").exists()


class _Record:
    def __init__(self, tools: tuple[str, ...]) -> None:
        self.tools = tools


def _scripts_run(monkeypatch, root: Path, tools: tuple[str, ...]) -> list[str]:
    """machine_files with a record of these tools; the generator scripts it would run."""
    ran: list[str] = []
    monkeypatch.setattr(install_record, "load", lambda _root: _Record(tools))
    monkeypatch.setattr(install_repo.subprocess, "run",
                        lambda command, **_: (ran.append(Path(command[1]).name),
                                              subprocess.CompletedProcess(command, 0))[1])
    assert install_repo.machine_files(root, check=False) == 0
    return ran


def test_a_starter_made_project_with_a_record_keeps_qwen_code(tmp_path, monkeypatch):
    """Review of #318: a project made by ./factory-setup has a record (claude-code, codex,
    opencode) and the starter's qwen-code generator; make ai-tools-local must not drop it."""
    root = starter_shape(tmp_path)
    (root / ".factory" / "local.env").write_text("LOCAL_MODEL=x\n")
    ran = _scripts_run(monkeypatch, root, ("claude-code", "codex", "opencode"))
    assert ran == ["cx_generate.py", "oc_generate.py", "qc_generate.py"]


def test_a_tool_outside_the_record_is_skipped_without_a_local_file(tmp_path, monkeypatch, capfd):
    root = starter_shape(tmp_path)
    ran = _scripts_run(monkeypatch, root, ("claude-code", "codex", "opencode"))
    assert ran == ["cx_generate.py", "oc_generate.py"]
    assert "machine-files: qwen-code skipped: no .factory/local.env" in capfd.readouterr().err


def test_an_installer_made_project_runs_only_its_record(tmp_path, monkeypatch):
    target = plain_project(tmp_path)
    install(target, tools="codex")
    (target / ".factory" / "local.env").write_text("LOCAL_MODEL=x\n")
    assert _scripts_run(monkeypatch, target, ("codex",)) == ["cx_generate.py"]


# --- #383: the files of the person's tool alone (make next, for a tool other than Claude Code) --

FULL_LOCAL = ("LOCAL_BASE_URL=http://127.0.0.1:8000/v1\nLOCAL_CODING_MODEL=coder\n"
              "LOCAL_FAST_MODEL=fast\n")


def _with_local(root: Path, monkeypatch, text: str) -> None:
    local = root / ".factory" / "local.env"
    local.write_text(text)
    monkeypatch.setenv("FACTORY_LOCAL_ENV", str(local))


def test_one_tool_frontier_codex_needs_nothing_else(tmp_path, monkeypatch, capfd):
    """Re-review of #383: the whole machine-files stopped on Qwen Code (LOCAL_BASE_URL) for a
    Frontier + Codex person, whose local.env holds only AI_TOOL. The real generator runs."""
    root = starter_shape(tmp_path)
    _with_local(root, monkeypatch, "AI_TOOL=codex\n")
    assert install_repo.main(["machine-files", "--tool", "codex"], starter=root) == 0, \
        capfd.readouterr().err
    hooks = json.loads((root / ".codex/hooks.json").read_text())
    assert hooks["hooks"]["PreToolUse"]
    assert not (root / ".qwen").exists() and not (root / "opencode.json").exists()


def test_one_tool_frontier_codex_without_any_local_env(tmp_path, monkeypatch, capfd):
    monkeypatch.delenv("FACTORY_LOCAL_ENV", raising=False)
    root = starter_shape(tmp_path)
    assert install_repo.main(["machine-files", "--tool=codex"], starter=root) == 0, \
        capfd.readouterr().err
    assert (root / ".codex/hooks.json").is_file()


def test_one_tool_local_qwen_code(tmp_path, monkeypatch, capfd):
    root = starter_shape(tmp_path)
    _with_local(root, monkeypatch, "AI_TOOL=qwen\n" + FULL_LOCAL)
    assert install_repo.main(["machine-files", "--tool", "qwen-code"], starter=root) == 0, \
        capfd.readouterr().err
    settings = json.loads((root / ".qwen/settings.json").read_text())
    assert settings["hooks"] and settings["model"]["name"] == "coder"
    assert not (root / ".codex").exists() and not (root / "opencode.json").exists()


def test_one_tool_frontier_opencode(tmp_path, monkeypatch, capfd):
    monkeypatch.delenv("FACTORY_LOCAL_ENV", raising=False)
    root = starter_shape(tmp_path)
    (root / ".factory" / "config.env").write_text("OPENCODE_MODEL=anthropic/some-model\n")
    assert install_repo.main(["machine-files", "--tool", "opencode"], starter=root) == 0, \
        capfd.readouterr().err
    assert json.loads((root / "opencode.json").read_text())["model"] == "anthropic/some-model"
    assert (root / ".opencode/plugins/factory-guard.js").is_file()
    assert not (root / ".qwen").exists() and not (root / ".codex").exists()


def test_one_tool_local_opencode(tmp_path, monkeypatch, capfd):
    root = starter_shape(tmp_path)
    _with_local(root, monkeypatch, "AI_TOOL=opencode\n" + FULL_LOCAL)
    assert install_repo.main(["machine-files", "--tool", "opencode"], starter=root) == 0, \
        capfd.readouterr().err
    assert (root / "opencode.json").is_file()
    assert (root / ".opencode/plugins/factory-guard.js").is_file()


def test_one_tool_unknown_is_refused(tmp_path, capfd):
    root = starter_shape(tmp_path)
    assert install_repo.main(["machine-files", "--tool", "claude-code"], starter=root) == 2
    assert "--tool takes codex, qwen-code, opencode" in capfd.readouterr().err


def test_the_make_next_command_writes_only_codex_in_a_project_that_records_every_tool(tmp_path):
    """The exact command make next runs, through make, in an installed project whose record
    holds codex and opencode and has no OPENCODE_MODEL: the whole run would stop on OpenCode."""
    target = plain_project(tmp_path)
    install(target, tools="codex,opencode")
    env = {key: value for key, value in os.environ.items()
           if key not in ("VIRTUAL_ENV", "FACTORY_LOCAL_ENV")}
    whole = subprocess.run(["make", "-s", "ai-tools-local", MAKE_FROZEN], cwd=target,
                           capture_output=True, text=True, env=env, check=False)
    assert whole.returncode == 2
    (target / ".codex/hooks.json").unlink(missing_ok=True)
    done = subprocess.run(["make", "-s", "ai-tools-local", "AI_TOOLS_ARGS=--tool=codex",
                           MAKE_FROZEN], cwd=target, capture_output=True, text=True, env=env,
                          check=False)
    assert done.returncode == 0, done.stderr
    assert (target / ".codex/hooks.json").is_file()
    assert not (target / "opencode.json").exists()
