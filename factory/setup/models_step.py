"""The set-up stage "Models" (#365): the mode first, then the harness, then only what that mode
needs. See docs/designs/spec-review-on-machine.md, "The models at first set-up".

The mode is a model profile (factory/profiles/<name>.env): its lines go into .factory/config.env
with MODEL_PROFILE. A model the person hosts is written into .factory/local.env (its address and
its names). Frontier and hybrid ask where the spec review runs (#371): an answer other than the
profile's is written with its lines. When the review runs on this machine
(SPEC_REVIEW_WHERE=machine) the checker model is asked too (full local: only a model the person
hosts): its address and name into .factory/local.env, its key (optional, read with
echo off) only into ~/.config/factory/checker-key, then one test call. No key and no address is
ever on a command line, on the screen or in the log.
"""
from __future__ import annotations

import http.client
import os
import shlex
import shutil
import sys
import urllib.error
from collections.abc import Callable
from pathlib import Path

import ai_tool
import checker_model
import codex_model
import compat_scorecard
import config_file
import local_models
import machine_record
import model_profiles
import setups
import tools
from setup import state
from setup.machine import installer_env
from setup.new_project_path import answers, save_answer
from setup.spec_review_step import (
    NAME_QUESTION,
    URL_QUESTION,
    stop_ci_switches,
    url_check,
    url_warning,
)
from setup.stages import Context, Stage, Stopped

TITLE = "Models"
MODE_QUESTION = "How do AI models work in this project?"
MODES = [
    "Frontier only: hosted models (Claude, GPT); the code goes to the model's host",
    "Hybrid: a frontier model plans and reviews, a model you host builds",
    "Full local: only models you host; the code stays on your machines",
]
HARNESS_QUESTION = "The harness (the AI tool):"
# #404: the default harness, and why it is the default (said in the question)
HARNESS_WHY = "The harness (the AI tool; Enter takes {why}):"
WHY_BEFORE = "the one chosen before"
WHY_AI_TOOL = "AI_TOOL in .factory/local.env"
WHY_INSTALLED = "the one ./install.sh set up"
WHY_ON_PATH = "{program}, the only AI tool found on this machine"
PROGRAMS = ("codex", "claude", "qwen", "opencode")     # the AI tools looked for on PATH
# The harness choices of each mode: setup keys of factory/ai-tools/setups.yaml, the first the
# default (the design's table).
HARNESSES = {
    "frontier": ("claude-code", "codex", "opencode-frontier"),
    "hybrid": ("claude-code", "qwen-code"),
    "local": ("qwen-code", "claude-code-local", "opencode", "codex-local"),
}
INSTALL_QUESTION = "{tool} is not installed. Install it now with ./install.sh --setup {key}?"
# The whole gate (`make check`) is not run in the middle of set-up: the first push runs it.
INSTALL = ["./install.sh", "--setup", "{key}", "--no-check"]
NOT_INSTALLED = ("{tool} is not installed. Install it later with ./install.sh --setup {key}, "
                 "then run ./factory-setup --ai again.")
# #383: the sign-in of the person's AI tool (ai_tool.TOOLS), these two Claude Code's own.
# #404: checked with the tool's own status command where it has one; asked only when that says
# no, or when the tool has none.
SIGN_IN_QUESTION = ai_tool.sign_in_question(ai_tool.TOOLS[ai_tool.DEFAULT])
SIGNED_IN = "You are signed in to {tool}."
SIGN_IN_TIMEOUT = 15        # seconds for `claude auth status` / `codex login status`
SIGN_IN_LATER = ai_tool.sign_in_later(ai_tool.TOOLS[ai_tool.DEFAULT])
NEXT_LINE = "make next starts {tool} (AI_TOOL in .factory/local.env)."
HYBRID_LINE = ("make next starts Claude Code: in Hybrid a frontier model plans, through Claude "
               "Code. {tool} is for the sessions you start yourself.")
GATEWAY_LINE = ("make next builds on the model you host through the gateway: start it with make "
                "gateway before make next.")
