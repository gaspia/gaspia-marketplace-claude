import json
from pathlib import Path

import pytest
from confluencefake import FakeConfluence
from designfix import (
    AD,
    AD2,
    JD,
    LATER,
    MS,
    NEXT,
    TODAY,
    URL_1,
    drop_child,
    edit_page,
    meta,
    point_hld_at,
    read,
    run,
)
from jirafake import FakeFetcher
from okfmig import braincli, designtrack
from okfmig.adf import AdfError
from okfmig.braincli import main
from okfmig.designtrack import design_pages, mark_design_framed, resolve_design
from okfmig.tracking import TrackError


def append(brain: Path, rel: str, *, summary: str, change: str, notes: str) -> None:
    text = read(brain, rel)
    text = text.replace("## Summary\n\n", f"## Summary\n\n{summary}\n\n", 1)
    text = text.replace("## Changes\n\n", f"## Changes\n\n{change}\n", 1)
    (brain / rel).write_text(text.rstrip("\n") + "\n\n" + notes, encoding="utf-8")


def test_discovered_designs_created(brain: Path, fix: Path, conf: FakeConfluence) -> None:
    result, _ = run(brain, "ABC-10", fix, confluence=conf)
    assert f"created {AD}" in result.lines and f"created {AD2}" in result.lines and f"created {JD}" in result.lines
    m = meta(brain, AD)
    assert m["type"] == "design" and m["title"] == "Status Rollup AD"
    assert m["confluence_version"] == 17 and m["confluence"] == "1000001" and m["confluence_url"] == URL_1
    assert m["design_source"] == "confluence" and m["hld"] == ["HLD-31"]
    assert m["milestones"] == ["../milestones/xy-m1-2-1-example-milestone.md"]
    assert m["snapshot"] == "../raw/confluence/1000001/2026-11-20.md" and m["synced"] == TODAY
    assert m["changes_sha256"] == m["content_sha256"] and "summary_sha256" not in m
    assert m["changes_snapshot"] == m["snapshot"] and m["changes_version"] == 17
    assert "skipped: HLD-34: design on Google Doc, not supported yet" in [f"skipped: {s}" for s in result.skipped]
    assert "HLD-32: design on Google Doc, not supported yet" in result.skipped
    ms = read(brain, MS)
    assert "HLD: Status rollup storage, In Review → [design](../designs/status-rollup-ad.md)" in ms
    assert "→ [design](../designs/rollup-storage-ad.md)" in ms
    assert "→ [design](../designs/milestone-flow-diagram.md)" in ms
    assert AD in result.needs_summary and not result.needs_change
    text = read(brain, AD)
    assert "- 2026-11-20: first seen, v17.\n" in text
    assert "v17, last modified 2026-11-19 (as of 2026-11-20, [copy](../raw/confluence/1000001/2026-11-20.md))" in text
    assert "Tracked by: [XY-M1.2.1: Example Milestone](../milestones/xy-m1-2-1-example-milestone.md)." in text
    assert "HLD: HLD-31, In Review." in text
    assert result.failed == [] and result.images_missing == []
    images = list((brain / "raw/confluence/1000001/images").iterdir())
    assert len(images) == 1 and images[0].name.endswith("-arch diagram (v2).png")
    assert "(images/" in read(brain, "raw/confluence/1000001/2026-11-20.md")


def test_designs_index_root_index_and_log(brain: Path, fix: Path, conf: FakeConfluence) -> None:
    run(brain, "ABC-10", fix, confluence=conf)
    assert "(status-rollup-ad.md)" in read(brain, "designs/index.md")
    assert "* [designs](designs/index.md)" in read(brain, "index.md")
    assert ", 0 designs changed, 3 created" in read(brain, "log.md")


def test_same_day_rerun_is_noop(brain: Path, fix: Path, conf: FakeConfluence) -> None:
    run(brain, "ABC-10", fix, confluence=conf)
    before = {p: p.read_bytes() for p in brain.rglob("*") if p.is_file()}
    result, _ = run(brain, "ABC-10", fix, confluence=conf)
    assert {p: p.read_bytes() for p in brain.rglob("*") if p.is_file()} == before
    assert f"unchanged {AD}" in result.lines


