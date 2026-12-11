"""#347: the weekly count of spec review overrides (make report)."""
import json
from datetime import UTC, datetime

import readiness
import report
import spec_overrides
import weekly_numbers as numbers

WEEK, PUSHED = "2026-W46", "2026-11-10T01:00:00Z"
PRS = [{"number": 1, "mergedAt": "2026-11-11T10:00:00Z",
        "commits": [{"committedDate": PUSHED}]},
       {"number": 2, "mergedAt": "2026-11-12T10:00:00Z", "commits": [{"committedDate": PUSHED}]}]


def comment(login, body, created="2026-11-10T02:00:00Z", updated=None):
    """The shape of REST issues/{n}/comments."""
    return {"id": 9, "user": {"login": login}, "body": body, "created_at": created,
            "updated_at": updated or created}


class Gh:
    def __init__(self, comments=None, listing=None):
        self.calls = []
        edited = comment("owner", "I approve the override: x", updated="2026-11-11T00:00:00Z")
        self.comments = {1: [comment("owner", "I approve the override: fine")],
                         2: [edited, comment("stranger", "I approve the override: y")]} \
            if comments is None else comments
        self.listing = PRS if listing is None else listing

    def __call__(self, args):
        self.calls.append(args)
        if args[:2] == ["pr", "list"]:
            return 0, json.dumps(self.listing)
        if args[0] == "api":
            number = int(args[1].split("/")[4])
            assert "--paginate" in args
            assert args[1] == f"repos/{{owner}}/{{repo}}/issues/{number}/comments"
            return 0, json.dumps(self.comments[number])
        return 1, ""


def count(gh, approvers="owner", agent="bot"):
    return spec_overrides.count(WEEK, gh, set(approvers.split()), agent)


def test_it_counts_accepted_overrides_through_the_rest_comments():
    gh = Gh()
    assert count(gh) == 1
    assert any(call[0] == "api" for call in gh.calls)


def test_paginated_answers_are_joined():
    gh = Gh()
    first = json.dumps([comment("owner", "I approve the override: a")])
    second = json.dumps([comment("owner", "I approve the override: b")])

    def gh2(args):
        return (0, first + second) if args[0] == "api" else gh(args)

    assert count(gh2) == 4


def test_no_answer_or_odd_answers_give_none_and_never_raise():
    assert count(lambda args: None) is None
    assert count(lambda args: (1, "x")) is None
    assert count(lambda args: (0, "not json")) is None
    assert count(Gh(listing=[{"number": 1, "mergedAt": "2026-11-11T10:00:00Z", "commits": "x"},
                             "junk", {"number": "z"}])) in (0, None)
    odd = Gh(comments={1: [{"user": None, "body": 3}, "junk"], 2: []})
    assert count(odd) == 0
    assert count(lambda args: (0, "{}")) is None


def test_figure_reads_approvers_from_config_env(tmp_path):
    (tmp_path / ".factory").mkdir()
    (tmp_path / ".factory" / "config.env").write_text("QUEUE_APPROVERS=owner\nAGENT_LOGIN=bot\n")
    name, value, _ = spec_overrides.figure(WEEK, Gh(), tmp_path, {})
    assert (name, value) == ("Spec review overrides", 1)
    name, value, _ = spec_overrides.figure(WEEK, Gh(), tmp_path, {"QUEUE_APPROVERS": "nobody"})
    assert value == 0                                   # the environment wins


def test_without_approvers_or_gh_the_figure_is_not_measured(tmp_path):
    for gh, env in ((Gh(), {}), (lambda args: None, {"QUEUE_APPROVERS": "owner"})):
        name, value, why = spec_overrides.figure(WEEK, gh, tmp_path, env)
        assert value == numbers.NOT_MEASURED and why


def test_make_report_shows_the_figure(tmp_path):
    (tmp_path / ".factory").mkdir()
    (tmp_path / ".factory" / "config.env").write_text(
        "SPEC_RULES=on\nQUEUE_APPROVERS=owner\nAGENT_LOGIN=bot\n")
    out = tmp_path / "numbers"
    env = {"REPORT_DIR": str(out), "WEEK": WEEK}
    tools = readiness.Tools(gh=Gh(), run_tests=lambda repo: None)
    assert report.main([], tmp_path, env, tools, datetime(2026, 11, 16, tzinfo=UTC)) == 0
    assert "- Spec review overrides: 1" in (out / f"{WEEK}.md").read_text()
