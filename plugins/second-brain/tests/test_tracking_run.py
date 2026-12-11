import json
import shutil
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from confluencefake import FakeConfluence
from jirafake import FakeFetcher
from okfmig import adf
from okfmig.brain import BrainSettings, init_brain
from okfmig.frontmatter import parse
from okfmig.reserved import Entry, is_generated, render_generated_index
from okfmig.tracking import TrackError, TrackOptions, mark_framed, track

FIX = Path(__file__).parent / "fixtures" / "jira"
TODAY = date(2026, 11, 20)
NEXT = date(2026, 11, 21)
SETTINGS = BrainSettings(tracking_teams=("Team X",))
MS = "milestones/xy-m1-2-1-example-milestone.md"
MS2 = "milestones/xy-m1-2-2-other-milestone.md"
INI = "initiatives/xy-m1-2-example-initiative.md"
DESIGNS = ("designs/milestone-flow-diagram.md", "designs/rollup-storage-ad.md", "designs/status-rollup-ad.md")


def design_lines(verb: str) -> list[str]:
    """The lines for the designs of ABC-10's HLDs (see test_design_run.py)."""
    return [f"{verb} {d}" for d in DESIGNS]


@pytest.fixture
def brain(tmp_path: Path) -> Path:
    root = tmp_path / "brain"
    init_brain(root)
    return root


@pytest.fixture
def fix(tmp_path: Path) -> Path:
    return Path(shutil.copytree(FIX, tmp_path / "fixtures"))


def run(brain: Path, ref: str | None, fix: Path, today: date = TODAY, **kw: object):
    fetcher = FakeFetcher(fix, fail=kw.pop("fail", frozenset()))
    result = track(brain, ref, fetcher, SETTINGS, today, TrackOptions(**kw), confluence=FakeConfluence())
    return result, fetcher


def meta(brain: Path, rel: str) -> dict:
    return parse((brain / rel).read_text(encoding="utf-8")).data


def tree(brain: Path) -> dict[str, bytes]:
    return {p.relative_to(brain).as_posix(): p.read_bytes() for p in sorted(brain.rglob("*")) if p.is_file()}


def raw_files(brain: Path) -> list[str]:
    return sorted(p.relative_to(brain).as_posix() for p in (brain / "raw").rglob("*") if p.is_file())


def set_status(fix: Path, key: str, status: str) -> None:
    path = fix / f"{key}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["fields"]["status"]["name"] = status
    path.write_text(json.dumps(data), encoding="utf-8")
    for search in fix.glob("search-*.json"):
        found = json.loads(search.read_text(encoding="utf-8"))
        for item in found["Issues"]:
            if item["Key"] == key:
                item["Status"] = status
        search.write_text(json.dumps(found), encoding="utf-8")


def test_track_vm_creates_pages(brain: Path, fix: Path) -> None:
    result, _ = run(brain, "ABC-10", fix)
    assert (brain / MS).is_file() and (brain / INI).is_file()
    m = meta(brain, MS)
    assert m["jira"] == "ABC-10" and m["type"] == "milestone"
    assert m["aliases"] == ["XY-M1.2.1"]
    assert m["initiative"] == "../initiatives/xy-m1-2-example-initiative.md"
    assert m["teams"] == ["Team Alpha", "Team X"]
    assert m["snapshot"] == "../raw/jira/ABC-10/2026-11-20.md"
    assert m["sources"] == [{"resource": "../raw/jira/ABC-10/2026-11-20.md", "title": "Jira ABC-10 2026-11-20"}]
    assert m["description"] == "Tracked Value Milestone in Jira: XY-M1.2.1: Example Milestone."
    assert m["status_since"] == TODAY and m["synced"] == TODAY
    assert m["timestamp"] == "2026-11-20T00:00:00+00:00"
    body = (brain / MS).read_text(encoding="utf-8")
    for heading in ("## Problem", "## Outcomes", "## Use Cases", "## Success Metrics"):
        assert f"\n{heading}\n" in body
    assert body.index("### Team X") < body.index("### Team Alpha")
    assert "Solution Design, first seen 2026-11-20 (as of 2026-11-20" in body
    assert "[XY-M1.2.1: Example Milestone](../milestones/xy-m1-2-1-example-milestone.md)" in (brain / INI).read_text(
        encoding="utf-8"
    )
    assert meta(brain, INI)["aliases"] == ["XY-M1.2"]
    assert result.needs_framing == [INI, MS]
    assert sorted(result.lines) == [*design_lines("created"), f"created {INI}", f"created {MS}"]
    assert result.failed == [] and result.status_changes == []
    assert not (brain / MS2).exists()


