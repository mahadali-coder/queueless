"""#365: the set-up stage "Models". The questions are scripted, the commands are stand-ins, and
the checker model's test call is a stand-in: no model is called and nothing is installed."""
import http.client
import urllib.error
from email.message import Message
from pathlib import Path

import pytest
from setup import machine as setup_machine
from setup import main as setup_main
from setup import models_step as ms
from setup import spec_review_step as srs
from setup.new_project_path import answers, save_answer
from setup.stages import Context, run_stages
from setup.summary import summary_lines

import ai_tool
import checker_model
import config_file
import install_machine
import machine_record
import model_profiles
import shell_path
from installer_helpers import Run, have, make_project
from setup_fakes import FakeRun, ScriptedAsk, make_starter, models_files, write

CONFIG_TEXT = "# the project's settings\nQUEUE_APPROVERS=demo-owner\n"
OWN_URL = "http://127.0.0.1:8000/v1"
KEY = "sk-checker-not-shown"
REPO = "demo-org/demo"
# The answers of each mode, as far as the checker.
# Frontier and hybrid end with where the review runs (#371): 0 is CI.
FRONTIER = [0, 0, 0]
HYBRID = [1, 0, "https://models.example.com/v1", "coder-large", "coder-small", 0]
LOCAL = [2, 0, OWN_URL, "coder-large", "coder-small"]
OWN_CHECKER = ["", "", KEY]         # full local: no hosted choice; Enter keeps the model you host


class FakeModel:
    """Stands in for checker_model.caller: records each env, answers or raises in turn."""

    def __init__(self, *outcomes: object):
        self.outcomes = list(outcomes) or ["OK"]
        self.envs: list[dict[str, str]] = []

    def __call__(self, env, resolve=None):
        self.envs.append(dict(env))

        def call(text: str) -> str:
            assert text == ms.TEST_PROMPT
            outcome = self.outcomes.pop(0) if len(self.outcomes) > 1 else self.outcomes[0]
            if isinstance(outcome, BaseException):
                raise outcome
            return str(outcome)
        return call


@pytest.fixture()
def model(monkeypatch) -> FakeModel:
    fake = FakeModel()
    monkeypatch.setattr(checker_model, "caller", fake)
    return fake


def project(tmp_path: Path) -> Path:
    root = make_starter(tmp_path)
    models_files(root)
    write(root / ".factory/config.env", CONFIG_TEXT)
    return root


def context(root: Path, ask, run=None, lines=None, **values) -> Context:
    return Context(root=root, ask=ask, run=run or FakeRun(),
                   say=(lines if lines is not None else []).append,
                   values={"home": str(root.parent / "home"), **values},
                   log=root.parent / "setup.log")


def config(root: Path) -> dict[str, str]:
    return config_file.read_config(root / ".factory/config.env")


def local_env(root: Path) -> str:
    path = root / ".factory/local.env"
    return path.read_text() if path.is_file() else ""


def run_models(tmp_path, answers_, run=None, **values):
    root = project(tmp_path)
    ask = ScriptedAsk(answers_)
    lines: list[str] = []
    ctx = context(root, ask, run, lines, **values)
    assert run_stages(ctx, [ms.models_stage()]) == 0, lines
    ask.finished()
    return root, ctx, lines


@pytest.mark.parametrize(("name", "script"), [("frontier", FRONTIER), ("hybrid", HYBRID),
                                              ("local", LOCAL + OWN_CHECKER)])
def test_each_mode_writes_its_profile_and_nothing_else(tmp_path, model, name, script):
    root, ctx, lines = run_models(tmp_path, list(script))
    have = config(root)
    assert have == {"QUEUE_APPROVERS": "demo-owner", **model_profiles.load(name, root),
                    "MODEL_PROFILE": name}
    assert (root / ".factory/config.env").read_text().startswith(CONFIG_TEXT)
    assert answers(ctx)["models"] == name
    tool = "Qwen Code" if name == "local" else "Claude Code"    # #383: the harness's tool
    assert ms.NEXT_LINE.format(tool=tool) in lines
    key_file = checker_model.key_path(Path(ctx.values["home"]))
    if name == "frontier":
        assert local_env(root) == "AI_TOOL=claude-code\n"
        assert model.envs == [] and not key_file.exists()
    if name == "hybrid":
        assert local_env(root) == ("AI_TOOL=claude-code\n"
                                   "LOCAL_BASE_URL=https://models.example.com/v1\n"
                                   "LOCAL_CODING_MODEL=coder-large\nLOCAL_FAST_MODEL=coder-small\n")
        assert model.envs == [] and not key_file.exists()
    if name == "local":
        assert local_env(root) == (f"AI_TOOL=qwen\nLOCAL_BASE_URL={OWN_URL}\n"
                                   "LOCAL_CODING_MODEL=coder-large\n"
                                   "LOCAL_FAST_MODEL=coder-small\n"
                                   f"CHECKER_MODEL_URL={OWN_URL}\nCHECKER_MODEL_NAME=coder-large\n")
        assert model.envs == [{"CHECKER_MODEL_URL": OWN_URL, "CHECKER_MODEL_NAME": "coder-large",
                               "CHECKER_MODEL_KEY": KEY}]
        assert checker_model.read_key(Path(ctx.values["home"])) == KEY
    # the gateway is Claude Code's way to the model you host (#383)
    assert (ms.GATEWAY_LINE in lines) == (name == "hybrid")


