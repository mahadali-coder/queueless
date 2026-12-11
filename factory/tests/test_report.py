"""`make report`: the text, and the command with a stand-in for `gh`."""
import json
from datetime import UTC, datetime

import pytest

import readiness
import report
import weekly_numbers as numbers
from make_helpers import makefile_text
from test_makefile_values import ROOT, run
from test_numbers import WEEK, sample, usage

NOW = datetime(2026, 10, 20, 9, 0, tzinfo=UTC)


class Gh:
    def __init__(self):
        self.calls = []

    def __call__(self, args):
        self.calls.append(args)
        if args[:2] == ["pr", "list"]:
            return 0, "[]"
        if args[:2] == ["run", "list"]:
            return 0, json.dumps([
                {"workflowName": "factory-check", "startedAt": "2026-10-13T10:00:00Z",
                 "updatedAt": "2026-10-13T10:06:00Z"},
                {"workflowName": "other", "startedAt": "2026-10-13T11:00:00Z",
                 "updatedAt": "2026-10-13T11:18:00Z"}])
        return 1, ""


def tools(gh):
    return readiness.Tools(gh=gh, run_tests=lambda repo: None)


def write_log(root, lines):
    log = root / ".factory" / "log" / "events.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text("".join(json.dumps(line) + "\n" for line in lines))


def test_render_marks_every_cost_as_an_estimate_and_keeps_reasons_out():
    groups = numbers.summary(sample(), WEEK, None, None)
    text = report.render(WEEK, groups, "2026-10-20T09:00:00Z")
    assert text.startswith(f"# Weekly report {WEEK}")
    for line in text.splitlines():
        if "USD" in line or "ost per" in line:
            assert "estimate" in line, line
    assert "IGNORE" not in text and "secret" not in text
    for name in ("Delivery", "Reliability", "Initiatives", "Vigilance", "Efficiency"):
        assert f"## {name}" in text


def test_the_cost_label_is_in_one_place():
    assert report.cost_label() == "estimate"


def test_without_report_dir_it_stops_with_one_line(tmp_path, capsys):
    gh = Gh()
    code = report.main([], tmp_path, {"WEEK": WEEK}, tools(gh), NOW)
    err = capsys.readouterr().err
    assert code == 2 and len(err.splitlines()) == 1 and "REPORT_DIR" in err
    assert gh.calls == []


def test_it_writes_one_file_named_for_the_week(tmp_path):
    write_log(tmp_path, sample())
    out = tmp_path / "numbers"
    gh = Gh()
    env = {"REPORT_DIR": str(out), "WEEK": WEEK}
    assert report.main([], tmp_path, env, tools(gh), NOW) == 0
    assert [p.name for p in out.iterdir()] == [f"{WEEK}.md"]
    text = (out / f"{WEEK}.md").read_text()
    assert "Tasks finished: 2" in text
    assert "Share of CI minutes used by the gate: 25" in text     # 6 of 24 minutes
    assert ["pr", "list"] == gh.calls[0][:2]
    assert report.main([], tmp_path, env, tools(gh), NOW) == 0     # replaces, adds nothing
    assert [p.name for p in out.iterdir()] == [f"{WEEK}.md"]


@pytest.mark.parametrize("record", ["on", "off"])
def test_the_initiatives_follow_the_step_record_setting(tmp_path, record):
    # Issue #333: a project (STEP_RECORD off) has no step files; it counts merged pull requests.
    write_log(tmp_path, sample())
    (tmp_path / ".factory" / "config.env").write_text(f"STEP_RECORD={record}\n")
    (tmp_path / "progress" / "steps").mkdir(parents=True)
    (tmp_path / "progress" / "steps" / "P6-S3.md").write_text("## 2026-10-14 · P6-S3 · x\n")
    env = {"REPORT_DIR": str(tmp_path / "o"), "WEEK": WEEK, "PR_EVENTS": "no"}
    assert report.main([], tmp_path, env, tools(Gh()), NOW) == 0
    part = (tmp_path / "o" / f"{WEEK}.md").read_text().split("## Initiatives", 1)[1]
    part = part.split("\n## ", 1)[0]
    if record == "on":
        assert "Steps recorded, phase 6: 1" in part and "Pull requests merged" not in part
    else:
        assert ("- Pull requests merged: 2 (merged this week (total 2), from the pull request "
                "dates)") in part
        assert "Steps recorded" not in part


def test_the_default_week_is_the_last_full_week(tmp_path):
    env = {"REPORT_DIR": "out", "PR_EVENTS": "no"}
    assert report.main([], tmp_path, env, tools(Gh()), NOW) == 0
    assert (tmp_path / "out" / "2026-W42.md").is_file()


def test_pr_events_no_does_not_call_gh(tmp_path):
    gh = Gh()
    env = {"REPORT_DIR": str(tmp_path / "o"), "WEEK": WEEK, "PR_EVENTS": "no"}
    assert report.main([], tmp_path, env, tools(gh), NOW) == 0
    assert gh.calls == []
    assert "not measured" in (tmp_path / "o" / f"{WEEK}.md").read_text()


def test_a_bad_week_is_one_line(tmp_path, capsys):
    env = {"REPORT_DIR": str(tmp_path / "o"), "WEEK": "2026-W99", "PR_EVENTS": "no"}
    assert report.main([], tmp_path, env, tools(Gh()), NOW) == 2
    assert len(capsys.readouterr().err.splitlines()) == 1


