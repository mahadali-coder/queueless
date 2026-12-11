"""The second reviewer: what a reviewer driver is, where it is found, and who sat in which seat.

A driver is a short file next to a tool's other files in factory/ai-tools/<tool>/. It knows one
thing: how to start that tool without a person, read-only, with a prompt, and how to find the
answer. Everything else is the core's (cross_check.py): the message, the time limit, the second
try, the check of the answer. A driver never starts a program itself: the core does, through
one function (`start`), so a test can put its own in that place.
"""
from __future__ import annotations

import importlib.util
import os
import re
import signal
import subprocess
import sys
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass
from pathlib import Path

import local_models
import setups
from setups import Setup

FACTORY = Path(__file__).resolve().parents[2]
# The driver of each AI tool, by the tool's name in factory/tools.yaml (`needs` of a setup).
FILES = {"codex": "codex/cx_review.py", "claude-code": "claude-code/cc_review.py",
         "qwen-code": "qwen-code/qc_review.py"}
DEFAULT_ROLE = "coding"         # the local model a local reviewer uses when none is named
MODEL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]*")

DIFFERENT = "Cross-check by a different model family."
OTHER_MODEL = ("Second look by the same family, on another model. Models of one family tend "
               "to miss the same things.")
SAME_MODEL = "Second look by the same model in a fresh session."


class NotReady(Exception):
    """The review cannot run on this machine now. The text is one sentence for a person."""


class Broken(Exception):
    """A setting is wrong. The text is one sentence for a person; it never repeats a value."""


@dataclass(frozen=True)
class Done:
    """How one program ended."""
    code: int | None        # None: it did not end in time and was stopped
    out: str
    err: str


# (the command, the folder to start it in, its variables, seconds allowed) -> how it ended
Start = Callable[[list[str], Path, Mapping[str, str], float], Done]


@dataclass(frozen=True)
class Call:
    """One question to a reviewer."""
    checker: str            # spec | security | test | architecture | document
    level: str              # the level its prompt file names: strongest | mid
    body: str               # the checker's prompt, unchanged
    rest: str               # which files to read, and what to judge
    # The folder the tool starts in. A review: a throwaway copy of the repository, tracked
    # files only, with those files in a folder of their own. The scorecard: a throwaway
    # folder that holds only those files. A driver may write the tool's own files into it.
    work: Path
    answer_file: Path       # outside `work`: a place for a tool that writes its answer to a file

    @property
    def prompt(self) -> str:
        """The whole question as one text, for a tool that takes one."""
        return f"{self.body.rstrip()}\n\n{self.rest}\n"


def _nothing(call: Call) -> None:
    return None


def _as_the_person(environ: Mapping[str, str], call: Call) -> dict[str, str]:
    # PWD is not passed on: a tool that trusts it over its real folder would look at the
    # repository, not at the folder it was started in.
    return {name: value for name, value in environ.items() if name != "PWD"}


def _always(start: Start, environ: Mapping[str, str]) -> str | None:
    return None


@dataclass(frozen=True)
class Reviewer:
    """One tool that can read and answer. Made by the function `reviewer` of a driver file."""
    key: str                                        # the setup key
    label: str                                      # the tool's name for a person
    binary: str                                     # the program that must be on the path
    sign_in: str                                    # what a person types to sign in
    command: Callable[[Call], list[str]]            # must hold the tool's read-only flag
    read_answer: Callable[[Call, Done], str]        # the answer as text; "" when there is none
    # The variables of the tool's process. The default: those of the person, as by hand.
    environment: Callable[[Mapping[str, str], Call], dict[str, str]] = _as_the_person
    # Files the tool needs in the work folder. That folder may hold files of the repository
    # with the same names: the driver's own must win.
    set_up: Callable[[Call], None] = _nothing
    # Why the tool cannot answer now, or None. The default cannot tell, and says None.
    ready: Callable[[Start, Mapping[str, str]], str | None] = _always
    # Why the tool's read-only mode cannot be trusted now, or None (issue #435). `validate.sh
    # ask` runs it before it asks. The default cannot tell, and says None.
    isolated: Callable[[Start, Mapping[str, str]], str | None] = _always


