"""#236 items 7 to 12: gaps the guard blocks now (programs that write the files they are given
with no option, more runners, sed and gawk code, pytest's write options, editors, PS4), with
the ordinary work next to each rule pinned as still allowed, and the two tidy points."""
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


# Item 7: programs that write or delete the files they are given, with no write option. Each
# word they are given is read as a path they write.
@pytest.mark.parametrize("command, expected", [
    ("npx rimraf .github", "control file"),
    ("npx rimraf factory", "control file"),
    ("npx rimraf Makefile", "control file"),
    ("npx rimraf@5 .github", "control file"),
    ("npx rimraf@latest factory/scripts", "control file"),
    ("npx -y rimraf .githooks", "control file"),
    ("pnpm dlx rimraf .claude", "control file"),
    ("yarn dlx rimraf .github", "control file"),
    ("bunx rimraf .github", "control file"),
    ("pnpm exec rimraf .github", "control file"),
    ("npm exec -- rimraf .github", "control file"),
    ("./node_modules/.bin/rimraf .github", "control file"),
    ("rimraf .github", "control file"),
    ("npx rimraf '.github/**'", "TOOL_WORD_REASON"),
    ("rimraf '.github/**'", "has $, a backtick"),
    ("npx rimraf .", "this deletes the whole repository."),
    ("npx rimraf /etc", "outside the repository"),
    ("npx rimraf --glob=.github", "control file"),
    ("cd .github && npx rimraf workflows", "control"),
    ("npx del-cli .github", "control file"),
    ("npx del .github", "control file"),
    ("npx trash .github", "control file"),
    ("npx trash-cli Makefile", "control file"),
    ("uvx --from trash-cli trash-put .github", "control file"),
    ("npx premove .github", "control file"),
    ("srm Makefile", "control file"),
    ("wipe -rf .github", "control file"),
    ("npx mkdirp .github/workflows/x", "control file"),
    ("npx make-dir-cli .github/x", "control file"),
    ("npx cpy-cli a.txt .github", "control file"),
    ("npx cpy a.txt .github", "control file"),
    ("npx copyfiles a.txt .github", "control file"),
    ("npx cpx a.txt .github", "control file"),
    ("npx ncp a.txt .github/x", "control file"),
    ("npx move-cli Makefile x", "control file"),
    ("rename x y .github", "RENAME_REASON"),
    ("mkfifo .github/x", "control file"),
    ("mknod .github/x p", "control file"),
    ("mktemp -p .github", "control file"),
    ("mktemp --tmpdir=.github", "control file"),
    ("mktemp .github/xXXXXXX", "control file"),
    ("sponge Makefile", "control file"),
    ("echo x | sponge .github/x", "control file"),
    ("uniq a.txt .github/x", "control file"),
    ("split a.txt .github/x", "control file"),
    ("csplit -f.github/x a.txt 1", "control file"),
    ("csplit --prefix=.github/x a.txt 1", "control file"),
    ("xxd -r a.txt Makefile", "control file"),
    ("gzip Makefile", "control file"),
    ("gunzip .github/x.gz", "control file"),
    ("bzip2 .github/x", "control file"),
    ("xz -d .github/x.xz", "control file"),
    ("zstd --rm Makefile", "control file"),
    ("zip -m x.zip Makefile", "control file"),
    ("rsync a.txt .github/x", "control file"),
    ("rsync -a --backup-dir=.github a b", "control file"),
    ("cmake -E rm -rf .github", "COMMAND_OPTION_REASON"),
    ("sort -o .github/x a.txt", "control file"),
    ("sort -o.github/x a.txt", "control file"),
    ("sort -uo Makefile a.txt", "control file"),
    ("sort -uoMakefile a.txt", "control file"),
    ("sort --output=Makefile a.txt", "control file"),
    ("sort --outp Makefile a.txt", "control file"),
    ("sort -T .github a.txt", "control file"),
    ("sort --temporary-directory=.github a.txt", "control file"),
    ("uv run sort -o Makefile a.txt", "TOOL_WRITE_REASON"),
    ("sort --o=Makefile a.txt", "control file"),
    ("sort --t .github a.txt", "control file"),
    # Beyond the item: a tool option that runs a text in a shell hides the words it runs.
    ("npx -c 'rimraf .github'", "TOOL_SHELL_REASON"),
    ("npx -c 'rm -rf .github'", "TOOL_SHELL_REASON"),
    ("npx -y -c 'rm -rf .github'", "TOOL_SHELL_REASON"),
    ("npx -p rimraf -c 'rimraf .github'", "TOOL_SHELL_REASON"),
    ("npx --call 'rm -rf .github'", "TOOL_SHELL_REASON"),
    ("npx --call='rm -rf .github'", "TOOL_SHELL_REASON"),
    ("npm exec -c 'rm -rf .github'", "TOOL_SHELL_REASON"),
    ("npm exec --cal 'rm -rf .github'", "TOOL_SHELL_REASON"),
    ("npx -c 'touch;x'", "TOOL_SHELL_REASON"),
    ("pnpm -c exec 'rm -rf .github'", "TOOL_SHELL_REASON"),
    ("pnpm --shell-mode exec 'rm -rf .github'", "TOOL_SHELL_REASON"),
    ("mise exec -c 'rm -rf .github'", "TOOL_TEXT_REASON"),
    ("nix-shell --run 'rm -rf .github'", "TOOL_TEXT_REASON"),
    ("nix develop --command rm -rf .github", "control file"),
    ("npx -c rimraf .github", "TOOL_SHELL_REASON"),
])
def test_236_item_7_a_program_that_writes_its_words_blocks(repo, command, expected):
    blocks(repo, command, expected)


