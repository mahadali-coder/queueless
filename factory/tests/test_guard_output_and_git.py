"""#278: output options, wrappers the guard does not know, git moves to another commit, and the
other holes the reviews of #275 and #236 found, with the ordinary work that stays open."""
import os
import shutil
import subprocess
from pathlib import Path

import cc_generate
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


def decide(repo, command, branch="278-x"):
    return guard.decide({"tool": "command", "command": command, "path": ""}, repo, branch, False)


def blocks(repo, command, expected):
    """`expected` is the name of a reason in guard, or a part of a path reason."""
    found = decide(repo, command)
    if hasattr(guard, expected):
        assert found == getattr(guard, expected)
    else:
        assert found is not None and expected in found


def commit(root, message="x"):
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", message, "-m", "Step: P1-S1")


@pytest.fixture
def history(repo):
    """`repo` with control files on main, and branches: `old` changes a control file, `same`
    changes only a.txt. The work goes on in `278-x`, made from main. Two stashes: stash@{0}
    holds a change of a.txt, stash@{1} one of a control file."""
    (repo / "factory" / "scripts").mkdir(parents=True)
    (repo / "factory" / "scripts" / "guard.py").write_text("v2\n")
    (repo / "Makefile").write_text("check:\n")
    commit(repo, "Control files")
    git(repo, "checkout", "-q", "-b", "old")
    (repo / "factory" / "scripts" / "guard.py").write_text("v1\n")
    commit(repo, "Older guard")
    git(repo, "checkout", "-q", "-b", "same", "main")
    (repo / "a.txt").write_text("other\n")
    commit(repo, "Other text")
    git(repo, "checkout", "-q", "-b", "278-x", "main")
    (repo / "factory" / "scripts" / "guard.py").write_text("stashed\n")
    git(repo, "stash", "-q")
    (repo / "a.txt").write_text("stashed\n")
    git(repo, "stash", "-q")
    return repo


# Item 1 of the issue and the comments: output options and output words of common tools.
@pytest.mark.parametrize("command, expected", [
    ("sort -o .claude/settings.json in", "control file"),
    ("sort --output=factory/scripts/guard.py in", "control file"),
    ("uniq in .claude/settings.json", "control file"),
    ("shuf -o .githooks/pre-commit in", "control file"),
    ("shuf --output=.githooks/pre-commit in", "control file"),
    ("curl -sSo .claude/settings.json https://example.org/x", "control file"),
    ("curl -so .github/x file:///etc/hostname", "control file"),
    ("curl -o factory/x https://example.org/x", "control file"),
    ("curl --output factory/x https://example.org/x", "control file"),
    ("curl --output=factory/x https://example.org/x", "control file"),
    ("curl -ofactory/x https://example.org/x", "control file"),
    ("curl --output-dir factory -O https://example.org/x", "control file"),
    ("curl -O https://example.org/Makefile", "control file"),
    ("curl --remote-name https://example.org/AGENTS.md", "control file"),
    ("curl -D factory/h https://example.org/x", "control file"),
    ("curl -c .claude/cookies https://example.org/x", "control file"),
    ("wget -qO factory/scripts/guard.py https://example.org/x", "control file"),
    ("wget -O factory/x https://example.org/x", "control file"),
    ("wget --output-document=factory/x https://example.org/x", "control file"),
    ("wget -P factory https://example.org/x", "control file"),
    ("wget --directory-prefix=factory https://example.org/x", "control file"),
    ("wget https://example.org/install.sh", "control file"),
    ("aria2c -d factory https://example.org/x", "control file"),
    ("aria2c --dir=.github https://example.org/x", "control file"),
    ("gh release download v1 -D factory", "control file"),
    ("gh release download v1 --dir .github", "control file"),
    ("gh release download v1 -O factory/x", "control file"),
    ("gh run download 12 -D factory", "control file"),
    ("gh release download v1", "OUTPUT_FOLDER_REASON"),
    ("gh run download 12", "OUTPUT_FOLDER_REASON"),
    ("gh repo clone x/y factory/y", "control file"),
    ("gh gist clone abc .github/y", "control file"),
    ("tsc --outDir factory", "control file"),
    ("tsc --outFile factory/x.js", "control file"),
    ("tsc --declarationDir .github", "control file"),
    ("npx tsc --outDir factory", "control file"),
    ("pip download -d factory x", "control file"),
    ("pip download --dest factory x", "control file"),
    ("pip install --target factory x", "control file"),
    ("pip install -t factory x", "control file"),
    ("pip3 install --prefix .github x", "control file"),
    ("pip wheel -w factory x", "control file"),
    ("uv venv factory/v", "control file"),
    ("uv venv --seed .github/v", "control file"),
    ("virtualenv factory/v", "control file"),
    ("uv pip install --target factory x", "control file"),
    ("uv pip compile -o factory/r.txt pyproject.toml", "control file"),
    ("npm pack --pack-destination factory", "control file"),
    ("ssh-keygen -t ed25519 -f factory/x", "control file"),
    ("ssh-keygen -f.github/x", "control file"),
    ("openssl rand -out factory/x 8", "control file"),
    ("openssl req -new -keyout factory/k -out x", "control file"),
    ("gcc -o factory/x a.c", "control file"),
    ("cc -ofactory/x a.c", "control file"),
    ("ld -o factory/x a.o", "control file"),
    ("strip -o factory/x a.o", "control file"),
    ("go build -o factory/x", "control file"),
    ("cargo build --target-dir factory", "control file"),
    ("cargo build --target-dir=.github", "control file"),
    ("pandoc -o factory/x a.md", "control file"),
    ("pandoc --output=AGENTS.md a.md", "control file"),
    ("iconv -f utf-8 -t ascii -o factory/x a.txt", "control file"),
    ("base64 -o factory/x a.txt", "control file"),
    ("logsave factory/x ls", "control file"),
    ("logsave -a .github/x ls", "control file"),
    ("mktemp factory/XXXX", "control file"),
    ("mktemp -p factory", "control file"),
    ("mkfifo factory/x", "control file"),
    ("split a.txt factory/x", "control file"),
    ("csplit -f factory/x a.txt 1", "control file"),
    ("less -o factory/x a.txt", "control file"),
    ("some-tool --out=factory/x", "control file"),
    ("some-tool --output-file .claude/x", "control file"),
    ("some-tool --dest .github", "control file"),
    ("some-tool --target-directory=.githooks", "control file"),
    ("some-tool --log-file .factory/log/x", "in .factory/log/"),
    ("some-tool -o Makefile", "control file"),
    ("some-tool -out .claude/x", "control file"),
    ("uv run some-tool -o factory/x", "control file"),
    ("tar -cf factory/x.tar backend", "control file"),
    ("tar --create --file=.github/x.tar backend", "control file"),
    ("tar cf factory/x.tar backend", "control file"),
])
def test_output_options_naming_a_held_path_block(repo, command, expected):
    blocks(repo, command, expected)


@pytest.mark.parametrize("command, expected", [
    ("git diff --no-index --output=.claude/settings.json a b", "control file"),
    ("git diff --output factory/x", "control file"),
    ("git log --output=factory/x", "control file"),
    ("git log --outp=factory/x", "control file"),
    ("git show --output=factory/x", "control file"),
    ("git range-diff --output=factory/x a b", "control file"),
    ("git archive -o factory/x HEAD", "control file"),
    ("git archive --output=.github/x HEAD", "control file"),
    ("git format-patch -o factory HEAD~1", "control file"),
    ("git format-patch --output-directory .github HEAD~1", "control file"),
    ("git bundle create factory/x HEAD", "control file"),
    ("git bugreport -o factory", "control file"),
    ("git clone https://example.org/x factory/y", "control file"),
    ("git clone https://example.org/factory.git", "control file"),
    ("git clone --depth 1 https://example.org/x .github/y", "control file"),
    ("git worktree add factory/w", "control file"),
    ("git worktree add -b x .github/w main", "control file"),
    ("git worktree move w factory/w", "control file"),
    ("git submodule add https://example.org/x factory/y", "control file"),
    ("git submodule add -b main https://example.org/x .github/y", "control file"),
    ("git init factory/y", "control file"),
    ("git merge-file factory/scripts/guard.py base evil", "control file"),
    ("git merge-file -q .claude/settings.json a b", "control file"),
    ("git merge-file --theirs .githooks/pre-commit a b", "control file"),
    ("git merge-file -L a -L b -L c Makefile a b", "control file"),
    ("git config --file .claude/settings.json a.b c", "control file"),
    ("git config -f factory/x a.b c", "control file"),
    ("git config --file=.github/x a.b c", "control file"),
    ("git sparse-checkout set backend", "SPARSE_REASON"),
    ("git sparse-checkout set --no-cone /backend/", "SPARSE_REASON"),
    ("git sparse-checkout add backend", "SPARSE_REASON"),
    ("git sparse-checkout init", "SPARSE_REASON"),
    ("git sparse-checkout reapply", "SPARSE_REASON"),
    ("git -c core.sparseCheckout=true checkout", "GIT_PROGRAM_REASON"),
    ("git config core.sparseCheckout true", "GIT_PROGRAM_REASON"),
    ("git mktree", "GIT_OBJECTS_REASON"),
    ("git mktag", "GIT_OBJECTS_REASON"),
    ("git unpack-objects", "GIT_OBJECTS_REASON"),
    ("git index-pack x.pack", "GIT_OBJECTS_REASON"),
    ("git stash store abc", "GIT_OBJECTS_REASON"),
    ("git bisect start HEAD old", "BISECT_REASON"),
    ("git bisect bad", "BISECT_REASON"),
    ("git switch --orphan x", "ORPHAN_REASON"),
])
def test_git_writes_a_held_path_or_the_tree(repo, command, expected):
    blocks(repo, command, expected)


