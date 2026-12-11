"""Four readiness checks for a large repository (plan 7d, Task 5)."""
import json
from pathlib import Path

import pytest

import context_files
import readiness_size as rs
import source_size
from readiness import Context
from test_readiness import make_repo, tools, write

MAP = ("# Rules\n\n## Map\n\n| `cmd/` | the commands |\n| `pkg/` | the library |\n\n"
       "## Other\n")
FILES = {"cmd/a.go": "1\n", "pkg/b.go": "1\n"}


def ctx(repo):
    return Context(repo, tools())


def run(check, repo):
    return check(repo, ctx(repo))


def repo_with(tmp_path, files, config=None):
    tmp_path.mkdir(parents=True, exist_ok=True)
    files = dict(files)
    if config is not None:
        files[".factory/config.env"] = config
    return make_repo(tmp_path, files)


# --- the map

def test_map_pass(tmp_path):
    repo = repo_with(tmp_path, {**FILES, "AGENTS.md": MAP})
    assert run(rs.map_names_every_folder, repo) == ("pass", "")


def test_map_markers_pass(tmp_path):
    agents = (f"# R\n\n{context_files.MAP_BEGIN}\n| `cmd/` | x |\n| `pkg/` | y |\n"
              f"{context_files.MAP_END}\n")
    repo = repo_with(tmp_path, {**FILES, "AGENTS.md": agents})
    assert run(rs.map_names_every_folder, repo)[0] == "pass"


def test_map_missing_folder_named(tmp_path):
    repo = repo_with(tmp_path, {**FILES, "web/c.ts": "1\n", "AGENTS.md": MAP})
    result, reason = run(rs.map_names_every_folder, repo)
    assert result == "fail" and "web/" in reason and "cmd/" not in reason


def test_map_fill_in_fails(tmp_path):
    agents = MAP.replace("the commands", f"{context_files.FILL}: what it is>")
    repo = repo_with(tmp_path, {**FILES, "AGENTS.md": agents})
    result, reason = run(rs.map_names_every_folder, repo)
    assert result == "fail" and context_files.FILL in reason


def test_no_map_fails(tmp_path):
    repo = repo_with(tmp_path, {**FILES, "AGENTS.md": "# Rules\n"})
    assert run(rs.map_names_every_folder, repo)[0] == "fail"
    repo = repo_with(tmp_path / "none", FILES)
    assert run(rs.map_names_every_folder, repo)[0] == "fail"


def test_six_missing_shows_five_and_more(tmp_path):
    files = {f"f{n}/x.go": "1\n" for n in range(6)}
    repo = repo_with(tmp_path, {**files, "AGENTS.md": "# R\n## Map\n"})
    reason = run(rs.map_names_every_folder, repo)[1]
    assert "f4/" in reason and "f5/" not in reason and reason.endswith("and 1 more.")


def test_vendor_folder_not_required_in_the_map(tmp_path):
    repo = repo_with(tmp_path, {**FILES, "vendor/v.go": "1\n", "AGENTS.md": MAP})
    assert run(rs.map_names_every_folder, repo)[0] == "pass"


# --- the folder context files

def big(lines=None):
    return {"big/a.go": "1\n" * (lines or rs.PARTS_FROM_LINES + 1)}


def test_context_file_over_60_fails(tmp_path):
    repo = repo_with(tmp_path, {"pkg/AGENTS.md": "line\n" * 61, "cmd/AGENTS.md": "x\n" * 60})
    result, reason = run(rs.context_files_short, repo)
    assert result == "fail" and "pkg/AGENTS.md" in reason and "cmd/AGENTS.md" not in reason


def test_context_file_fill_in_fails(tmp_path):
    repo = repo_with(tmp_path, {"pkg/AGENTS.md": f"{context_files.FILL}: what>\n"})
    result, reason = run(rs.context_files_short, repo)
    assert result == "fail" and "pkg/AGENTS.md" in reason


def test_nested_three_deep_is_read(tmp_path):
    repo = repo_with(tmp_path, {"a/b/c/AGENTS.md": "line\n" * 61})
    assert "a/b/c/AGENTS.md" in run(rs.context_files_short, repo)[1]


def test_vendored_agents_file_is_ignored(tmp_path):
    repo = repo_with(tmp_path, {"a/vendor/lib/AGENTS.md": "line\n" * 500,
                                "pkg/AGENTS.md": "short\n"})
    assert run(rs.context_files_short, repo) == ("pass", "")


