import json
import re
import shutil
from datetime import date
from pathlib import Path

import pytest
from confluencefake import FakeConfluence
from jirafake import FakeFetcher
from okfmig.brain import BrainSettings, init_brain
from okfmig.frontmatter import parse
from okfmig.reserved import Entry, render_generated_index
from okfmig.tasks import Task, TaskSource, TaskStore, load_store, save_store
from okfmig.tracking import TrackError, TrackOptions, adopt_page, track

FIX = Path(__file__).parent / "fixtures" / "jira"
TODAY = date(2026, 11, 20)
SETTINGS = BrainSettings(tracking_teams=("Team X",))
OLD = "projects/m1-2-1-example.md"
NEW = "milestones/m1-2-1-example.md"
CREATED = "milestones/xy-m1-2-1-example-milestone.md"

PROJECT = """\
---
type: project
subtype: value-milestone
title: M1.2.1 Example milestone notes
status: inferred
aliases:
  - Example VM
tags: [delivery]
productboard: https://example.com/pb/1
sources:
  - resource: ../raw/notes/example.md
    title: Example notes
---

# M1.2.1 Example milestone notes

## Goal

Ship the example roll-up to [Team X](../areas/team-x.md) [1].

## Status

Testing in progress.

## People

- [Ana Silva](../people/ana-silva.md)

# Citations

1. [Example notes](../raw/notes/example.md)
"""

AREA = """\
---
type: area
title: Team X
---

# Team X

Working on [the example milestone](../projects/m1-2-1-example.md#goal).
"""


@pytest.fixture
def brain(tmp_path: Path) -> Path:
    root = tmp_path / "brain"
    init_brain(root)
    (root / "projects").mkdir(exist_ok=True)
    (root / "areas").mkdir(exist_ok=True)
    (root / "people").mkdir(exist_ok=True)
    (root / "raw" / "notes").mkdir(parents=True, exist_ok=True)
    (root / OLD).write_text(PROJECT, encoding="utf-8")
    (root / "areas" / "team-x.md").write_text(AREA, encoding="utf-8")
    (root / "people" / "ana-silva.md").write_text("---\ntype: person\ntitle: Ana Silva\n---\n", encoding="utf-8")
    (root / "raw" / "notes" / "example.md").write_text("Example notes.\n", encoding="utf-8")
    source = TaskSource("notes/example.md", "raw/notes/example.md", "ship it")
    task = Task("t1", "Ship it", "Ana Silva", "open", None, [source], OLD, [], [], "2026-11-01", "2026-11-01", None)
    other = Task(
        "t2", "Other", "Ana Silva", "open", None, [source], "areas/team-x.md", [], [], "2026-11-01", "2026-11-01", None
    )
    save_store(root, TaskStore(tasks={"t1": task, "t2": other}))
    return root


@pytest.fixture
def fix(tmp_path: Path) -> Path:
    return Path(shutil.copytree(FIX, tmp_path / "fixtures"))


def run(brain: Path, fix: Path, **kw: object):
    return track(brain, "ABC-10", FakeFetcher(fix), SETTINGS, TODAY, TrackOptions(**kw), confluence=FakeConfluence())


def tree(brain: Path) -> dict[str, bytes]:
    return {p.relative_to(brain).as_posix(): p.read_bytes() for p in sorted(brain.rglob("*")) if p.is_file()}


def test_track_asks_before_creating(brain: Path, fix: Path) -> None:
    before = tree(brain)
    result = run(brain, fix)
    assert [c.key for c in result.adopt_needed] == ["ABC-10"]
    candidate = result.adopt_needed[0]
    assert candidate.summary == "XY-M1.2.1: Example Milestone"
    assert [h[0] for h in candidate.hits] == [OLD]
    assert candidate.hits[0][1] == "M1.2.1 Example milestone notes"
    assert tree(brain) == before


