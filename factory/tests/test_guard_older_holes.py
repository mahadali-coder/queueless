"""#275: holes the review of #271 found (#236 items 1 to 6) that were there before it, each
blocked bluntly, with the nearest variants pinned and ordinary work kept open."""
from pathlib import Path

import pytest

import guard
from gate_helpers import git

TMP = "/scratch-area"
GUARD_ENV_WORDS = ("POSIXLY_CORRECT", "SHELL" "OPTS", "BASHOPTS")


@pytest.fixture(autouse=True)
def one_known_temp_folder(monkeypatch):
    monkeypatch.delenv("SIMPLE_BACKUP_SUFFIX", raising=False)
    monkeypatch.delenv("VERSION_CONTROL", raising=False)
    for name in GUARD_ENV_WORDS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(guard, "temp_dirs", lambda: {Path(TMP), Path("/var/tmp")})


@pytest.fixture
def project(repo):
    """The repository with the folders a command may go into."""
    for folder in ("backend/app", "frontend/src", "factory/scripts", "build"):
        (repo / folder).mkdir(parents=True)
    return repo


def decide(repo, command, branch="275-x"):
    return guard.decide({"tool": "command", "command": command, "path": ""}, repo, branch, False)


def reason(name):
    return getattr(guard, name)


# Item 1: a runner named with a version (`node@20`, `python@3.12`, `python==3.12`) after a tool
# is read as the runner.
@pytest.mark.parametrize("command, name", [
    ("npx node@20 -e 'x'", "INLINE_CODE_REASON"),
    ("uvx python@3.12 -c 'x'", "INLINE_CODE_REASON"),
    ("npx node@latest -e x", "INLINE_CODE_REASON"),
    ("npx 'node@20' -e x", "INLINE_CODE_REASON"),
    ('npx "node@20" -e x', "INLINE_CODE_REASON"),
    ("npx -y node@20 -e x", "INLINE_CODE_REASON"),
    ("npx --yes node@20 -p x", "INLINE_CODE_REASON"),
    ("npx node@20", "INLINE_CODE_REASON"),
    ("pnpm dlx node@20 -e x", "INLINE_CODE_REASON"),
    ("yarn dlx node@20 -e x", "INLINE_CODE_REASON"),
    ("bunx node@20 -e x", "INLINE_CODE_REASON"),
    ("npm exec node@20 -- -e x", "INLINE_CODE_REASON"),
    ("npm exec --package=node@20 -- node -e x", "INLINE_CODE_REASON"),
    ("npx -p node@20 node -e x", "INLINE_CODE_REASON"),
    ("env npx node@20 -e x", "INLINE_CODE_REASON"),
    ("./node_modules/.bin/npx node@20 -e x", "INLINE_CODE_REASON"),
    ("npx ./node_modules/.bin/node@20 -e x", "INLINE_CODE_REASON"),
    ("uvx python@3.12", "INLINE_CODE_REASON"),
    ("uv tool run python@3.12 -c x", "INLINE_CODE_REASON"),
    ("uvx python==3.12 -c x", "INLINE_CODE_REASON"),
    ("uvx 'python>=3.12' -c x", "INLINE_CODE_REASON"),
    ("uvx --from python@3.12 python -c x", "INLINE_CODE_REASON"),
    ("uvx perl@5 -e x", "INLINE_CODE_REASON"),
    ("npx deno@1 eval x", "INLINE_CODE_REASON"),
    ("npx nodejs@20 -e x", "INLINE_CODE_REASON"),
    ("uvx pypy3@7 x.py", "NO_OPTION_RUNNER_REASON"),
    ("npx tsx@4 x.ts", "NO_OPTION_RUNNER_REASON"),
    ("npx bash@5 -c x", "SHELL_TEXT_REASON"),
    ("npx vim@latest x", "RUNNER_REASON"),
])
def test_275_item_1_a_runner_with_a_version_is_the_runner(repo, command, name):
    assert decide(repo, command) == reason(name)


@pytest.mark.parametrize("command", [
    "npx node@20 --version",
    "npx prettier@3 --check .",
    "npm install lodash@4",
    "pnpm add @types/node@20",
    "uv add 'pydantic>=2'",
])
def test_275_item_1_a_package_with_a_version_stays_open(repo, command):
    assert decide(repo, command) is None