def test_track_initiative_creates_ours_only(brain: Path, fix: Path) -> None:
    run(brain, "ABC-1", fix)
    assert (brain / MS).is_file()
    assert not (brain / MS2).exists()
    text = (brain / INI).read_text(encoding="utf-8")
    assert "| ABC-11 XY-M1.2.2: Other Milestone | To Do | Team Y |  |" in text
    assert "| [XY-M1.2.1: Example Milestone](../milestones/xy-m1-2-1-example-milestone.md) | Solution Design" in text
    assert "| Team Alpha, Team X | yes |" in text


def test_track_all_milestones(brain: Path, fix: Path) -> None:
    run(brain, "ABC-1", fix, all_milestones=True)
    assert (brain / MS).is_file() and (brain / MS2).is_file()
    assert meta(brain, MS2)["teams"] == ["Team Y"]


def test_track_rerun_same_day_is_noop(brain: Path, fix: Path) -> None:
    run(brain, "ABC-1", fix)
    before = tree(brain)
    result, _ = run(brain, "ABC-1", fix)
    assert tree(brain) == before
    assert sorted(result.lines) == [*design_lines("unchanged"), f"unchanged {INI}", f"unchanged {MS}"]


def test_track_rerun_next_day_only_dates(brain: Path, fix: Path) -> None:
    run(brain, "ABC-1", fix)
    before = tree(brain)
    log = (brain / "log.md").read_bytes()
    result, _ = run(brain, "ABC-1", fix, today=NEXT)
    assert raw_files(brain) == sorted(p for p in before if p.startswith("raw/"))
    assert (brain / "log.md").read_bytes() == log
    assert sorted(result.lines) == [*design_lines("refreshed"), f"refreshed {INI}", f"refreshed {MS}"]
    for rel in (INI, MS):
        old = before[rel].decode("utf-8")
        new = (brain / rel).read_text(encoding="utf-8")
        old_lines, new_lines = old.splitlines(), new.splitlines()
        assert len(old_lines) == len(new_lines)
        diff = [(a, b) for a, b in zip(old_lines, new_lines, strict=True) if a != b]
        assert [a.split(":")[0] for a, _ in diff[:2]] == ["timestamp", "synced"]
        assert diff[0] == ("timestamp: '2026-11-20T00:00:00+00:00'", "timestamp: '2026-11-21T00:00:00+00:00'")
        assert diff[1] == ("synced: 2026-11-20", "synced: 2026-11-21")
        assert len(diff) == 4
        assert diff[2][1] == diff[2][0].replace("(as of 2026-11-20,", "(as of 2026-11-21,")
        assert diff[3] == ("As of 2026-11-20.", "As of 2026-11-21.")


def test_track_status_change(brain: Path, fix: Path) -> None:
    run(brain, "ABC-10", fix)
    set_status(fix, "ABC-10", "Delivery")
    result, _ = run(brain, "ABC-10", fix, today=NEXT)
    m = meta(brain, MS)
    assert m["status_since"] == NEXT and m["jira_status"] == "Delivery"
    assert "Delivery, first seen 2026-11-21" in (brain / MS).read_text(encoding="utf-8")
    assert result.status_changes == ["ABC-10: Solution Design -> Delivery"]
    log = (brain / "log.md").read_text(encoding="utf-8")
    assert "* **Track**: ABC-10 Solution Design -> Delivery" in log
    assert "* **Track**: 2 pages updated, 0 created, 0 adopted, 1 status changes" in log
    assert (brain / "raw/jira/ABC-10/2026-11-21.md").is_file()
    assert m["snapshot"] == "../raw/jira/ABC-10/2026-11-21.md"
    assert [s["resource"] for s in m["sources"]] == [
        "../raw/jira/ABC-10/2026-11-20.md",
        "../raw/jira/ABC-10/2026-11-21.md",
    ]


