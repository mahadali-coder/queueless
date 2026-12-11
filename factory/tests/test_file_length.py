import pytest

import file_length as fl
from gate_helpers import git


def make(root, name, lines):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("x = 1\n" * lines)


def test_300_lines_is_fine_and_301_warns(tmp_path):
    make(tmp_path, "backend/a.py", 300)
    make(tmp_path, "backend/b.py", 301)
    names = ["backend/a.py", "backend/b.py"]
    assert fl.long_files(tmp_path, names) == ([("backend/b.py", 301)], [])


def test_600_lines_warns_and_601_fails(tmp_path):
    make(tmp_path, "frontend/a.tsx", 600)
    make(tmp_path, "frontend/b.tsx", 601)
    warn, fail = fl.long_files(tmp_path, ["frontend/a.tsx", "frontend/b.tsx"])
    assert warn == [("frontend/a.tsx", 600)] and fail == [("frontend/b.tsx", 601)]


@pytest.mark.parametrize("name", ["factory/scripts/x.py", "frontend/lib/api/schema.d.ts",
                                  "frontend/pnpm-lock.yaml", "backend/openapi.json",
                                  "docs/x.py", "backendish/x.py"])
def test_other_folders_generated_files_and_other_kinds_are_not_read(tmp_path, name):
    make(tmp_path, name, 900)
    assert fl.long_files(tmp_path, [name]) == ([], [])


@pytest.mark.parametrize("name", ["backend/a.py", "frontend/a.ts", "frontend/a.tsx",
                                  "frontend/a.js", "frontend/a.mjs", "frontend/a.css",
                                  "frontend/a.jsx", "frontend/a.cjs", "frontend/a.mts",
                                  "frontend/a.cts"])
def test_every_kind_of_source_file_is_read(tmp_path, name):
    make(tmp_path, name, 301)
    assert fl.long_files(tmp_path, [name]) == ([(name, 301)], [])


def test_a_tracked_name_whose_file_is_gone_is_skipped(tmp_path):
    assert fl.long_files(tmp_path, ["backend/gone.py"]) == ([], [])


def test_a_file_that_fails_gives_exit_2_and_a_warning_alone_gives_0(repo, capsys):
    assert fl.main(["--root", str(repo)]) == 0
    assert capsys.readouterr().err == ""
    make(repo, "backend/warn.py", 301)
    git(repo, "add", "-A")
    assert fl.main(["--root", str(repo)]) == 0
    assert "warning: backend/warn.py has 301 lines (more than 300)" in capsys.readouterr().err
    make(repo, "backend/big.py", 601)
    git(repo, "add", "-A")
    assert fl.main(["--root", str(repo)]) == 2
    err = capsys.readouterr().err
    assert "backend/big.py has 601 lines (more than 600). Split it: one job per file." in err
    assert "warning: backend/warn.py" in err


def test_a_file_that_git_does_not_track_is_not_read(repo, capsys):
    make(repo, "backend/untracked.py", 700)
    assert fl.main(["--root", str(repo)]) == 0
    assert capsys.readouterr().err == ""
