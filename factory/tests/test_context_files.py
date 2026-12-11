"""make context-files: the map block and folder context files (plan 7d, Task 4)."""
import json
import subprocess
from pathlib import Path

import pytest

import context_files as cf
import marked_blocks
from gate_helpers import git
from make_helpers import copy_makefiles, phony_targets
from test_readiness import clean_env, this_python

STARTER = Path(__file__).resolve().parents[2]
BEGIN, END = marked_blocks.STYLES["md"]
K8S = ("# Kubernetes\n\n[![badge](https://example.org/b.svg)](https://example.org)\n\n"
       "Production-grade container scheduling.\n\n## To start developing\n\nRead the guide.\n"
       "\n## Support\n\nAsk in the forum.\n")


def make_repo(root, files, agents=None, config=None):
    root.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    if agents is not None:
        (root / "AGENTS.md").write_text(agents)
    if config is not None:
        (root / ".factory").mkdir(exist_ok=True)
        (root / ".factory" / "config.env").write_text(config)
    git(root, "init", "-q", "-b", "main")
    git(root, "add", "-A")
    return root


def small(root, agents=None, config=None):
    return make_repo(root, {"cmd/a.go": "1\n", "pkg/b.go": "1\n", "docs/x.md": "x\n",
                            "go.mod": "module x\n"}, agents, config)


def contents(root):
    return {path: path.read_bytes() for path in sorted(root.rglob("*"))
            if path.is_file() and ".git" not in path.parts}


def test_new_agents_file_gets_the_map(tmp_path):
    repo = small(tmp_path / "r")
    changes, advice = cf.plan(repo)
    [agents] = [change for change in changes if change.path == "AGENTS.md"]
    assert agents.kind == "map" and advice == []
    assert agents.text.startswith("# Rules for agents\n\n" + cf.MAP_BEGIN + "\n## Map\n")
    for name in ("cmd", "docs", "pkg"):
        assert f"| `{name}/` | {cf.FILL}" in agents.text


def test_existing_map_is_never_changed(tmp_path):
    starter = (STARTER / "AGENTS.md").read_text()
    files = {f"{name}/x.txt": "x\n" for name in (
        "backend", "frontend", "examples", "docs", "progress", "training", "factory",
        ".github", ".githooks", ".factory", ".claude")}
    repo = make_repo(tmp_path / "r", files, starter)
    assert cf.plan(repo) == ([], [])
    (repo / "tools").mkdir()
    (repo / "tools" / "t.sh").write_text("echo\n")
    git(repo, "add", "-A")
    assert cf.plan(repo) == ([], ["advice: the map in AGENTS.md does not name `tools/`"])
    assert (repo / "AGENTS.md").read_text() == starter


def test_map_markers_count_as_present(tmp_path):
    agents = f"# Rules\n\n{cf.MAP_BEGIN}\n| `cmd/` | the commands |\n{cf.MAP_END}\n"
    repo = small(tmp_path / "r", agents)
    changes, advice = cf.plan(repo)
    assert not [change for change in changes if change.kind == "map"]
    assert advice == ["advice: the map in AGENTS.md does not name `docs/`",
                      "advice: the map in AGENTS.md does not name `pkg/`"]


def test_map_is_inserted_after_the_first_line(tmp_path):
    repo = small(tmp_path / "r", K8S)
    [change] = [change for change in cf.plan(repo)[0] if change.kind == "map"]
    assert change.text.startswith("# Kubernetes\n\n" + cf.MAP_BEGIN)
    block = change.text[change.text.index(cf.MAP_BEGIN):change.text.index(cf.MAP_END)]
    removed = change.text.replace("\n" + block + cf.MAP_END + "\n", "", 1)
    assert removed == K8S


def test_map_and_factory_block_coexist(tmp_path):
    agents = f"# Project\n\nOwn words.\n\n{BEGIN}\nfactory rules\n{END}\n"
    repo = small(tmp_path / "r", agents)
    [change] = [change for change in cf.plan(repo)[0] if change.kind == "map"]
    assert marked_blocks.block_of(change.text, "md") == "factory rules\n"
    plain = small(tmp_path / "plain", "# Project\n")
    [change] = [change for change in cf.plan(plain)[0] if change.kind == "map"]
    assert marked_blocks.block_of(change.text, "md") is None


def test_map_not_inserted_inside_the_factory_block(tmp_path):
    block = f"{BEGIN}\n# Rules for agents\n\nfactory rules\n{END}\n"
    agents = block + "\n## Ours\n\nOwn words.\n"
    repo = small(tmp_path / "r", agents)
    [change] = [change for change in cf.plan(repo)[0] if change.kind == "map"]
    assert change.text.startswith(block + "\n" + cf.MAP_BEGIN)
    assert marked_blocks.block_of(change.text, "md") == marked_blocks.block_of(agents, "md")
    assert change.text.endswith(f"{cf.MAP_END}\n\n## Ours\n\nOwn words.\n")