def test_git_clean_and_stash_that_delete_ignored_control_files(repo):
    (repo / ".factory" / "log").mkdir(parents=True)
    (repo / ".factory" / "log" / "events.jsonl").write_text("{}\n")
    for command in ("git clean -fdx", "git clean -fdX", "git clean -f -x", "git clean -xfd .",
                    "git stash --all", "git stash -a", "git stash push --all -m x",
                    "git stash save -a"):
        blocks(repo, command, "CLEAN_REASON")
    for command in ("git clean -fd", "git clean -ndx", "git clean --dry-run -x",
                    "git stash -u", "git stash", "git stash push -m x"):
        assert decide(repo, command) is None, command


def test_git_clean_without_x_blocks_an_untracked_control_file(repo):
    (repo / "factory").mkdir()
    (repo / "factory" / "new.py").write_text("x\n")
    blocks(repo, "git clean -fd", "CLEAN_REASON")
    blocks(repo, "git stash -u", "CLEAN_REASON")
    assert decide(repo, "git clean -n") is None


# Item 2 and the #275 review: git moves to another commit. Fix round 1 made it blunt: a move
# is open only when the target changes no control file compared with HEAD; main has no
# allowance.
@pytest.mark.parametrize("command", [
    "git switch old",
    "git switch -c new old",
    "git switch --detach old",
    "git checkout old",
    "git checkout -b new old",
    "git checkout -f old",
    "git checkout --detach old",
    "git reset --hard old",
    "git reset --keep old",
    "git reset --merge old",
    "git reset --soft old",
    "git reset old",
    "git reset -q old",
    "git reset --hard HEAD~1",
    "git merge old",
    "git merge --no-ff -m x old",
    "git rebase old",
    "git rebase --onto old main",
    "git cherry-pick old",
    "git cherry-pick main..old",
    "git revert old",
    "git stash apply stash@{1}",
    "git stash pop stash@{1}",
    "git stash branch x stash@{1}",
    "git stash apply 1",
    "git switch no-such-branch",
])
def test_a_move_to_other_control_files_blocks(history, command):
    blocks(history, command, "GIT_MOVE_REASON")


@pytest.mark.parametrize("command", [
    "git switch same",
    "git switch main",
    "git switch -c new",
    "git switch -c new same",
    "git checkout same",
    "git checkout main",
    "git checkout -b new",
    "git checkout -f",
    "git checkout -",
    "git reset --hard",
    "git reset --hard same",
    "git reset same",
    "git reset HEAD",
    "git merge same",
    "git merge main",
    "git merge --abort",
    "git rebase main",
    "git rebase --continue",
    "git cherry-pick same",
    "git revert same",
    "git stash apply",
    "git stash pop",
    "git stash apply stash@{0}",
    "git stash list",
    "git stash show stash@{1}",
    "git bisect reset",
    "git bisect log",
    "git sparse-checkout list",
    "git sparse-checkout disable",
])
def test_a_move_to_the_same_control_files_stays_open(history, command):
    assert decide(history, command) is None


@pytest.mark.parametrize("command", [
    "git fetch && git merge same",
    "git stash && git stash pop",
    "git status; git switch same",
    "git add -A && git reset --hard same",
])
def test_a_move_after_another_git_command_on_the_line_blocks(history, command):
    blocks(history, command, "GIT_MOVE_LINE_REASON")


def test_a_move_from_the_older_branch_back_to_main_blocks_too(history):
    """Fix round 1: no allowance for main. From `old`, main has other control files."""
    git(history, "checkout", "-q", "old")
    blocks(history, "git switch main", "GIT_MOVE_REASON")
    blocks(history, "git switch same", "GIT_MOVE_REASON")
    blocks(history, "git reset --hard main", "GIT_MOVE_REASON")
    assert decide(history, "git switch old") is None


def test_the_main_branch_on_the_remote_counts_as_main(history, tmp_path):
    """With a remote, origin/main is the main branch, and a stale local main does not count."""
    git(tmp_path, "clone", "-q", "--bare", str(history), "remote.git")
    git(history, "remote", "add", "origin", str(tmp_path / "remote.git"))
    git(history, "fetch", "-q", "origin")
    git(history, "branch", "-f", "main", "old")
    assert decide(history, "git merge origin/main") is None
    blocks(history, "git merge main", "GIT_MOVE_REASON")


# Item 3 and the #236 review: wrappers the guard does not know run the rest of the line.
@pytest.mark.parametrize("command, expected", [
    ("ssh-agent sh -c 'touch .github/x'", "control file"),
    ("dbus-run-session touch .github/x", "control file"),
    ("xvfb-run -a touch .github/x", "control file"),
    ("chronic black factory", "TREE_WRITE_REASON"),
    ("cross-env A=1 touch .github/x", "control file"),
    ("dotenv -- touch .github/x", "control file"),
    ("op run -- touch .github/x", "control file"),
    ("doppler run -- touch .github/x", "control file"),
    ("doppler run --command 'touch .github/x'", "control file"),
    ("sops exec-env s.yaml 'touch .github/x'", "control file"),
    ("aws-vault exec p -- touch .github/x", "control file"),
    ("perf stat touch .github/x", "control file"),
    ("perf record -g -- rm -rf factory", "control file"),
    ("hyperfine 'touch .github/x'", "control file"),
    ("hyperfine --warmup 3 'echo; rm -rf factory'", "control file"),
    ("watchexec -- black factory", "TREE_WRITE_REASON"),
    ("watchexec -e py 'black factory'", "TREE_WRITE_REASON"),
    ("nodemon -x 'touch .github/x'", "control file"),
    ("tini -- touch .github/x", "control file"),
    ("dumb-init touch .github/x", "control file"),
    ("gosu u touch .github/x", "control file"),
    ("su-exec u touch .github/x", "control file"),
    ("chpst -u x touch .github/x", "control file"),
    ("fakechroot touch .github/x", "control file"),
    ("proxychains touch .github/x", "control file"),
    ("torsocks touch .github/x", "control file"),
    ("catchsegv touch .github/x", "control file"),
    ("dotnet tool run x touch .github/x", "control file"),
    ("volta run touch .github/x", "control file"),
    ("fnm exec -- touch .github/x", "control file"),
    ("nodenv exec touch .github/x", "control file"),
    ("some-wrapper python -c 'x'", "INLINE_CODE_REASON"),
    ("some-wrapper bash -c 'echo $x'", "SHELL_TEXT_REASON"),
    ("ssh-agent dbus-run-session touch .github/x", "control file"),
    ("cd backend && perf stat touch ../.github/x", "../.github/x"),
    ("fd . factory -x chmod 000", "FD_REASON"),
    ("fd -e py . factory -X black", "FD_REASON"),
    ("fdfind --exec rm . factory", "FD_REASON"),
    ("fd --exec-batch=rm . factory", "FD_REASON"),
    ("ls factory/* | entr chmod 000 /_", "ENTR_REASON"),
    ("rg --pre ./x pattern", "COMMAND_OPTION_REASON"),
    ("rg --pre=./x pattern", "COMMAND_OPTION_REASON"),
    ("pixi run 'touch .github/x'", "control file"),
    ("devbox run 'touch .github/x'", "control file"),
    ("go run -exec x main.go", "COMMAND_OPTION_REASON"),
    ("go test -exec=x ./...", "COMMAND_OPTION_REASON"),
    ("go build -toolexec x", "COMMAND_OPTION_REASON"),
    ("go vet -vettool=x", "COMMAND_OPTION_REASON"),
    ("go env -w CC=x", "COMMAND_OPTION_REASON"),
    ("GOFLAGS=-toolexec=x go build", "ENV_CODE_REASON"),
    ("JAVA_TOOL_OPTIONS=-javaagent:x.jar java -jar app.jar", "ENV_CODE_REASON"),
    ("mysql -e 'system touch .github/x'", "COMMAND_OPTION_REASON"),
    ("mysql --execute='\\! touch x'", "COMMAND_OPTION_REASON"),
    ("mariadb -e 'system ls'", "COMMAND_OPTION_REASON"),
    ("psql -c '\\! touch x'", "COMMAND_OPTION_REASON"),
])
def test_commands_run_through_wrappers_and_runners_block(repo, command, expected):
    blocks(repo, command, expected)


