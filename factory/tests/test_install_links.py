"""Links first: the installer never writes, reads or removes through a link (plan 7a, I1)."""
from __future__ import annotations

import json
import shutil
import subprocess

import install_record
from install_helpers import install, plain_project, snapshot

RECORD = ".factory/installed.json"


def test_link_at_a_wanted_path_is_never_written_through(tmp_path):
    target = plain_project(tmp_path)
    outside = tmp_path / "outside.txt"
    outside.write_text("theirs\n")
    (target / "factory/scripts").mkdir(parents=True)
    (target / "factory/scripts/check.py").symlink_to(outside)
    code, out, _ = install(target)
    assert code == 1
    assert ("conflict factory/scripts/check.py: a link; the installer does not write through "
            "links") in out
    assert outside.read_text() == "theirs\n"
    assert (target / "factory/scripts/check.py").is_symlink()
    assert (target / "factory/scripts/guard.py").is_file()       # the rest is written


def test_linked_parent_folder_is_never_written_through(tmp_path):
    target = plain_project(tmp_path)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (target / "factory").symlink_to(elsewhere, target_is_directory=True)
    code, out, _ = install(target)
    assert code == 1
    assert "conflict factory/scripts/check.py: a link" in out
    assert list(elsewhere.iterdir()) == []


def test_link_at_the_record_refuses_the_run(tmp_path):
    target = plain_project(tmp_path)
    fake = tmp_path / "record.json"
    fake.write_text("{}")
    (target / ".factory").mkdir()
    (target / RECORD).symlink_to(fake)
    before = snapshot(target)
    code, _, err = install(target)
    assert code == 2 and "link" in err
    assert snapshot(target) == before and fake.read_text() == "{}"


def test_link_at_dot_new_is_a_conflict(tmp_path):
    target = plain_project(tmp_path)
    outside = tmp_path / "outside.txt"
    outside.write_text("theirs\n")
    (target / "factory/scripts").mkdir(parents=True)
    (target / "factory/scripts/check.py.new").symlink_to(outside)
    code, out, _ = install(target)
    assert code == 1 and "conflict factory/scripts/check.py: a link" in out
    assert outside.read_text() == "theirs\n"


def test_link_check_comes_before_the_hash(tmp_path):
    # A link whose target holds exactly what the record says is still a link: a conflict.
    target = plain_project(tmp_path)
    install(target)
    path = target / "factory/scripts/check.py"
    copy = tmp_path / "check-copy.py"
    copy.write_bytes(path.read_bytes())
    path.unlink()
    path.symlink_to(copy)
    record = json.loads((target / RECORD).read_text())
    assert record["files"]["factory/scripts/check.py"]["sha256"] == install_record.sha256(
        copy.read_bytes())
    code, out, _ = install(target)
    assert code == 1 and "conflict factory/scripts/check.py: a link" in out
    assert path.is_symlink()


# --- #123: a Makefile that is a link (Kubernetes: Makefile -> build/root/Makefile) -----------

INCLUDE = "include factory/factory.mk"


def makefile_link(tmp_path, to_outside: bool = False):
    """The sample project with its Makefile moved and a link in its place."""
    target = plain_project(tmp_path)
    makefile = target / "Makefile"
    text = makefile.read_text()
    if to_outside:
        real = tmp_path / "shared" / "Makefile"
    else:
        real = target / "build/root/Makefile"
    real.parent.mkdir(parents=True)
    real.write_text(text)
    makefile.unlink()
    makefile.symlink_to(real if to_outside else "build/root/Makefile")
    return target, real, text


def test_makefile_link_inside_names_the_file_and_the_include_line(tmp_path):
    target, real, text = makefile_link(tmp_path)
    for more in (("--dry-run",), ()):
        code, out, _ = install(target, *more)
        assert code == 1
        assert ("conflict Makefile: a link to build/root/Makefile; the installer does not "
                f"write through links. Add the line '{INCLUDE}' to build/root/Makefile "
                "yourself") in out
        next_steps = out[out.index("Next, as a person:"):]
        assert (f"- add the line '{INCLUDE}' to build/root/Makefile (Makefile is a link to "
                "it); until then, run the gate with factory/scripts/check.sh") in next_steps
    assert real.read_text() == text                      # never written through the link
    assert (target / "Makefile").is_symlink()
    assert (target / "factory/factory.mk").is_file()     # the rest is written


def test_makefile_link_inside_with_the_include_is_done(tmp_path):
    target, real, text = makefile_link(tmp_path)
    install(target)
    real.write_text(text + f"\n{INCLUDE}\n")
    code, out, _ = install(target)
    assert code == 0, out
    assert "Makefile" not in out.split("Next, as a person:")[0]
    assert "build/root/Makefile" not in out
    assert real.read_text() == text + f"\n{INCLUDE}\n"
    assert (target / "Makefile").is_symlink()
    if shutil.which("make"):        # make, run at the top, finds the factory's targets
        done = subprocess.run(["make", "-n", "-C", str(target), "check"], capture_output=True,
                              text=True, check=False)
        assert done.returncode == 0 and "factory/scripts/check.sh" in done.stdout, done.stderr


def test_makefile_link_outside_says_so_and_names_check_sh(tmp_path):
    target, real, text = makefile_link(tmp_path, to_outside=True)
    code, out, _ = install(target)
    assert code == 1
    assert ("conflict Makefile: a link that does not lead to a file inside the repository; "
            "the installer does not write through links") in out
    next_steps = out[out.index("Next, as a person:"):]
    assert (f"- add the line '{INCLUDE}' to the file that make reads; until then, run the "
            "gate with factory/scripts/check.sh") in next_steps
    assert real.read_text() == text


def test_makefile_link_to_nothing_says_so(tmp_path):
    target, real, _ = makefile_link(tmp_path)
    real.unlink()
    code, out, _ = install(target)
    assert code == 1
    assert "conflict Makefile: a link that does not lead to a file inside the repository" in out
    assert not real.exists()