def test_no_confluence_access_fails_confluence_designs(brain: Path, fix: Path) -> None:
    result, _ = run(brain, "ABC-10", fix)
    assert "1000001: no Confluence access" in result.failed and "1000002: no Confluence access" in result.failed
    assert (brain / MS).exists() and (brain / JD).exists() and not (brain / AD).exists()
    assert "rollup-ad.md" not in read(brain, MS)


def test_content_change_needs_change_entry(brain: Path, fix: Path, conf: FakeConfluence) -> None:
    run(brain, "ABC-10", fix, confluence=conf)
    assert mark_design_framed(brain, "status-rollup-ad") == AD
    edit_page(conf, "1000001", version=19, content="Changed.\n")
    result, _ = run(brain, "ABC-10", fix, NEXT, confluence=conf)
    assert result.needs_change == [
        f"{AD} raw/confluence/1000001/2026-11-20.md raw/confluence/1000001/2026-11-21.md v17 -> v19"
    ]
    assert AD in result.needs_summary and f"updated {AD}" in result.lines
    log = read(brain, "log.md")
    assert ", 1 designs changed, 0 created" in log and "* **Track**: status-rollup-ad v17 -> v19" in log


def test_version_bump_same_content_only_refreshes(brain: Path, fix: Path, conf: FakeConfluence) -> None:
    run(brain, "ABC-10", fix, confluence=conf)
    mark_design_framed(brain, "Status Rollup AD")
    edit_page(conf, "1000001", version=18)
    result, _ = run(brain, "ABC-10", fix, NEXT, confluence=conf)
    assert sorted(p.name for p in (brain / "raw/confluence/1000001").glob("*.md")) == ["2026-11-20.md"]
    assert result.needs_change == [] and AD not in result.needs_summary
    m = meta(brain, AD)
    assert m["confluence_version"] == 18 and m["synced"] == NEXT and m["changes_version"] == 17


def test_one_page_two_hlds_one_fetch(brain: Path, fix: Path, conf: FakeConfluence) -> None:
    point_hld_at(fix, "HLD-32", "1000001")
    run(brain, "ABC-10", fix, confluence=conf)
    assert conf.calls.count("get 1000001") == 1
    assert sorted(meta(brain, AD)["hld"]) == ["HLD-31", "HLD-32"]
    assert read(brain, MS).count("→ [design](../designs/status-rollup-ad.md)") == 2


def test_handwritten_text_kept_and_no_rename(brain: Path, fix: Path, conf: FakeConfluence) -> None:
    run(brain, "ABC-10", fix, confluence=conf)
    append(brain, AD, summary="My summary.", change="- 2026-11-20, v17: note.", notes="## Decisions\n\nMine.\n")
    before = read(brain, AD)
    edit_page(conf, "1000001", title="Renamed AD", version=18)
    run(brain, "ABC-10", fix, NEXT, confluence=conf)
    text = read(brain, AD)
    assert "My summary." in text and "- 2026-11-20, v17: note." in text and "Mine." in text
    head = before[before.index("## Summary") : before.index("## Source")]
    assert head in text and text.endswith("## Decisions\n\nMine.\n")
    assert meta(brain, AD)["title"] == "Renamed AD"
    assert not (brain / "designs/renamed-ad.md").exists()


def test_confluence_failure_fails_design_only(brain: Path, fix: Path, conf_failing: FakeConfluence) -> None:
    result, _ = run(brain, "ABC-10", fix, confluence=conf_failing)
    assert result.failed == ["1000001: boom"]
    assert (brain / MS).exists() and (brain / AD2).exists() and not (brain / AD).exists()


def test_last_modified_failure_leaves_clause_out(brain: Path, fix: Path, conf: FakeConfluence) -> None:
    def broken(page_id: str) -> str | None:
        raise RuntimeError("search down")

    conf.last_modified = broken  # type: ignore[method-assign]
    result, _ = run(brain, "ABC-10", fix, confluence=conf)
    assert result.failed == []
    assert "v17 (as of 2026-11-20, [copy]" in read(brain, AD)


