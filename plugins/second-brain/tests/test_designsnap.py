import json
import re
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

import pytest
from jirafake import FakeFetcher
from okfmig.confluence import ConfluencePage
from okfmig.designsnap import (
    latest_design_snapshot,
    link_images,
    store_images,
    write_confluence_snapshot,
    write_jira_design_snapshot,
)
from okfmig.jira import get_issue

FIX = Path(__file__).parent / "fixtures"
TODAY = date(2026, 12, 9)
NEXT = TODAY + timedelta(days=1)
PNG_A = b"\x89PNG-a"
PNG_B = b"\x89PNG-b"
NAME = "arch diagram (v2).png"


@pytest.fixture
def brain(tmp_path):
    root = tmp_path / "brain"
    root.mkdir()
    return root


def staged(tmp_path, files):
    out = tmp_path / "out"
    out.mkdir(exist_ok=True)
    for name, data in files.items():
        (out / name).write_bytes(data)
    return out


def page_with(content="Intro\n", version=17):
    url = "https://example.atlassian.net/wiki/spaces/ARCH/pages/1000001/Status-Rollup-AD"
    raw = {"pageId": "1000001", "title": "Status Rollup AD", "url": url, "version": version}
    return ConfluencePage("1000001", "Status Rollup AD", url, version, content, (), raw)


def test_images_stored_content_addressed_and_relinked(brain, tmp_path):
    out = staged(tmp_path, {NAME: PNG_A})
    page = page_with(content=f"Intro\n\n![arch]({out / NAME})\n\n![gone](missing.png)\n")
    snap = write_confluence_snapshot(brain, page, out, "2026-12-08", TODAY)
    text = (brain / snap.md_path).read_text(encoding="utf-8")
    assert re.search(r"!\[arch\]\(images/[0-9a-f]{12}-arch%20diagram%20%28v2%29\.png\)", text)
    assert "![gone](missing.png)" in text
    assert snap.missing_images == 1
    stored = list((brain / "raw/confluence/1000001/images").iterdir())
    assert [p.read_bytes() for p in stored] == [PNG_A]
    assert stored[0].name.endswith(f"-{NAME}")
    assert text.startswith("# Status Rollup AD\n\n- Confluence: ")
    assert "- Version: 17\n- Last modified: 2026-12-08\n\nIntro" in text


def test_relative_targets_resolve_against_out(brain, tmp_path):
    out = staged(tmp_path, {"a.png": PNG_A})
    snap = write_confluence_snapshot(brain, page_with(content="![a](a.png) ![b](./a.png)\n"), out, None, TODAY)
    text = (brain / snap.md_path).read_text(encoding="utf-8")
    assert snap.missing_images == 0 and "a.png)" in text and "](a.png)" not in text and "](./a.png)" not in text
    assert "- Last modified: unknown" in text


def test_same_content_new_version_no_snapshot(brain, tmp_path):
    out = staged(tmp_path, {})
    first = write_confluence_snapshot(brain, page_with(version=14), out, None, TODAY)
    again = write_confluence_snapshot(brain, page_with(version=17), out, None, NEXT)
    assert again.created is False and again.md_path == first.md_path
    assert again.content_sha256 == first.content_sha256
    assert latest_design_snapshot(brain, "confluence", "1000001") == first.md_path
    assert latest_design_snapshot(brain, "confluence", "9") is None


def test_same_day_change_gets_suffix_and_reuses_images(brain, tmp_path):
    out = staged(tmp_path, {"a.png": PNG_A})
    img = "![a](a.png)\n"
    a = write_confluence_snapshot(brain, page_with(content="one\n" + img), out, None, TODAY)
    b = write_confluence_snapshot(brain, page_with(content="two\n" + img), out, None, TODAY)
    assert a.created and b.created
    assert b.md_path.endswith(f"{TODAY.isoformat()}-2.md")
    assert len(list((brain / "raw/confluence/1000001/images").iterdir())) == 1
    data = json.loads((brain / b.json_path).read_text(encoding="utf-8"))
    assert data["content_sha256"] == b.content_sha256 and data["last_modified"] is None
    assert data["page"]["pageId"] == "1000001"


def test_diagram_only_change_is_a_change(brain, tmp_path):
    out = staged(tmp_path, {"a.png": PNG_A})
    page = page_with(content="same\n![a](a.png)\n")
    a = write_confluence_snapshot(brain, page, out, None, TODAY)
    (out / "a.png").write_bytes(PNG_B)
    b = write_confluence_snapshot(brain, page, out, None, NEXT)
    assert b.created is True and b.content_sha256 != a.content_sha256
    assert len(list((brain / "raw/confluence/1000001/images").iterdir())) == 2


def test_headings_demoted(brain, tmp_path):
    snap = write_confluence_snapshot(
        brain, page_with(content="# Top\n\n```\n# code\n```\n"), staged(tmp_path, {}), None, TODAY
    )
    text = (brain / snap.md_path).read_text(encoding="utf-8")
    assert "\n## Top\n" in text and "\n# code\n" in text


def test_store_images_reuses_identical_file(brain, tmp_path):
    out = staged(tmp_path, {"a.png": PNG_A})
    first = store_images(brain, "raw/x/1", [out / "a.png"])
    target = brain / "raw/x/1" / first[out / "a.png"]
    before = target.stat().st_mtime_ns
    again = store_images(brain, "raw/x/1", [out / "a.png"])
    assert again == first and target.stat().st_mtime_ns == before
    assert re.fullmatch(r"images/[0-9a-f]{12}-a\.png", first[out / "a.png"])