def test_the_screen_text_of_the_two_questions(tmp_path, model):
    root, ctx, _ = run_models(tmp_path, list(FRONTIER))
    ask = ScriptedAsk(list(FRONTIER))
    run_stages(context(root, ask), [ms.models_stage(again=True)])
    # a second run: the harness chosen before is the default, and the question says so (#404)
    assert ask.questions[:2] == [ms.MODE_QUESTION,
                                 ms.HARNESS_WHY.format(why=ms.WHY_BEFORE)]
    assert ms.MODES[0].startswith("Frontier only: hosted models (Claude, GPT)")
    harness = ScriptedAsk([0])
    ms._harness(context(root, harness), "frontier")
    assert harness.options[0].startswith("Claude Code")
    assert harness.options[0].endswith("(recommended)") and len(harness.options) == 3
    assert ask.questions[-1] == ms.WHERE_QUESTION and len(ask.options) == 3


def test_a_private_http_address_shows_the_warning(tmp_path, model):
    address = "http://192.168.1.5:8000/v1"
    _, _, lines = run_models(tmp_path, [*LOCAL, address, "checker-x", ""])
    assert f"Note: {checker_model.PRIVATE_WARNING}." in lines
    assert model.envs[0]["CHECKER_MODEL_URL"] == address
    assert not any(address in line for line in lines)


def test_the_key_is_read_hidden_and_never_said_logged_or_in_local_env(tmp_path, model):
    run = FakeRun()
    root, ctx, lines = run_models(tmp_path, LOCAL + OWN_CHECKER, run)
    everything = "\n".join(lines)
    assert KEY not in everything and OWN_URL not in everything
    assert KEY not in local_env(root)
    assert not ctx.log.exists() or KEY not in ctx.log.read_text()
    assert KEY not in "\n".join(f"{k}={v}" for k, v in answers(ctx).items())
    assert not any(KEY in str(call) for call in run.calls)
    assert ms.KEY_SAVED in lines
    path = checker_model.key_path(Path(ctx.values["home"]))
    assert path.stat().st_mode & 0o777 == 0o600 and path.parent.stat().st_mode & 0o777 == 0o700


def test_no_key_sends_none_and_drops_a_key_saved_before(tmp_path, model):
    home = tmp_path / "home"
    checker_model.write_key(home, "sk-old-key")
    _, _, lines = run_models(tmp_path, [*LOCAL, "", "", ""])
    assert model.envs[0]["CHECKER_MODEL_KEY"] == ""
    assert not checker_model.key_path(home).exists()
    assert ms.OLD_KEY.format(file=checker_model.KEY_FILE) in lines


def test_a_failed_test_call_asks_the_checker_again_and_hides_the_key(tmp_path, monkeypatch):
    fake = FakeModel(checker_model.ModelError(f"the server said {KEY} at {OWN_URL} is wrong"),
                     urllib.error.HTTPError("https://x", 404, "Not Found: sk-second", Message(),
                                            None),
                     urllib.error.URLError("refused"),
                     http.client.RemoteDisconnected(f"closed by {OWN_URL}"),
                     http.client.InvalidURL(f"nonnumeric port: {OWN_URL}"),
                     ValueError(f"bad address {OWN_URL}"), "OK")
    monkeypatch.setattr(checker_model, "caller", fake)
    second = "http://10.0.0.7:8000/v1"
    again = [True, second, "gpt-checker", "sk-second"]     # "Try again?" yes, another address
    root, ctx, lines = run_models(tmp_path, [*LOCAL, *OWN_CHECKER, *again * 6])
    assert len(fake.envs) == 7
    failed = [line for line in lines if line.startswith("The test call failed")]
    problems = ["the server said <hidden> at <hidden> is wrong",
                "the server answered HTTP 404 Not Found: <hidden>",
                "the server could not be reached (no answer, or the connection was refused)",
                "the server could not be reached (no answer, or the connection was refused)",
                "the server's answer was not a usable HTTP answer",
                "the address cannot be used for a call (check its form)"]
    assert failed == [ms.TEST_FAILED.format(problem=problem) for problem in problems]
    assert not any(word in line for line in lines for word in (KEY, "sk-second", OWN_URL, second))
    assert f"CHECKER_MODEL_URL={second}\n" in local_env(root)
    assert "CHECKER_MODEL_NAME=gpt-checker\n" in local_env(root)
    assert checker_model.read_key(Path(ctx.values["home"])) == "sk-second"
    assert config(root)["MODEL_PROFILE"] == "local"


