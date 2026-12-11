"""Path 1, the last part: check the step list, make the first commit (the root of a fresh
history, or on top of the starter's with --keep-history), push it to the new repository's
empty `main`, watch the first CI run, and sum up."""
from __future__ import annotations

import json
import re
import tempfile
import time
from pathlib import Path

import check
import install_record
import manifest as mf
import new_project
import progress_check
from child_env import child_env
from setup import fresh_history, new_advisory, state, summary
from setup.github_steps import _repo, _say_line
from setup.new_project_path import (
    STEP_TITLE,
    _name,
    committed,
    history,
    keep_own_steps,
    own_steps_leaving,
)
from setup.stages import Context, Stage, Stopped
from setup.summary import DOCS, summary_lines

STEP_INDEX = "progress/step-index.txt"
NO_STEP_IDS = ("The starter's step IDs are gone from progress/step-index.txt, so the first CI "
               "run would fail. Restore it: git checkout starter/main -- "
               "progress/step-index.txt, then run ./factory-setup again.")
REMOTE_MAIN = "origin already has a main branch; factory-setup never pushes to an existing main."
WORKFLOW = "factory-check.yml"
POLL_SECONDS = 10
POLL_LIMIT_SECONDS = 180
SLEEP = time.sleep          # tests wait no time
SHOWN = 20
FIRST_RUN_NOTE = ("This was the first whole-history check of a kept history on GitHub; keep "
                  "this link for issue #291.")
ADMIN = ("an admin of the repository (on an organization, an owner of it) can change this "
         "under Settings > Actions > General")
USES = re.compile(r"^\s*-?\s*uses:\s*['\"]?([\w.-]+)/", flags=re.M)
# The gate's step lines (check.py): "start    <step>" as a step starts (FACTORY_PROGRESS=1),
# "running  <step> (<m> min <s> s): ..." at most every 30 s while it runs (#386), and
# "<result> <step> (<n> ms)" at the end. Only these reach the screen; the rest goes to the log.
# The gate's one line on which factory tests a first push runs (#382) shows too.
GATE_LINES = (r"(start|pass|fail|skipped|not run) +[\w.:-]+( \(\d+ ms\))?"
              r"|running +[\w.:-]+ \(\d+ min \d+ s\)(: (pytest at \d+%|\d+ lines of output))?"
              "|" + re.escape(check.RELEASE_LINE).replace(re.escape("{version}"), r"\d+\.\d+\.\d+")
              + "|" + re.escape(check.EVERY_LINE.split("{")[0]) + r"[^\n]{1,200}")
TIME_LINE = ("This runs every check once, before the push (a few minutes; up to 20 when every "
             "factory test runs). Watch it: tail -f {log}")
GATE_FIRST = "The gate runs first (make check), then the push."
PUSH_AFTER = "The gate passed on this commit, so the push does not run it again."
PUSH_WITH_HOOK = "{why}, so the push runs the gate again in its pre-push hook."
DIFFERS = "Files differ from the first commit"
MAIN_MOVED = "The branch main is not the commit the gate checked"
CI_TIME_LINE = ("The first CI run runs every check once on GitHub (up to 15 minutes). Watch it: "
                "tail -f {log}")
ELAPSED_EVERY = 30
GATE_FAILED = ("the gate did not pass, so nothing was pushed. What it said is in {log}; run "
               "make check to see it again.")
# #440: the gate failed only on the package audit, but set-up may not go past it: the reason.
AUDIT_ONLY_STOP = ("the gate failed only on the package audit, and nothing was pushed: {reason} "
                   "What the gate said is in {log}.")
MOVED_STOP = ("the gate failed only on the package audit, but HEAD, main or the files changed "
              "while it ran, so nothing was pushed. Run ./factory-setup again. See {log}.")
# After the push the first commit is on GitHub; a stop then must not say "nothing was pushed".
CI_ISSUE_AFTER = "and set-up goes no further (the first commit is pushed; its CI run is red)"
# #440: the gate failed only on advisories published after the starter release.
PUSH_NEW_ADVISORIES = ("The push runs the pre-push hook as usual; the package audit is not part "
                       "of its fast stage.")
