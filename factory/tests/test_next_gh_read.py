"""GhRead: the person's gh, read calls only (Package A design 3.2)."""

import json
import subprocess
from pathlib import Path

import pytest
from queue_reader import FileMissing, GhRead, ReadFailed

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "next_github"
REPO = "owner-a/project"
WRITE_FLAGS = {"-X", "--method", "-f", "-F", "--field", "--raw-field", "--input"}


def fixture(name):
    return (FIXTURES / name).read_text(encoding="utf-8")


def lines_of(name):
    return "".join(json.dumps(item) + "\n" for item in json.loads(fixture(name)))


class FakeGh:
    """Answers gh calls from the recorded fixtures and keeps every call."""

    def __init__(self, fail=None):
        self.calls = []
        self.fail = fail or {}

    def __call__(self, args, **kwargs):
        self.calls.append(list(args))
        out, code, err = self.answer(args)
        return subprocess.CompletedProcess(args, code, out, err)

    def answer(self, args):
        if args[:3] == ["gh", "repo", "view"]:
            return "owner-a/project\n", 0, ""
        path = "graphql" if args[2] == "graphql" else args[-1]
        for key, (code, err) in self.fail.items():
            if key in path or (path == "graphql" and key in " ".join(args)):
                return "", code, err
        if path == "graphql":
            query = " ".join(args)
            if "comments(" in query:
                page = "page2" if "after:" in query else "page1"
                return fixture(f"comments_graphql_{page}.json"), 0, ""
            return fixture("issue_graphql.json"), 0, ""
        if path.endswith("/timeline?per_page=100"):
            return lines_of("timeline.json"), 0, ""
        if "/issues?state=open&labels=ready-for-factory" in path:
            return fixture("issues.jsonl"), 0, ""
        if path.endswith("/dependencies/blocked_by?per_page=100"):
            return fixture("blocked_by.jsonl"), 0, ""
        if path.endswith("/sub_issues?per_page=100"):
            return fixture("sub_issues.jsonl"), 0, ""
        if "/pulls?state=open" in path:
            return fixture("pulls.jsonl"), 0, ""
        if "/git/matching-refs/heads/" in path:
            return fixture("matching_refs.json"), 0, ""
        if "/contents/" in path:
            return "P1-S1\n", 0, ""
        if path.endswith("/issues/4"):
            return '{"number": 4, "state": "closed"}', 0, ""
        raise AssertionError(f"unexpected call {args}")


def every_read(reader):
    reader.ready_issues(REPO)
    reader.timeline(REPO, 86)
    reader.last_edited_at(REPO, 86)
    reader.comments(REPO, 86)
    reader.dependencies(REPO, 86)
    reader.sub_issues_open(REPO, 86)
    reader.open_prs_for(REPO, 86)
    reader.branches_for(REPO, 86)
    reader.file_at(REPO, "main", "progress/step-index.txt")
    reader.is_open(REPO, 4)
    reader.repo_of_checkout()


def test_gh_read_uses_only_get_and_graphql_query():
    gh = FakeGh()
    every_read(GhRead(run=gh))
    assert gh.calls
    for call in gh.calls:
        assert call[0] == "gh"
        if call[1] == "repo":
            assert call[:3] == ["gh", "repo", "view"]
            continue
        assert call[1] == "api"
        if call[2] == "graphql":
            fields = [call[i + 1] for i, arg in enumerate(call) if arg in ("-f", "-F")]
            assert all(f.startswith("query=") for f in fields)
            assert all(f.removeprefix("query=").lstrip().startswith("query") for f in fields)
            assert not any("mutation" in f for f in fields)
        else:
            assert not WRITE_FLAGS & set(call), call


def test_a_graphql_mutation_is_refused():
    gh = FakeGh()
    reader = GhRead(run=gh)
    with pytest.raises(ReadFailed, match="only a GraphQL query"):
        reader.graphql("mutation { addLabelsToLabelable(input: {}) { clientMutationId } }")
    with pytest.raises(ReadFailed, match="only a GraphQL query"):
        reader.graphql("query { a } mutation { b }")
    assert gh.calls == []


def test_ready_issues_skips_pull_requests_and_names_the_repo():
    issues = GhRead(run=FakeGh()).ready_issues(REPO)
    assert [item["number"] for item in issues] == [86]
    assert issues[0]["repo"] == REPO


def test_timeline_and_last_edited_at():
    reader = GhRead(run=FakeGh())
    events = reader.timeline(REPO, 86)
    assert [e["event"] for e in events][:3] == ["added_to_project_v2", "labeled", "labeled"]
    assert events[1]["actor"]["login"] == "approver-a"
    assert reader.last_edited_at(REPO, 86) == "2026-10-18T08:05:13Z"


