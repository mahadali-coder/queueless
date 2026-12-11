"""Path 1, the local part: name the project, reset the starter, and fill in what is the
project's own (README, production kit; owners and licence once the repository's owner is known,
see `owner_stages`). Nothing is committed here. A project has no step ID (issue #333): no
question asks for one and no step file is written. Set-up asks only what the person must decide
(#404): the rest are defaults, each said in one line and listed in the summary."""
from __future__ import annotations

import contextlib
import datetime
import re
import shutil
from pathlib import Path

import new_project
from child_env import child_env
from setup import state
from setup.run import open_log
from setup.stages import Context, Stage, Stopped
from setup.starter_text import (
    HANDLE,
    drop_part,
    get_setting,
    licence_all_rights_reserved,
    readme_stub,
    set_codeowners,
    set_service_owner_table,
    set_service_owners,
    set_setting,
)

CODEOWNERS = "CODEOWNERS"
SERVICE_FILE = new_project.SERVICE_FILE
SERVICE_TABLE = "deploy/README.md"
NOTICE = "No licence is granted yet"
STEP_FORM = re.compile(r"P(\d+)-S\d+[a-z]?")
STEP_TITLE = "Start {name} from the factory starter"     # the first commit's title
ANSWERS_FILE = "factory-setup-answers"
ALREADY_RENAMED = ("This clone already holds the project {name} (backend/pyproject.toml is "
                   "renamed). There is nothing to reset.")
UNDO_WARNING = "This throws away every change that is not committed."
KEPT_EXAMPLE = ("The example module stays as a reference for your first feature: make "
                "remove-example removes it.")
OWNERS_QUESTION = "Who owns the project's files (CODEOWNERS)? A GitHub login or team"
OWNERS_LINE = "CODEOWNERS: {handle}, your own login. To change it, edit CODEOWNERS."
LICENCE_LINE = ("LICENSE: Copyright {year} {holder}. All rights reserved. To grant a licence "
                "or change the holder, edit LICENSE.")
KIT_QUESTION = ("Will you deploy this app to a server you run? (the Docker, deploy and "
                "monitoring files)")
CHECKS_ONCE = "The checks run once, at the first push."
HISTORY = "history"          # the answer: fresh (the default) or kept (--keep-history)
STEP_INDEX = "progress/step-index.txt"
FLAG_TOO_LATE = ("This project was started with a fresh history; --keep-history changes nothing "
                 "now.")


# --- shared readers (the first-push stages use `committed` too)

def _git(ctx: Context, *args: str) -> tuple[int, str]:
    return ctx.run(["git", *args], ctx.root)


def committed(ctx: Context) -> bool:
    """True once the project's first commit is in HEAD's history (see `state.first_commit`),
    also after later commits, a merge, or in a teammate's clone."""
    return state.first_commit(ctx.root) is not None


def _read(ctx: Context, relative: str) -> str:
    try:
        return (ctx.root / relative).read_text(encoding="utf-8")
    except OSError:
        raise Stopped(f"{relative} cannot be read. Is this a clone of the factory starter?"
                      ) from None


def _write(ctx: Context, relative: str, text: str) -> None:
    (ctx.root / relative).write_text(text, encoding="utf-8")


def _gh_user(ctx: Context, field: str) -> str:
    code, text = ctx.run(["gh", "api", "user", "-q", f".{field}"], ctx.root)
    return text.strip() if code == 0 else ""


def _login(ctx: Context) -> str:
    if not ctx.values.get("login"):
        login = _gh_user(ctx, "login")
        if not login:
            raise Stopped(f"your GitHub login could not be read. See {ctx.log}.")
        ctx.values["login"] = login
    return ctx.values["login"]


def _name(ctx: Context) -> str:
    name = ctx.values.get("name") or state.project_name(ctx.root)
    if not name:
        raise Stopped("the project has no name yet.")
    return name


