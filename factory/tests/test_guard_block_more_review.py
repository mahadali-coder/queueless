"""The review of #236 (items 7 to 12): holes the first round left or opened, their nearest
variants, the false blocks it removed, and the ones it keeps on purpose."""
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


def blocks(repo, command, expected):
    """`expected` is the name of a reason in guard, or a part of a path reason."""
    found = decide(repo, command)
    if hasattr(guard, expected):
        assert found == getattr(guard, expected)
    else:
        assert found is not None and expected in found


@pytest.mark.parametrize("command, expected", [
    # A: a pattern or a longer name that starts with .factory/log names it.
    ("npx prettier --write '.factory/log*'", "TOOL_WRITE_REASON"),
    ("npx prettier --write .factory/logs", "TOOL_WRITE_REASON"),
    ("npx eslint --fix .factory/logbook/x.js", "TOOL_WRITE_REASON"),
    ("pnpm exec prettier --write .factory/log2", "TOOL_WRITE_REASON"),
    # B: a wrapper name with an arch ending, after a tool too.
    ("uv run tclsh8.6-x86_64-linux-gnu x.tcl", "RUNNER_REASON"),
    ("npx tclsh8.6-x86_64-linux-gnu x.tcl", "RUNNER_REASON"),
    ("uvx wish8.6-x86_64-linux-gnu x.tcl", "RUNNER_REASON"),
    ("pnpm exec tclsh8.6-aarch64-linux-gnu x", "RUNNER_REASON"),
    ("pnpm dlx wish8.6-x86_64-linux-gnu x", "RUNNER_REASON"),
    ("yarn dlx tclsh8.6-x86_64-linux-gnu x", "RUNNER_REASON"),
    ("npm exec tclsh8.6-x86_64-linux-gnu x", "RUNNER_REASON"),
    ("tclsh8.6-x86_64-linux-gnu x.tcl", "RUNNER_REASON"),
    ("gdb-multiarch -batch x", "RUNNER_REASON"),
    ("toybox-x86_64 sh", "RUNNER_REASON"),
    ("npx gdb-multiarch x", "RUNNER_REASON"),
    # 1: a sed comment ends at the new line, so the next line is read.
    ("sed '#x\nw .github/sedpwn' backend/a.py", "SED_REASON"),
    ("sed -n '#x\n1e touch .github/x' f", "SED_REASON"),
    ("sed 'p # x\ne touch .github/x' f", "SED_REASON"),
    ("sed '1{#c\ns/a/touch PWN/e}' f", "SED_REASON"),
    ("sed -e '#x' -e 'w .github/x' f", "SED_REASON"),
    ("sed '#n\nW .github/x' f", "SED_REASON"),
    ("sed '/a/ { # x\nw .github/x\n}' f", "SED_REASON"),
    ("gsed '#x\ne id' f", "SED_REASON"),
    # 2: a shell text after pnpm -c, nix-shell --run or --command, mise -c: any text.
    ("pnpm -c exec touch '.git\"\"hub/x'", "TOOL_SHELL_REASON"),
    ("pnpm -c exec touch '.gith\\ub/x'", "TOOL_SHELL_REASON"),
    ("pnpm --shell-mode exec touch x", "TOOL_SHELL_REASON"),
    ("nix-shell --run '{touch,.github/x}'", "TOOL_TEXT_REASON"),
    ("nix-shell --run touch", "TOOL_TEXT_REASON"),
    ("nix-shell -p jq --command 'touch x'", "TOOL_TEXT_REASON"),
    ("nix-shell --run=x", "TOOL_TEXT_REASON"),
    ("mise exec -c x", "TOOL_TEXT_REASON"),
    ("mise x -yc x", "TOOL_TEXT_REASON"),
    ("mise exec --command x", "TOOL_TEXT_REASON"),
    ("mise exec --comm=x", "TOOL_TEXT_REASON"),
    # 3: split --filter runs a command.
    ("split --filter='touch .github/x' f", "COMMAND_OPTION_REASON"),
    ("split --filter 'cat > x' f", "COMMAND_OPTION_REASON"),
    ("split --fil=x f", "COMMAND_OPTION_REASON"),
    ("npx split --filter=x f", "COMMAND_OPTION_REASON"),
    # 4: sort --compress-program runs one.
    ("sort --compress-program=sh -S 1 f", "COMMAND_OPTION_REASON"),
    ("sort --compress=sh f", "COMMAND_OPTION_REASON"),
    ("sort --co sh f", "COMMAND_OPTION_REASON"),
    ("sort -u --compress-prog=x f", "COMMAND_OPTION_REASON"),
    # 5: cmake -E with a command that writes or runs, and -P.
    ("cmake -E rm -rf .", "COMMAND_OPTION_REASON"),
    ("cmake -E remove_directory .", "COMMAND_OPTION_REASON"),
    ("cmake -E remove -f x", "COMMAND_OPTION_REASON"),
    ("cmake -E copy x Makefile", "COMMAND_OPTION_REASON"),
    ("cmake -E touch x", "COMMAND_OPTION_REASON"),
    ("cmake -E env X=1 make", "COMMAND_OPTION_REASON"),
    ("cmake -E chdir x make", "COMMAND_OPTION_REASON"),
    ("cmake -E tar xf a.tar", "COMMAND_OPTION_REASON"),
    ("cmake -P x.cmake", "COMMAND_OPTION_REASON"),
    ("cmake -DX=1 -P x.cmake", "COMMAND_OPTION_REASON"),
    ("uv run cmake -E rm -rf .", "COMMAND_OPTION_REASON"),
    ("cmake -S . -B .github", "control file"),
    # 6: the top of the project or a folder that holds control files, as a target or a
    # recursive word.
    ("zstd -r --rm .", "COMPRESS_REASON"),
    ("gzip -r .", "COMPRESS_REASON"),
    ("gunzip -r .", "COMPRESS_REASON"),
    ("rsync -a backend/evil/ .", "top of the project"),
    ("rsync -a --delete backend/ ./", "top of the project"),
    ("rsync -a backend/ docs", "control"),
    ("rsync -a backend/x .factory", "control"),
    ("npx cpy 'backend/*' .", "TOOL_WORD_REASON"),
    ("npx cpy backend/a .", "top of the project"),
    ("npx copyfiles a .", "top of the project"),
    # 7: coverage reads the start of a long option (optparse), and other names.
    ("coverage run --mod code", "PYTHON_MODULE_REASON"),
    ("coverage run --module code", "PYTHON_MODULE_REASON"),
    ("coverage run --mo code", "PYTHON_MODULE_REASON"),
    ("coverage run -pm code", "PYTHON_MODULE_REASON"),
    ("coverage run --data-fil=factory/x x.py", "control file"),
    ("coverage run --data-file factory/x x.py", "control file"),
    ("coverage html --dir=factory/x", "control file"),
    ("coverage html --di factory/x", "control file"),
    ("coverage html -dfactory/x", "control file"),
    ("coverage xml --output factory/x", "control file"),
    ("coverage json --out=factory/x", "control file"),
    ("coverage xml -qo factory/x", "control file"),
    ("coverage3 run -m code", "PYTHON_MODULE_REASON"),
    ("coverage-3.12 run -m code", "PYTHON_MODULE_REASON"),
    ("coverage3 html -d factory/x", "control file"),
    ("uv run coverage run --mod code", "PYTHON_MODULE_REASON"),
    # 8: zip runs a command for its test, and deletes what it packs with -m.
    ("zip -T -TT 'touch x' out.zip a", "COMMAND_OPTION_REASON"),
    ("zip -TT=x out.zip a", "COMMAND_OPTION_REASON"),
    ("zip --unzip-command 'touch x' -T out.zip a", "COMMAND_OPTION_REASON"),
    ("zip --unzip-command=x -T out.zip a", "COMMAND_OPTION_REASON"),
    ("zip -rm out.zip .", "this deletes the whole repository."),
    ("zip -m out.zip Makefile", "control file"),
    ("zip --move out.zip .github", "control file"),
    ("prename 'x' f", "RENAME_REASON"),
    # 9: a version on a runner name after a tool.
    ("npx zx@8 -e 'x'", "NO_OPTION_RUNNER_REASON"),
    ("pnpm dlx zx@8 -e 'x'", "NO_OPTION_RUNNER_REASON"),
    ("npx -y zx@latest --eval 'x'", "NO_OPTION_RUNNER_REASON"),
    ("npx irb@1 -e 'x'", "NO_OPTION_RUNNER_REASON"),
    ("npx tsx@4 -e 'x'", "NO_OPTION_RUNNER_REASON"),
    ("bunx tsx@4.1.0 -e 'x'", "NO_OPTION_RUNNER_REASON"),
    # 10: a tool in front, and yarn exec's shell text.
    ("corepack pnpm exec -c 'rm -rf .github'", "TOOL_SHELL_REASON"),
    ("corepack npx -c 'rm -rf .github'", "TOOL_SHELL_REASON"),
    ("corepack yarn exec 'rm -rf .github'", "TOOL_TEXT_REASON"),
    ("npx -y pnpm -c exec x", "TOOL_SHELL_REASON"),
    ("uvx --from x mise exec -c x", "TOOL_TEXT_REASON"),
    ("yarn exec 'rm -rf .github'", "TOOL_TEXT_REASON"),
    ("yarn exec touch '.git\"\"hub/x'", "TOOL_TEXT_REASON"),
    ("yarn exec 'touch;x'", "TOOL_TEXT_REASON"),
    ("yarn --silent exec 'x y'", "TOOL_TEXT_REASON"),
    ("npx cpy --cwd=backend a.py ../.github", "folder change"),
    ("npx cpy --cwd backend a.py x", "folder change"),
    # 11: more runners, editors and writers.
    ("bundle exec irb", "NO_OPTION_RUNNER_REASON"),
    ("bundle exec pry", "NO_OPTION_RUNNER_REASON"),
    ("bundle exec ruby -e 'x'", "INLINE_CODE_REASON"),
    ("gem exec irb", "NO_OPTION_RUNNER_REASON"),
    ("rbenv exec ruby -e 'x'", "INLINE_CODE_REASON"),
    ("rlwrap irb", "RUNNER_REASON"),
    ("nbb -e 'x'", "NO_OPTION_RUNNER_REASON"),
    ("quickjs x.js", "NO_OPTION_RUNNER_REASON"),
    ("js -e 'x'", "NO_OPTION_RUNNER_REASON"),
    ("d8 -e 'x'", "NO_OPTION_RUNNER_REASON"),
    ("jjs -e 'x'", "NO_OPTION_RUNNER_REASON"),
    ("coffee -e 'x'", "NO_OPTION_RUNNER_REASON"),
    ("npx coffee -e 'x'", "NO_OPTION_RUNNER_REASON"),
    ("lsc -e 'x'", "NO_OPTION_RUNNER_REASON"),
    ("texlua -e 'x'", "NO_OPTION_RUNNER_REASON"),
    ("psysh", "NO_OPTION_RUNNER_REASON"),
    ("php artisan tinker", "NO_OPTION_RUNNER_REASON"),
    ("php ./artisan tinker --execute=x", "NO_OPTION_RUNNER_REASON"),
    ("utop", "NO_OPTION_RUNNER_REASON"),
    ("lein repl", "NO_OPTION_RUNNER_REASON"),
    ("dotnet fsi", "NO_OPTION_RUNNER_REASON"),
    ("gst x.st", "NO_OPTION_RUNNER_REASON"),
    ("ptpython", "NO_OPTION_RUNNER_REASON"),
    ("bpython", "NO_OPTION_RUNNER_REASON"),
    ("uv run ptpython", "NO_OPTION_RUNNER_REASON"),
    ("irb.ruby3.2", "NO_OPTION_RUNNER_REASON"),
    ("/usr/bin/irb.ruby3.2 -e x", "NO_OPTION_RUNNER_REASON"),
    ("gsed -i 's/a/b/' Makefile", "control file"),
    ("ssed 'e id' f", "SED_REASON"),
    ("helix x", "RUNNER_REASON"), ("jstar x", "RUNNER_REASON"), ("jmacs x", "RUNNER_REASON"),
    ("jpico x", "RUNNER_REASON"), ("xemacs x", "RUNNER_REASON"), ("vile x", "RUNNER_REASON"),
    ("elvis x", "RUNNER_REASON"), ("ne x", "RUNNER_REASON"), ("dte x", "RUNNER_REASON"),
    ("sensible-editor x", "RUNNER_REASON"), ("editor x", "RUNNER_REASON"),
    ("vipe", "RUNNER_REASON"), ("gview x", "RUNNER_REASON"), ("eview x", "RUNNER_REASON"),
    ("nano-tiny x", "RUNNER_REASON"), ("npx helix x", "RUNNER_REASON"),
    ("npx rmrf .github", "control file"),
    ("npx rimraf-cli .github", "control file"),
    ("npx cp-cli a .github/x", "control file"),
    ("npx copy-cli a Makefile", "control file"),
    ("npx fs-cp a .github/x", "control file"),
    ("npx sync-directory a .github", "control file"),
    ("npx degit user/repo .github", "control file"),
    ("npx tiged user/repo factory", "control file"),
    ("npx giget gh:user/repo .github", "control file"),
    ("npx replace-in-file x y Makefile", "control file"),
    ("npx json -I -f package.json -e 'x'", "COMMAND_OPTION_REASON"),
    ("json -e 'x' -f a.json", "COMMAND_OPTION_REASON"),
    ("json --in-place -f a.json", "COMMAND_OPTION_REASON"),
    ("gio trash .github", "control file"),
    ("gio remove Makefile", "control file"),
    ("gio copy a .github/x", "control file"),
    ("gio move Makefile x", "control file"),
    ("gio save .github/x", "control file"),
    ("kioclient5 rm .github", "control file"),
    ("kioclient rm Makefile", "control file"),
    ("node node_modules/rimraf/dist/esm/bin.mjs .github", "control file"),
    ("node ./node_modules/del-cli/cli.js Makefile", "control file"),
    ("npx rimraf@5.0.0/x .github", "control file"),
    ("npx @scope/rimraf@5 .github", "control file"),
])
def test_review_236_blocks(repo, command, expected):
    blocks(repo, command, expected)


