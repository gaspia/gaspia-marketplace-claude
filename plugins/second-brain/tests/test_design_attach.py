from pathlib import Path

import pytest
from confluencefake import FakeConfluence
from designfix import AD, LATER, MS, NEXT, edit_page, meta, read, run
from jirafake import FakeFetcher
from okfmig import braincli
from okfmig.brain import WORKDIR
from okfmig.braincli import main
from okfmig.designtrack import resolve_design
from okfmig.frontmatter import set_fields
from okfmig.tracking import TrackError

URL_9 = "https://example.atlassian.net/wiki/spaces/ARCH/pages/1000009/Extra+AD"
EXTRA = "designs/extra-ad.md"
INI = "initiatives/xy-m1-2-example-initiative.md"
MS2 = "milestones/xy-m1-2-2-other-milestone.md"
UNLINKED = "No longer linked from any tracked milestone"


def test_attach_to_vm_and_kept(brain: Path, fix: Path, conf: FakeConfluence) -> None:
    result, _ = run(brain, "ABC-10", fix, confluence=conf, design=URL_9)
    assert f"created {EXTRA}" in result.lines and result.failed == []
    assert "- Design (attached): [Extra AD](../designs/extra-ad.md)" in read(brain, MS)
    m = meta(brain, EXTRA)
    assert m["milestones"] == [f"../{MS}"] and m["attached"] == [f"../{MS}"] and m["initiatives"] == []
    assert m["confluence"] == "1000009" and "hld" not in m
    assert conf.calls.count("get 1000009") == 1
    conf.calls.clear()
    run(brain, "ABC-10", fix, NEXT, confluence=conf)
    assert "get 1000009" in conf.calls
    assert "- Design (attached): [Extra AD](../designs/extra-ad.md)" in read(brain, MS)
    assert meta(brain, EXTRA)["milestones"] == [f"../{MS}"] and UNLINKED not in read(brain, EXTRA)


def test_attach_to_initiative(brain: Path, fix: Path, conf: FakeConfluence) -> None:
    result, _ = run(brain, "ABC-1", fix, confluence=conf, design=URL_9)
    assert result.failed == []
    assert "<!-- okf-track:designs -->\n- [Extra AD](../designs/extra-ad.md)\n" in read(brain, INI)
    m = meta(brain, EXTRA)
    assert m["initiatives"] == [f"../{INI}"] and m["attached"] == [f"../{INI}"] and m["milestones"] == []
    assert "Tracked by: [XY-M1.2 Example Initiative](../initiatives/xy-m1-2-example-initiative.md)." in read(
        brain, EXTRA
    )
    assert "extra-ad" not in read(brain, MS)


def test_initiative_design_refreshed_with_its_initiative(brain: Path, fix: Path, conf: FakeConfluence) -> None:
    run(brain, "ABC-1", fix, confluence=conf, design=URL_9)
    edit_page(conf, "1000009", version=3, content="Changed.\n")
    conf.calls.clear()
    result, _ = run(brain, "ABC-1", fix, NEXT, confluence=conf)
    assert "get 1000009" in conf.calls and f"updated {EXTRA}" in result.lines
    assert meta(brain, EXTRA)["confluence_version"] == 3
    assert meta(brain, EXTRA)["initiatives"] == [f"../{INI}"] and UNLINKED not in read(brain, EXTRA)
    conf.calls.clear()
    run(brain, "ABC-10", fix, LATER, confluence=conf)  # the initiative is not refreshed: it stays an owner
    assert meta(brain, EXTRA)["initiatives"] == [f"../{INI}"]


def test_initiative_designs_list_their_parts(brain: Path, fix: Path, conf: FakeConfluence) -> None:
    run(brain, "ABC-1", fix, confluence=conf, design=URL_9)
    assert (brain / AD).exists()
    path = brain / AD
    path.write_text(set_fields(path.read_text(encoding="utf-8"), {"part_of": "extra-ad.md"}), encoding="utf-8")
    run(brain, "ABC-1", fix, NEXT, confluence=conf)
    assert "- [Extra AD](../designs/extra-ad.md)\n  - [Status Rollup AD](../designs/status-rollup-ad.md)\n" in read(
        brain, INI
    )