def _answers_path(ctx: Context) -> Path | None:
    """The answers kept between runs: a file inside the git folder, so it is never tracked."""
    code, text = _git(ctx, "rev-parse", "--git-dir")
    return (ctx.root / text.strip() / ANSWERS_FILE) if code == 0 and text.strip() else None


def answers(ctx: Context) -> dict[str, str]:
    path = _answers_path(ctx)
    if path is None or not path.is_file():
        return {}
    found = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        key, sep, value = line.partition("=")
        if sep:
            found[key.strip()] = value.strip()
    return found


def save_answer(ctx: Context, key: str, value: str) -> None:
    path = _answers_path(ctx)
    if path is None:
        raise Stopped("the git folder of this project cannot be found.")
    kept = {**answers(ctx), key: value}
    path.write_text("".join(f"{k}={v}\n" for k, v in kept.items()), encoding="utf-8")


def history(ctx: Context) -> str:
    """`fresh`: the first commit starts a new history of its own (the default). `kept`: it sits
    on top of the starter's history (`--keep-history`). The answer saved at the reset wins, so
    a later run never changes it; with no answer, a first commit already made says which (a
    root commit is fresh), else the flag."""
    saved = ctx.values.get(HISTORY) or answers(ctx).get(HISTORY)
    if saved in ("fresh", "kept"):
        if saved == "fresh" and ctx.values.get("keep_history") and \
                not ctx.values.get("history_said"):
            ctx.values["history_said"] = "1"
            ctx.say(FLAG_TOO_LATE)
        mode = saved
    else:
        first = state.first_commit(ctx.root)
        if first is not None:
            mode = "fresh" if state.is_root_commit(ctx.root, first) else "kept"
        else:
            mode = "kept" if ctx.values.get("keep_history") else "fresh"
    ctx.values[HISTORY] = mode
    return mode


# --- 1. Project name

def _name_check(answer: str) -> str | None:
    return (new_project.name_problems(answer) or [None])[0]


def _name_done(ctx: Context) -> bool:
    name = state.project_name(ctx.root)
    if name:
        ctx.values["name"] = name
    return name is not None


def _name_do(given: str | None):
    def do(ctx: Context) -> None:
        if given is not None:
            problem = _name_check(given)
            if problem is None:
                ctx.values["name"] = given
                ctx.say(f"The project's name: {given}")
                return
            ctx.say(problem)
        ctx.values["name"] = ctx.ask.text(
            "The project's name (3 to 40 letters a-z, digits and '-', like my-shop)", None,
            _name_check)
    return do


# --- 2. Reset the starter

def _kept(ctx: Context) -> bool:
    """The example module stays: the answer saved, or (no answer, a reset made by hand with
    KEEP_EXAMPLES=1) a renamed project that still has a manifest; the reset's step 1 deletes
    them all before step 3 renames."""
    saved = ctx.values.get("keep_example") or answers(ctx).get("keep_example")
    kept = saved == "yes" if saved else (state.project_name(ctx.root) is not None and
                                         bool(list(ctx.root.glob("examples/*/manifest.yaml"))))
    if kept:
        ctx.values["keep_example"] = "yes"
    return kept


def _reset_marks(ctx: Context, name: str) -> list[bool]:
    """What the reset leaves. Without the example kept, four marks; with it kept, the second
    one ("no manifest") is left out: it holds from the start."""
    root = ctx.root
    try:
        package = (root / "frontend/package.json").read_text(encoding="utf-8")
    except OSError:
        package = ""
    try:
        changelog = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    except OSError:
        changelog = ""
    marks = [
        state.project_name(root) is not None,
        not list(root.glob("examples/*/manifest.yaml")),
        f'"name": "{name}-frontend"' in package,
        (f"- The project {name} was started from the factory starter." in changelog.splitlines()
         and not new_project.entry_files(root)),
    ]
    return [marks[0], *marks[2:]] if _kept(ctx) else marks


