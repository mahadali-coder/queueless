"""What the docs template, the guides and the status page say about the code skeleton."""
import re
from pathlib import Path

import pytest

from make_helpers import phony_targets

ROOT = Path(__file__).resolve().parents[2]
TARGET = re.compile(r"^\.PHONY:(.*)$", re.MULTILINE)


def read(*parts):
    return ROOT.joinpath(*parts).read_text(encoding="utf-8")


def make_targets():
    return phony_targets()


def test_the_three_template_documents_exist_and_are_not_empty():
    for name in ("architecture", "developer-guide", "user-guide"):
        text = read("docs", "template", f"{name}.md")
        assert text.startswith("# "), name
        assert len(re.findall(r"^## ", text, re.MULTILINE)) >= 4, name


def test_the_template_architecture_links_to_the_decisions_folder():
    assert "docs/decisions/" in read("docs", "template", "architecture.md")


def test_the_decisions_folder_says_how_to_write_a_note():
    text = read("docs", "decisions", "README.md")
    for words in ("<YYYY-MM-DD>-<short-name>.md", "the date", "what was decided", "why",
                  "what was not chosen"):
        assert words in text, words


def test_agents_md_points_to_the_template():
    text = read("AGENTS.md")
    assert ("3. A feature is not done until its part of the docs is updated. "
            "A new project starts its docs from docs/template/.") in text
    # 60 until the map of the top folders came in (12 lines); the spec's target is 150
    # 70 until the production kit's folder got its row in the map
    # 92 once the table of what a person says came in (1.0.5, #335)
    # 93 for the table's override row (#347, the owner applies agents-md.patch)
    assert len(text.splitlines()) <= 93


def test_the_folder_rules_stay_short():
    for folder in ("backend", "frontend"):
        text = read(folder, "AGENTS.md")
        assert len([line for line in text.splitlines() if line.strip()]) <= 10, folder
        assert "make api-client" in text, folder
        assert "CHANGELOG.md" in text, folder


def test_the_gate_guide_names_every_setting_of_the_settings_file():
    guide = read("docs", "guides", "the-gate.md")
    keys = re.findall(r"^#?\s*([A-Z][A-Z0-9_]+)=", read(".factory", "config.env"), re.MULTILINE)
    assert "PRODUCT_PARTS" in keys and "GATE_FILES" in keys and "ROUTE_T1_ROLE" in keys
    for key in keys:
        assert key in guide, key


def test_the_gate_guide_says_what_runs_where_and_what_it_cannot_prove():
    guide = read("docs", "guides", "the-gate.md")
    for words in ("PRODUCT_PARTS", "only in the full", "no base to compare to",
                  "pull request of its own", "lock file", "braces", "2027-01-10",
                  "repository owner", "not run"):
        assert words in guide, words


def test_the_skeleton_guide_names_every_new_make_target():
    guide = read("docs", "guides", "code-skeleton.md")
    for target in ("make dev", "make test", "make api-client", "make mutation", "make check"):
        assert target in guide, target


def test_the_skeleton_guide_says_when_the_release_job_starts_and_what_is_not_verified():
    # Issue #406: after main's factory-check where FACTORY_RELEASE is on, or by hand.
    guide = read("docs", "guides", "code-skeleton.md")
    assert "## The release job" in guide
    part = guide.split("## The release job", 1)[1].split("\n## ", 1)[0]
    for words in ("`FACTORY_RELEASE` is `on`", "(`workflow_dispatch`), on `main` only",
                  "never counts", "Not verified", "was not run on GitHub yet"):
        assert words in part, words
    assert re.search(r"^## Limits$", guide, re.MULTILINE)
    limits = guide.split("\n## Limits\n", 1)[1]
    assert limits.lstrip().lower().startswith("- not verified")


def test_the_architecture_rules_are_numbered_1_to_10_without_a_gap():
    text = read("docs", "guides", "architecture-rules.md")
    numbers = [int(n) for n in re.findall(r"^(\d+)\. ", text, re.MULTILINE)]
    assert numbers == list(range(1, 11))
    rule_10 = re.search(r"^10\. (.*)$", text, re.MULTILINE).group(1)
    assert "already" in rule_10 and "names the existing one" in rule_10
    assert "Reviewer drivers and other adapter files under factory/ai-tools/<tool>/ may also " \
           "import from factory/scripts/ and from their own folder." in text
    assert "make api-client writes them." in text


