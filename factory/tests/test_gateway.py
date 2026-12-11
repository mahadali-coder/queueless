"""The factory's own gateway for local models: its settings, its files and its request fixes.

No test starts Docker or reaches a server: the commands and the web requests are stand-ins.
"""
import asyncio
import importlib.util
import json
import os
import re
import stat
import subprocess
from pathlib import Path

import pytest
import yaml

import gateway
import local_models
from make_helpers import copy_makefiles, makefile_text
from tools import load_tools

ROOT = Path(__file__).resolve().parents[2]
CODER = "coder-model-a1"
FASTER = "fast-model-b2"
GOOD = f"""LOCAL_BASE_URL=http://models.example:8000/v1
LOCAL_CODING_MODEL={CODER}
LOCAL_FAST_MODEL={FASTER}
LOCAL_FAST_BASE_URL=http://fast.example:9000/v1
LOCAL_EXTRA_BODY={{"chat_template_kwargs": {{"enable_thinking": false}}}}
LOCAL_EFFORT_CODING={{"none": null, "high": "xhigh", "max": "xhigh"}}
LOCAL_EFFORT_FAST={{"high": null}}
"""
KEY = "stand-in"


def load_hooks():
    spec = importlib.util.spec_from_file_location("gateway_hooks",
                                                  ROOT / "factory" / "gateway" / "hooks.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def write_local(root, text=GOOD):
    (root / ".factory").mkdir(exist_ok=True)
    (root / local_models.FILE).write_text(text, encoding="utf-8")


# --- the settings


def test_the_four_gateway_settings_have_defaults():
    local = local_models.read(GOOD.split("LOCAL_FAST_BASE_URL")[0])
    assert local.gateway_port == 4000
    assert local.provider == "hosted_vllm"
    assert local.effort == {"coding": {}, "fast": {}}


def test_an_empty_gateway_setting_means_its_default():
    local = local_models.read(GOOD.split("LOCAL_FAST_BASE_URL")[0] + "GATEWAY_PORT=\n"
                              "LOCAL_PROVIDER=\nLOCAL_EFFORT_CODING=\n")
    assert local.gateway_port == 4000 and local.provider == "hosted_vllm"
    assert local.effort["coding"] == {}


def test_the_effort_map_comes_from_the_two_settings():
    local = local_models.read(GOOD + "GATEWAY_PORT=4010\nLOCAL_PROVIDER=openai\n")
    assert local.effort == {"coding": {"none": None, "high": "xhigh", "max": "xhigh"},
                            "fast": {"high": None}}
    assert local.gateway_port == 4010 and local.provider == "openai"


@pytest.mark.parametrize("line", ["LOCAL_EFFORT_CODING=[1, 2]", "LOCAL_EFFORT_FAST=not-json",
                                  'LOCAL_EFFORT_FAST={"high": 3}', "GATEWAY_PORT=port-secret",
                                  "GATEWAY_PORT=70000", "LOCAL_PROVIDER=ollama-secret"])
def test_a_wrong_gateway_setting_is_refused_without_its_value(line):
    name = line.split("=")[0]
    with pytest.raises(local_models.LocalError, match=name) as caught:
        local_models.read(GOOD + line + "\n")
    assert "secret" not in str(caught.value) and "not-json" not in str(caught.value)


def test_the_example_file_names_the_new_settings_and_still_loads():
    text = (ROOT / local_models.EXAMPLE).read_text(encoding="utf-8")
    for name in ("GATEWAY_PORT=", "LOCAL_PROVIDER=hosted_vllm", "LOCAL_EFFORT_CODING",
                 "LOCAL_EFFORT_FAST"):
        assert name in text, name
    local_models.read(text)


# --- the config file of the gateway


def test_config_names_both_roles_with_their_model_and_address():
    local = local_models.read(GOOD)
    config = gateway.config(local, local.effort)
    models = {entry["model_name"]: entry for entry in config["model_list"]}
    assert list(models) == ["local-coding", "local-fast", "local-helper"]
    coding, fast = models["local-coding"]["litellm_params"], models["local-fast"]["litellm_params"]
    assert coding["model"] == f"hosted_vllm/{CODER}" and fast["model"] == f"hosted_vllm/{FASTER}"
    assert coding["api_base"] == "http://models.example:8000/v1"
    assert fast["api_base"] == "http://fast.example:9000/v1"
    for params in (coding, fast):
        assert params["use_chat_completions_api"] is True
        assert params["extra_body"] == {"chat_template_kwargs": {"enable_thinking": False}}
        assert params["api_key"] == "os.environ/LOCAL_API_KEY"
    assert models["local-coding"]["model_info"]["factory_effort"] == {
        "none": None, "high": "xhigh", "max": "xhigh"}
    assert models["local-fast"]["model_info"]["factory_effort"] == {"high": None}
    assert config["litellm_settings"] == {"callbacks": "hooks.fixes", "drop_params": True}
    assert config["general_settings"]["master_key"] == "os.environ/LITELLM_MASTER_KEY"


def test_the_provider_is_a_setting():
    local = local_models.read(GOOD + "LOCAL_PROVIDER=openai\n")
    config = gateway.config(local, local.effort)
    assert [m["litellm_params"]["model"] for m in config["model_list"]] == [
        f"openai/{CODER}", f"openai/{FASTER}", f"openai/{CODER}"]   # the last: the helper name


FAST_OFF = '{"chat_template_kwargs": {"enable_thinking": false}}'


def extras(config):
    """Per role; the helper name has the coding role's (see the final fix wave)."""
    return [entry["litellm_params"].get("extra_body") for entry in config["model_list"]
            if entry["model_name"] != gateway.HELPER]


def test_the_fast_model_has_its_own_extra_body_when_both_are_set():
    text = GOOD.replace("LOCAL_EXTRA_BODY=" + FAST_OFF, 'LOCAL_EXTRA_BODY={"a": 1}')
    local = local_models.read(text + f"LOCAL_FAST_EXTRA_BODY={FAST_OFF}\n")
    assert extras(gateway.config(local, local.effort)) == [
        {"a": 1}, {"chat_template_kwargs": {"enable_thinking": False}}]


def test_only_the_general_extra_body_goes_to_both_models():
    local = local_models.read(GOOD + "LOCAL_FAST_EXTRA_BODY=\n")
    off = {"chat_template_kwargs": {"enable_thinking": False}}
    assert extras(gateway.config(local, local.effort)) == [off, off]


def test_only_the_fast_extra_body_goes_to_the_fast_model_only():
    text = GOOD.replace("LOCAL_EXTRA_BODY=" + FAST_OFF, "LOCAL_EXTRA_BODY={}")
    local = local_models.read(text + f"LOCAL_FAST_EXTRA_BODY={FAST_OFF}\n")
    assert extras(gateway.config(local, local.effort)) == [
        None, {"chat_template_kwargs": {"enable_thinking": False}}]


def test_a_wrong_fast_extra_body_is_refused_without_its_value():
    with pytest.raises(local_models.LocalError, match="LOCAL_FAST_EXTRA_BODY") as caught:
        local_models.read(GOOD + "LOCAL_FAST_EXTRA_BODY=[secret-1]\n")
    assert "secret" not in str(caught.value)


def test_the_example_names_the_fast_extra_body():
    text = (ROOT / local_models.EXAMPLE).read_text(encoding="utf-8")
    assert "LOCAL_FAST_EXTRA_BODY=" in text
    assert local_models.read(text).extra("fast") == local_models.read(text).extra("coding")


def test_the_gateway_folder_has_a_readme_that_points_to_the_guide():
    text = (ROOT / "factory" / "gateway" / "README.md").read_text(encoding="utf-8")
    assert "docs/guides/local-models.md" in text


def test_no_extra_body_when_the_setting_is_empty():
    local = local_models.read(GOOD.replace("LOCAL_EXTRA_BODY", "# LOCAL_EXTRA_BODY"))
    for entry in gateway.config(local, local.effort)["model_list"]:
        assert "extra_body" not in entry["litellm_params"]


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1"])
def test_a_server_on_this_machine_is_reached_from_inside_the_container(host):
    local = local_models.read(GOOD.replace("models.example", host))
    entry = gateway.config(local, local.effort)["model_list"][0]
    assert entry["litellm_params"]["api_base"] == "http://host.docker.internal:8000/v1"


def test_the_written_config_holds_no_key(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCAL_API_KEY", "server-key-0987654321")
    write_local(tmp_path)
    commands = Commands()
    assert gateway.main(["up"], root=tmp_path, commands=commands, fetch=alive) == 0
    folder = tmp_path / gateway.STATE
    text = (folder / "config.yaml").read_text(encoding="utf-8")
    key = (folder / "key").read_text(encoding="utf-8").strip()
    assert key not in text and "server-key" not in text
    assert yaml.safe_load(text) == gateway.config(local_models.load(tmp_path),
                                                  local_models.load(tmp_path).effort)


# --- the Claude Code settings file


def test_claude_settings_point_at_this_machine_and_name_both_roles():
    settings = gateway.claude_settings(4010, KEY)
    env = settings["env"]
    assert env["ANTHROPIC_BASE_URL"] == "http://127.0.0.1:4010"
    assert env["ANTHROPIC_AUTH_TOKEN"] == KEY and env["ANTHROPIC_API_KEY"] == ""
    assert env["ANTHROPIC_MODEL"] == "local-coding"
    assert env["ANTHROPIC_DEFAULT_OPUS_MODEL"] == "local-coding"
    assert env["ANTHROPIC_DEFAULT_SONNET_MODEL"] == "local-coding"
    assert env["ANTHROPIC_DEFAULT_HAIKU_MODEL"] == "local-fast"
    assert env["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"] == "1"


def test_the_key_and_the_files_are_git_ignored():
    for name in ("key", "claude-settings.json", "config.yaml", "port"):
        path = f"{gateway.STATE}/{name}"
        done = subprocess.run(["git", "-C", str(ROOT), "check-ignore", "--no-index", "-q", path],
                              check=False)
        assert done.returncode == 0, path


# --- the compose file and the tool list


def compose():
    return yaml.safe_load((ROOT / "factory" / "gateway" / "compose.yaml").read_text())


def test_the_image_is_pinned_by_its_digest_and_is_not_a_bad_release():
    service = compose()["services"]["litellm"]
    assert re.fullmatch(r"ghcr\.io/berriai/litellm:v[\d.]+@sha256:[0-9a-f]{64}", service["image"])
    for bad in ("1.82.7", "1.82.8"):
        assert bad not in service["image"]


def test_the_gateway_listens_on_this_machine_only_and_mounts_read_only():
    service = compose()["services"]["litellm"]
    assert service["ports"] and all(port.startswith("127.0.0.1:") for port in service["ports"])
    assert len(service["volumes"]) == 2
    assert all(volume.endswith(":ro") for volume in service["volumes"])
    assert any("/app/config.yaml" in volume for volume in service["volumes"])
    assert any("hooks.py:/app/hooks.py" in volume for volume in service["volumes"])


def test_the_tool_list_names_the_same_image_and_docker_is_optional():
    tools = {tool.name: tool for tool in load_tools(ROOT / "factory" / "tools.yaml")}
    image = compose()["services"]["litellm"]["image"]
    version, digest = re.fullmatch(r".*:v([\d.]+)@(sha256:[0-9a-f]{64})", image).groups()
    litellm = tools["litellm"]
    assert litellm.kind == "service" and litellm.version == version
    assert litellm.version_rule == "exact" and litellm.needed == "optional"
    assert digest in litellm.verify and all(digest in c for c in litellm.install.values())
    assert "pip" not in " ".join(litellm.install.values())
    assert tools["docker"].needed == "optional"


# --- the request fixes


def test_three_system_blocks_become_one_leading_one():
    hooks = load_hooks()
    messages = [{"role": "system", "content": "a"}, {"role": "user", "content": "q"},
                {"role": "system", "content": [{"type": "text", "text": "b"}]},
                {"role": "developer", "content": "c"}]
    folded = hooks.fold_messages(messages)
    assert folded == [{"role": "system", "content": "a\n\nb\n\nc"},
                      {"role": "user", "content": "q"}]


def test_one_leading_system_message_is_left_as_it_is():
    hooks = load_hooks()
    messages = [{"role": "system", "content": "a"}, {"role": "user", "content": "q"}]
    assert hooks.fold_messages(messages) is messages


def test_developer_items_of_a_responses_request_become_its_instructions():
    hooks = load_hooks()
    data = {"instructions": "first", "input": [{"role": "developer", "content": "d"},
                                               {"role": "user", "content": "q"}]}
    assert hooks.fold_input(data) == {"instructions": "first\n\nd",
                                      "input": [{"role": "user", "content": "q"}]}


def test_high_becomes_what_the_map_says():
    hooks = load_hooks()
    tables = {f"hosted_vllm/{CODER}": {"high": "xhigh"}}
    kwargs = hooks.map_effort({"model": f"hosted_vllm/{CODER}", "reasoning_effort": "high"},
                              tables)
    assert kwargs["reasoning_effort"] == "xhigh"
    shaped = hooks.map_effort({"model": CODER, "reasoning_effort": {"effort": "high", "s": 1}},
                              tables)
    assert shaped["reasoning_effort"] == {"effort": "xhigh", "s": 1}


def test_null_switches_thinking_off():
    hooks = load_hooks()
    tables = {f"hosted_vllm/{CODER}": {"none": None}}
    kwargs = hooks.map_effort({"model": CODER, "reasoning_effort": "none",
                               "extra_body": {"chat_template_kwargs": {"x": 1}, "y": 2}}, tables)
    assert "reasoning_effort" not in kwargs
    assert kwargs["extra_body"] == {"chat_template_kwargs": {"x": 1, "enable_thinking": False},
                                    "y": 2}


def test_an_unknown_model_or_effort_passes_unchanged():
    hooks = load_hooks()
    tables = {f"hosted_vllm/{CODER}": {"high": "xhigh"}}
    kwargs = {"model": "someone-else", "reasoning_effort": "high"}
    assert hooks.map_effort(dict(kwargs), tables) == kwargs
    assert hooks.map_effort({"model": CODER, "reasoning_effort": "low"}, tables)[
        "reasoning_effort"] == "low"


def test_the_hooks_read_the_effort_maps_from_the_config():
    hooks = load_hooks()
    local = local_models.read(GOOD)
    tables = hooks.tables(gateway.config(local, local.effort))
    assert tables == {f"hosted_vllm/{CODER}": {"none": None, "high": "xhigh", "max": "xhigh"},
                      f"hosted_vllm/{FASTER}": {"high": None}}


def test_the_hook_object_applies_both_fixes():
    hooks = load_hooks()
    fixes = hooks.Fixes({f"hosted_vllm/{CODER}": {"high": "xhigh"}})
    kwargs = {"model": CODER, "reasoning_effort": "high",
              "messages": [{"role": "user", "content": "q"}, {"role": "system", "content": "s"}]}
    done = asyncio.run(fixes.async_pre_call_deployment_hook(kwargs, "acompletion"))
    assert done["reasoning_effort"] == "xhigh" and done["messages"][0]["role"] == "system"
    data = asyncio.run(fixes.async_pre_call_hook(None, None, {"input": "text"}, "aresponses"))
    assert data == {"input": "text"}


# --- up, down and check, with stand-ins


class Commands:
    """Records the commands; starts nothing."""

    def __init__(self, code=0):
        self.code, self.seen = code, []

    def run(self, argv, cwd, env):
        self.seen.append((argv, cwd, dict(env)))
        return self.code


def alive(method, url, headers=None, body=None):
    if url.endswith("/health/liveliness"):
        return 200, "\"I'm alive!\""
    return 200, json.dumps({"choices": [{"message": {"content": "ready"}}],
                            "model": CODER})


def test_up_writes_the_files_and_starts_compose_with_the_key_in_the_environment(
        tmp_path, capsys):
    write_local(tmp_path)
    commands = Commands()
    assert gateway.main(["up", "--port", "4010"], root=tmp_path, commands=commands,
                        fetch=alive) == 0
    folder = tmp_path / gateway.STATE
    key = (folder / "key").read_text(encoding="utf-8").strip()
    assert key.startswith("sk-") and len(key) > 30
    for name in ("key", "claude-settings.json"):
        assert stat.S_IMODE(os.stat(folder / name).st_mode) == 0o600, name
    settings = json.loads((folder / "claude-settings.json").read_text(encoding="utf-8"))
    assert settings == gateway.claude_settings(4010, key)
    assert (folder / "port").read_text(encoding="utf-8").strip() == "4010"
    (argv, _cwd, env), = commands.seen
    assert argv[:2] == ["docker", "compose"] and "up" in argv
    assert "--force-recreate" in argv       # a changed config is read only at a new start
    assert "factory-gateway-4010" in argv
    assert key not in " ".join(argv)
    assert env["LITELLM_MASTER_KEY"] == key and env["GATEWAY_PORT"] == "4010"
    out = capsys.readouterr().out
    assert CODER not in out and FASTER not in out and key not in out
    assert "claude-settings.json" in out


def test_the_key_is_made_once_and_kept(tmp_path):
    write_local(tmp_path)
    gateway.main(["up"], root=tmp_path, commands=Commands(), fetch=alive)
    first = (tmp_path / gateway.STATE / "key").read_text()
    gateway.main(["up"], root=tmp_path, commands=Commands(), fetch=alive)
    assert (tmp_path / gateway.STATE / "key").read_text() == first


def test_up_without_docker_says_so_in_one_line(tmp_path, capsys):
    write_local(tmp_path)
    assert gateway.main(["up"], root=tmp_path, commands=Commands(code=127), fetch=alive) == 2
    err = capsys.readouterr().err.strip().splitlines()
    assert len(err) == 1 and "Docker" in err[0]


def test_up_with_a_missing_local_file_says_so(tmp_path, capsys):
    assert gateway.main(["up"], root=tmp_path, commands=Commands(), fetch=alive) == 2
    assert "local.env" in capsys.readouterr().err


def test_down_stops_the_gateway_on_the_port_it_was_started_on(tmp_path):
    write_local(tmp_path)
    gateway.main(["up", "--port", "4010"], root=tmp_path, commands=Commands(), fetch=alive)
    commands = Commands()
    assert gateway.main(["down"], root=tmp_path, commands=commands, fetch=alive) == 0
    (argv, _cwd, _env), = commands.seen
    assert "factory-gateway-4010" in argv and "down" in argv


def test_down_stops_every_port_that_was_started_not_only_the_last(tmp_path):
    write_local(tmp_path)
    for port in ("4010", "4011"):
        gateway.main(["up", "--port", port], root=tmp_path, commands=Commands(), fetch=alive)
    commands = Commands()
    assert gateway.main(["down"], root=tmp_path, commands=commands, fetch=alive) == 0
    stopped = sorted(next(w for w in argv if w.startswith("factory-gateway-"))
                     for argv, _cwd, _env in commands.seen)
    assert stopped == ["factory-gateway-4010", "factory-gateway-4011"]
    assert not (tmp_path / gateway.STATE / "port").exists()


def test_down_with_a_port_stops_only_that_one(tmp_path):
    write_local(tmp_path)
    for port in ("4010", "4011"):
        gateway.main(["up", "--port", port], root=tmp_path, commands=Commands(), fetch=alive)
    commands = Commands()
    assert gateway.main(["down", "--port", "4010"], root=tmp_path, commands=commands,
                        fetch=alive) == 0
    assert len(commands.seen) == 1 and "factory-gateway-4010" in commands.seen[0][0]
    rest = Commands()
    assert gateway.main(["down"], root=tmp_path, commands=rest, fetch=alive) == 0
    assert len(rest.seen) == 1 and "factory-gateway-4011" in rest.seen[0][0]


def html_alive(method, url, headers=None, body=None):
    return 200, "<html><body>Some other web page</body></html>"


def test_a_200_with_an_html_body_is_not_a_gateway_that_is_up(tmp_path, capsys, monkeypatch):
    write_local(tmp_path)
    monkeypatch.setattr(gateway, "WAIT_SECONDS", 0)
    assert gateway.main(["up", "--port", "4010"], root=tmp_path, commands=Commands(),
                        fetch=html_alive, sleep=lambda seconds: None) == 2
    assert "no answer" in capsys.readouterr().err
    assert gateway.main(["check", "--port", "4010"], root=tmp_path, commands=Commands(),
                        fetch=html_alive) == 2
    assert "no gateway answers" in capsys.readouterr().err


def test_check_prints_each_role_and_its_time_and_never_a_model(tmp_path, capsys):
    write_local(tmp_path)
    gateway.main(["up", "--port", "4010"], root=tmp_path, commands=Commands(), fetch=alive)
    capsys.readouterr()
    asked = []

    def fetch(method, url, headers=None, body=None):
        asked.append((url, headers, body))
        return alive(method, url, headers, body)

    assert gateway.main(["check"], root=tmp_path, commands=Commands(), fetch=fetch) == 0
    out = capsys.readouterr().out
    assert CODER not in out and FASTER not in out
    assert re.search(r"^coding: answered in \d+\.\d s$", out, re.MULTILINE)
    assert re.search(r"^fast: answered in \d+\.\d s$", out, re.MULTILINE)
    assert all(url.startswith("http://127.0.0.1:4010/") for url, _, _ in asked)
    models = [json.loads(body)["model"] for _, _, body in asked if body]
    assert models == ["local-coding", "local-fast"]


def down(method, url, headers=None, body=None):
    return None


def error_500(method, url, headers=None, body=None):
    if url.endswith("/health/liveliness"):
        return 200, "ok"
    return 500, json.dumps({"error": {"message": f"upstream {CODER} failed at {FASTER}"}})


def html(method, url, headers=None, body=None):
    if url.endswith("/health/liveliness"):
        return 200, "ok"
    return 200, f"<html><body>{CODER}</body></html>"


@pytest.mark.parametrize("fetch,lines", [(down, 1), (error_500, 2), (html, 2)])
def test_check_with_a_server_that_fails_gives_one_line_each_and_exit_2(
        tmp_path, capsys, fetch, lines):
    write_local(tmp_path)
    gateway.main(["up", "--port", "4010"], root=tmp_path, commands=Commands(), fetch=alive)
    capsys.readouterr()
    assert gateway.main(["check"], root=tmp_path, commands=Commands(), fetch=fetch) == 2
    captured = capsys.readouterr()
    text = captured.out + captured.err
    problems = captured.err.strip().splitlines()
    assert len(problems) == lines
    assert CODER not in text and FASTER not in text


def test_check_with_no_gateway_started_says_how_to_start_one(tmp_path, capsys):
    write_local(tmp_path)
    assert gateway.main(["check"], root=tmp_path, commands=Commands(), fetch=down) == 2
    assert "make gateway" in capsys.readouterr().err


# --- the Makefile


def test_the_three_targets_exist():
    makefile = makefile_text()
    phony = re.search(r"^\.PHONY: (.*)$", makefile, re.MULTILINE).group(1).split()
    for target in ("gateway", "gateway-down", "gateway-check"):
        assert target in phony and re.search(rf"^{target}:", makefile, re.MULTILINE), target


@pytest.mark.parametrize("target,word", [("gateway", "up"), ("gateway-down", "down"),
                                         ("gateway-check", "check")])
def test_the_port_reaches_the_script_as_it_is(tmp_path, target, word):
    copy_makefiles(tmp_path)
    (tmp_path / "show.py").write_text("import json, sys; print(json.dumps(sys.argv[1:]))")
    shown = f"python3 {tmp_path / 'show.py'}"

    def words(*values):
        done = subprocess.run(["make", "-s", target, f"FACTORY_RUN={shown}", *values],
                              cwd=tmp_path, capture_output=True, text=True, check=False,
                              env={**os.environ, "GATEWAY_PORT": "9999"})
        assert done.returncode == 0, done.stderr
        return json.loads(done.stdout.splitlines()[-1])

    assert words("GATEWAY_PORT=4010")[-3:] == [word, "--port", "4010"]
    assert words("GATEWAY_PORT=a;touch pwned")[-2:] == ["--port", "a;touch pwned"]
    assert not (tmp_path / "pwned").exists()
    assert words()[-1] == word       # from the environment only: not taken


def test_the_guide_says_how_to_start_check_and_stop_it_and_what_it_sees():
    guide = (ROOT / "docs" / "guides" / "local-models.md").read_text(encoding="utf-8")
    for words in ("make gateway", "make gateway-check", "make gateway-down", "127.0.0.1",
                  "GATEWAY_PORT", "every prompt", "GATEWAY_CLAUDE_SETTINGS", "PyPI"):
        assert words in guide, words


# --- the gateway's own log of each call (the trial reads it)


class Usage:
    def __init__(self, reasoning):
        self.completion_tokens_details = type("Details", (), {"reasoning_tokens": reasoning})()


class Answer:
    def __init__(self, model, reasoning):
        self.model, self.usage = model, Usage(reasoning)


def logged(capsys):
    lines = [line for line in capsys.readouterr().out.splitlines()
             if line.startswith("factory-call ")]
    return [json.loads(line.split(" ", 1)[1]) for line in lines]


def test_each_call_is_logged_with_the_name_asked_and_the_model_that_answered(capsys):
    hooks = load_hooks()
    data = {"litellm_call_id": "c1", "model": "local-coding", "input": "x"}
    asyncio.run(hooks.fixes.async_pre_call_hook(None, None, data, "acompletion"))
    kwargs = {"litellm_call_id": "c1", "standard_logging_object": {
        "model_group": "local-coding", "model": "hosted_vllm/maker-a/coder-7b",
        "completion_tokens": 30, "model_parameters": {"max_tokens": 300}}}
    asyncio.run(hooks.fixes.async_log_success_event(
        kwargs, Answer("maker-a/coder-7b", 26), None, None))
    first, second = logged(capsys)
    assert first["id"] == second["id"] == "c1" and first["asked"] == "local-coding"
    assert second == {**second, "group": "local-coding",
                      "deployment": "hosted_vllm/maker-a/coder-7b",
                      "answered": "maker-a/coder-7b", "completion_tokens": 30,
                      "reasoning_tokens": 26, "max_tokens": 300}
    assert isinstance(first["at"], float) and "messages" not in json.dumps([first, second])


def test_a_refused_call_is_logged_with_the_name_asked_and_never_its_text(capsys):
    hooks = load_hooks()
    data = {"litellm_call_id": "c2", "model": "local-helper",
            "messages": [{"role": "user", "content": "secret words"}]}
    asyncio.run(hooks.fixes.async_post_call_failure_hook(data, ValueError("x"), None))
    kwargs = {"litellm_call_id": "c3", "standard_logging_object": {
        "error_information": {"error_class": "Timeout"}, "messages": "secret words"}}
    asyncio.run(hooks.fixes.async_log_failure_event(kwargs, None, None, None))
    first, second = logged(capsys)
    assert first == {**first, "id": "c2", "asked": "local-helper", "error": "ValueError"}
    assert second == {**second, "id": "c3", "error": "Timeout"}
    assert "secret" not in json.dumps([first, second])


def test_a_log_that_cannot_be_written_never_stops_a_call(capsys, monkeypatch):
    hooks = load_hooks()
    monkeypatch.setattr(hooks.json, "dumps", lambda *a, **k: 1 / 0)
    data = {"litellm_call_id": "c4", "model": "local-coding", "input": "x"}
    assert asyncio.run(hooks.fixes.async_pre_call_hook(None, None, data, "x")) is data


# --- final fix wave


def test_the_helper_name_points_at_the_coding_model_and_is_not_in_claudes_settings():
    local = local_models.read(GOOD)
    models = {entry["model_name"]: entry for entry in gateway.config(local, local.effort)[
        "model_list"]}
    assert models["local-helper"]["litellm_params"] == models["local-coding"]["litellm_params"]
    assert models["local-helper"]["model_info"] == models["local-coding"]["model_info"]
    assert "local-helper" not in json.dumps(gateway.claude_settings(4010, KEY))


def test_the_gateway_folder_is_only_for_its_owner(tmp_path):
    write_local(tmp_path)
    gateway.main(["up", "--port", "4010"], root=tmp_path, commands=Commands(), fetch=alive)
    mode = stat.S_IMODE((tmp_path / gateway.STATE).stat().st_mode)
    assert mode == 0o700
