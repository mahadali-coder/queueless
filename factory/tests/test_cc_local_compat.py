import json

import cc_compat
import cc_local_compat


def test_the_persons_settings_file_is_passed_on_not_read(tmp_path):
    driver = cc_local_compat.driver("/their/gateway.settings.json")
    args = driver.command("do this")
    assert args[:len(cc_compat.command("do this"))] == cc_compat.command("do this")
    assert args[-2:] == ["--settings", "/their/gateway.settings.json"]
    assert driver.key == "claude-code-local" and driver.offers == cc_compat.DRIVER.offers


def test_the_session_does_not_see_the_persons_sign_in(tmp_path):
    driver = cc_local_compat.driver("/x.json")
    env = driver.environment({"PATH": "/bin", "ANTHROPIC_API_KEY": "k", "CLAUDE_CODE_X": "1",
                              "CLAUDECODE": "1", "FACTORY_GUARD_CONTROL": "allow"},
                             tmp_path / "trace.txt", tmp_path)
    assert env == {"PATH": "/bin", "FACTORY_COMPAT_TRACE": str(tmp_path / "trace.txt"),
                   "CLAUDE_CONFIG_DIR": str(tmp_path / "claude-config")}


def test_without_a_settings_path_the_test_does_not_start(tmp_path, capsys):
    (tmp_path / ".factory").mkdir()
    (tmp_path / ".factory" / "local.env").write_text(
        "LOCAL_BASE_URL=http://localhost:8000/v1\nLOCAL_CODING_MODEL=a\nLOCAL_FAST_MODEL=b\n",
        encoding="utf-8")
    assert cc_local_compat.main(root=tmp_path, which=lambda name: "/usr/bin/claude") == 2
    assert "GATEWAY_CLAUDE_SETTINGS" in capsys.readouterr().err


def test_a_settings_path_that_is_no_file_is_named(tmp_path, capsys):
    (tmp_path / ".factory").mkdir()
    (tmp_path / ".factory" / "local.env").write_text(
        "LOCAL_BASE_URL=http://localhost:8000/v1\nLOCAL_CODING_MODEL=a\nLOCAL_FAST_MODEL=b\n"
        "GATEWAY_CLAUDE_SETTINGS=/no/such/file.json\n", encoding="utf-8")
    assert cc_local_compat.main(root=tmp_path, which=lambda name: "/usr/bin/claude") == 2
    assert "/no/such/file.json is not a file" in capsys.readouterr().err


def test_the_shells_working_folder_is_not_passed_on(tmp_path):
    env = cc_local_compat.driver("/x.json").environment(
        {"PATH": "/bin", "PWD": "/the/real/repo"}, tmp_path / "t", tmp_path)
    assert "PWD" not in env


def test_a_relative_settings_path_is_refused(tmp_path, capsys):
    (tmp_path / ".factory").mkdir()
    (tmp_path / ".factory" / "local.env").write_text(
        "LOCAL_BASE_URL=http://localhost:8000/v1\nLOCAL_CODING_MODEL=a\nLOCAL_FAST_MODEL=b\n"
        "GATEWAY_CLAUDE_SETTINGS=gateway.json\n", encoding="utf-8")
    (tmp_path / "gateway.json").write_text("{}", encoding="utf-8")
    assert cc_local_compat.main(root=tmp_path, which=lambda name: "/usr/bin/claude") == 2
    assert "GATEWAY_CLAUDE_SETTINGS must be a full path" in capsys.readouterr().err


def test_the_first_line_does_not_say_that_nothing_is_billed():
    line = cc_local_compat.driver("/x.json").first_line
    assert "Nothing is billed" not in line and "GATEWAY_CLAUDE_SETTINGS" in line


def test_the_first_line_says_that_the_session_runs_as_the_person():
    line = cc_local_compat.driver("/x.json").first_line
    assert line.startswith("It runs as you, with your shell's variables. ")


def test_the_helper_agent_has_its_own_name_that_nothing_else_uses(tmp_path):
    import gateway
    import local_models
    local = local_models.read("LOCAL_BASE_URL=http://localhost:8000/v1\n"
                              "LOCAL_CODING_MODEL=a-coder\nLOCAL_FAST_MODEL=b-fast\n")
    plan = cc_local_compat.plan(local, tmp_path, {})
    assert plan.helper == "local-helper" and plan.helper_main == "local-fast"
    assert plan.model == "local-coding"
    assert plan.expected["local-helper"] == "a-coder"
    assert "local-helper" in plan.names
    assert "local-helper" not in json.dumps(gateway.claude_settings(4000, "k"))


def test_main_gives_the_compat_driver_the_names_to_mask(tmp_path, monkeypatch):
    (tmp_path / ".factory").mkdir()
    settings = tmp_path / "s.json"
    settings.write_text("{}", encoding="utf-8")
    (tmp_path / ".factory" / "local.env").write_text(
        "LOCAL_BASE_URL=http://localhost:8002/v1\nLOCAL_CODING_MODEL=model-a\n"
        f"LOCAL_FAST_MODEL=model-b\nGATEWAY_CLAUDE_SETTINGS={settings}\n", encoding="utf-8")
    seen = []
    monkeypatch.setattr(cc_local_compat.compat_core, "main",
                        lambda driver, *rest: seen.append(driver) or 0)
    cc_local_compat.main(argv=[], root=tmp_path, which=lambda name: "/usr/bin/claude")
    cleaned = seen[0].clean("model-a and model-b at http://localhost:8002/v1")
    assert "model-" not in cleaned and "localhost:8002" not in cleaned
