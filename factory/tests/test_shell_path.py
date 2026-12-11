"""Issue #432: the AI tools live in ~/.local/bin, so set-up puts that folder on the person's PATH
with one marked line in their shell's start file, and the uninstall takes out that line only.
Every test works in a temporary home folder: no test reads or writes a real start file."""
import json
import os
import subprocess

import pytest

import install_machine
import machine_record
import shell_path
from installer_helpers import Run, have, make_project
from machine_record import Record

LINE = 'export PATH="$HOME/.local/bin:$PATH"'
YES = {"Install these with sudo?": "y", "Remove these?": "y"}


@pytest.fixture
def run(tmp_path):
    made = Run(tmp_path, make_project(tmp_path))
    (tmp_path / "home").mkdir()
    # The person's own terminal does not look in ~/.local/bin (install.sh keeps its PATH aside).
    made.environ[install_machine.ORIGINAL_PATH] = "/usr/bin:/bin"
    made.environ["SHELL"] = "/bin/zsh"
    have(tmp_path, "make", "gh", "uv", "scanner")
    made.answers = dict(YES)
    return made


def home(run):
    return run.tmp_path / "home"


def marked_lines(path):
    return [line for line in path.read_text().splitlines() if line == shell_path.MARKED]


# --- the line ------------------------------------------------------------------------------

def test_the_marked_line_is_the_owners_line_with_a_mark_after_it():
    assert shell_path.LINE == LINE
    assert shell_path.MARKED.startswith(LINE + "  # ")
    assert "\n" not in shell_path.MARKED and "factory" in shell_path.MARKED


@pytest.mark.parametrize("shell,platform,names", [
    ("/bin/zsh", "macos", [".zshrc"]), ("/usr/bin/zsh", "linux", [".zshrc"]),
    ("/bin/bash", "linux", [".bashrc"]), ("/bin/bash", "macos", [".bashrc", ".bash_profile"]),
    ("/opt/homebrew/bin/bash", "macos", [".bashrc", ".bash_profile"])])
def test_each_known_shell_gets_its_own_start_file(tmp_path, shell, platform, names):
    assert shell_path.start_files(shell, platform, tmp_path) == (names, None)


@pytest.mark.parametrize("shell", ["/usr/bin/fish", "/bin/tcsh", "/bin/sh", "", "/bin/dash"])
def test_another_shell_has_no_start_file_to_write(tmp_path, shell):
    assert shell_path.start_files(shell, "linux", tmp_path) is None


@pytest.mark.parametrize("theirs", [".bash_login", ".profile"])
def test_macos_bash_whose_login_reads_another_file_gets_no_new_bash_profile(tmp_path, theirs):
    """A new ~/.bash_profile would hide the file the login shell reads now."""
    (tmp_path / theirs).write_text("export A=1\n")
    names, note = shell_path.start_files("/bin/bash", "macos", tmp_path)
    assert names == [".bashrc"]
    assert f"~/{theirs}" in note and LINE in note


def test_macos_bash_with_a_bash_profile_writes_it_even_beside_a_profile(tmp_path):
    (tmp_path / ".bash_profile").write_text("")
    (tmp_path / ".profile").write_text("")
    assert shell_path.start_files("/bin/bash", "macos", tmp_path) == (
        [".bashrc", ".bash_profile"], None)


def test_the_line_is_added_once_and_the_rest_of_the_file_is_kept(tmp_path):
    rc = tmp_path / ".zshrc"
    rc.write_text("alias ll='ls -l'")             # no new line at its end
    assert shell_path.add(tmp_path, ".zshrc") == "added"
    assert shell_path.add(tmp_path, ".zshrc") == "ours"
    assert rc.read_text() == f"alias ll='ls -l'\n{shell_path.MARKED}\n"


def test_a_missing_start_file_is_made_with_the_line(tmp_path):
    assert shell_path.add(tmp_path, ".bashrc") == "created"
    assert (tmp_path / ".bashrc").read_text() == shell_path.MARKED + "\n"


