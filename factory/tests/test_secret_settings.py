"""The project's own secret-scan settings (issue #124): an allowlist and a baseline that live
in `.factory/`, beside the factory's `factory/gitleaks.toml`, and come from the gate's folder."""
import json
import os
import tomllib
from pathlib import Path

import pytest

import check
import secret_settings
from gate_helpers import fake_key, git, run_with_gate, settings
from install_helpers import git as installer_git
from install_helpers import install, plain_project

SCAN = {"SECRET_SCAN_CMD": "gitleaks",
        "REQUIRED_STEPS": "lint typecheck test secret_scan dep_audit"}
ALLOW_TESTDATA = ('[[allowlists]]\ndescription = "Made-up keys of the tests"\n'
                  "paths = ['''(^|/)testdata/''']\n")


def commit(repo, message="Change"):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message, "-m", "Step: P1-S1")


def put(folder: Path, name: str, text: str) -> None:
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def key_line(key=None):
    return f"aws_access_key_id = {key or fake_key()}\n"


def gate_run(capsys, repo, tmp_path, gate, *args):
    return run_with_gate(capsys, repo, settings(tmp_path, **SCAN), gate, *args)


def test_a_made_up_key_under_testdata_passes_with_the_project_allowlist(capsys, repo, tmp_path):
    put(repo, "pkg/testdata/key.txt", key_line())
    put(repo, secret_settings.PROJECT_FILE, ALLOW_TESTDATA)
    commit(repo)
    code, out, err = gate_run(capsys, repo, tmp_path, repo, "--full")
    assert (code, err) == (0, "")
    assert "pass     secret_scan (" in out


def test_without_the_allowlist_the_same_key_fails(capsys, repo, tmp_path):
    put(repo, "pkg/testdata/key.txt", key_line())
    commit(repo)
    code, out, _ = gate_run(capsys, repo, tmp_path, repo, "--full")
    assert code == 2
    assert "fail     secret_scan (" in out


def test_the_allowlist_adds_to_the_factory_settings_and_does_not_replace_them(
        capsys, repo, tmp_path):
    put(repo, "pkg/testdata/key.txt", key_line())
    put(repo, "src/settings.txt", key_line())
    put(repo, secret_settings.PROJECT_FILE, ALLOW_TESTDATA)
    commit(repo)
    code, _, err = gate_run(capsys, repo, tmp_path, repo, "--full")
    assert code == 2
    assert "src/settings.txt" in err
    assert "testdata" not in err


def test_the_commit_check_reads_the_project_allowlist_too(capsys, repo, tmp_path):
    put(repo, secret_settings.PROJECT_FILE, ALLOW_TESTDATA)
    commit(repo)
    put(repo, "pkg/testdata/key.txt", key_line())
    git(repo, "add", "-A")
    code, out, err = gate_run(capsys, repo, tmp_path, repo, "--commit")
    assert (code, err) == (0, "")
    assert "pass     secret_scan (" in out


def test_a_change_cannot_hide_its_secret_by_editing_the_allowlist(capsys, repo, tmp_path):
    # In CI the gate is the default branch, in another folder. Its copy has no allowlist; the
    # change adds one that would let its own key through.
    gate = tmp_path / "gate"
    gate.mkdir()
    put(repo, "pkg/testdata/key.txt", key_line())
    put(repo, secret_settings.PROJECT_FILE, ALLOW_TESTDATA)
    commit(repo)
    code, out, _ = gate_run(capsys, repo, tmp_path, gate, "--full")
    assert code == 2
    assert "fail     secret_scan (" in out


def test_a_change_cannot_hide_its_secret_by_adding_a_baseline(capsys, repo, tmp_path):
    gate = tmp_path / "gate"
    gate.mkdir()
    put(repo, "leak.txt", key_line())
    commit(repo)
    assert take(capsys, repo) == 0
    commit(repo, "Add a baseline")
    code, out, _ = gate_run(capsys, repo, tmp_path, gate, "--full")
    assert code == 2
    assert "fail     secret_scan (" in out


