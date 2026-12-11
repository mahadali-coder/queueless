import stop_loop
from gate_helpers import git

FAILURE = "== test failed ==\nbroken-thing"


class Gate:
    """A made-up gate that remembers how often it ran."""

    def __init__(self, code, reason=FAILURE):
        self.code, self.reason, self.calls = code, reason, 0

    def __call__(self, root):
        self.calls += 1
        return self.code, self.reason if self.code else ""


def dirty(repo):
    (repo / "new.py").write_text("x = 1\n")


def retries(repo, session="s1"):
    return repo / ".factory" / "log" / f"stop-retries-{session}"


def test_a_session_id_is_made_safe_for_a_file_name(repo):
    assert stop_loop.safe_id("../../etc/x") == "______etc_x"
    assert stop_loop.safe_id(None) == "unknown"
    assert stop_loop.safe_id("") == "unknown"
    assert len(stop_loop.safe_id("a" * 500)) == 80
    stop_loop.record_start(repo, "../../outside")
    assert [path.name for path in (repo / ".factory" / "log").iterdir()] == [
        "session-start-______outside"]


def test_a_clean_tree_on_the_start_commit_needs_no_check(repo):
    stop_loop.record_start(repo, "s1")
    gate = Gate(2)
    decision = stop_loop.decide(repo, "s1", False, gate)
    assert (decision.action, gate.calls) == ("allow", 0)


def test_a_changed_tree_is_checked(repo):
    stop_loop.record_start(repo, "s1")
    dirty(repo)
    gate = Gate(0)
    assert stop_loop.decide(repo, "s1", False, gate).action == "allow"
    assert gate.calls == 1


def test_a_new_commit_is_checked_even_when_the_tree_is_clean(repo):
    stop_loop.record_start(repo, "s1")
    dirty(repo)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "Work", "-m", "Step: P1-S1")
    gate = Gate(0)
    stop_loop.decide(repo, "s1", False, gate)
    assert gate.calls == 1


def test_without_a_start_record_the_gate_runs(repo):
    gate = Gate(0)
    assert stop_loop.decide(repo, "resumed", False, gate).action == "allow"
    assert gate.calls == 1


def test_a_failure_sends_the_agent_back_with_the_reason_and_counts_the_round(repo):
    stop_loop.record_start(repo, "s1")
    dirty(repo)
    decision = stop_loop.decide(repo, "s1", False, Gate(2))
    assert (decision.action, decision.round) == ("continue", 1)
    assert "round 1 of 3" in decision.reason and "broken-thing" in decision.reason
    assert retries(repo).read_text() == "1\n"


def test_a_pass_resets_the_counter(repo):
    stop_loop.record_start(repo, "s1")
    dirty(repo)
    stop_loop.decide(repo, "s1", False, Gate(2))
    stop_loop.decide(repo, "s1", True, Gate(2))
    assert stop_loop.read_count(repo, "s1") == 2
    decision = stop_loop.decide(repo, "s1", True, Gate(0))
    assert (decision.action, stop_loop.read_count(repo, "s1")) == ("allow", 0)


def test_the_third_failure_hands_over_to_a_person_with_a_report(repo):
    stop_loop.record_start(repo, "s1")
    dirty(repo)
    stop_loop.decide(repo, "s1", False, Gate(2))
    stop_loop.decide(repo, "s1", True, Gate(2))
    decision = stop_loop.decide(repo, "s1", True, Gate(2))
    assert (decision.action, decision.round) == ("handover", 3)
    assert "A person takes over" in decision.reason
    assert ".factory/reports/stop-handover-s1.md" in decision.reason
    assert "broken-thing" in (repo / ".factory" / "reports" / "stop-handover-s1.md").read_text()
    assert "broken-thing" not in decision.reason


def handover(repo, session="s1"):
    return repo / ".factory" / "reports" / f"stop-handover-{session}.md"


def test_at_the_limit_and_already_sent_back_the_gate_does_not_run_but_a_person_is_told(repo):
    # The loop itself never gets here without a hand-over: the third failure ends the turn.
    # So a counter at the limit with no report means something else wrote the counter.
    stop_loop.record_start(repo, "s1")
    dirty(repo)
    retries(repo).write_text("3\n")
    gate = Gate(2)
    decision = stop_loop.decide(repo, "s1", True, gate)
    assert (decision.action, decision.round, gate.calls) == ("allow", 3, 0)
    assert "did not run" in decision.reason and "not checked" in decision.reason
    assert ".factory/reports/stop-handover-s1.md" in decision.reason
    assert "did not run" in handover(repo).read_text()