@pytest.mark.parametrize("command", [
    "npx rimraf dist",
    "pnpm dlx rimraf node_modules/.cache",
    "npx rimraf@5 frontend/.next",
    "mktemp -d",
    "mktemp -d -p /scratch-area",
    "sort a.txt | uniq -c",
    "sort -u -o out.txt a.txt",
    "sort -k 2 -t , a.txt",
    "sort -ko a.txt",
    "gzip -c a.txt",
    "rsync -a src/ /scratch-area/x/",
    "split -l 10 a.txt part-",
    "uniq a.txt",
    "npx eslint -c .eslintrc.js src",
    "npx prettier -c src",
    "pnpm --filter web run test",
])
def test_236_item_7_ordinary_use_of_those_programs_stays_allowed(repo, command):
    assert decide(repo, command) is None


# Item 8: more runners, blocked in any use but --version alone; debuggers, toybox and the
# runners' own sub commands that read code from the input.
@pytest.mark.parametrize("command, name", [
    ("irb", "NO_OPTION_RUNNER_REASON"),
    ("irb -e 'system(1)'", "NO_OPTION_RUNNER_REASON"),
    ("irb3.2", "NO_OPTION_RUNNER_REASON"),
    ("erb x.erb", "NO_OPTION_RUNNER_REASON"),
    ("pry", "NO_OPTION_RUNNER_REASON"),
    ("runhaskell x.hs", "NO_OPTION_RUNNER_REASON"),
    ("ghc -e 'x'", "NO_OPTION_RUNNER_REASON"),
    ("ghc x.hs", "NO_OPTION_RUNNER_REASON"),
    ("ghc-9.4 -e x", "NO_OPTION_RUNNER_REASON"),
    ("stack runghc x.hs", "NO_OPTION_RUNNER_REASON"),
    ("cabal exec x", "NO_OPTION_RUNNER_REASON"),
    ("jruby -e x", "NO_OPTION_RUNNER_REASON"),
    ("truffleruby -e x", "NO_OPTION_RUNNER_REASON"),
    ("bb -e x", "NO_OPTION_RUNNER_REASON"),
    ("qjs -e x", "NO_OPTION_RUNNER_REASON"),
    ("rhino -e x", "NO_OPTION_RUNNER_REASON"),
    ("gjs -c x", "NO_OPTION_RUNNER_REASON"),
    ("octave --eval x", "NO_OPTION_RUNNER_REASON"),
    ("gnuplot -e 'system(\"x\")'", "NO_OPTION_RUNNER_REASON"),
    ("dc -e '!touch x'", "NO_OPTION_RUNNER_REASON"),
    ("m4 x.m4", "NO_OPTION_RUNNER_REASON"),
    ("echo 'esyscmd(id)' | m4", "NO_OPTION_RUNNER_REASON"),
    ("elixir -e x", "NO_OPTION_RUNNER_REASON"),
    ("iex", "NO_OPTION_RUNNER_REASON"),
    ("mix run -e x", "NO_OPTION_RUNNER_REASON"),
    ("erl -eval x", "NO_OPTION_RUNNER_REASON"),
    ("escript x", "NO_OPTION_RUNNER_REASON"),
    ("swipl -g x", "NO_OPTION_RUNNER_REASON"),
    ("ocaml x.ml", "NO_OPTION_RUNNER_REASON"),
    ("crystal eval x", "NO_OPTION_RUNNER_REASON"),
    ("nim e x.nims", "NO_OPTION_RUNNER_REASON"),
    ("clojure -e x", "NO_OPTION_RUNNER_REASON"),
    ("clj -e x", "NO_OPTION_RUNNER_REASON"),
    ("hy -c x", "NO_OPTION_RUNNER_REASON"),
    ("java X.java", "NO_OPTION_RUNNER_REASON"),
    ("kotlin x.kts", "NO_OPTION_RUNNER_REASON"),
    ("dart run x.dart", "NO_OPTION_RUNNER_REASON"),
    ("npx zx -e x", "NO_OPTION_RUNNER_REASON"),
    ("npx babel-node -e x", "NO_OPTION_RUNNER_REASON"),
    ("npx vite-node -e x", "NO_OPTION_RUNNER_REASON"),
    ("npx esno -e x", "NO_OPTION_RUNNER_REASON"),
    ("npx jiti x", "NO_OPTION_RUNNER_REASON"),
    ("uv run irb", "NO_OPTION_RUNNER_REASON"),
    ("npx irb", "NO_OPTION_RUNNER_REASON"),
    ("nice irb", "NO_OPTION_RUNNER_REASON"),
    ("/usr/bin/irb", "NO_OPTION_RUNNER_REASON"),
    ("lldb", "RUNNER_REASON"),
    ("lldb -o 'platform shell id' x", "RUNNER_REASON"),
    ("toybox sh -c id", "RUNNER_REASON"),
    ("nice toybox rm -rf .github", "RUNNER_REASON"),
    ("node inspect x.js", "INLINE_CODE_REASON"),
    ("nodejs inspect x.js", "INLINE_CODE_REASON"),
    ("deno repl", "INLINE_CODE_REASON"),
    ("deno repl --eval x", "INLINE_CODE_REASON"),
    ("bun repl", "INLINE_CODE_REASON"),
    ("npx node inspect x.js", "INLINE_CODE_REASON"),
])
def test_236_item_8_more_runners_block(repo, command, name):
    blocks(repo, command, name)


