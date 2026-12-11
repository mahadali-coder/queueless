"""The read job of the weekly drift check (issue #347): main as it is, file by file.

Run as `spec_review_read.py --whole-main --out findings.json` (spec-drift.yml). There is no
diff. The spec checker is asked once per spec file, with that spec, the test files that name
its points (`spec: <ID>`) and the product files those tests import (a simple scan of Python
imports and of relative or `@/` paths in the frontend). The product files are added while they
fit in MAX_INPUT_CHARS; a spec whose tests alone do not fit is `too_large`. The docs checker is
asked once per docs file (DOCS_PATHS), with that doc and every spec file; a doc that does not
fit is `too_large`. No spec file: nothing is asked.

The evidence rule holds: a finding that quotes nothing in its material is dropped. A file with
a high or medium finding drifts. A linked spec or docs file stops the run, as in the PR review;
test and product files are read from git objects (git cat-file), so a link is never followed.
The prompts and the settings come from the tree this script is in. Only product files
(product_paths.is_product), the spec files and the docs files are read, never factory/.
A model that cannot be asked, or an answer that breaks the contract, stops the run (CannotRun):
the job fails and nothing is published.
"""
from __future__ import annotations

import json
import posixpath
import re
import subprocess
from collections.abc import Mapping
from pathlib import Path

import checker_model
import checker_output
import product_paths
import spec_ids
import validators
from config_file import read_config
from drift_findings import (
    EVIDENCE_LIMIT,
    FILE_LIMIT,
    ISSUE_LIMIT,
    MAX_FINDINGS,
    PATH,
    Entry,
    Finding,
    Findings,
    as_data,
    dump,
    load,
)
from review_input import bundle, docs_files, link_in, spec_files, spec_ids_of
from spec_review_read import CALL_ERRORS, GATE, LINKED, MAX_INPUT_CHARS, PROMPTS
from spec_rules import spec_dir as spec_dir_of

TOO_LARGE = "could not check: too large"
SPEC_NOTE = ("There is no diff and no spec of a task. This is main as it is. Under `## Change` "
             "are the test files that name the points of the spec file below and the product "
             "files those tests import, whole, as they are now (some imported files may be left "
             "out to fit). Check only the second question: is each point of the spec file true "
             "of this code? A point that this code makes untrue is a finding. A point whose code "
             "is not here is not a finding.")
DOCS_NOTE = ("There is no diff. This is main as it is. Under `## Change` are the spec files of "
             "the project, whole: they say what the product does now. Under `## Docs files` is "
             "one docs file. For each sentence of the docs file, ask: do the spec files show it "
             "is untrue? Such a sentence is a finding. A sentence the spec files say nothing "
             "about is not a finding.")
BLOCKING = ("high", "medium")
_PY_FROM = re.compile(r"^[ \t]*from[ \t]+([A-Za-z_][\w.]*)[ \t]+import[ \t]+\(?([^)#\n]*)", re.M)
_PY_IMPORT = re.compile(r"^[ \t]*import[ \t]+([A-Za-z_][\w., \t]*)", re.M)
_JS = re.compile(r"""(?:\bfrom|\bimport|\brequire)\s*\(?\s*["']([^"'\n]+)["']""")
_NAME = re.compile(r"[A-Za-z_]\w*")


class CannotRun(RuntimeError):
    """The drift check cannot give a trustworthy answer: the run fails."""


def _git(root: Path, *args: str, stdin: bytes | None = None) -> bytes:
    return subprocess.run(["git", "-C", str(root), *args], input=stdin, capture_output=True,
                          check=True).stdout


def tracked(root: Path) -> dict[str, str]:
    """Path -> object id of each regular file in git (a link or a submodule is left out)."""
    found: dict[str, str] = {}
    for record in _git(root, "ls-files", "-s", "-z").split(b"\0"):
        if not record:
            continue
        info, _, path = record.decode("utf-8", "replace").partition("\t")
        mode, sha, _ = info.split(" ", 2)
        if mode in ("100644", "100755"):
            found[path] = sha
    return found


def blobs(root: Path, ids: Mapping[str, str]) -> dict[str, str]:
    """Path -> text of each object, read in one `git cat-file --batch`: no file is opened."""
    names = list(ids)
    raw = _git(root, "cat-file", "--batch", stdin="".join(f"{ids[n]}\n" for n in names).encode())
    texts: dict[str, str] = {}
    at = 0
    for name in names:
        end = raw.index(b"\n", at)
        size = int(raw[at:end].split()[2])
        texts[name] = raw[end + 1:end + 1 + size].decode("utf-8", "replace")
        at = end + 1 + size + 1
    return texts


def _modules(products: list[str]) -> dict[str, str]:
    """Dotted name -> path of each Python product file (`a/b/__init__.py` is `a.b`)."""
    out: dict[str, str] = {}
    for path in products:
        if path.endswith(".py"):
            dotted = path[:-3].replace("/", ".").removesuffix(".__init__")
            out[dotted] = path
    return out