def test_track_adopts(brain: Path, fix: Path) -> None:
    result = run(brain, fix, adopt={"ABC-10": OLD})
    assert not result.adopt_needed and not result.failed
    assert not (brain / OLD).exists()
    assert not (brain / CREATED).exists()
    text = (brain / NEW).read_text(encoding="utf-8")
    data = parse(text).data
    assert data["type"] == "milestone" and "subtype" not in data and data["jira"] == "ABC-10"
    assert data["status"] == "inferred" and data["productboard"] == "https://example.com/pb/1"
    assert data["tags"] == ["delivery"] and "Example VM" in data["aliases"]
    assert data["sources"][0] == {"resource": "../raw/notes/example.md", "title": "Example notes"}
    assert "## Goal\n\nShip the example roll-up to [Team X](../areas/team-x.md) [1].\n" in text
    assert "## Status notes\n\nTesting in progress.\n" in text
    assert "## Status\n\n<!-- okf-track:status -->\n" in text
    assert "- [Ana Silva](../people/ana-silva.md)" in text
    assert "1. [Example notes](../raw/notes/example.md)" in text
    area = (brain / "areas" / "team-x.md").read_text(encoding="utf-8")
    assert "[the example milestone](../milestones/m1-2-1-example.md#goal)" in area
    store = load_store(brain)
    assert store.tasks["t1"].page == NEW and store.tasks["t2"].page == "areas/team-x.md"
    assert f"adopted {OLD} -> {NEW}" in result.lines
    assert f"updated {NEW}" not in result.lines and f"created {NEW}" not in result.lines
    assert NEW in result.needs_framing
    log = (brain / "log.md").read_text(encoding="utf-8")
    assert "0 pages updated, 1 created, 1 adopted" in log


def test_track_adopt_is_idempotent(brain: Path, fix: Path) -> None:
    run(brain, fix, adopt={"ABC-10": OLD})
    before = tree(brain)
    result = run(brain, fix)
    assert not result.adopt_needed
    assert f"unchanged {NEW}" in result.lines
    assert tree(brain) == before


def test_track_no_adopt_creates(brain: Path, fix: Path) -> None:
    before = (brain / OLD).read_bytes()
    result = run(brain, fix, no_adopt=frozenset({"ABC-10"}))
    assert not result.adopt_needed
    assert (brain / CREATED).is_file()
    assert (brain / OLD).read_bytes() == before
    assert f"created {CREATED}" in result.lines


def test_adopt_target_must_be_a_project_page(brain: Path, fix: Path) -> None:
    before = tree(brain)
    with pytest.raises(TrackError, match=re.escape("areas/team-x.md")):
        run(brain, fix, adopt={"ABC-10": "areas/team-x.md"})
    with pytest.raises(TrackError, match=re.escape("projects/missing.md")):
        run(brain, fix, adopt={"ABC-10": "projects/missing.md"})
    assert tree(brain) == before


def test_adopt_refuses_page_tracking_another_issue(brain: Path, fix: Path) -> None:
    text = PROJECT.replace("status: inferred\n", "status: inferred\njira: ABC-99\n")
    (brain / OLD).write_text(text, encoding="utf-8")
    before = tree(brain)
    with pytest.raises(TrackError, match="ABC-99"):
        run(brain, fix, adopt={"ABC-10": OLD})
    assert tree(brain) == before


def test_project_page_tracking_another_issue_is_no_candidate(brain: Path, fix: Path) -> None:
    text = PROJECT.replace("status: inferred\n", "status: inferred\njira: ABC-99\n")
    (brain / OLD).write_text(text, encoding="utf-8")
    result = run(brain, fix)
    assert not result.adopt_needed


def test_unreadable_frontmatter_fails_and_writes_nothing(brain: Path, fix: Path) -> None:
    (brain / OLD).write_text(PROJECT.replace("tags: [delivery]", "tags: [delivery"), encoding="utf-8")
    before = tree(brain)
    result = run(brain, fix, adopt={"ABC-10": OLD})
    assert any(f.startswith(OLD) for f in result.failed)
    assert tree(brain) == before