def test_a_counter_far_above_the_limit_is_treated_the_same(repo):
    stop_loop.record_start(repo, "s1")
    dirty(repo)
    retries(repo).write_text("99\n")
    decision = stop_loop.decide(repo, "s1", True, Gate(2))
    assert decision.action == "allow" and decision.reason
    assert handover(repo).is_file()


def test_at_the_limit_the_report_of_the_real_failure_is_kept(repo):
    stop_loop.record_start(repo, "s1")
    dirty(repo)
    gate = Gate(2)
    for already in (False, True, True):
        stop_loop.decide(repo, "s1", already, gate)
    decision = stop_loop.decide(repo, "s1", True, gate)
    assert decision.action == "allow" and decision.reason
    assert "broken-thing" in handover(repo).read_text()


def test_the_report_is_not_written_through_a_link_somebody_left_there(repo):
    stop_loop.record_start(repo, "s1")
    dirty(repo)
    (repo / "Makefile").write_text("all:\n")
    handover(repo).parent.mkdir(parents=True)
    handover(repo).symlink_to(repo / "Makefile")
    retries(repo).write_text("2\n")
    assert stop_loop.decide(repo, "s1", True, Gate(2)).action == "handover"
    assert (repo / "Makefile").read_text() == "all:\n"
    assert not handover(repo).is_symlink()
    assert "broken-thing" in handover(repo).read_text()


def test_a_forged_start_record_is_believed_which_is_why_the_guard_protects_it(repo):
    # What the loop does when the guard was avoided: it has no second record to compare with.
    stop_loop.record_start(repo, "s1")
    dirty(repo)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "Work", "-m", "Step: P1-S1")
    head = git(repo, "rev-parse", "HEAD")
    (repo / ".factory" / "log" / "session-start-s1").write_text(head)
    gate = Gate(2)
    assert stop_loop.decide(repo, "s1", False, gate).action == "allow"
    assert gate.calls == 0


def test_at_the_limit_a_new_instruction_from_a_person_starts_the_count_again(repo):
    stop_loop.record_start(repo, "s1")
    dirty(repo)
    retries(repo).write_text("3\n")
    decision = stop_loop.decide(repo, "s1", False, Gate(2))
    assert (decision.action, decision.round) == ("continue", 1)


def test_a_counter_file_with_rubbish_counts_as_zero(repo):
    stop_loop.record_start(repo, "s1")
    for rubbish in ("many\n", "-1\n", "²\n", "", "3.5\n"):
        retries(repo).write_text(rubbish)
        assert stop_loop.read_count(repo, "s1") == 0, rubbish


def test_a_counter_that_cannot_be_written_never_traps_the_agent(repo):
    (repo / ".factory").mkdir()
    (repo / ".factory" / "log").write_text("a file where the folder should be")
    decision = stop_loop.decide(repo, "s1", False, Gate(2))
    assert decision.action == "allow"
    assert "cannot be written" in decision.reason


def test_the_loop_ends_after_three_runs_of_the_gate_whatever_the_agent_does(repo):
    stop_loop.record_start(repo, "s1")
    dirty(repo)
    gate = Gate(2)
    actions = [stop_loop.decide(repo, "s1", False, gate).action]
    while actions[-1] == "continue" and len(actions) < 20:
        actions.append(stop_loop.decide(repo, "s1", True, gate).action)
    assert actions == ["continue", "continue", "handover"]
    assert stop_loop.decide(repo, "s1", True, gate).action == "allow"
    assert gate.calls == 3


def test_the_start_record_is_written_once(repo):
    stop_loop.record_start(repo, "s1")
    first = (repo / ".factory" / "log" / "session-start-s1").read_text()
    dirty(repo)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "Work", "-m", "Step: P1-S1")
    stop_loop.record_start(repo, "s1")       # a resume or a compact fires the hook again
    assert (repo / ".factory" / "log" / "session-start-s1").read_text() == first
    assert len(first.strip()) == 40


def test_an_ordinary_allow_has_no_reason_to_tell_the_person(repo):
    stop_loop.record_start(repo, "s1")
    assert stop_loop.decide(repo, "s1", False, Gate(2)).reason == ""
    dirty(repo)
    assert stop_loop.decide(repo, "s1", False, Gate(0)).reason == ""