@pytest.mark.parametrize("theirs", [LINE, f"  {LINE}", '. "$HOME/.local/bin/env"'])
def test_a_line_of_the_person_or_of_uv_is_left_and_nothing_is_added(tmp_path, theirs):
    rc = tmp_path / ".zshrc"
    rc.write_text(f"{theirs}\n")
    assert shell_path.add(tmp_path, ".zshrc") == "theirs"
    assert rc.read_text() == f"{theirs}\n"


def test_a_start_file_that_is_a_link_is_written_through_the_link(tmp_path):
    dotfiles = tmp_path / "dotfiles" / "zshrc"
    dotfiles.parent.mkdir()
    dotfiles.write_text("export A=1\n")
    (tmp_path / ".zshrc").symlink_to(dotfiles)
    assert shell_path.add(tmp_path, ".zshrc") == "added"
    assert (tmp_path / ".zshrc").is_symlink()
    assert shell_path.take_out(tmp_path, ".zshrc") == "removed"
    assert (tmp_path / ".zshrc").is_symlink() and dotfiles.read_text() == "export A=1\n"


def test_take_out_removes_the_marked_line_only_and_keeps_the_file_mode(tmp_path):
    rc = tmp_path / ".bashrc"
    before = f"# mine\n{LINE}\nexport B=2\n"
    rc.write_text(before)
    rc.chmod(0o600)
    shell_path.add(tmp_path, ".bashrc")         # the person's own line counts as theirs
    rc.write_text(before + shell_path.MARKED + "\nexport C=3\n")
    assert shell_path.take_out(tmp_path, ".bashrc") == "removed"
    assert rc.read_text() == before + "export C=3\n"
    assert (rc.stat().st_mode & 0o777) == 0o600
    assert shell_path.take_out(tmp_path, ".bashrc") == "gone"


def test_take_out_of_a_missing_file_is_gone_and_makes_no_file(tmp_path):
    assert shell_path.take_out(tmp_path, ".zshrc") == "gone"
    assert not (tmp_path / ".zshrc").exists()


def test_a_start_file_that_cannot_be_written_fails_without_a_trace(tmp_path):
    (tmp_path / ".zshrc").mkdir()               # a folder in its place
    assert shell_path.add(tmp_path, ".zshrc") == "failed"
    assert shell_path.take_out(tmp_path, ".zshrc") == "failed"


# --- the record ----------------------------------------------------------------------------

def test_the_record_keeps_the_start_files_and_reads_an_older_record_without_them(tmp_path):
    record = Record().with_start_file(".zshrc").with_start_file(".zshrc")
    record = record.with_start_file(".bashrc", created=True)
    assert record.start_files == (".zshrc", ".bashrc")
    assert record.created_start_files == (".bashrc",)
    assert machine_record.from_text(machine_record.to_text(record)) == record
    assert json.loads(machine_record.to_text(record))["start_files"] == [
        {"name": ".zshrc", "created": False}, {"name": ".bashrc", "created": True}]
    assert "start_files" not in machine_record.to_text(Record())     # older installers read it


@pytest.mark.parametrize("bad", [
    [{"name": "../.ssh/config", "created": False}], [{"name": "/etc/profile", "created": True}],
    [{"name": ".config/fish", "created": False}], ".zshrc", [1], [".zshrc"],
    [{"name": ".zshrc"}], [{"name": ".zshrc", "created": "yes"}],
    [{"name": ".zshrc", "created": False, "more": 1}]])
def test_a_record_can_name_only_the_three_start_files(bad):
    text = machine_record.to_text(Record()).replace(
        '"git_hooks"', f'"start_files": {json.dumps(bad)},\n  "git_hooks"')
    with pytest.raises(machine_record.RecordError):
        machine_record.from_text(text)


# --- set-up --------------------------------------------------------------------------------