def test_change_text_is_the_whole_file(tmp_path):
    repo = small(tmp_path / "r", K8S)
    current = "# Given by the installer\n\nMore.\n"
    [change] = [change for change in cf.plan(repo, current=current)[0] if change.kind == "map"]
    assert change.text.startswith("# Given by the installer\n\n" + cf.MAP_BEGIN)
    assert change.text.endswith(cf.MAP_END + "\n\nMore.\n")


PARTS = ("GATE_PARTS=core web\nPART_CORE_PATHS=pkg cmd/tool go.mod\n"
         "PART_CORE_LINT_CMD=go vet ./pkg/...\nPART_CORE_TEST_CMD=go test ./pkg/...\n"
         "PART_WEB_PATHS=web\n")


def test_part_folders_get_context_files(tmp_path):
    repo = make_repo(tmp_path / "r", {"pkg/a.go": "1\n", "cmd/tool/t.go": "1\n",
                                      "web/w.ts": "1\n", "go.mod": "m\n"}, "# R\n## Map\n",
                     PARTS)
    changes = {change.path: change for change in cf.plan(repo)[0]}
    assert set(changes) == {"pkg/AGENTS.md", "cmd/tool/AGENTS.md", "web/AGENTS.md"}
    core = changes["pkg/AGENTS.md"].text
    assert core.startswith("# Rules for pkg\n")
    assert "- lint: `go vet ./pkg/...`" in core and "- test: `go test ./pkg/...`" in core
    assert "typecheck" not in core
    assert cf.FILL in changes["web/AGENTS.md"].text
    for change in changes.values():
        assert len(change.text.splitlines()) <= 20 and change.kind == "folder"


def test_without_parts_only_big_top_folders(tmp_path):
    repo = make_repo(tmp_path / "r", {"big/a.go": "1\n" * cf.FOLDER_MIN_LINES,
                                      "near/b.go": "1\n" * (cf.FOLDER_MIN_LINES - 1)},
                     "# R\n## Map\n")
    assert [change.path for change in cf.plan(repo)[0]] == ["big/AGENTS.md"]


def test_the_factorys_own_folders_get_no_file(tmp_path):
    repo = make_repo(tmp_path / "r", {"factory/a.py": "1\n" * cf.FOLDER_MIN_LINES,
                                      ".github/b.sh": "1\n" * cf.FOLDER_MIN_LINES},
                     "# R\n## Map\n`factory/` `.github/`\n")
    assert cf.plan(repo) == ([], [])


def test_vendor_is_not_mapped_or_given_a_file(tmp_path):
    repo = make_repo(tmp_path / "r", {"vendor/v.go": "1\n" * cf.FOLDER_MIN_LINES,
                                      "src/a.go": "1\n"})
    changes = cf.plan(repo)[0]
    assert [change.path for change in changes] == ["AGENTS.md"]
    assert "`vendor/`" not in changes[0].text and "`src/`" in changes[0].text


def test_existing_folder_file_is_kept(tmp_path):
    repo = make_repo(tmp_path / "r", {"big/a.go": "1\n" * cf.FOLDER_MIN_LINES,
                                      "big/AGENTS.md": "ours\n"}, "# R\n## Map\n`big/`\n")
    assert cf.plan(repo) == ([], [])


def test_second_run_does_nothing(tmp_path, capsys):
    repo = make_repo(tmp_path / "r", {"big/a.go": "1\n" * cf.FOLDER_MIN_LINES}, K8S)
    assert cf.main(["--repo", str(repo)]) == 0
    first = capsys.readouterr().out
    assert first == "insert the map into AGENTS.md (1 folder)\ncreate big/AGENTS.md\n"
    before = contents(repo)
    assert cf.main(["--repo", str(repo)]) == 0
    assert capsys.readouterr().out == "nothing to do\n"
    assert contents(repo) == before
    assert "?? big/AGENTS.md" in git(repo, "status", "--porcelain")   # not committed