def test_two_noes_after_a_failed_call_stop_and_write_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(checker_model, "caller", FakeModel(urllib.error.URLError("refused")))
    root = project(tmp_path)
    ask = ScriptedAsk([*LOCAL, *OWN_CHECKER, False, False])     # not again, not carry on
    lines: list[str] = []
    ctx = context(root, ask, lines=lines)
    assert run_stages(ctx, [ms.models_stage()]) == 2
    ask.finished()
    assert ask.questions[-2:] == [ms.TRY_AGAIN, ms.CARRY_ON]
    assert f"Stopped: {ms.GAVE_UP}" in lines and "set-up stopped" in ms.GAVE_UP
    assert "CHECKER_MODEL_URL" not in local_env(root)
    assert "MODEL_PROFILE" not in config(root)
    assert not checker_model.key_path(Path(ctx.values["home"])).exists()


def test_carrying_on_without_the_checker_writes_the_profile(tmp_path, monkeypatch):
    monkeypatch.setattr(checker_model, "caller", FakeModel(urllib.error.URLError("refused")))
    root, ctx, lines = run_models(tmp_path, [*LOCAL, *OWN_CHECKER, False, True])
    assert ms.NO_CHECKER in lines and "./factory-setup --ai" in ms.CARRY_ON
    assert config(root)["MODEL_PROFILE"] == "local"
    assert "CHECKER_MODEL_URL" not in local_env(root)
    assert not checker_model.key_path(Path(ctx.values["home"])).exists()
    assert answers(ctx)["models"] == "local"


def test_ai_alone_stops_at_the_first_no(tmp_path, monkeypatch):
    monkeypatch.setattr(checker_model, "caller", FakeModel(urllib.error.URLError("refused")))
    root = project(tmp_path)
    ask = ScriptedAsk([*LOCAL, *OWN_CHECKER, False])
    lines: list[str] = []
    assert run_stages(context(root, ask, lines=lines), [ms.models_stage(again=True)]) == 2
    ask.finished()
    assert ms.CARRY_ON not in ask.questions
    assert f"Stopped: {ms.GAVE_UP_AI}" in lines and "--ai stopped" in ms.GAVE_UP_AI
    assert "MODEL_PROFILE" not in config(root)


def test_a_key_that_cannot_be_saved_leaves_local_env_without_the_new_address(tmp_path, model,
                                                                            monkeypatch):
    def broken(home, key):
        raise OSError("disk full")
    monkeypatch.setattr(checker_model, "write_key", broken)
    root = project(tmp_path)
    write(root / ".factory/local.env", "CHECKER_MODEL_URL=https://old.example/v1\n")
    ask = ScriptedAsk([*LOCAL, *OWN_CHECKER])
    lines: list[str] = []
    assert run_stages(context(root, ask, lines=lines), [ms.models_stage()]) == 2
    assert "CHECKER_MODEL_URL=https://old.example/v1\n" in local_env(root)
    assert f"CHECKER_MODEL_URL={OWN_URL}" not in local_env(root)
    assert any(line.startswith("Stopped: the key file could not be written") for line in lines)


def test_no_key_deletes_a_key_file_that_is_a_link(tmp_path, model):
    home = tmp_path / "home"
    folder = checker_model.key_path(home).parent
    folder.mkdir(parents=True, mode=0o700)
    checker_model.key_path(home).symlink_to(tmp_path / "nowhere")      # a dangling link
    run_models(tmp_path, [*LOCAL, "", "", ""])
    assert not checker_model.key_path(home).is_symlink()
    assert not checker_model.key_path(home).exists()


def test_a_missing_harness_is_installed_after_a_yes(tmp_path, model, monkeypatch):
    seen: list[str] = []
    monkeypatch.setattr(ms, "which", lambda program: seen.append(program))
    run = FakeRun({("./install.sh",): (0, "")})
    run_models(tmp_path, [0, 1, True, 0], run)     # Codex, install it, CI
    assert seen[-1] == "codex" and seen[:-1] == list(ms.PROGRAMS)   # the PATH default (#404)
    installs = [(call["command"], call["interactive"]) for call in run.calls
                if call["command"][0] == "./install.sh"]
    assert installs == [(["./install.sh", "--setup", "codex", "--no-check"], True)]


def test_set_ups_harness_install_gets_the_persons_path_and_adds_the_line_432(
        tmp_path, model, monkeypatch):
    """Review M1: the harness install (Claude Code there already, Codex picked) hands
    ./install.sh the PATH from before ./factory-setup, so the installer adds the PATH line."""
    monkeypatch.setattr(ms, "which", lambda program: None)
    monkeypatch.setattr(setup_machine, "SHELL_PATH", {"path": "/usr/bin:/bin"})
    installer = Run(tmp_path / "installer", make_project(tmp_path / "installer"))
    (installer.tmp_path / "home").mkdir()
    have(installer.tmp_path, "make", "gh", "uv", "scanner")
    plain = FakeRun({("./install.sh",): (0, "")})

    def run(command, cwd, **kw):
        if command[0] == "./install.sh":        # the real installer, with the env set-up gave
            env = kw["env"]
            installer.environ.update(SHELL="/bin/zsh", **{
                install_machine.ORIGINAL_PATH: env[install_machine.ORIGINAL_PATH]})
            assert installer.install(*command[1:]) == 0
        return plain(command, cwd, **kw)
    run_models(tmp_path, [0, 1, True, 0], run)     # Codex, install it, CI
    zshrc = installer.tmp_path / "home" / ".zshrc"
    assert zshrc.read_text() == shell_path.MARKED + "\n"