def test_set_up_adds_the_line_once_says_so_and_records_it(run):
    assert run.install() == 0
    rc = home(run) / ".zshrc"
    assert marked_lines(rc) == [shell_path.MARKED]
    assert f"added     ~/.zshrc: {shell_path.MARKED}" in run.lines
    assert any(line.startswith("Shell start file changed: ~/.zshrc") for line in run.lines)
    assert any("Open a new terminal" in line for line in run.lines)
    assert run.record.start_files == (".zshrc",)
    first = rc.read_text()
    assert run.install() == 0                   # a second run adds nothing
    assert rc.read_text() == first and run.record.start_files == (".zshrc",)
    assert not any(line.startswith("added     ") for line in run.lines)
    assert "Open a new terminal" in run.text


def test_ubuntu_bash_gets_bashrc_and_macos_bash_also_bash_profile(run):
    run.environ["SHELL"] = "/bin/bash"
    run.install()
    assert marked_lines(home(run) / ".bashrc") and not (home(run) / ".bash_profile").exists()
    run.platform = "macos"
    run.install()
    assert marked_lines(home(run) / ".bash_profile")
    assert run.record.start_files == (".bashrc", ".bash_profile")


def test_a_terminal_that_looks_in_the_folder_changes_no_start_file(run):
    run.environ[install_machine.ORIGINAL_PATH] = f"{home(run) / '.local' / 'bin'}:/usr/bin"
    assert run.install() == 0
    assert list(home(run).iterdir()) == [] and run.record.start_files == ()
    assert "Open a new terminal" not in run.text


def test_in_ci_no_start_file_is_changed(run):
    run.environ["CI"] = "1"
    run.interactive = False
    assert run.install() == 0
    assert list(home(run).iterdir()) == [] and run.record.start_files == ()


def test_another_shell_gets_the_exact_line_and_no_file_is_changed(run):
    run.environ["SHELL"] = "/usr/bin/fish"
    assert run.install() == 0
    assert list(home(run).iterdir()) == [] and run.record.start_files == ()
    assert any("fish" in line and LINE in line for line in run.lines)


def test_a_start_file_that_cannot_be_written_is_a_warning_with_the_line(run):
    (home(run) / ".zshrc").mkdir()
    assert run.install() == 0
    assert any("~/.zshrc" in line and LINE in line for line in run.lines)
    assert run.record.start_files == ()


def test_the_line_is_added_also_when_set_up_stops_early(run):
    run.commands.codes["doctor"] = 1
    assert run.install() == 1
    assert marked_lines(home(run) / ".zshrc") and run.record.start_files == (".zshrc",)


# --- the uninstall -------------------------------------------------------------------------

def test_the_persons_own_line_counts_and_set_up_adds_none_beside_it(run):
    rc = home(run) / ".zshrc"
    rc.write_text(f"# mine\n{LINE}\n")
    assert run.install() == 0
    assert rc.read_text() == f"# mine\n{LINE}\n" and run.record.start_files == ()
    assert "Open a new terminal" in run.text


def test_uninstall_with_tools_takes_out_that_line_and_nothing_else(run):
    rc = home(run) / ".zshrc"
    rc.write_text("# mine\n")
    assert run.install() == 0
    rc.write_text(rc.read_text() + "alias x=y\n")
    assert run.install("--uninstall") == 0       # without --tools the line stays, and is named
    assert marked_lines(rc) and run.record.start_files == (".zshrc",)
    assert any("~/.zshrc" in line and "--uninstall --tools" in line for line in run.lines)
    assert run.install("--uninstall", "--tools") == 0
    assert f"  ~/.zshrc: {shell_path.MARKED}" in run.lines      # said before it is asked
    assert rc.read_text() == "# mine\nalias x=y\n"
    assert "removed   the PATH line from ~/.zshrc" in run.lines
    assert run.record is None


def test_a_line_the_person_took_out_already_is_passed_over(run):
    run.install()
    (home(run) / ".zshrc").write_text("")
    assert run.install("--uninstall", "--tools") == 0
    assert run.record is None