def test_track_keeps_hand_text(brain: Path, fix: Path) -> None:
    run(brain, "ABC-10", fix)
    page = brain / MS
    text = page.read_text(encoding="utf-8")
    text = text.replace("## Problem\n\n", "## Problem\n\nTeams lose track of shared work.\n\n", 1)
    text += "\n## Decisions\n\n- 2026-11-19: Keep one page per milestone.\n"
    page.write_text(text, encoding="utf-8")
    set_status(fix, "ABC-10", "Delivery")
    run(brain, "ABC-10", fix, today=NEXT)
    new = page.read_text(encoding="utf-8")
    assert "## Problem\n\nTeams lose track of shared work.\n\n## Outcomes" in new
    assert new.endswith("\n## Decisions\n\n- 2026-11-19: Keep one page per milestone.\n")


def test_track_unpaired_marker_fails_page_only(brain: Path, fix: Path) -> None:
    run(brain, "ABC-10", fix)
    page = brain / MS
    page.write_text(
        page.read_text(encoding="utf-8").replace("<!-- /okf-track:contributions -->\n", ""), encoding="utf-8"
    )
    broken = page.read_bytes()
    set_status(fix, "ABC-10", "Delivery")
    result, _ = run(brain, "ABC-10", fix, today=NEXT)
    assert page.read_bytes() == broken
    assert len(result.failed) == 1 and result.failed[0].startswith(f"{MS}: ")
    assert "unpaired marker for contributions" in result.failed[0]
    assert not (brain / "raw/jira/ABC-10/2026-11-21.md").exists()
    assert f"updated {INI}" in result.lines
    assert result.status_changes == []


def test_track_fetch_failure_isolated(brain: Path, fix: Path) -> None:
    result, _ = run(brain, "ABC-10", fix, fail={"TEAMX-5"})
    assert not (brain / MS).exists()
    assert not (brain / "raw/jira/ABC-10").exists()
    assert (brain / INI).is_file()
    assert result.failed == ["TEAMX-5: boom"]
    assert result.lines == [f"created {INI}"]
    assert "| ABC-10 XY-M1.2.1: Example Milestone | Solution Design |  |  |" in (brain / INI).read_text(
        encoding="utf-8"
    )


def test_track_fetch_failure_leaves_existing_page(brain: Path, fix: Path) -> None:
    run(brain, "ABC-10", fix)
    before = (brain / MS).read_bytes()
    set_status(fix, "ABC-10", "Delivery")
    result, _ = run(brain, "ABC-10", fix, today=NEXT, fail={"DES-3"})
    assert (brain / MS).read_bytes() == before
    assert result.failed == ["DES-3: boom"]
    assert not (brain / "raw/jira/ABC-10/2026-11-21.md").exists()


def test_track_malformed_reply_is_fetch_failure(brain: Path, fix: Path) -> None:
    (fix / "DES-3.json").write_text('{"fields": {}}', encoding="utf-8")
    result, _ = run(brain, "ABC-10", fix)
    assert not (brain / MS).exists()
    assert len(result.failed) == 1 and result.failed[0].startswith("DES-3: ")
    assert (brain / INI).is_file()


def test_track_filename_clash_gets_suffix(brain: Path, fix: Path) -> None:
    (brain / MS).write_text("---\ntype: milestone\ntitle: Unrelated\n---\n\nHand page.\n", encoding="utf-8")
    result, _ = run(brain, "ABC-10", fix)
    clash = "milestones/xy-m1-2-1-example-milestone-2.md"
    assert meta(brain, clash)["jira"] == "ABC-10"
    assert (brain / MS).read_text(encoding="utf-8").endswith("Hand page.\n")
    assert f"created {clash}" in result.lines


def test_track_refresh_all(brain: Path, fix: Path) -> None:
    run(brain, "ABC-10", fix)
    set_status(fix, "ABC-10", "Delivery")
    result, fetcher = run(brain, None, fix, today=NEXT)
    assert 'search parent = ABC-1 AND issuetype = "Value Milestone"' in fetcher.calls
    assert "search parent = ABC-11" in fetcher.calls
    assert sorted(result.lines) == [*design_lines("refreshed"), f"updated {INI}", f"updated {MS}"]
    assert len(fetcher.calls) == len(set(fetcher.calls))
    assert meta(brain, MS)["jira_status"] == "Delivery"