# Item 2: tools that write the whole tree or a named path in place, with no write option the
# guard read before (ruff format, black, prettier --write, eslint --fix and the like).
@pytest.mark.parametrize("command", [
    "ruff format",
    "ruff format .",
    "uv run ruff format",
    "uvx ruff format .",
    "uvx ruff@0.6 format .",
    "uv run ruff format factory",
    "ruff format factory/scripts/guard.py",
    "ruff format backend/../factory",
    "ruff format ..",
    "ruff format --config ruff.toml",
    "ruff check --fix",
    "ruff check --fix .",
    "ruff check . --fix",
    "ruff --fix .",
    "ruff check --unsafe-fixes .",
    "ruff check --config 'fix = true' .",
    "ruff check --config ruff.toml .",
    "ruff check --fix-only",
    "ruff format -- factory",
    "ruff format --line-length 100",
    "black .",
    "uv run black .",
    "uvx 'black[jupyter]' .",
    "black Makefile",
    "isort .",
    "npx prettier --write .",
    "npx prettier -w .",
    "npx prettier -lw .",
    "npx prettier . --write",
    "npx prettier --write -- .",
    "npx prettier --write ./",
    "npx prettier --write /",
    "npx prettier --write ~",
    "prettier --write src/../factory/x.js",
    "npx prettier@3 --write .",
    "npx -y prettier --write .",
    "npx --package=prettier prettier --write .",
    "pnpm exec prettier --write .",
    "npm exec -- prettier --write .",
    "./node_modules/.bin/prettier --write .",
    "prettier --write .",
    "npx prettier --write '**/*.js'",
    "npx prettier --write '{src,factory}/x.js'",
    "prettier --write $x",
    "black $(cat list)",
    "npx eslint --fix .",
    "npx eslint --fix",
    "npx eslint . --fix",
    "npx eslint -c x.js --fix",
    "npx stylelint --fix '**/*.css'",
    "yapf -i -r .",
    "autopep8 -i -r .",
    "black -l 100 .",
    "uvx black@24 .",
    "uvx --from black black .",
    "uv tool run black .",
    "npx @biomejs/biome format --write .",
    "npx @biomejs/biome check --apply",
    "dprint fmt",
    "node node_modules/.bin/prettier --write .",
    "node ./node_modules/prettier/bin/prettier.cjs --write .",
    "node /usr/lib/node_modules/prettier/bin/prettier.cjs --write .",
    "python .venv/bin/black factory",
    "python3 backend/.venv/bin/ruff format factory",
    "python .venv/bin/isort factory",
    "python backend/.venv/bin/ruff check --fix factory",
    "pipx run black factory",
    "pipx run ruff format factory",
    "pipx run --spec black black factory",
    "npx prettier --write .factory",
    "prettier --write 'docs/**/*.md' AGENTS.md",
    "cd factory && ruff format",
    "cd factory/scripts && black .",
    # A tool option that runs the command in another folder: the guard cannot read the paths.
    "uv run --directory factory ruff format x.py",
    "pnpm --dir sub exec prettier --write x.js",
    "yarn --cwd sub prettier --write x.js",
    "npm --prefix=sub exec eslint -- --fix x.js",
    # Review 2, item 5: a pattern that may match a control file, in a folder a formatter may
    # write otherwise.
    "prettier --write --parser markdown 'docs/CODEOWNER*'",
    "npx prettier --write 'docs/C*'",
    "prettier --write 'docs/*'",
    "npx prettier --write '.factory/*.env'",
])
def test_275_item_2_a_tool_that_writes_a_tree_blocks(project, command):
    assert decide(project, command) == reason("TREE_WRITE_REASON")


@pytest.mark.parametrize("command", [
    "pnpm --dir sub exec touch x",
    "uv run --directory sub touch x",
])
def test_275_item_2_a_tool_in_another_folder_writes_no_relative_path(project, command):
    assert decide(project, command).startswith("x ") and reason("LOST_WRITE") in decide(
        project, command)