CI_NEW_ADVISORIES = ("The first CI run failed, only on the package audit, on the advisories "
                     "published after the starter release: {url}. CI stays red until issue "
                     "#{number} is done; set-up goes on.")
CI_ADVISORIES = summary.CI_ADVISORIES   # the issue's number, when the first CI run failed so
# The step of factory-check.yml that runs the gate (a test holds it to the workflow).
GATE_STEP = "Run the gate on the change"

# The files the local and GitHub stages write, beside new_project.WRITTEN and CONFIG.
OWN_FILES = ("progress/PROGRESS.md", STEP_INDEX, "CODEOWNERS", "deploy/service.yaml",
             "deploy/README.md", "README.md", "LICENSE", *DOCS)


def _git(ctx: Context, *args: str) -> tuple[int, str]:
    return ctx.run(["git", *args], ctx.root)


def _head(ctx: Context) -> str:
    code, text = _git(ctx, "rev-parse", "HEAD")
    return text.strip() if code == 0 else ""


def _old_step(ctx: Context) -> str | None:
    """The step file of a set-up begun before issue #333, if one is here: it may go into the
    first commit. A project has no step ID now, so the commit has no `Step:` line."""
    return ctx.values.get("step") or state.new_step(ctx.root)


# --- what the first commit may hold

def _module_paths(root: Path) -> list[str]:
    """The paths of the example modules at HEAD (the reset deleted them from the work tree)."""
    code, listed = state._git(root, "ls-tree", "-r", "--name-only", "HEAD", "--", "examples/")
    files = [line for line in listed.splitlines()
             if code == 0 and re.fullmatch(r"examples/[^/]+/manifest\.yaml", line)]
    paths: list[str] = []
    with tempfile.TemporaryDirectory() as folder:
        for name in files:
            code, text = state._git(root, "show", f"HEAD:{name}")
            if code != 0:
                continue
            copy = Path(folder) / name
            copy.parent.mkdir(parents=True, exist_ok=True)
            copy.write_text(text, encoding="utf-8")
            try:
                paths += mf.load(copy, Path(folder)).paths
            except mf.ManifestError:
                continue
    return paths


def expected_paths(root: Path, values: dict[str, str]) -> tuple[set[str], tuple[str, ...]]:
    """The paths and the path prefixes the first commit may change from the starter's tree.
    With a fresh history the starter's step files go too, and the installer's record comes.
    A project's own step file comes only from a set-up begun before issue #333."""
    modules = _module_paths(root)
    exact = {*new_project.WRITTEN, new_project.CONFIG, *OWN_FILES, *modules}
    if values.get("step"):
        exact.add(f"progress/steps/{values['step']}.md")
    base = state.base_ref(root)
    if values.get("history") == "fresh":
        exact.add(install_record.RECORD)
        exact.update(f"progress/steps/{stem}.md"
                     for stem in (state.step_files_at(root, base) if base else set()))
    prefixes = ("examples/", f"{new_project.ENTRY_FOLDER}/", *(f"{path}/" for path in modules))
    return exact, prefixes


def changed_paths(status: str) -> list[str]:
    """The paths of `git status --porcelain -z`; a rename or copy gives both of its paths."""
    fields = status.split("\0")
    found: list[str] = []
    i = 0
    while i < len(fields):
        record = fields[i]
        i += 1
        if len(record) < 4:
            continue
        found.append(record[3:])
        if "R" in record[:2] or "C" in record[:2]:
            if i < len(fields) and fields[i]:
                found.append(fields[i])
            i += 1
    return found


# --- 1. The step list

def _index_state(root: Path) -> tuple[str, bool, bool]:
    """(text, a mark with an ID below it, IDs but no mark)."""
    try:
        text = (root / STEP_INDEX).read_text(encoding="utf-8")
    except OSError:
        return "", False, False
    lines = [line.strip() for line in text.splitlines()]
    marks = (new_project.STARTER_STEPS_MARK, *new_project.OLD_STARTER_STEPS_MARKS)
    is_id = [bool(new_project.STEP_ID.fullmatch(line)) for line in lines]
    first_mark = next((i for i, line in enumerate(lines) if line in marks), None)
    if first_mark is None:
        return text, False, any(is_id)
    return text, any(is_id[first_mark + 1:]), False


