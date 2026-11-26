import json
import subprocess
from pathlib import Path

import pytest
from jirafake import FakeFetcher
from okfmig import jira
from okfmig.jira import VIEW_FIELDS, JiraError, KodaFetcher, children, get_issue, parse_issue

FIX = Path(__file__).parent / "fixtures" / "jira"


def raw(key):
    return json.loads((FIX / f"{key}.json").read_text(encoding="utf-8"))


def test_parse_issue_team_field():
    issue = parse_issue(raw("ABC-20"))
    assert issue.teams == ("Team Alpha",)
    assert issue.project_key == "ABC"
    assert issue.parent_key == "ABC-10"
    assert issue.status == "In Progress"
    assert issue.assignee == "Bruno Costa"


def test_parse_issue_no_team():
    issue = parse_issue(raw("TEAMX-5"))
    assert issue.teams == ()
    assert issue.project_name == "R&D - Team X"
    assert issue.assignee is None


def test_parse_issue_description_and_no_parent():
    assert parse_issue(raw("ABC-11")).description is None
    top = parse_issue(raw("ABC-1"))
    assert top.parent_key is None
    assert parse_issue(raw("ABC-10")).description["type"] == "doc"


def test_get_issue_uses_fetcher():
    fake = FakeFetcher(FIX)
    assert get_issue(fake, "ABC-1").summary == "XY-M1.2 Example Initiative"
    assert fake.calls == ["view ABC-1"]


def test_children_filters_by_type():
    fake = FakeFetcher(FIX)
    refs, truncated = children(fake, "ABC-1", "Value Milestone")
    assert [r.key for r in refs] == ["ABC-10", "ABC-11"]
    assert truncated is False
    assert fake.calls == ['search parent = ABC-1 AND issuetype = "Value Milestone"']
    refs, _ = children(fake, "ABC-10", "Epic")
    assert [r.key for r in refs] == ["ABC-20", "TEAMX-5", "TEAMY-7"]
    assert refs[0].assignee == "Bruno Costa"
    assert refs[1].assignee is None


def test_children_without_type():
    fake = FakeFetcher(FIX)
    refs, _ = children(fake, "ABC-10")
    assert len(refs) == 4
    assert fake.calls == ["search parent = ABC-10"]


def test_children_truncated(tmp_path):
    (tmp_path / "search-ABC-1.json").write_text(json.dumps({"Issues": [], "IsLast": False}))
    refs, truncated = children(FakeFetcher(tmp_path), "ABC-1")
    assert refs == []
    assert truncated is True


def test_fake_fetcher_fail():
    with pytest.raises(JiraError, match="boom"):
        FakeFetcher(FIX, fail={"ABC-1"}).view("ABC-1")


def _run_returning(monkeypatch, result=None, exc=None):
    seen = []

    def fake_run(argv, **kwargs):
        seen.append(argv)
        if exc:
            raise exc
        return result

    monkeypatch.setattr(jira.subprocess, "run", fake_run)
    return seen


def test_koda_fetcher_errors(monkeypatch):
    _run_returning(monkeypatch, subprocess.CompletedProcess([], 1, "", "auth expired\nmore"))
    with pytest.raises(JiraError, match="auth expired") as err:
        KodaFetcher().view("ABC-1")
    assert "more" not in str(err.value)
    _run_returning(monkeypatch, subprocess.CompletedProcess([], 0, "not json", ""))
    with pytest.raises(JiraError, match="invalid JSON from koda"):
        KodaFetcher().search("parent = ABC-1")
    _run_returning(monkeypatch, exc=FileNotFoundError())
    with pytest.raises(JiraError, match="koda not found on PATH"):
        KodaFetcher().view("ABC-1")


def test_koda_fetcher_command(monkeypatch):
    seen = _run_returning(monkeypatch, subprocess.CompletedProcess([], 0, "{}", ""))
    fetcher = KodaFetcher()
    fetcher.view("ABC-1")
    fetcher.search("parent = ABC-1")
    base = ["koda", "tool", "jira", "workitem"]
    assert seen[0] == [*base, "view", "ABC-1", "--fields", VIEW_FIELDS, "--json"]
    assert seen[1] == [*base, "search", "parent = ABC-1", "--limit", "200", "--json"]