LOCAL_URL_QUESTION = "The address of the model you host (its OpenAI-style /v1 address)"
CODING_QUESTION = "The name of the coding model at that address"
FAST_QUESTION = "The name of the fast model (the cheaper checks)"
KEEP = " (Enter: keep the one in .factory/local.env)"
CHECKER_QUESTION = "The model that checks (the spec review and drift check on this machine):"
CHECKERS = [
    ("OpenAI (https://api.openai.com/v1)", "https://api.openai.com/v1"),
    ("OpenRouter (https://openrouter.ai/api/v1)", "https://openrouter.ai/api/v1"),
    ("Another address", ""),
]
# Full local (#371): the checker is a model you host too, so no hosted choice is offered.
LOCAL_CHECKER = ("The model that checks is a model you host too (full local): give its "
                 "address, or Enter for the one you host.")
LEAVES_NOTE = ("Note: that address is not on this machine or a private address: the spec "
               "review would send the code there, off your machines.")
USE_ANYWAY = "Use it anyway?"
WHERE_QUESTION = "Where does the spec review (and the weekly drift check) run?"
WHERES = [
    ("In CI, on GitHub (recommended once you have a checker model): its key is a GitHub secret",
     "ci"),
    ("On this machine: make next and make spec-review PR=<n> post it; make drift weekly",
     "machine"),
    ("Nowhere: off for now (./factory-setup --ai turns it on later)", "off"),
]
CRON = ("The weekly drift check on this machine: add this line to your crontab (crontab -e), "
        "every Monday at 04:23:")
CRON_LINE = '    23 4 * * 1  cd {folder} && make drift >> "$HOME/.cache/factory-drift.log" 2>&1'
OWN_ADDRESS = " (Enter: the model you host, LOCAL_BASE_URL)"
OWN_NAME = " (Enter: the coding model you host)"
KEY_QUESTION = "The checker model's key (paste it; it is not shown; Enter for none)"
TEST_PROMPT = "Reply with OK."
TEST_OK = "The checker model answered the test call."
TEST_FAILED = "The test call failed: {problem}."
TRY_AGAIN = "Try again with other checker settings?"
CARRY_ON = "Carry on without the checker? ./factory-setup --ai sets it later"
NO_CHECKER = ("No checker model is set, so the spec review on this machine does not run yet: "
              "./factory-setup --ai sets it later.")
GAVE_UP = ("the checker model did not answer, so set-up stopped here: the checker settings and "
           "the profile were not written")
GAVE_UP_AI = ("the checker model did not answer, so ./factory-setup --ai stopped: the checker "
              "settings and the profile were not written")
SHARED = ("The {profile} profile changes these lines of {config}, the project's settings "
          "shared with everyone who works in it:")
WRITE_QUESTION = "Write them?"
KEPT = "{config} kept; make models PROFILE={profile} applies it later."
OLD_KEY = ("No key given: the key saved before ({file}) is deleted, so it is never sent to "
           "this server.")
KEY_SAVED = "The key is in " + checker_model.KEY_FILE + " (only you can read it)."
CONFIG = model_profiles.CONFIG
LOCAL = Path(local_models.FILE)     # named on the screen; the file is local_models.path_of's
ANSWER = "models"           # the answers file: the profile chosen on this clone
HARNESS_ANSWER = "harness"
# The settings this stage writes (test_settings_named): the AI tool, the model you host and the
# checker into .factory/local.env, the profile's lines into .factory/config.env.
SETTINGS_WRITTEN = (ai_tool.KEY, "LOCAL_BASE_URL", "LOCAL_CODING_MODEL", "LOCAL_FAST_MODEL",
                    codex_model.MODEL_KEY, codex_model.EFFORT_KEY,
                    *checker_model.SETTINGS_READ, *model_profiles.SETTINGS_READ)
# #455: Codex on a hosted model: its model and reasoning level, for this machine.
CODEX_MODEL_QUESTION = "The Codex model make next uses:"
CODEX_EFFORT_QUESTION = "The Codex reasoning level:"
CODEX_LINE = "make next passes Codex: {what} ({where})."


def terminal() -> bool:
    """A person at a terminal; without one (CI) the Codex questions take their defaults.
    Tests replace it."""
    return sys.stdin.isatty()

Which = Callable[[str], str | None]
which: Which = shutil.which      # tests replace it: nothing is looked up or installed there


# --- .factory/local.env: one line each, the other lines kept ------------------------------------


