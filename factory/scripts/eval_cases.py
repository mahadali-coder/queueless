"""The checker test cases in factory/evals/checkers/cases/: one folder per case."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

DEFECT_KINDS = ("spec", "security", "test", "architecture", "docs")
KINDS = (*DEFECT_KINDS, "clean")


class CaseError(Exception):
    """A case folder has a mistake a person must fix."""


@dataclass(frozen=True)
class Case:
    id: str
    kind: str        # the kind of planted defect, or "clean"
    defect: str      # one line that says what was planted; "" for a clean case
    heldout: bool    # True: never used when tuning a prompt
    spec: str
    change: str
    docs: str = ""   # docs.md of the case: the docs the docs checker reads; "" when none


def load_case(folder: Path) -> Case:
    try:
        data = yaml.safe_load((folder / "case.yaml").read_text(encoding="utf-8"))
        spec = (folder / "spec.md").read_text(encoding="utf-8")
        change = (folder / "change.diff").read_text(encoding="utf-8")
        docs_file = folder / "docs.md"
        docs = docs_file.read_text(encoding="utf-8") if docs_file.is_file() else ""
    except (OSError, yaml.YAMLError) as error:
        raise CaseError(f"{folder.name}: {error}") from error
    if not isinstance(data, dict) or data.get("id") != folder.name:
        raise CaseError(f"{folder.name}: id in case.yaml must be the folder name")
    kind = str(data.get("kind", ""))
    if kind not in KINDS:
        raise CaseError(f"{folder.name}: kind must be one of: {', '.join(KINDS)}")
    return Case(folder.name, kind, str(data.get("defect") or "").strip(),
                bool(data.get("heldout", False)), spec, change, docs)


def load_cases(folder: Path) -> list[Case]:
    if not folder.is_dir():
        raise CaseError(f"case folder not found: {folder}")
    return [load_case(path) for path in sorted(folder.iterdir()) if path.is_dir()]


def check_layout(cases: list[Case]) -> list[str]:
    """What is wrong with the set as a whole. Empty when nothing is."""
    problems: list[str] = []
    for kind in DEFECT_KINDS:
        of_kind = [case for case in cases if case.kind == kind]
        tuning = [case for case in of_kind if not case.heldout]
        if len(of_kind) < 3:
            problems.append(f"{kind}: {len(of_kind)} case(s); at least 3 are needed")
        if len(of_kind) - len(tuning) < 1:
            problems.append(f"{kind}: no case is held out")
        if len(tuning) < 2:
            problems.append(f"{kind}: fewer than 2 cases are left for tuning")
    clean = [case for case in cases if case.kind == "clean"]
    if len(clean) < 4:
        problems.append(f"clean: {len(clean)} case(s); at least 4 are needed")
    held = sum(1 for case in cases if case.heldout)
    if held != len(cases) // 4:
        problems.append(f"{held} of {len(cases)} cases are held out; a quarter "
                        f"({len(cases) // 4}) is needed")
    for case in cases:
        if (case.kind == "clean") != (case.defect == ""):
            problems.append(f"{case.id}: a clean case has no defect line; every other case has one")
    return problems


def checkers_for(case: Case) -> tuple[str, ...]:
    """A defect case goes to the checker of its kind. A clean case goes to all five."""
    return DEFECT_KINDS if case.kind == "clean" else (case.kind,)


def case_input(case: Case, rules: str) -> str:
    """The one text a checker gets for a case."""
    docs = f"## Docs files\n\n{case.docs.strip()}\n\n" if case.docs.strip() else ""
    return (f"## Spec\n\n{case.spec.strip()}\n\n## Architecture rules\n\n{rules.strip()}\n\n"
            f"{docs}## Change\n\n{case.change.rstrip()}\n")
