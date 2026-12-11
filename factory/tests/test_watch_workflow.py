"""The watch workflow (.github/workflows/watch.yml, the production kit's watch).

Two jobs split at the rights boundary: `read` holds read rights only, `publish` holds
`issues: write` only and no `APP_*` secret. Both run only on main and only while the repository
variable WATCH_ENABLED is yes. These tests live here, beside the other workflow tests, because
they read YAML: the kit's own tests (deploy/tests) use the standard library and pytest only.
"""
from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
WATCH = ROOT / ".github" / "workflows" / "watch.yml"
SCRIPTS = ROOT / "deploy" / "watch"
RUNNER = "${{ vars.CI_RUNNER || 'ubuntu-24.04' }}"
GUARD = "github.ref == 'refs/heads/main' && vars.WATCH_ENABLED == 'yes'"


def workflow():
    return yaml.safe_load(WATCH.read_text())


def secret_places(node, path=()):
    """Each place (a path of keys) whose text names a secret, with the names."""
    if isinstance(node, dict):
        for key, value in node.items():
            yield from secret_places(value, (*path, key))
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from secret_places(value, (*path, index))
    elif isinstance(node, str) and "secrets." in node:
        yield path, re.findall(r"secrets\.(\w+)", node)


def test_triggers_are_the_schedule_and_by_hand_only():
    triggers = workflow().get("on", workflow().get(True))
    assert set(triggers) == {"schedule", "workflow_dispatch"}
    assert "pull_request" not in WATCH.read_text()
    assert triggers["schedule"] == [{"cron": "*/15 * * * *"}]


def test_the_dispatch_inputs():
    inputs = workflow().get("on", workflow().get(True))["workflow_dispatch"]["inputs"]
    assert set(inputs) == {"probe", "disk_drill"}
    for name in ("probe", "disk_drill"):
        assert inputs[name]["type"] == "choice"
        assert inputs[name]["options"] == ["no", "yes"] and inputs[name]["default"] == "no"


def test_two_jobs_read_then_publish():
    jobs = workflow()["jobs"]
    assert list(jobs) == ["read", "publish"]
    assert jobs["publish"]["needs"] == ["read"]    # the order; see the next test for its `if`
    assert "needs" not in jobs["read"]


def test_each_job_holds_only_its_rights():
    flow = workflow()
    assert flow["permissions"] == {}
    assert flow["jobs"]["read"]["permissions"] == {"contents": "read", "actions": "read"}
    assert flow["jobs"]["publish"]["permissions"] == {"issues": "write", "contents": "read"}


def test_jobs_run_only_when_enabled():
    """Off until the owner sets WATCH_ENABLED=yes, and only on main: a start by hand on another
    branch would run that branch's script with the secrets."""
    jobs = workflow()["jobs"]
    assert jobs["read"]["if"] == GUARD
    # `publish` also runs after a failed `read`, but only for the probe (M3): the probe must
    # show what `publish` cannot do even when the `read` probe failed. A real run never
    # publishes unless `read` succeeded.
    assert jobs["publish"]["if"] == (
        "${{ !cancelled() && github.ref == 'refs/heads/main' && vars.WATCH_ENABLED == 'yes' "
        "&& (needs.read.result == 'success' || inputs.probe == 'yes') }}")


def test_publish_reads_findings_only_after_a_good_read():
    steps = workflow()["jobs"]["publish"]["steps"]
    download = next(s for s in steps if "download-artifact" in s.get("uses", ""))
    assert download["if"] == "needs.read.result == 'success'"
    publish = next(s for s in steps if "watch.publish" in s.get("run", ""))
    assert "if" not in publish
    assert "needs.read.result" not in publish["run"]


def test_no_app_secret_under_publish_and_secrets_only_under_env():
    flow = workflow()
    places = list(secret_places(flow))
    assert places
    for path, names in places:
        assert path[-2] == "env", path
        assert path[:2] == ("jobs", "read"), path
        for name in names:
            assert "OBSERVE" not in name
    assert not list(secret_places(flow["jobs"]["publish"]))
    assert "APP_" not in yaml.safe_dump(flow["jobs"]["publish"])
    names = {name for _, found in places for name in found}
    assert names == {"APP_FEEDBACK_URL", "APP_FEEDBACK_TOKEN", "APP_MODEL_URL",
                     "APP_MODEL_NAME", "APP_MODEL_KEY"}