def test_the_allowlist_on_the_default_branch_is_used_for_the_change(capsys, repo, tmp_path):
    gate = tmp_path / "gate"
    put(gate, secret_settings.PROJECT_FILE, ALLOW_TESTDATA)
    put(repo, "pkg/testdata/key.txt", key_line())
    commit(repo)
    code, out, err = gate_run(capsys, repo, tmp_path, gate, "--full")
    assert (code, err) == (0, "")
    assert "pass     secret_scan (" in out


@pytest.mark.parametrize("text", [
    "[extend]\ndisabledRules = ['aws-access-token']\n",
    "[[rules]]\nid = 'mine'\nregex = '''x'''\n",
    "title = 'mine'\n",
    "[[allowlists]]\nregexes = ['''.*''']\nreason = 'unknown key'\n",
    "[[allowlists]]\npaths = '^testdata/'\n",
    "[[allowlists]\n",
])
def test_a_project_file_that_is_more_than_allowlists_fails_the_scan(capsys, repo, tmp_path,
                                                                     text):
    put(repo, secret_settings.PROJECT_FILE, text)
    commit(repo)
    code, out, err = gate_run(capsys, repo, tmp_path, repo, "--full")
    assert code == 2
    assert "fail     secret_scan (" in out
    assert secret_settings.PROJECT_FILE in err


@pytest.mark.parametrize("pattern", [
    "", ".*", ".", ".+", "^", "$", "(?s).*", "(?i).*", "[\\s\\S]", "\\w*", ".?", "^.*$",
    "(a|)", "x?",
])
@pytest.mark.parametrize("key", ["paths", "regexes"])
def test_a_pattern_that_matches_everything_is_refused(key, pattern):
    text = f"[[allowlists]]\n{key} = ['''^testdata/''', {json.dumps(pattern)}]\n"
    with pytest.raises(secret_settings.SettingsError, match="everything"):
        secret_settings.allowlists(text)


@pytest.mark.parametrize("words", [["A"], ["ok-word", "ab"], [""]])
def test_a_stopword_shorter_than_three_characters_is_refused(words):
    with pytest.raises(secret_settings.SettingsError, match="stopword"):
        secret_settings.allowlists(f"[[allowlists]]\nstopwords = {json.dumps(words)}\n")


def test_narrow_patterns_and_stopwords_are_taken():
    text = ("[[allowlists]]\npaths = ['''(^|/)testdata/''', '''_test\\.go$''']\n"
            "regexes = ['''EXAMPLE''']\nstopwords = ['example']\n")
    assert "testdata" in secret_settings.allowlists(text)


@pytest.mark.parametrize("make", ["folder", "fifo"])
@pytest.mark.parametrize("name", [secret_settings.PROJECT_FILE, secret_settings.BASELINE_FILE])
def test_a_project_path_that_is_not_a_plain_file_fails(tmp_path, make, name):
    path = tmp_path / name
    path.parent.mkdir(parents=True, exist_ok=True)
    if make == "folder":
        path.mkdir()
    else:
        os.mkfifo(path)
    out = tmp_path / "out"
    out.mkdir()
    with pytest.raises(secret_settings.SettingsError, match="not a plain file"):
        secret_settings.scanner_files(check.FACTORY_SCAN_SETTINGS, tmp_path, out)


def test_a_scanner_that_cannot_load_the_settings_names_the_project_file(capsys, repo, tmp_path):
    # Taken by the gate's own check, refused by gitleaks: a pattern it cannot read.
    put(repo, secret_settings.PROJECT_FILE, "[[allowlists]]\nregexes = ['''(unclosed''']\n")
    commit(repo)
    code, _, err = gate_run(capsys, repo, tmp_path, repo, "--full")
    assert code == 2
    assert secret_settings.PROJECT_FILE in err