def _reset_done(ctx: Context) -> bool:
    """Every mark, or the first commit made (later work may add changelog entries). Some but
    not all: the reset stopped halfway, and `_reset_do` says so."""
    _kept(ctx)
    history(ctx)            # read once per run; a flag that comes too late is named here
    return committed(ctx) or all(_reset_marks(ctx, _name(ctx)))


def _reset_do(ctx: Context) -> None:
    renamed = state.head_project_name(ctx.root)
    if renamed is not None:
        raise Stopped(ALREADY_RENAMED.format(name=renamed))
    name = _name(ctx)
    if any(_reset_marks(ctx, name)):
        raise Stopped(f"The reset stopped halfway. Run: {new_project.UNDO}, then "
                      f"./factory-setup again. {UNDO_WARNING}")
    code, changed = _git(ctx, "status", "--porcelain", "--untracked-files=all")
    if code != 0 or changed.strip():
        first = changed.splitlines()[0][3:] if changed.strip() else "git status failed"
        raise Stopped(f"the tree has changes before the reset (first: {first}). If an earlier "
                      f"reset left them, run: {new_project.UNDO}, then ./factory-setup again. "
                      f"{UNDO_WARNING}")
    # #404: the example module is kept (a default, said in one line); an answer saved by an
    # older set-up still counts.
    keep = answers(ctx).get("keep_example", "yes") == "yes"
    save_answer(ctx, "keep_example", "yes" if keep else "no")
    save_answer(ctx, HISTORY, history(ctx))
    if keep:
        ctx.values["keep_example"] = "yes"
    ctx.say(f"Resetting the starter: the project becomes {name}.")
    if keep:
        ctx.say(KEPT_EXAMPLE)
    ctx.say(CHECKS_ONCE)

    env = child_env(also_drop=("NAME",))    # as new_project.subprocess_call gives it

    def call(command: list[str], cwd: Path) -> int:
        return ctx.run(command, cwd, env=env)[0]

    with open_log(ctx.log) as handle, contextlib.redirect_stdout(handle):
        # One gate, not two: the first push's gate (make check before the push) checks them.
        code = new_project.run(ctx.root, name, check=False, call=call, keep_examples=keep)
    if code != 0:
        raise Stopped(f"the reset did not finish. What it did and why it stopped are in "
                      f"{ctx.log}. To undo: {new_project.UNDO}. {UNDO_WARNING}")
    if history(ctx) == "fresh":
        keep_own_steps(ctx, "")         # the starter's steps leave with its history


# --- 3. Owners

def _first_owner(ctx: Context) -> str | None:
    for line in _read(ctx, CODEOWNERS).splitlines():
        if line.strip() and not line.lstrip().startswith("#"):
            found = HANDLE.search(line)
            if found:
                return found.group(0)
    return None


def _owners_done(ctx: Context) -> bool:
    if not get_setting(_read(ctx, new_project.CONFIG), "QUEUE_APPROVERS"):
        return False
    owner = _first_owner(ctx)
    if owner:
        ctx.values["owner_handle"] = owner
    return True


def _handle_check(answer: str) -> str | None:
    return None if HANDLE.fullmatch(answer) else \
        "Please type a GitHub login or team with its @, like @ada or @acme/team."


def _organisation(ctx: Context) -> str | None:
    """The organisation that owns the project's repository; None on a personal account."""
    # The GitHub stages import this module, so this import waits until it is needed.
    from setup.github_steps import _owner_type, _repo
    repo = _repo(ctx)
    return repo.split("/")[0] if _owner_type(ctx, repo) == "Organization" else None


