"""`make release-check`: one fresh clone of one exact commit, every step.

Every repository here is made inside the test. The words of the list are made up, and the
private addresses are built at run time, so that the leak check of this repository finds
nothing in this file.
"""
import datetime
import os
import re
import stat
import subprocess
from pathlib import Path

import pytest

import release_check as rc
from gate_helpers import fake_key, git

WORD = "secretword"
OTHER = "othername"


def address():
    return ".".join(("10", "20", "30", "40"))


def commit_all(root, message, *extra):
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", message, *extra)
    return git(root, "rev-parse", "HEAD").strip()


@pytest.fixture
def plain(tmp_path):
    """A small repository that is not a starter, with a LICENSE, that passes steps 1-5."""
    root = tmp_path / "plain"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "user.email", "dev@example.test")
    git(root, "config", "user.name", "Dev")
    (root / "LICENSE").write_text("All rights reserved.\n")
    (root / "a.txt").write_text("plain\n")
    commit_all(root, "First")
    return root


@pytest.fixture
def denylist(tmp_path):
    path = tmp_path / "list" / "words.txt"
    path.parent.mkdir()
    path.write_text(f"{WORD}\n{OTHER}\n")
    return path


def run_main(capsys, tmp_path, *args):
    log = tmp_path / "out" / "check.log"
    code = rc.main([*args, "--log", str(log)])
    out, err = capsys.readouterr()
    text = log.read_text() if log.exists() else ""
    return code, out, err, text


def step_line(log, n, name):
    return next(line for line in log.splitlines() if line.startswith(f"step {n} {name}:"))