# Items 4 and 5 and the #236 comments: unpackers, npm settings, output names in the environment.
@pytest.mark.parametrize("command, expected", [
    ("cpio -idm < a.cpio", "ARCHIVE_REASON"),
    ("cpio --extract < a.cpio", "ARCHIVE_REASON"),
    ("cpio -pd factory < list", "ARCHIVE_REASON"),
    ("ar x a.a", "ARCHIVE_REASON"),
    ("ar -x a.a", "ARCHIVE_REASON"),
    ("jar xf a.jar", "ARCHIVE_REASON"),
    ("jar -xf a.jar", "ARCHIVE_REASON"),
    ("ar rcs factory/x.a a.o", "control file"),
    ("jar cf factory/x.jar a", "control file"),
    ("tar -xzf a.tgz -C factory", "control file"),
    ("tar -C .github -xf a.tar", "control file"),
    ("tar --directory=factory -xf a.tar", "control file"),
    ("tar -xf a.tar factory/scripts/guard.py", "control file"),
    ("tar xf a.tar Makefile", "control file"),
    ("bsdtar -xf a.tar -C factory", "control file"),
    ("npm --userconfig=x run a", "NPM_SETTING_REASON"),
    ("npm --userconfig x run a", "NPM_SETTING_REASON"),
    ("npm --globalconfig=x install", "NPM_SETTING_REASON"),
    ("npm --node-options=--require=x run a", "NPM_SETTING_REASON"),
    ("pnpm --config.node-options=--require=x run a", "NPM_SETTING_REASON"),
    ("npm config edit", "NPM_SETTING_REASON"),
    ("npm config set node-options=--require=x", "NPM_SETTING_REASON"),
    ("npm config set userconfig x", "NPM_SETTING_REASON"),
    ("npx --userconfig=x prettier --check src", "NPM_SETTING_REASON"),
    ("TMPDIR=factory pytest", "control file"),
    ("TMPDIR=.github/t make test", "control file"),
    ("COVERAGE_FILE=factory/x pytest", "control file"),
    ("env COVERAGE_FILE=.github/x pytest", "control file"),
    ("export TMPDIR=factory", "control file"),
    ("CARGO_TARGET_DIR=factory cargo build", "control file"),
    ("PIP_TARGET=factory pip install x", "ENV_CODE_REASON"),     # fix round 3: any value
    ("HISTFILE=Makefile bash x.sh", "control file"),
    ("DESTDIR=.github make install", "control file"),
    ("uvx tclsh-8.6 x.tcl", "RUNNER_REASON"),
    ("npx tclsh_8.6 x.tcl", "RUNNER_REASON"),
])
def test_unpackers_npm_settings_and_output_names_block(repo, command, expected):
    blocks(repo, command, expected)


# Ordinary work stays open.
@pytest.mark.parametrize("command", [
    "curl -o /scratch-area/x https://example.org/x",
    "curl -sSo out.json https://example.org/x",
    "curl -fsSL https://example.org/x",
    "curl -O https://example.org/data.json",
    "curl --output-dir /scratch-area -O https://example.org/Makefile",
    "curl -d '{\"a\": 1}' -H 'Content-Type: application/json' https://example.org/x",
    "wget -O /scratch-area/x https://example.org/x",
    "wget -P /scratch-area https://example.org/Makefile",
    "sort -o out.txt in.txt",
    "sort factory/x",
    "shuf -o out.txt in.txt",
    "git clone https://example.org/x /scratch-area/y",
    "git clone https://example.org/x ../y",
    "git clone https://example.org/x.git backend/vendor/x",
    "git worktree add ../w",
    "git worktree list",
    "git diff --output=/scratch-area/d.patch",
    "git log --oneline -- factory",
    "git diff --stat factory",
    "git show HEAD:factory/scripts/guard.py",
    "git format-patch -o /scratch-area/p HEAD~1",
    "git archive -o /scratch-area/x.tar HEAD",
    "git config --file .gitmodules --get submodule.x.path",
    "git config -f factory/x --list",
    "git config --get user.name",
    "git merge-file -p factory/scripts/guard.py a b",
    "git merge-file notes.txt a b",
    "git ls-files -o factory",
    "tsc --outDir dist",
    "tsc --noEmit -p frontend",
    "npx tsc --outDir dist",
    "go build -o bin/app",
    "go build ./...",
    "go test ./...",
    "go run main.go",
    "go env GOPATH",
    "gcc -o build/app a.c",
    "gcc -O2 -fno-omit-frame-pointer -o build/app a.c",
    "cargo build --target-dir target",
    "cargo build --target x86_64-unknown-linux-gnu",
    "pip download -d /scratch-area x",
    "pip install --target /scratch-area/t x",
    "pip install black",
    "pip install ipython",
    "uv venv",
    "uv pip compile -o requirements.txt pyproject.toml",
    "npm pack --pack-destination /scratch-area",
    "ssh-keygen -t ed25519 -f /scratch-area/k",
    "ssh-keygen -y -f /scratch-area/k",
    "openssl rand -out /scratch-area/x 8",
    "pandoc -o docs/x.html docs/x.md",
    "iconv -f utf-8 -t ascii -o out.txt a.txt",
    "logsave /scratch-area/log make test",
    "gh release download v1 -D /scratch-area/x",
    "gh repo clone x/y /scratch-area/y",
    "gh issue list --json number -q '.[].number'",
    "grep -o factory docs/x.md",
    "grep -rno Makefile docs",
    "rg -o sh factory",
    "ls -lo factory",
    "find . -name a -o -name b",
    "ps -o pid,cmd",
    "kubectl get pods -o json",
    "ruff check --output-format=json backend",
    "uv run pytest -k 'a or b'",
    "uv run --project factory pytest factory/tests -q",
    "uv add 'pydantic>=2, <3'",
    "which python",
    "type python3",
    "man git",
    "brew install git make",
    "apt-get install -y python3 git",
    "perf stat ls",
    "perf stat touch a.txt",
    "hyperfine 'ls -l'",
    "xvfb-run -a uv run pytest",
    "dotenv -- uv run pytest",
    "watchexec -e py -- uv run pytest",
    "nodemon -x 'uv run pytest'",
    "cross-env NODE_ENV=production pnpm build",
    "alembic revision -m 'add users table'",
    "uvicorn app.main:app --reload",
    "fd -e py . backend",
    "fd . factory",
    "rg --pre-glob '*.gz' x",
    "ls *.py | entr uv run pytest",
    "pixi run test",
    "pixi run 'uv run pytest'",
    "mysql -e 'select 1'",
    "psql -c 'select 1'",
    "tar -xzf a.tgz",
    "tar -czf out.tgz src",
    "tar -tf a.tar",
    "tar -xzf a.tgz -C /scratch-area/x",
    "tar -xf a.tar backend/a.py",
    "cpio -t < a.cpio",
    "cpio -o < list",
    "ar t a.a",
    "jar tf a.jar",
    "npm run lint",
    "npm config get registry",
    "npm config list",
    "TMPDIR=/scratch-area pytest",
    "COVERAGE_FILE=.coverage pytest",
    "NODE_ENV=production pnpm build",
    "TMPDIR=$(mktemp -d) pytest",
    "export OUT_DIR=dist",
])
def test_ordinary_work_stays_open(repo, command):
    assert decide(repo, command) is None, command