def test_track_refresh_orphan_milestone(brain: Path, fix: Path) -> None:
    run(brain, "ABC-10", fix)
    (brain / INI).unlink()
    result, fetcher = run(brain, None, fix, today=NEXT)
    assert "search parent = ABC-11" not in fetcher.calls
    assert f"created {INI}" in result.lines


def test_track_alias_conflict_refused(brain: Path, fix: Path) -> None:
    run(brain, "ABC-1", fix, alias="shared")
    before = tree(brain)
    with pytest.raises(TrackError, match="shared"):
        run(brain, "ABC-10", fix, today=NEXT, alias="shared")
    assert tree(brain) == before


def test_track_alias_added(brain: Path, fix: Path) -> None:
    run(brain, "ABC-10", fix, alias="Roll-up")
    assert meta(brain, MS)["aliases"] == ["XY-M1.2.1", "Roll-up"]
    assert meta(brain, INI)["aliases"] == ["XY-M1.2"]


def test_track_refuses_other_issue_types(brain: Path, fix: Path) -> None:
    with pytest.raises(TrackError, match="ABC-20 is a Epic, not an initiative or value milestone"):
        run(brain, "ABC-20", fix)
    assert raw_files(brain) == []


def test_mark_framed(brain: Path, fix: Path) -> None:
    run(brain, "ABC-10", fix)
    assert mark_framed(brain, "XY-M1.2.1") == MS
    m = meta(brain, MS)
    assert m["frame_sha256"] == m["description_sha256"]
    result, _ = run(brain, "ABC-10", fix)
    assert result.needs_framing == [INI]


def test_mark_framed_refuses_without_hash(brain: Path) -> None:
    (brain / MS).write_text("---\ntype: milestone\ntitle: T\njira: ABC-10\n---\n\nx\n", encoding="utf-8")
    with pytest.raises(TrackError, match="description_sha256"):
        mark_framed(brain, "ABC-10")


def test_track_indexes_and_log(brain: Path, fix: Path) -> None:
    result, _ = run(brain, "ABC-10", fix)
    index = (brain / "milestones/index.md").read_text(encoding="utf-8")
    assert "* [XY-M1.2.1: Example Milestone](xy-m1-2-1-example-milestone.md)" in index
    assert "(xy-m1-2-example-initiative.md)" in (brain / "initiatives/index.md").read_text(encoding="utf-8")
    log = (brain / "log.md").read_text(encoding="utf-8")
    assert "* **Track**: 0 pages updated, 2 created, 0 adopted, 0 status changes" in log
    assert result.warnings == []


def test_track_curated_index_gets_missing_entries(brain: Path, fix: Path) -> None:
    (brain / "milestones/index.md").write_text("# Milestones\n\nMy own words.\n", encoding="utf-8")
    run(brain, "ABC-10", fix)
    index = (brain / "milestones/index.md").read_text(encoding="utf-8")
    assert index.startswith("# Milestones\n\nMy own words.\n")
    assert "# Unlisted" in index and "(xy-m1-2-1-example-milestone.md)" in index


def test_track_warns_without_teams(brain: Path, fix: Path) -> None:
    result = track(
        brain, "ABC-10", FakeFetcher(fix), BrainSettings(), TODAY, TrackOptions(), confluence=FakeConfluence()
    )
    assert result.warnings == ["tracking.teams is empty; no epics are marked as yours"]


def test_track_timestamp_from_now(brain: Path, fix: Path) -> None:
    now = datetime(2026, 11, 20, 10, 30, 5, tzinfo=UTC)
    track(brain, "ABC-10", FakeFetcher(fix), SETTINGS, TODAY, TrackOptions(), now=now, confluence=FakeConfluence())
    assert meta(brain, MS)["timestamp"] == "2026-11-20T10:30:05+00:00"


def test_track_vm_ref_keeps_sibling_teams(brain: Path, fix: Path) -> None:
    run(brain, "ABC-1", fix)
    before = (brain / INI).read_bytes()
    log = (brain / "log.md").read_bytes()
    result, _ = run(brain, "ABC-10", fix)
    assert f"unchanged {INI}" in result.lines
    assert (brain / INI).read_bytes() == before
    assert (brain / "log.md").read_bytes() == log
    assert "| ABC-11 XY-M1.2.2: Other Milestone | To Do | Team Y |  |" in before.decode("utf-8")