def fake_tool(folder: Path, name: str, body: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


# --- the command ------------------------------------------------------------------------------

def test_no_denylist_stops_before_clone(plain, tmp_path, capsys, monkeypatch):
    def no_clone(*_args):
        raise AssertionError("cloned without a word list")
    monkeypatch.setattr(rc, "fresh_clone", no_clone)
    code = rc.main(["--source", str(plain), "--test", "true"])
    assert code == 2
    assert "DENYLIST" in capsys.readouterr().err


def test_first_lines_commit_tag_date(plain, denylist, tmp_path, capsys):
    head = git(plain, "rev-parse", "HEAD").strip()
    git(plain, "tag", "v1.0")
    _, _, _, log = run_main(capsys, tmp_path, "--denylist", str(denylist), "--source", str(plain),
                            "--test", "true")
    lines = log.splitlines()
    assert lines[0] == f"commit {head}"
    assert lines[1] == "tag: v1.0"
    today = datetime.datetime.now(datetime.UTC).date().isoformat()
    assert lines[2] == f"date: {today}"
    assert lines[-1] == "result: pass"


@pytest.mark.parametrize("tags, line", [((), "tag: none"), (("v1", "v1.0.0"), "tag: ambiguous"),
                                        (("other",), "tag: none")])
def test_first_lines_tag_none_and_ambiguous(plain, denylist, tmp_path, capsys, tags, line):
    for tag in tags:
        git(plain, "tag", tag)
    _, _, _, log = run_main(capsys, tmp_path, "--denylist", str(denylist), "--source", str(plain),
                            "--test", "true")
    assert log.splitlines()[1] == line


def test_ref_commit_is_checked_not_main(plain, denylist, tmp_path, capsys):
    first = git(plain, "rev-parse", "HEAD").strip()
    (plain / "later.txt").write_text(f"a {WORD} here\n")
    commit_all(plain, "Later")
    code, _, _, log = run_main(capsys, tmp_path, "--denylist", str(denylist), "--source",
                               str(plain), "--ref", first, "--test", "true")
    assert log.splitlines()[0] == f"commit {first}"
    assert "later.txt" not in log
    assert code == 0, log


def test_folder_source_is_fresh_clone(plain, denylist, tmp_path, capsys):
    (plain / "untracked.txt").write_text(f"{WORD}\n")
    code, _, _, log = run_main(capsys, tmp_path, "--denylist", str(denylist), "--source",
                               str(plain), "--test", "true")
    assert "untracked.txt" not in log
    assert code == 0, log
    assert git(plain, "status", "--porcelain").strip() == "?? untracked.txt"


def test_not_a_starter_needs_test(plain, denylist, tmp_path, capsys):
    code, _, _, log = run_main(capsys, tmp_path, "--denylist", str(denylist), "--source",
                               str(plain))
    assert "not applicable" in step_line(log, 6, "build")
    assert "not applicable" in step_line(log, 7, "new project")
    assert "not run" in step_line(log, 6, "test")
    assert log.splitlines()[-1] == "result: fail"
    assert code == 1


def test_any_fail_or_not_run_fails_command(plain, denylist, tmp_path, capsys):
    code, _, _, log = run_main(capsys, tmp_path, "--denylist", str(denylist), "--source",
                               str(plain), "--test", "false")
    assert "fail" in step_line(log, 6, "test")
    assert code == 1 and log.splitlines()[-1] == "result: fail"
    code, _, _, log = run_main(capsys, tmp_path, "--denylist", str(denylist), "--source",
                               str(plain), "--test", "true")
    assert code == 0 and log.splitlines()[-1] == "result: pass"


def test_no_skip_flag(plain, denylist):
    with pytest.raises(SystemExit) as stopped:
        rc.main(["--denylist", str(denylist), "--source", str(plain), "--skip", "3"])
    assert stopped.value.code == 2


def test_each_step_prints_time(plain, denylist, tmp_path, capsys):
    _, out, _, log = run_main(capsys, tmp_path, "--denylist", str(denylist), "--source",
                              str(plain), "--test", "true")
    steps = [line for line in log.splitlines() if line.startswith("step ")]
    assert {line.split()[1] for line in steps} == {"1", "2", "3", "4", "5", "6", "7"}
    for line in steps:
        assert re.search(r": (pass|fail|not run|not applicable) \(\d+\.\d s\)$", line), line
        assert line in out


def test_no_github_call(plain, denylist, tmp_path, capsys, monkeypatch):
    marker = tmp_path / "gh-called"
    bin_dir = tmp_path / "bin"
    fake_tool(bin_dir, "gh", f"touch {marker}\nexit 1\n")
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    code, _, _, log = run_main(capsys, tmp_path, "--denylist", str(denylist), "--source",
                               str(plain), "--test", "true")
    assert code == 0, log
    assert not marker.exists()


def test_step2_not_run_when_setup_failed(plain, denylist, tmp_path, capsys):
    fake_tool(plain, "bootstrap.sh", "echo base tool missing\nexit 1\n")
    (plain / "factory").mkdir()
    (plain / "factory" / "factory.mk").write_text("# made up\n")
    commit_all(plain, "A starter")
    code, _, _, log = run_main(capsys, tmp_path, "--denylist", str(denylist), "--source",
                               str(plain))
    assert "fail" in step_line(log, 6, "build")
    assert "not run" in step_line(log, 2, "licences")
    assert "not run" in step_line(log, 7, "new project")
    assert code == 1


# --- step 1: tracked files --------------------------------------------------------------------

def _forced_ignored(root):
    (root / ".gitignore").write_text("*.log\n")
    (root / "x.log").write_text("log\n")
    git(root, "add", ".gitignore")
    git(root, "add", "-f", "x.log")


def _link_out(root):
    os.symlink("../../outside.txt", root / "link.txt")


def _no_licence(root):
    (root / "LICENSE").unlink()


def _tools_without_licence(root):
    (root / "factory").mkdir()
    (root / "factory" / "tools.yaml").write_text(
        "- name: one\n  version: \"1\"\n  licence: MIT\n- name: two\n  version: \"2\"\n")


CASES = {
    "forced ignored file": _forced_ignored,
    "link out of the repo": _link_out,
    "sqlite file": lambda root: (root / "x.sqlite3").write_text("x"),
    "db file": lambda root: (root / "data.db").write_text("x"),
    "env file": lambda root: (root / ".env.local").write_text("A=1\n"),
    "bare env file": lambda root: (root / ".env").write_text("A=1\n"),
    "no licence": _no_licence,
    "tools entry without licence": _tools_without_licence,
    "empty licence": lambda root: (root / "LICENSE").write_text(""),
    "tools file not a list": lambda root: (root / "factory").mkdir() or
    (root / "factory" / "tools.yaml").write_text("name: one\nlicence: MIT\n"),
}


@pytest.mark.parametrize("case", sorted(CASES))
def test_step1_each_case_fails_alone(plain, case):
    assert rc.step1_tracked(plain).state == "pass"
    CASES[case](plain)
    commit_all(plain, case)
    result = rc.step1_tracked(plain)
    assert result.state == "fail", case
    assert len(result.lines) == 1, result.lines


def test_step1_env_example_and_link_inside_pass(plain):
    (plain / ".env.example").write_text("A=\n")
    os.symlink("a.txt", plain / "inside.txt")
    commit_all(plain, "Example")
    assert rc.step1_tracked(plain).state == "pass"


# --- step 2: licences -------------------------------------------------------------------------

UV_LOCK = """version = 1
requires-python = ">=3.13"

[[package]]
name = "known-one"
version = "1.0"
source = { registry = "https://pypi.org/simple" }

[[package]]
name = "blank_two"
version = "2.0"
source = { registry = "https://pypi.org/simple" }

[[package]]
name = "the-project"
version = "0.1.0"
source = { virtual = "." }
"""


def _installed(venv: Path, name: str, version: str, headers: str):
    info = venv / "lib" / "python3.13" / "site-packages" / f"{name}-{version}.dist-info"
    info.mkdir(parents=True)
    (info / "METADATA").write_text(f"Metadata-Version: 2.4\nName: {name}\nVersion: {version}\n"
                                   f"{headers}\n")


@pytest.fixture
def locked(plain):
    (plain / "backend").mkdir()
    (plain / "backend" / "uv.lock").write_text(UV_LOCK)
    commit_all(plain, "Lock")
    venv = plain / "backend" / ".venv"
    _installed(venv, "known_one", "1.0", "License-Expression: MIT")
    _installed(venv, "blank-two", "2.0", "")
    return plain


def test_step2_after_setup_reads_installed_metadata(locked):
    result = rc.step2_licences(locked, starter=False)
    assert result.state == "fail"
    text = "\n".join(result.lines)
    assert "backend/uv.lock known-one 1.0 MIT" in text
    assert "backend/uv.lock blank_two 2.0 unknown" in text
    assert "the-project" not in text


@pytest.mark.parametrize("headers, licence", [
    ("License: BSD-3-Clause", "BSD-3-Clause"),
    ("License: " + "x" * 61, "unknown"),
    ("Classifier: License :: OSI Approved :: MIT License", "MIT License"),
    ("License: UNKNOWN", "unknown"),
])
def test_step2_licence_from_metadata_order(plain, headers, licence):
    (plain / "uv.lock").write_text(UV_LOCK.split("[[package]]\nname = \"blank_two\"")[0])
    commit_all(plain, "Lock")
    _installed(plain / ".venv", "known-one", "1.0", headers)
    result = rc.step2_licences(plain, starter=False)
    assert f"uv.lock known-one 1.0 {licence}" in result.lines


def test_step2_installs_when_missing(plain, tmp_path, monkeypatch):
    (plain / "backend").mkdir()
    (plain / "backend" / "uv.lock").write_text(UV_LOCK)
    (plain / "frontend").mkdir()
    (plain / "frontend" / "pnpm-lock.yaml").write_text("lockfileVersion: '9.0'\n")
    commit_all(plain, "Locks")
    calls = tmp_path / "calls.txt"
    bin_dir = tmp_path / "bin"
    fake_tool(bin_dir, "uv", f'echo "uv $*" >> {calls}\n')
    fake_tool(bin_dir, "pnpm", f'echo "pnpm $*" >> {calls}\n'
              'case "$1" in licenses) echo \'{"MIT": [{"name": "left-pad", '
              '"versions": ["1.3.0"], "license": "MIT"}]}\';; esac\n')
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    result = rc.step2_licences(plain, starter=False)
    made = calls.read_text().splitlines()
    assert f"uv sync --frozen --project {plain / 'backend'}" in made
    assert "pnpm install --frozen-lockfile --ignore-scripts" in made
    assert made.index("pnpm install --frozen-lockfile --ignore-scripts") < made.index(
        "pnpm licenses list --json")
    assert "frontend/pnpm-lock.yaml left-pad 1.3.0 MIT" in result.lines


@pytest.mark.parametrize("version, state", [("2.0", "pass"), ("2.1", "fail")])
def test_step2_notes_apply_only_to_exact_version(locked, version, state):
    (locked / "factory").mkdir()
    (locked / "factory" / "licence-notes.yaml").write_text(
        f"- package: blank_two\n  version: \"{version}\"\n  licence: Apache-2.0\n"
        "  source: https://example.test/licence\n")
    commit_all(locked, "Notes")
    result = rc.step2_licences(locked, starter=False)
    assert result.state == state
    if state == "pass":
        assert "backend/uv.lock blank_two 2.0 Apache-2.0 (from notes)" in result.lines


def test_step2_lists_tools(plain):
    _tools_without_licence(plain)
    commit_all(plain, "Tools")
    result = rc.step2_licences(plain, starter=True)
    assert "factory/tools.yaml one 1 MIT" in result.lines
    assert "factory/tools.yaml two 2 unknown" in result.lines
    assert result.state == "fail"


# --- step 3: secrets --------------------------------------------------------------------------

def test_step3_secret_in_old_commit_fails(plain):
    (plain / "key.txt").write_text(f"aws_access_key_id = {fake_key()}\n")
    commit_all(plain, "Key")
    (plain / "key.txt").unlink()
    head = commit_all(plain, "No key")
    assert rc.step3_secrets(plain, head).state == "fail"


def test_step3_clean_history_passes(plain):
    head = git(plain, "rev-parse", "HEAD").strip()
    assert rc.step3_secrets(plain, head).state == "pass"


# --- step 4: leaks ----------------------------------------------------------------------------

def _in_diff(root, text):
    (root / "b.txt").write_text(f"one {text} two\n")
    found = commit_all(root, "Add b")
    (root / "b.txt").unlink()
    commit_all(root, "Remove b")
    return found


def _in_message(root, text):
    (root / "c.txt").write_text("c\n")
    return commit_all(root, f"Note about {text}")


def _tag_name(root, text):
    git(root, "tag", f"v1-{text}")
    return None


def _tag_message(root, text):
    git(root, "tag", "-a", "v2", "-m", f"Release for {text}")
    return None


@pytest.mark.parametrize("where", [_in_diff, _in_message, _tag_name, _tag_message])
@pytest.mark.parametrize("kind", ["word", "address"])
def test_history_match_removed_later_still_fails(plain, denylist, where, kind):
    text = WORD.upper() if kind == "word" else address()
    found = where(plain, text)
    head = commit_all(plain, "Later", "--allow-empty")
    result = rc.step4_leaks(plain, head, denylist)
    assert result.state == "fail", result.lines
    if found:
        assert any(found in line for line in result.lines), result.lines
    else:
        assert any(line.startswith("tag ") for line in result.lines), result.lines


def test_step4_whole_words_only(plain, denylist):
    (plain / "d.txt").write_text(f"{WORD}s and x{WORD} and {WORD}_x\n")
    head = commit_all(plain, "Near misses")
    assert rc.step4_leaks(plain, head, denylist).state == "pass"


def test_step4_tracked_file_named_by_path_and_line(plain, denylist):
    (plain / "e.txt").write_text(f"first\nthe {WORD}.\n")
    head = commit_all(plain, "Word")
    result = rc.step4_leaks(plain, head, denylist)
    assert result.state == "fail"
    assert any(line.startswith("file e.txt:2: ") for line in result.lines), result.lines


def test_uv_lock_address_skipped(plain, denylist):
    (plain / "backend").mkdir()
    (plain / "backend" / "uv.lock").write_text(f"# {address()}\n")
    head = commit_all(plain, "Lock")
    assert rc.step4_leaks(plain, head, denylist).state == "pass"
    (plain / "f.txt").write_text(f"{address()}\n")
    head = commit_all(plain, "Address")
    assert rc.step4_leaks(plain, head, denylist).state == "fail"


def test_denylist_words_never_printed(plain, denylist, tmp_path, capsys):
    (plain / "g.txt").write_text(f"the {WORD} is here\n")
    commit_all(plain, "Word")
    code, out, err, log = run_main(capsys, tmp_path, "--denylist", str(denylist), "--source",
                                   str(plain), "--test", "true")
    assert code == 1
    assert "g.txt" in log and WORD in log
    for text in (out, err, log):
        assert OTHER not in text.lower()
    assert str(denylist) not in out + err + log


def _home_config(tmp_path, monkeypatch, text):
    """A HOME whose git config hides something, as a person's own config could."""
    home = tmp_path / "home"
    home.mkdir()
    (home / ".gitconfig").write_text(text)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))