def _local_path(root: Path) -> Path:
    """The file the commands read (local_models.path_of): FACTORY_LOCAL_ENV, else
    .factory/local.env. A problem with it stops the stage."""
    try:
        return local_models.path_of(root, os.environ)
    except local_models.LocalError as error:
        raise Stopped(str(error)) from None


def _local_values(root: Path) -> dict[str, str]:
    try:
        return local_models.read_values(root, os.environ)
    except local_models.LocalError as error:
        raise Stopped(str(error).rstrip(".")) from None


def set_local(root: Path, values: dict[str, str]) -> None:
    """Set each NAME=value in .factory/local.env: the last line of that name changes, a name
    the file lacks is added at the end, every other line stays. Never a key (local_models
    refuses a name that looks like one, and so does this)."""
    for name in values:
        if name.upper().endswith(local_models.SECRET_ENDINGS):
            raise ValueError(f"{name} looks like a key: a key never goes into {LOCAL}")
    path = _local_path(root)
    _local_values(root)         # a file the commands cannot read is never written over
    lines = (path.read_text(encoding="utf-8") if path.is_file() else "").splitlines(keepends=True)
    for name, value in values.items():
        found = [i for i, line in enumerate(lines)
                 if not line.lstrip().startswith("#") and line.partition("=")[0].strip() == name
                 and "=" in line]
        if found:
            ending = "\n" if lines[found[-1]].endswith("\n") else ""
            lines[found[-1]] = f"{name}={value}{ending}"
        else:
            if lines and not lines[-1].endswith("\n"):
                lines[-1] += "\n"
            lines.append(f"{name}={value}\n")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(lines), encoding="utf-8")


# --- the stage ----------------------------------------------------------------------------------


def _config(ctx: Context) -> dict[str, str]:
    path = ctx.root / CONFIG
    if not path.is_file():
        raise Stopped(f"{CONFIG} is missing. Is this a clone of the factory starter?")
    return config_file.read_config(path)


def _remember(ctx: Context, profile: str, config: dict[str, str]) -> None:
    """The values the summary names: the mode, the model that builds, where the review runs."""
    ctx.values["models"] = profile
    ctx.values["next_model"] = config.get(model_profiles.NEXT_KEY, "")
    ctx.values["review_where"] = model_profiles.where(config)
    try:
        ctx.values["ai_tool"] = ai_tool.chosen(ctx.root)
    except ai_tool.ToolError:
        ctx.values["ai_tool"] = ai_tool.DEFAULT


def _done(ctx: Context) -> bool:
    chosen = answers(ctx).get(ANSWER, "")
    config = _config(ctx)
    if chosen and chosen in model_profiles.PROFILES and \
            config.get(model_profiles.PROFILE_KEY) == chosen:
        _remember(ctx, chosen, config)
        return True
    return False


def _program(ctx: Context, key: str) -> tuple[str, str]:
    """(the tool's name for a person, its program): the first word of its `verify` line."""
    setup = setups.load(ctx.root)[key]     # read once already by _harness
    try:
        listed = tools.load_tools(ctx.root / "factory" / "tools.yaml")
        found = next(tool for tool in listed if tool.name == setup.needs)
        return setup.tool, (found.verify.split() or [setup.needs])[0]
    except (StopIteration, ValueError, OSError, tools.ToolsListError):
        return setup.tool, setup.needs


def _listed(root: Path) -> list[dict[str, object]]:
    listed = compat_scorecard.load(root)["setups"]
    return [item for item in listed if isinstance(item, dict)] if isinstance(listed, list) else []


def _first(ctx: Context, keys: list[str], old: str) -> tuple[int, str]:
    """The harness offered first, and why (#404): the one chosen before; else AI_TOOL in
    .factory/local.env (#383); else the setup ./install.sh installed last (the machine record);
    else the one AI tool found on PATH, when exactly one is there; else the mode's first."""
    if old in keys:
        return keys.index(old), WHY_BEFORE
    try:
        tool = ai_tool.local_value(ctx.root)
    except ai_tool.ToolError:
        tool = ""
    if tool:
        found = next((at for at, key in enumerate(keys)
                      if ai_tool.of_setup(ctx.root, key) == tool), None)
        if found is not None:
            return found, WHY_AI_TOOL
    try:
        record = machine_record.load(ctx.root)
    except machine_record.RecordError:
        record = None
    if record is not None and record.setups and record.setups[-1] in keys:
        return keys.index(record.setups[-1]), WHY_INSTALLED
    on_path = [program for program in PROGRAMS if which(program)]
    if len(on_path) == 1:
        found = next((at for at, key in enumerate(keys)
                      if _program(ctx, key)[1] == on_path[0]), None)
        if found is not None:
            return found, WHY_ON_PATH.format(program=on_path[0])
    return 0, ""