def test_comments_read_every_page():
    comments = GhRead(run=FakeGh()).comments(REPO, 86)
    assert comments == [
        {"id": 6355704262, "author": "approver-a", "created_at": "2026-10-23T02:10:17Z",
         "last_edited_at": "2026-10-23T02:23:59Z",
         "body": "<!-- factory-spec -->\n## What to build\n"},
        {"id": 6355876781, "author": None, "created_at": "2026-10-23T02:23:56Z",
         "last_edited_at": None, "body": "A note."},
    ]


def test_dependencies_open_blockers_and_unavailable():
    assert GhRead(run=FakeGh()).dependencies(REPO, 86) == [3]
    missing = FakeGh(fail={"/dependencies/": (1, "gh: Not Found (HTTP 404)\n")})
    assert GhRead(run=missing).dependencies(REPO, 86) is None
    broken = FakeGh(fail={"/dependencies/": (1, "gh: Server Error (HTTP 502)\n")})
    with pytest.raises(ReadFailed, match="HTTP 502"):
        GhRead(run=broken).dependencies(REPO, 86)


def test_sub_issues_prs_branches_files():
    reader = GhRead(run=FakeGh())
    assert reader.sub_issues_open(REPO, 86) == 2
    assert [pr["number"] for pr in reader.open_prs_for(REPO, 86)] == [50]
    assert [pr["number"] for pr in reader.open_prs_for(REPO, 87)] == [52]
    assert reader.branches_for(REPO, 86) == ["86-fix-error"]
    assert reader.file_at(REPO, "main", "progress/step-index.txt") == "P1-S1\n"
    assert reader.is_open(REPO, 4) is False
    assert reader.repo_of_checkout() == "owner-a/project"


@pytest.mark.parametrize("key", ["/timeline", "/contents/", "/sub_issues", "/pulls",
                                 "matching-refs", "lastEditedAt"])
def test_any_failed_call_raises_read_failed(key):
    gh = FakeGh(fail={key: (1, "gh: Server Error (HTTP 502)\n")})
    with pytest.raises(ReadFailed, match="HTTP 502"):
        every_read(GhRead(run=gh))


def test_file_at_a_missing_file_raises_file_missing():
    gh = FakeGh(fail={"/contents/progress/steps/": (1, "gh: Not Found (HTTP 404)\n")})
    with pytest.raises(FileMissing):
        GhRead(run=gh).file_at(REPO, "main", "progress/steps/P1-S1.md")
    broken = FakeGh(fail={"/contents/": (1, "gh: Server Error (HTTP 502)\n")})
    with pytest.raises(ReadFailed) as error:
        GhRead(run=broken).file_at(REPO, "main", "progress/steps/P1-S1.md")
    assert not isinstance(error.value, FileMissing)


def test_an_answer_that_is_not_json_raises_read_failed():
    def run(args, **kwargs):
        return subprocess.CompletedProcess(args, 0, "<html>", "")
    with pytest.raises(ReadFailed, match="not JSON"):
        GhRead(run=run).timeline(REPO, 86)


def test_graphql_errors_raise_read_failed():
    def run(args, **kwargs):
        return subprocess.CompletedProcess(args, 0, '{"errors": [{"message": "no"}]}', "")
    with pytest.raises(ReadFailed, match="no"):
        GhRead(run=run).last_edited_at(REPO, 86)


def test_gh_missing_raises_read_failed():
    def run(args, **kwargs):
        raise FileNotFoundError("gh")
    with pytest.raises(ReadFailed, match="gh is not installed"):
        GhRead(run=run).timeline(REPO, 86)


@pytest.mark.parametrize("method, answer", [
    ("dependencies", '{"number": 3}\n'),
    ("dependencies", '{"number": 3, "state": "weird"}\n'),
    ("sub_issues_open", '{"number": 20}\n'),
])
def test_an_item_without_a_state_raises_read_failed(method, answer):
    def run(args, **kwargs):
        return subprocess.CompletedProcess(args, 0, answer, "")
    with pytest.raises(ReadFailed, match="state"):
        getattr(GhRead(run=run), method)(REPO, 86)


def test_every_gh_call_has_a_timeout_and_a_timeout_is_read_failed():
    seen = []

    def run(args, **kwargs):
        seen.append(kwargs.get("timeout"))
        raise subprocess.TimeoutExpired(args, kwargs.get("timeout") or 0)
    reader = GhRead(run=run)
    for call in (lambda: reader.timeline(REPO, 86), lambda: reader.last_edited_at(REPO, 86),
                 lambda: reader.file_at(REPO, "main", "x"), reader.repo_of_checkout):
        with pytest.raises(ReadFailed, match="did not answer in 60 s"):
            call()
    assert seen == [60, 60, 60, 60]
    gh = FakeGh()
    calls = []

    def recording(args, **kwargs):
        calls.append(kwargs)
        return gh(args, **kwargs)
    every_read(GhRead(run=recording))
    assert calls and all(kw.get("timeout") == 60 for kw in calls)