def write_own(path: Path, text: str) -> None:
    """Write a driver's own file into the work folder, in place of what is there.

    The folder may be a copy of a repository that has this file, or a link with this name.
    A link is removed and never written through.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        path.unlink()
    path.write_text(text, encoding="utf-8")


def _end(process: subprocess.Popen[str]) -> None:
    """Stop the program and every program it started."""
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except (OSError, PermissionError):
        process.kill()


def start(argv: list[str], cwd: Path, env: Mapping[str, str], limit: float) -> Done:
    """Start one program and wait for it, for `limit` seconds at most.

    It gets nothing to read, so it cannot wait for a person. It runs in a process group of
    its own, so that a stop also ends what it started.
    """
    try:
        process = subprocess.Popen(argv, cwd=cwd, env=dict(env), stdin=subprocess.DEVNULL,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                   errors="replace", start_new_session=True)
    except OSError as error:
        return Done(127, "", f"{argv[0]} could not start: {type(error).__name__}")
    try:
        out, err = process.communicate(timeout=limit)
    except subprocess.TimeoutExpired:
        _end(process)
        out, err = process.communicate()
        return Done(None, out or "", err or "")
    except BaseException:
        _end(process)       # Ctrl-C: the program is in its own group and would go on alone
        raise
    return Done(process.returncode, out, err)


def load(setup: Setup, model: str, root: Path, environ: Mapping[str, str],
         factory: Path = FACTORY) -> Reviewer:
    """The reviewer of this setup, from the driver file of its tool.

    `model` is what `model_setting` gave. Raises Broken (a wrong setting) or NotReady.
    """
    name = FILES.get(setup.needs)
    if not setup.reviews or name is None:
        raise Broken(f"the setup `{setup.key}` has no reviewer driver. The setups that can "
                     "review have `reviews: true` in factory/ai-tools/setups.yaml.")
    path = factory / "factory" / "ai-tools" / name
    if not path.is_file():
        raise NotReady(f"the reviewer driver of `{setup.key}` is not in this copy of the "
                       f"factory: factory/ai-tools/{name}")
    if str(path.parent) not in sys.path:
        sys.path.insert(0, str(path.parent))    # a driver imports the tool's other files
    spec = importlib.util.spec_from_file_location(path.stem, path)
    if spec is None or spec.loader is None:
        raise NotReady(f"factory/ai-tools/{name} cannot be loaded.")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.reviewer(setup, model, root, environ)


def model_setting(setup: Setup, value: str) -> str:
    """What SECOND_REVIEWER_MODEL means for this setup.

    A hosted setup: any model name of that tool, or "" for the tool's own choice. A local
    setup: a role, `coding` or `fast`. The settings file is committed, and a local model's
    name is never written into a committed file.
    """
    value = value.strip()
    if not setup.local:
        if value and not MODEL_NAME.fullmatch(value):
            raise Broken("SECOND_REVIEWER_MODEL is not a model name: use letters, digits, "
                         "and . _ : / -")
        return value
    if not value:
        return DEFAULT_ROLE
    if value not in local_models.ROLES:
        raise Broken(f"for the local setup `{setup.key}`, SECOND_REVIEWER_MODEL is one of: "
                     f"{', '.join(local_models.ROLES)}. It names a role, never a model: the "
                     f"model's name stays in {local_models.FILE}.")
    return value


@dataclass(frozen=True)
class Seat:
    """Who reviewed. `family` is only compared; it is never printed."""
    setup: str          # the setup key
    tool: str           # "Codex"
    local: bool         # a model the team serves itself
    family: str         # for a local setup: the team's own word for the family, or `local`
    model: str          # hosted: the model that was named, or "". Local: the role


def family_of(setup: Setup, config: Mapping[str, str], local: local_models.Local | None,
              role: str = DEFAULT_ROLE) -> str:
    """The family a seat is compared by. `by-model` (opencode-frontier): the provider word of
    OPENCODE_MODEL in .factory/config.env, never `by-model` itself. A local setup: the family
    of `role`'s model on this machine, or `local`. Any other: the family of the list."""
    if setup.family == setups.BY_MODEL:
        found = setups.PROVIDER_MODEL.fullmatch(config.get(setups.MODEL_VARIABLE, "").strip())
        if not found:
            raise Broken(f"{setups.MODEL_VARIABLE} is empty: the family of {setup.key} is not "
                         "known")
        return found.group(1)
    if not setup.local:
        return setup.family
    return local_models.FAMILY if local is None else local.family_of(role)