def test_status_no_longer_says_the_skeleton_is_roadmap():
    text = read("docs", "STATUS.md")
    row = next(line for line in text.splitlines() if line.startswith("| 3 |"))
    assert "| Beta |" in row and "Roadmap" not in row and "not verified" in row.lower()
    (date,) = re.findall(r"^Last updated: (\d{4}-\d{2}-\d{2})\.$", text, re.MULTILINE)
    assert date >= "2026-10-11"         # the day the rows of plan 3b were last changed
    assert "Comes with the code skeleton" not in text


@pytest.mark.starter_only
def test_the_top_readme_says_what_the_skeleton_is_now():
    text = read("README.md")
    assert "make dev" in text
    assert "An empty FastAPI" not in text


def test_the_backend_and_frontend_readme_no_longer_say_empty():
    for folder in ("backend", "frontend"):
        text = read(folder, "README.md")
        assert "empty" not in text.lower(), folder
        assert "make dev" in text, folder
    assert "0.0.0" in read("frontend", "README.md")
    assert "CHANGELOG.md" in read("backend", "README.md")


def test_no_guide_names_a_make_target_that_does_not_exist():
    targets = make_targets()
    files = [ROOT / "README.md", ROOT / "AGENTS.md", *ROOT.glob("backend/*.md"),
             *ROOT.glob("frontend/*.md"), *ROOT.glob("docs/**/*.md")]
    for path in files:
        text = path.read_text(encoding="utf-8")
        spans = re.findall(r"`make ([a-z][a-z-]*)", text)
        spans += re.findall(r"^ {4}make ([a-z][a-z-]*)", text, re.MULTILINE)
        for name in spans:
            assert name in targets, f"{path.relative_to(ROOT)}: make {name}"


def test_every_path_in_the_skeleton_guide_exists():
    guide = read("docs", "guides", "code-skeleton.md")
    for path in re.findall(r"`((?:backend|frontend|factory|docs|\.github)/[\w./-]+)`", guide):
        if "<" in path or path.endswith("/") and not (ROOT / path).exists():
            continue
        assert (ROOT / path.rstrip("/")).exists(), path


# What a commit check runs and what only the full gate runs is read from product_check.py, and
# the status page and the gate guide are held to it.
def _checks_run(monkeypatch, tmp_path, base):
    import changelog_check
    import file_length
    import product_check as pc

    ran = set()

    def note(name, result=(0, "")):
        def stand_in(*args, **kwargs):
            ran.add(name)
            return result
        return stand_in

    monkeypatch.setattr(file_length, "report", note("file length rule"))
    monkeypatch.setattr(changelog_check, "report", note("changelog rule"))
    monkeypatch.setattr(pc, "coverage_rule", note("coverage rule"))
    monkeypatch.setattr(pc, "contract", note("contract check"))

    def run(command, cwd):
        if "playwright test" in command:
            ran.add("browser test")
        return 0, ""

    for names in pc.MARKERS.values():
        for name in names:
            (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / name).write_text("")
    config = {"PRODUCT_PARTS": "backend frontend", "CHANGELOG_RECORD": "on"}
    for step in pc.STEPS:
        assert pc.run_step(step, tmp_path, config, Path("gate"), base, run)[0] == 0
    return ran


def test_the_docs_say_which_checks_run_in_every_check_and_which_only_in_the_full_gate(
        monkeypatch, tmp_path):
    every = _checks_run(monkeypatch, tmp_path, None)
    full = _checks_run(monkeypatch, tmp_path, "origin/main")
    assert every == {"file length rule"}
    only_full = full - every
    assert only_full == {"coverage rule", "contract check", "browser test", "changelog rule"}

    row = next(line for line in read("docs", "STATUS.md").splitlines()
               if line.startswith("| 10 |"))
    clauses = row.split(". ")
    full_clause = next(c for c in clauses if "only in the full gate" in c)
    every_clause = next(c for c in clauses if "every check" in c)
    for name in only_full:
        assert name in full_clause, name
        assert name not in every_clause, name
    for name in every:
        assert name in every_clause and name not in full_clause, name

    table = read("docs", "guides", "the-gate.md")
    for name in every | only_full:
        line = next(line for line in table.splitlines()
                    if line.lower().startswith(f"| {name}"))
        wanted = "every mode" if name in every else "full mode only"
        assert wanted in line, (name, line)


# The sentences the final review of plan 3a found false (step P3-S7a).
def test_the_guides_say_the_home_page_shows_the_health_of_the_backend():
    start = read("docs", "guides", "code-skeleton.md").split("\n## ", 1)[0]
    assert "greeting" not in start and "health" in start
    assert "greeting" not in read("CHANGELOG.md")
    assert "Backend: {view.status}" in read("frontend", "components", "HealthStatus.tsx")


