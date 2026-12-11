"""#347: the judge of the spec review and the person-only override."""
import json
import re

import pytest

import spec_review_judge as sj
from spec_review_judge import judge, overrides

APPROVERS, AGENT, PUSHED = {"owner"}, "factory-bot", "2026-11-10T01:00:00Z"


def c(author, body, created="2026-11-10T02:00:00Z", updated=None):
    return {"author": author, "body": body, "created_at": created,
            "updated_at": updated or created}


def high(checker):
    return {"checker": checker, "severity": "high", "file": "a.md", "line": 1,
            "issue": "wrong", "evidence": "x"}


def review(findings=(), spec_change="ok", state="reviewed", note="", head="abc"):
    return {"head": head, "findings": list(findings), "spec_change": spec_change,
            "state": state, "note": note}


def run(rev, comments=(), **kw):
    return judge(rev, list(comments), APPROVERS, AGENT, PUSHED, **kw)


def test_clean_review_is_success():
    assert run(review())[0] == "success"


def test_high_finding_fails():
    state, text = run(review(findings=[high("spec")]))
    assert state == "failure" and "spec" in text


def test_medium_fails_low_warns():
    assert run(review(findings=[{**high("x"), "severity": "medium"}]))[0] == "failure"
    state, text = run(review(findings=[{**high("x"), "severity": "low"}]))
    assert state == "success" and "warning" in text


def test_unknown_severity_counts_as_high():
    assert run(review(findings=[{**high("x"), "severity": "weird"}]))[0] == "failure"


def test_missing_spec_change_fails():
    assert run(review(spec_change="missing"))[0] == "failure"


def test_approver_override_after_push_passes_and_names_who():
    o = [c("owner", "I approve the override: the guide sentence is still true")]
    state, text = run(review(findings=[high("docs")]), o)
    assert state == "success" and "overridden" in text and "owner" in text


def test_override_before_push_does_not_count():
    o = [c("owner", "I approve the override: x", created="2026-11-10T00:59:00Z")]
    assert run(review(findings=[high("docs")]), o)[0] == "failure"


def test_times_are_compared_as_times():
    early = [c("owner", "I approve the override: x", created="2026-11-10T02:30:00+02:00")]
    late = [c("owner", "I approve the override: x", created="2026-11-10T03:30:00+02:00")]
    assert overrides(early, APPROVERS, AGENT, PUSHED) == []          # 00:30Z, before the push
    assert len(overrides(late, APPROVERS, AGENT, PUSHED)) == 1       # 01:30Z


def test_edited_override_does_not_count():
    o = [c("owner", "I approve the override: x", updated="2026-11-10T03:00:00Z")]
    assert overrides(o, APPROVERS, AGENT, PUSHED) == []


def test_agent_or_stranger_cannot_override():
    o = [c("factory-bot", "I approve the override: x"), c("someone", "I approve the override: x")]
    assert overrides(o, {"owner", "factory-bot"}, AGENT, PUSHED) == []


def test_empty_reason_or_not_first_line_does_not_count():
    assert overrides([c("owner", "I approve the override:  ")], APPROVERS, AGENT, PUSHED) == []
    assert overrides([c("owner", "hi\nI approve the override: x")], APPROVERS, AGENT, PUSHED) == []


def test_no_review_yet_is_pending():
    assert judge(None, [], APPROVERS, AGENT, PUSHED)[0] == "pending"


def test_other_head_is_pending():
    state, text = run(review(head="old"), head="new")
    assert state == "pending" and "no review for this commit yet" in text


@pytest.mark.parametrize("bad", [{"state": "weird"}, {"findings": "x"}, {"spec_change": 3},
                                 {"head": None}])
def test_unreadable_review_fails(bad):
    assert run({**review(), **bad})[0] == "failure"


def test_missing_field_fails():
    rev = review()
    del rev["findings"]
    assert run(rev)[0] == "failure"


def test_too_large_fails_says_so_and_override_covers():
    state, text = run(review(state="too_large", note="the change is big"))
    assert state == "failure" and "too large to review" in text
    o = [c("owner", "I approve the override: split later")]
    assert run(review(state="too_large"), o)[0] == "success"


def test_cannot_run_fails_bot_deps_passes():
    assert run(review(state="cannot_run", note="no key"))[:2] == ("failure", "no key")
    assert run(review(state="bot_deps_only", note="bot only")) == ("success", "bot only")


def test_description_is_at_most_140():
    long = {**high("x"), "issue": "y" * 500}
    assert len(run(review(findings=[long]))[1]) <= 140


def test_main_prints_state_and_reads_env(tmp_path, capsys):
    (tmp_path / "r.json").write_text(json.dumps(review(findings=[high("docs")])))
    (tmp_path / "c.json").write_text(json.dumps([c("owner", "I approve the override: ok")]))
    argv = [str(tmp_path / "r.json"), "--comments", str(tmp_path / "c.json"),
            "--pushed-at", PUSHED, "--head", "abc"]
    env = {"QUEUE_APPROVERS": "owner, other", "AGENT_LOGIN": AGENT}
    assert sj.main(argv, env) == 0
    assert json.loads(capsys.readouterr().out)["state"] == "success"