def test_unlinked_design_kept(brain: Path, fix: Path, conf: FakeConfluence) -> None:
    run(brain, "ABC-10", fix, confluence=conf)
    drop_child(fix, "ABC-10", "HLD-31")
    conf.calls.clear()
    result, _ = run(brain, "ABC-10", fix, NEXT, confluence=conf)
    assert "get 1000001" not in conf.calls
    text = read(brain, AD)
    assert "No longer linked from any tracked milestone (as of 2026-11-21)." in text
    assert meta(brain, AD)["milestones"] == [] and "hld" not in meta(brain, AD)
    assert "status-rollup-ad" not in read(brain, MS)
    assert f"updated {AD}" in result.lines
    conf.calls.clear()
    result, _ = run(brain, None, fix, LATER, confluence=conf)
    assert "get 1000001" not in conf.calls and "get 1000002" in conf.calls
    assert all(AD not in line for line in result.lines)


def test_closed_hld_ignored(brain: Path, fix: Path, conf: FakeConfluence) -> None:
    search = fix / "search-ABC-10.json"
    data = json.loads(search.read_text(encoding="utf-8"))
    for item in data["Issues"]:
        if item["Key"] == "HLD-31":
            item["Status"] = "Discarded"
    search.write_text(json.dumps(data), encoding="utf-8")
    run(brain, "ABC-10", fix, confluence=conf)
    assert not (brain / AD).exists() and "get 1000001" not in conf.calls


def test_missing_images_reported(brain: Path, fix: Path, conf: FakeConfluence) -> None:
    edit_page(
        conf,
        "1000002",
        content="See ![d]({OUT}/d.png)\n",
        warnings=["could not download 1 image(s) (missing Confluence attachment permission)"],
    )
    result, _ = run(brain, "ABC-10", fix, confluence=conf)
    assert result.images_missing == [
        f"{AD2}: 1 (could not download 1 image(s) (missing Confluence attachment permission))"
    ]
    assert (brain / AD2).exists() and result.failed == []
    assert "![d](d.png)" in read(brain, "raw/confluence/1000002/2026-11-20.md")
    again, _ = run(brain, "ABC-10", fix, NEXT, confluence=conf)
    assert again.needs_change == [] and sorted(p.name for p in (brain / "raw/confluence/1000002").glob("*.md")) == [
        "2026-11-20.md"
    ]


def test_jira_description_design(brain: Path, fix: Path, conf: FakeConfluence) -> None:
    result, fetcher = run(brain, "ABC-10", fix, confluence=conf)
    m = meta(brain, JD)
    assert m["design_source"] == "jira" and m["hld"] == ["HLD-33"] and m["title"] == "Milestone flow diagram"
    assert "confluence" not in m and "confluence_version" not in m
    assert m["snapshot"] == "../raw/jira/HLD-33/2026-11-20.md"
    assert "- 2026-11-20: first seen.\n" in read(brain, JD)
    assert "attachments HLD-33" in fetcher.calls
    images = list((brain / "raw/jira/HLD-33/images").iterdir())
    assert len(images) == 1 and images[0].name.endswith("-flow.png")
    assert "](images/" in read(brain, "raw/jira/HLD-33/2026-11-20.md")
    assert JD in result.needs_summary


def test_design_ref_refreshes_only_that_design(brain: Path, fix: Path, conf: FakeConfluence) -> None:
    run(brain, "ABC-10", fix, confluence=conf)
    edit_page(conf, "1000001", version=18, content="New one.\n")
    edit_page(conf, "1000002", version=4, content="New two.\n")
    conf.calls.clear()
    result, _ = run(brain, "status-rollup-ad", fix, NEXT, confluence=conf)
    assert "get 1000001" in conf.calls and "get 1000002" not in conf.calls
    assert f"updated {AD}" in result.lines and f"refreshed {MS}" in result.lines
    assert all(AD2 not in line and JD not in line for line in result.lines)
    assert meta(brain, AD2)["confluence_version"] == 3
    assert "→ [design](../designs/rollup-storage-ad.md)" in read(brain, MS)


def test_resolve_design(brain: Path, fix: Path, conf: FakeConfluence) -> None:
    run(brain, "ABC-10", fix, confluence=conf)
    assert {p.path for p in design_pages(brain)} == {AD, AD2, JD}
    for ref in ("status-rollup-ad", "status rollup ad", "1000001", URL_1):
        found = resolve_design(brain, ref)
        assert found is not None and found.path == AD and found.kind == "confluence" and found.id == "1000001"
    assert resolve_design(brain, "HLD-33").path == JD
    assert resolve_design(brain, "ABC-10") is None
    (brain / "designs/copy.md").write_text(read(brain, AD), encoding="utf-8")
    with pytest.raises(TrackError, match="several"):
        resolve_design(brain, "1000001")