def seat(setup: Setup, model: str, local: local_models.Local | None,
         config: Mapping[str, str] | None = None) -> Seat:
    """The seat of a setup. `local`: the values of this machine, or None when there are none.
    `config`: the values of .factory/config.env (a `by-model` setup needs OPENCODE_MODEL)."""
    config = {} if config is None else config
    if not setup.local:
        family = family_of(setup, config, local)
        if setup.family == setups.BY_MODEL and not model:
            model = config[setups.MODEL_VARIABLE].strip()   # family_of checked its form
        return Seat(setup.key, setup.tool, False, family, model)
    role = model or DEFAULT_ROLE
    if local is not None and local.model(role) == local.coding:
        role = DEFAULT_ROLE                 # one model does both jobs: it is the same seat
    return Seat(setup.key, setup.tool, True, family_of(setup, config, local, role), role)


def project_config(root: Path) -> dict[str, str]:
    """The values of the project's .factory/config.env, or none when it cannot be read."""
    import check  # here: check is large, and only a `by-model` seat needs the file
    try:
        return check.read_config(root / ".factory" / "config.env")
    except (OSError, UnicodeDecodeError):
        return {}


def local_values(root: Path) -> local_models.Local | None:
    """The values of this machine about local models, or None when there are none to use."""
    try:
        return local_models.load(root)
    except local_models.LocalError:
        return None


def first_seat(info: object, root: Path, factory: Path = FACTORY) -> Seat | None:
    """Who made the first review, by what `validate.sh prepare` wrote down (`first_setup`).

    A key that is no setup of the list (an older record) counts as the default setup. None
    when the list of setups cannot be read.
    """
    try:
        listed = setups.load(factory)
    except (OSError, ValueError):
        return None
    key = info.get("first_setup") if isinstance(info, dict) else None
    setup = listed.get(key if isinstance(key, str) else "") or listed.get(setups.DEFAULT)
    if setup is None:
        return None
    try:
        return seat(setup, "", local_values(root), project_config(root))
    except Broken:
        return None         # OPENCODE_MODEL is not set: the family is not known


def describe(who: Seat) -> str:
    """One line for the report. For a local seat: the role, never the model's name."""
    if who.local:
        return f"{who.tool}, local {who.model} model (`{who.setup}`)"
    named = f", {who.model}" if who.model else ""
    return f"{who.tool}, frontier model{named} (`{who.setup}`)"


def relation(first: Seat, second: Seat) -> str:
    """What kind of second opinion it was: one of the three lines of the spec."""
    if first.family != second.family:
        return DIFFERENT
    return SAME_MODEL if first.model == second.model else OTHER_MODEL


def seat_data(who: Seat) -> dict[str, object]:
    return asdict(who)


def seat_from(data: object) -> Seat | None:
    """A seat read back from a file, or None when it is not one."""
    if not isinstance(data, dict) or set(data) != {"setup", "tool", "local", "family", "model"}:
        return None
    texts = [data[name] for name in ("setup", "tool", "family", "model")]
    if not all(isinstance(text, str) for text in texts) or not isinstance(data["local"], bool):
        return None
    return Seat(data["setup"], data["tool"], data["local"], data["family"], data["model"])