def _tool(ctx: Context, profile: str, harness: str) -> ai_tool.Tool:
    """The AI tool make next starts (#383), written as AI_TOOL into .factory/local.env: the
    harness's tool; in Hybrid Claude Code, as its frontier model plans through it."""
    value = ai_tool.DEFAULT if profile == "hybrid" else \
        ai_tool.of_setup(ctx.root, harness) or ai_tool.DEFAULT
    set_local(ctx.root, {ai_tool.KEY: value})
    ctx.values["ai_tool"] = value
    return ai_tool.TOOLS[value]


def _harness(ctx: Context, profile: str) -> tuple[str, bool]:
    """The harness's setup key, and whether ./install.sh ran for it here."""
    try:
        known = setups.load(ctx.root)
    except (ValueError, OSError) as error:
        raise Stopped(f"the harnesses cannot be read: {error}") from None
    keys = [key for key in HARNESSES[profile] if key in known]
    if not keys:
        raise Stopped("no harness of this mode is in factory/ai-tools/setups.yaml.")
    words = {str(item["key"]): str(item.get("model", "")) for item in _listed(ctx.root)}
    labels = [f"{known[key].tool}: {words.get(key, '')}" + (" (recommended)" if number == 0 else "")
              for number, key in enumerate(keys)]
    old = answers(ctx).get(HARNESS_ANSWER, "")
    first, why = _first(ctx, keys, old)
    question = HARNESS_WHY.format(why=why) if why else HARNESS_QUESTION
    key = keys[ctx.ask.choose(question, labels, first)]
    tool, program = _program(ctx, key)
    if which(program) is None:
        if ctx.ask.yes(INSTALL_QUESTION.format(tool=tool, key=key), True):
            command = [word.format(key=key) for word in INSTALL]
            code, _ = ctx.run(command, ctx.root, interactive=True, env=installer_env())
            if code != 0:
                raise Stopped(f"{' '.join(command)} ended with {code}. See {ctx.log}.")
            return key, True
        ctx.say(NOT_INSTALLED.format(tool=tool, key=key))
    return key, False


def _not_empty(answer: str) -> str | None:
    return None if answer.strip() else "Give an answer."


def _local_url_check(keep: bool) -> Callable[[str], str | None]:
    def check(answer: str) -> str | None:
        if not answer.strip():
            return None if keep else "Give the address."
        return local_models.address_problem("The address", answer.strip())
    return check


def _hosted(ctx: Context, installed: bool = False) -> dict[str, str]:
    """The model the person hosts: into .factory/local.env. Enter keeps a value set before; no
    value is shown (an address or a name is never on the screen). `installed`: ./install.sh
    has just asked these (a local setup's own questions), so a value it wrote is not asked
    again."""
    have = _local_values(ctx.root)

    def ask(name: str, question: str, check: Callable[[str], str | None]) -> str:
        keep = bool(have.get(name))
        if keep and installed:
            return have[name]
        answer = ctx.ask.text(question + (KEEP if keep else ""), None, check).strip()
        return answer or have.get(name, "")

    url = ask("LOCAL_BASE_URL", LOCAL_URL_QUESTION,
              _local_url_check(bool(have.get("LOCAL_BASE_URL"))))
    coding = ask("LOCAL_CODING_MODEL", CODING_QUESTION,
                 (lambda a: None) if have.get("LOCAL_CODING_MODEL") else _not_empty)
    fast = ask("LOCAL_FAST_MODEL", FAST_QUESTION,
               (lambda a: None) if have.get("LOCAL_FAST_MODEL") else _not_empty)
    values = {"LOCAL_BASE_URL": url, "LOCAL_CODING_MODEL": coding, "LOCAL_FAST_MODEL": fast}
    set_local(ctx.root, values)
    ctx.say(f"The model you host is in {LOCAL} (LOCAL_BASE_URL, LOCAL_CODING_MODEL, "
            "LOCAL_FAST_MODEL). A key for it goes in the shell (LOCAL_API_KEY), never there.")
    return values