@pytest.mark.parametrize("command", [
    "irb --version",
    "ghc --version",
    "node x.js",
    "node --test",
    "node scripts/inspect.js",
    "deno run x.ts",
    "bun test",
    "bun run test",
    "npx vitest run",
    "pnpm test",
])
def test_236_item_8_ordinary_runs_stay_allowed(repo, command):
    assert decide(repo, command) is None


# Item 8, beyond the list: sed runs a command with e (and the s///e flag) and writes a file with w
# and W (and the s///w flag), with no option. A sed script is read command by command; a script
# from a file, a script with $ or a backtick outside single quotes, and a script the guard cannot
# read are blocked (accepted: `sed -n "1,${n}p"`, and the rows marked so below).
@pytest.mark.parametrize("command", [
    "sed '1e touch .github/x' a.txt",
    "sed e a.txt",
    "sed -n 'e id' a.txt",
    "sed 's/x/touch Makefile/e' a.txt",
    "sed 's/x/y/ge' a.txt",
    "sed -n 'w .github/x' a.txt",
    "sed -n '1W Makefile' a.txt",
    "sed 's/a/b/w Makefile' a.txt",
    "sed 's/a/b/gw Makefile' a.txt",
    "sed 'b x; e id' a.txt",
    "sed ':x; e id' a.txt",
    "sed 'y/a/b/;e id' a.txt",
    "sed 'v;e id' a.txt",
    "sed 'l 5;e id' a.txt",
    "sed 'q;e id' a.txt",
    "sed '1!G;$!e id' a.txt",
    "sed '0~1 e id' a.txt",
    "sed '\\%a%I e id' a.txt",
    "sed 's a b ;e id' a.txt",
    "sed '/x/{p};e id' a.txt",
    "sed -n '1{e id\n}' a.txt",
    "sed -n '/[/]e id/p' a.txt",
    "sed 's/[/]/x/;e id' a.txt",
    "sed -e p -e 'e id' a.txt",
    "sed --expression='e id' a.txt",
    "sed --expression 'e id' a.txt",
    "sed -ne 'e id' a.txt",
    "sed -n -e p a.txt -e 'e id'",
    "sed -E -n 'e id' a.txt",
    "sed -s -n 'e id' a.txt",
    "sed -l 5 'e id' a.txt",
    "sed -i 's/a/b/e' a.txt",
    "sed -f s.sed a.txt",
    "sed --file=s.sed a.txt",
    "sed -nf s.sed a.txt",
    "sed \"$s\" a.txt",
    "sed -n \"${n}e id\" a.txt",
    "sed 'k' a.txt",
    "sed ':x e id' a.txt",
    "sed 'v 4.2 e id' a.txt",
    "sed -n -- 'e id' a.txt",
    "sed 'b end e id' a.txt",
    "sed -n \"1,${n}p\" a.txt",
    # Accepted: a / inside [...] in a regex, as sed versions may read it either way.
    "sed -n '/[/]/p' a.txt",

    "sed 's/a' a.txt",
    "uv run sed 'e id' a.txt",
    "find . -name x | sed 'e id'",
])
def test_236_item_8_sed_that_runs_or_writes_blocks(repo, command):
    assert decide(repo, command) == guard.SED_REASON


