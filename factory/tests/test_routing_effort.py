"""Each routing level names an effort as well as a model (plan 5c, P5-S11). Stand-ins only."""
import json
import re
from pathlib import Path

import pytest
import yaml

import eval_models
import routing
import test_routing
from test_routing import (
    ROOT,
    ROUTINE,
    Gate,
    StandIn,
    Steps,
    job_of,
    logged,
    set_line,
    stand_ins,
    write_input,
)

EFFORT_LINES = ("ROUTE_T1_EFFORT", "ROUTE_T2_EFFORT", "ROUTE_T3_EFFORT", "ROUTE_T4_EFFORT",
                "ROUTE_FALLBACK_EFFORT")
root = test_routing.root         # the fixtures of test_routing.py, used here as they are
t2_fix = test_routing.t2_fix
FRONTIER_WORDS = "low, medium, high, xhigh, max"


def drop_lines(project, *names):
    path = project / ".factory" / "config.env"
    kept = [line for line in path.read_text(encoding="utf-8").splitlines()
            if not any(line.startswith(f"{name}=") for name in names)]
    path.write_text("\n".join(kept) + "\n", encoding="utf-8")


def test_each_level_names_an_effort_setting():
    made = routing.load(ROOT / "factory" / "routing.yaml")
    assert [made.levels[name].effort for name in ("T1", "T2", "T3", "T4")] == [
        "ROUTE_T1_EFFORT", "ROUTE_T2_EFFORT", "ROUTE_T3_EFFORT", "ROUTE_T4_EFFORT"]
    assert made.fallback_effort == "ROUTE_FALLBACK_EFFORT"
    assert not hasattr(made.levels["T1"], "thinking")
    assert "thinking:" not in (ROOT / "factory" / "routing.yaml").read_text(encoding="utf-8")
    data = yaml.safe_load((ROOT / "factory" / "routing.yaml").read_text(encoding="utf-8"))
    assert all("thinking" not in level for level in data["levels"].values())


@pytest.mark.parametrize("value", ["off", "on", "HIGH", " high", "banana"])
def test_a_frontier_effort_must_be_a_frontier_word(root, value):
    set_line(root, "ROUTE_T3_EFFORT", f'"{value}"')
    with pytest.raises(routing.RoutingError) as caught:
        routing.read_settings(root)
    text = str(caught.value)
    assert "ROUTE_T3_EFFORT" in text and FRONTIER_WORDS in text
    if value.strip() not in FRONTIER_WORDS:
        assert not re.search(rf"\b{re.escape(value.strip())}\b", text)
    assert f"'{value}'" not in text and f'"{value}"' not in text


@pytest.mark.parametrize("value", ["on", "yes", "banana"])
def test_a_local_effort_takes_off_or_an_effort_word_and_refuses_others(root, value):
    set_line(root, "ROUTE_T1_EFFORT", value)
    with pytest.raises(routing.RoutingError) as caught:
        routing.read_settings(root)
    text = str(caught.value)
    assert "ROUTE_T1_EFFORT" in text and "off, " + FRONTIER_WORDS in text
    assert not re.search(rf"\b{value}\b", text)


@pytest.mark.parametrize("value", ["off", "low", "medium", "high"])
def test_a_local_effort_takes_off_or_an_effort_word(root, value):
    set_line(root, "ROUTE_T1_EFFORT", value)
    assert routing.read_settings(root).efforts["ROUTE_T1_EFFORT"] == value


def test_an_empty_or_missing_effort_is_the_default(root):
    table = routing.load(root / "factory" / "routing.yaml")
    set_line(root, "ROUTE_T3_EFFORT", "")
    assert routing.read_settings(root).effort(table.levels["T3"]) == ""
    drop_lines(root, *EFFORT_LINES)
    settings = routing.read_settings(root)
    assert settings.effort(table.levels["T3"]) == ""
    assert settings.effort(table.levels["T1"]) == ""
    assert settings.effort(table.levels["T0"]) == ""


SCORECARD = Path(__file__).parent / "data" / "models-scorecard-p5s14.json"
# The kinds spec 05, section 2, starts at T2 that the scorecard measures. T2 runs none of them
# today (the first scorecard moved them to T3: see test_routing.SPEC_TABLE), so T2's effort is
# judged on the work T2 is meant for. No other file lists them.
SPEC_T2_KINDS = ("unit-test", "single-file-fix")


