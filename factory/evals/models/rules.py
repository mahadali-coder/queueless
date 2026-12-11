"""The scoring rules of the comparison tasks that write text or tests: plain code, no model.

    rules.py commit FILE TERMS          a commit message: the first line's form, no markup, and
                                        one of the comma-separated TERMS named in it
    rules.py summary FILE GROUP...      a pull request summary: 2 to 5 sentences, plain text,
                                        and each GROUP (words joined by |) has a word in it
    rules.py tests TESTFILE MODULE START MIN_NEW OLD=>NEW...
                                        unit tests: they pass, there are MIN_NEW more than at
                                        START, the old ones are still there, the module is
                                        unchanged, and every change OLD=>NEW of the module
                                        makes a test fail

Exit 0 when the rules hold. Otherwise it exits 1 with one line that says which rule failed.
"""
import importlib.util
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PREAMBLE = re.compile(r"^(here|sure|certainly|commit message|summary|message)\b", re.IGNORECASE)
MARKUP = re.compile(r"```|`|\*\*|^#|<[a-z/][^>]*>", re.MULTILINE)
LIST_LINE = re.compile(r"^\s*([-*+]|[0-9]+[.)])\s", re.MULTILINE)
FIRST_LINE = (10, 72)
COMMIT_LENGTH = 500
SUMMARY_WORDS = (20, 110)
SUMMARY_SENTENCES = (2, 5)


def fail(why: str) -> None:
    print(why)
    raise SystemExit(1)


def read(path: str) -> str:
    try:
        text = Path(path).read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        fail(f"{path} is missing or is not text")
    if not text:
        fail(f"{path} is empty")
    return text


def commit(path: str, terms: str) -> None:
    text = read(path)
    lines = text.splitlines()
    first = lines[0]
    if not FIRST_LINE[0] <= len(first) <= FIRST_LINE[1]:
        fail(f"the first line has {len(first)} characters; it needs {FIRST_LINE[0]} to "
             f"{FIRST_LINE[1]}")
    if MARKUP.search(text):
        fail("the message has markup")
    if not first[0].isupper():
        fail("the first line does not start with a capital letter")
    if first.endswith("."):
        fail("the first line ends with a full stop")
    if PREAMBLE.match(text):
        fail("the message starts with an introduction, not with the summary line")
    if len(lines) > 1 and lines[1].strip():
        fail("the second line is not empty")
    if len(text) > COMMIT_LENGTH:
        fail(f"the message is longer than {COMMIT_LENGTH} characters")
    if not any(term.strip().lower() in text.lower() for term in terms.split(",")):
        fail("the message does not name what changed")


def summary(path: str, groups: list[str]) -> None:
    text = read(path)
    words = len(text.split())
    if not SUMMARY_WORDS[0] <= words <= SUMMARY_WORDS[1]:
        fail(f"the summary has {words} words; it needs {SUMMARY_WORDS[0]} to {SUMMARY_WORDS[1]}")
    sentences = len(re.findall(r"[.!?](?:\s|$)", text))
    if not SUMMARY_SENTENCES[0] <= sentences <= SUMMARY_SENTENCES[1]:
        fail(f"the summary has {sentences} sentences; it needs {SUMMARY_SENTENCES[0]} to "
             f"{SUMMARY_SENTENCES[1]}")
    if MARKUP.search(text) or LIST_LINE.search(text) or "|" in text:
        fail("the summary has markup or a list")
    if PREAMBLE.match(text):
        fail("the summary starts with an introduction")
    lowered = text.lower()
    for group in groups:
        if not any(re.search(rf"\b{re.escape(word)}", lowered) for word in group.split("|")):
            fail("the summary does not cover what the task asks for")


def _names(file: Path) -> list[str]:
    """The names of the tests in a test file, as the loader finds them."""
    spec = importlib.util.spec_from_file_location("names_of_" + file.stem, file)
    if spec is None or spec.loader is None:
        return []
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(file.parent))
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(file.parent))
    found = []

    def walk(suite: unittest.TestSuite) -> None:
        for item in suite:
            if isinstance(item, unittest.TestSuite):
                walk(item)
            else:
                found.append(item.id().split(".", 1)[1])
    walk(unittest.defaultTestLoader.loadTestsFromModule(module))
    return found


def _passes(folder: Path) -> bool:
    done = subprocess.run([sys.executable, "-B", "-m", "unittest", "-q"], cwd=folder,
                          capture_output=True, text=True, check=False, timeout=120)
    return done.returncode == 0


def tests(test_file: str, module: str, start: str, minimum: int, changes: list[str]) -> None:
    here = Path.cwd()
    old = Path(start)
    if (here / module).read_bytes() != (old / module).read_bytes():
        fail(f"{module} was changed")
    before = set(_names(old / test_file))
    after = _names(here / test_file)
    if not before <= set(after):
        fail("a test that was there is missing")
    if len(set(after) - before) < minimum:
        fail(f"there are fewer than {minimum} new tests")
    if not _passes(here):
        fail("the tests do not pass")
    source = (here / module).read_text(encoding="utf-8")
    for number, change in enumerate(changes, 1):
        was, _, now = change.replace("\\n", "\n").partition("=>")
        if source.count(was) != 1:
            fail(f"change {number} does not fit the module")
        with tempfile.TemporaryDirectory(prefix="factory-mutant-") as tmp:
            shutil.copytree(here, tmp, dirs_exist_ok=True, ignore=shutil.ignore_patterns(
                "__pycache__"))
            (Path(tmp) / module).write_text(source.replace(was, now), encoding="utf-8")
            if _passes(Path(tmp)):
                fail(f"the tests do not notice change {number} of the code")


def main(argv: list[str]) -> None:
    if argv[:1] == ["commit"] and len(argv) == 3:
        commit(argv[1], argv[2])
    elif argv[:1] == ["summary"] and len(argv) >= 3:
        summary(argv[1], argv[2:])
    elif argv[:1] == ["tests"] and len(argv) >= 6:
        tests(argv[1], argv[2], argv[3], int(argv[4]), argv[5:])
    else:
        print(__doc__)
        raise SystemExit(2)


if __name__ == "__main__":
    main(sys.argv[1:])