def test_model_secrets_only_in_read_job():
    """The three APP_MODEL_* secrets reach the `read` job's one step that runs watch_read,
    under its `env`, each under its own name, and nothing else."""
    flow = workflow()
    model = [(path, names) for path, names in secret_places(flow)
             if any(name.startswith("APP_MODEL_") for name in names)]
    assert len(model) == 3
    steps = flow["jobs"]["read"]["steps"]
    (index,) = [n for n, step in enumerate(steps) if "watch_read" in step.get("run", "")]
    for path, names in model:
        assert path[:5] == ("jobs", "read", "steps", index, "env"), path
        (name,) = names
        assert path[5] == name
        assert steps[index]["env"][name] == "${{ secrets." + name + " }}"
    assert "APP_MODEL" not in yaml.safe_dump(flow["jobs"]["publish"])
    assert "APP_MODEL" not in yaml.safe_dump([s for n, s in enumerate(steps) if n != index])
    assert "APP_MODEL" not in yaml.safe_dump({k: v for k, v in flow.items() if k != "jobs"})


def test_the_agent_imports_nothing_of_the_watch():
    """triage.py runs alone as a child process: standard library only."""
    tree = ast.parse((SCRIPTS / "triage.py").read_text(), feature_version=(3, 12))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            assert node.level == 0
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names = ([a.name for a in node.names] if isinstance(node, ast.Import)
                     else [node.module or ""])
            for module in names:
                assert module.split(".")[0] in set(sys.stdlib_module_names) | {"__future__"}


def test_every_action_is_pinned_by_a_full_sha():
    uses = re.findall(r"uses:\s*(\S+)", WATCH.read_text())
    assert {u.split("@")[0] for u in uses} == {"actions/checkout", "actions/upload-artifact",
                                               "actions/download-artifact"}
    for action in uses:
        assert re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", action), action


def test_checkout_keeps_no_token_one_concurrency_and_the_container():
    flow = workflow()
    assert flow["concurrency"] == "watch"
    for job in flow["jobs"].values():
        assert job["runs-on"] == RUNNER
        assert re.fullmatch(r"ubuntu:24\.04@sha256:[0-9a-f]{64}", job["container"])
        (checkout,) = [s for s in job["steps"] if "actions/checkout" in s.get("uses", "")]
        assert checkout["with"]["persist-credentials"] is False


def test_read_writes_findings_and_publish_reads_them():
    jobs = workflow()["jobs"]
    run = next(s for s in jobs["read"]["steps"] if "watch_read" in s.get("run", ""))
    assert "--out findings.json" in run["run"]
    assert "python3 -m deploy.watch.watch_read" in run["run"]
    assert run["env"]["GITHUB_TOKEN"] == "${{ github.token }}"
    upload = next(s for s in jobs["read"]["steps"] if "upload-artifact" in s.get("uses", ""))
    assert upload["with"]["name"] == "findings" and upload["with"]["path"] == "findings.json"
    assert upload["if"].startswith("always()")
    download = next(s for s in jobs["publish"]["steps"]
                    if "download-artifact" in s.get("uses", ""))
    assert download["with"]["name"] == "findings"
    publish = next(s for s in jobs["publish"]["steps"] if "watch.publish" in s.get("run", ""))
    assert "python3 -m deploy.watch.publish findings.json" in publish["run"]
    assert publish["env"]["ALERT_OWNER"] == "${{ vars.ALERT_OWNER }}"
    assert publish["env"]["GITHUB_TOKEN"] == "${{ github.token }}"
    for job in jobs.values():
        for step in job["steps"]:
            assert "${{" not in step.get("run", ""), step.get("name")


def test_the_watch_scripts_use_the_standard_library_and_each_other_only():
    own = {path.stem for path in SCRIPTS.glob("*.py")}
    assert {"findings", "github", "watch_read", "publish", "triage"} <= own
    allowed = set(sys.stdlib_module_names) | {"__future__"} | own
    for path in sorted(SCRIPTS.glob("*.py")):
        tree = ast.parse(path.read_text(), feature_version=(3, 12))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level:
                # `from . import findings` or `from .findings import ...`: this folder only.
                assert node.level == 1, path.name
                names = [node.module or alias.name for alias in node.names]
                assert all(name.split(".")[0] in own for name in names), (path.name, names)
                continue
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            else:
                continue
            for module in names:
                assert module.split(".")[0] in allowed, (path.name, module)


def test_both_jobs_use_the_same_pinned_container_digest():
    """M8: the digest of ubuntu:24.04 is at least 7 days old (see the step file P9-S79)."""
    jobs = workflow()["jobs"]
    assert jobs["read"]["container"] == jobs["publish"]["container"]
    assert jobs["read"]["container"].endswith("sha256:" + PINNED_DIGEST)


PINNED_DIGEST = "68ee22004a9109b44973313b02ff7b1de250f1de0f5ecb628d73f579aaff33ac"