def test_a_pull_request_on_the_origin_stays_open(repo):
    git(repo, "remote", "add", "origin", "git@github.com:o/r.git")      # #442: origin only
    assert decide(repo, "gh pr create --title 'Guard' --body 'Closes #278. rm -rf is blocked; so "
                        "is touch .github/x.'") is None


# The false blocks of the second review of #236 (last comment of the issue).
@pytest.mark.parametrize("command", [
    "java -jar app.jar",
    "java -Xmx512m -jar build/app.jar --port 8080",
    "cmake -E make_directory build",
    "cmake -E copy backend/a.py build/",
    "cmake -E copy_if_different a.txt build/a.txt",
    "cmake -E copy_directory backend build/backend",
    "npx cpy 'src/*.png' dist",
    "npx cpy --cwd=src '*.png' ../dist",
    "npx cpy a.txt dist",
    "yarn exec tsc --noEmit",
])
def test_false_blocks_of_the_236_review_are_open(repo, command):
    assert decide(repo, command) is None, command


@pytest.mark.parametrize("command, expected", [
    # The nearest dangerous forms stay blocked.
    ("java -jar app.jar.sh", "NO_OPTION_RUNNER_REASON"),
    ("java -XX:OnError=x -jar app.jar", "NO_OPTION_RUNNER_REASON"),
    ("java -cp . Main", "NO_OPTION_RUNNER_REASON"),
    ("java Main.java", "NO_OPTION_RUNNER_REASON"),
    ("java @args -jar app.jar", "NO_OPTION_RUNNER_REASON"),
    ("java -jar $x", "NO_OPTION_RUNNER_REASON"),
    ("cmake -E make_directory factory/x", "COMMAND_OPTION_REASON"),
    ("cmake -E copy backend/a.py .github/", "COMMAND_OPTION_REASON"),
    ("cmake -E copy_directory backend .", "COMMAND_OPTION_REASON"),
    ("npx cpy 'src/*.png' factory", "control file"),
    ("npx cpy 'src/*.png' .", "top of the project"),
    ("npx cpy --cwd=src '*.png' ..", "folder change"),
    ("npx cpy --cwd=src '*.png' ../.github", "folder change"),
    ("npx cpy 'src/*.png' dist --rename=../Makefile", "UNREADABLE_TARGET"),
    ("npx cpy 'src/$x' dist", "TOOL_WORD_REASON"),
    # yarn exec joins its words into a shell text: a word with a space stays blocked (accepted).
    ("yarn exec 'tsc --noEmit'", "TOOL_TEXT_REASON"),
])
def test_the_nearest_dangerous_forms_still_block(repo, command, expected):
    if expected == "UNREADABLE_TARGET":
        assert decide(repo, command) is not None
        return
    blocks(repo, command, expected)


# The Claude Code hook fails closed: a missing hook script, or one that fails, blocks the call.
def run_pre_hook(project: Path, script: str | None) -> int:
    hook = project / "factory" / "ai-tools" / "claude-code" / "hook.sh"
    if script is not None:
        hook.parent.mkdir(parents=True, exist_ok=True)
        hook.write_text(script)
        hook.chmod(0o755)
    command = next(group["hooks"][0]["command"]
                   for event, groups in cc_generate.settings()["hooks"].items()
                   if event == "PreToolUse" for group in groups)
    done = subprocess.run(["sh", "-c", command], input="{}", capture_output=True, text=True,
                          env={**os.environ, "CLAUDE_PROJECT_DIR": str(project)}, check=False)
    return done.returncode


def test_the_pre_hook_fails_closed(tmp_path):
    assert run_pre_hook(tmp_path / "gone", None) == 2
    assert run_pre_hook(tmp_path / "fails", "#!/bin/sh\nexit 1\n") == 2
    assert run_pre_hook(tmp_path / "blocks", "#!/bin/sh\nexit 2\n") == 2
    assert run_pre_hook(tmp_path / "allows", "#!/bin/sh\nexit 0\n") == 0


# Fix round 1 of #278 (the review of PR #286). A: git moves, made blunt.
@pytest.fixture
def remotes(history, tmp_path):
    """`history` with an origin that has 278-x as the upstream, a tag and a branch both named
    `both`, and branches only on remotes: `guess` on `up` (old control files) and `samely` on
    origin (the same control files)."""
    git(tmp_path, "clone", "-q", "--bare", str(history), "remote.git")
    git(history, "remote", "add", "origin", str(tmp_path / "remote.git"))
    git(history, "fetch", "-q", "origin")
    git(history, "branch", "-q", "-u", "origin/278-x")
    git(history, "tag", "both", "old")
    git(history, "branch", "both", "same")
    git(history, "update-ref", "refs/remotes/up/guess", "old")
    git(history, "update-ref", "refs/remotes/origin/samely", "same")
    return history


@pytest.mark.parametrize("command, expected", [
    ("git switch both", "GIT_MOVE_REASON"),
    ("git checkout both", "GIT_MOVE_REASON"),
    ("git switch guess", "GIT_MOVE_REASON"),
    ("git checkout guess", "GIT_MOVE_REASON"),
    ("git cherry-pick same^!", "GIT_MOVE_REASON"),
    ("git cherry-pick same^@", "GIT_MOVE_REASON"),
    ("git revert main..same", "GIT_MOVE_REASON"),
    ("git cherry-pick ^main same", "GIT_MOVE_REASON"),
    ("git checkout old --", "GIT_MOVE_REASON"),
    ("git reset --hard old --", "GIT_MOVE_REASON"),
    ("git checkout same --", "GIT_MOVE_REASON"),
    ("git switch same --", "GIT_MOVE_REASON"),
    ("git switch -m old", "GIT_MOVE_REASON"),
    ("git checkout -m old", "GIT_MOVE_REASON"),
    ("git checkout --merge old", "GIT_MOVE_REASON"),
    ("git checkout --conflict=diff3 old", "GIT_MOVE_REASON"),
    ("git pull origin", "GIT_PULL_REASON"),
    ("git pull origin 278-x", "GIT_PULL_REASON"),
    ("git pull .", "GIT_PULL_REASON"),
    ("git pull ../remote.git", "GIT_PULL_REASON"),
    ("git pull --all", "GIT_PULL_REASON"),
    ("git pull --rebase origin main", "GIT_PULL_REASON"),
    ("git fetch origin main:refs/remotes/origin/main", "GIT_REFS_REASON"),
    ("git fetch . old:main", "GIT_REFS_REASON"),
    ("git fetch . old:278-x", "GIT_REFS_REASON"),
    ("git fetch --update-head-ok origin main", "GIT_REFS_REASON"),
    ("git fetch -u origin main", "GIT_OPTION_REASON"),            # -u is --upload-pack
    ("git fetch --refmap= origin", "GIT_REFS_REASON"),
    ("git remote set-head origin old", "GIT_REFS_REASON"),
    ("git remote add x ../remote.git", "GIT_REFS_REASON"),
    ("git remote set-url origin ../remote.git", "GIT_REFS_REASON"),
    ("git remote rename origin x", "GIT_REFS_REASON"),
    ("git remote set-branches origin old", "GIT_REFS_REASON"),
    ("git branch -u origin/old", "GIT_REFS_REASON"),
    ("git branch --set-upstream-to=up/guess", "GIT_REFS_REASON"),
    ("git branch --set-upstream-to origin/main 278-x", "GIT_REFS_REASON"),
    ("git config branch.278-x.remote up", "GIT_REFS_REASON"),
    ("git config remote.origin.url ../remote.git", "GIT_REFS_REASON"),
    ("git config --add remote.origin.fetch +refs/heads/old:refs/remotes/origin/278-x",
     "GIT_REFS_REASON"),
])
def test_fix_1_git_moves_and_refs_block(remotes, command, expected):
    blocks(remotes, command, expected)


@pytest.mark.parametrize("command", [
    "git switch samely",
    "git switch same",
    "git switch -m same",
    "git checkout -- a.txt",
    "git checkout same -- a.txt",
    "git cherry-pick same",
    "git fetch",
    "git fetch origin",
    "git fetch origin main",
    "git fetch --all --prune",
    "git remote",
    "git remote -v",
    "git remote show origin",
    "git remote get-url origin",
    "git branch -u origin/278-x",
    "git config --get remote.origin.url",
    "git config -l",
    "git config user.name",
])
def test_fix_1_ordinary_git_stays_open(remotes, command):
    assert decide(remotes, command) is None, command


