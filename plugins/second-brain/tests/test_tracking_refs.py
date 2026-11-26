from pathlib import Path

import pytest
from okfmig.tracking import TrackError, alias_owner, resolve_ref, tracked_pages


def _page(brain: Path, folder: str, stem: str, fm: str) -> None:
    d = brain / folder
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{stem}.md").write_text(f"---\n{fm}---\n\n# Body\n", encoding="utf-8")


@pytest.fixture
def brain(tmp_path: Path) -> Path:
    _page(
        tmp_path, "milestones", "xy-m1-2-1", "title: Search Revamp\njira: ABC-10\naliases:\n  - XY-M1.2.1\n  - Revamp\n"
    )
    _page(tmp_path, "initiatives", "north-star", "title: North Star Work\njira: ABC-1\naliases: NS\n")
    return tmp_path


def test_resolve_key_and_url(brain: Path) -> None:
    assert resolve_ref(brain, "TEAMX-5") == "TEAMX-5"
    assert resolve_ref(brain, "https://example.atlassian.net/browse/ABC-77?x=1") == "ABC-77"


def test_resolve_alias_case_insensitive(brain: Path) -> None:
    assert resolve_ref(brain, "xy-m1.2.1") == "ABC-10"
    assert resolve_ref(brain, " ns ") == "ABC-1"


def test_resolve_title_and_stem(brain: Path) -> None:
    assert resolve_ref(brain, "search revamp") == "ABC-10"
    assert resolve_ref(brain, "North-Star") == "ABC-1"


def test_resolve_ambiguous_lists_paths(brain: Path) -> None:
    _page(brain, "initiatives", "other", "title: Other\njira: ABC-2\naliases: [revamp]\n")
    with pytest.raises(TrackError) as exc:
        resolve_ref(brain, "Revamp")
    assert "milestones/xy-m1-2-1.md\n" in str(exc.value) + "\n"
    assert "initiatives/other.md" in str(exc.value)


def test_resolve_unknown_refused(brain: Path) -> None:
    with pytest.raises(TrackError, match="no tracked page matches nope"):
        resolve_ref(brain, "nope")


def test_tracked_pages_skips_pages_without_jira(brain: Path) -> None:
    _page(brain, "initiatives", "plain", "title: Plain\n")
    _page(brain, "initiatives", "index", "title: Idx\njira: ABC-3\n")
    (brain / "initiatives" / "broken.md").write_text("---\n: [\n---\n", encoding="utf-8")
    pages = tracked_pages(brain)
    assert sorted(p.key for p in pages) == ["ABC-1", "ABC-10"]
    ns = next(p for p in pages if p.key == "ABC-1")
    assert ns.aliases == ("NS",) and ns.path == "initiatives/north-star.md"
    assert alias_owner(brain, "xy-m1.2.1") == "milestones/xy-m1-2-1.md"
    assert alias_owner(brain, "zzz") is None