@pytest.mark.parametrize("command", [
    "sed -n 1,20p factory/scripts/guard.py",
    "sed -n '/def x/,/^$/p' a.txt",
    "sed 's/a/b/g' a.txt",
    "sed 's/greeting/we were/g' a.txt",
    "sed 's/x/y/2g' a.txt",
    "sed -i 's/old/new/' src/x.py",
    "sed -i.bak 's/old/new/' src/x.py",
    "sed -e 's/a/b/' -e 's/c/d/' a.txt",
    "sed -E 's/(a|b)+/\\1/' a.txt",
    "sed 's|/usr|/opt|' a.txt",
    "sed -n '$p' a.txt",
    "sed '/^#/d' a.txt",
    "sed 'y/abc/xyz/' a.txt",
    "sed -n '1~2p' a.txt",
    "sed '1!G;h;$!d' a.txt",
    "sed '/x/{s/a/b/;p}' a.txt",
    "sed -n '/start/,/end/{/end/!p}' a.txt",
    "sed = a.txt",
    "sed '/x/I d' a.txt",
    "sed 's/\\/x/y/' a.txt",
    "sed -n 'l' a.txt",
    "sed '$a end' a.txt",
    "sed '1i # head' a.txt",
    "sed 'r other.txt' a.txt",
    "git diff | sed -n '1,5p'",
    "sed ':a;N;$!ba;s/\\n/ /g' a.txt",
    "sed -n '/x/b end; p; :end' a.txt",
    "sed \"s/a/b/\" a.txt",
    "sed \"s/\\./,/g\" a.txt",
    "for f in a b; do sed -n 1p \"$f\"; done",
    "x=$(sed -n 1p a.txt)",
    "sed -i '' 's/a/b/' a.txt",
])
def test_236_item_8_ordinary_sed_stays_allowed(repo, command):
    assert decide(repo, command) is None


# Item 9: gawk calls a function whose name is built at run time with @name(), and loads code
# with @include and @load; gawk's own write options; a short group with a blocked letter.
@pytest.mark.parametrize("command", [
    "gawk 'BEGIN { f = \"sys\" \"tem\"; @f(\"id\") }'",
    "awk 'BEGIN { @f(1) }'",
    "gawk '@include \"x.awk\"; BEGIN { }'",
    "gawk '@load \"filefuncs\"; BEGIN { }'",
    "gawk --dump-variables=.github/x 'BEGIN { }'",
    "gawk -d.github/x 'BEGIN { }'",
    "gawk -d 'BEGIN { }'",
    "gawk --profile=Makefile 'BEGIN { }'",
    "gawk -p 'BEGIN { }'",
    "gawk -o 'BEGIN { }'",
    "gawk --pretty-print=Makefile 'BEGIN { }'",
    "gawk -D 'BEGIN { }'",
    "gawk --debug 'BEGIN { }'",
    "awk -bf x.awk a.txt",
    "awk -bE x.awk a.txt",
    "gawk -be 'BEGIN { }'",
    "gawk -Sl x 'BEGIN { }'",
    "gawk -bW exec=x.awk a.txt",
])
def test_236_item_9_gawk_code_and_write_options_block(repo, command):
    assert decide(repo, command) == guard.AWK_REASON