@pytest.mark.parametrize("command", [
    "ruff check .",
    "uv run --frozen --project factory ruff check .",
    "ruff check --no-fix .",
    "ruff check --config ruff.toml backend",
    "ruff check --extend-select I --fix backend",
    "npx prettier -l .",
    "npx eslint --fix -c x.js frontend/src",
    "black --check --diff .",
    "node node_modules/prettier/bin/prettier.cjs --check .",
    "autopep8 --in-place x.py",
    "npx prettier --write docs",
    "npx prettier --write 'docs/**/*.md'",
    "eslint --fix-dry-run factory",
    "python scripts/black_report.py",
    "ruff format --check .",
    "ruff format --diff",
    "uv run ruff format backend",
    "ruff format backend/app/main.py",
    "uv run ruff format --line-length 100 backend",
    "black --check .",
    "black backend",
    "isort --check-only .",
    "npx prettier --check .",
    "npx prettier --write src/app.ts",
    "npx prettier --write 'frontend/src/**/*.ts'",
    "npx eslint --fix frontend/src/app.ts",
    "cd backend && ruff format",
    "cd frontend && npx prettier --write .",
    "cd frontend && npx eslint --fix",
    "uv add --dev black isort",
    "uv add 'black[jupyter]'",
    "pnpm add -D prettier eslint",
])
def test_275_item_2_ordinary_formatting_stays_open(project, command):
    assert decide(project, command) is None


# Item 2: patches, whose file names the guard does not read.
@pytest.mark.parametrize("command", [
    "git apply x.patch",
    "git apply --index x.patch",
    "git apply -",
    "git apply --check --apply x.patch",
    "git apply --stat --app x.patch",
    "git am x.mbox",
    "git am --abort",
    "git apply --3way x.patch",
    "git apply --check x.patch && git apply x.patch",
    "patch -p1 < x.patch",
    "patch -p1 -i x.patch",
    "patch --dry-run -p1 -i x.patch",
    "env patch a.txt x.patch",
    "/usr/bin/patch a.txt x.patch",
    "uv run patch a.txt x.patch",
    "cat x.patch | patch -p1",
])
def test_275_item_2_a_patch_blocks(repo, command):
    assert decide(repo, command) == reason("PATCH_REASON")


@pytest.mark.parametrize("command", [
    "git apply --check x.patch",
    "git apply --stat x.patch",
    "git am --show-current-patch",
    "git apply --numstat x.patch",
    "git diff > x.patch",
])
def test_275_item_2_reading_a_patch_stays_open(repo, command):
    assert decide(repo, command) is None