def _index_done(ctx: Context) -> bool:
    """A fresh history has none of the starter's commits, so it needs none of their IDs. With
    no step record (issue #333) the progress check does not run, so the list cannot fail it."""
    return (history(ctx) == "fresh"
            or progress_check.record_setting(ctx.root, "STEP_RECORD") != "on"
            or _index_state(ctx.root)[1])


def _index_do(ctx: Context) -> None:
    """IDs with no mark (put back by hand from the starter): the mark goes above them. No IDs
    below a mark, or none at all: stop."""
    text, _, ids_unmarked = _index_state(ctx.root)
    if not ids_unmarked:
        raise Stopped(NO_STEP_IDS)
    (ctx.root / STEP_INDEX).write_text(new_project.start_step_index(text), encoding="utf-8")
    ctx.say(f"{STEP_INDEX}: the line above the starter's step IDs is back.")


# --- 2. The first commit

def _commit_do(ctx: Context) -> None:
    name, step = _name(ctx), _old_step(ctx)
    issue = ctx.values.get("issue")
    if not issue:
        raise Stopped("the set-up issue is not known yet.")
    fresh = history(ctx) == "fresh"
    # #403: a clone of a release tag is on no branch. main starts at the release first, for
    # both histories, so a commit a hook stops can go back to main and the next run resumes.
    on_main(ctx)
    if fresh:
        fresh_history.back_on_main(ctx)
        fresh_history.check_on_starter(ctx)
    code, status = _git(ctx, "status", "--porcelain", "-z", "--untracked-files=all")
    if code != 0:
        raise Stopped(f"git could not list the changes. See {ctx.log}.")
    paths = changed_paths(status)
    exact, prefixes = expected_paths(ctx.root, {"step": step or "", "history": history(ctx)})
    unexpected = [path for path in paths if path not in exact and not path.startswith(prefixes)]
    if unexpected:
        raise Stopped(f"{unexpected[0]} changed, and factory-setup did not change it, so it does "
                      "not go into the first commit. Move it out of the project or undo the "
                      "change, then run ./factory-setup again.")
    title = STEP_TITLE.format(name=name)
    if fresh:
        count = fresh_history.file_count(ctx, own_steps_leaving(ctx, step or ""))
        ctx.say(f"The first commit starts a new history: {count} files, the whole project. "
                "Updates come from the starter repository (the git remote starter).")
    else:
        ctx.say(f"The first commit holds {len(paths)} changed files:")
        for path in paths[:SHOWN]:
            ctx.say(f"  {path}")
        if len(paths) > SHOWN:
            ctx.say(f"  and {len(paths) - SHOWN} more")
    ctx.say(f"Its message: {title} / Refs #{issue}")
    # #404: no question: the commit is what set-up is for.
    if fresh:
        keep_own_steps(ctx, step or "")     # a set-up begun before 1.0.4
        fresh_history.commit(ctx, [title, f"Refs #{issue}"])
        return
    if _git(ctx, "add", "-A")[0] != 0:
        raise Stopped(f"git could not add the changes. See {ctx.log}.")
    code, _ = _git(ctx, "commit", "-m", title, "-m", f"Refs #{issue}")
    if code != 0:
        raise Stopped(f"git did not make the commit (a hook may have stopped it). See {ctx.log}.")


def on_main(ctx: Context) -> None:
    """A clone of a release tag (#403) has no branch: both histories need
    main, so main starts at HEAD. A main that is another commit stops."""
    if _git(ctx, "symbolic-ref", "-q", "HEAD")[0] == 0:
        return
    code, main = _git(ctx, "rev-parse", "--verify", "-q", "refs/heads/main")
    if code != 0:
        if _git(ctx, "checkout", "-q", "-b", "main")[0] != 0:
            raise Stopped(f"git could not make the branch main. See {ctx.log}.")
        return
    if main.strip() != _head(ctx):
        raise Stopped("HEAD is not on a branch, and the branch main is another commit. Check "
                      "out the release you cloned as main, then run ./factory-setup again.")
    if _git(ctx, "checkout", "-q", "main")[0] != 0:
        raise Stopped(f"git could not switch to main. See {ctx.log}.")