@pytest.fixture
def rooted(tmp_path):
    """A repository whose first commit adds a list word and a secret, both removed later."""
    root = tmp_path / "rooted"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "user.email", "dev@example.test")
    git(root, "config", "user.name", "Dev")
    (root / "first.txt").write_text(f"the {WORD}\naws_access_key_id = {fake_key()}\n")
    commit_all(root, "First")
    (root / "first.txt").write_text("clean\n")
    return root, commit_all(root, "Clean")


def test_user_git_config_cannot_hide_the_root_commit(rooted, tmp_path, monkeypatch, denylist):
    root, head = rooted
    _home_config(tmp_path, monkeypatch, "[log]\n\tshowRoot = false\n")
    assert rc.step4_leaks(root, head, denylist).state == "fail"
    assert rc.step3_secrets(root, head).state == "fail"


def test_user_textconv_cannot_rewrite_history(plain, tmp_path, monkeypatch, denylist):
    (plain / ".gitattributes").write_text("*.txt diff=hide\n")
    (plain / "h.txt").write_text(f"the {WORD}\n")
    commit_all(plain, "Word")
    (plain / "h.txt").unlink()
    head = commit_all(plain, "Removed")
    _home_config(tmp_path, monkeypatch, "[diff \"hide\"]\n\ttextconv = sh -c 'echo nothing'\n")
    assert rc.step4_leaks(plain, head, denylist).state == "fail"


