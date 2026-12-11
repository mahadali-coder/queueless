import hashlib
import io
import tarfile

import pytest

import fetch_tool


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_installs_a_single_file_when_the_checksum_matches(tmp_path):
    source = tmp_path / "tool-linux"
    source.write_text("#!/bin/sh\necho tool 1.0.0\n")
    target = fetch_tool.fetch(source.as_uri(), sha(source), "tool", None, tmp_path / "bin")
    assert target == tmp_path / "bin" / "tool"
    assert target.read_text() == source.read_text()
    assert target.stat().st_mode & 0o111


def test_installs_one_member_of_an_archive(tmp_path):
    archive = tmp_path / "tool.tar.gz"
    body = b"#!/bin/sh\necho tool 2.0.0\n"
    with tarfile.open(archive, "w:gz") as tar:
        info = tarfile.TarInfo("tool")
        info.size = len(body)
        tar.addfile(info, io.BytesIO(body))
    target = fetch_tool.fetch(archive.as_uri(), sha(archive), "tool", "tool", tmp_path / "bin")
    assert target.read_bytes() == body


def test_installs_nothing_when_the_checksum_is_wrong(tmp_path):
    source = tmp_path / "tool-linux"
    source.write_text("changed on the way\n")
    with pytest.raises(fetch_tool.FetchError, match="checksum"):
        fetch_tool.fetch(source.as_uri(), "0" * 64, "tool", None, tmp_path / "bin")
    assert not (tmp_path / "bin" / "tool").exists()


def test_main_refuses_to_run_without_a_checksum(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("TOOL_CHECKSUM", raising=False)
    code = fetch_tool.main(["--url", "file:///nowhere", "--name", "tool"])
    assert code == 2
    assert "checksum" in capsys.readouterr().err