def test_values_the_install_wrote_are_not_asked_again(tmp_path, model, monkeypatch):
    monkeypatch.setattr(ms, "which", lambda program: None)
    root = project(tmp_path)
    plain = FakeRun({("./install.sh",): (0, "")})

    def run(command, cwd, **kw):
        if command[0] == "./install.sh":      # a local setup's own questions write the file
            write(root / ".factory/local.env", f"LOCAL_BASE_URL={OWN_URL}\n"
                  "LOCAL_CODING_MODEL=coder-large\nLOCAL_FAST_MODEL=coder-small\n")
        return plain(command, cwd, **kw)
    ask = ScriptedAsk([1, 1, True, 0])    # hybrid, Qwen Code, install it, CI
    assert run_stages(context(root, ask, run), [ms.models_stage()]) == 0
    ask.finished()
    assert ms.LOCAL_URL_QUESTION not in " ".join(ask.questions)
    assert f"LOCAL_BASE_URL={OWN_URL}\n" in local_env(root)


def test_a_missing_harness_left_for_later_says_how(tmp_path, model, monkeypatch):
    monkeypatch.setattr(ms, "which", lambda program: None)
    run = FakeRun()
    _, _, lines = run_models(tmp_path, [0, 0, False, 0], run)
    assert ms.NOT_INSTALLED.format(tool="Claude Code", key="claude-code") in lines
    assert not any(call["command"][0] == "./install.sh" for call in run.calls)


def test_local_env_keeps_its_other_lines(tmp_path, model):
    root = project(tmp_path)
    write(root / ".factory/local.env", "# mine\nGATEWAY_PORT=4100\nLOCAL_BASE_URL=http://old/v1\n")
    ask = ScriptedAsk([1, 0, "", "coder-large", "coder-small", 0])    # Enter keeps the URL
    assert run_stages(context(root, ask), [ms.models_stage()]) == 0
    ask.finished()
    assert local_env(root) == ("# mine\nGATEWAY_PORT=4100\nLOCAL_BASE_URL=http://old/v1\n"
                               "AI_TOOL=claude-code\nLOCAL_CODING_MODEL=coder-large\nLOCAL_FAST_MODEL=coder-small\n")
    assert ask.questions[2].endswith(ms.KEEP) and not ask.questions[3].endswith(ms.KEEP)


def test_set_local_never_takes_a_key(tmp_path):
    with pytest.raises(ValueError, match="looks like a key"):
        ms.set_local(tmp_path, {"CHECKER_MODEL_KEY": KEY})
    assert not (tmp_path / ".factory/local.env").exists()


def test_a_second_run_is_done_and_the_summary_names_the_mode(tmp_path, model):
    root, ctx, _ = run_models(tmp_path, LOCAL + OWN_CHECKER)
    lines: list[str] = []
    again = context(root, ScriptedAsk([]), lines=lines)
    assert run_stages(again, [ms.models_stage()]) == 0
    assert lines == ["✓ Models (already done)"]
    text = "\n".join(summary_lines(again.values))
    # Qwen Code reaches the model you host by its own settings: no gateway (#383)
    assert ("Models: Full local; make next builds on your hosted model (coding); spec review "
            "on this machine.") in text


def test_a_profile_preset_in_config_still_asks(tmp_path, model):
    """The starter's own config.env may name a profile: a new project is still asked."""
    root = project(tmp_path)
    write(root / ".factory/config.env", CONFIG_TEXT + "MODEL_PROFILE=frontier\n")
    ask = ScriptedAsk(list(FRONTIER))
    assert run_stages(context(root, ask), [ms.models_stage()]) == 0
    ask.finished()


def test_local_mode_leaves_the_ci_spec_review_stage_doing_nothing(tmp_path, model):
    root, _, _ = run_models(tmp_path, LOCAL + OWN_CHECKER)
    run = FakeRun({("gh", "variable", "get"): (1, "variable not found")})
    ask = ScriptedAsk([])
    lines: list[str] = []
    ctx = context(root, ask, run, lines, repo=REPO)
    assert run_stages(ctx, [srs.spec_review_stage()]) == 0
    ask.finished()
    assert lines == [f"✓ {srs.TITLE} (already done)"]
    assert not any(call["command"][:3] in (["gh", "variable", "set"], ["gh", "secret", "set"])
                   for call in run.calls)
    text = "\n".join(summary_lines(ctx.values))
    assert "the spec review in CI (" not in text


