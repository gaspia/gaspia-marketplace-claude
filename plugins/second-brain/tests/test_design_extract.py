from pathlib import Path

import pytest
from confluencefake import FakeConfluence
from designfix import AD, NEXT, TODAY, edit_page, meta, read, run
from okfmig.braincli import main
from okfmig.designtrack import extract_target, mark_extracted
from okfmig.tracking import TrackError

SNAP = "raw/confluence/1000001/2026-11-20.md"


@pytest.fixture
def designs_brain(brain: Path, fix: Path, conf: FakeConfluence) -> Path:
    result, _ = run(brain, "ABC-10", fix, confluence=conf)
    assert result.failed == []
    for rel in ("decisions/use-events.md", "concepts/asset-catalog.md"):
        (brain / rel).parent.mkdir(exist_ok=True)
        (brain / rel).write_text(f"---\ntitle: {Path(rel).stem.title()}\n---\n\nBody.\n", encoding="utf-8")
    return brain


def test_extract_prints_target_without_fetch(designs_brain: Path, fix: Path, conf: FakeConfluence) -> None:
    conf.calls.clear()
    result, fetcher = run(designs_brain, "status-rollup-ad", fix, confluence=conf, extract=True)
    assert result.lines == [f"extract: {AD} {SNAP}"]
    assert fetcher.calls == [] and conf.calls == []


def test_mark_extracted_merges(designs_brain: Path) -> None:
    mark_extracted(designs_brain, "status-rollup-ad", ["decisions/use-events.md"], TODAY)
    mark_extracted(designs_brain, "status-rollup-ad", ["concepts/asset-catalog.md"], NEXT)
    text = read(designs_brain, AD)
    assert "[Use-Events](../decisions/use-events.md)" in text and "asset-catalog.md" in text
    assert text.index("use-events.md") < text.index("asset-catalog.md")
    assert "Last extracted 2026-11-21, from v17." in text
    data = meta(designs_brain, AD)
    assert data["extracted_sha256"] == data["content_sha256"]
    assert data["extracted_snapshot"] == data["snapshot"]
    mark_extracted(designs_brain, "status-rollup-ad", ["decisions/use-events.md"], NEXT)
    assert read(designs_brain, AD).count("use-events.md") == 1


def test_superseded_marker(designs_brain: Path) -> None:
    (designs_brain / "decisions/use-events.md").write_text(
        "---\ntitle: Use events\nsuperseded: decisions/other.md\n---\n\nBody.\n", encoding="utf-8"
    )
    mark_extracted(designs_brain, "status-rollup-ad", ["decisions/use-events.md"], TODAY)
    assert "[Use events](../decisions/use-events.md) (superseded)" in read(designs_brain, AD)


def test_missing_page_refused_nothing_written(designs_brain: Path) -> None:
    before = read(designs_brain, AD)
    with pytest.raises(TrackError):
        mark_extracted(designs_brain, "status-rollup-ad", ["decisions/use-events.md", "decisions/nope.md"], TODAY)
    assert read(designs_brain, AD) == before


def test_previous_reported_after_extraction(designs_brain: Path, fix: Path, conf: FakeConfluence) -> None:
    mark_extracted(designs_brain, "status-rollup-ad", ["decisions/use-events.md"], TODAY)
    edit_page(conf, "1000001", version=18, content="Changed text.")
    run(designs_brain, "ABC-10", fix, NEXT, confluence=conf)
    new = meta(designs_brain, AD)["snapshot"].removeprefix("../")
    assert extract_target(designs_brain, "status-rollup-ad") == (AD, new, SNAP)
    result, _ = run(designs_brain, "status-rollup-ad", fix, confluence=conf, extract=True)
    assert result.lines == [f"extract: {AD} {new} previous: {SNAP}"]


def test_extract_refused_for_milestone(designs_brain: Path, fix: Path, conf: FakeConfluence) -> None:
    with pytest.raises(TrackError):
        run(designs_brain, "ABC-10", fix, confluence=conf, extract=True)
    with pytest.raises(TrackError):
        run(designs_brain, None, fix, confluence=conf, extract=True)
    with pytest.raises(TrackError):
        extract_target(designs_brain, "ABC-10")


def test_cli(designs_brain: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code = main(
        ["track-extracted", str(designs_brain), "status-rollup-ad", "decisions/use-events.md", "--today", "2026-11-21"]
    )
    assert code == 0 and capsys.readouterr().out.strip() == f"extracted {AD}"
    assert main(["track-extracted", str(designs_brain), "ABC-10", "decisions/use-events.md"]) == 1
    assert main(["track-extracted", str(designs_brain), "status-rollup-ad", "decisions/nope.md"]) == 1


def test_existing_entry_gains_superseded_marker(designs_brain: Path) -> None:
    mark_extracted(designs_brain, "status-rollup-ad", ["decisions/use-events.md"], TODAY)
    (designs_brain / "decisions/use-events.md").write_text(
        "---\ntitle: Use events\nsuperseded: decisions/other.md\n---\n\nBody.\n", encoding="utf-8"
    )
    mark_extracted(designs_brain, "status-rollup-ad", ["concepts/asset-catalog.md"], NEXT)
    assert "(../decisions/use-events.md) (superseded)" in read(designs_brain, AD)


def test_awkward_title_round_trips(designs_brain: Path) -> None:
    (designs_brain / "decisions/use-events.md").write_text(
        "---\ntitle: Use [events] (v2)\n---\n\nBody.\n", encoding="utf-8"
    )
    mark_extracted(designs_brain, "status-rollup-ad", ["decisions/use-events.md"], TODAY)
    first = read(designs_brain, AD)
    mark_extracted(designs_brain, "status-rollup-ad", ["concepts/asset-catalog.md"], NEXT)
    mark_extracted(designs_brain, "status-rollup-ad", ["concepts/asset-catalog.md"], NEXT)
    text = read(designs_brain, AD)
    line = r"- [Use \[events\] (v2)](../decisions/use-events.md)"
    assert line in first and line in text and text.count("use-events.md") == 1


@pytest.mark.parametrize(
    "rel", ["../outside.md", "decisions/../../outside.md", "ABSOLUTE", "designs/status-rollup-ad.md"]
)
def test_extracted_page_outside_decisions_or_concepts_refused(designs_brain: Path, rel: str) -> None:
    outside = designs_brain.parent / "outside.md"
    outside.write_text("---\ntitle: Outside\n---\n\nBody.\n", encoding="utf-8")
    rel = str(outside) if rel == "ABSOLUTE" else rel
    before = read(designs_brain, AD)
    with pytest.raises(TrackError):
        mark_extracted(designs_brain, "status-rollup-ad", [rel], TODAY)
    assert read(designs_brain, AD) == before