def test_dry_run_writes_nothing(tmp_path, capsys):
    repo = make_repo(tmp_path / "r", {"big/a.go": "1\n" * cf.FOLDER_MIN_LINES})
    before = contents(repo)
    assert cf.main(["--repo", str(repo), "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert out == "would create AGENTS.md with the map (1 folder)\nwould create big/AGENTS.md\n"
    assert contents(repo) == before


def test_not_a_work_tree(tmp_path, capsys):
    (tmp_path / "plain").mkdir()
    assert cf.main(["--repo", str(tmp_path / "plain")]) == 2
    err = capsys.readouterr().err
    assert len(err.strip().splitlines()) == 1 and "not a git work tree" in err


def test_starter_itself_dry_run(capsys):
    before = (STARTER / "AGENTS.md").read_bytes()
    assert cf.main(["--repo", str(STARTER), "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "the map" not in out and "advice" not in out     # its map names every folder
    assert out == "nothing to do\n"      # factory/ is big, but it is the factory's own
    assert (STARTER / "AGENTS.md").read_bytes() == before


@pytest.mark.parametrize("text", ["# R\n", "# R"])
def test_a_one_line_file_gets_the_map_after_it(text):
    assert cf.with_map(text, "B\n") == "# R\n\nB\n"


def make_words(tmp_path, *args, **environ):
    copy_makefiles(tmp_path)
    (tmp_path / "show.py").write_text("import json, sys; print(json.dumps(sys.argv[1:]))")
    shown = this_python(tmp_path / "show.py")
    env = {key: value for key, value in clean_env(**environ).items() if key != "DRY_RUN"}
    env.update(environ)
    done = subprocess.run(["make", "-s", "context-files", f"FACTORY_RUN={shown}", *args],
                          cwd=tmp_path, capture_output=True, text=True, check=False, env=env)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout.splitlines()[-1])


def test_make_passes_repo_and_dry_run_from_the_command_line_only(tmp_path):
    for value in ("x; touch planted", "`touch planted`", "$$(touch planted)", "a b"):
        words = make_words(tmp_path, f"REPO={value}", "DRY_RUN=yes")
        assert not (tmp_path / "planted").exists()
        assert words[-3:] == ["--repo", value.replace("$$", "$"), "--dry-run"]
    words = make_words(tmp_path, REPO="from-the-environment", DRY_RUN="yes")
    assert words[-1].endswith("context_files.py")
    assert "context-files" in phony_targets()


# --- review of #87: writes stay inside the repository, bytes stay as they were


def test_a_part_path_that_is_a_symlink_to_outside_is_not_written(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    repo = make_repo(tmp_path / "r", {"pkg/a.go": "1\n"}, "# R\n## Map\n`pkg/` `ext/`\n",
                     "GATE_PARTS=ext\nPART_EXT_PATHS=ext\n")
    (repo / "ext").symlink_to(outside, target_is_directory=True)
    git(repo, "add", "-A")
    changes, advice = cf.plan(repo)
    assert changes == []
    assert any("ext/AGENTS.md" in line and "outside" in line for line in advice)
    with pytest.raises(cf.Refused):
        cf.apply(repo, [cf.Change("ext/AGENTS.md", "folder", "x\n")])
    assert list(outside.iterdir()) == []


def test_a_top_agents_file_that_is_a_symlink_is_not_written(tmp_path):
    outside = tmp_path / "theirs.md"
    outside.write_text("# Theirs\n")
    repo = small(tmp_path / "r")
    (repo / "AGENTS.md").symlink_to(outside)
    changes, advice = cf.plan(repo)
    assert not [change for change in changes if change.kind == "map"]
    assert any(line.startswith("advice: AGENTS.md is not written") for line in advice)
    assert outside.read_text() == "# Theirs\n"


def test_a_dangling_folder_agents_symlink_is_not_followed(tmp_path):
    target = tmp_path / "planted.md"
    repo = make_repo(tmp_path / "r", {"big/a.go": "1\n" * cf.FOLDER_MIN_LINES},
                     "# R\n## Map\n`big/`\n")
    (repo / "big" / "AGENTS.md").symlink_to(target)
    assert cf.main(["--repo", str(repo)]) == 0
    assert not target.exists()


def test_git_folder_is_never_written(tmp_path):
    repo = make_repo(tmp_path / "r", {"pkg/a.go": "1\n"}, "# R\n## Map\n`pkg/`\n",
                     "GATE_PARTS=g\nPART_G_PATHS=.git\n")
    changes, advice = cf.plan(repo)
    assert changes == []
    with pytest.raises(cf.Refused):
        cf.apply(repo, [cf.Change(".git/AGENTS.md", "folder", "x\n")])
    assert not (repo / ".git" / "AGENTS.md").exists()


def test_crlf_and_other_bytes_outside_the_map_are_kept(tmp_path, capsys):
    original = "# Project\r\n\r\nOwn words é more.\r\n\r\n## Notes\r\n".encode()
    repo = small(tmp_path / "r")
    (repo / "AGENTS.md").write_bytes(original)
    assert cf.main(["--repo", str(repo)]) == 0
    written = (repo / "AGENTS.md").read_bytes()
    start = written.index(cf.MAP_BEGIN.encode())
    end = written.index(cf.MAP_END.encode()) + len(cf.MAP_END) + 2
    assert written[start - 2:start] == b"\r\n" and written[end - 2:end] == b"\r\n"
    assert written[:start - 2] + written[end:] == original


def test_a_file_that_is_not_utf8_is_left_alone(tmp_path):
    original = b"# Proj\xe9t\n\nWords.\n"
    repo = small(tmp_path / "r")
    (repo / "AGENTS.md").write_bytes(original)
    changes, advice = cf.plan(repo)
    assert not [change for change in changes if change.kind == "map"]
    assert any("not UTF-8" in line for line in advice)
    assert (repo / "AGENTS.md").read_bytes() == original


def test_a_part_in_a_factory_folder_gets_no_file(tmp_path):
    repo = make_repo(tmp_path / "r", {"factory/a.py": "1\n", "pkg/b.go": "1\n"},
                     "# R\n## Map\n`factory/` `pkg/`\n",
                     "GATE_PARTS=f p\nPART_F_PATHS=factory\nPART_P_PATHS=pkg\n")
    assert [change.path for change in cf.plan(repo)[0]] == ["pkg/AGENTS.md"]


def test_control_folders_get_a_fixed_row(tmp_path):
    repo = make_repo(tmp_path / "r", {"factory/a.py": "1\n", ".github/w.yml": "x\n",
                                      "pkg/b.go": "1\n"})
    [agents] = cf.plan(repo)[0]
    rows = [line for line in agents.text.splitlines() if line.startswith("| `")]
    assert [cf.FILL in row for row in rows] == [False, False, True]   # .github, factory, pkg


def test_a_broken_factory_block_gets_no_map(tmp_path):
    repo = small(tmp_path / "r", f"{BEGIN}\nfactory rules with no end\n")
    changes, advice = cf.plan(repo)
    assert not [change for change in changes if change.kind == "map"]
    assert any("factory block" in line for line in advice)


def test_a_folder_with_its_own_claude_file_is_skipped(tmp_path):
    repo = make_repo(tmp_path / "r", {"big/a.go": "1\n" * cf.FOLDER_MIN_LINES,
                                      "big/CLAUDE.md": "ours\n"}, "# R\n## Map\n`big/`\n")
    changes, advice = cf.plan(repo)
    assert changes == [] and any("big/CLAUDE.md" in line for line in advice)


def test_claude_file_without_the_import_gives_advice(tmp_path):
    repo = small(tmp_path / "r", "# R\n## Map\n`cmd/` `docs/` `pkg/`\n")
    (repo / "CLAUDE.md").write_text("# Claude\n")
    assert cf.plan(repo) == ([], ["advice: CLAUDE.md does not import @AGENTS.md, so Claude "
                                  "Code will not read the map"])
    (repo / "CLAUDE.md").write_text("@AGENTS.md\n")
    assert cf.plan(repo) == ([], [])


def test_a_folder_name_that_would_break_the_table_is_left_out(tmp_path):
    repo = make_repo(tmp_path / "r", {"a|b/x.go": "1\n", "ok/y.go": "1\n"})
    [agents], advice = cf.plan(repo)
    assert "a|b" not in agents.text and "`ok/`" in agents.text
    assert any("left out of the map" in line for line in advice)


def test_one_folder_is_said_once(tmp_path, capsys):
    repo = make_repo(tmp_path / "r", {"ok/y.go": "1\n"})
    cf.main(["--repo", str(repo), "--dry-run"])
    assert capsys.readouterr().out == "would create AGENTS.md with the map (1 folder)\n"


def test_the_map_is_not_written_through_a_link_made_after_the_check(tmp_path, monkeypatch):
    outside = tmp_path / "theirs.md"
    outside.write_text("theirs\n")
    repo = make_repo(tmp_path / "r", {"pkg/a.go": "1\n"})
    (repo / "AGENTS.md").symlink_to(outside)
    monkeypatch.setattr(cf, "unsafe", lambda repo, rel: None)   # the link came after the check
    with pytest.raises(cf.Refused, match="symlink"):
        cf.apply(repo, [cf.Change("AGENTS.md", "map", "mine\n")])
    assert outside.read_text() == "theirs\n"


def test_main_exits_2_when_a_write_is_refused(tmp_path, monkeypatch, capsys):
    repo = make_repo(tmp_path / "r", {"pkg/a.go": "1\n"})
    monkeypatch.setattr(cf, "plan", lambda repo, tracked=None: (
        [cf.Change(".git/AGENTS.md", "folder", "x\n")], []))
    assert cf.main(["--repo", str(repo)]) == 2
    err = capsys.readouterr().err
    assert ".git/AGENTS.md is not written" in err
    assert not (repo / ".git" / "AGENTS.md").exists()