def test_machine_with_ci_switches_on_offers_the_delete_lines(tmp_path, model):
    root, _, _ = run_models(tmp_path, LOCAL + OWN_CHECKER)
    run = FakeRun({("gh", "variable", "get"): (0, "yes\n"), ("gh", "variable", "delete"): (0, "")})
    ask = ScriptedAsk([True])
    lines: list[str] = []
    assert run_stages(context(root, ask, run, lines, repo=REPO), [srs.spec_review_stage()]) == 0
    ask.finished()
    assert f"  gh variable delete SPEC_REVIEW_ENABLED --repo {REPO}" in lines
    assert f"  gh variable delete DRIFT_ENABLED --repo {REPO}" in lines
    deleted = [call["command"] for call in run.calls if call["command"][:3] == ["gh", "variable",
                                                                                "delete"]]
    assert deleted == [["gh", "variable", "delete", name, "--repo", REPO] for name in srs.VARIABLES]


def test_machine_with_ci_switches_on_and_a_no_runs_nothing(tmp_path, model):
    root, _, _ = run_models(tmp_path, LOCAL + OWN_CHECKER)
    run = FakeRun({("gh", "variable", "get"): (0, "yes\n")})
    ask = ScriptedAsk([False])
    lines: list[str] = []
    assert run_stages(context(root, ask, run, lines, repo=REPO), [srs.spec_review_stage()]) == 0
    assert not any(call["command"][2:3] == ["delete"] for call in run.calls)
    assert "Run them yourself: until then CI reviews too." in lines


def test_ai_runs_the_models_stage_alone_and_asks_again(tmp_path, model, monkeypatch):
    seen = []
    monkeypatch.setattr(setup_main, "run_stages", lambda ctx, stages: seen.extend(stages) or 0)
    assert setup_main.main(["--ai"], ask=ScriptedAsk([]), run=FakeRun()) == 0
    assert [one.title for one in seen] == [ms.TITLE]
    root, ctx, _ = run_models(tmp_path, list(FRONTIER))
    assert seen[0].done(ctx) is False           # done before, and still asked
    ask = ScriptedAsk([*HYBRID, True])         # yes: write the lines that change
    lines: list[str] = []
    assert run_stages(context(root, ask, lines=lines), [ms.models_stage(again=True)]) == 0
    ask.finished()
    assert config(root)["MODEL_PROFILE"] == "hybrid"
    assert ms.SHARED.format(profile="hybrid", config=ms.CONFIG) in lines
    assert ask.questions[-1] == ms.WRITE_QUESTION


def test_a_no_to_the_changed_lines_keeps_config_env(tmp_path, model):
    root, _, _ = run_models(tmp_path, list(FRONTIER))
    before = (root / ".factory/config.env").read_text()
    ask = ScriptedAsk([*HYBRID, False])
    lines: list[str] = []
    ctx = context(root, ask, lines=lines)
    assert run_stages(ctx, [ms.models_stage(again=True)]) == 0
    ask.finished()
    assert (root / ".factory/config.env").read_text() == before
    assert ms.KEPT.format(config=ms.CONFIG, profile="hybrid") in lines
    assert answers(ctx)["models"] == "frontier"
    shown = [line for line in lines if line.startswith("  ")]
    assert shown and all("(not set)" not in line for line in shown)


def test_the_models_stage_takes_the_place_of_the_ai_tool_note():
    from setup.new_project_path import new_project_stages
    titles = [one.title for one in new_project_stages("demo")]
    assert titles[-1] == ms.TITLE and "AI tool" not in titles


# --- #371: full local keeps the checker local; frontier and hybrid choose where it runs --------

PUBLIC = "https://203.0.113.5/v1"       # a public address (an IP: nothing is looked up)


def test_full_local_offers_no_hosted_checker(tmp_path, model):
    root = project(tmp_path)
    ask = ScriptedAsk([*LOCAL, *OWN_CHECKER])
    lines: list[str] = []
    assert run_stages(context(root, ask, lines=lines), [ms.models_stage()]) == 0
    ask.finished()
    assert ms.CHECKER_QUESTION not in ask.questions
    assert not any("openai" in option.lower() or "openrouter" in option.lower()
                   for option in ask.options)
    assert ms.LOCAL_CHECKER in lines and ms.LEAVES_NOTE not in lines


def test_full_local_asks_before_using_a_hosted_address(tmp_path, model):
    root = project(tmp_path)
    ask = ScriptedAsk([*LOCAL, PUBLIC, True, "checker-x", ""])      # yes: use it anyway
    lines: list[str] = []
    assert run_stages(context(root, ask, lines=lines), [ms.models_stage()]) == 0
    ask.finished()
    assert ms.LEAVES_NOTE in lines and ms.USE_ANYWAY in ask.questions
    assert model.envs[0]["CHECKER_MODEL_URL"] == PUBLIC
    assert not any(PUBLIC in line for line in lines)