def test_link_images_counts_unresolved(tmp_path):
    out = tmp_path
    stored = {out / "a.png": "images/abc-a.png"}
    text, missing = link_images("![x](a.png) ![y](https://e.com/y.png) ![z](b.png)", out, stored)
    assert text == "![x](images/abc-a.png) ![y](https://e.com/y.png) ![z](b.png)" and missing == 1


@pytest.mark.parametrize(
    "target", ["https://e.com/y.png", "http://e.com/y.png", "data:image/png;base64,AAAA", "//cdn/y.png"]
)
def test_link_images_ignores_external_targets(tmp_path, target):
    text, missing = link_images(f"![y]({target})", tmp_path, {})
    assert text == f"![y]({target})" and missing == 0


def test_link_images_skips_code(tmp_path):
    stored = {tmp_path / "a.png": "images/abc-a.png"}
    source = (
        "```\n![x](a.png)\n![n](none.png)\n```\n\nUse `![x](a.png)` here, then ![x](a.png).\n~~~\n![n](none.png)\n~~~\n"
    )
    text, missing = link_images(source, tmp_path, stored)
    assert text == source.replace("then ![x](a.png)", "then ![x](images/abc-a.png)") and missing == 0


def test_jira_media_linked_to_attachment(brain, tmp_path):
    issue = get_issue(FakeFetcher(FIX / "jira"), "HLD-33")
    out = staged(tmp_path, {"flow.png": PNG_A})
    snap = write_jira_design_snapshot(brain, issue, out, TODAY)
    assert "![flow.png](images/" in (brain / snap.md_path).read_text(encoding="utf-8")
    assert snap.missing_images == 0 and snap.md_path.startswith("raw/jira/HLD-33/")
    assert len(list((brain / "raw/jira/HLD-33/images").iterdir())) == 1
    again = write_jira_design_snapshot(brain, issue, out, NEXT)
    assert again.created is False and again.content_sha256 == snap.content_sha256
    assert latest_design_snapshot(brain, "jira", "HLD-33") == snap.md_path


def test_jira_external_or_unnamed_media_not_counted(brain, tmp_path):
    issue = get_issue(FakeFetcher(FIX / "jira"), "HLD-33")
    media = [
        {"type": "media", "attrs": {"type": "external", "url": "https://e.com/x.png"}},
        {"type": "media", "attrs": {"type": "file"}},
        {"type": "media", "attrs": {"type": "file", "alt": "gone.png"}},
    ]
    doc = {"type": "doc", "version": 1, "content": [{"type": "mediaGroup", "content": media}]}
    snap = write_jira_design_snapshot(brain, replace(issue, description=doc), staged(tmp_path, {}), TODAY)
    assert snap.missing_images == 1


def test_jira_media_missing_attachment_counted(brain, tmp_path):
    issue = get_issue(FakeFetcher(FIX / "jira"), "HLD-33")
    snap = write_jira_design_snapshot(brain, issue, staged(tmp_path, {}), TODAY)
    assert snap.missing_images == 1 and "[image]" in (brain / snap.md_path).read_text(encoding="utf-8")


def test_unresolved_target_under_out_becomes_bare_name(tmp_path):
    """koda writes absolute paths under --out even for images it could not download: no local path, no churn."""
    out = tmp_path / "work" / "out dir"
    source = f"![a]({out}/gone (1).png) ![b](<{out}/b.png>) ![c]({out.as_posix()}/sub/c.png)\n"
    text, missing = link_images(source, out, {})
    assert text == "![a](gone (1).png) ![b](<b.png>) ![c](sub/c.png)\n" and missing == 3


def test_unresolved_out_paths_hash_the_same_from_any_out(brain, tmp_path):
    first, second = tmp_path / "one", tmp_path / "two"
    a = write_confluence_snapshot(brain, page_with(content=f"![g]({first}/gone.png)\n"), first, None, TODAY)
    b = write_confluence_snapshot(brain, page_with(content=f"![g]({second}/gone.png)\n"), second, None, NEXT)
    assert b.created is False and b.content_sha256 == a.content_sha256 and a.missing_images == 1
    assert str(tmp_path) not in (brain / a.md_path).read_text(encoding="utf-8")


def test_jira_unreferenced_attachment_not_stored(brain, tmp_path):
    issue = get_issue(FakeFetcher(FIX / "jira"), "HLD-33")
    out = staged(tmp_path, {"flow.png": PNG_A, "budget.xlsx": b"PK-sheet"})
    write_jira_design_snapshot(brain, issue, out, TODAY)
    assert [p.name.split("-", 1)[1] for p in (brain / "raw/jira/HLD-33/images").iterdir()] == ["flow.png"]


def test_confluence_non_image_file_not_stored(brain, tmp_path):
    out = staged(tmp_path, {"a.png": PNG_A, "budget.xlsx": b"PK-sheet", "notes.txt": b"x"})
    write_confluence_snapshot(brain, page_with(content="![a](a.png)\n"), out, None, TODAY)
    assert [p.name.split("-", 1)[1] for p in (brain / "raw/confluence/1000001/images").iterdir()] == ["a.png"]
