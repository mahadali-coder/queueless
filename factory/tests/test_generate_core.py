import generate_core


def test_it_writes_every_file(tmp_path, capsys):
    assert generate_core.write_or_check(tmp_path, {"a/b.txt": "x\n"}, ("a",), False) == 0
    assert (tmp_path / "a" / "b.txt").read_text(encoding="utf-8") == "x\n"
    assert "wrote a/b.txt" in capsys.readouterr().out


def test_check_writes_nothing_and_names_what_differs(tmp_path, capsys):
    assert generate_core.write_or_check(tmp_path, {"a/b.txt": "x\n"}, ("a",), True) == 2
    assert not (tmp_path / "a").exists()
    err = capsys.readouterr().err
    assert "a/b.txt differs" in err and "Run: make ai-tools" in err


def test_a_stranger_file_in_a_generated_folder_is_named(tmp_path, capsys):
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "mine.txt").write_text("y", encoding="utf-8")
    assert generate_core.write_or_check(tmp_path, {"a/b.txt": "x\n"}, ("a",), False) == 2
    assert "a/mine.txt is not a generated file" in capsys.readouterr().err


def test_the_command_in_the_notes_is_the_one_the_generator_names(tmp_path, capsys):
    assert "`make ai-tools` from s.md" in generate_core.front("s.md", {"name": "x"})
    local = generate_core.front("s.md", {"name": "x"}, by="make ai-tools-local")
    assert "`make ai-tools-local` from s.md" in local
    generate_core.write_or_check(tmp_path, {"b.txt": "x\n"}, (), True, by="make ai-tools-local")
    assert "Run: make ai-tools-local" in capsys.readouterr().err


def test_validate_skill_is_one_text_with_a_section_per_built_tool():
    from pathlib import Path

    import validators
    root = Path(__file__).resolve().parents[2]
    text = generate_core.validate_skill(root, "factory/install")
    fields, body = validators.split_front_matter(text)
    assert fields["name"] == "validate" and fields["description"]
    assert fields["allowed-tools"] == "Bash(factory/scripts/validate.sh *)"
    assert "factory/install" in text
    source = (root / "factory/validators/validate.md").read_text(encoding="utf-8")
    assert body.startswith(source.rstrip("\n") + "\n")
    headings = [line for line in body.splitlines() if line.startswith("## In ")]
    assert headings == ["## In Claude Code", "## In Codex", "## In OpenCode"]
    assert "`run:` line with the task tool" in body.split("## In OpenCode", 1)[1]


def test_the_opencode_section_names_the_agents_the_write_tool_and_the_ask_lines():
    from pathlib import Path

    import validators
    root = Path(__file__).resolve().parents[2]
    section = generate_core.validate_skill(root).split("## In OpenCode", 1)[1]
    assert "`run:` line with the task tool" in section
    for name in validators.NAMES:
        assert f"`{name}-checker`" in section
    assert "write tool" in section and "<folder>/<checker>.raw.txt" in section
    # The probe, (e): the main session ran `validate.sh ask` itself and got an answer.
    assert "`ask:` line" in section and "factory/scripts/validate.sh ask <checker>" in section
    assert "own shell" not in section