def _hidden(text: str, *values: str) -> str:
    """`text` with none of `values` in it (the key, the address): a server's words may echo them."""
    for value in values:
        if value:
            text = text.replace(value, "<hidden>")
    return text


def _test_call(env: dict[str, str]) -> str | None:
    """None when the model answered; else what went wrong, without the key or the address."""
    url, key = env["CHECKER_MODEL_URL"], env.get("CHECKER_MODEL_KEY", "")
    try:
        checker_model.caller(env)(TEST_PROMPT)
    except checker_model.ModelError as error:
        return _hidden(str(error), key, url)
    except urllib.error.HTTPError as error:
        reason = _hidden(str(error.reason or ""), key, url).strip()
        return f"the server answered HTTP {error.code}" + (f" {reason}" if reason else "")
    except (urllib.error.URLError, OSError):
        return "the server could not be reached (no answer, or the connection was refused)"
    except http.client.HTTPException:
        return "the server's answer was not a usable HTTP answer"
    except ValueError:
        return "the address cannot be used for a call (check its form)"
    return None


def _checker(ctx: Context, own: dict[str, str], again: bool, hosted_only: bool = False) -> bool:
    """The checker model of the review on this machine; asked again until the test call works.
    False: the person carries on without it (set-up only; `again` is ./factory-setup --ai,
    which stops instead). Stopped when the person stops. `hosted_only` (full local): only an
    address the person gives, no OpenAI or OpenRouter, and a note when it leaves the network."""
    own_url = own.get("LOCAL_BASE_URL", "")
    if hosted_only:
        ctx.say(LOCAL_CHECKER)
    while True:
        if hosted_only:
            url = ""
        else:
            default = 2 if own_url else 0
            choice = ctx.ask.choose(CHECKER_QUESTION, [label for label, _ in CHECKERS], default)
            url = CHECKERS[choice][1]
        if not url:
            offer = bool(own_url)

            def check(answer: str, offer: bool = offer) -> str | None:
                return None if offer and not answer.strip() else url_check(answer.strip())
            url = ctx.ask.text(URL_QUESTION + (OWN_ADDRESS if offer else ""), None, check).strip()
            url = url or own_url
        if problem := url_check(url):
            ctx.say(f"That address may not be used: {problem}")
            continue
        if warning := url_warning(url):
            ctx.say(f"Note: {warning}.")
        if hosted_only and checker_model.leaves(url, checker_model._resolve):
            ctx.say(LEAVES_NOTE)
            if not ctx.ask.yes(USE_ANYWAY, False):
                continue        # full local: back to the address question
        offer_name = url == own_url and bool(own.get("LOCAL_CODING_MODEL"))
        name = ctx.ask.text(NAME_QUESTION + (OWN_NAME if offer_name else ""), None,
                            (lambda a: None) if offer_name else _not_empty).strip()
        name = name or own.get("LOCAL_CODING_MODEL", "")
        key = ctx.ask.secret(KEY_QUESTION).strip()
        env = {"CHECKER_MODEL_URL": url, "CHECKER_MODEL_NAME": name, "CHECKER_MODEL_KEY": key}
        problem = _test_call(env)
        if problem is None:
            break
        ctx.say(TEST_FAILED.format(problem=problem))
        if ctx.ask.yes(TRY_AGAIN, True):
            continue
        if again:
            raise Stopped(GAVE_UP_AI)
        if ctx.ask.yes(CARRY_ON, True):
            ctx.say(NO_CHECKER)
            return False
        raise Stopped(GAVE_UP)
    ctx.say(TEST_OK)
    # The key first: a key that cannot be saved (or deleted) stops here, before local.env
    # names the new address, so the old key never sits next to a new address.
    home = Path(ctx.values.get("home") or Path.home())
    path = checker_model.key_path(home)
    try:
        if key:
            checker_model.write_key(home, key)
        elif path.is_symlink() or path.exists():
            path.unlink()
            ctx.say(OLD_KEY.format(file=checker_model.KEY_FILE))
    except (OSError, checker_model.ModelError) as error:
        raise Stopped(f"the key file could not be written: {_hidden(str(error), key)}") from None
    if key:
        ctx.say(KEY_SAVED)
    set_local(ctx.root, {"CHECKER_MODEL_URL": url, "CHECKER_MODEL_NAME": name})
    ctx.say(f"The checker model is in {LOCAL} (CHECKER_MODEL_URL, CHECKER_MODEL_NAME). make "
            "spec-review PR=<n> reviews a pull request; make drift runs the drift check.")
    return True