def test_full_local_a_no_to_a_hosted_address_asks_the_address_again(tmp_path, model):
    root = project(tmp_path)
    ask = ScriptedAsk([*LOCAL, PUBLIC, False, *OWN_CHECKER])        # no, then the own model
    lines: list[str] = []
    assert run_stages(context(root, ask, lines=lines), [ms.models_stage()]) == 0
    ask.finished()
    addresses = [one for one in ask.questions if one.startswith(srs.URL_QUESTION)]
    assert len(addresses) == 2
    assert [env["CHECKER_MODEL_URL"] for env in model.envs] == [OWN_URL]
    assert f"CHECKER_MODEL_URL={OWN_URL}\n" in local_env(root)


def test_the_cron_line_escapes_percent_and_quotes_the_folder(tmp_path):
    folder = tmp_path / "my 100% project"
    folder.mkdir()
    line = ms.cron_line(folder)
    assert "100\\%" in line and "100%" not in line.replace("\\%", "")
    assert line.count("'") == 2 and "make drift" in line


@pytest.mark.parametrize("script", [FRONTIER, HYBRID])
def test_frontier_and_hybrid_ask_where_the_review_runs_ci_first(tmp_path, model, script):
    root, _, _ = run_models(tmp_path, list(script))
    assert config(root)["SPEC_REVIEW_WHERE"] == "ci"
    assert [value for _, value in ms.WHERES] == ["ci", "machine", "off"]
    assert "recommended" in ms.WHERES[0][0]


def test_frontier_on_this_machine_asks_the_checker_and_writes_machine_after_the_yes(tmp_path,
                                                                                   model):
    script = [0, 0, 1, 0, "gpt-checker", KEY]  # this machine, OpenAI; a new project: no question
    root = project(tmp_path)
    ask = ScriptedAsk(script)
    lines: list[str] = []
    ctx = context(root, ask, lines=lines)
    assert run_stages(ctx, [ms.models_stage()]) == 0
    ask.finished()
    assert ms.CHECKER_QUESTION in ask.questions and ms.WRITE_QUESTION not in ask.questions
    assert "  SPEC_REVIEW_WHERE: (not set) -> machine" in lines
    assert config(root)["SPEC_REVIEW_WHERE"] == "machine"
    assert config(root)["MODEL_PROFILE"] == "frontier"
    assert "CHECKER_MODEL_URL=https://api.openai.com/v1\n" in local_env(root)
    assert ctx.values["review_where"] == "machine"
    assert ms.CRON in lines
    assert ms.CRON_LINE.format(folder=str(root.resolve())) in lines and "make drift" in ms.CRON_LINE


def test_a_no_to_the_shared_lines_keeps_the_review_in_ci(tmp_path, model):
    # ./factory-setup --ai asks before it changes the shared file (a new project does not)
    root = project(tmp_path)
    ask = ScriptedAsk([0, 0, 1, 0, "gpt-checker", KEY, False])
    lines: list[str] = []
    assert run_stages(context(root, ask, lines=lines), [ms.models_stage(again=True)]) == 0
    ask.finished()
    assert "SPEC_REVIEW_WHERE" not in config(root) and "MODEL_PROFILE" not in config(root)
    assert ms.KEPT.format(config=ms.CONFIG, profile="frontier") in lines
    assert ms.CRON not in lines


def test_hybrid_on_this_machine_refuses_the_ci_switches_while_on(tmp_path, model):
    run = FakeRun({("gh", "variable", "get"): (0, "yes\n")})
    root = project(tmp_path)
    script = [*HYBRID[:-1], 1, 2, "", "", "", False]  # machine, own model, keep CI
    ask = ScriptedAsk(script)
    lines: list[str] = []
    assert run_stages(context(root, ask, run, lines, repo=REPO), [ms.models_stage()]) == 0
    ask.finished()
    assert config(root)["SPEC_REVIEW_WHERE"] == "machine"
    assert f"  gh variable delete SPEC_REVIEW_ENABLED --repo {REPO}" in lines
    assert "Run them yourself: until then CI reviews too." in lines


def test_off_writes_off_and_asks_no_checker(tmp_path, model):
    root, ctx, lines = run_models(tmp_path, [0, 0, 2])
    assert config(root)["SPEC_REVIEW_WHERE"] == "off"
    assert model.envs == [] and ms.CRON not in lines
    assert ctx.values["review_where"] == "off"


def test_ai_offers_the_where_set_before(tmp_path, model):
    root, _, _ = run_models(tmp_path, [0, 0, 2])     # off
    seen: list[int] = []

    class Remember(ScriptedAsk):
        def choose(self, question, options, default):
            if question == ms.WHERE_QUESTION:
                seen.append(default)
            return super().choose(question, options, default)
    ask = Remember([0, 0, 2])
    assert run_stages(context(root, ask), [ms.models_stage(again=True)]) == 0
    ask.finished()
    assert seen == [2]


# --- #383: the person's AI tool -----------------------------------------------------------------


