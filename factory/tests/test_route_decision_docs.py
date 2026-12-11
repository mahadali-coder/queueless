import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def read(*parts):
    return (ROOT.joinpath(*parts)).read_text(encoding="utf-8")


def row_6():
    for line in read("docs", "STATUS.md").splitlines():
        if line.startswith("| 6 |"):
            return line
    raise AssertionError("row 6 is missing")


def test_row_6_is_beta_names_the_route_and_says_routing_is_built():
    row = row_6()
    assert re.match(r"^\| 6 \| [^|]+ \| Beta \|", row)
    assert "Qwen Code straight to the model servers" in row
    assert "routing is built" in row.lower() and "the comparison comes next" not in row.lower()
    assert "make eval-models" in row and "180 runs" in row
    assert "routing is not built" not in row.lower()


def test_the_local_models_guide_says_which_route_the_trial_chose():
    guide = read("docs", "guides", "local-models.md")
    assert "## The route the trial chose" in guide
    part = guide.split("## The route the trial chose", 1)[1].split("\n## ", 1)[0]
    for sentence in (
            "Route A passed 3 of 5 (hooks and gate, model identity, subagent model name).",
            "Four of the five tasks ended with the tool's own error `error_max_budget_usd`",
            "what they are is not verified",
            "Route B passed 3 of 5 (multi-step tool use, hooks and gate, model identity;",
            "So the decision is Route B.",
            "OpenCode was tried on 2026-10-15, as a comparison only",
            "Limits failed: 1 answer of the fast model showed reasoning tokens although thinking "
            "was set off; the output cap was not tried: no call showed one"):
        assert sentence in part, sentence
    assert "Which job goes to which model: see \"Which model does which job\" below." in part
    assert "not built" not in part


def test_opencode_trial_result_is_in_both_guides():
    part = section(read("docs", "guides", "local-models.md"), "## The route the trial chose")
    assert "not installed" not in part
    assert "OpenCode passed 4 of 5" in part and "all five tasks" in part
    trial = section(read("docs", "guides", "choosing-a-setup.md"), "## What the trial showed")
    assert "| `opencode` | 5 of 5 | 4 of 5 |" in trial
    assert "not installed" not in trial


def test_the_setup_guide_has_the_trial_figures():
    guide = read("docs", "guides", "choosing-a-setup.md")
    part = section(guide, "## What the trial showed")
    for row in (
            "| `qwen-code` | 5 of 5 | 3 of 5 | Limits and subagent model name: not tried |",
            "| `claude-code-local` | 1 of 5 | 3 of 5 |"):
        assert row in part, row
    assert "`error_max_budget_usd`" in part and "Reasoning tokens: not verified" in part
    assert "The figures are from single runs, not a pass rate." in part


# --- final fix wave


def section(text, heading):
    return text.split(heading, 1)[1].split("\n## ", 1)[0]


def test_route_a_subagent_pass_is_not_called_proved_and_the_trial_now_has_its_own_name():
    part = section(read("docs", "guides", "local-models.md"), "## The route the trial chose")
    assert "The subagent pass is proved" in part and "`local-helper`" in part
    assert "not proved" not in part
    assert "with the tool's own error kept in the report" in part
    assert "cap raised" not in part


def test_the_risk_section_says_only_what_the_evidence_shows():
    part = section(read("docs", "guides", "local-models.md"), "## The risk")
    assert "signing in is refused" not in part
    assert "the one that was pinned and tried here; its signature was not checked" in part
    assert "LiteLLM's own error lines" in part


def test_the_guide_says_a_server_on_this_machine_must_listen_beyond_loopback():
    part = section(read("docs", "guides", "local-models.md"), "## Start, check, stop")
    assert "host.docker.internal" in part and "127.0.0.1" in part


def test_the_trial_section_says_it_runs_model_written_code_as_you():
    part = section(read("docs", "guides", "local-models.md"),
                   "## How to run the trial on your own models")
    assert "runs code the model wrote, as you" in part and "make compat" in part


def test_route_b_identity_is_not_claimed_beyond_what_was_checked():
    guide = read("docs", "guides", "choosing-a-setup.md")
    assert "the trial saw each call answered by the model asked for" not in guide
    assert "Every call in both runs was answered by the model asked for" not in guide
    assert "one model per server" in guide and "not verified" in guide


def test_the_status_page_date_is_not_older_than_the_rows_17_to_19_change():
    m = re.search(r"^Last updated: (\d{4}-\d{2}-\d{2})\.$", read("docs", "STATUS.md"), re.M)
    assert m and m.group(1) >= "2026-10-23"
