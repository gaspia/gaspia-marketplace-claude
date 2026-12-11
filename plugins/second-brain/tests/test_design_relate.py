from pathlib import Path

import pytest
from confluencefake import FakeConfluence
from designfix import AD, AD2, NEXT, edit_page, meta, read, run
from okfmig.braincli import main
from okfmig.designtrack import relate
from okfmig.tracking import TrackError

URL_9 = "https://example.atlassian.net/wiki/spaces/ARCH/pages/1000009/Extra+AD"
EXTRA = "designs/extra-ad.md"


@pytest.fixture
def designs_brain(brain: Path, fix: Path, conf: FakeConfluence) -> Path:
    result, _ = run(brain, "ABC-10", fix, confluence=conf, design=URL_9)
    assert result.failed == []
    return brain


def test_part_of_renders_both_sides(designs_brain: Path) -> None:
    changed = relate(designs_brain, "extra-ad", "status-rollup-ad", "part_of", False)
    assert sorted(changed) == [EXTRA, AD]
    assert "Part of: [Status Rollup AD](status-rollup-ad.md)" in read(designs_brain, EXTRA)
    assert "Parts: [Extra AD](extra-ad.md)" in read(designs_brain, AD)
    assert meta(designs_brain, EXTRA)["part_of"] == "status-rollup-ad.md"
    assert "part_of_inferred" not in meta(designs_brain, EXTRA)
    assert meta(designs_brain, EXTRA)["relations_pinned"] == ["status-rollup-ad.md"]
    assert meta(designs_brain, AD)["relations_pinned"] == ["extra-ad.md"]


def test_part_of_replaces_and_refreshes_old_whole(designs_brain: Path) -> None:
    relate(designs_brain, "extra-ad", "status-rollup-ad", "part_of", False)
    changed = relate(designs_brain, "extra-ad", "rollup-storage-ad", "part_of", False)
    assert AD in changed
    assert "Parts:" not in read(designs_brain, AD)
    assert "Parts: [Extra AD](extra-ad.md)" in read(designs_brain, AD2)
    assert meta(designs_brain, EXTRA)["part_of"] == "rollup-storage-ad.md"


def test_related_both_sides_and_idempotent(designs_brain: Path) -> None:
    relate(designs_brain, "extra-ad", "status-rollup-ad", "related", False)
    assert "Related: [Status Rollup AD](status-rollup-ad.md)" in read(designs_brain, EXTRA)
    assert "Related: [Extra AD](extra-ad.md)" in read(designs_brain, AD)
    assert relate(designs_brain, "extra-ad", "status-rollup-ad", "related", False) == []


def test_inferred_marked(designs_brain: Path) -> None:
    relate(designs_brain, "extra-ad", "status-rollup-ad", "related", True)
    assert "Related: [Status Rollup AD](status-rollup-ad.md) (inferred)" in read(designs_brain, EXTRA)
    assert "Related: [Extra AD](extra-ad.md) (inferred)" in read(designs_brain, AD)
    assert meta(designs_brain, EXTRA)["related_inferred"] == ["status-rollup-ad.md"]
    assert "relations_pinned" not in meta(designs_brain, EXTRA)
    relate(designs_brain, "extra-ad", "status-rollup-ad", "part_of", True)
    assert "Part of: [Status Rollup AD](status-rollup-ad.md) (inferred)" in read(designs_brain, EXTRA)
    assert meta(designs_brain, EXTRA)["part_of_inferred"] is True


def test_set_by_hand_clears_inferred_mark(designs_brain: Path) -> None:
    relate(designs_brain, "extra-ad", "status-rollup-ad", "related", True)
    relate(designs_brain, "extra-ad", "status-rollup-ad", "related", False)
    assert "(inferred)" not in read(designs_brain, EXTRA)
    assert "related_inferred" not in meta(designs_brain, AD)


def test_inferred_refused_on_pinned_pair(designs_brain: Path) -> None:
    relate(designs_brain, "extra-ad", "status-rollup-ad", "unrelate", False)
    before = read(designs_brain, EXTRA)
    with pytest.raises(TrackError):
        relate(designs_brain, "extra-ad", "status-rollup-ad", "related", True)
    assert read(designs_brain, EXTRA) == before