def test_path_name_renamed_later_still_fails(plain, denylist):
    (plain / f"{WORD}-notes.md").write_text("plain words\n")
    found = commit_all(plain, "Notes")
    git(plain, "mv", f"{WORD}-notes.md", "notes.md")
    head = commit_all(plain, "Rename")
    result = rc.step4_leaks(plain, head, denylist)
    assert result.state == "fail", result.lines
    assert any(line.startswith(f"commit {found} path: ") for line in result.lines), result.lines


def test_path_name_at_the_commit_fails(plain, denylist):
    (plain / "docs").mkdir()
    (plain / "docs" / f"{WORD}.md").write_text("plain words\n")
    head = commit_all(plain, "Notes")
    result = rc.step4_leaks(plain, head, denylist)
    assert any(line.startswith("file docs/") and line.endswith(": name")
               for line in result.lines), result.lines


def test_people_names_and_emails_are_checked(plain, denylist):
    (plain / "p.txt").write_text("p\n")
    git(plain, "add", "-A")
    git(plain, "-c", f"user.email=dev@{WORD}.example.test", "commit", "-q", "-m", "P")
    head = git(plain, "rev-parse", "HEAD").strip()
    result = rc.step4_leaks(plain, head, denylist)
    assert result.state == "fail"
    assert any(line.startswith("person: ") for line in result.lines), result.lines


