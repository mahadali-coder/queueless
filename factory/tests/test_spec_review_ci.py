"""#347: the small steps of the spec-review judge job (spec_review_ci.py, standard library)."""
import json

import pytest

import spec_review_ci as ci

HEAD = "a" * 40
REPO = "acme/shop"


def run(id_, created, *, head=HEAD, repo=REPO, path=".github/workflows/spec-review.yml",
        event="pull_request", status="completed", prs=(7,)):
    return {"id": id_, "created_at": created, "head_sha": head, "path": path, "event": event,
            "status": status, "head_repository": {"full_name": repo},
            "pull_requests": [entry(*pr) if isinstance(pr, tuple) else entry(pr) for pr in prs]}


def entry(number, base="main"):
    return {"number": number, "base": {"ref": base}, "head": {"ref": "feature"}}


def pages(*runs_per_page):
    """What `gh api --paginate` prints: one JSON object per page, one after the other."""
    return "".join(json.dumps({"total_count": 9, "workflow_runs": list(page)}) + "\n"
                   for page in runs_per_page)


def test_pages_reads_concatenated_values_and_merged_ones():
    assert ci.items('[{"a": 1}][{"a": 2}]\n') == [{"a": 1}, {"a": 2}]
    assert ci.items('[{"a": 1}, {"a": 2}]') == [{"a": 1}, {"a": 2}]
    assert ci.items(pages([run(1, "t")], [run(2, "u")]), "workflow_runs")[1]["id"] == 2
    with pytest.raises(ValueError):
        ci.items("[1] nope")


def test_trusted_run_is_the_newest_tied_run_from_this_repo_on_the_head():
    text = pages([run(5, "2026-11-10T03:00:00Z", status="in_progress"),
                  run(4, "2026-11-10T02:00:00Z")],
                 [run(9, "2026-11-10T09:00:00Z", repo="fork/shop"),
                  run(8, "2026-11-10T08:00:00Z", head="b" * 40),
                  run(7, "2026-11-10T07:00:00Z", path=".github/workflows/other.yml"),
                  run(6, "2026-11-10T06:00:00Z", event="issue_comment")])
    assert ci.trusted_run(text, HEAD, REPO, 7, "main") == ("run", 5, "in_progress")
    assert ci.trusted_run(pages([run(4, "2026-11-10T02:00:00Z")]), HEAD, "ACME/Shop", 7,
                          "main") == ("run", 4, "completed")
    assert ci.trusted_run(pages([run(9, "x", repo="fork/shop")]), HEAD, REPO, 7, "main") == \
        ("none", 0, "none")
    broken = pages([{"id": 3, "head_sha": HEAD, "path": ".github/workflows/spec-review.yml",
                     "event": "pull_request", "head_repository": None}])
    assert ci.trusted_run(broken, HEAD, REPO, 7, "main") == ("none", 0, "none")


@pytest.mark.parametrize("prs", [(7, 8), (8,), ((7, "evil"),), ()],
                         ids=["two entries", "wrong number", "wrong base", "empty list"])
def test_a_run_not_tied_to_exactly_this_pr_into_main_is_untied(prs):
    # Fix round 2, C1b: PR2 at the same head into a crafted base never stands in for PR1.
    text = pages([run(5, "2026-11-10T03:00:00Z", prs=prs)])
    assert ci.trusted_run(text, HEAD, REPO, 7, "main") == ("untied", 0, "none")
    assert ci.pushed_at(text, HEAD, 7, "main") == ""


def test_an_untied_newer_run_does_not_hide_this_prs_own_run():
    text = pages([run(6, "2026-11-10T04:00:00Z", prs=((8, "evil"),)),
                  run(5, "2026-11-10T03:00:00Z")])
    assert ci.trusted_run(text, HEAD, REPO, 7, "main") == ("run", 5, "completed")


def test_pushed_at_is_the_newest_tied_pull_request_run_of_this_pr_on_the_head():
    # Fix round 2, I3: the newest run, so A-B-A moves the time to the second push of A.
    text = pages([run(2, "2026-11-10T09:00:00Z", path="x.yml"),
                  run(5, "2026-11-11T00:00:00Z", event="push"),
                  run(6, "2026-11-12T00:00:00Z", prs=(8,)),
                  run(7, "2026-11-13T00:00:00Z", prs=()),
                  run(8, "2026-11-14T00:00:00Z", prs=(7, 8))],
                 [run(1, "2026-11-10T01:00:00+00:00"),
                  run(0, "2026-11-20T00:00:00Z", head="b" * 40)])
    assert ci.pushed_at(text, HEAD, 7, "main") == "2026-11-10T09:00:00Z"
    assert ci.pushed_at(text, HEAD, 9, "main") == ""
    assert ci.pushed_at(text, HEAD, 7, "release") == ""
    assert ci.pushed_at(pages([]), HEAD, 7, "main") == ""
    odd = pages([{**run(3, "2026-11-01T00:00:00Z"), "pull_requests": None},
                 {**run(4, "2026-11-01T00:00:00Z"), "pull_requests": [7]},
                 {**run(4, "2026-11-01T00:00:00Z"), "pull_requests": [{"number": "7"}]}])
    assert ci.pushed_at(odd, HEAD, 7, "main") == ""


