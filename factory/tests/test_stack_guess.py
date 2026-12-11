"""Guessed commands from the top-level files (Go and Rust are proven by these tests only)."""
import json

from stack_guess import Guess, config_text, guess


def scripts(folder, *names):
    (folder / "package.json").write_text(json.dumps({"scripts": {n: "x" for n in names}}))


def settings(found):
    return {(item.setting, item.command) for item in found}


def test_an_empty_folder_gives_no_guess(tmp_path):
    assert guess(tmp_path) == []


def test_package_json_scripts_with_npm(tmp_path):
    scripts(tmp_path, "lint", "typecheck", "test", "build")
    found = guess(tmp_path)
    assert settings(found) == {("LINT_CMD", "npm run lint"), ("TYPECHECK_CMD", "npm run typecheck"),
                               ("TEST_CMD", "npm run test")}
    assert found[0].because == "package.json has a lint script"


def test_pnpm_and_yarn_from_their_lock_files(tmp_path):
    scripts(tmp_path, "test")
    (tmp_path / "pnpm-lock.yaml").write_text("")
    assert ("TEST_CMD", "pnpm run test") in settings(guess(tmp_path))
    (tmp_path / "pnpm-lock.yaml").unlink()
    (tmp_path / "yarn.lock").write_text("")
    assert ("TEST_CMD", "yarn run test") in settings(guess(tmp_path))


def test_python(tmp_path):
    (tmp_path / "pyproject.toml").write_text("")
    assert settings(guess(tmp_path)) == {("LINT_CMD", "ruff check ."),
                                         ("TYPECHECK_CMD", "pyright"), ("TEST_CMD", "pytest")}


def test_go(tmp_path):
    (tmp_path / "go.mod").write_text("module x\n")
    assert {("LINT_CMD", "go vet ./..."), ("TYPECHECK_CMD", "go build ./..."),
            ("TEST_CMD", "go test ./...")} <= settings(guess(tmp_path))


def test_rust(tmp_path):
    (tmp_path / "Cargo.toml").write_text("")
    assert settings(guess(tmp_path)) == {("LINT_CMD", "cargo clippy -- -D warnings"),
                                         ("TYPECHECK_CMD", "cargo check"),
                                         ("TEST_CMD", "cargo test")}


def test_dep_audit_names_each_lock_file(tmp_path):
    for name in ("package-lock.json", "uv.lock"):
        (tmp_path / name).write_text("")
    assert ("DEP_AUDIT_CMD", "osv-scanner scan source --lockfile package-lock.json "
            "--lockfile uv.lock") in settings(guess(tmp_path))


def test_a_package_json_in_a_subfolder_is_not_read(tmp_path):
    (tmp_path / "sub").mkdir()
    scripts(tmp_path / "sub", "lint")
    (tmp_path / "sub" / "package-lock.json").write_text("")
    assert guess(tmp_path) == []


def test_config_text_puts_each_guess_above_its_empty_setting():
    template = "# lint\nLINT_CMD=\nTEST_CMD=\nSECRET_SCAN_CMD=gitleaks\n"
    text = config_text([Guess("LINT_CMD", "npm run lint", "package.json has a lint script")],
                       template)
    assert text == ("# lint\n# guess (package.json has a lint script): LINT_CMD=npm run lint\n"
                    "LINT_CMD=\nTEST_CMD=\nSECRET_SCAN_CMD=gitleaks\n")