def test_a_start_file_that_cannot_be_changed_fails_and_stays_in_the_record(run):
    run.install()
    rc = home(run) / ".zshrc"
    rc.unlink()
    rc.mkdir()
    assert run.install("--uninstall", "--tools") == 1
    assert "FAILED    the PATH line in ~/.zshrc" in run.text
    assert run.record.start_files == (".zshrc",)


# --- fix round 1 (review of #432) ---------------------------------------------------------

@pytest.mark.parametrize("before", [b"a=1\r\nb=2\r\n", b"a=1\r\nb=2", b"a\rb\n",
                                    b"x\n\xff\xfe not utf-8\n", b"alias x=y\r"])
def test_take_out_gives_back_every_other_byte_crlf_and_lone_cr_too(tmp_path, before):
    """Review M2: no line ending of the person's file changes, adding or taking out."""
    rc = tmp_path / ".bashrc"
    rc.write_bytes(before)
    assert shell_path.add(tmp_path, ".bashrc") == "added"
    after = rc.read_bytes()
    assert after.startswith(before)
    crlf = b"\r\n" in before
    ending = b"\r\n" if crlf else b"\n"
    start = b"" if before.endswith(b"\n") else ending       # a lone CR is no line end
    assert after == before + start + shell_path.MARKED.encode() + ending
    assert shell_path.take_out(tmp_path, ".bashrc") == "removed"
    # Only a final new line set-up added to a file that had none stays (said in the docs).
    assert rc.read_bytes() == before + start


def test_an_indented_marked_line_is_ours_both_ways(tmp_path):
    rc = tmp_path / ".zshrc"
    rc.write_text(f"a\n   {shell_path.MARKED}\n")
    assert shell_path.add(tmp_path, ".zshrc") == "ours"
    assert shell_path.take_out(tmp_path, ".zshrc") == "removed"
    assert rc.read_text() == "a\n"


def test_take_out_refuses_a_read_only_file_as_add_does(tmp_path):
    rc = tmp_path / ".zshrc"
    rc.write_text(f"a\n{shell_path.MARKED}\n")
    rc.chmod(0o444)
    try:
        if os.access(rc, os.W_OK):
            pytest.skip("this user can write any file (root)")
        assert shell_path.take_out(tmp_path, ".zshrc") == "failed"
        assert rc.read_text() == f"a\n{shell_path.MARKED}\n"
    finally:
        rc.chmod(0o644)


def test_take_out_keeps_a_hard_link_one_file(tmp_path):
    rc = tmp_path / ".zshrc"
    rc.write_text(f"a\n{shell_path.MARKED}\n")
    other = tmp_path / "dotfiles-zshrc"
    os.link(rc, other)
    assert shell_path.take_out(tmp_path, ".zshrc") == "removed"
    assert other.read_text() == "a\n" and os.path.samefile(rc, other)


def test_a_start_file_set_up_made_goes_when_only_its_line_was_in_it(tmp_path):
    """Review S3: a file set-up made is deleted by the uninstall when it is empty after the
    line is taken out; one the person wrote in since stays."""
    assert shell_path.add(tmp_path, ".zshrc") == "created"
    assert shell_path.take_out(tmp_path, ".zshrc", created=True) == "removed"
    assert not (tmp_path / ".zshrc").exists()
    assert shell_path.add(tmp_path, ".zshrc") == "created"
    (tmp_path / ".zshrc").write_text(f"{shell_path.MARKED}\nalias x=y\n")
    assert shell_path.take_out(tmp_path, ".zshrc", created=True) == "removed"
    assert (tmp_path / ".zshrc").read_text() == "alias x=y\n"


def test_a_run_that_finds_the_line_records_nothing(tmp_path, run):
    """Review S1: two projects; the second finds the first one's line and records nothing,
    so its uninstall cannot take out a line it did not add."""
    assert run.install() == 0
    other = Run(tmp_path / "b", make_project(tmp_path / "b"))
    other.environ.update(run.environ)
    have(other.tmp_path, "make", "gh", "uv", "scanner")
    assert other.install() == 0
    assert other.record.start_files == ()
    other.answers = dict(YES)
    assert other.install("--uninstall", "--tools") == 0
    assert marked_lines(home(run) / ".zshrc") == [shell_path.MARKED]


