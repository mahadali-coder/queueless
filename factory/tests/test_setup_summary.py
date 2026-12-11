"""The closing summary of `./factory-setup --new`."""
import pytest
from setup.models_step import GATEWAY_LINE, SIGN_IN_LATER
from setup.summary import NOT_YET, SPECS_WORDS, summary_lines

HEADINGS = ["Done:", "Waiting for you:", NOT_YET, "Next:"]
BASE = {"name": "demo", "repo": "demo-org/demo", "issue": "1", "step": "P12-S1",
        "owner_type": "Organization", "token_expires": "2027-02-02"}
# The longest summary before the Models stage: an organization with the licence for later, the
# kit kept and the token date. EVERYTHING (personal account too) only checks that each item shows.
WORST = {**BASE, "licence": "later", "keep_kit": "yes", "keep_example": "yes"}
EVERYTHING = {**WORST, "owner_type": "User"}
# #371: the values real runs of the Models and spec review stages leave (the worst of each mode).
HYBRID = {**WORST, "models": "hybrid", "next_model": "coding", "review_where": "ci",
          "sign_in": "later", "spec_review": "yes"}
FRONTIER = {**WORST, "models": "frontier", "next_model": "", "review_where": "ci",
            "sign_in": "later", "spec_review": "no"}
LOCAL = {**WORST, "models": "local", "next_model": "coding", "review_where": "machine",
         "spec_review": "machine"}


def test_summary_has_the_four_blocks_in_order():
    lines = summary_lines(BASE)
    assert [line for line in lines if line in HEADINGS] == HEADINGS
    assert lines[0] == "All set."
    assert lines[1] == "Done:"
    text = "\n".join(lines)
    for docs in ("docs/architecture.md", "docs/developer-guide.md", "docs/user-guide.md"):
        assert docs in text.split("Waiting for you:")[1].split(NOT_YET)[0]
    nxt = text.split("Next:")[1]
    assert 'Tell the agent your idea and say "make it an issue"' in nxt
    assert '"I approve #<n>"' in nxt
    # #370: the block ends with the next commands; #364: the first make next posts the spec
    assert lines[-3:] == ['  Tell the agent your idea and say "make it an issue"; approve it: '
                          '"I approve #<n>". Then run:',
                          "    make doctor        checks this machine",
                          "    make next N=<n>    posts the spec; after spec-approved, run it "
                          "again to build"]
    assert "make gateway" not in nxt and SIGN_IN_LATER not in nxt
    not_yet = text.split(NOT_YET)[1].split("Next:")[0]
    assert ("Teammates: gh repo clone demo-org/demo, then ./install.sh and ./factory-setup --ai "
            "on their machine.") in not_yet
    for words in ("REPORT_DIR", "LOG_ARCHIVE_DIR", "outside the repository", "QUEUE_RISKS",
                  "INFRA_COSTS_FILE", "CHANGELOG.md", "your first release takes a version "
                  "above them", "./factory-setup --add runner", "#292"):
        assert words in not_yet, words
    for words in ("later", "personal account", "deploy/README.md"):
        assert words not in not_yet, words


def test_summary_names_what_applies():
    text = "\n".join(summary_lines(EVERYTHING))
    not_yet = text.split(NOT_YET)[1].split("Next:")[0]
    assert "later" in not_yet and "deploy/README.md" in not_yet
    assert ("  The labels and the board are made; on a personal account cards move with your "
            "own gh sign-in and no token is stored.") in text.split("Waiting for you:")[0]


def test_summary_names_the_token_expiry_date():
    done = "\n".join(summary_lines(BASE)).split("Waiting for you:")[0]
    line = next(line for line in done.splitlines() if "2027-02-02" in line)
    assert "renew it a week before" in line and "BOARD_TOKEN" in line
    assert not any("expires" in one for one in summary_lines({**BASE, "token_expires": ""}))


def test_summary_names_the_visibility_it_was_given():
    assert any("demo-org/demo (public)" in line
               for line in summary_lines({**BASE, "visibility": "public"}))
    assert any("demo-org/demo (private)" in line
               for line in summary_lines({**BASE, "visibility": "private"}))


def test_summary_prints_no_visibility_word_when_it_is_unknown():
    for values in (BASE, {**BASE, "visibility": ""}):
        line = next(line for line in summary_lines(values) if "on GitHub:" in line)
        assert "private" not in line and "public" not in line and "(" not in line


def test_summary_points_to_the_board_stage_and_never_names_the_flag():
    lines = summary_lines(BASE)
    assert not any("--renew-board-token" in line for line in lines)
    assert any("expires 2027-02-02" in line and "Board stage" in line for line in lines)


SCREEN = [(WORST, 25), (EVERYTHING, 25), (HYBRID, 25), ({**HYBRID, "owner_type": "User"}, 25),
          (FRONTIER, 25), (LOCAL, 28)]
# Each mode with its own runner and the CI review off, and each with its own runner as it is.
SCREEN += [({**values, "ci_runner": "self-hosted", **off}, limit)
           for values, limit in ((HYBRID, 25), (FRONTIER, 25), (LOCAL, 28))
           for off in ({}, {"spec_review": "no"})]