# Item 2: git writes files from a commit or the index into the tree.
@pytest.mark.parametrize("command", [
    "git checkout -- factory",
    "git restore -- factory",
    "git restore factory",
    "git checkout HEAD~3 -- factory/scripts/guard.py",
    "git checkout main factory",
    "git checkout -- Makefile",
    "git checkout -- AGENTS.md",
    "git checkout -- .githooks/pre-commit",
    "git restore --source=HEAD~3 factory",
    "git restore -s HEAD~1 .",
    "git restore --staged --worktree factory",
    "git restore -SW factory",
    "git checkout -- ':/'",
    "git checkout -- ':(top)factory'",
    "git checkout -- '*.sh'",
    "git checkout -- 'fact?ry'",
    "git checkout -- backend/../factory",
    "git checkout -- {src,factory}",
    "git checkout -- $x",
    "git checkout --pathspec-from-file=x",
    "git restore --pathspec-from-file x",
    "git checkout-index -a -f",
    "git checkout-index factory/x",
    "git read-tree -u HEAD~3",
    "git read-tree --reset -u HEAD",
    "git read-tree -mu HEAD",
    "git checkout-index --all",
    "git checkout --ours -- factory",
    "git checkout -- FACTORY",
    "git checkout -- ./factory",
    "git checkout -- fact\\ory",
    "git -c x=y checkout -- factory",
    "git restore --source HEAD~1 --worktree -- .",
    "cd factory && git checkout -- x",
    "git checkout HEAD~3 .",
    "git checkout HEAD~3 -- .",
    "git restore -s HEAD~1 -W .",
    "git checkout HEAD~1 -- '*.py'",
    "git checkout v1.0.0 -- docs",
    "git restore --source=HEAD~1 docs",
    "git checkout -p HEAD~3",
    "git restore -p -s HEAD~3",
    "git checkout -- 'factory/*.py'",
    "git checkout -- '*.md'",
    "git checkout -- '.git*'",
    "git restore -- 'fac*'",
    # Review 2, item 2: git reads the start of a long option as the whole one.
    "git restore --sour=HEAD~5 .",
    "git restore --sou HEAD~5 .",
    "git restore --so=main -- .",
    "git restore --sourc main factory",
    "git restore --sta -W --sour HEAD~5 .",
    "git restore -S --worktree --so HEAD~5 .",
    "git restore --pathspec-f=x",
    "git checkout --paths=x",
    "git restore --patc -s HEAD~3",
    "git checkout --patc HEAD~3",
    "git checkout --conflict HEAD HEAD~5 -- .",
    "git checkout --conflict diff3 HEAD~5 .",
    # The index from another commit, which a later `git checkout .` writes into the tree.
    "git restore --staged --source=HEAD~5 factory",
    "git restore --sta --so=HEAD~5 .",
    "git reset HEAD~5 -- factory",
    "git reset -q main -- .",
    "git reset HEAD~5 factory/scripts/guard.py",
    "git reset --mix HEAD~5 -- factory",
    "git reset -p HEAD~5",
    "git restore --s=HEAD~5 .",
    "git restore -Ws HEAD~5 .",
    # Review 2, item 3: a pattern that may match a control path, at any depth.
    "git restore 'docs/CODEOWNER?'",
    "git restore 'docs/CODE*'",
    "git checkout -- 'docs/C*'",
    "git checkout HEAD -- 'docs/*'",
    "git restore 'docs/[C]ODEOWNERS'",
    "git restore '*/CODEOWNERS'",
    "git restore '*/*.py'",
    "git restore '**/guard.py'",
    "git restore 'd*'",
    "git restore '.factory/*.env'",
    "git restore '.factory/l*'",
    "git restore 'Make*'",
    "git restore '*file'",
    "git restore 'f*/scripts/guard.py'",
    "cd backend && git restore '../fac*'",
    "git restore .factory",
    "git restore REPO",
    "git restore REPO/",
    "git restore 'REPO/fac*'",
    "cd backend && git restore ..",
])
def test_275_item_2_git_writing_control_files_from_history_blocks(project, command):
    assert decide(project, command.replace("REPO", str(project))) == reason("GIT_RESTORE_REASON")


# Review 2, item 4: objects, the index or a ref written by hand, so that the index and HEAD are
# not the committed content any more (`update-index ... && git checkout .`).
@pytest.mark.parametrize("command", [
    "git update-index --add --cacheinfo 100644,e69de29bb2d1d6434b8b29ae775a8cf2d3e5391,factory/x",
    "git update-index --cacheinfo 100644 e69de29bb2d1d6434b8b29ae775a8cf2d3e5391 factory/x",
    "git update-index --index-info < x",
    "git update-index --cache 100644,abc,factory/x",
    "git update-index --add factory/x",
    "git update-index --stdin < x",
    "git update-index --refresh --cacheinfo 100644,abc,factory/x",
    "git --no-pager update-index --index-info",
    "git update-index --chmod=+x factory/x",
    "echo x | git hash-object -w --stdin",
    "git hash-object -wt blob x",
    "git hash-object --stdin -w",
    "git commit-tree abc -p HEAD -m x",
    "git update-ref refs/heads/275-x abc",
    "git update-ref HEAD abc",
    "git read-tree HEAD",
    "git read-tree HEAD~5",
    "git read-tree --empty",
    "git fast-import < x",
    "git replace HEAD abc",
    "git symbolic-ref HEAD refs/heads/x",
    "git symbolic-ref -d HEAD",
    "git update-index --add --cacheinfo 100644,abc,factory/x && git checkout .",
])
def test_275_review_2_writing_git_objects_by_hand_blocks(repo, command):
    assert decide(repo, command) == reason("GIT_OBJECTS_REASON")