def test_big_repo_without_context_files_fails(tmp_path):
    repo = repo_with(tmp_path, big())
    result, reason = run(rs.context_files_short, repo)
    assert result == "fail" and "make context-files" in reason


def test_small_repo_without_context_files_passes(tmp_path):
    repo = repo_with(tmp_path, FILES)
    assert run(rs.context_files_short, repo) == ("pass", "")


# --- the gate parts

PARTS = ("GATE_PARTS=big\nPART_BIG_PATHS=big\nPART_BIG_LINT_CMD=true\n"
         "PART_BIG_TYPECHECK_CMD=true\nPART_BIG_TEST_CMD=true\n")


def test_small_repo_passes_without_parts(tmp_path):
    repo = repo_with(tmp_path, FILES, "GATE_PARTS=\n")
    result, reason = run(rs.gate_has_parts, repo)
    assert result == "pass" and reason.startswith("share: 0% of 2 lines")


def test_big_repo_without_parts_fails(tmp_path):
    repo = repo_with(tmp_path, big(), "GATE_PARTS=\n")
    result, reason = run(rs.gate_has_parts, repo)
    assert result == "fail"
    assert reason.startswith(f"over {rs.PARTS_FROM_LINES} lines of source and GATE_PARTS is "
                             "empty")


def test_big_repo_with_parts_passes_and_gives_the_share(tmp_path):
    repo = repo_with(tmp_path, {**big(300_000), "tools/t.go": "1\n" * 100_000}, PARTS)
    result, reason = run(rs.gate_has_parts, repo)
    assert (result, reason) == ("pass", "share: 75% of 400000 lines of source are in a gate "
                                        "part")


def test_big_repo_with_a_missing_part_path_fails_with_the_setting(tmp_path):
    repo = repo_with(tmp_path, big(), PARTS.replace("PART_BIG_PATHS=big", "PART_BIG_PATHS=gone"))
    result, reason = run(rs.gate_has_parts, repo)
    assert result == "fail" and "PART_BIG_PATHS" in reason


def test_big_repo_with_parts_the_gate_refuses_fails_with_the_gate_reason(tmp_path):
    # The gate stops (exit 2) on a part with no command for a required step.
    refused = PARTS.replace("PART_BIG_TEST_CMD=true\n", "PART_BIG_TEST_CMD=\n")
    repo = repo_with(tmp_path, big(), refused)
    result, reason = run(rs.gate_has_parts, repo)
    assert result == "fail"
    assert "PART_BIG_TEST_CMD is empty, but test is a required step" in reason


def test_small_repo_with_parts_the_gate_refuses_fails_with_the_gate_reason(tmp_path):
    refused = PARTS.replace("PART_BIG_TEST_CMD=true\n", "PART_BIG_TEST_CMD=\n")
    repo = repo_with(tmp_path, {**FILES, "big/a.go": "1\n"}, refused)
    result, reason = run(rs.gate_has_parts, repo)
    assert result == "fail"
    assert "PART_BIG_TEST_CMD is empty, but test is a required step" in reason


def test_limit_setting_is_read(tmp_path):
    repo = repo_with(tmp_path, big(50), "GATE_PARTS=\nGATE_PARTS_FROM_LINES=10\n")
    assert run(rs.gate_has_parts, repo)[0] == "fail"
    for value in ("0", "x", "-5", ""):
        repo = repo_with(tmp_path / f"v{value}", big(50), f"GATE_PARTS_FROM_LINES={value}\n")
        assert run(rs.gate_has_parts, repo)[0] == "pass", value


def test_counting_stops_past_the_limit(tmp_path, monkeypatch):
    files = {f"src/f{n}.go": "1\n" * 10 for n in range(10)}
    repo = repo_with(tmp_path, files, "GATE_PARTS_FROM_LINES=10\n")
    opened = []
    real = Path.read_bytes
    monkeypatch.setattr(Path, "read_bytes", lambda self: opened.append(self) or real(self))
    result, reason = run(rs.gate_has_parts, repo)
    assert result == "fail" and len(opened) < 10 and "20+ lines" in reason


def test_large_files_are_named_in_the_reason(tmp_path, monkeypatch):
    monkeypatch.setattr(source_size, "MAX_FILE_BYTES", 5)
    repo = repo_with(tmp_path, {"a/x.go": "1\n" * 10, "a/y.go": "1\n"})
    assert run(rs.gate_has_parts, repo)[1].endswith("; 1 file(s) over 2 MB not read")