def _owners_do(ctx: Context) -> None:
    """A personal account: the person's own login, said in one line. An organisation: asked,
    as a team may own the files."""
    login = _login(ctx)
    if _organisation(ctx):
        handle = ctx.ask.text(OWNERS_QUESTION, f"@{login}", _handle_check)
    else:
        handle = f"@{login}"
        ctx.say(OWNERS_LINE.format(handle=handle))
        ctx.values["owners_default"] = "yes"
    _write(ctx, CODEOWNERS, set_codeowners(_read(ctx, CODEOWNERS), handle))
    try:
        if (ctx.root / SERVICE_FILE).exists():
            _write(ctx, SERVICE_FILE, set_service_owners(_read(ctx, SERVICE_FILE), handle))
        if (ctx.root / SERVICE_TABLE).exists():
            _write(ctx, SERVICE_TABLE,
                   set_service_owner_table(_read(ctx, SERVICE_TABLE), handle))
        config = _read(ctx, new_project.CONFIG)
        _write(ctx, new_project.CONFIG, set_setting(config, "QUEUE_APPROVERS", login))
    except ValueError as problem:
        raise Stopped(str(problem)) from None
    ctx.values["owner_handle"] = handle


# --- 4. README and docs

def _project_docs(ctx: Context) -> str:
    """#363: the project's own docs for DOCS_PATHS: its README and the files from
    docs/template. The starter's docs/guides describe the factory, not the product, and are
    far too large for the spec review."""
    names = sorted(t.name for t in (ctx.root / "docs/template").glob("*.md"))
    return " ".join(["README.md", *(f"docs/{name}" for name in names)])


def _docs_paths_set(ctx: Context) -> bool:
    current = get_setting(_read(ctx, new_project.CONFIG), "DOCS_PATHS")
    return current is None or current == _project_docs(ctx)


def _readme_done(ctx: Context) -> bool:
    readme = ctx.root / "README.md"
    return committed(ctx) or (readme.is_file() and _docs_paths_set(ctx)
                              and readme.read_text(encoding="utf-8") == readme_stub(_name(ctx)))


def _readme_do(ctx: Context) -> None:
    _write(ctx, "README.md", readme_stub(_name(ctx)))
    for template in sorted((ctx.root / "docs/template").glob("*.md")):
        target = ctx.root / "docs" / template.name
        if not target.exists():
            shutil.copyfile(template, target)
            ctx.say(f"  docs/{template.name}: from the template, to fill in")
    config = _read(ctx, new_project.CONFIG)
    if get_setting(config, "DOCS_PATHS") is not None:
        docs = _project_docs(ctx)
        _write(ctx, new_project.CONFIG, set_setting(config, "DOCS_PATHS", docs))
        ctx.say(f"  DOCS_PATHS={docs}: the docs the spec review checks")


# --- 5. Licence

def _licence_done(ctx: Context) -> bool:
    if answers(ctx).get("licence") == "later":
        ctx.values["licence"] = "later"
    if ctx.values.get("licence") == "later" or committed(ctx):
        return True
    licence = ctx.root / "LICENSE"
    return licence.is_file() and NOTICE not in licence.read_text(encoding="utf-8")


def _holder(ctx: Context) -> str:
    """The copyright holder: the organisation's name for an organisation's repository (its
    login when it has none); on a personal account the git user name, else the GitHub name,
    else the login."""
    org = _organisation(ctx)
    if org:
        code, text = ctx.run(["gh", "api", f"orgs/{org}", "-q", ".name"], ctx.root)
        return text.strip() if code == 0 and text.strip() else org
    code, text = _git(ctx, "config", "user.name")
    return (text.strip() if code == 0 else "") or _gh_user(ctx, "name") or _login(ctx)


def _licence_do(ctx: Context) -> None:
    """#404: no question. All rights reserved, in the holder's name; one line says how to
    change it."""
    holder, year = " ".join(_holder(ctx).split()), datetime.date.today().year
    _write(ctx, "LICENSE", licence_all_rights_reserved(holder, year))
    ctx.values["licence_holder"] = holder
    ctx.say(LICENCE_LINE.format(year=year, holder=holder))


# --- 6. Production kit