def _repo(ctx: Context) -> str | None:
    return ctx.values.get("repo") or state.repo_from_origin(ctx.root)


def _shared_ok(ctx: Context, profile: str, chosen: dict[str, str], again: bool) -> bool:
    """The lines of config.env the profile changes (not those it only adds), and a yes: that
    file is the project's, shared with everyone. A line the person chose (`chosen`: where the
    review runs) is listed even when it is new. Nothing to list: no question. A new project
    (`again` false, #404) is the person's own, shared with nobody yet: the lines are listed
    and written with no question."""
    rows = [row for row in model_profiles.differences(ctx.root, profile, chosen)
            if row[1] != model_profiles.NOT_SET or row[0] in chosen]
    if not rows:
        return True
    ctx.say(SHARED.format(profile=profile, config=CONFIG))
    for key, have, wanted in rows:
        ctx.say(f"  {key}: {have or '(empty)'} -> {wanted or '(empty)'}")
    return ctx.ask.yes(WRITE_QUESTION, True) if again else True


def cron_line(root: Path) -> str:
    """CRON_LINE for this project's folder: quoted for the shell, a backslash before each `%`, as
    cron turns a bare `%` into a new line."""
    return CRON_LINE.format(folder=shlex.quote(str(root.resolve())).replace("%", "\\%"))


def _checker_known(ctx: Context) -> bool:
    """A checker model is set: in .factory/local.env (the review on this machine), or the CI
    review was turned on by an earlier run."""
    return bool(_local_values(ctx.root).get("CHECKER_MODEL_URL")) or \
        answers(ctx).get("spec_review") == "yes"


def _where(ctx: Context, old: str, again: bool) -> str:
    """Frontier and hybrid (#371): where the spec review runs, asked once (#404: the stage
    "Spec review in CI" reads this answer). The default: the one set before for --ai or when a
    checker model is set; else off for now."""
    values = [value for _, value in WHERES]
    if not again and not _checker_known(ctx):
        old = "off"
    choice = ctx.ask.choose(WHERE_QUESTION, [label for label, _ in WHERES],
                            values.index(old) if old in values else 0)
    return values[choice]


def _signed_in(ctx: Context, tool: ai_tool.Tool) -> bool:
    """The tool's own check (#404); False when it has none or the check cannot run."""
    # Only the exit code counts: the output (it names the account) is not logged, and a CLI
    # that hangs does not hold set-up up.
    return bool(tool.status) and ctx.run(list(tool.status), ctx.root, quiet=True,
                                         timeout=SIGN_IN_TIMEOUT)[0] == 0


def _sign_in(ctx: Context, tool: ai_tool.Tool) -> None:
    """Signed in: one line. Not (or no check): the instruction on its own line, then the
    question; a yes the check does not confirm counts as later."""
    if _signed_in(ctx, tool):
        ctx.say(SIGNED_IN.format(tool=tool.label))
        return
    ctx.say(ai_tool.sign_in_line(tool))
    if not ctx.ask.yes(ai_tool.sign_in_question(tool), True) or \
            (tool.status and not _signed_in(ctx, tool)):
        ctx.say(ai_tool.sign_in_later(tool))
        ctx.values["sign_in"] = "later"


