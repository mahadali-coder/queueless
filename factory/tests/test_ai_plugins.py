"""#453: set-up installs superpowers for each AI tool found (context7 too for Claude Code), best
effort; `make doctor` shows one optional row per tool. Fake `claude`, `codex`, `opencode` and
`qwen` on PATH stand in for the real ones: no test installs anything or uses the network."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest
from setup import machine as setup_machine
from setup.stages import Context, run_stages

import ai_plugins
import doctor
import install_machine
from installer_helpers import Run, have, make_project
from setup_fakes import ScriptedAsk

# Each fake keeps what is installed in $FAKE_STATE/<program>, one name per line. FAKE_FAIL
# names a program whose install fails; FAKE_SLOW one that never answers.
FAKE = r'''#!/bin/sh
me=$(basename "$0"); state="$FAKE_STATE/$me"; touch "$state"
echo "$me $*" >> "$FAKE_STATE/calls"
if [ "$FAKE_SLOW" = "$me" ]; then
  if [ -n "$FAKE_CHILD" ]; then sleep 60 & fi
  sleep 30
fi
case "$me $1 $2" in
  "claude plugin list")
    printf '['; sep=''
    while read -r name; do printf '%s{"id": "%s", "scope": "user"}' "$sep" "$name"; sep=', '
    done < "$state"; echo ']' ;;
  "claude plugin install"|"codex plugin add")
    [ "$FAKE_FAIL" = "$me" ] && { echo "no network" >&2; exit 3; }
    echo "$3" >> "$state" ;;
  "codex plugin list")
    printf '{"installed": ['; sep=''
    while read -r name; do printf '%s{"name": "%s"}' "$sep" "$name"; sep=', '
    done < "$state"; echo '], "available": []}' ;;
  "qwen extensions list")
    [ -n "$FAKE_BYTES" ] && printf '\377\376 not utf-8\n'
    if [ -s "$state" ]; then cat "$state"; else echo "No extensions installed."; fi ;;
  "qwen extensions install")
    [ "$FAKE_FAIL" = "$me" ] && exit 1
    echo "superpowers (from $3)" >> "$state" ;;
  "opencode --version "*) echo "opencode v${FAKE_OPENCODE:-2.1.4}" ;;
  *) echo "unexpected: $me $*" >&2; exit 64 ;;
esac
'''
ENTRY = ai_plugins.OPENCODE_ENTRY
NOTICE = ("Installing the superpowers plugin (github.com/obra/superpowers) for each AI tool "
          "found; for Qwen Code this answers its third-party extension prompt.")


@pytest.fixture
def box(tmp_path):
    """A home folder, a state folder and a bin folder with the four fakes."""
    folder = tmp_path / "bin"
    folder.mkdir()
    for program in ("claude", "codex", "opencode", "qwen"):
        (folder / program).write_text(FAKE, encoding="utf-8")
        (folder / program).chmod(0o755)
    (tmp_path / "state").mkdir()
    (tmp_path / "home").mkdir()
    return tmp_path


def env(box: Path, *, only: tuple[str, ...] | None = None, **more: str) -> dict[str, str]:
    path = box / "bin"
    if only is not None:        # a bin folder with these fakes only
        path = box / ("bin-" + "-".join(only))
        path.mkdir(exist_ok=True)
        for program in only:
            target = path / program
            if not target.exists():
                target.write_text(FAKE, encoding="utf-8")
                target.chmod(0o755)
    return {"PATH": f"{path}:/usr/bin:/bin", "HOME": str(box / "home"),
            "FAKE_STATE": str(box / "state"), **more}


def install(environ: dict[str, str], timeout: int = ai_plugins.TIMEOUT
            ) -> tuple[list[str], list[str]]:
    said: list[str] = []
    left = ai_plugins.install_missing(ai_plugins.lists(environ, most=timeout),
                                      ai_plugins.finder(environ), environ, said.append)
    return said, left


def calls(box: Path) -> list[str]:
    path = box / "state" / "calls"
    return path.read_text().splitlines() if path.exists() else []


def config(box: Path) -> Path:
    return box / "home" / ".config" / "opencode" / "opencode.json"


def test_installs_every_missing_plugin_of_every_tool_found(box):
    said, left = install(env(box))
    assert left == []
    assert said == [NOTICE, "installed superpowers for Claude Code",
                    "installed context7 for Claude Code", "installed superpowers for Codex",
                    f'added     superpowers for OpenCode ({config(box)}, "plugins")',
                    "installed superpowers for Qwen Code"]
    installs = [line for line in calls(box) if " install " in line or " add " in line]
    assert installs == ["claude plugin install superpowers@claude-plugins-official",
                        "claude plugin install context7@claude-plugins-official",
                        "codex plugin add superpowers@openai-curated",
                        "qwen extensions install obra/superpowers:superpowers --consent"]
    assert json.loads(config(box).read_text()) == {"plugins": [ENTRY]}


def test_a_second_run_installs_nothing_and_says_ok(box):
    install(env(box))
    before = len(calls(box))
    said, left = install(env(box))
    assert left == [] and all(line.startswith("ok        ") for line in said) and len(said) == 5
    assert not [line for line in calls(box)[before:] if " install " in line or " add " in line]


def test_a_plugin_from_another_marketplace_counts(box):
    (box / "state" / "claude").write_text("context7@anthropic-plugin-directory\n")
    said, _ = install(env(box, only=("claude",)))
    assert said == [NOTICE, "installed superpowers for Claude Code",
                    "ok        context7 for Claude Code"]


def test_a_tool_not_on_path_is_skipped_without_a_word(box):
    said, left = install(env(box, only=("qwen",)))
    assert said == [NOTICE, "installed superpowers for Qwen Code"] and left == []
    assert not any(line.startswith(("claude", "codex", "opencode")) for line in calls(box))


def test_a_failed_install_is_one_line_with_the_command_and_the_rest_goes_on(box):
    said, left = install(env(box, FAKE_FAIL="codex"))
    line = ("superpowers for Codex: not installed (exit code 3). Run it yourself: "
            "codex plugin add superpowers@openai-curated")
    assert left == [line] and line in said
    assert "installed superpowers for Qwen Code" in said
    assert "no network" not in "\n".join(said)      # the tool's own output is not shown


def test_qwen_fallback_is_the_command_without_consent(box):
    _, left = install(env(box, only=("qwen",), FAKE_FAIL="qwen"))
    assert left == ["superpowers for Qwen Code: not installed (exit code 1). Run it yourself: "
                    "qwen extensions install obra/superpowers:superpowers"]


def test_a_tool_that_does_not_answer_is_left_after_the_timeout(box):
    _, left = install(env(box, only=("codex",), FAKE_SLOW="codex"), timeout=1)
    assert left == ["superpowers for Codex: not installed (no answer in 120 s). Run it "
                    "yourself: codex plugin add superpowers@openai-curated"]


def test_a_child_that_keeps_the_output_open_is_killed_with_its_tool(box):
    """The fake leaves a child behind that holds the output open: the whole group goes."""
    started = time.monotonic()
    _, left = install(env(box, only=("codex",), FAKE_SLOW="codex", FAKE_CHILD="1"), timeout=1)
    assert time.monotonic() - started < 15
    assert left[0].startswith("superpowers for Codex: not installed (no answer")


def test_output_that_is_not_utf_8_does_not_stop_set_up(box):
    said, left = install(env(box, only=("qwen",), FAKE_BYTES="1"))
    assert left == [] and said[-1] == "installed superpowers for Qwen Code"


def test_each_tool_is_listed_once_before_and_once_after_its_install(box):
    (box / "state" / "claude").write_text("superpowers@claude-plugins-official\n"
                                          "context7@claude-plugins-official\n")
    install(env(box, only=("claude",)))
    assert calls(box) == ["claude plugin list --json"]
    install(env(box, only=("qwen",)))
    assert [line for line in calls(box) if line.startswith("qwen")] == [
        "qwen extensions list", "qwen extensions install obra/superpowers:superpowers --consent",
        "qwen extensions list"]


def test_the_list_calls_get_30_seconds_and_the_installs_120():
    seen: list[tuple[str, int]] = []
    state = {"installed": False}

    def run(argv, timeout):
        seen.append((argv[1], timeout))
        if argv[1] == "extensions" and argv[2] == "install":
            state["installed"] = True
        return 0, "superpowers" if state["installed"] else ""
    ai_plugins.install_missing(ai_plugins.Lists(run), lambda p: p == "qwen", {}, print)
    assert [timeout for _, timeout in seen] == [30, 120, 30]


def test_an_unexpected_error_is_the_fallback_line_and_the_rest_goes_on(box, monkeypatch):
    real = ai_plugins.install_one

    def broken(plugin, run, environ):
        if plugin.program == "codex":
            raise RuntimeError("boom")
        return real(plugin, run, environ)
    monkeypatch.setattr(ai_plugins, "install_one", broken)
    said, left = install(env(box, only=("codex", "qwen")))
    assert left == ["superpowers for Codex: not installed (an unexpected RuntimeError). Run it "
                    "yourself: codex plugin add superpowers@openai-curated"]
    assert said[-1] == "installed superpowers for Qwen Code"


def test_the_notice_comes_only_when_something_is_installed(box):
    install(env(box, only=("qwen",)))
    said, _ = install(env(box, only=("qwen",)))
    assert said == ["ok        superpowers for Qwen Code"]


# --- OpenCode: the person's own config file ----------------------------------------------------

def test_opencode_folder_that_cannot_be_made_is_a_fallback_not_a_crash(box):
    (box / "home" / ".config").write_text("a file, not a folder")
    left = opencode(box)
    assert left == [f"superpowers for OpenCode: not installed (opencode.json cannot be written). "
                    f"Run it yourself: {ai_plugins.OPENCODE_MANUAL}"]


def opencode(box: Path, **more: str) -> list[str]:
    return install(env(box, only=("opencode",), **more))[1]


def test_opencode_keeps_every_other_key_and_value(box):
    config(box).parent.mkdir(parents=True)
    config(box).write_text(json.dumps({"model": "x/y", "plugins": ["mine"], "a": {"b": 1}}))
    config(box).chmod(0o600)
    assert opencode(box) == []
    assert json.loads(config(box).read_text()) == {"model": "x/y", "plugins": ["mine", ENTRY],
                                                   "a": {"b": 1}}
    assert config(box).stat().st_mode & 0o777 == 0o600
    assert list(config(box).parent.iterdir()) == [config(box)]     # no file left behind


def test_opencode_1_gets_the_old_key(box):
    assert opencode(box, FAKE_OPENCODE="1.14.2") == []
    assert json.loads(config(box).read_text()) == {"plugin": [ENTRY]}


def test_opencode_with_the_entry_already_is_not_written(box):
    config(box).parent.mkdir(parents=True)
    config(box).write_text(json.dumps({"plugin": [ENTRY]}))
    before = config(box).stat().st_mtime_ns
    said, _ = install(env(box, only=("opencode",)))
    assert said == ["ok        superpowers for OpenCode"]
    assert config(box).stat().st_mtime_ns == before


@pytest.mark.parametrize("text, reason", [("{not json", "opencode.json is not valid JSON"),
                                          ("[1, 2]", "opencode.json is not a JSON object"),
                                          ('{"plugins": "x"}', '"plugins" in opencode.json is '
                                                               'not a list')])
def test_opencode_never_overwrites_a_file_it_cannot_merge(box, text, reason):
    config(box).parent.mkdir(parents=True)
    config(box).write_text(text)
    left = opencode(box)
    assert left == [f"superpowers for OpenCode: not installed ({reason}). Run it yourself: "
                    f"{ai_plugins.OPENCODE_MANUAL}"]
    assert config(box).read_text() == text


def test_opencode_refuses_a_symbolic_link(box):
    real = box / "elsewhere.json"
    real.write_text("{}")
    config(box).parent.mkdir(parents=True)
    config(box).symlink_to(real)
    assert "opencode.json is a symbolic link" in opencode(box)[0]
    assert real.read_text() == "{}" and config(box).is_symlink()


def test_opencode_refuses_a_file_it_cannot_read(box):
    if os.geteuid() == 0:
        pytest.skip("root reads every file")
    config(box).parent.mkdir(parents=True)
    config(box).write_text("{}")
    config(box).chmod(0)
    try:
        assert "opencode.json cannot be read" in opencode(box)[0]
    finally:
        config(box).chmod(0o600)


def test_opencode_leaves_a_jsonc_config_alone(box):
    jsonc = config(box).with_suffix(".jsonc")
    jsonc.parent.mkdir(parents=True)
    jsonc.write_text("// mine\n{}\n")
    assert "opencode.jsonc is in use" in opencode(box)[0]
    assert not config(box).exists()
    jsonc.write_text(f'// mine\n{{"plugins": ["{ENTRY}"]}}\n')
    assert opencode(box) == []


def test_opencode_2_before_2_0_4_is_left_to_the_person(box):
    assert "OpenCode 2.0.4 or later is needed" in opencode(box, FAKE_OPENCODE="2.0.1")[0]
    assert not config(box).exists()


# --- ./install.sh and ./factory-setup ------------------------------------------------------------

def test_install_sh_runs_the_step_after_the_ai_tool_and_warns_only(tmp_path):
    run = Run(tmp_path, make_project(tmp_path))
    have(tmp_path, "make", "gh", "uv", "scanner", "claude-code")
    run.plugins_left = ["superpowers for Codex: not installed (exit code 3). Run it yourself: x"]
    assert run.install() == 0
    assert run.plugin_runs == 1
    assert run.text.index("ok        claude-code") < run.text.index("superpowers for Codex")
    assert "Warnings:\n  - superpowers for Codex: not installed" in run.text


def test_install_sh_in_ci_installs_no_plugin(tmp_path):
    run = Run(tmp_path, make_project(tmp_path))
    run.environ["CI"] = "true"
    have(tmp_path, "make", "gh", "uv", "scanner")
    run.install("--yes")
    assert run.plugin_runs == 0


def test_the_real_step_of_install_sh_uses_the_fakes(box):
    said: list[str] = []
    assert install_machine.install_plugins(env(box, only=("qwen",)), said.append) == []
    assert said == [NOTICE, "installed superpowers for Qwen Code"]


def stage_context(box: Path, monkeypatch, **more: str) -> tuple[Context, list[str]]:
    environ = env(box, only=("claude",), **more)
    for key, value in environ.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(setup_machine, "which", ai_plugins.finder(environ))
    said: list[str] = []
    return Context(root=box, ask=ScriptedAsk([]), run=None, say=said.append, values={},
                   log=box / "x.log"), said


STAGE = [s for s in setup_machine.machine_stages() if s.title == "AI tool plugins"]


def test_factory_setup_stage_installs_then_says_already_done(box, monkeypatch):
    ctx, said = stage_context(box, monkeypatch)
    assert run_stages(ctx, STAGE) == 0
    assert said[1:] == [NOTICE, "installed superpowers for Claude Code",
                        "installed context7 for Claude Code", "✓ AI tool plugins"]
    assert calls(box).count("claude plugin list --json") == 3    # the check, then once a plugin
    said.clear()
    assert run_stages(ctx, STAGE) == 0
    assert said == ["✓ AI tool plugins (already done)"]


def test_factory_setup_stage_goes_on_after_a_failure(box, monkeypatch):
    ctx, said = stage_context(box, monkeypatch, FAKE_FAIL="claude")
    assert run_stages(ctx, STAGE) == 0
    assert said[2].startswith("superpowers for Claude Code: not installed (exit code 3)")
    assert said[-1] == "✓ AI tool plugins"


# --- make doctor ---------------------------------------------------------------------------------

def test_doctor_has_one_optional_row_per_tool_found(box):
    (box / "state" / "claude").write_text("superpowers@claude-plugins-official\n")
    rows = doctor.plugin_results(env(box, only=("claude", "qwen")))
    assert [(r.name, r.found, r.state) for r in rows] == [
        ("superpowers (Claude Code)", "installed", "ok"),
        ("superpowers (Qwen Code)", "missing", "skipped")]
    assert rows[1].action == ("optional: run qwen extensions install "
                              "obra/superpowers:superpowers")
    assert doctor.problems(rows) == []          # a warning only
    assert "superpowers (Qwen Code)" in doctor.format_table(rows)


def test_doctor_asks_nothing_in_ci_or_without_tools(box):
    assert doctor.plugin_results(env(box), ci=True) == []
    assert doctor.plugin_results(env(box, only=())) == []
    assert calls(box) == []