def test_uv_lock_skip_is_by_exact_name(plain, denylist):
    (plain / "notuv.lock").write_text(f"{address()}\n")
    head = commit_all(plain, "Not a uv lock")
    assert rc.step4_leaks(plain, head, denylist).state == "fail"


def test_blank_word_list_counts_as_empty(plain, tmp_path, capsys):
    blank = tmp_path / "blank.txt"
    blank.write_text("\n   \n\t\n")
    assert rc.main(["--denylist", str(blank), "--source", str(plain), "--test", "true"]) == 2
    assert "empty" in capsys.readouterr().err


def test_a_broken_file_is_a_fail_with_a_reason(plain, denylist, tmp_path, capsys):
    (plain / "factory").mkdir()
    (plain / "factory" / "tools.yaml").write_text("- name: [one\n")
    commit_all(plain, "Broken tools file")
    code, out, err, log = run_main(capsys, tmp_path, "--denylist", str(denylist), "--source",
                                   str(plain), "--test", "true")
    assert code == 1
    assert "fail" in step_line(log, 1, "tracked files")
    assert "Traceback" not in out + err + log
    assert log.splitlines()[-1] == "result: fail"


# --- step 5: people and links -----------------------------------------------------------------

def test_step5_lists_trailers_authors_hosts(plain):
    (plain / "h.txt").write_text("h\n")
    git(plain, "add", "-A")
    message = ("Change h\n\nSee https://docs.example.test/page for why.\n\n"
               "Reviewed-by: Rev One <rev@example.test>\n"
               "Signed-off-by: Dev <dev@example.test>\n"
               "Co-Authored-By: Helper <helper@example.test>\n"
               "Session: https://sessions.example.test/abc\n")
    subprocess.run(["git", "-C", str(plain), "-c", "user.name=Other Person", "-c",
                    "user.email=other@example.test", "commit", "-q", "-F", "-"],
                   input=message, text=True, check=True)
    head = git(plain, "rev-parse", "HEAD").strip()
    result = rc.step5_people_and_links(plain, head)
    assert result.state == "pass"
    for line in ("Dev <dev@example.test>", "Other Person <other@example.test>",
                 "Reviewed-by: Rev One <rev@example.test>",
                 "Signed-off-by: Dev <dev@example.test>",
                 "Co-Authored-By: Helper <helper@example.test>",
                 "Session: https://sessions.example.test/abc",
                 "docs.example.test", "sessions.example.test"):
        assert any(got.strip() == line for got in result.lines), (line, result.lines)
