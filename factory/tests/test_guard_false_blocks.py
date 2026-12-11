"""#236 items 1 to 5: false blocks of ordinary work, each fixed narrowly, with the nearest
dangerous variant of each pinned as still blocked."""
from pathlib import Path

import pytest

import guard

TMP = "/scratch-area"
GUARD_ENV_WORDS = ("POSIXLY_CORRECT", "SHELL" "OPTS", "BASHOPTS")


@pytest.fixture(autouse=True)
def one_known_temp_folder(monkeypatch):
    monkeypatch.delenv("SIMPLE_BACKUP_SUFFIX", raising=False)
    monkeypatch.delenv("VERSION_CONTROL", raising=False)
    for name in GUARD_ENV_WORDS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(guard, "temp_dirs", lambda: {Path(TMP), Path("/var/tmp")})


def decide(repo, command, branch="236-x"):
    return guard.decide({"tool": "command", "command": command, "path": ""}, repo, branch, False)


def reason(name):
    return getattr(guard, name)


# Item 1: a listed name inside a commit message given with -m or --message in quotes the shell
# reads as data, on a line that is only `git commit` with plain options, is message text.
@pytest.mark.parametrize("command", [
    'git commit -m "read the ENV notes"',
    "git commit -m 'read the ENV notes'",
    'git commit -am "export PERL5OPT in the docs"',
    'git commit --message "notes on [x] and PERL5OPT=1"',
    "git commit -m 'read' -m 'ENV'",
    "git commit --message='PERL5OPT=x is blocked now'",
    "git commit -m 'Notes on ${x@P}' -m 'and make SHELL=x'",
    'git commit -m"read SHELL"',
    "git commit -q -m 'for ENV in a b'",
])
def test_236_item_1_a_listed_name_in_a_commit_message_is_text(repo, command):
    assert decide(repo, command) is None


@pytest.mark.parametrize("command, name", [
    # Another command on the line: the setting is real.
    ('git commit -m "notes" ; read ENV', "ENV_CODE_REASON"),
    ('git commit -m "notes" && export PERL5OPT=-Mx', "ENV_CODE_REASON"),
    ('git commit -m "read the notes"\nread ENV', "ENV_CODE_REASON"),
    ('PERL5OPT=-Mx git commit -m "notes"', "ENV_CODE_REASON"),
    ('read ENV; git commit -m "notes"', "ENV_CODE_REASON"),
    ('git commit -m "notes" | read ENV', "ENV_CODE_REASON"),
    # A message the shell still reads: $, a backtick or a backslash in double quotes.
    ('git commit -m "x $(read ENV)"', "ENV_CODE_REASON"),
    ('git commit -m "x `read ENV`"', "ENV_CODE_REASON"),
    ('git commit -m "${x@P}"', "TRANSFORM_REASON"),
    ('git commit -m "PERL5OPT=$x"', "ENV_CODE_REASON"),
    # Text outside the quotes, or a word after the message that is not an option.
    ("git commit -m 'notes' read ENV", "ENV_CODE_REASON"),
    ("git commit -m 'notes'PERL5OPT=x", "ENV_CODE_REASON"),
    # git with an option before commit, or not git commit at all.
    ("git -c x=y commit -m 'read ENV'", "ENV_CODE_REASON"),
    ("git tag -m 'read ENV' v1", "ENV_CODE_REASON"),
    ("echo 'read ENV'", "ENV_CODE_REASON"),
    ("make 'SHELL=x' check", "MAKE_SETTING_REASON"),
])
def test_236_item_1_a_real_setting_next_to_a_commit_still_blocks(repo, command, name):
    assert decide(repo, command) == reason(name)


@pytest.mark.parametrize("command", [
    # The older rules still read the whole commit line (not part of #236).
    'git commit -m "set EDITOR=vim"',
    "git commit -n -m 'read ENV'",
    "git commit --no-verify -m 'read ENV'",
    "git commit -m 'POSIXLY_CORRECT'",
    'git commit --message "a[HOME=1] in the notes"',
])
def test_236_item_1_older_commit_rules_are_unchanged(repo, command):
    assert decide(repo, command) is not None


# Item 2: python -m with the project's own package app (`make user` runs `python -m app.user`).
@pytest.mark.parametrize("command", [
    "python -m app.user",
    "python3 -m app.openapi",
    "python3 -m app",
    "uv run --project backend python -m app.user",
    "python3 -I -m app.core.cli --x y",
])
def test_236_item_2_python_runs_the_project_package(repo, command):
    assert decide(repo, command) is None