# --- 3. The first push

def _push_done(ctx: Context) -> bool:
    """origin/main holds the first commit (it may be further on, after a merge)."""
    first = state.first_commit(ctx.root)
    return first is not None and state.on_origin_main(ctx.root, first)


def _push_do(ctx: Context) -> None:
    fresh_history.name_main(ctx)        # a stop between the new root's commit and its name
    code, branch = _git(ctx, "symbolic-ref", "--short", "HEAD")
    if code != 0 or branch.strip() != "main":
        raise Stopped("the first commit is not on the branch main. Switch to main, then run "
                      "./factory-setup again.")
    code, heads = _git(ctx, "ls-remote", "--heads", "origin", "main")
    if code != 0:
        raise Stopped(f"origin cannot be reached: {_say_line(heads)}")
    if heads.strip():
        raise Stopped(REMOTE_MAIN)
    env = {**child_env(), "CHECK_BASE": "", "FACTORY_PROGRESS": "1"}
    why, checked, advisories = _checked_first(ctx, env)
    if advisories is not None:
        _push_past_new_advisories(ctx, env, checked, advisories)
        return
    if why is None:
        why = _main_is(ctx, checked)
    if why is None:
        ctx.say(PUSH_AFTER)
        # Set-up's own code, for this one push (#386): the gate passed on this very commit with
        # a clean tree, so the hook would only run it again while the connection waits. It
        # sends that commit by its ID, never whatever `main` names by then.
        code, _ = ctx.run(["git", "push", "--no-verify", "origin", f"{checked}:refs/heads/main"],
                          ctx.root, env=env, label="the push")
        if code == 0:
            _git(ctx, "branch", "--set-upstream-to=origin/main", "main")
    else:
        ctx.say(PUSH_WITH_HOOK.format(why=why))
        if why == DIFFERS:                      # the gate has not run yet: it runs now, once
            ctx.say(TIME_LINE.format(log=ctx.log))
        code, _ = ctx.run(["git", "push", "-u", "origin", "main"], ctx.root, env=env,
                          show=GATE_LINES, label="the gate")
    if code != 0:
        raise Stopped(f"the push did not go through. What the gate or git said is in {ctx.log}.")


def _clean(ctx: Context) -> bool:
    """No file differs from HEAD: nothing changed, staged or new (ignored files aside)."""
    code, status = _git(ctx, "status", "--porcelain", "--untracked-files=all")
    return code == 0 and not status.strip()


def _main_is(ctx: Context, checked: str) -> str | None:
    """None when HEAD is the branch main and main is the commit the gate checked."""
    code, branch = _git(ctx, "symbolic-ref", "-q", "HEAD")
    if code != 0 or branch.strip() != "refs/heads/main":
        return MAIN_MOVED
    code, main = _git(ctx, "rev-parse", "--verify", "-q", "refs/heads/main")
    return None if code == 0 and main.strip() == checked else MAIN_MOVED


Found = tuple[new_advisory.Release, list[new_advisory.Advisory]]