@pytest.mark.parametrize("command", [
    "awk '{ print $1 }' a.txt",
    "gawk -F: '{ print $1 }' a.txt",
    "awk -F, -v n=1 '{ print n }' a.txt",
    "awk -vn=1 '{ print n }' a.txt",
    "awk -Fd '{ print $1 }' a.txt",
    "gawk -b '{ print }' a.txt",
])
def test_236_item_9_ordinary_awk_stays_allowed(repo, command):
    assert decide(repo, command) is None


# Item 9: pytest's own options that write a file or a folder (basetemp is deleted first), and
# those that add options the guard does not read. coverage run reads as python.
@pytest.mark.parametrize("command, expected", [
    ("pytest --junitxml=.github/x.xml", "control file"),
    ("pytest --junit-xml .github/x.xml", "control file"),
    ("pytest --basetemp=.github", "control file"),
    ("pytest --basetemp .", "this deletes the whole repository."),
    ("pytest --basetemp=/etc", "outside the repository"),
    ("pytest --log-file Makefile", "control file"),
    ("pytest --report-log=.github/x", "control file"),
    ("pytest --result-log=.github/x", "control file"),
    ("pytest --html=.github/x.html", "control file"),
    ("pytest --cov=app --cov-report=html:.github", "control file"),
    ("pytest --cov-report xml:Makefile", "control file"),
    ("pytest --rootdir=.github", "control file"),
    ("pytest -c .github/x.ini", "control file"),
    ("pytest -c.github/x.ini", "control file"),
    ("pytest --config-file=.github/x.ini", "control file"),
    ("pytest -o cache_dir=.github", "control file"),
    ("pytest -ocache_dir=.github", "control file"),
    ("pytest -qocache_dir=.github", "control file"),
    ("pytest -qc .github/x.ini", "control file"),
    ("pytest --override-ini=cache_dir=.github", "control file"),
    ("pytest -o log_file=Makefile", "control file"),
    ("pytest -o junit_suite_name=.github", "control file"),
    ("pytest --debug=Makefile", "control file"),
    ("pytest --debug factory/x.log", "control file"),
    ("pytest -o addopts=-x", "PYTEST_OPTION_REASON"),
    ("pytest -o 'addopts = -x'", "PYTEST_OPTION_REASON"),
    ("pytest --override-ini addopts=-x", "PYTEST_OPTION_REASON"),
    ("uv run pytest --junitxml=.github/x", "control file"),
    ("uv run --project factory pytest --basetemp=factory", "folder change"),
    ("python3 -m pytest --basetemp=.github", "control file"),
    ("py.test --junitxml=.github/x", "control file"),
    ("pytest-3 --junitxml .github/x", "control file"),
    ("cd .github && pytest --junitxml=x.xml", "control"),
    ("PYTEST_ADDOPTS=--x pytest", "ENV_CODE_REASON"),
    ("export PYTEST_PLUGINS=x", "ENV_CODE_REASON"),
    ("read PYTEST_ADDOPTS", "ENV_CODE_REASON"),
    ("coverage run -m pip install x", "PYTHON_MODULE_REASON"),
    ("coverage run -m http.server", "PYTHON_MODULE_REASON"),
    ("coverage run --branch -m json.tool a.txt", "PYTHON_MODULE_REASON"),
    ("coverage run -", "INLINE_CODE_REASON"),
    ("coverage run --concurrency thread -m pip install x", "PYTHON_MODULE_REASON"),
    ("coverage erase --data-file=Makefile", "control file"),
    ("coverage html -d .github", "control file"),
    ("coverage xml -o Makefile", "control file"),
    ("coverage json --data-file=Makefile", "control file"),
    ("uv run coverage run -m pip install x", "PYTHON_MODULE_REASON"),
])
def test_236_item_9_pytest_write_options_block(repo, command, expected):
    blocks(repo, command, expected)


@pytest.mark.parametrize("command", [
    "uv run --project factory pytest factory/tests/test_guard.py -q",
    "uv run --project factory pytest --fixtures-per-test factory/tests",
    "pytest -x -k guard factory/tests",
    "pytest --junitxml=reports/j.xml",
    "pytest --cov=app --cov-report=term-missing",
    "pytest --cov-report=html:htmlcov",
    "pytest -o log_cli=true",
    "pytest -o python_files='test_*.py'",
    "pytest -p no:cacheprovider",
    "pytest --lf factory/tests",
    "python3 -m pytest --basetemp=/scratch-area/bt",
    "coverage run -m pytest",
    "coverage run --branch -m pytest tests",
    "coverage report -m",
    "coverage html -d htmlcov",
])
def test_236_item_9_ordinary_pytest_stays_allowed(repo, command):
    assert decide(repo, command) is None