def _keeps(cell):
    rule = cell.get("thresholds", {})
    return rule.get("baseline") is True or rule.get("keeps_kind") is True


def _kept(card, run, kinds):
    """How many of `kinds` the cell of `run` keeps."""
    return sum(_keeps(card["kinds"][kind]["models"].get(run, {})) for kind in kinds)


def test_the_shipped_efforts_follow_the_scorecard(root):
    """The shipped efforts come from the comparison of 2026-10-16 (P5-S14), by one rule. A local
    level: the word whose cell keeps the most kinds of the level, ties to the lower effort; T2
    runs no kind today, so it is judged on the kinds the spec starts at T2 (SPEC_T2_KINDS).
    T3: the lowest effort whose cell keeps every measured T3 kind. The fallback: `low` only
    when `haiku` was measured and kept its kinds. T4: empty, its kinds are judgment work and
    not measured."""
    card = json.loads(SCORECARD.read_text(encoding="utf-8"))
    assert all(eval_models.label(run) == run for run in card["models"])     # names only
    named = set(card["models"])          # and every other key that names a run is one of them
    assert all(set(entry["models"]) <= named for entry in card["kinds"].values())
    assert set(card["held_out"]["success_rate"]) <= named and set(card["reasons"]) <= named
    table = routing.load(ROOT / "factory" / "routing.yaml")
    settings = routing.read_settings(root)    # the shipped lines: the frontier profile's (#380)
    measured = list(card["kinds"])
    runs = set(card["models"])

    def kinds_of(level):
        return [kind for kind, at in table.kinds.items() if at == level and kind in measured]

    for level in ("T1", "T2"):
        role = settings.names[table.levels[level].role]
        spec = [kind for kind in SPEC_T2_KINDS if kind in measured] if level == "T2" else []
        kinds = kinds_of(level) or spec
        assert kinds, level
        words = [word for word in routing.EFFORTS if f"{role}@{word}" in runs]
        assert words, f"the scorecard measured no effort of {role}"
        best = max(words, key=lambda word: (_kept(card, f"{role}@{word}", kinds),
                                            -routing.EFFORTS.index(word)))
        assert settings.effort(table.levels[level]) == best, level

    alias = settings.names[table.levels["T3"].model]
    kinds = kinds_of("T3")
    keeping = [word for word in routing.FRONTIER_EFFORTS
               if f"{alias}@{word}" in runs and _kept(card, f"{alias}@{word}", kinds) == len(kinds)]
    assert settings.effort(table.levels["T3"]) == (keeping[0] if keeping else "")

    haiku = [run for run in runs if run.split("@")[0] == "haiku"]
    kept = any(_kept(card, run, measured) == len(measured) for run in haiku)
    assert settings.efforts["ROUTE_FALLBACK_EFFORT"] == ("low" if kept else "")
    assert settings.efforts["ROUTE_T4_EFFORT"] == ""
    assert not any(at == "T4" and kind in measured for kind, at in table.kinds.items())
    assert routing.check(table, card, settings) == []


def test_the_event_names_the_effort(root):
    set_line(root, "ROUTE_T1_EFFORT", "off")
    local = StandIn()
    routing.run_job(routing.Job("commit-message", write_input(root), "routine", "7"), root, {},
                    stand_ins(local=local), gh=ROUTINE)
    assert local.jobs[0].effort == "off"
    drop_lines(root, "ROUTE_T1_EFFORT")
    routing.run_job(routing.Job("commit-message", write_input(root), "routine", "7"), root, {},
                    stand_ins(), gh=ROUTINE)
    assert [line["data"]["effort"] for line in logged(root)] == ["off", "default"]


def test_the_fallback_runs_with_the_fallback_effort(t2_fix):
    set_line(t2_fix, "ROUTE_T2_EFFORT", "medium")
    set_line(t2_fix, "ROUTE_FALLBACK_EFFORT", "low")
    local, frontier = Steps((False, routing.NO_ANSWER_FAILURE, 0)), Steps((True, "", 0))
    routing.run_job(job_of(t2_fix), t2_fix, {}, stand_ins(local=local, frontier=frontier),
                    gh=ROUTINE, gate=Gate())
    assert local.jobs[0].effort == "medium"
    assert frontier.jobs[0].effort == "low"
    assert [line["data"]["effort"] for line in logged(t2_fix)] == ["medium", "low"]