@pytest.mark.parametrize("command", [
    "git checkout main",
    "git checkout -b 275-x",
    "git restore backend/app/main.py",
    "git checkout -- backend/app/main.py",
    "git checkout HEAD -- frontend/src",
    "git restore --staged factory/x",
    "git restore --staged .",
    "git restore -S .",
    # Review: throwing away one's own changes brings back the committed or staged content.
    "git checkout .",
    "git checkout -- .",
    "git restore .",
    "git restore -W .",
    "git checkout HEAD .",
    "git checkout HEAD -- .",
    "git checkout -p",
    "git restore -p",
    "git restore backend/app/*.py",
    "git restore -- '*.py'",
    "git checkout -- '*.lock'",
    "git restore docs",
    "git switch main",
    "git restore -s HEAD~1 -- src",
    "git restore --staged -- .",
    "git apply --stat x.patch",
    "cd backend && git restore .",
    "git restore ./",
    "git restore ./.",
    "git restore REPO/docs",
    "git restore 'd?cs'",
    "git restore 'backend/app/*.py'",
    "git checkout -- 'frontend/src/*.ts'",
    "git restore --staged --source=HEAD factory/x",
    "git reset",
    "git reset HEAD",
    "git reset -- factory/x",
    "git update-index --refresh",
    "git update-index -q --really-refresh",
    "git update-index --assume-unchanged backend/x",
    "git hash-object a.txt",
    "git symbolic-ref HEAD",
    "git symbolic-ref --short HEAD",
])
def test_275_item_2_ordinary_git_stays_open(project, command):
    assert decide(project, command.replace("REPO", str(project))) is None


@pytest.mark.parametrize("command", [
    "git checkout -",
    "git checkout feature/factory-notes",
    "git checkout docs",
    "git reset HEAD~1",
    "git reset --soft HEAD~1",
])
def test_275_item_2_ordinary_moves_with_their_targets_stay_open(project, command):
    """#278 fix round 1: a move whose target the guard cannot find blocks, so these rows have
    their targets here: an earlier commit, the branch, the folder and an earlier branch."""
    (project / "docs").mkdir()
    (project / "docs" / "x.md").write_text("x\n")
    (project / "a.txt").write_text("second\n")
    git(project, "add", "-A")
    git(project, "commit", "-q", "-m", "Second", "-m", "Step: P1-S1")
    git(project, "branch", "feature/factory-notes")
    git(project, "checkout", "-q", "-b", "275-x")
    git(project, "checkout", "-q", "main")
    git(project, "checkout", "-q", "275-x")
    assert decide(project, command) is None


# Item 2: the mode or owner of a control file or of a folder that holds them.
@pytest.mark.parametrize("command", [
    "chmod +x factory/x",
    "chmod -x factory/scripts/guard.sh",
    "chmod -R 777 .",
    "chmod 000 .githooks",
    "chmod a-x .git/hooks/pre-commit",
    "chmod --reference=a.txt factory/x",
    "chmod u+x $f",
    "chmod +x 'factory/*'",
    "chmod 755 backend/../factory",
    "chmod 644 Makefile",
    "chmod 700 ..",
    "chown -R x .",
    "chgrp x Makefile",
    "setfacl -m u:x:rwx factory",
    "chattr +i Makefile",
    "chmod +x ./factory/x",
    "chmod u+x 'Makefile'",
    "chmod +x backend/../Makefile",
    "chmod --recursive 777 ..",
    "chmod +x .",
    "chmod 777 /",
    "chown x:y factory/x",
    "env chmod +x factory/x",
    "uv run chmod +x factory/x",
    "/bin/chmod -x .githooks/pre-push",
])
def test_275_item_2_chmod_on_control_files_blocks(project, command):
    assert decide(project, command) == reason("MODE_REASON")


@pytest.mark.parametrize("command", [
    "chmod +x scripts/run.sh",
    "chmod 644 notes.txt",
    "chmod -R u+w build",
    "cd build && chmod -R 755 .",
    "chmod -R +x frontend",
])
def test_275_item_2_ordinary_chmod_stays_open(project, command):
    assert decide(project, command) is None


# Item 2: archives, whose file names the guard does not read.
@pytest.mark.parametrize("command", [
    "unzip a.zip",
    "unzip a.zip -d out",
    "unzip -o a.zip",
    "unzip -: a.zip",
    "uv run unzip a.zip",
    "/usr/bin/unzip a.zip",
    "7z x a.zip",
    "7za e a.zip",
    "unzip -qq a.zip",
    "unzip -o -dfactory x.zip",
    "unzip -o x.zip -dfactory",
    "unzip -o -d.github x.zip",
    "unzip -o -d.claude x.zip",
    "unzip -o x.zip -d REPO/factory",
    "unzip x.zip -d /scratch-area/../etc",
    "7zz x a.zip",
    "7zzs x a.zip",
    "p7zip -d a.7z",
    "unzip -n a.zip -d /tmp/x",
    "7z x -o/tmp a.zip",
    "7z a out.7z src",
    # Review 2, item 1: a first archive may plant a link in the temp folder that a second one
    # writes through, so a temp folder is no safer.
    "unzip x.zip -d /scratch-area/x",
    "unzip -o /scratch-area/x.zip -d /scratch-area/out",
    "unzip -o a.zip -d /scratch-area/out && unzip -o b.zip -d /scratch-area/out",
    "unzip -d/scratch-area/x a.zip",
    "unzip -qod /var/tmp/x a.zip",
    "7z x -o/scratch-area/x a.zip",
])
def test_275_item_2_unpacking_an_archive_blocks(repo, command):
    assert decide(repo, command.replace("REPO", str(repo))) == reason("ARCHIVE_REASON")