def _checked_first(ctx: Context, env: dict[str, str]) -> tuple[str | None, str, Found | None]:
    """Run the gate before the push, so no connection waits on it (#386). (None, the commit,
    None): it passed on HEAD with a clean tree, and both are unchanged; otherwise (why the push
    must run it, "", None). #440: (None, the commit, the advisories) when it failed only on
    advisories published after the starter release, and HEAD, main and the tree are unchanged.
    Any other failure stops."""
    head = _head(ctx)
    if not head or not _clean(ctx):
        return DIFFERS, "", None
    ctx.say(GATE_FIRST)
    ctx.say(TIME_LINE.format(log=ctx.log))
    code, output = ctx.run(["make", "check"], ctx.root, env=env, show=GATE_LINES,
                           label="the gate")
    if code != 0:
        try:
            found = (new_advisory.only_new(ctx, new_advisory.gate_results(output))
                     if code == new_advisory.GATE_FAILED else None)
        except new_advisory.NotPast as reason:
            raise Stopped(AUDIT_ONLY_STOP.format(reason=reason, log=ctx.log)) from None
        if found is None:
            raise Stopped(GATE_FAILED.format(log=ctx.log))
        if _head(ctx) != head or not _clean(ctx) or _main_is(ctx, head):
            raise Stopped(MOVED_STOP.format(log=ctx.log))
        return None, head, found
    if _head(ctx) != head or not _clean(ctx):
        return "Files changed while the gate ran", "", None
    return None, head, None


def _push_past_new_advisories(ctx: Context, env: dict[str, str], checked: str,
                              found: Found) -> None:
    """#440, set-up's first push only: warn, open the issue in the new project, then push the
    checked commit by its ID through the normal pre-push hook."""
    made, advisories = found
    for line in new_advisory.warning_lines(made, advisories):
        ctx.say(line)
    number = new_advisory.open_issue(ctx, _repo(ctx), made, advisories)
    ctx.say(new_advisory.ISSUE_LINE.format(number=number))
    ctx.say(PUSH_NEW_ADVISORIES)
    code, _ = ctx.run(["git", "push", "origin", f"{checked}:refs/heads/main"], ctx.root,
                      env=env, show=GATE_LINES, label="the pre-push hook")
    if code != 0:
        raise Stopped(f"the push did not go through. What the hook or git said is in {ctx.log}.")
    _git(ctx, "branch", "--set-upstream-to=origin/main", "main")


# --- 4. The first CI run

def _runs(ctx: Context, repo: str, sha: str) -> list[dict]:
    code, text = ctx.run(["gh", "run", "list", "--repo", repo, "--workflow", WORKFLOW,
                          "--commit", sha, "--json", "databaseId,status,conclusion,url"],
                         ctx.root)
    try:
        runs = json.loads(text) if code == 0 else []
    except ValueError:
        return []
    return runs if isinstance(runs, list) else []


def _ci_done(ctx: Context) -> bool:
    runs = _runs(ctx, _repo(ctx), _head(ctx))
    return bool(runs) and runs[0].get("status") == "completed" and \
        runs[0].get("conclusion") == "success"


def _action_owners(root: Path) -> list[str]:
    owners: set[str] = set()
    for workflow in sorted((root / ".github/workflows").glob("*.y*ml")):
        try:
            owners.update(USES.findall(workflow.read_text(encoding="utf-8")))
        except OSError:
            continue
    return sorted(owner for owner in owners if owner != ".")


def _no_run(ctx: Context, repo: str, sha: str) -> str:
    """Why no run started, in one line, from the repository's Actions policy."""
    code, text = ctx.run(["gh", "api", f"repos/{repo}/actions/permissions"], ctx.root)
    try:
        policy = json.loads(text) if code == 0 else {}
    except ValueError:
        policy = {}
    policy = policy if isinstance(policy, dict) else {}
    if policy.get("enabled") is False:
        return f"no CI run started: GitHub Actions is off for {repo}; {ADMIN}."
    allowed = policy.get("allowed_actions")
    if allowed in ("selected", "local_only"):
        owners = _action_owners(ctx.root)
        need = f" The workflows use actions of: {', '.join(owners)}." if owners else ""
        kind = "selected actions" if allowed == "selected" else "the repository's own actions"
        return f"no CI run started: GitHub Actions on {repo} is limited to {kind}; {ADMIN}.{need}"
    return (f"no CI run of {WORKFLOW} started for {sha[:12]} within 3 minutes. See "
            f"https://github.com/{repo}/actions")