def test_make_routes_shows_the_effort(root, capsys):
    set_line(root, "ROUTE_T3_EFFORT", "high")
    assert routing.main(["routes"], root=root, environ={}) == 0
    row = next(line for line in capsys.readouterr().out.splitlines() if line.startswith("docs "))
    assert "effort high" in row
    set_line(root, "ROUTE_T3_EFFORT", "")
    assert routing.main(["routes"], root=root, environ={}) == 0
    row = next(line for line in capsys.readouterr().out.splitlines() if line.startswith("docs "))
    assert "effort default" in row


# --- the runners apply the effort (P5-S12) -----------------------------------------------------

SETTINGS_VARIABLE = "QWEN_CODE_SYSTEM_SETTINGS_PATH"
EFFORT_MAP = '{"medium": "high", "off": null}'


def frontier_job(root, effort="", allow=()):
    return routing.Job("small-feature", write_input(root), "routine", "7", level="T3",
                       model="sonnet", cap_usd=0.5, effort=effort, allow=allow)


def test_the_frontier_command_adds_effort_only_when_set():
    plain = routing.frontier_command("p", "sonnet", 0.5)
    assert routing.frontier_command("p", "sonnet", 0.5, effort="") == plain
    assert "--effort" not in plain
    made = routing.frontier_command("p", "sonnet", 0.5, ("Bash(python3:*)",), effort="medium")
    assert made.count("--effort") == 1 and made[made.index("--effort") + 1] == "medium"
    assert made.index("--effort") < made.index("--allowedTools")
    assert made[made.index("--allowedTools") + 1:] == ["Bash(python3:*)"]


def test_run_frontier_passes_the_jobs_effort(root):
    seen = []

    def run(argv, **kwargs):
        seen.append(argv)
        return test_routing.Done(0, json.dumps({"result": "ok"}))

    routing.run_frontier(frontier_job(root, "high"), root, {"PATH": "/bin"}, run=run)
    routing.run_frontier(frontier_job(root), root, {"PATH": "/bin"}, run=run)
    assert seen[0][seen[0].index("--effort") + 1] == "high"
    assert "--effort" not in seen[1]


@pytest.mark.parametrize("effort", ["off", "on", "HIGH", "banana"])
def test_run_frontier_refuses_a_word_claude_code_does_not_take_before_it_starts(root, effort):
    calls = []
    with pytest.raises(routing.RoutingError) as caught:
        routing.run_frontier(frontier_job(root, effort), root, {},
                             run=lambda *a, **k: calls.append(a) or test_routing.Done(0, "{}"))
    assert calls == []
    assert FRONTIER_WORDS in str(caught.value)
    assert not re.search(rf"\b{effort}\b", str(caught.value))


def effort_project(root, fast_map=EFFORT_MAP, fast_extra='{"top_k": 20}'):
    (root / ".factory" / "local.env").write_text(
        "LOCAL_BASE_URL=" + test_routing.SERVER + "\nLOCAL_CODING_MODEL="
        + test_routing.STAND_IN_ID + "\nLOCAL_FAST_MODEL=small-one\n"
        + f"LOCAL_FAST_EXTRA_BODY={fast_extra}\nLOCAL_EFFORT_FAST={fast_map}\n",
        encoding="utf-8")
    (root / ".qwen").mkdir()
    (root / ".qwen" / "settings.json").write_text('{"model": {"name": "x"}}\n',
                                                 encoding="utf-8")


class Server:
    """A stand-in for Qwen Code and the model server behind it: it reads the per-run settings
    file the run names, as Qwen Code does, and answers 500 to the words it refuses."""

    def __init__(self, refuses=()):
        self.refuses, self.sent = refuses, []

    def __call__(self, argv, **kwargs):
        path = kwargs["env"].get(SETTINGS_VARIABLE)
        if path is None:
            self.sent.append(None)
            return self.answer(argv)
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        model = argv[argv.index("-m") + 1]
        [entry] = [item for item in data["modelProviders"]["openai"] if item["id"] == model]
        body = entry["generationConfig"]["extra_body"]
        self.sent.append(body)
        if body.get("reasoning_effort") in self.refuses:
            return test_routing.Done(1, json.dumps([
                {"type": "assistant", "message": {"id": "m1", "model": model, "content": []}},
                {"type": "result", "is_error": True,
                 "result": "[API Error: 500 Internal Server Error]",
                 "usage": {"input_tokens": 0, "output_tokens": 0}}]))
        return self.answer(argv)

    @staticmethod
    def answer(argv):
        model = argv[argv.index("-m") + 1]
        return test_routing.Done(0, json.dumps([
            {"type": "assistant", "message": {"id": "m1", "model": model, "content": []}},
            {"type": "result", "result": "the answer", "is_error": False,
             "usage": {"input_tokens": 9, "output_tokens": 3}}]))


