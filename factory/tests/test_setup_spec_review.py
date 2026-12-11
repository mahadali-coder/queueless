"""#360: the set-up stage "Spec review in CI". Every `gh` call is answered by a stand-in; no
value of a secret is ever on a command line."""
import json
from pathlib import Path

from setup import github_steps as gs
from setup import spec_review_step as srs
from setup.new_project_path import answers, save_answer
from setup.stages import Context, run_stages
from setup.summary import summary_lines

from setup_fakes import FakeRun, ScriptedAsk, make_starter

REPO = "demo-org/demo"
URL = "https://models.example.com/v1"
NAME = "checker-large"
ALL_SECRETS = json.dumps([{"name": one} for one in srs.SECRETS])
SET = {("gh", "secret", "set"): (0, ""), ("gh", "variable", "set"): (0, "")}


def stage():
    return next(one for one in gs.github_stages() if one.title == srs.TITLE)


def context(tmp_path: Path, ask, run, lines=None) -> Context:
    return Context(root=make_starter(tmp_path), ask=ask, run=run,
                   say=(lines if lines is not None else []).append, values={"repo": REPO},
                   log=tmp_path / "setup.log")


def commands(run: FakeRun) -> list[str]:
    return [" ".join(call["command"]) for call in run.calls]


NOT_ON = {("gh", "variable", "get"): (1, "variable not found"),
          ("gh", "secret", "list"): (0, "[]")}


def test_the_stage_comes_after_the_runner_and_before_the_board():
    titles = [one.title for one in gs.github_stages()]
    assert titles.index(srs.TITLE) == titles.index("CI runner") + 1
    assert titles.index("Board") == titles.index(srs.TITLE) + 1


def test_yes_stores_the_three_secrets_on_stdin_and_turns_both_variables_on(tmp_path):
    ask = ScriptedAsk([URL, NAME])
    run = FakeRun({**NOT_ON, **SET, ("gh", "secret", "list"): (0, ALL_SECRETS)})
    ctx = context(tmp_path, ask, run)
    assert run_stages(ctx, [stage()]) == 0
    ask.finished()
    calls = {" ".join(call["command"]): call for call in run.calls}
    url = calls[f"gh secret set CHECKER_MODEL_URL --repo {REPO}"]
    name = calls[f"gh secret set CHECKER_MODEL_NAME --repo {REPO}"]
    key = calls[f"gh secret set CHECKER_MODEL_KEY --repo {REPO}"]
    assert url["stdin"] == URL and name["stdin"] == NAME
    # The key is pasted at gh's own prompt: it never passes through the set-up.
    assert key["interactive"] and key["stdin"] is None
    assert f"gh variable set SPEC_REVIEW_ENABLED --body yes --repo {REPO}" in calls
    assert f"gh variable set DRIFT_ENABLED --body yes --repo {REPO}" in calls
    assert not any(URL in words or NAME in words for words in calls)
    assert answers(ctx)["spec_review"] == "yes" and ctx.values["spec_review"] == "yes"


def test_the_review_is_asked_once_in_models_and_read_here(tmp_path):
    # #404: SPEC_REVIEW_WHERE=ci (the Models stage's answer) goes straight to the checker model;
    # no second yes/no question.
    ask = ScriptedAsk([URL, NAME])
    run = FakeRun({**NOT_ON, **SET, ("gh", "secret", "list"): (0, ALL_SECRETS)})
    lines: list[str] = []
    assert run_stages(context(tmp_path, ask, run, lines), [stage()]) == 0
    ask.finished()
    assert ask.questions[0] == srs.URL_QUESTION and srs.INTRO in lines
    assert not any("Turn on" in question for question in ask.questions)


def test_off_from_the_models_stage_sets_nothing_and_the_summary_says_how(tmp_path):
    ask = ScriptedAsk([])
    run = FakeRun(NOT_ON)
    ctx = context(tmp_path, ask, run)
    (ctx.root / ".factory").mkdir(exist_ok=True)
    (ctx.root / ".factory/config.env").write_text("SPEC_REVIEW_WHERE=off\n", encoding="utf-8")
    assert run_stages(ctx, [stage()]) == 0
    ask.finished()
    assert not any(" set " in f" {words} " for words in commands(run))
    text = "\n".join(summary_lines(ctx.values))
    assert "spec review: off for now (./factory-setup --ai)" in text.lower()


def test_a_no_from_an_older_run_is_kept_so_a_second_run_asks_nothing(tmp_path):
    ctx = context(tmp_path, ScriptedAsk([]), FakeRun(NOT_ON))
    save_answer(ctx, "spec_review", "no")
    (ctx.root / ".factory").mkdir(exist_ok=True)
    (ctx.root / ".factory/config.env").write_text("X=1\n", encoding="utf-8")
    again = Context(root=ctx.root, ask=ScriptedAsk([]), run=FakeRun(), say=[].append,
                    values={"repo": REPO}, log=ctx.log)
    assert run_stages(again, [stage()]) == 0
    assert again.values["spec_review"] == "off"
    assert "SPEC_REVIEW_WHERE=off\n" in (ctx.root / ".factory/config.env").read_text()


def test_done_when_both_variables_are_on_and_the_three_secrets_exist(tmp_path):
    run = FakeRun({("gh", "variable", "get"): (0, "yes\n"),
                   ("gh", "secret", "list"): (0, ALL_SECRETS)})
    lines: list[str] = []
    ctx = context(tmp_path, ScriptedAsk([]), run, lines)
    assert run_stages(ctx, [stage()]) == 0
    assert lines == [f"✓ {srs.TITLE} (already done)"]
    assert ctx.values["spec_review"] == "yes"
    assert "The spec review in CI and the weekly drift check are on" in \
        "\n".join(summary_lines(ctx.values))