def test_a_codex_person_is_never_asked_about_claude_code(tmp_path, model):
    # frontier, Codex, "not signed in yet", CI
    run = FakeRun({("codex", "login", "status"): (1, "Not logged in\n")})
    root, ctx, lines = run_models(tmp_path, [0, 1, False, 0], run)
    ask_text = " ".join(lines)
    assert "AI_TOOL=codex\n" in local_env(root)
    assert ai_tool.chosen(root, {}) == "codex"
    assert ai_tool.sign_in_later(ai_tool.TOOLS["codex"]) in lines
    assert "Claude" not in ask_text and "/login" not in ask_text
    assert ms.NEXT_LINE.format(tool="Codex") in lines
    assert ms.GATEWAY_LINE not in lines
    summary = "\n".join(summary_lines({**ctx.values, "repo": REPO, "name": "demo"}))
    assert "codex login" in summary and "/login" not in summary and "claude" not in summary


def test_the_sign_in_question_is_the_tools_own(tmp_path, model):
    root = project(tmp_path)
    ask = ScriptedAsk([0, 2, True, 0])          # frontier, OpenCode, signed in, CI
    assert run_stages(context(root, ask), [ms.models_stage()]) == 0
    ask.finished()
    assert ask.questions[2] == ai_tool.sign_in_question(ai_tool.TOOLS["opencode"])
    assert "AI_TOOL=opencode\n" in local_env(root)


def test_claude_code_not_signed_in_gets_its_own_instruction(tmp_path, model):
    run = FakeRun({("claude", "auth", "status"): [(1, ""), (0, "")]})
    root = project(tmp_path)
    ask = ScriptedAsk([0, 0, True, 0])
    lines: list[str] = []
    assert run_stages(context(root, ask, run, lines), [ms.models_stage()]) == 0
    assert ask.questions[2] == ms.SIGN_IN_QUESTION == "Are you signed in to Claude Code?"
    assert "To sign in to Claude Code: in another terminal run claude, then type /login." in lines
    assert "AI_TOOL=claude-code\n" in local_env(root)


def test_hybrid_plans_with_claude_code_whatever_the_harness(tmp_path, model):
    # Hybrid: a frontier model (the profile's Claude Code models) plans, so make next starts
    # Claude Code; the Qwen Code harness is for the sessions the person starts.
    root, _, lines = run_models(tmp_path, [1, 1, "https://models.example.com/v1",
                                           "coder-large", "coder-small", 0])
    assert "AI_TOOL=claude-code\n" in local_env(root)
    assert ms.HYBRID_LINE.format(tool="Qwen Code") in lines
    assert ms.GATEWAY_LINE in lines


def test_full_local_qwen_starts_qwen_with_no_sign_in_and_no_gateway(tmp_path, model):
    root, _, lines = run_models(tmp_path, LOCAL + OWN_CHECKER)
    assert local_env(root).startswith("AI_TOOL=qwen\n")
    assert ms.NEXT_LINE.format(tool="Qwen Code") in lines and ms.GATEWAY_LINE not in lines


def test_the_harness_offered_first_is_the_one_install_sh_installed(tmp_path, model):
    root = project(tmp_path)
    machine_record.save(root, machine_record.Record(setups=("codex",)))
    harness = ScriptedAsk([1])
    defaults: list[int] = []
    original = harness.choose

    def choose(question, options, default):
        defaults.append(default)
        return original(question, options, default)
    harness.choose = choose         # type: ignore[method-assign]
    ms._harness(context(root, harness), "frontier")
    assert defaults == [1]          # Codex, from .factory/machine.json


# --- #404: the sign-in is checked, the harness default, the review asked once -------------------


def test_a_signed_in_tool_is_not_asked_about(tmp_path, model):
    # frontier, Claude Code, the review: no sign-in question, as `claude auth status` says yes
    run = FakeRun({("claude", "auth", "status"): (0, '{"loggedIn": true}\n')})
    root = project(tmp_path)
    ask = ScriptedAsk([0, 0, 0])
    lines: list[str] = []
    ctx = context(root, ask, run, lines)
    assert run_stages(ctx, [ms.models_stage()]) == 0
    ask.finished()
    assert not any("signed in" in question.lower() for question in ask.questions)
    assert ["claude", "auth", "status"] in [call["command"] for call in run.calls]
    assert "sign_in" not in ctx.values and "You are signed in to Claude Code." in lines


def test_codex_not_signed_in_gets_the_instruction_on_its_own_line_then_the_question(
        tmp_path, model):
    run = FakeRun({("codex", "login", "status"): [(1, "Not logged in\n"), (0, "Logged in\n")]})
    root = project(tmp_path)
    ask = ScriptedAsk([0, 1, True, 0])      # frontier, Codex, signed in now, the review
    lines: list[str] = []
    ctx = context(root, ask, run, lines)
    assert run_stages(ctx, [ms.models_stage()]) == 0
    ask.finished()
    codex = ai_tool.TOOLS["codex"]
    assert ai_tool.sign_in_line(codex) in lines
    assert ask.questions[2] == ai_tool.sign_in_question(codex)
    assert "codex login" not in ask.questions[2]        # the instruction is not in the question
    assert "sign_in" not in ctx.values