# Item 9: nano and the other editors are blocked outright, as vim and emacs are.
@pytest.mark.parametrize("command", [
    "nano Makefile", "nano", "rnano x", "pico x", "micro x", "joe x", "jed x", "mcedit x",
    "kak x", "hx x", "emacsclient x", "evim x", "rview x", "red x", "mg x", "zile x", "nvi x",
    "nano.real x", "nice nano x", "npx nano x", "/usr/bin/nano x",
])
def test_236_item_9_editors_block(repo, command):
    assert decide(repo, command) == guard.RUNNER_REASON


# Item 10: in bash 5.2.21, ${x@k} runs nothing (it quotes the value, as @K does), so it stays
# allowed; only @P runs a command. The nearest variant, PS4 with set -x, runs the $(...) of its
# value, so PS0 to PS4 are names that load code.
@pytest.mark.parametrize("command", [
    "echo ${x@k}",
    "echo \"${a[@]@k}\"",
    "echo ${x@Q}",
    "echo ${x@U}",
    "echo $PS4",
])
def test_236_item_10_transforms_that_run_nothing_stay_allowed(repo, command):
    assert decide(repo, command) is None


@pytest.mark.parametrize("command, name", [
    ("echo ${x@P}", "TRANSFORM_REASON"),
    ("echo \"${x@P}\"", "TRANSFORM_REASON"),
    ("echo ${!x@P}", "TRANSFORM_REASON"),
    ("echo ${a[@]@P}", "TRANSFORM_REASON"),
    ("echo ${y:-${x@P}}", "TRANSFORM_REASON"),
    ("echo $'${x@\\x50}'", "NAME_ESCAPE_REASON"),
    ("PS4='$(touch .github/x) '; set -x; true", "ENV_CODE_REASON"),
    ("export PS4='$(id)'", "ENV_CODE_REASON"),
    ("read PS4", "ENV_CODE_REASON"),
    ("declare PS4", "ENV_CODE_REASON"),
    ("printf -v PS4 x", "ENV_CODE_REASON"),
    ("PS0=x", "ENV_CODE_REASON"),
    ("PS1='$(id)' bash -i", "ENV_CODE_REASON"),
    ("PS3=x", "ENV_CODE_REASON"),
    ("env PS4='$(id)' x", "ENV_CODE_REASON"),
])
def test_236_item_10_prompt_expansion_blocks(repo, command, name):
    blocks(repo, command, name)


# Item 11: _control_word reads a path through _control_reason, on each part of it.
@pytest.mark.parametrize("word, expected", [
    (".github", True), ("x/.github/y", True), ("Makefile", True), ("x/Makefile", True),
    ("--out=.github", True), ("-o.github", True), (".factory/config.env", True),
    (".factory/log/x", True), (".factory", False), (".factory/logx", True), ("x.git", True),
    ("x/y.git/z", True),
    ("FACTORY/x", True), ("src/app.py", False), (".factory/next/x", False), ("docs", False),
    ("docs/CODEOWNERS", True), ("/abs/x/factory", True),
    ("factory-notes", False),
])
def test_236_item_11_control_word(word, expected):
    assert guard._control_word(word) is expected


# Item 12: tclsh and wish sit in one list (the blocked wrappers); every reading still blocks.
def test_236_item_12_tclsh_and_wish_sit_in_one_list():
    assert {"tclsh", "wish"} <= guard.BLOCKED_WRAPPERS
    assert not {"tclsh", "wish"} & guard.NO_OPTION_RUNNERS


@pytest.mark.parametrize("command", [
    "tclsh x.tcl", "tclsh", "tclsh8.6 x.tcl", "wish8.6 x", "tclsh.real x",
    "wish x.tcl", "nice tclsh x", "npx tclsh x", "env tclsh x", "timeout 5 wish x",
    "uv run tclsh8.6 x", "tclsh-8.6 x",

])
def test_236_item_12_tclsh_and_wish_still_block(repo, command):
    assert decide(repo, command) == guard.RUNNER_REASON
