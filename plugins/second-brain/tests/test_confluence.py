import json
import subprocess
from pathlib import Path

import pytest
from confluencefake import FakeConfluence
from okfmig import confluence
from okfmig.confluence import ConfluenceError, KodaConfluence, get_page, page_id_of

CONF = Path(__file__).parent / "fixtures" / "confluence"


@pytest.mark.parametrize(
    "url",
    [
        "https://example.atlassian.net/wiki/spaces/ARCH/pages/123/Title",
        "https://example.atlassian.net/wiki/spaces/ARCH/pages/123/Title#Solution",
        "https://example.atlassian.net/wiki/spaces/ARCH/pages/123",
        "https://example.atlassian.net/wiki/pages/viewpage.action?pageId=123",
    ],
)
def test_page_id_forms(url):
    assert page_id_of(url) == "123"


@pytest.mark.parametrize(
    "url",
    [
        "https://example.atlassian.net/wiki/x/AbC",
        "https://example.com/wiki/spaces/ARCH/pages/123/Title",
        "https://example.atlassian.net/browse/ABC-1",
    ],
)
def test_no_id(url):
    assert page_id_of(url) is None


def test_get_page_parses(tmp_path):
    page = get_page(FakeConfluence(CONF), "1000001", tmp_path)
    assert (page.version, page.title) == (17, "Status Rollup AD") and str(tmp_path) in page.content
    assert page.page_id == "1000001" and page.warnings == ()
    assert (tmp_path / "arch diagram (v2).png").is_file()


def test_fake_calls_and_failures(tmp_path):
    fake = FakeConfluence(CONF, fail={"9"}, modified={"1000001": "2026-12-08"})
    assert fake.last_modified("1000001") == "2026-12-08" and fake.last_modified("1000002") is None
    fake.get("1000002", tmp_path)
    assert fake.calls == ["modified 1000001", "modified 1000002", "get 1000002"]
    with pytest.raises(ConfluenceError, match="boom"):
        fake.get("9", tmp_path)
    with pytest.raises(ConfluenceError, match="boom"):
        fake.last_modified("9")


def _run_returning(monkeypatch, result=None, exc=None):
    seen = []

    def fake_run(cmd, **kw):
        seen.append(cmd)
        if exc:
            raise exc
        return result

    monkeypatch.setattr(confluence.subprocess, "run", fake_run)
    return seen


def test_koda_errors(monkeypatch, tmp_path):
    _run_returning(monkeypatch, subprocess.CompletedProcess([], 1, "", "auth expired\nmore"))
    with pytest.raises(ConfluenceError, match=r"^auth expired$"):
        KodaConfluence().get("1", tmp_path)
    _run_returning(monkeypatch, subprocess.CompletedProcess([], 1, "", ""))
    with pytest.raises(ConfluenceError, match="code 1"):
        KodaConfluence().last_modified("1")
    _run_returning(monkeypatch, subprocess.CompletedProcess([], 0, "not json", ""))
    with pytest.raises(ConfluenceError, match="invalid JSON"):
        KodaConfluence().get("1", tmp_path)
    _run_returning(monkeypatch, exc=FileNotFoundError())
    with pytest.raises(ConfluenceError, match="koda not found on PATH"):
        KodaConfluence().get("1", tmp_path)


def test_koda_commands(monkeypatch, tmp_path):
    seen = _run_returning(monkeypatch, subprocess.CompletedProcess([], 0, json.dumps({"pageId": "1"}), ""))
    assert KodaConfluence().get("1", tmp_path) == {"pageId": "1"}
    assert seen[0] == ["koda", "tool", "confluence", "get", "1", "--out", str(tmp_path), "--json"]
    reply = {"results": [{"lastModified": "2026-12-08T10:00:00.000Z"}]}
    seen = _run_returning(monkeypatch, subprocess.CompletedProcess([], 0, json.dumps(reply), ""))
    assert KodaConfluence().last_modified("1") == "2026-12-08"
    assert seen[0] == ["koda", "tool", "confluence", "search", "--cql", "id = 1", "--limit", "1", "--json"]
    _run_returning(monkeypatch, subprocess.CompletedProcess([], 0, '{"results": []}', ""))
    assert KodaConfluence().last_modified("1") is None


def test_koda_non_dict_reply(monkeypatch, tmp_path):
    _run_returning(monkeypatch, subprocess.CompletedProcess([], 0, "[1]", ""))
    with pytest.raises(ConfluenceError, match="unexpected reply"):
        KodaConfluence().get("1", tmp_path)


def test_last_modified_tolerates_non_dict_result(monkeypatch):
    _run_returning(monkeypatch, subprocess.CompletedProcess([], 0, '{"results": ["x"]}', ""))
    assert KodaConfluence().last_modified("1") is None


def test_get_page_unexpected_reply(tmp_path):
    class Bad:
        def get(self, page_id, out):
            return {"version": "abc"}

    with pytest.raises(ConfluenceError, match="unexpected reply"):
        get_page(Bad(), "1", tmp_path)