def test_initiative_without_designs_says_none(brain: Path, fix: Path, conf: FakeConfluence) -> None:
    run(brain, "ABC-1", fix, confluence=conf)
    assert "<!-- okf-track:designs -->\nNone.\n" in read(brain, INI)


def test_attach_same_page_to_two_vms(brain: Path, fix: Path, conf: FakeConfluence) -> None:
    run(brain, "ABC-10", fix, confluence=conf, design=URL_9)
    run(brain, "ABC-11", fix, NEXT, confluence=conf, design=URL_9)
    m = meta(brain, EXTRA)
    assert m["milestones"] == [f"../{MS}", f"../{MS2}"] and m["attached"] == [f"../{MS}", f"../{MS2}"]
    assert "- Design (attached): [Extra AD](../designs/extra-ad.md)" in read(brain, MS2)
    assert not (brain / "designs/extra-ad-2.md").exists()


@pytest.mark.parametrize(
    ("ref", "url", "match"),
    [
        ("ABC-20", URL_9, "not an initiative or value milestone"),
        ("ABC-10", "https://example.atlassian.net/wiki/x/AbCdEf", "page id"),
        ("ABC-10", "https://example.com/doc/1000009", "page id"),
        (None, URL_9, "needs a"),
    ],
)
def test_attach_refused(  # noqa: PLR0913, PLR0917
    brain: Path, fix: Path, conf: FakeConfluence, ref: str | None, url: str, match: str
) -> None:
    with pytest.raises(TrackError, match=match):
        run(brain, ref, fix, confluence=conf, design=url)
    assert not (brain / MS).exists() and not (brain / EXTRA).exists()


def test_attach_refused_for_design_ref(brain: Path, fix: Path, conf: FakeConfluence) -> None:
    run(brain, "ABC-10", fix, confluence=conf)
    with pytest.raises(TrackError, match="needs a"):
        run(brain, "status-rollup-ad", fix, NEXT, confluence=conf, design=URL_9)


def test_attach_refused_when_page_unreadable(brain: Path, fix: Path, conf: FakeConfluence) -> None:
    conf.fail.add("1000009")
    with pytest.raises(TrackError, match="1000009"):
        run(brain, "ABC-10", fix, confluence=conf, design=URL_9)
    assert not (brain / MS).exists() and not (brain / EXTRA).exists()
    with pytest.raises(TrackError, match="1000009"):
        run(brain, "ABC-10", fix, design=URL_9)  # no Confluence access


def test_detach(brain: Path, fix: Path, conf: FakeConfluence) -> None:
    run(brain, "ABC-10", fix, confluence=conf, design=URL_9)
    run(brain, "ABC-11", fix, confluence=conf, design=URL_9)
    run(brain, "ABC-10", fix, NEXT, confluence=conf, no_design="Extra AD")
    m = meta(brain, EXTRA)
    assert m["milestones"] == [f"../{MS2}"] and m["attached"] == [f"../{MS2}"]
    assert "extra-ad" not in read(brain, MS) and "extra-ad" in read(brain, MS2)
    with pytest.raises(TrackError, match="not a design of"):
        run(brain, "ABC-10", fix, NEXT, confluence=conf, no_design="extra-ad")
    conf.calls.clear()
    run(brain, "ABC-11", fix, LATER, confluence=conf, no_design=URL_9)
    m = meta(brain, EXTRA)
    assert m["milestones"] == [] and "attached" not in m
    assert f"{UNLINKED} (as of 2026-11-22)." in read(brain, EXTRA)
    assert "get 1000009" not in conf.calls and "extra-ad" not in read(brain, MS2)


def test_detach_from_initiative(brain: Path, fix: Path, conf: FakeConfluence) -> None:
    run(brain, "ABC-1", fix, confluence=conf, design=URL_9)
    run(brain, "ABC-1", fix, NEXT, confluence=conf, no_design="extra-ad")
    assert meta(brain, EXTRA)["initiatives"] == [] and "<!-- okf-track:designs -->\nNone.\n" in read(brain, INI)
    assert UNLINKED in read(brain, EXTRA)