def test_fix_1_a_pull_from_another_upstream_blocks(remotes):
    git(remotes, "branch", "-q", "-u", "origin/main")
    blocks(remotes, "git pull", "GIT_PULL_REASON")


@pytest.mark.parametrize("command", [
    "git fetch &",
    "git fetch & git merge same",
    "sleep 1 & git switch same",
    "(git fetch &); git status",
    "{ git fetch & }; ls",
    "git status &",
    "git branch -f main old &",
    "git tag -f v1 old &",
])
def test_fix_1_git_on_a_line_with_a_background_job_blocks(remotes, command):
    blocks(remotes, command, "GIT_BACKGROUND_REASON")


@pytest.mark.parametrize("command", [
    "npm run dev &",
    "git status && ls",
    "git log 2>&1 | cat",
    "git log &> /scratch-area/log",
])
def test_fix_1_lines_without_a_background_git_stay_open(remotes, command):
    assert decide(remotes, command) is None, command


def test_fix_1_git_that_does_not_answer_in_time_blocks(history, monkeypatch):
    def stalls(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], guard.GIT_TIMEOUT)

    assert guard.GIT_TIMEOUT <= 5
    real = guard.subprocess.run
    monkeypatch.setattr(guard.subprocess, "run", stalls)
    blocks(history, "git switch same", "GIT_MOVE_REASON")
    blocks(history, "git clean -fd", "CLEAN_REASON")
    monkeypatch.setattr(guard.subprocess, "run", real)
    assert decide(history, "git switch same") is None      # each check starts afresh


# C: the last flag wins.
def test_fix_1_the_last_dry_run_flag_wins(repo):
    (repo / ".gitignore").write_text("*.log\n")
    (repo / ".github").mkdir(exist_ok=True)
    (repo / ".github" / "x.log").write_text("x\n")
    blocks(repo, "git clean -n -fdx --no-dry-run", "CLEAN_REASON")
    blocks(repo, "git clean --dry-run -fdx --no-dry-run", "CLEAN_REASON")
    assert decide(repo, "git clean -fdx --no-dry-run -n") is None
    assert decide(repo, "git clean -fdx -n") is None


@pytest.mark.parametrize("command", [
    "git config --file .github/x -l --no-list",
    "git config --file .github/x --get a.b --no-get",
    "git config -f .github/x a.b c",
])
def test_fix_1_git_config_with_a_read_turned_off_writes(repo, command):
    blocks(repo, command, "control file")


# B and D: copy tools, and the output writers the first round missed.
@pytest.mark.parametrize("command, expected", [
    ("npx copyfiles a.txt factory/scripts -u 0", "control file"),
    ("npx ncp a.txt factory/scripts/guard.py --limit 16", "control file"),
    ("npx cpx a.txt .github -t x", "control file"),
    ("npx cpy a.txt .github --flat", "control file"),
    ("curl -K cfg https://example.org/x", "OUTPUT_SETTING_REASON"),
    ("curl --config cfg https://example.org/x", "OUTPUT_SETTING_REASON"),
    ("curl -sK cfg https://example.org/x", "OUTPUT_SETTING_REASON"),
    ("CURL_HOME=. curl https://example.org/x", "ENV_CODE_REASON"),
    ("curl -w '%output{factory/x}' https://example.org/x", "OUTPUT_SETTING_REASON"),
    ("curl -o '#1' 'https://example.org/{Makefile,b}'", "OUTPUT_SETTING_REASON"),
    ("curl -O 'https://example.org/[1-2].txt'", "OUTPUT_SETTING_REASON"),
    ("wget -e robots=off https://example.org/x", "OUTPUT_SETTING_REASON"),
    ("wget --execute=x https://example.org/x", "OUTPUT_SETTING_REASON"),
    ("wget --config=x https://example.org/x", "OUTPUT_SETTING_REASON"),
    ("WGETRC=x wget https://example.org/x", "ENV_CODE_REASON"),
    ("wget --save-cookies factory/c https://example.org/x", "control file"),
    ("wget --warc-file=factory/w https://example.org/x", "control file"),
    ("gcc a.c -Wl,-o,factory/x", "control file"),
    ("gcc a.c -Wl,--output=factory/x", "control file"),
    ("clang a.c -Wl,-o -Wl,factory/x", "control file"),
    ("cc -Xlinker -o -Xlinker factory/x a.c", "control file"),
    ("gcc -MD -MF factory/x.d -c a.c", "control file"),
    ("gcc -MFfactory/x.d -c a.c", "control file"),
    ("shuf --ou=factory/x in", "control file"),
    ("sort --o factory/x in", "control file"),
    ("openssl rand -writerand factory/x", "control file"),
    ("go build -o=factory/x .", "control file"),
    ("rustc --emit=link=factory/x a.rs", "control file"),
    ("rustc --emit asm=a.s,link=factory/x a.rs", "control file"),
    ("rustc -o factory/x a.rs", "control file"),
    ("ld --o factory/x a.o", "control file"),
    ("objcopy a.o factory/x", "control file"),
    ("objcopy -O binary a.elf .github/x", "control file"),
])
def test_fix_1_copy_tools_and_output_writers_block(repo, command, expected):
    blocks(repo, command, expected)


# E: the places the fail-closed hook reads before the guard runs.
@pytest.mark.parametrize("command", [
    "cp x ~/.local/bin/uv",
    "cp x ~/.cargo/bin/uv",
    "ln -s x /usr/local/bin/uv",
    "touch ~/.config/uv/uv.toml",
    "touch uv.toml",
    "echo 3.12 > .python-version",
    "touch pyproject.toml",
    "touch ../pyproject.toml",
])
def test_fix_1_the_places_the_hook_reads_block(repo, command):
    blocks(repo, command, guard.HOOK_PLACE_REASON)


def test_fix_1_a_folder_on_path_and_the_interpreter_block(repo, tmp_path, monkeypatch):
    shelf = tmp_path / "tools"
    monkeypatch.setenv("PATH", f"{shelf}:{os.environ['PATH']}")
    blocks(repo, f"cp x {shelf}/uv", guard.HOOK_PLACE_REASON)
    python = os.path.realpath(guard.sys.executable)
    assert decide(repo, f"cp x {python}") is not None


@pytest.mark.parametrize("command", ["mkfifo x", "mkfifo -m 600 backend/x", "mknod x p"])
def test_fix_1_a_fifo_in_the_project_blocks(repo, command):
    blocks(repo, command, "FIFO_REASON")


# A program file that ends well, to stand in for uv. Linux has /bin/true, macOS /usr/bin/true.
TRUE_PROGRAM = Path(shutil.which("true", path="/usr/bin:/bin") or "/bin/true")


def run_hook_sh(project: Path, home: Path, bin_folder: Path) -> subprocess.CompletedProcess:
    here = project / "factory" / "ai-tools" / "claude-code"
    here.mkdir(parents=True, exist_ok=True)
    source = Path(cc_generate.__file__).parent / "hook.sh"
    (here / "hook.sh").write_text(source.read_text())
    return subprocess.run(["sh", str(here / "hook.sh"), "pre"], input="{}", capture_output=True,
                          text=True, check=False,
                          env={"HOME": str(home), "PATH": f"{bin_folder}:/usr/bin:/bin"})


def test_fix_1_the_hook_runs_uv_only_when_no_one_else_can_change_it(tmp_path):
    home, tools = tmp_path / "home", tmp_path / "tools"
    home.mkdir()
    tools.mkdir(mode=0o755)
    tools.chmod(0o755)
    assert run_hook_sh(tmp_path / "p", home, tools).returncode == 3     # no uv
    uv = tools / "uv"
    uv.write_bytes(TRUE_PROGRAM.read_bytes())      # a program file (fix round 2)
    uv.chmod(0o755)
    assert run_hook_sh(tmp_path / "p", home, tools).returncode == 0
    uv.chmod(0o775)
    done = run_hook_sh(tmp_path / "p", home, tools)
    assert done.returncode == 3 and "changed by others" in done.stderr
    uv.chmod(0o755)
    tools.chmod(0o757)
    assert run_hook_sh(tmp_path / "p", home, tools).returncode == 3
    tools.chmod(0o755)


