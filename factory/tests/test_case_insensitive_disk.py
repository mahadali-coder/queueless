"""A disk that reads `makefile` and `Makefile` as one name (the default on macOS), issue #386.

CI runs on Linux, where the two are two names. `folding_disk` makes `Path.is_file` answer as a
disk without case does, so a check that asks for a file by another spelling is caught there too.
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

import install_repo
from install_helpers import folds_case, install, plain_project


@pytest.fixture
def folding_disk(monkeypatch):
    real = Path.is_file

    def is_file(self: Path, **more) -> bool:
        if real(self, **more):
            return True
        try:
            names = os.listdir(self.parent)
        except OSError:
            return False
        same = [name for name in names if name.casefold() == self.name.casefold()]
        return bool(same) and real(self.parent / same[0], **more)

    monkeypatch.setattr(Path, "is_file", is_file)


def test_the_fake_disk_reads_another_case_as_the_same_file(tmp_path, folding_disk):
    (tmp_path / "Makefile").write_text("all:\n")
    assert (tmp_path / "makefile").is_file() and (tmp_path / "MAKEFILE").is_file()
    assert not (tmp_path / "GNUmakefile").is_file()
    assert not (tmp_path / "no-folder" / "makefile").is_file()


def test_folds_case_tells_this_disk(tmp_path):
    (tmp_path / "Name").write_text("")
    assert folds_case(tmp_path) == (tmp_path / "name").exists()
    assert sorted(os.listdir(tmp_path)) == ["Name"]      # the probe file is gone


def test_a_makefile_alone_is_not_a_second_make_file(tmp_path, folding_disk):
    (tmp_path / "Makefile").write_text("all:\n")
    assert install_repo._make_reads_first(tmp_path) is None


@pytest.mark.parametrize("name", ["GNUmakefile", "makefile"])
def test_a_file_make_reads_first_is_found_by_its_exact_name(tmp_path, folding_disk, name):
    (tmp_path / name).write_text("all:\n")
    assert install_repo._make_reads_first(tmp_path) == name


def test_a_folder_of_that_name_is_no_make_file(tmp_path, folding_disk):
    (tmp_path / "makefile").mkdir()
    assert install_repo._make_reads_first(tmp_path) is None


def test_a_missing_folder_has_no_make_file(tmp_path):
    assert install_repo._make_reads_first(tmp_path / "none") is None


def test_the_installer_adds_the_include_on_a_disk_without_case(tmp_path, folding_disk):
    target = plain_project(tmp_path)
    code, out, _ = install(target)
    assert code == 0, out
    assert "make reads" not in out
    assert "include factory/factory.mk" in (target / "Makefile").read_text()