@pytest.mark.parametrize("change", ["Missing", "no-change:", "no-change:   ", "ok ", "",
                                    "nochange:x"])
def test_unknown_spec_change_fails(change):
    assert run(review(spec_change=change))[0] == "failure"


def test_no_change_with_a_reason_passes():
    assert run(review(spec_change="no-change: typo fix"))[0] == "success"


def test_main_fails_when_the_review_cannot_be_read(tmp_path, capsys):
    env = {"QUEUE_APPROVERS": "owner", "AGENT_LOGIN": AGENT}
    (tmp_path / "list.json").write_text("[1]")
    (tmp_path / "bad.json").write_text("{nope")
    for name in ("missing.json", "list.json", "bad.json"):
        assert sj.main([str(tmp_path / name), "--pushed-at", PUSHED], env) == 0
        out = json.loads(capsys.readouterr().out)
        assert out == {"state": "failure", "description": "review could not be read"}
    assert sj.main(["--pushed-at", PUSHED], env) == 0           # no path given: pending
    assert json.loads(capsys.readouterr().out)["state"] == "pending"


def test_a_fork_fails_and_an_approver_can_override_it():
    state, text = run(review(), fork=True)
    assert (state, text) == ("failure",
                             "cannot review a fork PR: a person reviews it before merging")
    assert run(None, fork=True)[0] == "failure"
    state, text = run(None, [c("owner", "I approve the override: read it")], fork=True)
    assert state == "success" and text.startswith("overridden by owner: cannot review a fork")


def test_main_reads_the_approvers_from_the_config_file_not_the_env(tmp_path, capsys):
    (tmp_path / "r.json").write_text(json.dumps(review(findings=[high("docs")])))
    (tmp_path / "c.json").write_text(json.dumps([c("owner", "I approve the override: ok")]))
    config = tmp_path / "config.env"
    config.write_text("QUEUE_APPROVERS=owner other\nAGENT_LOGIN=factory-bot\n")
    argv = [str(tmp_path / "r.json"), "--comments", str(tmp_path / "c.json"),
            "--pushed-at", PUSHED, "--head", "abc"]
    env = {"QUEUE_APPROVERS": "", "AGENT_LOGIN": ""}
    assert sj.main([*argv, "--config", str(config)], env) == 0
    assert json.loads(capsys.readouterr().out)["state"] == "success"
    config.write_text("QUEUE_APPROVERS=owner\nAGENT_LOGIN=owner\n")    # the agent never approves
    assert sj.main([*argv, "--config", str(config)], {"QUEUE_APPROVERS": "owner"}) == 0
    assert json.loads(capsys.readouterr().out)["state"] == "failure"
    assert sj.main([*argv, "--config", str(tmp_path / "none.env")],
                   {"QUEUE_APPROVERS": "owner"}) == 0           # a missing file: no approver
    assert json.loads(capsys.readouterr().out)["state"] == "failure"


def test_main_writes_the_summary_with_the_override_used(tmp_path, capsys):
    (tmp_path / "r.json").write_text(json.dumps(review(findings=[high("docs")])))
    (tmp_path / "c.json").write_text(json.dumps(
        [c("owner", "I approve the override: [see](http://x) <b>ok</b>\nmore")]))
    summary = tmp_path / "summary.md"
    summary.write_text("before\n")
    argv = [str(tmp_path / "r.json"), "--comments", str(tmp_path / "c.json"),
            "--pushed-at", PUSHED, "--head", "abc", "--summary", str(summary)]
    assert sj.main(argv, {"QUEUE_APPROVERS": "owner", "AGENT_LOGIN": AGENT}) == 0
    out = json.loads(capsys.readouterr().out)
    text = summary.read_text()
    assert text.startswith("before\n\n## factory/spec-review\n")
    assert f"state: {out['state']}" in text and "Override used" in text
    assert "owner" in text and "2026-11-10T02:00:00Z" in text
    assert "<b>" not in text and "](" not in text and "more" not in text
    summary.write_text("")
    (tmp_path / "c.json").write_text("[]")
    assert sj.main(argv, {"QUEUE_APPROVERS": "owner", "AGENT_LOGIN": AGENT}) == 0
    capsys.readouterr()
    assert "Override" not in summary.read_text() and "failure" in summary.read_text()