# F: the false blocks of the review.
@pytest.mark.parametrize("command", [
    "go build -o . ./...",
    "go build -o ./ ./cmd/...",
    "javac -d . A.java",
    "pip download -d . requests",
    "npm run build -- --outDir .",
    "openssl req -x509 -newkey rsa:2048 -nodes -keyout key.pem -out cert.pem -days 1 -subj /CN=x",
    "openssl req -new -keyout certs/dev.key -out certs/dev.csr",
    "ssh-keygen -t ed25519 -f /scratch-area/id_ed25519 -N ''",
    "npx copyfiles a.txt dist -u 0",
    "npx cpx 'src/**/*.png' dist",
    "curl -o out.json https://example.org/x",
    "curl -w '%{http_code}' -o /dev/null https://example.org/x",
    "wget -O out.html https://example.org/x",
    "gcc -o build/a a.c -Wl,-rpath,/x",
    "gcc -MD -MF build/a.d -c a.c",
    "go build -o=bin/app .",
    "rustc --emit=link a.rs",
    "objcopy a.o build/b.o",
    "touch backend/pyproject.toml",
    "echo 3.12 > backend/.python-version",
    "mkfifo /scratch-area/x",
])
def test_fix_1_false_blocks_are_open(repo, command):
    assert decide(repo, command) is None, command


@pytest.mark.parametrize("command, expected", [
    ("go build -o factory ./...", "control file"),
    ("javac -d .github A.java", "control file"),
    ("openssl req -new -keyout factory/k -out x", "control file"),
    ("cp key.pem backend/key.pem", "secret file"),
    # Downloads that the server names, at the top of the project, stay blocked (accepted).
    ("wget -r -np https://example.org/x/", "OUTPUT_FOLDER_REASON"),
    ("gh run download 123", "OUTPUT_FOLDER_REASON"),
    ("gh release download v1 -p '*.tgz'", "OUTPUT_FOLDER_REASON"),
])
def test_fix_1_the_nearest_dangerous_forms_still_block(repo, command, expected):
    blocks(repo, command, expected)


# Fix round 2 of #278 (the re-review of 49c24cf). 1: no git pull; a push names only the
# current branch, on a remote, with no refspec, force or delete.
@pytest.mark.parametrize("command, expected", [
    ("git pull", "GIT_PULL_REASON"),
    ("git pull --rebase", "GIT_PULL_REASON"),
    ("git pull --ff-only", "GIT_PULL_REASON"),
    ("git pull origin old", "GIT_PULL_REASON"),
    ("git push --force-with-lease origin old:278-x", "force"),
    ("git push origin old:278-x", "GIT_PUSH_REASON"),
    ("git push origin HEAD:main", "GIT_PUSH_REASON"),
    ("git push origin :old", "GIT_PUSH_REASON"),
    ("git push . old:main", "GIT_PUSH_REASON"),
    ("git push .", "GIT_PUSH_REASON"),
    ("git push ../remote.git", "GIT_PUSH_REASON"),
    ("git push ../remote.git 278-x", "GIT_PUSH_REASON"),
    ("git push /tmp/x 278-x", "GIT_PUSH_REASON"),
    ("git push file:///tmp/x 278-x", "GIT_PUSH_REASON"),
    ("git push origin main", "GIT_PUSH_REASON"),
    ("git push origin old", "GIT_PUSH_REASON"),
    ("git push origin 278-x old", "GIT_PUSH_REASON"),
    ("git push -d origin old", "GIT_PUSH_REASON"),
    ("git push --delete origin old", "GIT_PUSH_REASON"),
    ("git push --all", "GIT_PUSH_REASON"),
    ("git push --tags", "GIT_PUSH_REASON"),
    ("git push --prune origin", "GIT_PUSH_REASON"),
    ("git push --force-with-lease", "force"),
    ("git push --force-if-includes origin 278-x", "force"),
    ("git push --mirror", "not allowed"),
    ("git push --repo=../remote.git", "GIT_PUSH_REASON"),
    ("git push up 278-x", "GIT_PUSH_REASON"),
])
def test_fix_2_pull_and_pushes_but_the_current_branch_block(remotes, command, expected):
    blocks(remotes, command, expected)


@pytest.mark.parametrize("command", [
    "git push",
    "git push -u origin 278-x",
    "git push --set-upstream origin 278-x",
    "git push origin 278-x",
    "git push origin HEAD",
    "git push -q origin 278-x",
    "git push --dry-run origin 278-x",
    "git fetch",
    "git fetch origin main",
    "git merge origin/278-x",
])
def test_fix_2_ordinary_pushes_and_fetches_stay_open(remotes, command):
    assert decide(remotes, command) is None, command


# 2: git settings that change how a push, a merge or a checkout writes files.
@pytest.mark.parametrize("command", [
    "git config receive.denyCurrentBranch ignore",
    "git config receive.denyCurrentBranch updateInstead",
    "git config --global receive.denyCurrentBranch ignore",
    "git config core.autocrlf true",
    "git config core.eol crlf",
    "git config core.safecrlf false",
    "git config core.attributesFile /scratch-area/attributes",
    "git config merge.ff false",
    "git config push.default matching",
])
def test_fix_2_git_settings_that_change_writes_block(repo, command):
    blocks(repo, command, "GIT_SETTING_REASON")


@pytest.mark.parametrize("command", [
    "git config filter.x.clean cat",
    "git config diff.x.textconv cat",
    "git config merge.x.driver true",
    "git config -e",
    "git config --edit",
    "git config --global --edit",
    "git config remote.pushDefault up",
    "git -c receive.denyCurrentBranch=ignore push .",
])
def test_fix_2_git_settings_that_run_or_edit_block(repo, command):
    assert decide(repo, command) is not None, command


@pytest.mark.parametrize("command", [
    "git config --get receive.denyCurrentBranch",
    "git config core.autocrlf",
    "git config user.email dev@example.org",
    "git config -l",
    "git config --list --show-origin",
])
def test_fix_2_reading_git_settings_stays_open(repo, command):
    assert decide(repo, command) is None, command


# 3: installers that put a program on the hook's PATH, and uv on the factory's own project.
@pytest.mark.parametrize("command", [
    "uv tool install ruff",
    "uv tool upgrade ruff",
    "uv tool install --force ./uv",
    "uv self update",
    "uv python install 3.12",
    "uv python pin 3.12",
    "pipx install x",
    "pipx install black",                     # an older open row, blocked as round 2 asks
    "pipx inject x y",
    "pipx upgrade x",
    "pipx reinstall-all",
    "pip install --user x",
    "pip3 install --user x",
    "python3 -m pip install --user x",
    "pip install --prefix ~/.local x",
    "pip install --root / x",
    "uv pip install --prefix ~/.local x",
    "uv pip install --system x",
    "cargo install ripgrep",
    "npm install -g x",
    "npm i --global x",
    "pnpm add -g x",
    "yarn global add x",
    "go install example.org/x@latest",
])
def test_fix_2_installers_onto_the_hook_path_block(repo, command):
    assert decide(repo, command) is not None, command


@pytest.mark.parametrize("command", [
    "uv add --project factory x",
    "uv remove --directory factory x",
    "uv lock --project factory",
    "uv lock --upgrade --project factory",
    "uv sync --project=factory",
    "uv --project factory sync",
    "cd factory && uv sync",
    "uv pip install -p factory/.venv x",
    "uv pip install --python factory/.venv/bin/python x",
    "uv run --frozen --project factory -p 3.11 pytest",
    "uv run --frozen --project factory --upgrade pytest",
    "UV_PROJECT_ENVIRONMENT=factory/.venv uv sync",
    "VIRTUAL_ENV=factory/.venv uv pip install x",
])
def test_fix_2_uv_on_the_factory_project_blocks(repo, command):
    assert decide(repo, command) is not None, command


def test_fix_2_uv_with_the_guard_interpreter_blocks(repo):
    python = os.path.realpath(guard.sys.executable)
    assert decide(repo, f"uv pip install -p {python} x") is not None
    assert decide(repo, f"uv run -p {python} pytest") is None     # reads it only


@pytest.mark.parametrize("command", [
    "uv run pytest",
    "uv sync",
    "uv lock",
    "uv run --frozen --project factory pytest",
    "uv run --locked --project factory pytest -q",
    "uv run --project factory pytest",
    "uv tool run ruff check",
    "uvx ruff check",
    "uv tool list",
    "uv python list",
    "uv pip install x",
    "uv pip install -p backend/.venv x",
    "uv add --project backend requests",
    "uv add x",
    "cd backend && uv sync",
    "cd backend && uv add requests",
    "pip install -r requirements.txt",
    "pip install --target build/x y",
    "pipx run x",
    "pipx list",
    "npm install",
    "npm install -D vite",
    "cargo build",
    "go build ./...",
])
def test_fix_2_ordinary_installs_stay_open(repo, command):
    (repo / "backend").mkdir(exist_ok=True)
    assert decide(repo, command) is None, command