def test_cycle_refused(designs_brain: Path) -> None:
    relate(designs_brain, "extra-ad", "status-rollup-ad", "part_of", False)
    relate(designs_brain, "status-rollup-ad", "rollup-storage-ad", "part_of", False)
    with pytest.raises(TrackError, match="cycle"):
        relate(designs_brain, "rollup-storage-ad", "extra-ad", "part_of", False)
    with pytest.raises(TrackError):
        relate(designs_brain, "extra-ad", "extra-ad", "related", False)


def test_unrelate_removes_block_when_empty(designs_brain: Path) -> None:
    relate(designs_brain, "extra-ad", "status-rollup-ad", "part_of", False)
    relate(designs_brain, "extra-ad", "status-rollup-ad", "related", False)
    changed = relate(designs_brain, "status-rollup-ad", "extra-ad", "unrelate", False)
    assert sorted(changed) == [EXTRA, AD]
    for page in (AD, EXTRA):
        assert "Related designs" not in read(designs_brain, page)
        m = meta(designs_brain, page)
        assert not {"part_of", "related", "related_inferred", "part_of_inferred"} & set(m)


def test_unknown_and_non_design_refs_refused(designs_brain: Path) -> None:
    with pytest.raises(TrackError):
        relate(designs_brain, "extra-ad", "nope", "related", False)
    with pytest.raises(TrackError):
        relate(designs_brain, "ABC-10", "extra-ad", "related", False)


def test_track_rerenders_block_for_new_part(designs_brain: Path, fix: Path, conf: FakeConfluence) -> None:
    relate(designs_brain, "extra-ad", "status-rollup-ad", "part_of", False)
    edit_page(conf, "1000001", version=9, content="Changed.\n")
    run(designs_brain, "ABC-10", fix, NEXT, confluence=conf)
    assert "Parts: [Extra AD](extra-ad.md)" in read(designs_brain, AD)
    assert meta(designs_brain, AD)["relations_pinned"] == ["extra-ad.md"]


def test_cli(designs_brain: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["track-relate", str(designs_brain), "extra-ad", "--part-of", "status-rollup-ad"])
    assert code == 0
    assert capsys.readouterr().out.splitlines() == [f"related {EXTRA}", f"related {AD}"]
    assert main(["track-relate", str(designs_brain), "extra-ad", "--related", "extra-ad"]) == 1
    assert "refused:" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        main(["track-relate", str(designs_brain), "extra-ad"])


def test_broken_peer_changes_nothing(designs_brain: Path) -> None:
    path = designs_brain / AD
    path.write_text(read(designs_brain, AD) + "\n<!-- okf-track:related -->\n", encoding="utf-8")
    before = {p: read(designs_brain, p) for p in (AD, EXTRA)}
    with pytest.raises(TrackError):
        relate(designs_brain, "extra-ad", "status-rollup-ad", "related", False)
    assert {p: read(designs_brain, p) for p in (AD, EXTRA)} == before


def test_broken_subject_changes_nothing(designs_brain: Path) -> None:
    path = designs_brain / EXTRA
    text = read(designs_brain, EXTRA)
    path.write_text(text + "\n<!-- okf-track:related -->\n", encoding="utf-8")
    before = {p: read(designs_brain, p) for p in (AD, EXTRA)}
    with pytest.raises(TrackError):
        relate(designs_brain, "extra-ad", "status-rollup-ad", "related", False)
    assert {p: read(designs_brain, p) for p in (AD, EXTRA)} == before


def test_inferred_part_of_does_not_replace_hand_set_parent(designs_brain: Path) -> None:
    relate(designs_brain, "extra-ad", "status-rollup-ad", "part_of", False)
    with pytest.raises(TrackError):
        relate(designs_brain, "extra-ad", "rollup-storage-ad", "part_of", True)
    assert meta(designs_brain, EXTRA)["part_of"] == "status-rollup-ad.md"
    with pytest.raises(TrackError):
        relate(designs_brain, "extra-ad", "status-rollup-ad", "unrelate", True)
    assert meta(designs_brain, EXTRA)["part_of"] == "status-rollup-ad.md"