@pytest.mark.parametrize("command", [
    # 12: an option of the program a tool runs is not the tool's own.
    "npx vitest --run -t 'adds two numbers'",
    "pnpm exec vitest --run -t 'adds two'",
    "npx vitest --run 'src/a b.test.ts'",
    "npx jest --runInBand -t 'adds two'",
    "npx jest -c jest.config.js -t 'adds two'",
    "npx vitest run -c vite.config.ts -t 'x y'",
    "npx playwright test --shard=1/2 -g 'login page'",
    "npm run test -- --runInBand -t 'a b'",
    "yarn test --runInBand -t 'a b'",
    "nix develop --command pytest -k 'a and b'",
    "npx prettier -c 'src/a b.ts'",
    "mise exec -- npx vitest --run -t 'a b'",
    "yarn exec vitest run",
    "corepack pnpm install",
    # 13: version and help, an export with no value.
    "java -version",
    "java --version",
    "java -XshowSettings:properties -version",
    "sed --version",
    "sed --help",
    "nano --version",
    "tclsh --version",
    "export PS1",
    "export PS1 PS2",
    # 13: sed: a `]` first in a group, w to the output.
    "sed 's/[]]/x/' f",
    "sed 's/[^]]/x/g' f",
    "sed 's/a/b/w /dev/stdout' f",
    "sed -n 's/a/b/gw /dev/stderr' f",
    "sed -n '/a/w /dev/stdout' f",
    "sed 's/a/b/ # a note' f",
    # 13: awk: an @ in a text or a regex.
    "awk '/@/' f",
    "awk '$1 ~ /@example.com/' f",
    "awk '{print \"email@x\"}' f",
    "awk '{ n = 1 / 2; print \"a@b\" }' f",
    # Ordinary uses next to the new rules.
    "cmake -S . -B build",
    "cmake --build build",
    "cmake -E echo hi",
    "cmake -E capabilities",
    "split -l 10 big.txt part-",
    "sort -S 1 f",
    "sort --check f",
    "coverage run -m pytest",
    "coverage run --branch x.py",
    "coverage html -d htmlcov",
    "coverage xml -o coverage.xml",
    "coverage3 report",
    "rsync -a backend/ /scratch-area/backup",
    "rsync -a dist/ build/",
    "zip -T out.zip a",
    "zip -r out.zip dist",
    "gzip -c factory/x > /scratch-area/x.gz",
    "json -f a.json name",
    "bundle install",
    "bundle exec rspec",
    "gem list",
    "dotnet build",
    "php artisan migrate:status",
    "gio info a.txt",
    "gdb-multiarch --version",
])
def test_review_236_allows(repo, command):
    assert decide(repo, command) is None


@pytest.mark.parametrize("command, expected", [
    # Kept: a $ in a sed script outside single quotes. Its value may bring a `/` and the e
    # flag, or a new line and an e command, after the part the guard reads.
    ('sed "s/version = .*/version = \\"$V\\"/" f', "SED_REASON"),
    ('sed -n "/${name}/p" f', "SED_REASON"),
    # Kept: a program that writes the files it is given, reading a control file (each word is
    # read as written), and a read of the top of the project.
    ("zip -r /scratch-area/x.zip factory", "control file"),
    ("xxd factory/x", "control file"),
    ("rsync -a factory/ /scratch-area/backup", "control file"),
    ("rsync -a . /scratch-area/backup", "top of the project"),
    ("declare PS1", "ENV_CODE_REASON"),
    ("read PS4", "ENV_CODE_REASON"),
])
def test_review_236_accepted_false_blocks(repo, command, expected):
    blocks(repo, command, expected)