def fast_job(root, effort):
    return routing.Job("commit-message", write_input(root), "routine", "7", level="T1",
                       model="fast", effort=effort)


def test_run_local_sends_the_mapped_word(root):
    effort_project(root)
    before = (root / ".qwen" / "settings.json").read_bytes()
    server = Server()
    for effort in ("medium", "off", "low", ""):
        outcome = routing.run_local(fast_job(root, effort), root,
                                    {"PATH": "/bin", SETTINGS_VARIABLE: str(root / "shell.json")},
                                    run=server)
        assert outcome.ok
    medium, off, low, default = server.sent
    assert medium == {"top_k": 20, "reasoning_effort": "high"}           # mapped
    assert off == {"top_k": 20, "chat_template_kwargs": {"enable_thinking": False}}   # null
    assert low == {"top_k": 20, "reasoning_effort": "low"}               # not in the map
    assert default is None              # nothing extra, and not the shell's own settings file
    assert (root / ".qwen" / "settings.json").read_bytes() == before


def test_the_per_run_settings_keep_both_roles_and_drop_the_roles_own_thinking_fields(root):
    effort_project(root, fast_extra='{"top_k": 20, "reasoning_effort": "max", '
                                    '"chat_template_kwargs": {"enable_thinking": true}}')
    seen = []

    def run(argv, **kwargs):
        path = Path(kwargs["env"][SETTINGS_VARIABLE])
        assert path.parent == Path(kwargs["env"]["HOME"])
        seen.append(json.loads(path.read_text(encoding="utf-8")))
        return Server.answer(argv)

    routing.run_local(fast_job(root, "low"), root, {}, run=run)
    [data] = seen
    assert list(data) == ["modelProviders"]
    entries = {item["id"]: item for item in data["modelProviders"]["openai"]}
    assert set(entries) == {test_routing.STAND_IN_ID, "small-one"}
    assert entries["small-one"]["generationConfig"]["extra_body"] == {
        "top_k": 20, "reasoning_effort": "low"}
    assert "extra_body" not in entries[test_routing.STAND_IN_ID]["generationConfig"]


def test_off_with_no_map_entry_is_thinking_off(root):
    effort_project(root, fast_map="{}")
    server = Server()
    routing.run_local(fast_job(root, "off"), root, {}, run=server)
    assert server.sent == [{"top_k": 20, "chat_template_kwargs": {"enable_thinking": False}}]


def test_a_refused_effort_says_where_to_map_it(root):
    effort_project(root, fast_map="{}")
    set_line(root, "ROUTE_T1_EFFORT", "medium")
    set_line(root, "ROUTE_FALLBACK_EFFORT", "low")
    server, frontier, said = Server(refuses=("medium",)), StandIn(), []
    local = lambda job, where, environ: routing.run_local(job, where, environ,  # noqa: E731
                                                          run=server)
    outcome = routing.run_job(routing.Job("commit-message", write_input(root), "routine", "7"),
                              root, {}, stand_ins(local=local, frontier=frontier), gh=ROUTINE,
                              say=said.append)
    first = logged(root)[0]["data"]
    assert (first["model"], first["effort"], first["fallback"]) == ("no answer", "medium", False)
    assert outcome.ok and outcome.fallback
    [line] = said
    assert "did not answer" in line and "LOCAL_EFFORT_FAST" in line and "medium" in line
    assert [job.effort for job in frontier.jobs] == ["low"]          # Review Focus 4


@pytest.mark.parametrize(("fast_map", "word"), [("{}", "off"), ('{"low": null}', "low")])
def test_no_map_hint_when_the_word_sent_is_off(root, fast_map, word):
    """Thinking off is the one word every local model takes: a model that gave no answer to
    it (server down, a timeout) gets no advice to map the word (final review M5)."""
    effort_project(root, fast_map=fast_map)
    down = lambda argv, **kwargs: test_routing.Done(1, "", "connection refused")  # noqa: E731
    outcome = routing.run_local(fast_job(root, word), root, {}, run=down)
    assert not outcome.ok
    assert "LOCAL_EFFORT_" not in outcome.error and "may not take" not in outcome.error