def test_the_gate_guide_says_what_a_person_sees_of_the_coverage_rule():
    guide = read("docs", "guides", "the-gate.md")
    assert "the output says so" not in guide
    assert "skipped without a message" not in guide
    import product_check as pc
    for line in (pc.NOT_RUN, pc.CHANGELOG_NOT_RUN):
        assert f"`{line}`" in guide, line
    assert "is changed, and no coverage report knows it" in guide


def test_the_gate_guide_gives_the_order_of_the_full_mode_as_the_code_has_it(monkeypatch):
    import check
    order: list[str] = []
    monkeypatch.setattr(check, "secret_scan", lambda *a: order.append("secret scan"))
    monkeypatch.setattr(check, "progress", lambda *a: order.append("progress check"))
    monkeypatch.setattr(check, "issue_link", lambda *a: order.append("issue link"))
    monkeypatch.setattr(check, "bring_gate_files", lambda *a: None)
    # Issue #347: the three spec steps run together, after the issue link.
    monkeypatch.setattr(check.spec_rules, "ids_step", lambda *a: order.append("the spec steps"))
    monkeypatch.setattr(check.spec_rules, "match_step", lambda *a: None)
    monkeypatch.setattr(check.spec_rules, "change_step", lambda *a: None)
    # Issues #424 and #426: the lock steps run before the gate brings its files.
    monkeypatch.setattr(check, "lock_agrees", lambda *a: order.append("`lock_agrees`"))
    monkeypatch.setattr(check, "lock_workspace", lambda *a: order.append("`lock_workspace`"))
    names = {"dep_audit": "package audit", "lint": "lint", "typecheck": "type check",
             "test": "tests"}
    monkeypatch.setattr(check, "run_configured", lambda step, *a: order.append(names[step]))
    check.run_full({"ISSUE_LINK": "required"}, (), Path("."), "", Path("."))
    assert order == ["secret scan", "progress check", "issue link", "the spec steps",
                     "`lock_agrees`", "`lock_workspace`", "package audit", "lint", "type check",
                     "tests"]
    assert f"the order is fixed: {', '.join(order)}." in read("docs", "guides", "the-gate.md")


def test_the_gate_guide_names_the_comments_that_switch_off_a_whole_file():
    guide = read("docs", "guides", "the-gate.md")
    for words in ("# pyright: basic", "# ruff: noqa", "// @ts-nocheck", "whole file",
                  "# pragma: no cover", "v8 ignore"):
        assert words in guide, words
    assert "on one line. A person" not in guide


def test_the_gate_guide_says_what_runs_before_the_gate_in_ci():
    part = read("docs", "guides", "the-gate.md").split("\n## In CI\n", 1)[1].split("\n## ", 1)[0]
    assert "No command runs in `work/` before the gate" in part
    assert "install-deps" in part
    readme = read("frontend", "README.md")
    assert "--with-deps" not in readme and "install-deps" in readme


def no_sudo_row(text):
    row = next(line for line in text.splitlines() if line.startswith("| `--no-sudo`"))
    assert "Never asks for `sudo` and never uses it" in row, row
    assert "no system command" not in row.lower(), row


def test_the_installer_guide_says_what_no_sudo_does_as_root():
    no_sudo_row(read("docs", "guides", "installing.md"))
    guide = read("docs", "guides", "installing.md")
    assert "As root" in next(line for line in guide.splitlines()
                             if line.startswith("| `--no-sudo`"))
    assert "No system command runs in CI either" not in guide


def test_the_backend_readme_says_which_setting_stops_the_start():
    text = read("backend", "README.md")
    assert "A bad value stops the start" not in text
    assert "A bad `LOG_LEVEL` stops the start" in text and "`APP_ENV` takes any value" in text
    assert "A bad value stops the start" not in read("docs", "guides", "code-skeleton.md")


def test_status_says_the_gate_with_the_product_parts_runs_in_ci_on_main():
    # It said "not yet seen in CI" until the merge of plan 3a; since then main runs it.
    row = next(line for line in read("docs", "STATUS.md").splitlines()
               if line.startswith("| 9 |"))
    assert "not yet seen in CI" not in row
    assert "runs them in CI on main" in row


def test_the_gate_guide_names_the_source_endings_of_product_paths():
    import product_paths

    text = read("docs", "guides", "the-gate.md")
    (line,) = [line for line in text.splitlines() if line.startswith("- Product paths:")]
    assert set(re.findall(r"`(\.\w+)`", line)) - {".css", ".json", ".svg"} == set(
        product_paths.SOURCE_KINDS)
    assert "backend/src/" in line and "product_paths.py" in line
    assert "`.css`" in line     # said to be no source file
    assert "needs_changelog" in line and "is_product" in line