@pytest.mark.parametrize("command, name", [
    ("python3 -m json.tool a.json Makefile", "PYTHON_MODULE_REASON"),
    ("python3 -m apps.user", "PYTHON_MODULE_REASON"),
    ("python3 -m app_user", "PYTHON_MODULE_REASON"),
    ("python3 -m application", "PYTHON_MODULE_REASON"),
    ("python3 -m appdirs", "PYTHON_MODULE_REASON"),
    ("python3 -m app..user", "PYTHON_MODULE_REASON"),
    ("python3 -m app.", "PYTHON_MODULE_REASON"),
    ("python3 -m app-user", "PYTHON_MODULE_REASON"),
    ("python3 -m pip install x", "PYTHON_MODULE_REASON"),
    ("uv run python -m http.server", "PYTHON_MODULE_REASON"),
    ("python3 -m app.$x", "INLINE_CODE_REASON"),
    ("python3 -m app.u*", "INLINE_CODE_REASON"),
    ("python3 -c 'import app' -m app", "INLINE_CODE_REASON"),
    ("PYTHONPATH=/tmp python3 -m app.user", "ENV_CODE_REASON"),
])
def test_236_item_2_other_modules_still_block(repo, command, name):
    assert decide(repo, command) == reason(name)


# Item 3: --suffix and --fixtures hold `fix` by accident; they do not write. --prefix does write
# (npm, pip and uv install into it), so it stays a write option.
@pytest.mark.parametrize("command", [
    "uv run --project factory pytest --fixtures",
    "uv run --project factory pytest --fixtures-per-test factory/tests",
    "npx x --suffix .md factory",
])
def test_236_item_3_options_with_fix_by_accident(repo, command):
    assert decide(repo, command) is None


@pytest.mark.parametrize("command", [
    "npm install --prefix factory x",
    "npx x --prefix=.github",
    "uv pip install --prefix factory x",
    "npx eslint --fix factory",
    "npx eslint --fix-dry-run .github",
    "npx x --autofix .github",
    "npx x --fixAll .github",
    "uv run ruff check --unsafe-fixes --fix factory",
    "uv run --project factory pytest --fixtures --fix x",
    "uv run --project factory pytest --fixtures -o x",
    "npx x --suffix .md --write factory",
    "npx x --fixtures-write .github",
])
def test_236_item_3_write_options_still_block(repo, command):
    assert decide(repo, command) == reason("TOOL_WRITE_REASON")


# Item 4: a package with extras, quoted or not.
@pytest.mark.parametrize("command", [
    "uv add 'python-jose[cryptography]'",
    'uv add "python-jose[cryptography]"',
    "uv add python-jose[cryptography]",
    "uv add 'python-jose[cryptography]>=3.3'",
    "uv add 'pydantic[email]' 'uvicorn[standard]'",
    "uv add 'python-multipart[x]'",
    "uv add 'node_tools[all]'",
    "uv add 'pydantic[email]>=2'",
])
def test_236_item_4_a_package_with_extras(repo, command):
    assert decide(repo, command) is None