def test_mark_design_framed(brain: Path, fix: Path, conf: FakeConfluence) -> None:
    run(brain, "ABC-10", fix, confluence=conf)
    edit_page(conf, "1000001", version=19, content="Changed.\n")
    run(brain, "ABC-10", fix, NEXT, confluence=conf)
    mark_design_framed(brain, AD.removeprefix("designs/").removesuffix(".md"))
    m = meta(brain, AD)
    assert m["summary_sha256"] == m["changes_sha256"] == m["content_sha256"]
    assert m["changes_snapshot"] == "../raw/confluence/1000001/2026-11-21.md" and m["changes_version"] == 19
    result, _ = run(brain, "ABC-10", fix, NEXT, confluence=conf)
    assert result.needs_change == [] and AD not in result.needs_summary


# -- CLI ---------------------------------------------------------------------------


@pytest.fixture
def cbrain(tmp_path: Path, fix: Path, conf: FakeConfluence, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "cbrain"
    assert main(["init", str(root)]) == 0
    settings = root / ".okf" / "brain.yaml"
    settings.write_text(settings.read_text(encoding="utf-8").replace("teams: []", "teams: [Team X]"), encoding="utf-8")
    monkeypatch.setattr(braincli, "FETCHER_FACTORY", lambda: FakeFetcher(fix))
    monkeypatch.setattr(braincli, "CONFLUENCE_FACTORY", lambda: conf)
    return root


def test_cli_prints_design_lines(cbrain: Path, conf: FakeConfluence, capsys: pytest.CaptureFixture[str]) -> None:
    edit_page(conf, "1000002", content="See ![d]({OUT}/d.png)\n", warnings=["could not download 1 image(s)"])
    assert main(["track", str(cbrain), "ABC-10", "--today", "2026-11-20"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert f"needs summary: {AD}" in out
    assert "skipped: HLD-34: design on Google Doc, not supported yet" in out
    assert f"images missing: {AD2}: 1 (could not download 1 image(s))" in out
    assert out[-1] == "5 created, 0 updated, 0 refreshed, 0 adopted, 0 unchanged, 0 failed"
    assert main(["track-framed", str(cbrain), "status-rollup-ad"]) == 0
    assert capsys.readouterr().out.strip() == f"framed {AD}"
    edit_page(conf, "1000001", version=18, content="Changed.\n")
    assert main(["track", str(cbrain), "ABC-10", "--today", "2026-11-21"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert (
        f"needs change entry: {AD} raw/confluence/1000001/2026-11-20.md raw/confluence/1000001/2026-11-21.md"
        " v17 -> v18"
    ) in out


def test_unconvertible_hld_fails_that_hld_only(
    brain: Path, fix: Path, conf: FakeConfluence, monkeypatch: pytest.MonkeyPatch
) -> None:
    run(brain, "ABC-10", fix, confluence=conf)
    real = designtrack.sources_of

    def flaky(issue):
        if issue.key == "HLD-33":
            raise AdfError("bad node")
        return real(issue)

    monkeypatch.setattr(designtrack, "sources_of", flaky)
    result, _ = run(brain, "ABC-10", fix, NEXT, confluence=conf)
    assert result.failed == ["HLD-33: description could not be converted"]
    assert meta(brain, JD)["milestones"] == ["../milestones/xy-m1-2-1-example-milestone.md"]
    assert f"refreshed {MS}" in result.lines


MS2 = "milestones/xy-m1-2-2-other-milestone.md"


def add_hld_to_other_vm(fix: Path) -> None:
    """HLD-35 under ABC-11 (sibling VM of ABC-10) with page 1000001 as its deliverable."""
    data = json.loads((fix / "HLD-31.json").read_text(encoding="utf-8"))
    data["key"] = "HLD-35"
    data["fields"]["summary"] = "Status rollup storage, other milestone"
    data["fields"]["parent"]["key"] = "ABC-11"
    (fix / "HLD-35.json").write_text(json.dumps(data), encoding="utf-8")
    search = fix / "search-ABC-11.json"
    found = json.loads(search.read_text(encoding="utf-8"))
    found["Issues"].append(
        {"Key": "HLD-35", "Summary": data["fields"]["summary"], "Status": "In Review", "Assignee": "", "Type": "HLD"}
    )
    search.write_text(json.dumps(found), encoding="utf-8")


def test_one_page_two_vms_one_fetch(brain: Path, fix: Path, conf: FakeConfluence) -> None:
    add_hld_to_other_vm(fix)
    run(brain, "ABC-1", fix, confluence=conf, all_milestones=True)
    assert conf.calls.count("get 1000001") == 1
    m = meta(brain, AD)
    assert m["milestones"] == [f"../{MS}", f"../{MS2}"] and m["hld"] == ["HLD-31", "HLD-35"]
    assert "→ [design](../designs/status-rollup-ad.md)" in read(brain, MS2)
    assert not (brain / "designs/status-rollup-ad-2.md").exists()


def test_run_on_one_vm_keeps_the_other_owner(brain: Path, fix: Path, conf: FakeConfluence) -> None:
    add_hld_to_other_vm(fix)
    run(brain, "ABC-10", fix, confluence=conf)
    assert meta(brain, AD)["milestones"] == [f"../{MS}"]
    conf.calls.clear()
    result, _ = run(brain, "ABC-11", fix, NEXT, confluence=conf)
    assert conf.calls.count("get 1000001") == 1 and f"created {MS2}" in result.lines
    m = meta(brain, AD)
    assert m["milestones"] == [f"../{MS}", f"../{MS2}"] and m["hld"] == ["HLD-31", "HLD-35"]
    drop_child(fix, "ABC-11", "HLD-35")  # VM B stops linking it: VM A, not refreshed, stays an owner
    run(brain, "ABC-11", fix, LATER, confluence=conf)
    m = meta(brain, AD)
    assert m["milestones"] == [f"../{MS}"] and m["hld"] == ["HLD-31"]
    assert "No longer linked" not in read(brain, AD)
    assert "status-rollup-ad" not in read(brain, MS2) and "status-rollup-ad" in read(brain, MS)


def _set_hld_status(fix: Path, key: str, status: str) -> None:
    path = fix / f"{key}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["fields"]["status"]["name"] = status
    path.write_text(json.dumps(data), encoding="utf-8")
    search = fix / "search-ABC-10.json"
    found = json.loads(search.read_text(encoding="utf-8"))
    for item in found["Issues"]:
        if item["Key"] == key:
            item["Status"] = status
    search.write_text(json.dumps(found), encoding="utf-8")


def test_jira_design_status_change_is_not_a_content_change(brain: Path, fix: Path, conf: FakeConfluence) -> None:
    run(brain, "ABC-10", fix, confluence=conf)
    sources = meta(brain, JD)["sources"]
    _set_hld_status(fix, "HLD-33", "Approved")
    result, _ = run(brain, "ABC-10", fix, NEXT, confluence=conf)
    log = read(brain, "log.md")
    assert ", 0 designs changed, 0 created" in log
    assert "milestone-flow-diagram changed" not in log
    assert meta(brain, JD)["sources"] == sources
    assert result.needs_change == []


def test_ref_matching_design_and_tracked_page_is_refused(brain: Path, fix: Path, conf: FakeConfluence) -> None:
    from okfmig.frontmatter import set_fields  # noqa: PLC0415

    run(brain, "ABC-10", fix, confluence=conf)
    (brain / MS).write_text(set_fields(read(brain, MS), {"aliases": ["Status Rollup AD"]}), encoding="utf-8")
    with pytest.raises(TrackError) as err:
        run(brain, "Status Rollup AD", fix, NEXT, confluence=conf)
    assert AD in str(err.value) and MS in str(err.value)


def test_change_entry_without_old_version_has_no_version_suffix(brain: Path, fix: Path, conf: FakeConfluence) -> None:
    from okfmig.frontmatter import set_fields  # noqa: PLC0415

    run(brain, "ABC-10", fix, confluence=conf)
    (brain / AD).write_text(set_fields(read(brain, AD), {"changes_version": None}), encoding="utf-8")
    edit_page(conf, "1000001", version=19, content="Changed.\n")
    result, _ = run(brain, "ABC-10", fix, NEXT, confluence=conf)
    assert result.needs_change == [f"{AD} raw/confluence/1000001/2026-11-20.md raw/confluence/1000001/2026-11-21.md"]