def test_make_report_hands_its_values_over_as_they_are(tmp_path):
    words = run(tmp_path, "report", WEEK="2026-W42", REPORT_DIR="out dir", PR_EVENTS="no")
    assert words[-1].endswith("report.py")
    makefile = makefile_text()
    assert "report: export REPORT_DIR := $(REPORT_DIR)" in makefile
    assert " report " in makefile.split(".PHONY:")[1].splitlines()[0] + " "


def test_a_busy_week_that_reaches_the_run_limit_says_so(capsys):
    full = Gh()

    def many(args):
        if args[:2] == ["run", "list"]:
            return 0, json.dumps([{"workflowName": "factory-check",
                                   "startedAt": "2026-10-13T10:00:00Z",
                                   "updatedAt": "2026-10-13T10:01:00Z"}] * report.RUN_LIMIT)
        return full(args)
    report.ci_minutes(WEEK, tools(many))
    assert "limit" in capsys.readouterr().err


# --- Task 3: the wording of the cost, by BILLING

def cost_lines(text):
    return [line for line in text.splitlines()
            if line.startswith("- Cost") or "Cost " in line[:20]]


def test_the_wording_with_billing_api_is_the_estimate_as_before():
    groups = numbers.summary(sample(), WEEK, None, None)
    text = report.render(WEEK, groups, "2026-10-20T09:00:00Z", "api")
    assert "not money charged" not in text
    assert "the AI cost is an estimate" in text
    assert report.cost_label("api") == "estimate"
    assert report.cost_label() == "estimate"


def test_the_wording_with_billing_subscription_is_api_equivalent_and_never_spend(tmp_path):
    costs = tmp_path / "costs.yaml"
    costs.write_text("weeks:\n  2026-W42:\n    hosting_usd: 5\nmonths:\n  2026-09:\n"
                     "    bill_usd: 100\n")
    lines = sample() + [usage("2026-09-03T10:00:00Z", "claude-sonnet-5-5", (1, 1, 0, 0), 60.0,
                              "t9", "r9")]
    groups = numbers.summary(lines, "2026-W40", None, None, infra_file=costs,
                             billing="subscription")
    text = report.render("2026-W40", groups, "2026-10-05T09:00:00Z", "subscription")
    label = "API-equivalent cost; on a subscription this is not money charged"
    assert label in report.cost_label("subscription")
    assert "estimate" in report.cost_label("subscription")
    assert "spend" not in text.lower()
    paid = [line for line in text.splitlines() if "Cost" in line and "USD" in line]
    assert paid and all(label in line and "estimate" in line for line in paid)
    assert "Bill of 2026-09: 100" in text
    assert "subscription fee" in text
    assert "Share of the fee used: 60" in text      # 60 of 100 as API-equivalent usage


def test_infrastructure_money_is_not_called_an_estimate(tmp_path):
    costs = tmp_path / "costs.yaml"
    costs.write_text("weeks:\n  2026-W42:\n    hosting_usd: 5\n")
    groups = numbers.summary(sample(), WEEK, None, None, infra_file=costs,
                             billing="subscription")
    text = report.render(WEEK, groups, "2026-10-20T09:00:00Z", "subscription")
    hosting = [line for line in text.splitlines() if line.startswith("- Hosting")]
    assert hosting and "API-equivalent" not in hosting[0] and "estimate" not in hosting[0]


def test_main_reads_billing_and_the_costs_file_and_survives_a_broken_one(tmp_path, capsys):
    write_log(tmp_path, sample())
    (tmp_path / "costs.yaml").write_text("weeks: [broken\n")
    env = {"REPORT_DIR": str(tmp_path / "o"), "WEEK": WEEK, "PR_EVENTS": "no",
           "BILLING": "subscription", "INFRA_COSTS_FILE": "costs.yaml"}
    assert report.main([], tmp_path, env, tools(Gh()), NOW) == 0
    text = (tmp_path / "o" / f"{WEEK}.md").read_text()
    assert "costs.yaml" in text and "not money charged" in text
    assert "Tasks finished: 2" in text
    env["BILLING"] = "monthly"
    assert report.main([], tmp_path, env, tools(Gh()), NOW) == 0
    err = capsys.readouterr().err
    assert len(err.splitlines()) == 1 and "monthly" in err
    assert "not money charged" not in (tmp_path / "o" / f"{WEEK}.md").read_text()
    env.pop("INFRA_COSTS_FILE")
    env["BILLING"] = ""
    assert report.main([], tmp_path, env, tools(Gh()), NOW) == 0
    text = (tmp_path / "o" / f"{WEEK}.md").read_text()
    assert "not entered" in text and "INFRA_COSTS_FILE" in text


def test_make_report_hands_billing_and_the_costs_file_over(tmp_path):
    makefile = makefile_text()
    assert "report: export BILLING := $(BILLING)" in makefile
    assert "report: export INFRA_COSTS_FILE := $(INFRA_COSTS_FILE)" in makefile
    words = run(tmp_path, "report", BILLING="subscription", INFRA_COSTS_FILE="my costs.yaml")
    assert words[-1].endswith("report.py")


def test_the_starter_ships_both_settings_empty_and_the_guide_names_them():
    config = (ROOT / ".factory" / "config.env").read_text().splitlines()
    # A project may set BILLING (setup does when asked), so only the lines must be there.
    assert any(line.startswith("BILLING=") for line in config)
    assert any(line.startswith("INFRA_COSTS_FILE=") for line in config)
    guide = (ROOT / "docs" / "guides" / "the-gate.md").read_text()
    assert "BILLING" in guide and "INFRA_COSTS_FILE" in guide and "subscription" in guide
    conftest = (ROOT / "factory" / "tests" / "conftest.py").read_text()
    assert '"BILLING"' in conftest and '"INFRA_COSTS_FILE"' in conftest
