"""The Qwen Code reviewer driver. No test starts Qwen Code: the start function is a stand-in."""
import json
from pathlib import Path

import pytest
import qc_review

import cross_check
import reviewers
import setups
import validate
from review_helpers import CHECKERS, LOCAL_ENV, answer, branch, on_path, passing, settings

ROOT = Path(__file__).resolve().parents[2]
LOOSE = ("--yolo", "-y", "auto-edit", "auto", "yolo", "default", "--allowed-tools",
         "--add-dir", "--include-directories", "--sandbox")


def project(tmp_path, more=""):
    root = tmp_path / "project"
    (root / ".factory").mkdir(parents=True, exist_ok=True)
    (root / ".factory" / "local.env").write_text(LOCAL_ENV + more)
    return root


def call(tmp_path, checker="spec"):
    work = tmp_path / "throwaway" / "work"
    work.mkdir(parents=True, exist_ok=True)
    return reviewers.Call(checker, "strongest", "You are the spec checker.\n",
                          "Read `spec.md` and `change.diff`.", work,
                          tmp_path / "throwaway" / "answer.txt")


def driver(root, role="coding"):
    return qc_review.reviewer(setups.load(ROOT)["qwen-code"], role, root, {})


def test_the_command_holds_the_plan_mode_of_qwen_code(tmp_path):
    for role in ("coding", "fast"):
        argv = driver(project(tmp_path), role).command(call(tmp_path))
        place = argv.index("--approval-mode")
        assert argv[place + 1] == "plan" and argv.count("--approval-mode") == 1
        assert not [word for word in argv if word in LOOSE]
        assert qc_review.READ_ONLY == ("--approval-mode", "plan")


def test_qwen_code_starts_headless_with_the_whole_question(tmp_path):
    asked = call(tmp_path)
    argv = driver(project(tmp_path)).command(asked)
    assert argv[0] == "qwen" and argv[argv.index("-p") + 1] == asked.prompt
    assert argv[argv.index("-o") + 1] == "json"


def test_the_session_gets_the_model_server_of_this_machine_and_no_hook(tmp_path):
    asked = call(tmp_path)
    driver(project(tmp_path)).set_up(asked)
    made = json.loads((asked.work / ".qwen" / "settings.json").read_text())
    assert "hooks" not in made and "env" not in made
    assert made["model"] == {"name": "marker-coding-model"}
    providers = made["modelProviders"]["openai"]
    assert {entry["baseUrl"] for entry in providers} == {"http://marker-host.example:8000/v1"}
    assert {entry["envKey"] for entry in providers} == {"LOCAL_API_KEY"}    # the name, no key
    assert (asked.work.parent / "home").is_dir()


def test_in_a_copy_of_the_repository_the_drivers_own_settings_file_wins(tmp_path):
    asked = call(tmp_path)
    (asked.work / ".qwen").mkdir()
    (tmp_path / "elsewhere.json").write_text("not ours to write\n")
    (asked.work / ".qwen" / "settings.json").symlink_to(tmp_path / "elsewhere.json")
    driver(project(tmp_path)).set_up(asked)
    assert (tmp_path / "elsewhere.json").read_text() == "not ours to write\n"
    assert not (asked.work / ".qwen" / "settings.json").is_symlink()
    (asked.work / ".qwen" / "settings.json").write_text(
        json.dumps({"hooks": {"Stop": [{"command": "make stop-loop"}]},
                    "model": {"name": "a-model-of-the-project"}}))
    driver(project(tmp_path)).set_up(asked)
    made = json.loads((asked.work / ".qwen" / "settings.json").read_text())
    assert "hooks" not in made and made["model"] == {"name": "marker-coding-model"}


def test_the_fast_role_asks_the_fast_model(tmp_path):
    asked = call(tmp_path)
    driver(project(tmp_path), "fast").set_up(asked)
    made = json.loads((asked.work / ".qwen" / "settings.json").read_text())
    assert made["model"] == {"name": "marker-fast-model"}


def test_the_models_name_and_the_address_are_in_the_throwaway_folder_and_not_in_the_command(
        tmp_path):
    made = driver(project(tmp_path), "fast")
    assert "marker" not in " ".join(made.command(call(tmp_path)))
    assert "marker" not in made.label + made.sign_in + made.key