def test_bad_markers_fail_and_write_nothing(brain: Path, fix: Path) -> None:
    text = PROJECT.replace("Testing in progress.", "Testing in progress.\n<!-- okf-track:contributions -->")
    (brain / OLD).write_text(text, encoding="utf-8")
    before = tree(brain)
    result = run(brain, fix, adopt={"ABC-10": OLD})
    assert any("contributions" in f for f in result.failed)
    assert tree(brain) == before


def test_truncated_reported_when_asking(brain: Path, fix: Path) -> None:
    search = fix / "search-ABC-10.json"
    data = json.loads(search.read_text(encoding="utf-8"))
    data["IsLast"] = False
    search.write_text(json.dumps(data), encoding="utf-8")
    result = run(brain, fix)
    assert result.adopt_needed and result.truncated == ["ABC-10"]


def test_code_prefix_does_not_match_longer_code(brain: Path, fix: Path) -> None:
    # The initiative XY-M1.2 is created too: the M1.2.1 page is no candidate for it.
    result = run(brain, fix)
    assert "ABC-1" not in [c.key for c in result.adopt_needed]


def test_adopt_page_moves_sections_out_of_the_frame(brain: Path) -> None:
    block = "## Contributions\n\n<!-- okf-track:contributions -->\n<!-- /okf-track:contributions -->\n\n"
    text = PROJECT.replace("## People", block + "## People")
    (brain / OLD).write_text(text, encoding="utf-8")
    new, changed = adopt_page(brain, OLD, "milestone")
    assert new == NEW
    assert set(changed) == {NEW, OLD, "areas/team-x.md", ".okf/tasks.json"}
    body = (brain / NEW).read_text(encoding="utf-8")
    order = [body.index(h) for h in ("## Contributions", "## People", "## Goal", "## Status notes", "# Citations")]
    assert order == sorted(order)
    assert "## Goal\n\nShip the example roll-up to [Team X](../areas/team-x.md) [1].\n" in body
    assert "## Status notes\n\nTesting in progress.\n" in body


def test_adopt_page_keeps_name_unless_it_clashes(brain: Path) -> None:
    (brain / "milestones").mkdir(exist_ok=True)
    (brain / NEW).write_text("---\ntype: milestone\n---\n", encoding="utf-8")
    new, _ = adopt_page(brain, OLD, "milestone")
    assert new == "milestones/m1-2-1-example-2.md"
    assert (brain / new).is_file() and (brain / NEW).read_text(encoding="utf-8") == "---\ntype: milestone\n---\n"


def test_adopt_page_from_a_subfolder_rebases_links(brain: Path) -> None:
    sub = "projects/xy/m1-2-1-example.md"
    (brain / "projects" / "xy").mkdir()
    (brain / OLD).rename(brain / sub)
    text = (brain / sub).read_text(encoding="utf-8").replace("](../", "](../../").replace(": ../raw", ": ../../raw")
    (brain / sub).write_text(text, encoding="utf-8")
    (brain / "areas" / "team-x.md").write_text(AREA.replace("../projects/", "../projects/xy/"), encoding="utf-8")
    new, _ = adopt_page(brain, sub, "milestone")
    assert new == NEW
    moved = (brain / NEW).read_text(encoding="utf-8")
    assert parse(moved).data["sources"][0]["resource"] == "../raw/notes/example.md"
    assert "[Team X](../areas/team-x.md)" in moved and "](../raw/notes/example.md)" in moved
    assert "](../milestones/m1-2-1-example.md#goal)" in (brain / "areas" / "team-x.md").read_text(encoding="utf-8")


def test_failure_message_names_the_project_page(brain: Path, fix: Path) -> None:
    text = PROJECT.replace("Testing in progress.", "Testing in progress.\n<!-- okf-track:contributions -->")
    (brain / OLD).write_text(text, encoding="utf-8")
    result = run(brain, fix, adopt={"ABC-10": OLD})
    assert result.failed == [f"{OLD}: unpaired marker for contributions"]
    assert "an adoption failed; nothing was written" in result.warnings