def _codex(ctx: Context) -> None:
    """#455: the Codex model (from ~/.codex/models_cache.json, the saved one or the one of
    ~/.codex/config.toml first) and the reasoning level (high unless saved), into
    .factory/local.env. No cache: no model question, CODEX_MODEL keeps what it had."""
    have = _local_values(ctx.root)
    saved_model, saved_effort, _ = codex_model.settings(have)
    codex = codex_model.folder(Path(ctx.values["home"]) if ctx.values.get("home") else None)
    models = codex_model.listed(codex)
    model, efforts = saved_model, codex_model.EFFORTS
    if models:
        offered = codex_model.ordered(models, saved_model or codex_model.current(codex)[0])
        at = ctx.ask.choose(CODEX_MODEL_QUESTION, [f"{item.name} ({item.slug})"
                                                   for item in offered], 0) if terminal() else 0
        model, efforts = offered[at].slug, offered[at].efforts
    effort = saved_effort if saved_effort in efforts else \
        codex_model.DEFAULT_EFFORT if codex_model.DEFAULT_EFFORT in efforts else efforts[-1]
    if terminal():
        effort = efforts[ctx.ask.choose(CODEX_EFFORT_QUESTION, list(efforts),
                                        efforts.index(effort))]
    set_local(ctx.root, {codex_model.MODEL_KEY: model, codex_model.EFFORT_KEY: effort})
    ctx.say(CODEX_LINE.format(what=codex_model.describe(model, effort), where=codex_model.WHERE))


def _do(ctx: Context, again: bool = False) -> None:
    config = _config(ctx)
    old_where = model_profiles.where(config)
    before = answers(ctx).get(ANSWER) or config.get(model_profiles.PROFILE_KEY, "")
    default = model_profiles.PROFILES.index(before) if before in model_profiles.PROFILES else 0
    profile = model_profiles.PROFILES[ctx.ask.choose(MODE_QUESTION, MODES, default)]
    wanted = model_profiles.load(profile, ctx.root)
    harness, installed = _harness(ctx, profile)
    tool = _tool(ctx, profile, harness)
    if profile in ("frontier", "hybrid"):       # a hosted model: make next needs the sign-in
        _sign_in(ctx, tool)
    if tool.value == "codex" and profile != "local":
        _codex(ctx)
    own = _hosted(ctx, installed) if profile in ("hybrid", "local") else {}
    new_where = model_profiles.where(wanted)
    if profile != "local":
        new_where = _where(ctx, old_where, again)
    chosen = {} if new_where == model_profiles.where(wanted) else \
        {model_profiles.WHERE_KEY: new_where}
    if new_where == "machine":
        _checker(ctx, own, again, hosted_only=profile == "local")
    if not _shared_ok(ctx, profile, chosen, again):
        ctx.say(KEPT.format(config=CONFIG, profile=profile))
        return
    changed = model_profiles.apply(ctx.root, profile, chosen)
    save_answer(ctx, ANSWER, profile)
    save_answer(ctx, HARNESS_ANSWER, harness)
    if new_where == "ci" and answers(ctx).get("spec_review") == "no":
        save_answer(ctx, "spec_review", "")     # #404: CI chosen now; the older no is replaced
    ctx.say(f"The {profile} profile is in {CONFIG}" +
            (f" ({len(changed)} lines written; make models lists them)." if changed
             else " (nothing to change)."))
    chosen_tool = ai_tool.of_setup(ctx.root, harness)
    if tool.value != chosen_tool and chosen_tool in ai_tool.TOOLS:
        ctx.say(HYBRID_LINE.format(tool=ai_tool.TOOLS[chosen_tool].label))
    else:
        ctx.say(NEXT_LINE.format(tool=tool.label))
    # The gateway is Claude Code's way to the model you host; the other tools reach it by
    # their own settings.
    if wanted.get(model_profiles.NEXT_KEY) in local_models.ROLES and \
            tool.value == ai_tool.DEFAULT:
        ctx.say(GATEWAY_LINE)
    if new_where == "machine":
        ctx.say(CRON)
        ctx.say(cron_line(ctx.root))
    repo = _repo(ctx)
    if repo and new_where != "ci":
        stop_ci_switches(ctx, repo)
    elif repo and old_where != new_where:
        for line in model_profiles.owner_lines(old_where, new_where):
            ctx.say(line)
    _remember(ctx, profile, _config(ctx))


def models_stage(again: bool = False) -> Stage:
    """The stage of the new-project path; `again` (./factory-setup --ai) asks every time."""
    return Stage(TITLE, (lambda ctx: False) if again else _done,
                 lambda ctx: _do(ctx, again))