def test_a_no_at_the_sudo_question_changes_no_start_file(tmp_path):
    """Review S2: installing.md step 1, "On no, nothing runs"."""
    made = Run(tmp_path, make_project(tmp_path))
    (tmp_path / "home").mkdir()
    made.environ.update(SHELL="/bin/zsh", **{install_machine.ORIGINAL_PATH: "/usr/bin:/bin"})
    made.answers = {"Install these with sudo?": "n"}
    assert made.install() == 1
    assert list((tmp_path / "home").iterdir()) == []
    assert "Open a new terminal" not in made.text


def test_uninstall_deletes_the_start_file_set_up_made_and_nothing_more(run):
    assert run.install() == 0
    assert run.record.created_start_files == (".zshrc",)
    assert run.install("--uninstall", "--tools") == 0
    assert list(home(run).iterdir()) == []


def test_zsh_with_its_own_zdotdir_gets_the_line_to_add_and_no_file_is_changed(run, tmp_path):
    run.environ["ZDOTDIR"] = str(tmp_path / "zdot")
    assert run.install() == 0
    assert list(home(run).iterdir()) == [] and run.record.start_files == ()
    assert any("ZDOTDIR" in line and LINE in line for line in run.lines)


# --- fix round 2 (re-review of #432) ------------------------------------------------------

def test_after_a_last_line_that_ends_in_a_lone_cr_the_shell_still_reads_the_line(tmp_path):
    """Re-review SF2: bash splits lines only on a new line, so the line goes after one."""
    rc = tmp_path / ".bashrc"
    rc.write_bytes(b"alias x=y\r")
    assert shell_path.add(tmp_path, ".bashrc") == "added"
    assert rc.read_bytes() == b"alias x=y\r\n" + shell_path.MARKED.encode() + b"\n"
    done = subprocess.run(["bash", "-c", f". '{rc}'; echo \"$PATH\""], capture_output=True,
                          text=True, check=False,
                          env={"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"})
    assert done.stdout.split(":")[0] == f"{tmp_path}/.local/bin"


def test_a_marked_line_after_a_lone_cr_on_one_shell_line_is_not_ours(tmp_path):
    rc = tmp_path / ".zshrc"
    rc.write_bytes(b"echo hi\r" + shell_path.MARKED.encode() + b"\n")
    assert shell_path.take_out(tmp_path, ".zshrc") == "gone"
    assert rc.read_bytes() == b"echo hi\r" + shell_path.MARKED.encode() + b"\n"


def test_a_made_start_file_that_is_now_a_link_is_emptied_not_deleted(tmp_path):
    """Re-review SF1: moved into a dotfiles folder and linked back (stow, chezmoi)."""
    assert shell_path.add(tmp_path, ".zshrc") == "created"
    dotfiles = tmp_path / "dotfiles" / "zshrc"
    dotfiles.parent.mkdir()
    (tmp_path / ".zshrc").rename(dotfiles)
    (tmp_path / ".zshrc").symlink_to(dotfiles)
    assert shell_path.take_out(tmp_path, ".zshrc", created=True) == "removed"
    assert (tmp_path / ".zshrc").is_symlink() and dotfiles.read_bytes() == b""


def test_a_made_start_file_with_a_second_name_is_emptied_not_deleted(tmp_path):
    assert shell_path.add(tmp_path, ".zshrc") == "created"
    other = tmp_path / "dotfiles-zshrc"
    os.link(tmp_path / ".zshrc", other)
    assert shell_path.take_out(tmp_path, ".zshrc", created=True) == "removed"
    assert (tmp_path / ".zshrc").read_bytes() == b"" and other.read_bytes() == b""
    assert os.path.samefile(tmp_path / ".zshrc", other)
