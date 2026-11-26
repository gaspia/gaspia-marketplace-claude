import hashlib
import json
from dataclasses import replace
from datetime import date
from pathlib import Path

from jirafake import FakeFetcher
from okfmig.jira import children, get_issue
from okfmig.jirasnap import description_md, latest_snapshot, render_snapshot, write_snapshot

FIX = Path(__file__).parent / "fixtures" / "jira"
DAY = date(2026, 11, 20)


def load(key="ABC-10"):
    fetcher = FakeFetcher(FIX)
    issue = get_issue(fetcher, key)
    refs, _ = children(fetcher, key)
    kids = [(r, get_issue(fetcher, r.key) if r.key == "ABC-20" else None) for r in refs]
    return issue, kids


def test_snapshot_first_write(tmp_path):
    issue, kids = load()
    snap = write_snapshot(tmp_path, issue, kids, DAY)
    assert snap.created is True
    assert snap.md_path == "raw/jira/ABC-10/2026-11-20.md"
    assert snap.json_path == "raw/jira/ABC-10/2026-11-20.json"
    text = (tmp_path / snap.md_path).read_text(encoding="utf-8")
    assert "- Teams: none" in text
    assert "- ABC-20 Epic: Build the status roll-up, In Progress" in text
    assert "- TEAMX-5 ?: Expose milestone data, To Do" in text
    assert "## Description\n\n### Problem Statement" in text
    assert "\n## Problem Statement" not in text
    data = json.loads((tmp_path / snap.json_path).read_text(encoding="utf-8"))
    assert data["issue"]["key"] == "ABC-10"
    assert {c.get("key") or c.get("Key") for c in data["children"]} >= {"ABC-20", "TEAMX-5"}


def test_snapshot_unchanged_reuses_latest(tmp_path):
    issue, kids = load()
    first = write_snapshot(tmp_path, issue, kids, DAY)
    same = write_snapshot(tmp_path, issue, kids, DAY)
    later = write_snapshot(tmp_path, issue, kids, date(2026, 11, 21))
    assert same.created is False and later.created is False
    assert same.md_path == later.md_path == first.md_path
    assert len(list((tmp_path / "raw/jira/ABC-10").iterdir())) == 2


def test_snapshot_change_same_day_suffix(tmp_path):
    issue, kids = load()
    write_snapshot(tmp_path, issue, kids, DAY)
    changed = replace(issue, status="Done")
    snap = write_snapshot(tmp_path, changed, kids, DAY)
    assert snap.created is True
    assert snap.md_path == "raw/jira/ABC-10/2026-11-20-2.md"
    assert latest_snapshot(tmp_path, "ABC-10") == snap.md_path
    third = write_snapshot(tmp_path, replace(issue, status="Blocked"), kids, DAY)
    assert third.md_path == "raw/jira/ABC-10/2026-11-20-3.md"
    assert latest_snapshot(tmp_path, "NOPE-1") is None


def test_snapshot_without_description(tmp_path):
    issue, _ = load("ABC-11")
    snap = write_snapshot(tmp_path, issue, [], DAY)
    text = (tmp_path / snap.md_path).read_text(encoding="utf-8")
    assert "(no description)" in text
    assert "## Children" not in text


def test_description_sha_stable(tmp_path):
    issue, kids = load()
    a = write_snapshot(tmp_path, issue, kids, DAY)
    b = write_snapshot(tmp_path, replace(issue, status="Done"), kids, DAY)
    assert a.description_sha256 == b.description_sha256
    assert render_snapshot(issue, kids) != render_snapshot(replace(issue, status="Done"), kids)
    expected = description_md(issue)
    assert expected.startswith("## Problem Statement\n\nTeams cannot see the state of shared work in one place.")
    assert a.description_sha256 == hashlib.sha256(expected.encode("utf-8")).hexdigest()


def test_earlier_snapshot_stays_byte_identical(tmp_path):
    issue, kids = load()
    first = write_snapshot(tmp_path, issue, kids, DAY)
    before = [(tmp_path / p).read_bytes() for p in (first.md_path, first.json_path)]
    write_snapshot(tmp_path, replace(issue, status="Done"), kids, DAY)
    write_snapshot(tmp_path, replace(issue, status="Blocked"), kids, date(2026, 11, 21))
    assert [(tmp_path / p).read_bytes() for p in (first.md_path, first.json_path)] == before


def test_orphan_json_is_not_reused(tmp_path):
    issue, kids = load()
    folder = tmp_path / "raw/jira/ABC-10"
    folder.mkdir(parents=True)
    (folder / "2026-11-20.json").write_text("orphan", encoding="utf-8")
    snap = write_snapshot(tmp_path, issue, kids, DAY)
    assert snap.md_path == "raw/jira/ABC-10/2026-11-20-2.md"
    assert (folder / "2026-11-20.json").read_text(encoding="utf-8") == "orphan"
    assert (folder / "2026-11-20-2.json").exists()


def test_snapshot_ignores_updated_only_change(tmp_path):
    issue, kids = load()
    first = write_snapshot(tmp_path, issue, kids, DAY)
    touched = replace(issue, updated="2026-11-21T09:00:00.000+0000")
    again = write_snapshot(tmp_path, touched, kids, date(2026, 11, 21))
    assert again.created is False and again.md_path == first.md_path
    assert "Updated" not in (tmp_path / first.md_path).read_text(encoding="utf-8")
    assert json.loads((tmp_path / first.json_path).read_text(encoding="utf-8"))["issue"]["fields"]["updated"]