def test_track_kind_mismatch_fails_page(brain: Path, fix: Path) -> None:
    (brain / "initiatives/odd.md").write_text(
        "---\ntype: initiative\ntitle: Odd\njira: ABC-10\n---\n\nx\n", encoding="utf-8"
    )
    before = (brain / "initiatives/odd.md").read_bytes()
    result, _ = run(brain, None, fix)
    assert result.failed == ["initiatives/odd.md: folder says initiative but ABC-10 is a Value Milestone"]
    assert (brain / "initiatives/odd.md").read_bytes() == before
    assert f"created {INI}" in result.lines
    assert "(../initiatives/odd.md)" not in (brain / INI).read_text(encoding="utf-8")


def test_track_refresh_wrong_type_fails_entry(brain: Path, fix: Path) -> None:
    run(brain, "ABC-10", fix)
    (brain / "milestones/epic.md").write_text(
        "---\ntype: milestone\ntitle: E\njira: ABC-20\n---\n\nx\n", encoding="utf-8"
    )
    set_status(fix, "ABC-10", "Delivery")
    result, _ = run(brain, None, fix, today=NEXT)
    assert result.failed == ["milestones/epic.md: ABC-20 is a Epic, not an initiative or value milestone"]
    assert sorted(result.lines) == [*design_lines("refreshed"), f"updated {INI}", f"updated {MS}"]
    with pytest.raises(TrackError, match="ABC-20 is a Epic"):
        run(brain, "ABC-20", fix, today=NEXT)


def test_track_refresh_moved_milestone(brain: Path, fix: Path) -> None:
    run(brain, "ABC-10", fix)
    search = fix / "search-ABC-1.json"
    data = json.loads(search.read_text(encoding="utf-8"))
    data["Issues"] = [i for i in data["Issues"] if i["Key"] != "ABC-10"]
    search.write_text(json.dumps(data), encoding="utf-8")
    set_status(fix, "ABC-10", "Delivery")
    result, fetcher = run(brain, None, fix, today=NEXT)
    assert f"updated {MS}" in result.lines
    assert meta(brain, MS)["jira_status"] == "Delivery"
    assert len(fetcher.calls) == len(set(fetcher.calls))