# --- the time of the full gate

def gate_line(gate, ms, stage="changed", result="pass", cpu=None, mode="full"):
    data = {"mode": mode, "step": "test", "result": result, "duration_ms": ms, "gate_id": gate}
    if stage is not None:
        data["stage"] = stage
    if cpu is not None:
        data["cpu_ms"] = cpu
    return {"ts": "2026-10-20T00:00:00Z", "event": "check_step", "data": data}


def log_repo(tmp_path, lines, limit="15"):
    repo = repo_with(tmp_path, FILES, f"GATE_LIMIT_MINUTES={limit}\n")
    write(repo / ".factory/log/events.jsonl", "".join(json.dumps(line) + "\n" for line in lines))
    return repo


MIN = 60000


def test_median_of_last_ten_changed_runs(tmp_path):
    old = [gate_line(f"o{n}", 100 * MIN) for n in range(5)]
    new = [gate_line(f"n{n}", (n + 1) * MIN) for n in range(10)]
    result, reason = run(rs.gate_time_within_limit, log_repo(tmp_path, old + new))
    assert result == "pass" and reason.startswith("median:")
    assert "median: 5.5 minutes," in reason and "last 10 full gate runs" in reason
    assert "machine time" not in reason
    slow = [gate_line(f"s{n}", 20 * MIN) for n in range(10)]
    result, reason = run(rs.gate_time_within_limit, log_repo(tmp_path / "s", new + slow))
    assert result == "fail" and "20.0 minutes" in reason and "limit is 15" in reason


def test_pass_line_holds_median_machine_time_run_count_and_limit(tmp_path):
    lines = [gate_line(f"g{n}", 0.7 * MIN, cpu=7.1 * MIN) for n in range(3)]
    result, reason = run(rs.gate_time_within_limit, log_repo(tmp_path, lines, "30"))
    assert result == "pass"
    assert reason == ("median: 0.7 minutes, machine time median 7.1 minutes, "
                      "over the last 3 full gate runs; the limit is 30")


def test_complete_stage_runs_not_counted(tmp_path):
    lines = [gate_line(f"g{n}", MIN) for n in range(3)]
    lines += [gate_line(f"c{n}", 90 * MIN, stage="complete") for n in range(5)]
    assert run(rs.gate_time_within_limit, log_repo(tmp_path, lines))[0] == "pass"


def test_all_not_run_runs_not_counted(tmp_path):
    lines = [gate_line(f"g{n}", 30 * MIN) for n in range(2)]
    lines += [gate_line(f"x{n}", 0, result="not_run") for n in range(5)]
    assert run(rs.gate_time_within_limit, log_repo(tmp_path, lines))[0] == "unknown"


def test_old_lines_without_stage_count(tmp_path):
    lines = [gate_line(f"g{n}", 30 * MIN, stage=None) for n in range(3)]
    lines.append(gate_line("commit", 99 * MIN, mode="commit"))
    assert run(rs.gate_time_within_limit, log_repo(tmp_path, lines))[0] == "fail"


def test_fewer_than_three_runs_unknown(tmp_path):
    lines = [gate_line("a", MIN), gate_line("a", MIN), gate_line("b", MIN)]
    result, reason = run(rs.gate_time_within_limit, log_repo(tmp_path, lines))
    assert result == "unknown" and "2 full gate run" in reason


def test_no_log_unknown(tmp_path):
    repo = repo_with(tmp_path, FILES, "GATE_LIMIT_MINUTES=15\n")
    assert run(rs.gate_time_within_limit, repo)[0] == "unknown"


@pytest.mark.parametrize("limit", ["", "0", "x"])
def test_no_limit_unknown(tmp_path, limit):
    lines = [gate_line(f"g{n}", 99 * MIN) for n in range(3)]
    result, reason = run(rs.gate_time_within_limit, log_repo(tmp_path, lines, limit))
    assert result == "unknown" and "GATE_LIMIT_MINUTES" in reason


def test_over_limit_names_minutes_and_machine_time(tmp_path):
    lines = [gate_line(f"g{n}", 31 * MIN, cpu=124 * MIN) for n in range(3)]
    result, reason = run(rs.gate_time_within_limit, log_repo(tmp_path, lines))
    assert result == "fail"
    assert "31.0 minutes" in reason and "machine time median 124.0 minutes" in reason