def _ci_do(ctx: Context) -> None:
    repo, sha = _repo(ctx), _head(ctx)
    runs = _runs(ctx, repo, sha)
    waited = 0
    ctx.say(CI_TIME_LINE.format(log=ctx.log))
    if not runs:
        ctx.say("Waiting for the first CI run to start (up to 3 minutes).")
    while not runs and waited < POLL_LIMIT_SECONDS:
        SLEEP(POLL_SECONDS)
        waited += POLL_SECONDS
        runs = _runs(ctx, repo, sha)
        if not runs and waited % ELAPSED_EVERY == 0:
            ctx.say(f"  still waiting for the run to start, {waited // 60} min {waited % 60} s")
    if not runs:
        raise Stopped(_no_run(ctx, repo, sha))
    first = runs[0]
    url = first.get("url", f"https://github.com/{repo}/actions")
    ctx.say(f"The first CI run: {url}")
    # Its output goes to the log; the screen gets one line every 30 s while it runs.
    code, _ = ctx.run(["gh", "run", "watch", str(first.get("databaseId")), "--repo", repo,
                       "--exit-status", "--interval", "30"], ctx.root, label="the first CI run")
    if code != 0:
        try:
            found = _ci_failed_on_new_advisories(ctx, repo, first)
        except new_advisory.NotPast as reason:
            raise Stopped(f"the first CI run did not pass: {url}. It failed only on the package "
                          f"audit, and set-up does not go on past it: {reason}") from None
        if found is None:
            raise Stopped(f"the first CI run did not pass: {url}. {FIRST_RUN_NOTE}")
        number = new_advisory.open_issue(ctx, repo, *found, after=CI_ISSUE_AFTER)
        # The summary says so and lists the issue first (#440 review M2). A later run of
        # set-up finds the same red run and records it again.
        ctx.values[CI_ADVISORIES] = number
        ctx.say(CI_NEW_ADVISORIES.format(url=url, number=number))
        return
    ctx.values.pop(CI_ADVISORIES, None)


def _only_gate_step_failed(ctx: Context, repo: str, run_id: str) -> bool:
    """The run's job and step data: exactly one job failed, and in it only the gate's step."""
    code, text = ctx.run(["gh", "run", "view", run_id, "--repo", repo, "--json", "jobs"],
                         ctx.root)
    try:
        jobs = json.loads(text).get("jobs") if code == 0 else None
    except (ValueError, AttributeError):
        return False
    if not isinstance(jobs, list) or not jobs:
        return False
    failed = [job for job in jobs if not isinstance(job, dict)
              or job.get("conclusion") not in ("success", "skipped")]
    if len(failed) != 1 or failed[0].get("conclusion") != "failure":
        return False
    steps = failed[0].get("steps")
    if not isinstance(steps, list):
        return False
    bad = [step for step in steps if not isinstance(step, dict)
           or step.get("conclusion") not in ("success", "skipped", None)]
    return [step.get("name") if isinstance(step, dict) else None for step in bad] == [GATE_STEP] \
        and bad[0].get("conclusion") == "failure"


def _ci_failed_on_new_advisories(ctx: Context, repo: str, run: dict) -> Found | None:
    """#440: only the gate's step of the run failed (its job and step data), its failed log
    shows the package audit as the one failed step, and the audit here still finds only
    advisories published after the starter release. CI itself is unchanged."""
    run_id = str(run.get("databaseId"))
    if not _only_gate_step_failed(ctx, repo, run_id):
        return None
    code, log = ctx.run(["gh", "run", "view", run_id, "--repo", repo, "--log-failed"],
                        ctx.root)
    if code != 0:
        return None
    return new_advisory.only_new(ctx, new_advisory.gate_results(log, ci_log=True))


# --- 5. Summary

def _summary(ctx: Context) -> None:
    for line in summary_lines(ctx.values):
        ctx.say(line)


def first_push_stages() -> list[Stage]:
    return [
        Stage("Check the step list", _index_done, _index_do),
        Stage("First commit", committed, _commit_do),
        Stage("First push", _push_done, _push_do),
        Stage("First CI run", _ci_done, _ci_do),
        Stage("Summary", lambda ctx: False, _summary),
    ]