def test_track_unconvertible_description_fails_page(brain: Path, fix: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    real = adf._block

    def pathological(node: dict) -> str:
        if node.get("type") == "pathological":
            raise RecursionError("maximum recursion depth exceeded")
        return real(node)

    monkeypatch.setattr(adf, "_block", pathological)
    path = fix / "ABC-10.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["fields"]["description"] = {"type": "doc", "version": 1, "content": [{"type": "pathological"}]}
    path.write_text(json.dumps(data), encoding="utf-8")
    result, _ = run(brain, "ABC-10", fix)
    assert result.failed == ["ABC-10: description could not be converted"]
    assert not (brain / MS).exists()
    assert not (brain / "raw/jira/ABC-10").exists()
    assert result.lines == [f"created {INI}"]


def test_track_updated_only_change_is_not_a_change(brain: Path, fix: Path) -> None:
    run(brain, "ABC-10", fix)
    before = raw_files(brain)
    log = (brain / "log.md").read_bytes()
    path = fix / "ABC-10.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["fields"]["updated"] = "2026-11-21T09:00:00.000+0000"
    path.write_text(json.dumps(data), encoding="utf-8")
    run(brain, "ABC-10", fix, today=NEXT)
    assert raw_files(brain) == before
    assert len(meta(brain, MS)["sources"]) == 1
    assert (brain / "log.md").read_bytes() == log


def test_track_epic_in_vm_project_is_team_not_set(brain: Path, fix: Path) -> None:
    path = fix / "ABC-20.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["fields"]["customfield_15370"] = None
    path.write_text(json.dumps(data), encoding="utf-8")
    run(brain, "ABC-1", fix)
    assert meta(brain, MS)["teams"] == ["Team X", "Team not set"]
    body = (brain / MS).read_text(encoding="utf-8")
    assert "### Team not set\n\n- ABC-20 Build" in body
    assert "Example Program" not in body
    assert "| Team X, Team not set | yes |" in (brain / INI).read_text(encoding="utf-8")


def test_track_blocks_end_with_as_of(brain: Path, fix: Path) -> None:
    run(brain, "ABC-10", fix)
    assert "\n\nAs of 2026-11-20.\n<!-- /okf-track:contributions -->" in (brain / MS).read_text(encoding="utf-8")
    assert "\n\nAs of 2026-11-20.\n<!-- /okf-track:value-milestones -->" in (brain / INI).read_text(encoding="utf-8")


def test_track_same_alias_for_two_new_pages_warns_once(brain: Path, fix: Path) -> None:
    for key in ("ABC-10", "ABC-11"):
        path = fix / f"{key}.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["fields"]["summary"] = "XY-M1.2.9: Twin " + key
        path.write_text(json.dumps(data), encoding="utf-8")
    result, _ = run(brain, "ABC-1", fix, all_milestones=True)
    aliases = [
        meta(brain, p).get("aliases")
        for p in ("milestones/xy-m1-2-9-twin-abc-10.md", "milestones/xy-m1-2-9-twin-abc-11.md")
    ]
    assert aliases == [["XY-M1.2.9"], []]
    assert result.warnings == [
        "alias XY-M1.2.9 is already used by milestones/xy-m1-2-9-twin-abc-10.md; "
        "not added to milestones/xy-m1-2-9-twin-abc-11.md"
    ]


def test_track_creates_root_index_links(brain: Path, fix: Path) -> None:
    run(brain, "ABC-10", fix)
    root = (brain / "index.md").read_text(encoding="utf-8")
    assert "* [initiatives](initiatives/index.md)\n* [milestones](milestones/index.md)\n" in root
    assert is_generated(root)


def test_track_regenerates_generated_root_index(brain: Path, fix: Path) -> None:
    concepts = Entry("concepts", "concepts/index.md", None)
    note = Entry("Readme", "readme.md", "About")
    (brain / "index.md").write_text(render_generated_index("brain", [note], [concepts], True), encoding="utf-8")
    run(brain, "ABC-10", fix)
    subs = [
        concepts,
        Entry("designs", "designs/index.md", None),
        Entry("initiatives", "initiatives/index.md", None),
        Entry("milestones", "milestones/index.md", None),
    ]
    assert (brain / "index.md").read_text(encoding="utf-8") == render_generated_index("brain", [note], subs, True)
    before = tree(brain)
    run(brain, "ABC-10", fix)
    assert tree(brain) == before


def test_track_adds_missing_links_to_curated_root_index(brain: Path, fix: Path) -> None:
    curated = '---\nokf_version: "0.2"\n---\n\n# My brain\n\n- [Milestones](milestones/index.md)\n'
    (brain / "index.md").write_text(curated, encoding="utf-8")
    run(brain, "ABC-10", fix)
    root = (brain / "index.md").read_text(encoding="utf-8")
    assert root.startswith(curated)
    assert root.endswith("# Unlisted\n\n* [initiatives](initiatives/index.md)\n* [designs](designs/index.md)\n")


def test_track_without_jira_base_url_has_no_links(brain: Path, fix: Path) -> None:
    run(brain, "ABC-10", fix)
    assert "jira_url" not in meta(brain, MS)
    body = (brain / MS).read_text(encoding="utf-8")
    assert "- ABC-20 Build the status roll-up, In Progress, Bruno Costa" in body
    assert "/browse/" not in body


def test_track_with_jira_base_url_links_keys(brain: Path, fix: Path) -> None:
    settings = BrainSettings(tracking_teams=("Team X",), tracking_jira_base_url="https://example.atlassian.net/")
    track(brain, "ABC-10", FakeFetcher(fix), settings, TODAY, TrackOptions(), confluence=FakeConfluence())
    assert meta(brain, MS)["jira_url"] == "https://example.atlassian.net/browse/ABC-10"
    assert meta(brain, INI)["jira_url"] == "https://example.atlassian.net/browse/ABC-1"
    body = (brain / MS).read_text(encoding="utf-8")
    assert "- [ABC-20](https://example.atlassian.net/browse/ABC-20) Build the status roll-up" in body