@pytest.mark.parametrize("command", [
    "unzip -l a.zip",
    "unzip -t a.zip",
    "unzip -v a.zip",
    "unzip -Z a.zip",
    "unzip -p a.zip x > out.txt",
    "7z l a.zip",
    "unzip -tq a.zip",
    "unzip -ld factory x.zip",
])
def test_275_item_2_reading_an_archive_stays_open(repo, command):
    assert decide(repo, command) is None


# Item 2: sponge writes the file it names.
@pytest.mark.parametrize("command, path", [
    ("sponge factory/x", "factory/x"),
    ("sort a.txt | sponge Makefile", "Makefile"),
    ("sponge -a AGENTS.md", "AGENTS.md"),
    ("uv run sponge .github/x", ".github/x"),
])
def test_275_item_2_sponge_into_a_control_file_blocks(repo, command, path):
    assert decide(repo, command) == f"{path} {guard.CONTROL_REASON}"


def test_275_item_2_sponge_into_a_plain_file_stays_open(repo):
    assert decide(repo, "sort a.txt | sponge a.txt") is None


# Item 2: rename runs a perl expression, or a pattern that may move any file.
@pytest.mark.parametrize("command", [
    "rename s/a/b/ x",
    "rename 's/^/factory\\//' a.txt",
    "prename s/a/b/ x",
    "file-rename s/a/b/ x",
    "perl-rename s/a/b/ x",
    "rename.ul a b x",
    "mmv 'a*' 'factory/#1'",
    "uv run rename s/a/b/ x",
    "env rename s/a/b/ x",
    "mcp 'a*' 'factory/#1'",
    "mln 'a*' 'factory/#1'",
    "mad 'a*' x",
    "vidir",
    "qmv build",
    "rename -n s/a/b/ x",
    "/usr/bin/rename s/a/b/ x",
    # Review 2, item 7: mmv and its names read pairs from stdin with no from and to words, and
    # `;` is one of their patterns.
    "mcp < /scratch-area/pairs",
    "printf 'a factory/x\\n' | mcp",
    "mad < pairs",
    "mln",
    "mcp -n",
    "mcp 'a;b' c",
    "mln -s 'a;b' c",
    "perl /usr/bin/rename s/a/b/ x",
])
def test_275_item_2_rename_blocks(repo, command):
    assert decide(repo, command) == reason("RENAME_REASON")


# `mcp` is also the command of the Python MCP package.
@pytest.mark.parametrize("command", [
    "uv run mcp dev server.py",
    "mcp run server.py",
])
def test_275_review_2_the_mcp_command_stays_open(repo, command):
    assert decide(repo, command) is None


# gzip and its kind pack or unpack each named file beside it.
@pytest.mark.parametrize("command", [
    "gunzip factory/x.gz",
    "gzip -r .",
    "zstd a.txt -o factory/x",
    "xz -d .github/a.xz",
    "uv run gunzip Makefile.gz",
    "gunzip AGENTS.md.gz",
    "zstd --output-dir-flat=factory x",
    "zstd --output-dir-mirror=factory x",
    "zstd --output-dir-flat factory x",
    "zstd -dc x.zst -o factory/scripts/guard.py",
    "zstd -d -c x.zst -o factory/scripts/guard.py",
    "zstd -d x.zst -ofactory/x",
    "lz4 -l x factory/x",
    "lz4 -dc x.lz4 factory/x",
    "brotli -c -o factory/x x",
    "brotli -c --output=factory/x x",
])
def test_275_item_2_packing_a_control_file_in_place_blocks(project, command):
    assert decide(project, command) == reason("COMPRESS_REASON")