def test_adopt_keeps_old_title_as_alias(brain: Path, fix: Path) -> None:
    run(brain, fix, adopt={"ABC-10": OLD})
    data = parse((brain / NEW).read_text(encoding="utf-8")).data
    assert data["title"] == "XY-M1.2.1: Example Milestone"
    assert "M1.2.1 Example milestone notes" in data["aliases"] and "Example VM" in data["aliases"]
    result = track(
        brain,
        "M1.2.1 Example milestone notes",
        FakeFetcher(fix),
        SETTINGS,
        TODAY,
        TrackOptions(),
        confluence=FakeConfluence(),
    )
    assert f"unchanged {NEW}" in result.lines


def test_adopt_renames_colliding_frame_headings(brain: Path, fix: Path) -> None:
    text = PROJECT.replace("## People", "## Problem\n\nThe pain, by hand.\n\n## Use Cases\n\nBy hand.\n\n## People")
    (brain / OLD).write_text(text, encoding="utf-8")
    result = run(brain, fix, adopt={"ABC-10": OLD})
    assert not result.failed
    body = (brain / NEW).read_text(encoding="utf-8")
    assert "## Problem notes\n\nThe pain, by hand.\n" in body
    assert "## Use Cases notes\n\nBy hand.\n" in body
    assert "\n## Problem\n" not in body and "\n## Use Cases\n" not in body


def test_adopt_status_notes_collision(brain: Path) -> None:
    text = PROJECT.replace(
        "## People", "## Status notes\n\nOlder notes.\n\n## Status notes 2\n\nEven older.\n\n## People"
    )
    (brain / OLD).write_text(text, encoding="utf-8")
    adopt_page(brain, OLD, "milestone")
    body = (brain / NEW).read_text(encoding="utf-8")
    assert "## Status notes 3\n\nTesting in progress.\n" in body
    assert "## Status notes\n\nOlder notes.\n" in body and "## Status notes 2\n\nEven older.\n" in body
    assert "\n## Status\n" not in body


def test_adopt_unreadable_linking_page_fails(brain: Path, fix: Path) -> None:
    (brain / "areas" / "broken.md").write_bytes(b"---\ntype: area\n---\n\xff\xfe broken\n")
    before = tree(brain)
    result = run(brain, fix, adopt={"ABC-10": OLD})
    assert any("areas/broken.md" in f for f in result.failed)
    assert "an adoption failed; nothing was written" in result.warnings
    assert tree(brain) == before


def test_adopt_regenerates_generated_source_index(brain: Path, fix: Path) -> None:
    entries = [Entry("M1.2.1 Example milestone notes", "m1-2-1-example.md", None), Entry("Other", "other.md", "x")]
    (brain / "projects" / "index.md").write_text(render_generated_index("projects", entries, [], False), "utf-8")
    result = run(brain, fix, adopt={"ABC-10": OLD})
    index = (brain / "projects" / "index.md").read_text(encoding="utf-8")
    assert index == render_generated_index("projects", entries[1:], [], False)
    assert "relinked projects/index.md" in result.lines


def test_adopt_drops_moved_page_from_curated_source_index(brain: Path, fix: Path) -> None:
    curated = "# Projects\n\nMy list:\n\n- [Example](m1-2-1-example.md) shipping soon\n- [Other](other.md)\n"
    (brain / "projects" / "index.md").write_text(curated, encoding="utf-8")
    run(brain, fix, adopt={"ABC-10": OLD})
    assert (brain / "projects" / "index.md").read_text(encoding="utf-8") == (
        "# Projects\n\nMy list:\n\n- [Other](other.md)\n"
    )


def test_adopt_page_updates_source_index(brain: Path) -> None:
    curated = "# Projects\n\n- [Example](m1-2-1-example.md)\n- [Other](other.md)\n"
    (brain / "projects" / "index.md").write_text(curated, encoding="utf-8")
    _, changed = adopt_page(brain, OLD, "milestone")
    assert (brain / "projects" / "index.md").read_text(encoding="utf-8") == "# Projects\n\n- [Other](other.md)\n"
    assert changed.count("projects/index.md") == 1