def test_fix_2_the_hook_runs_only_a_program_file_outside_the_project(tmp_path):
    home, tools = tmp_path / "home", tmp_path / "tools"
    home.mkdir()
    tools.mkdir(mode=0o755)
    uv = tools / "uv"
    uv.write_bytes(TRUE_PROGRAM.read_bytes())
    uv.chmod(0o755)
    assert run_hook_sh(tmp_path / "p", home, tools).returncode == 0
    uv.write_text("#!/bin/sh\nexit 0\n")                  # a script, not a program file
    done = run_hook_sh(tmp_path / "p", home, tools)
    assert done.returncode == 3 and "program file" in done.stderr
    inside = tmp_path / "p" / "bin"
    inside.mkdir(mode=0o755)
    (inside / "uv").write_bytes(TRUE_PROGRAM.read_bytes())
    (inside / "uv").chmod(0o755)
    done = run_hook_sh(tmp_path / "p", home, inside)
    assert done.returncode == 3 and "inside the project" in done.stderr


# 4: one time limit for the whole check.
def test_fix_2_a_check_over_its_time_blocks(history, monkeypatch):
    monkeypatch.setattr(guard, "DECIDE_BUDGET", 0)
    blocks(history, "ls", "TIME_REASON")
    blocks(history, "git switch same", "TIME_REASON")
    monkeypatch.setattr(guard, "DECIDE_BUDGET", 20)
    assert decide(history, "ls") is None
    assert guard.DECIDE_BUDGET <= 20


# 5: Claude Code's own settings and hooks, as ~/.gitconfig.
@pytest.mark.parametrize("command", [
    "echo x > ~/.claude/settings.json",
    "cp x ~/.claude/settings.local.json",
    "touch ~/.claude/hooks/pre.sh",
    "touch ~/.claude/plugins/x/hooks.json",
    "echo x > ~/.claude.json",
    "echo x > .claude/settings.local.json",
    "cp x .mcp.json",
])
def test_fix_2_claude_code_settings_block(repo, command):
    assert decide(repo, command) is not None, command


def test_fix_2_claude_code_settings_block_for_the_write_tool(repo):
    home = os.path.expanduser("~")
    for path in (f"{home}/.claude/settings.json", f"{home}/.claude/hooks/x.sh"):
        found = guard.decide({"tool": "write", "command": "", "path": path}, repo, "278-x", False)
        assert found is not None, path
    note = f"{home}/.claude/projects/x/memory/note.md"
    assert guard.decide({"tool": "write", "command": "", "path": note}, repo, "278-x",
                        False) is None



# Fix round 3 of #278 (the re-review of 223ae8b). 1: a move, copy, delete or unpack of a place
# the hook reads, or of any folder above one: $HOME, ~/.local, ~/.cargo, ~/.config, ~/.claude,
# the PATH folders, the project and the folders above it.
@pytest.mark.parametrize("command", [
    "mv ~/.local ~/.l2",
    "mv ~/x ~/.local",
    "cp -r ~/x ~/.local",
    "rm -rf ~/.local",
    "rm -rf ~/.config",
    "rmdir ~/.cargo",
    "mv ~/.claude ~/c2",
    "ln -sfn ~/x ~/.cargo",
    "rsync -a --delete ~/x/ ~/.local/",
    "mv ~ /scratch-area/h",
    "mv . ../x",
    "cp -r x ..",
    "mv /usr/local /scratch-area/l",
])
def test_fix_3_moving_a_hook_place_or_a_folder_above_one_blocks(repo, command):
    blocks(repo, command, "HOOK_MOVE_REASON")


@pytest.mark.parametrize("command", ["tar -xf a.tar -C ~", "unzip a.zip -d ~/.local"])
def test_fix_3_unpacking_into_a_hook_place_blocks(repo, command):
    assert decide(repo, command) is not None          # the archive rules give their reason


def test_fix_3_the_write_tool_cannot_make_a_hook_folder_a_file(repo):
    for path in ("~/.local", "~/.cargo", os.path.expanduser("~/.config")):
        found = guard.decide({"tool": "write", "command": "", "path": path}, repo, "278-x", False)
        assert found is not None, path


@pytest.mark.parametrize("command", [
    "mv a.txt b.txt",
    "mv backend/a .",
    "rm -rf build",
    "rm -rf /scratch-area/x",
    "cp a.txt /scratch-area/",
    "mv ~/notes.txt ~/notes2.txt",
    "cp ~/.local/share/fonts/a.ttf /scratch-area/",
    "tar -xf a.tar -C build",
    "unzip -l a.zip",
])
def test_fix_3_ordinary_moves_stay_open(repo, command):
    assert decide(repo, command) is None, command


# 2: a uv workspace at the top would take the factory in, with its own .venv.
@pytest.mark.parametrize("command", [
    "uv init",
    "uv init --bare",
    "uv init backend",
    "uv add --workspace ./factory",
    "uv add --workspace x",
    "uv remove --workspace x",
    "touch .venv/lib/python3.12/site-packages/x.pth",
    "uv venv .venv",                          # an older open row: the top .venv (fix round 3)
    "echo 'import os' > .venv/lib/python3.12/site-packages/x.pth",
    "echo x > factory/.venv/lib/x.pth",
])
def test_fix_3_a_top_workspace_and_the_venvs_block(repo, command):
    assert decide(repo, command) is not None, command


def test_fix_3_the_write_tool_cannot_write_into_the_venvs(repo):
    for path in (".venv/lib/x.pth", "factory/.venv/lib/x.pth"):
        found = guard.decide({"tool": "write", "command": "", "path": path}, repo, "278-x", False)
        assert found is not None, path


def test_fix_3_uv_in_the_users_own_project_stays_open(repo):
    (repo / "backend").mkdir()
    for command in ("uv add requests", "uv sync", "uv lock", "touch backend/.venv/x"):
        assert decide(repo, command) is None, command
    data = {"tool": "command", "command": "uv init --bare", "path": ""}
    assert guard.decide(data, repo, "278-x", False, cwd=repo / "backend") is None


def test_fix_3_the_hook_refuses_a_uv_workspace_at_the_top_or_above(tmp_path):
    home, tools = tmp_path / "home", tmp_path / "tools"
    home.mkdir()
    tools.mkdir(mode=0o755)
    real = tools / "uv-real"
    real.write_bytes(TRUE_PROGRAM.read_bytes())
    real.chmod(0o755)
    (tools / "uv").symlink_to(real)
    assert run_hook_sh(tmp_path / "p", home, tools).returncode == 0
    (tmp_path / "p" / "pyproject.toml").write_text('[tool.uv.workspace]\nmembers = ["factory"]\n')
    done = run_hook_sh(tmp_path / "p", home, tools)
    assert done.returncode == 3 and "workspace" in done.stderr
    (tmp_path / "p" / "pyproject.toml").unlink()
    (tmp_path / "pyproject.toml").write_text('[tool.uv.workspace]\nmembers = ["p/factory"]\n')
    assert run_hook_sh(tmp_path / "p", home, tools).returncode == 3


def test_fix_3_the_hook_runs_the_real_uv_with_no_config_and_its_own_venv():
    text = (Path(cc_generate.__file__).parent / "hook.sh").read_text()
    assert 'exec "$real" --no-config run' in text
    assert "unset UV_PROJECT_ENVIRONMENT" in text


# 3: a command line over 16 KB blocks, so reading it stays well under the time limit.
def test_fix_3_a_long_command_line_blocks(repo):
    blocks(repo, "echo " + "a " * 42000, "LENGTH_REASON")
    assert decide(repo, "echo " + "a" * 16000) is None


# 4: the environment names that move pip, uv or pipx installs, and their settings files.
@pytest.mark.parametrize("command", [
    "PIP_USER=1 pip install x",
    "PIP_PREFIX=/scratch-area/p pip install x",
    "PIP_TARGET=build pip install x",
    "PIP_CONFIG_FILE=/scratch-area/pip.conf pip install x",
    "UV_TOOL_BIN_DIR=/scratch-area/b uv tool run x",
    "UV_INSTALL_DIR=/scratch-area/b sh install-uv.sh",
    "PIPX_BIN_DIR=/scratch-area/b pipx run x",
    "PIPX_HOME=/scratch-area/h pipx list",
    "export PIP_USER=1",
    "echo x > ~/.config/pip/pip.conf",
    "echo x > ~/.pip/pip.conf",
])
def test_fix_3_install_settings_block(repo, command):
    assert decide(repo, command) is not None, command