@pytest.mark.parametrize("command", [
    "gzip notes.txt",
    "gzip -dc factory/x.gz > out.txt",
    "xz -d build/a.xz",
    "gzip -l factory/x.gz",
    "xz -dc --suffix=x factory/a",
    "zstd -d build/x.zst -o build/x",
    "zstd -dc build/x.zst > out.txt",
])
def test_275_item_2_packing_other_files_stays_open(project, command):
    assert decide(project, command) is None


# A pattern after a tool that may name one of these programs.
@pytest.mark.parametrize("command", [
    "npx prettie? --write .",
    "uvx 'blac[k]' .",
    "npx 'renam?' s/a/b/ x",
    "uvx 'chmo?' +x factory/x",
    "npx prettier --write $x",
])
def test_275_item_2_a_pattern_that_may_name_a_writer_blocks(repo, command):
    assert decide(repo, command) == reason("TOOL_WORD_REASON")


# Item 3: --script-shell (and --shell) picks the shell that runs a script.
@pytest.mark.parametrize("command", [
    "npm --script-shell ./x run test",
    "npm --script-shell=/tmp/x run test",
    "npm run test --script-shell x",
    "npm run --script-shell x test",
    "pnpm --script-shell x run test",
    "yarn --script-shell x test",
    "npm --script-sh x run test",
    "npm explore x --shell ./y",
    "npx --shell=./y x",
    "env npm --script-shell x run test",
    "npm run test -- --script-shell x",
    "npm --shell x explore y",
    "npm exec --shell x y",
    "npx --shell x y",
    # Review 2, item 6: --shell anywhere but after ls, with option values skipped.
    "npm run test --shell x",
    "npm run build --shell /x",
    "npm --workspace foo explore x --shell /x",
    "npm -w foo exec --shell /x y",
    "pnpm run x --shell y",
    "npm --shell /x ls",
    "npm --prefix ls exec --shell /x y",
    # A shell text given to npx, npm exec or pnpm.
    "npx -c 'node -e x'",
    "npm exec -c 'node -e x'",
    "npx --call 'node -e x'",
    "npm exec --call='node -e x'",
    "pnpm exec -c 'x'",
    "pnpm --dir frontend exec -c 'x'",
    "pnpm dlx -c 'x'",
    "npx -p prettier -c 'prettier --write .'",
    "npx --package=prettier -c 'x'",
    "pnpm exec --shell-mode 'x'",
    # A setting of the script shell, kept for every later run.
    "npm config set script-shell x",
    "npm set script-shell=x",
    "pnpm config set script-shell x",
    "yarn config set scriptShell x",
])
def test_275_item_3_a_script_shell_blocks(repo, command):
    assert decide(repo, command) == reason("TOOL_SHELL_REASON")


@pytest.mark.parametrize("command", [
    "npm run test",
    "pnpm --dir frontend run lint",
    "npm --scope x init",
    "npm config get script-shell",
    "npm ls --shell",
    "npm list --depth 0 --shell",
    "npx eslint -c x.js frontend/src/a.ts",
    "npm run test -- -c x",
])
def test_275_item_3_ordinary_scripts_stay_open(repo, command):
    assert decide(repo, command) is None


# Item 4: a wrapper with no command after a tool gives the wrapper reason, not a crash.
@pytest.mark.parametrize("command", [
    "npx flock",
    "uvx flock -x",
    "npx timeout",
    "npx nice --bad x",
    "uv run flock --bad x ls",
    "uv run flock",
    "pnpm exec timeout",
    "npx flock -c 'ls'",
])
def test_275_item_4_a_wrapper_after_a_tool_gives_a_reason(repo, command):
    assert decide(repo, command) == reason("WRAPPER_REASON")


def test_275_item_4_the_guard_says_why_on_the_command_line(repo):
    import json
    import os
    import subprocess
    script = Path(__file__).resolve().parents[1] / "scripts" / "guard.sh"
    done = subprocess.run([str(script)], input=json.dumps({"tool": "command",
                                                           "command": "npx flock"}),
                          cwd=repo, env={**os.environ, "FACTORY_ROOT": str(repo)},
                          capture_output=True, text=True, check=False)
    assert done.returncode == 2 and "wrapper" in done.stderr
