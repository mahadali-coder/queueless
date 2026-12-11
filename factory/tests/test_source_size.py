"""Source size: lines of tracked source files (plan 7d, Task 4)."""
from pathlib import Path

import source_size


def write(root, name, text):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return name


def test_counts_only_source_endings(tmp_path):
    names = [write(tmp_path, "a/x.go", "1\n2\n"), write(tmp_path, "a/README.md", "1\n2\n3\n"),
             write(tmp_path, "b/y.PY", "1\n"), write(tmp_path, "top.sh", "1\n"),
             write(tmp_path, "Makefile", "1\n")]
    size = source_size.count(tmp_path, names)
    assert size.lines == 4
    assert dict(size.by_top) == {"a": 2, "b": 1, "": 1}
    assert size.complete and size.skipped_large == 0


def test_skips_vendor_and_friends(tmp_path):
    names = [write(tmp_path, "a/vendor/v.go", "1\n" * 50), write(tmp_path, "a/x.go", "1\n"),
             write(tmp_path, "web/node_modules/m.js", "1\n" * 9),
             write(tmp_path, "third_party/t.c", "1\n" * 9)]
    assert source_size.count(tmp_path, names).lines == 1
    assert source_size.skipped("a/vendor/v.go") and source_size.skipped("build")
    assert not source_size.skipped("a/vendored/x.go")


def test_large_file_is_skipped_and_counted(tmp_path):
    big = write(tmp_path, "gen/big.go", "x" * 63 + "\n")
    with (tmp_path / big).open("a") as handle:
        handle.write(("y" * 63 + "\n") * (3_000_000 // 64))
    size = source_size.count(tmp_path, [big, write(tmp_path, "gen/small.go", "1\n")])
    assert size.skipped_large == 1
    assert size.lines == 1


def test_stops_after_the_limit(tmp_path, monkeypatch):
    names = [write(tmp_path, f"a/f{number}.go", "1\n" * 10) for number in range(10)]
    opened = []
    real = Path.read_bytes
    monkeypatch.setattr(Path, "read_bytes", lambda self: opened.append(self) or real(self))
    size = source_size.count(tmp_path, names, stop_after=10)
    assert size.complete is False
    assert size.lines > 10
    assert len(opened) < 10


def test_binary_file_with_source_ending_does_not_crash(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "blob.c").write_bytes(bytes(range(256)) * 4)
    size = source_size.count(tmp_path, ["a/blob.c", "a/missing.c"])
    assert size.lines == 4 and size.complete