@pytest.mark.parametrize("command, name", [
    # The bracket may match a runner or wrapper name (or stay itself and read as one).
    ("uv run python[3] -c 1", "TOOL_WORD_REASON"),
    ("uv run pytho[n] -c 1", "TOOL_WORD_REASON"),
    ("uv run python3.1[2] -c 1", "TOOL_WORD_REASON"),
    ("uv run perl5.3[8] -e 1", "TOOL_WORD_REASON"),
    ("npx vi[m] x", "TOOL_WORD_REASON"),
    ("npx node[js] -e 1", "TOOL_WORD_REASON"),
    ("uv run s[h] -c x", "TOOL_WORD_REASON"),
    ("uvx ba[s]h x", "TOOL_WORD_REASON"),
    ("npx ma[k]e -f x", "TOOL_WORD_REASON"),
    # Not the plain extras form: a range, a negation, a star, a second group, a path.
    ("uv run python-jose[a-z] -c 1", "TOOL_WORD_REASON"),
    ("uv run python-jose[!x] -c 1", "TOOL_WORD_REASON"),
    ("uv run python-jose[^x] -c 1", "TOOL_WORD_REASON"),
    ("uv run python-jose[x]* -c 1", "TOOL_WORD_REASON"),
    ("uv run python[3][.] -c 1", "TOOL_WORD_REASON"),
    ("uv run /usr/bin/python[3] -c 1", "TOOL_WORD_REASON"),
    ("uv run perl5.38-x86_64-linux-gn[u] -e 1", "TOOL_WORD_REASON"),
    ("npx node-* x", "TOOL_WORD_REASON"),
    # Review A1: uvx reads `name[extras]==version` as a package whose command is the bare name.
    ("uvx 'python[x]==3.12' -c x", "TOOL_WORD_REASON"),
    ("uvx 'perl[x]>=5' -e x", "TOOL_WORD_REASON"),
    ("uvx 'node[x]~=1' -e x", "TOOL_WORD_REASON"),
    ("uvx 'ruby[x]>=1' -e x", "TOOL_WORD_REASON"),
    ("uvx 'php[x]>=1' -r x", "TOOL_WORD_REASON"),
    ("uvx 'tsx[x]>=1' -e x", "TOOL_WORD_REASON"),
    ("uvx 'Rscript[x]>=1' -e x", "TOOL_WORD_REASON"),
    ("uvx 'sqlite3[x]>=1'", "TOOL_WORD_REASON"),
    ("uvx 'python3.12[x]>=1' -c x", "TOOL_WORD_REASON"),
    ("uvx 'bash[x]' -c x", "TOOL_WORD_REASON"),
    ("uvx 'vim[x]==1' x", "TOOL_WORD_REASON"),
    # A wrapper name that ends in digits, then a version ending (found by a sweep).
    ("uvx 'i3863.12[x]~=1' -e x", "TOOL_WORD_REASON"),
    ("uv run 'x86_643.12[x]' -e x", "TOOL_WORD_REASON"),
    ("npx 'linux643[x]' x", "TOOL_WORD_REASON"),
])
def test_236_item_4_a_pattern_that_may_name_a_runner_still_blocks(repo, command, name):
    assert decide(repo, command) == reason(name)


# Item 5: a scoped npm package whose last part is a runner name, added as a package.
@pytest.mark.parametrize("command", [
    "pnpm add -D @types/node",
    "pnpm add @types/node@20",
    "npm install -D @types/node",
    "npm i --save-dev @types/node",
    "yarn add -D @types/node",
    "bun add -d @types/node",
    "cd frontend && pnpm add -D @types/node",
    "pnpm add -D @types/pypy3",
])
def test_236_item_5_a_scoped_package_named_like_a_runner(repo, command):
    assert decide(repo, command) is None


@pytest.mark.parametrize("command, name", [
    # Run, not added: the scoped word may be a file ./@types/node.
    ("pnpm exec @types/node", "INLINE_CODE_REASON"),
    ("echo x | pnpm exec @types/node", "INLINE_CODE_REASON"),
    ("npx @types/node -e 1", "INLINE_CODE_REASON"),
    ("pnpm dlx @types/node", "INLINE_CODE_REASON"),
    ("npm exec @types/node", "INLINE_CODE_REASON"),
    ("uv run @types/node -e 1", "INLINE_CODE_REASON"),
    ("pnpm add -D x && pnpm exec @types/node", "INLINE_CODE_REASON"),
    ("@types/node -e 1", "INLINE_CODE_REASON"),
    # Added, but a word that is not a scoped package still reads as a runner.
    ("pnpm add -D node -e 1", "INLINE_CODE_REASON"),
    ("pnpm add -D ./node -e 1", "INLINE_CODE_REASON"),
    ("pnpm add -D x/node -e 1", "INLINE_CODE_REASON"),
    ("pnpm add -D @types/x/node -e 1", "INLINE_CODE_REASON"),
    # Only `add`, `install` or `i` right after the tool: an option value may stand first
    # (`--filter add exec`), so `pnpm --dir frontend add` stays blocked (accepted).
    ("pnpm --filter add exec @types/node", "INLINE_CODE_REASON"),
    ("pnpm --dir frontend add -D @types/node", "INLINE_CODE_REASON"),
    ("npx add @types/node", "INLINE_CODE_REASON"),
    # A scoped word does not hide what follows it.
    ("pnpm add @types/node node -e 1", "INLINE_CODE_REASON"),
    ("pnpm add @types/node --prefix factory", "TOOL_WRITE_REASON"),
])
def test_236_item_5_a_runner_after_a_tool_still_blocks(repo, command, name):
    assert decide(repo, command) == reason(name)