def imports(test: str, text: str, products: list[str]) -> list[str]:
    """The product files a test file imports, in the order it names them."""
    modules, known, found = _modules(products), set(products), []
    wanted: list[str] = []
    if test.endswith(".py"):
        for module, names in _PY_FROM.findall(text):
            wanted += [module, *(f"{module}.{name}" for name in _NAME.findall(names))]
        for names in _PY_IMPORT.findall(text):
            wanted += [part.split()[0] for part in names.split(",") if part.split()]
        for name in wanted:
            found += [path for dotted, path in modules.items()
                      if dotted == name or dotted.endswith("." + name)]
    else:
        for spec in _JS.findall(text):
            if spec.startswith(("./", "../")):
                base = posixpath.normpath(posixpath.join(posixpath.dirname(test), spec))
            elif spec.startswith("@/"):
                base = product_paths.FRONTEND + spec[2:]
            else:
                continue
            found += [path for path in (base, *(base + kind for kind in product_paths.SOURCE_KINDS),
                                        *(f"{base}/index{kind}" for kind in
                                          product_paths.SOURCE_KINDS)) if path in known][:1]
    return list(dict.fromkeys(found))


def _cut(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit - 3] + "..."


def _ask(checker: str, material: str, call: checker_model.Call) -> list[Finding]:
    """The checker's quoted findings, when one is high or medium; else none."""
    try:
        prompt = validators.load_prompt(PROMPTS / f"{checker}.md")
        answer = call(f"{prompt.body}\n\n{material}")
    except validators.PromptError as error:
        raise CannotRun(f"the {checker} prompt is broken: {error}") from None
    except checker_model.ModelError as error:     # its words never hold the key
        raise CannotRun(f"the {checker} checker could not be asked: {error}") from None
    except CALL_ERRORS as error:
        raise CannotRun(f"the {checker} checker could not be reached "
                        f"({type(error).__name__})") from None
    # The evidence must be in the files: the note above them is not material.
    source = material.replace(SPEC_NOTE, "").replace(DOCS_NOTE, "")
    result = checker_output.parse(answer, checker, source, quote=True)
    if not result.valid:
        raise CannotRun(f"the {checker} checker's answer broke the contract: {result.problem}")
    if not any(found.severity in BLOCKING for found in result.findings):
        return []
    order = sorted(result.findings, key=lambda found: checker_output.SEVERITIES.index(
        found.severity))
    return [Finding(found.severity, _cut(found.file, FILE_LIMIT), found.line,
                    _cut(found.issue, ISSUE_LIMIT), _cut(found.evidence, EVIDENCE_LIMIT))
            for found in order[:MAX_FINDINGS]]


def _spec_material(path: str, text: str, tests: dict[str, str], code: dict[str, str]) -> str:
    def build(change: dict[str, str]) -> str:
        return (f"## Whole-main check\n\n{SPEC_NOTE}\n\n## Change\n\n{bundle(change)}"
                f"## Spec files\n\n{bundle({path: text})}")
    change = dict(tests)
    material = build(change)
    if len(material) > MAX_INPUT_CHARS:
        return ""
    for name, body in code.items():
        bigger = build({**change, name: body})
        if len(bigger) <= MAX_INPUT_CHARS:
            change[name], material = body, bigger
    return material


def whole_main(root: Path, call: checker_model.Call, *,
               config: Mapping[str, str] | None = None) -> dict:
    """findings.json (as data) for main as it is in `root`. CannotRun when it cannot be told."""
    config = read_config(GATE / ".factory" / "config.env") if config is None else config
    spec_dir = spec_dir_of(config)
    if link := link_in(root, spec_dir, config):
        raise CannotRun(LINKED.format(path=link))
    head = _git(root, "rev-parse", "HEAD").decode().strip()
    specs = spec_files(root, spec_dir)
    docs = docs_files(root, config, spec_dir) if specs else {}
    files = tracked(root)
    tests = blobs(root, {path: sha for path, sha in files.items()
                         if spec_ids._is_test_file(path) and not path.startswith("factory/")})
    products = [path for path in files if product_paths.is_product(path)]
    holding = spec_ids_of(root, spec_dir)
    named = {name: {spec_id for tag in spec_ids.TAG.findall(body)
                    for spec_id in re.split(r"\s*,\s*", tag)} for name, body in tests.items()}
    entries: list[Entry] = []
    for path, text in [*specs.items(), *docs.items()]:
        if not PATH.fullmatch(path):
            print(f"spec drift: {path} is not checked: its name is not a plain path")
            continue
        checker = "spec" if path in specs else "docs"
        if checker == "spec":
            ids = holding.get(path, set())
            naming = {name: body for name, body in tests.items() if named[name] & ids}
            wanted = list(dict.fromkeys(p for name, body in naming.items()
                                        for p in imports(name, body, products)))
            material = _spec_material(path, text, naming,
                                      blobs(root, {p: files[p] for p in wanted}))
        else:
            material = (f"## Whole-main check\n\n{DOCS_NOTE}\n\n## Change\n\n{bundle(specs)}"
                        f"## Docs files\n\n{bundle({path: text})}")
            material = "" if len(material) > MAX_INPUT_CHARS else material
        if not material:
            entries.append(Entry(path, checker, "too_large", ()))
        elif found := _ask(checker, material, call):
            entries.append(Entry(path, checker, "drift", tuple(found)))
    return as_data(Findings(1, head, len(specs) + len(docs), tuple(entries)))


def run(root: Path, call: checker_model.Call, out: Path) -> int:
    """The CLI of --whole-main: findings.json written and 0, or a reason and 1."""
    try:
        data = whole_main(root, call)
        raw = dump(load(json.dumps(data).encode()))     # what publish accepts, or nothing
    except CannotRun as error:
        print(f"spec drift: cannot run: {error}")
        return 1
    except Exception as error:      # the type name only: a message may hold file text
        print(f"spec drift: cannot run ({type(error).__name__})")
        return 1
    out.write_bytes(raw)
    print(f"spec drift: main at {data['head']}, {data['checked']} file(s) checked, "
          f"{len(data['files'])} drift(s)")
    return 0