def test_a_yes_that_the_check_does_not_confirm_is_named_in_the_summary(tmp_path, model):
    run = FakeRun({("codex", "login", "status"): (1, "Not logged in\n")})
    root = project(tmp_path)
    ask = ScriptedAsk([0, 1, True, 0])
    lines: list[str] = []
    ctx = context(root, ask, run, lines)
    assert run_stages(ctx, [ms.models_stage()]) == 0
    assert ctx.values["sign_in"] == "later"
    assert ai_tool.sign_in_later(ai_tool.TOOLS["codex"]) in lines


def test_the_harness_offered_first_is_the_setup_install_sh_ran_last(tmp_path, model):
    # The owner's run: ./install.sh, then ./install.sh --setup codex; Codex is offered first.
    root = project(tmp_path)
    machine_record.save(root, machine_record.Record(setups=("claude-code", "codex")))
    defaults: list[int] = []

    class Remember(ScriptedAsk):
        def choose(self, question, options, default):
            defaults.append(default)
            return super().choose(question, options, default)
    ms._harness(context(root, Remember([1])), "frontier")
    assert defaults == [1]


def test_the_review_is_off_for_now_by_default_without_a_checker(tmp_path, model):
    seen: list[int] = []

    class Remember(ScriptedAsk):
        def choose(self, question, options, default):
            if question == ms.WHERE_QUESTION:
                seen.append(default)
            return super().choose(question, options, default)
    root = project(tmp_path)
    ask = Remember([0, 0, 2])
    ctx = context(root, ask)
    assert run_stages(ctx, [ms.models_stage()]) == 0
    ask.finished()
    assert seen == [2] and "off for now" in ms.WHERES[2][0]
    assert config(root)["SPEC_REVIEW_WHERE"] == "off"
    assert ms.WRITE_QUESTION not in ask.questions      # a new project: its own file, no question


# --- #404, the owner's run of 17 Nov: no AI_TOOL, no machine record, only Codex on PATH ---------

class Remember(ScriptedAsk):
    def __init__(self, answers_):
        super().__init__(answers_)
        self.defaults: list[tuple[str, int]] = []

    def choose(self, question, options, default):
        self.defaults.append((question, default))
        return super().choose(question, options, default)


def test_the_one_ai_tool_on_path_is_the_harness_default_and_the_question_says_why(
        tmp_path, model, monkeypatch):
    root = project(tmp_path)
    assert not (root / ".factory/machine.json").exists() and "AI_TOOL" not in local_env(root)
    monkeypatch.setattr(ms, "which", lambda program: "/usr/bin/codex" if program == "codex"
                        else None)
    ask = Remember([1])
    ms._harness(context(root, ask), "frontier")
    ask.finished()
    question, default = ask.defaults[0]
    assert ask.options[default].startswith("Codex")
    assert question == ms.HARNESS_WHY.format(why=ms.WHY_ON_PATH.format(program="codex"))
    assert "the only AI tool found on this machine" in question


def test_two_ai_tools_on_path_give_no_path_default(tmp_path, model):
    root = project(tmp_path)          # conftest: every program is on PATH
    ask = Remember([0])
    ms._harness(context(root, ask), "frontier")
    assert ask.defaults == [(ms.HARNESS_QUESTION, 0)]


def test_ai_tool_in_local_env_comes_before_the_machine_record(tmp_path, model):
    root = project(tmp_path)
    machine_record.save(root, machine_record.Record(setups=("claude-code",)))
    write(root / ".factory/local.env", "AI_TOOL=codex\n")
    ask = Remember([1])
    ms._harness(context(root, ask), "frontier")
    question, default = ask.defaults[0]
    assert ask.options[default].startswith("Codex")
    assert ms.WHY_AI_TOOL in question


def test_the_machine_record_default_says_why(tmp_path, model):
    root = project(tmp_path)
    machine_record.save(root, machine_record.Record(setups=("codex",)))
    ask = Remember([1])
    ms._harness(context(root, ask), "frontier")
    assert ask.defaults == [(ms.HARNESS_WHY.format(why=ms.WHY_INSTALLED), 1)]


def test_choosing_ci_again_clears_an_older_no_so_the_settings_agree(tmp_path, model):
    # The owner's run: spec_review=no in the answers file and SPEC_REVIEW_WHERE=ci. A later
    # choice of CI in Models replaces the older no, so the CI stage does not turn it off again.
    root = project(tmp_path)
    ask = ScriptedAsk([0, 0, 0])            # frontier, Claude Code, in CI
    ctx = context(root, ask)
    save_answer(ctx, "spec_review", "no")
    ms.models_stage(again=True).do(ctx)
    ask.finished()
    assert model_profiles.where(config(root)) == "ci"
    assert answers(ctx).get("spec_review") != "no"


def test_the_sign_in_check_is_quiet_and_has_a_timeout(tmp_path, model):
    # #404 review M3: the check's output names the account: not logged; a hanging CLI is cut off
    run = FakeRun()
    run_models(tmp_path, list(FRONTIER), run)
    checks = [call for call in run.calls if call["command"] == ["claude", "auth", "status"]]
    assert checks and all(call["quiet"] and call["timeout"] == ms.SIGN_IN_TIMEOUT
                          for call in checks)