def test_a_b_a_an_override_before_the_newest_push_of_the_head_does_not_count():
    import spec_review_judge as sj
    first, override, again = ("2026-11-10T01:00:00Z", "2026-11-10T02:00:00Z",
                              "2026-11-10T03:00:00Z")
    text = pages([run(3, again), run(1, first)])        # A, then B (another head), then A
    pushed = ci.pushed_at(text, HEAD, 7, "main")
    assert pushed == again
    comment = {"author": "owner", "body": "I approve the override: ok", "created_at": override,
               "updated_at": override}
    failing = {"head": HEAD, "pr": 7, "base_ref": "main", "state": "reviewed",
               "spec_change": "missing", "findings": [], "note": ""}
    assert sj.judge(failing, [comment], {"owner"}, "bot", pushed, head=HEAD, pr=7,
                    base_ref="main")[0] == "failure"
    assert sj.judge(failing, [comment], {"owner"}, "bot", first, head=HEAD, pr=7,
                    base_ref="main")[0] == "success"


def test_comments_become_the_judges_list():
    text = json.dumps([{"user": {"login": "owner"}, "body": "I approve the override: ok",
                        "created_at": "t", "updated_at": "t", "id": 1}]) + json.dumps(
        [{"user": None, "body": "x", "created_at": "u", "updated_at": "v"}])
    assert ci.comments(text) == [
        {"author": "owner", "body": "I approve the override: ok", "created_at": "t",
         "updated_at": "t"},
        {"author": "", "body": "x", "created_at": "u", "updated_at": "v"}]


def test_status_body_names_the_context_and_refuses_an_unknown_state():
    body = ci.status_body({"state": "failure", "description": "high spec: wrong"}, "https://x")
    assert body == {"state": "failure", "description": "high spec: wrong",
                    "context": "factory/spec-review", "target_url": "https://x"}
    long = ci.status_body({"state": "success", "description": "y" * 300}, "")
    assert len(long["description"]) <= 140 and "target_url" not in long
    for bad in ({"state": "error", "description": "x"}, {"state": "success"}, [], None):
        assert ci.status_body(bad, "") == {
            "state": "failure", "description": "the judge's answer could not be read",
            "context": "factory/spec-review"}


def test_main_prints_each_answer(tmp_path, capsys):
    runs = tmp_path / "runs.json"
    runs.write_text(pages([run(4, "2026-11-10T02:00:00Z")]))
    tie = ["--pr", "7", "--default-branch", "main"]
    assert ci.main(["trusted-run", str(runs), "--head", HEAD, "--repo", REPO, *tie]) == 0
    assert capsys.readouterr().out == "4 completed\n"
    assert ci.main(["trusted-run", str(runs), "--head", "b" * 40, "--repo", REPO, *tie]) == 0
    assert capsys.readouterr().out == "none none\n"
    assert ci.main(["trusted-run", str(runs), "--head", HEAD, "--repo", REPO, "--pr", "8",
                    "--default-branch", "main"]) == 0
    assert capsys.readouterr().out == "untied none\n"
    assert ci.main(["pushed-at", str(runs), "--head", HEAD, *tie]) == 0
    assert capsys.readouterr().out == "2026-11-10T02:00:00Z\n"
    judged = tmp_path / "judge.json"
    judged.write_text(json.dumps({"state": "pending", "description": "no spec review yet"}))
    assert ci.main(["status-body", str(judged), "--url", "https://x"]) == 0
    assert json.loads(capsys.readouterr().out)["state"] == "pending"
    (tmp_path / "c.json").write_text("[]")
    assert ci.main(["comments", str(tmp_path / "c.json")]) == 0
    assert json.loads(capsys.readouterr().out) == []


def test_main_says_none_when_the_pages_cannot_be_read(tmp_path, capsys):
    bad = tmp_path / "bad.json"
    bad.write_text("<html>")
    tie = ["--pr", "7", "--default-branch", "main"]
    assert ci.main(["trusted-run", str(bad), "--head", HEAD, "--repo", REPO, *tie]) == 1
    assert capsys.readouterr().out == "none none\n"
    assert ci.main(["pushed-at", str(tmp_path / "missing.json"), "--head", HEAD, *tie]) == 1
    assert capsys.readouterr().out == "\n"
    assert ci.main(["status-body", str(bad)]) == 0
    assert json.loads(capsys.readouterr().out)["state"] == "failure"


def test_head_must_be_a_full_sha():
    assert ci.main(["trusted-run", "x", "--head", "abc", "--repo", REPO, "--pr", "7",
                    "--default-branch", "main"]) == 2


def test_standard_library_only():
    import ast
    import sys
    tree = ast.parse(open(ci.__file__).read())
    names = {alias.name.split(".")[0] for node in ast.walk(tree)
             if isinstance(node, ast.Import) for alias in node.names}
    names |= {node.module.split(".")[0] for node in ast.walk(tree)
              if isinstance(node, ast.ImportFrom) and node.module}
    assert names <= set(sys.stdlib_module_names) | {"__future__"}, names