def test_a_review_of_another_pull_request_or_base_is_pending():
    # Fix round 1, C1: a review is bound to its PR number and base branch.
    bound = {**review(), "pr": 7, "base_ref": "main"}
    assert run(bound, pr=7, base_ref="main") == ("success", "spec review passed")
    assert run(bound, pr=8, base_ref="main")[0] == "pending"
    assert run(bound, pr=7, base_ref="release")[0] == "pending"
    assert run(review(), pr=7, base_ref="main")[0] == "pending"        # an unbound review
    with pytest.raises(TypeError):
        judge(bound, [], APPROVERS, AGENT, PUSHED, "abc", 7)          # keyword-only


def test_an_edited_spec_review_workflow_fails_and_an_override_covers_it():
    # Fix round 1, I1.
    state, text = run(review(), workflow_edited=True)
    assert (state, text) == ("failure", "the change edits spec-review.yml: a person reviews or "
                                        "approves an override")
    state, text = run(review(), [c("owner", "I approve the override: seen")],
                      workflow_edited=True)
    assert state == "success" and text.startswith("overridden by owner: the change edits")


def test_main_passes_the_pr_the_base_and_the_edited_workflow(tmp_path, capsys):
    (tmp_path / "r.json").write_text(json.dumps({**review(), "pr": 7, "base_ref": "main"}))
    env = {"QUEUE_APPROVERS": "owner", "AGENT_LOGIN": AGENT}
    base = [str(tmp_path / "r.json"), "--pushed-at", PUSHED, "--head", "abc"]
    assert sj.main([*base, "--pr", "7", "--base-ref", "main"], env) == 0
    assert json.loads(capsys.readouterr().out)["state"] == "success"
    assert sj.main([*base, "--pr", "8", "--base-ref", "main"], env) == 0
    assert json.loads(capsys.readouterr().out)["state"] == "pending"
    assert sj.main([*base, "--pr", "7", "--base-ref", "main", "--workflow-edited"], env) == 0
    assert json.loads(capsys.readouterr().out)["state"] == "failure"


def test_an_untied_review_fails_and_an_override_covers_it():
    # Fix round 2, C1b.
    state, text = run(review(), untied=True)
    assert (state, text) == ("failure", "cannot tie the review to this PR: a person reviews or "
                                        "approves an override")
    state, text = run(None, [c("owner", "I approve the override: seen")], untied=True)
    assert state == "success" and text.startswith("overridden by owner: cannot tie the review")
    env = {"QUEUE_APPROVERS": "owner", "AGENT_LOGIN": AGENT}
    assert sj.main(["--pushed-at", PUSHED, "--untied"], env) == 0


def test_main_untied_prints_failure(capsys):
    assert sj.main(["--pushed-at", PUSHED, "--untied"], {}) == 0
    assert json.loads(capsys.readouterr().out)["state"] == "failure"


@pytest.mark.parametrize("entity", ["&commat;octocat", "&#64;octocat", "&#x40;octocat"])
def test_the_summary_text_reads_no_html_entity(entity):
    # Fix round 1 of Task 11: a decoded entity must not become a mention after rendering.
    text = sj._plain(f"see {entity} & more")
    assert re.search(r"(?<!\\)&", text) is None and text.count("\\&") == 2
    out = sj.summary("failure", f"high docs: {entity}", None)
    assert re.search(r"(?<!\\)&", out) is None


# Final review I2: a `No spec change:` line added later by editing the description counts.
def test_a_no_change_line_in_the_current_description_clears_a_missing_spec_change():
    missing = review(spec_change="missing")
    assert run(missing, pr_body="Fixes a typo.\n\nNo spec change: wording only\n") == (
        "success", "spec review passed")
    assert run(missing, pr_body="No spec change:   \n")[0] == "failure"
    assert run(missing, pr_body="")[0] == "failure"
    assert run(missing)[0] == "failure"
    # A blocking finding still fails.
    state, text = run(review(findings=[high("spec")], spec_change="missing"),
                      pr_body="No spec change: x")
    assert state == "failure" and "spec change missing" not in text


def test_main_reads_the_current_description_from_a_file(tmp_path, capsys):
    (tmp_path / "r.json").write_text(json.dumps(review(spec_change="missing")))
    (tmp_path / "body.txt").write_text("No spec change: only a comment\r\n")
    env = {"QUEUE_APPROVERS": "owner", "AGENT_LOGIN": AGENT}
    base = [str(tmp_path / "r.json"), "--pushed-at", PUSHED, "--head", "abc"]
    assert sj.main([*base, "--pr-body-file", str(tmp_path / "body.txt")], env) == 0
    assert json.loads(capsys.readouterr().out)["state"] == "success"
    assert sj.main([*base, "--pr-body-file", str(tmp_path / "none.txt")], env) == 0
    assert json.loads(capsys.readouterr().out)["state"] == "failure"


# Final review I3: a green status says when nothing was read.
def test_a_review_that_ran_no_checker_says_nothing_to_review():
    note = "no product, spec or docs file changed: no checker ran"
    assert run(review(note=note)) == ("success", "nothing to review: no product file changed")
    assert run(review(note="")) == ("success", "spec review passed")