def test_the_baseline_option_cannot_be_shortened(capsys, repo):
    # The guard blocks the whole word, so a shortened option must not work either.
    with pytest.raises(SystemExit):
        check.main(["--secret-base", "--root", str(repo)],
                   config_file=settings(repo.parent, **SCAN), gate=repo)
    capsys.readouterr()


def test_the_allowlists_are_written_back_as_the_same_toml():
    text = ('[[allowlists]]\ndescription = "a \\"quote\\", a \\\\ sign, a\\ttab, \\u007F, '
            'ü and \\U0001F600"\n'
            "paths = ['''^a/''', '''(^|/)b\\.txt$''']\ncondition = 'AND'\n")
    written = secret_settings.allowlists(text)
    assert tomllib.loads(written) == tomllib.loads(text)
    assert secret_settings.allowlists("# only notes\n") == ""


def take(capsys, repo):
    code = check.main(["--secret-baseline", "--root", str(repo)],
                      config_file=settings(repo.parent, **SCAN), gate=repo)
    capsys.readouterr()
    return code


def test_a_baseline_lets_the_findings_it_holds_through_and_no_new_one(capsys, repo, tmp_path):
    put(repo, "src/old.txt", "first line\n" + key_line())
    commit(repo)
    assert take(capsys, repo) == 0
    saved = json.loads((repo / secret_settings.BASELINE_FILE).read_text())
    assert [(item["File"], item["StartLine"]) for item in saved] == [("src/old.txt", 2)]
    assert all(item["Secret"] == "REDACTED" for item in saved)
    commit(repo, "Add a baseline")
    code, out, err = gate_run(capsys, repo, tmp_path, repo, "--full", "--base", "HEAD~1")
    assert (code, err) == (0, "")
    put(repo, "src/new.txt", key_line())
    commit(repo, "A new key")
    code, _, err = gate_run(capsys, repo, tmp_path, repo, "--full", "--base", "HEAD~1")
    assert code == 2
    assert "src/new.txt" in err and "src/old.txt" not in err


def test_a_baseline_entry_is_tied_to_its_line(capsys, repo, tmp_path):
    put(repo, "src/old.txt", key_line())
    commit(repo)
    assert take(capsys, repo) == 0
    commit(repo, "Add a baseline")
    put(repo, "src/old.txt", "a line above\n" + key_line())
    commit(repo, "Edit above the key")
    code, _, err = gate_run(capsys, repo, tmp_path, repo, "--full", "--base", "HEAD~1")
    assert code == 2
    assert "src/old.txt" in err


def test_taking_a_baseline_says_what_it_saved(capsys, repo):
    put(repo, "src/old.txt", key_line())
    commit(repo)
    code = check.main(["--secret-baseline", "--root", str(repo)],
                      config_file=settings(repo.parent, **SCAN), gate=repo)
    out = capsys.readouterr().out
    assert code == 0
    assert "1 finding" in out and "src/old.txt:1" in out
    assert fake_key() not in out
    assert secret_settings.BASELINE_FILE in out


def test_the_installer_seeds_the_allowlist_once_and_never_compares_it(tmp_path):
    target = plain_project(tmp_path)
    assert install(target)[0] == 0
    seeded = target / secret_settings.PROJECT_FILE
    assert secret_settings.allowlists(seeded.read_text()) == ""
    with seeded.open("a") as out:
        out.write(ALLOW_TESTDATA)
    installer_git(target, "add", "-A")   # with a test identity, as CI has none
    installer_git(target, "commit", "-q", "-m", "Install\n\nStep: P0-S2")
    code, out, err = install(target, "--upgrade", tools=None, owner=None)
    assert code == 0, err
    assert "conflict" not in out
    assert ALLOW_TESTDATA in seeded.read_text()
    assert not list(target.rglob("*.new"))


def test_the_seeded_allowlist_is_the_template():
    root = Path(__file__).resolve().parents[2]
    template = root / "factory" / "install-templates" / "gitleaks-project.toml"
    assert secret_settings.allowlists(template.read_text()) == ""