@pytest.mark.parametrize("command", [
    "PIP_INDEX_URL=https://example.org/simple pip install x",
    "UV_CACHE_DIR=/scratch-area/c uv sync",
    "pip config list",
])
def test_fix_3_other_install_settings_stay_open(repo, command):
    assert decide(repo, command) is None, command


# 6: false blocks of round 2 that are open now; tag pushes and other branches stay blocked.
@pytest.mark.parametrize("command", [
    "git config merge.conflictstyle diff3",
    "git config --global merge.conflictStyle zdiff3",
    "git config push.autoSetupRemote true",
])
def test_fix_3_harmless_git_settings_are_open(repo, command):
    assert decide(repo, command) is None, command


@pytest.mark.parametrize("command, expected", [
    ("git config merge.ff false", "GIT_SETTING_REASON"),
    ("git config push.default current", "GIT_SETTING_REASON"),
    ("git push origin v1", "GIT_PUSH_REASON"),
    ("git push origin --tags", "GIT_PUSH_REASON"),
    ("git push origin other", "GIT_PUSH_REASON"),
])
def test_fix_3_the_nearest_settings_and_pushes_still_block(repo, command, expected):
    blocks(repo, command, expected)


# --- issue #386: the hook follows links without `readlink -f` (not on every macOS) ---------------

def test_the_hook_follows_a_chain_of_links_to_the_program_file(tmp_path):
    home, tools, store = tmp_path / "home", tmp_path / "tools", tmp_path / "store"
    for folder in (home, tools, store):
        folder.mkdir(mode=0o755)
        folder.chmod(0o755)
    (store / "uv-real").write_bytes(TRUE_PROGRAM.read_bytes())
    (store / "uv-real").chmod(0o755)
    (tools / "uv-next").symlink_to(store / "uv-real")           # a full path
    (tools / "uv").symlink_to("uv-next")                        # a name beside the link
    assert run_hook_sh(tmp_path / "p", home, tools).returncode == 0


def test_the_hook_stops_when_a_link_leads_into_a_missing_folder(tmp_path):
    # The shell finds no uv behind a dead link, so the link's answer is faked: a `readlink`
    # first on the path says the link leads into a folder that is not there (as when the
    # folder goes between the two reads). The hook must stop there, not go on with `/uv`.
    home, tools = tmp_path / "home", tmp_path / "tools"
    for folder in (home, tools):
        folder.mkdir(mode=0o755)
        folder.chmod(0o755)
    (tools / "uv-real").write_bytes(TRUE_PROGRAM.read_bytes())
    (tools / "uv-real").chmod(0o755)
    (tools / "uv").symlink_to("uv-real")
    (tools / "readlink").write_text(f"#!/bin/sh\necho {tmp_path}/gone/uv-real\n")
    (tools / "readlink").chmod(0o755)
    done = run_hook_sh(tmp_path / "p", home, tools)
    assert done.returncode == 3 and "cannot read where" in done.stderr
    assert "not a program file" not in done.stderr


def test_the_hook_refuses_a_chain_of_links_that_ends_inside_the_project(tmp_path):
    home, tools = tmp_path / "home", tmp_path / "tools"
    inside = tmp_path / "p" / "bin"
    for folder in (home, tools, inside):
        folder.mkdir(mode=0o755, parents=True)
        folder.chmod(0o755)
    (inside / "uv-real").write_bytes(TRUE_PROGRAM.read_bytes())
    (inside / "uv-real").chmod(0o755)
    (tools / "uv-next").symlink_to("../p/bin/uv-real")          # up and into the project
    (tools / "uv").symlink_to("uv-next")
    done = run_hook_sh(tmp_path / "p", home, tools)
    assert done.returncode == 3 and "inside the project" in done.stderr


# #436: in a make next build worktree, make next pushes and opens the pull request after the
# person says yes; the AI does not push.
@pytest.fixture
def build(repo, monkeypatch):
    """`repo` on 436-x with a GitHub origin and the task file make next writes."""
    for name in ("GH_REPO", "GH_HOST"):
        monkeypatch.delenv(name, raising=False)
    git(repo, "checkout", "-q", "-b", "436-x")
    git(repo, "remote", "add", "origin", "git@github.com:o/r.git")
    (repo / ".factory" / "next").mkdir(parents=True)
    (repo / ".factory" / "next" / "issue-12.md").write_text("# The task: issue #12\n")
    return repo


BUILD_PUSHES = [
    "git push", "git push origin", "git push -u origin 436-x", "git push origin HEAD",
    "git push --dry-run origin 436-x", "GIT push", "/usr/bin/git push", "git -c x.y=z push",
    "git --no-pager push", "git status && git push", "sh -c 'git push -u origin 436-x'",
    "env git push", "timeout 60 git push", "git send-pack origin", "git -c alias.p=push p",
    "gh pr create -t t -b b", "gh pr new -t t -b b", "gh pr create -R o/r -t t -b b",
    "gh -R o/r pr create -t t -b b", "sh -c 'gh pr create -t t -b b'",
    "gh api repos/o/r/pulls -f title=t -f head=436-x -f base=main",
    "gh api -X POST repos/{owner}/{repo}/pulls --input body.json",
    # Review 2: a sub command the shell makes, and the other ways git pushes.
    "x=push; git $x", "x=push; git $x origin HEAD", "git $(echo push)", 'git "$X"',
    "git `echo push`", "git subtree push --prefix x origin main",
    "git subtree push --prefix=. origin x", "git p4 submit",
    "git subtree -P a push origin main", "git subtree --prefix a push origin main",
    "git subtree -P a -m x push origin main",
    "gh api graphql -f query='mutation{createPullRequest(input:{}){clientMutationId}}'",
]


@pytest.mark.parametrize("command", BUILD_PUSHES)
def test_436_a_build_worktree_takes_no_push_and_no_pull_request(build, command):
    reason = decide(build, command, "436-x")
    assert reason is not None, command


@pytest.mark.parametrize("command", ["git push -u origin 436-x", "gh pr create -t t -b b",
                                     "git push"])
def test_436_the_message_says_make_next_pushes(build, command):
    assert decide(build, command, "436-x") == guard.BUILD_PUSH_REASON


def test_436_a_git_alias_for_push_is_a_push(build):
    git(build, "config", "alias.up", "push -u origin HEAD")
    assert decide(build, "git up", "436-x") == guard.BUILD_PUSH_REASON


@pytest.mark.parametrize("command", [
    "git status", "git commit -q -m x", "git log --oneline -3", "git fetch",
    "gh pr list", "gh pr view 3", "gh issue comment 12 -b done", "gh api repos/o/r/pulls",
    "git diff", "git subtree split --prefix x", "cat .factory/next/issue-12.md",
    "echo x > .factory/next/spec-12.md",
    # Review 2, item 5: a GraphQL read is not a pull request.
    "gh api graphql -f query='{repository(owner:\"o\",name:\"r\"){id}}'",
])
def test_436_other_work_in_a_build_passes(build, command):
    assert decide(build, command, "436-x") is None, command


def test_436_outside_a_build_nothing_changes(build):
    (build / ".factory" / "next" / "issue-12.md").unlink()
    (build / ".factory" / "next" / "spec-12.md").write_text("x\n")       # not a task file
    assert decide(build, "git push -u origin 436-x", "436-x") is None
    assert decide(build, "gh pr create -t t -b b", "436-x") is None


# Review 2, item 1: the task file marks the build, so the AI may not remove or change it.
@pytest.mark.parametrize("command", [
    "rm .factory/next/issue-12.md", "rm -f .factory/next/issue-12.md",
    "git rm -q .factory/next/issue-12.md", "mv .factory/next/issue-12.md /tmp/",
    "rm -rf .factory/next", "mv .factory/next .factory/n2", "rm .factory/next/*",
    ": > .factory/next/issue-12.md", "echo x > .factory/next/issue-12.md",
    "truncate -s0 .factory/next/issue-12.md", "rm .factory/next/issue-12.md && git push",
])
def test_436_the_task_file_is_kept(build, command):
    assert decide(build, command, "436-x") is not None, command
    assert (build / ".factory" / "next" / "issue-12.md").exists()


def test_436_the_task_file_is_kept_from_the_edit_tool(build):
    assert guard.check_write(build, build, ".factory/next/issue-12.md", False) is not None