def _kit_done(ctx: Context) -> bool:
    if answers(ctx).get("keep_kit"):
        ctx.values["keep_kit"] = "yes"
    if ctx.values.get("keep_kit") or committed(ctx):
        return True
    parts = get_setting(_read(ctx, new_project.CONFIG), "PRODUCT_PARTS") or ""
    return "deploy" not in parts.split()


def _kit_do(ctx: Context) -> None:
    if ctx.ask.yes(KIT_QUESTION, False):
        ctx.values["keep_kit"] = "yes"
        save_answer(ctx, "keep_kit", "yes")
        return
    try:
        config = drop_part(_read(ctx, new_project.CONFIG), "deploy")
    except ValueError as problem:
        raise Stopped(str(problem)) from None
    _write(ctx, new_project.CONFIG, config)
    ctx.say("The production kit is left out of the checks (PRODUCT_PARTS). deploy/ stays, to "
            "add later.")


# 7. (No folder stage: REPORT_DIR and LOG_ARCHIVE_DIR live in a tracked file and are not
# expanded, so a value would be one person's home path. The summary names them instead.)

# --- the starter's steps on a fresh history

def _starter_step_files(ctx: Context) -> set[str]:
    """The step IDs with a file at the starter's main (or in this folder, with no main)."""
    base = state.base_ref(ctx.root)
    if base is None:
        folder = ctx.root / "progress/steps"
        return {path.stem for path in folder.glob("*.md")
                if STEP_FORM.fullmatch(path.stem)} if folder.is_dir() else set()
    return state.step_files_at(ctx.root, base)


def fresh_step_index(text: str) -> str:
    """The step list of a fresh history: the starter's IDs and the line above them go (their
    commits are not in this history); the other lines stay."""
    marks = (new_project.STARTER_STEPS_MARK, *new_project.OLD_STARTER_STEPS_MARKS)
    return "".join(line for line in text.splitlines(keepends=True)
                   if line.strip() not in marks and not STEP_FORM.fullmatch(line.strip()))


def own_steps_leaving(ctx: Context, step: str) -> set[str]:
    """The files keep_own_steps would delete: the starter's step files still here, and the step
    list when nothing of the project's own is left in it."""
    leaving = {f"progress/steps/{stem}.md" for stem in _starter_step_files(ctx) - {step}
               if (ctx.root / "progress/steps" / f"{stem}.md").is_file()}
    index = ctx.root / STEP_INDEX
    if index.is_file() and not fresh_step_index(index.read_text(encoding="utf-8")).strip():
        leaving.add(STEP_INDEX)
    return leaving


def keep_own_steps(ctx: Context, step: str) -> None:
    """With a fresh history, progress/ keeps only the project's own steps: the starter's IDs
    leave the step list (the list goes when nothing else is in it; the step files are enough)
    and its step files go. Running it again changes nothing."""
    for path in sorted(own_steps_leaving(ctx, step)):
        (ctx.root / path).unlink(missing_ok=True)
    index = ctx.root / STEP_INDEX
    if index.is_file():
        text = index.read_text(encoding="utf-8")
        if fresh_step_index(text) != text:
            index.write_text(fresh_step_index(text), encoding="utf-8")


def new_project_stages(name: str | None) -> list[Stage]:
    from setup.models_step import models_stage  # it reads the answers file of this module
    return [
        Stage("Project name", _name_done, _name_do(name)),
        Stage("Reset the starter", _reset_done, _reset_do),
        Stage("README and docs", _readme_done, _readme_do),
        Stage("Production kit", _kit_done, _kit_do),
        models_stage(),
    ]


def owner_stages() -> list[Stage]:
    """Owners and licence: their defaults depend on who owns the repository (a personal account
    or an organisation), so they run right after the GitHub repository stage (#404)."""
    return [
        Stage("Owners", _owners_done, _owners_do),
        Stage("Licence", _licence_done, _licence_do),
    ]