@pytest.mark.parametrize(("values", "limit"), SCREEN)
def test_summary_fits_one_screen(values, limit):
    # #371: the worst real run of each mode and runner choice, with the specs words
    lines = summary_lines(values)
    assert len(lines) <= limit
    assert all(len(line) <= 120 for line in lines), [one for one in lines if len(one) > 120]


KEPT = ("  Example module: kept as a reference; make remove-example removes it when your first "
        "feature is in.")


def test_summary_names_the_kept_example_once_under_the_defaults():
    lines = summary_lines({**BASE, "keep_example": "yes"})
    not_yet = lines[lines.index(NOT_YET):lines.index("Next:")]
    assert not_yet.count(KEPT) == 1 and lines.count(KEPT) == 1
    assert KEPT not in summary_lines(BASE)


def _next(values):
    lines = summary_lines(values)
    return lines[lines.index("Next:") + 1:]


def test_hybrid_and_full_local_add_make_gateway_before_make_next():
    # #370: make next builds on the model you host, so the gateway runs first
    # (the stage said GATEWAY_LINE; #371: the summary keeps the command only, for one screen)
    for profile, where in (("hybrid", "ci"), ("local", "machine")):
        nxt = _next({**BASE, "models": profile, "next_model": "coding", "review_where": where})
        assert nxt[0].endswith("Then run:") and GATEWAY_LINE not in nxt
        commands = [line.split()[1] for line in nxt if line.startswith("    make ")]
        assert commands == ["doctor", "gateway", "next"]


def test_sign_in_later_is_named_on_the_doctor_line_not_its_own():
    nxt = _next({**BASE, "models": "frontier", "sign_in": "later"})
    assert len(nxt) == 3 and f"  {SIGN_IN_LATER}" not in nxt
    assert nxt[1].startswith("    make doctor") and "claude, then /login" in nxt[1]
    assert "/login" not in "\n".join(_next({**BASE, "models": "frontier"}))


def test_the_specs_line_says_they_came_from_the_starter():
    # #371: a new project's specs are the starter's until make specs-init writes its own
    lines = summary_lines(BASE)
    waiting = lines[lines.index("Waiting for you:") + 1:lines.index(NOT_YET) - 1]
    assert len(waiting) == 1 and waiting[0].startswith("  Fill in docs/architecture.md")
    assert waiting[0].endswith(f"; {SPECS_WORDS}.")
    assert "the starter's" in SPECS_WORDS and "make specs-init" in SPECS_WORDS


def test_the_runner_and_the_review_left_off_share_one_line():
    both = "  CI runner: GitHub's (./factory-setup --add runner for your own); spec review: off "
    both += "for now (./factory-setup --ai)."
    assert both in summary_lines(BASE)
    on = summary_lines({**BASE, "ci_runner": "self-hosted", "spec_review": "yes"})
    assert not any("CI runner:" in line or "Spec review:" in line for line in on)
    machine = summary_lines({**BASE, "models": "local", "review_where": "machine"})
    assert "  CI runner: GitHub's (./factory-setup --add runner for your own)." in machine


# #404: a real new run on a personal account: every default named with how to change it.
NEW_RUN = {**BASE, "owner_type": "User", "keep_example": "yes", "owners_default": "yes",
           "owner_handle": "@demo-owner", "licence_holder": "Demo Owner",
           "models": "frontier", "review_where": "off", "release": "v1.0.10"}


def test_every_default_is_listed_with_how_to_change_it():
    lines = summary_lines(NEW_RUN)
    block = lines[lines.index(NOT_YET) + 1:]
    text = "\n".join(block)
    for words in ("make remove-example", "@demo-owner (edit CODEOWNERS)",
                  "all rights reserved, held by Demo Owner (edit LICENSE)",
                  "./factory-setup --add runner", "off for now (./factory-setup --ai"):
        assert words in text, words
    assert any("(a fresh history, from v1.0.10)" in line for line in lines)
    assert len(lines) <= 25 and all(len(line) <= 120 for line in lines)


def test_the_models_line_says_the_ci_review_is_on():
    lines = summary_lines(HYBRID)
    assert ("  Models: Hybrid; make next builds on your hosted model (coding, via make gateway); "
            "spec review and drift check in CI.") in lines
    assert not any("SPEC_REVIEW_ENABLED" in line for line in lines)
    assert any("SPEC_REVIEW_ENABLED" in line for line in summary_lines({**BASE,
                                                                        "spec_review": "yes"}))


@pytest.mark.parametrize(("tool", "words"), [("codex", "codex login"),
                                             ("qwen", "qwen, then /auth"),
                                             ("opencode", "opencode auth login")])
def test_the_sign_in_reminder_is_the_tools_own(tool, words):
    # #383: a person who chose another tool is not told to sign in to Claude Code
    text = "\n".join(summary_lines({**FRONTIER, "ai_tool": tool}))
    assert f"(and sign in: {words})" in text and "/login" not in text


def test_no_gateway_for_a_tool_that_reaches_the_model_by_its_own_settings():
    text = "\n".join(summary_lines({**LOCAL, "ai_tool": "qwen"}))
    assert "make gateway" not in text and "your hosted model (coding)" in text
    assert "make gateway" in "\n".join(summary_lines(LOCAL))      # Claude Code, as before
