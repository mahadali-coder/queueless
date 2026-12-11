import json

import qc_compat

import compat_core
import local_models

LOCAL_FILE = ("LOCAL_BASE_URL=http://localhost:8000/v1\nLOCAL_CODING_MODEL=coder-a\n"
              "LOCAL_FAST_MODEL=fast-b\n")


def test_the_command_is_headless_and_approves_tool_calls():
    assert qc_compat.command("do this") == ["qwen", "-p", "do this", "-o", "json", "--yolo"]


def test_the_session_gets_its_own_home_and_keeps_the_uv_folders(tmp_path):
    env = compat_core.scratch_home({"HOME": "/real/home", "PATH": "/bin",
                                    "FACTORY_GUARD_CONTROL": "allow", "XDG_CONFIG_HOME": "/x"},
                                   tmp_path / "trace.txt", tmp_path)
    assert env["HOME"] == str(tmp_path / "home")
    assert env["UV_CACHE_DIR"] == "/real/home/.cache/uv"
    assert env["UV_PYTHON_INSTALL_DIR"] == "/real/home/.local/share/uv/python"
    assert env["PATH"] == "/real/home/.local/bin:/bin"
    assert env["FACTORY_COMPAT_TRACE"] == str(tmp_path / "trace.txt")
    assert "FACTORY_GUARD_CONTROL" not in env and "XDG_CONFIG_HOME" not in env


def test_a_uv_folder_the_person_set_is_kept(tmp_path):
    env = compat_core.scratch_home({"HOME": "/real/home", "UV_CACHE_DIR": "/fast/disk"},
                                   tmp_path / "t", tmp_path)
    assert env["UV_CACHE_DIR"] == "/fast/disk"


def test_an_empty_key_variable_gets_a_filler(tmp_path):
    env = qc_compat.environment({"HOME": "/real/home"}, tmp_path / "t", tmp_path)
    assert env[local_models.KEY_VARIABLE] == "none"


def test_a_key_the_person_set_is_passed_on(tmp_path):
    env = qc_compat.environment({"HOME": "/real/home", local_models.KEY_VARIABLE: "theirs"},
                                tmp_path / "t", tmp_path)
    assert env[local_models.KEY_VARIABLE] == "theirs"


def test_set_up_writes_the_tools_files_into_the_clone(tmp_path):
    root, clone, work = tmp_path / "root", tmp_path / "clone", tmp_path / "work"
    (root / ".factory").mkdir(parents=True)
    (root / local_models.FILE).write_text(LOCAL_FILE, encoding="utf-8")
    source = qc_compat.ROOT / "factory" / "validators"
    (clone / "factory").mkdir(parents=True)
    (clone / "factory" / "validators").symlink_to(source)
    qc_compat.set_up(root, clone, work)
    settings = json.loads((clone / ".qwen" / "settings.json").read_text(encoding="utf-8"))
    assert settings["model"]["name"] == "coder-a"
    assert (clone / ".qwen" / "agents" / "spec-checker.md").is_file()
    assert (work / "home").is_dir()


def test_the_driver_offers_every_hook():
    assert qc_compat.DRIVER.offers == compat_core.ALL
    assert qc_compat.DRIVER.key == "qwen-code"
    assert qc_compat.DRIVER.settings == ".qwen/settings.json"


def test_without_the_local_file_the_test_does_not_start(tmp_path, capsys):
    assert qc_compat.main(root=tmp_path, which=lambda name: "/usr/bin/qwen") == 2
    assert "local.env.example" in capsys.readouterr().err


def test_no_provider_variable_of_the_shell_reaches_the_session(tmp_path):
    shell = {"HOME": "/h", "PATH": "/bin", "OPENAI_API_KEY": "k", "OPENAI_BASE_URL": "u",
             "OPENAI_MODEL": "m", "QWEN_MODEL": "m", "ANTHROPIC_API_KEY": "k",
             "OPENCODE_CONFIG": "/c", "OTHER_API_KEY": "k", "LOCAL_API_KEY": "theirs"}
    env = qc_compat.environment(shell, tmp_path / "t", tmp_path)
    assert set(env) == {"HOME", "PATH", "UV_CACHE_DIR", "UV_PYTHON_INSTALL_DIR",
                        "FACTORY_COMPAT_TRACE", "LOCAL_API_KEY"}
    assert env["LOCAL_API_KEY"] == "theirs"


def test_the_first_line_says_what_the_run_uses_and_not_that_it_is_free():
    line = qc_compat.DRIVER.first_line
    assert "billed" not in line and ".factory/local.env" in line and "LOCAL_API_KEY" in line


# --- the tool's own error in the compat note: masked, or not shown at all

def _failing(text):
    import subprocess

    def run(args, **options):
        out = json.dumps([{"type": "result", "is_error": True, "result": text}])
        return subprocess.CompletedProcess(args, 1, out, "")
    return run


def test_qwen_compat_note_shows_no_planted_name_or_address(tmp_path):
    (tmp_path / ".factory").mkdir()
    (tmp_path / ".factory" / "local.env").write_text(LOCAL_FILE, encoding="utf-8")
    driver = qc_compat.driver_for(local_models.load(tmp_path))
    text = "500 from CODER-A at http://localhost:8000/v1 and localhost:8000 too"
    done = compat_core.session(driver, tmp_path, "p", {}, tmp_path / "t.txt", tmp_path,
                               _failing(text))
    note = str(done["note"])
    assert "the tool says" in note and "coding" in note
    assert "coder-a" not in note.lower() and "localhost" not in note


def test_a_driver_without_a_mask_shows_no_raw_tool_text(tmp_path):
    done = compat_core.session(qc_compat.DRIVER, tmp_path, "p", {}, tmp_path / "t.txt", tmp_path,
                               _failing("500 from model-q at http://localhost:9/v1"))
    note = str(done["note"])
    assert "model-q" not in note and "localhost" not in note and "the tool says" not in note
    import cc_compat
    done = compat_core.session(cc_compat.DRIVER, tmp_path, "p", {}, tmp_path / "t.txt", tmp_path,
                               _failing("x"))
    assert "the tool says" not in str(done["note"])