def test_detach_refusals(brain: Path, fix: Path, conf: FakeConfluence) -> None:
    run(brain, "ABC-10", fix, confluence=conf)
    with pytest.raises(TrackError, match="detach it in Jira"):
        run(brain, "ABC-10", fix, NEXT, confluence=conf, no_design="status-rollup-ad")
    with pytest.raises(TrackError, match="no design page"):
        run(brain, "ABC-10", fix, NEXT, confluence=conf, no_design="nothing-ad")
    with pytest.raises(TrackError, match="needs a"):
        run(brain, None, fix, NEXT, confluence=conf, no_design="status-rollup-ad")
    assert meta(brain, AD)["milestones"] == [f"../{MS}"]


def test_attach_also_hld_linked_then_detach_refused(brain: Path, fix: Path, conf: FakeConfluence) -> None:
    run(brain, "ABC-10", fix, confluence=conf, design=URL_9.replace("1000009/Extra+AD", "1000001/X"))
    m = meta(brain, AD)
    assert m["attached"] == [f"../{MS}"] and m["hld"] == ["HLD-31"] and m["milestones"] == [f"../{MS}"]
    assert "Design (attached)" not in read(brain, MS)
    with pytest.raises(TrackError, match="detach it in Jira"):
        run(brain, "ABC-10", fix, NEXT, confluence=conf, no_design="status-rollup-ad")


def test_alias_on_design_and_conflict(brain: Path, fix: Path, conf: FakeConfluence) -> None:
    run(brain, "ABC-10", fix, confluence=conf)
    run(brain, "status-rollup-ad", fix, NEXT, confluence=conf, alias="Rollup AD")
    assert meta(brain, AD)["aliases"] == ["Rollup AD"]
    assert resolve_design(brain, "rollup ad").path == AD
    run(brain, "Rollup AD", fix, NEXT, confluence=conf, alias="Rollup AD")  # its own alias: accepted, not doubled
    assert meta(brain, AD)["aliases"] == ["Rollup AD"]
    with pytest.raises(TrackError, match="already used by milestones/"):
        run(brain, "status-rollup-ad", fix, NEXT, confluence=conf, alias="XY-M1.2.1")
    with pytest.raises(TrackError, match=f"already used by {AD}"):
        run(brain, "ABC-10", fix, NEXT, confluence=conf, alias="rollup ad")
    with pytest.raises(TrackError, match=f"already used by {AD}"):
        run(brain, "rollup-storage-ad", fix, NEXT, confluence=conf, alias="Rollup AD")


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


def test_cli_design_flags(cbrain: Path, capsys: pytest.CaptureFixture[str]) -> None:
    day = ["--today", "2026-11-20"]
    assert main(["track", str(cbrain), "ABC-10", "--design", "https://example.atlassian.net/wiki/x/AbC", *day]) == 1
    assert "refused:" in capsys.readouterr().err
    assert main(["track", str(cbrain), "ABC-10", "--design", URL_9, *day]) == 0
    assert f"created {EXTRA}" in capsys.readouterr().out.splitlines()
    assert main(["track", str(cbrain), "ABC-10", "--no-design", "extra-ad", *day]) == 0
    assert "extra-ad" not in read(cbrain, MS)
    assert main(["track", str(cbrain), "extra-ad", "--alias", "Extra", *day]) == 0
    assert meta(cbrain, EXTRA)["aliases"] == ["Extra"]


def test_hld_detach_refusal_with_adopt_writes_nothing(brain: Path, fix: Path, conf: FakeConfluence) -> None:
    run(brain, "ABC-10", fix, confluence=conf, design=URL_9.replace("1000009/Extra+AD", "1000001/X"))
    (brain / INI).unlink()  # the initiative is created again in the next run, so it can adopt a project page
    project = "projects/example-initiative.md"
    (brain / project).write_text("---\ntype: project\ntitle: Example initiative\n---\n\nNotes.\n", encoding="utf-8")
    before = {p: p.read_bytes() for p in brain.rglob("*") if p.is_file()}
    with pytest.raises(TrackError, match="detach it in Jira"):
        run(brain, "ABC-10", fix, NEXT, confluence=conf, no_design="status-rollup-ad", adopt={"ABC-1": project})
    assert {p: p.read_bytes() for p in brain.rglob("*") if p.is_file()} == before


def test_unreadable_attach_leaves_no_workdir(brain: Path, fix: Path, conf: FakeConfluence) -> None:
    conf.fail.add("1000009")
    with pytest.raises(TrackError):
        run(brain, "ABC-10", fix, confluence=conf, design=URL_9)
    assert not (brain / WORKDIR / "designs" / "confluence-1000009").exists()