def test_the_session_gets_a_home_of_its_own_and_from_the_shell_only_the_local_key(tmp_path):
    asked = call(tmp_path)
    environ = {"HOME": "/home/someone", "PATH": "/usr/bin", "LANG": "C.UTF-8",
               "PWD": "/the/real/repository", "LOCAL_API_KEY": "for-the-model-server",
               "OPENAI_API_KEY": "the-persons-own", "OPENAI_BASE_URL": "https://hosted.example",
               "HTTPS_PROXY": "http://proxy.example"}
    env = driver(project(tmp_path)).environment(environ, asked)
    assert env == {"HOME": str(asked.work.parent / "home"), "LANG": "C.UTF-8",
                   "PATH": "/home/someone/.local/bin:/usr/bin",
                   "LOCAL_API_KEY": "for-the-model-server"}
    without = driver(project(tmp_path)).environment({"HOME": "/home/someone"}, asked)
    assert without["LOCAL_API_KEY"] == "none"        # a server with no key still wants a word


@pytest.mark.parametrize("printed", [
    json.dumps({"result": answer("spec"), "is_error": False}),
    json.dumps({"response": answer("spec"), "stats": {}}),
    json.dumps([{"type": "system"}, {"type": "assistant", "message": {}},
                {"type": "result", "result": answer("spec")}]),
    answer("spec"),
    "Here is the review.\n" + answer("spec"),
])
def test_the_answer_is_found_in_each_shape_qwen_code_may_print(tmp_path, printed):
    found = driver(project(tmp_path)).read_answer(call(tmp_path), reviewers.Done(0, printed, ""))
    assert answer("spec") in found
    assert json.loads(found[found.index("{"):])["validator"] == "spec"


def test_without_the_local_file_the_reviewer_is_not_ready_and_no_value_is_shown(tmp_path):
    with pytest.raises(reviewers.NotReady, match="local.env"):
        driver(tmp_path)
    root = project(tmp_path, "LOCAL_CODNG_MODEL=marker-typo\n")
    with pytest.raises(reviewers.NotReady) as error:
        driver(root)
    assert "marker" not in str(error.value)


def test_a_setup_of_another_tool_is_not_served(tmp_path):
    with pytest.raises(reviewers.Broken, match="opencode"):
        qc_review.reviewer(setups.load(ROOT)["opencode"], "coding", project(tmp_path), {})


def test_a_local_reviewer_after_a_local_builder_runs_with_no_provider_at_all(repo, tmp_path,
                                                                            capsys):
    branch(repo)
    (repo / ".factory").mkdir(exist_ok=True)
    (repo / ".factory" / "local.env").write_text(LOCAL_ENV)
    assert validate.prepare(repo, {"BASE_REF": "main", "SPEC_DIR": "docs/specs"}, "t1", None, "",
                            passing, {"FACTORY_SETUP": "qwen-code"}) == 0
    started = []

    def start(argv, cwd, env, limit):
        started.append((argv[0], sorted(env)))
        assert (Path(cwd) / "a.txt").read_text() == 'API_KEY = "abc"\n'    # the copy
        assert not (Path(cwd) / ".factory").exists()        # the local file is not in it
        assert json.loads((Path(cwd) / ".qwen" / "settings.json").read_text())["model"] == {
            "name": "marker-coding-model"}
        checker = next(name for name in CHECKERS if f"You are the {name} checker" in argv[2])
        return reviewers.Done(0, json.dumps({"result": answer(checker)}), "")

    code = cross_check.main(
        ["--root", str(repo), "--task", "t1"],
        config_file=settings(tmp_path, SECOND_REVIEWER="qwen-code", CODE_MAY_LEAVE="no"),
        gate=passing, start=start, which=on_path,
        environ={"HOME": "/home/someone", "ANTHROPIC_API_KEY": "x", "OPENAI_API_KEY": "y"})
    captured = capsys.readouterr()
    assert code == 0
    assert [name for name, _ in started] == ["qwen"] * 5          # no other program
    assert all("ANTHROPIC_API_KEY" not in names and "OPENAI_API_KEY" not in names
               for _, names in started)
    text = (repo / ".factory" / "reports" / "t1-validate.md").read_text()
    assert "- First: Qwen Code, local coding model (`qwen-code`)" in text
    assert "- Second: Qwen Code, local coding model (`qwen-code`)" in text
    assert reviewers.SAME_MODEL in text
    assert "marker" not in captured.out + captured.err + text