def test_a_missing_secret_after_gh_stops_the_stage(tmp_path):
    ask = ScriptedAsk([URL, NAME])
    run = FakeRun({**NOT_ON, **SET,
                   ("gh", "secret", "list"): (0, json.dumps([{"name": "CHECKER_MODEL_URL"}]))})
    lines: list[str] = []
    ctx = context(tmp_path, ask, run, lines)
    assert run_stages(ctx, [stage()]) == 2
    assert any("CHECKER_MODEL_KEY" in line and "not stored" in line for line in lines)
    assert not any("variable set" in words for words in commands(run))
    assert "spec_review" not in answers(ctx)


def never(host):
    raise AssertionError(f"resolved {host}")


def test_the_address_follows_rule_b():
    assert srs.url_check("https://models.example.com/v1", never) is None
    assert srs.url_check("http://127.0.0.1:4000", never) is None
    assert srs.url_check("http://localhost:4000/v1", never) is None
    assert srs.url_check("http://10.1.2.3:8000/v1", never) is None
    assert srs.url_check("http://[fd00::1]:8000/v1", never) is None
    assert srs.url_check("http://8.8.8.8/v1", never) == srs.URL_RULE
    assert srs.url_check("http://172.32.0.1/v1", never) == srs.URL_RULE
    assert srs.url_check("http://models.example.com/v1", lambda host: ["93.184.216.34"]) \
        == srs.URL_RULE
    assert srs.url_check("http://models.lan/v1", lambda host: ["192.168.1.5"]) is None
    assert srs.url_check("", never) is not None
    assert srs.url_check("https://models.example.com/v1/chat/completions", never) is not None


def test_a_name_that_does_not_resolve_is_asked_again():
    def fails(host):
        raise OSError("no such host")
    assert "could not be resolved" in srs.url_check("http://models.lan/v1", fails)


def test_a_private_http_address_is_stored_with_a_warning_on_screen(tmp_path):
    private = "http://10.1.2.3:8000/v1"
    ask = ScriptedAsk([private, NAME])
    run = FakeRun({**NOT_ON, **SET, ("gh", "secret", "list"): (0, ALL_SECRETS)})
    lines: list[str] = []
    assert run_stages(context(tmp_path, ask, run, lines), [stage()]) == 0
    assert ("plain http:// to a private address: the key and the code cross the network "
            "unencrypted") in lines
    assert not any(private in line for line in lines)


def test_https_and_this_machine_print_no_warning(tmp_path):
    ask = ScriptedAsk([URL, NAME])
    run = FakeRun({**NOT_ON, **SET, ("gh", "secret", "list"): (0, ALL_SECRETS)})
    lines: list[str] = []
    assert run_stages(context(tmp_path, ask, run, lines), [stage()]) == 0
    assert not any("unencrypted" in line for line in lines)


def test_an_older_no_with_ci_written_makes_the_settings_agree(tmp_path):
    # #404, the owner's run: spec_review=no in the answers file and SPEC_REVIEW_WHERE=ci in
    # config.env. The answer wins: SPEC_REVIEW_WHERE becomes off, nothing is asked or set in CI.
    ask = ScriptedAsk([])
    run = FakeRun(NOT_ON)
    lines: list[str] = []
    ctx = context(tmp_path, ask, run)
    ctx.say = lines.append
    (ctx.root / ".factory").mkdir(exist_ok=True)
    (ctx.root / ".factory/config.env").write_text("# kept\nSPEC_REVIEW_WHERE=ci\nX=1\n",
                                                  encoding="utf-8")
    save_answer(ctx, "spec_review", "no")
    assert run_stages(ctx, [stage()]) == 0
    ask.finished()
    assert (ctx.root / ".factory/config.env").read_text() == \
        "# kept\nSPEC_REVIEW_WHERE=off\nX=1\n"
    assert srs.AGREE_OFF in lines
    assert not any(" set " in f" {words} " for words in commands(run))


def test_an_empty_address_turns_the_review_off_for_now(tmp_path):
    # #404 review M2: "In CI" chosen with no checker model yet: an empty line is the way out
    ask = ScriptedAsk([""])
    run = FakeRun(NOT_ON)
    lines: list[str] = []
    ctx = context(tmp_path, ask, run)
    ctx.say = lines.append
    (ctx.root / ".factory").mkdir(exist_ok=True)
    (ctx.root / ".factory/config.env").write_text("SPEC_REVIEW_WHERE=ci\n", encoding="utf-8")
    assert run_stages(ctx, [stage()]) == 0
    ask.finished()
    assert "An empty line: off for now" in srs.INTRO
    assert (ctx.root / ".factory/config.env").read_text() == "SPEC_REVIEW_WHERE=off\n"
    assert srs.OFF_NOW in lines
    assert not any(" set " in f" {words} " for words in commands(run))
    assert run_stages(ctx, [stage()]) == 0              # the next run: done, nothing asked


def test_the_done_check_changes_nothing(tmp_path):
    # #404 review M4: the older no is settled in the stage's work, not in its done check
    ctx = context(tmp_path, ScriptedAsk([]), FakeRun(NOT_ON))
    (ctx.root / ".factory").mkdir(exist_ok=True)
    (ctx.root / ".factory/config.env").write_text("SPEC_REVIEW_WHERE=ci\n", encoding="utf-8")
    save_answer(ctx, "spec_review", "no")
    assert stage().done(ctx) is False
    assert (ctx.root / ".factory/config.env").read_text() == "SPEC_REVIEW_WHERE=ci\n"
