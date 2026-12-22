import json
import shutil
from collections.abc import Callable
from datetime import date
from pathlib import Path

import pytest
from assetfix import write_hand_page
from confluencefake import FakeConfluence
from jirafake import FakeFetcher
from okfmig.assettrack import AssetOptions, run_assets
from okfmig.brain import BrainSettings, init_brain
from okfmig.brainvalidate import validate_brain
from okfmig.frontmatter import parse
from okfmig.ingest import complete_batch
from okfmig.reserved import OKF_VERSION
from okfmig.snapshot import take_snapshot
from okfmig.tracking import TrackOptions, track
from okfmig.trackpage import INITIATIVE_FRAME, MILESTONE_FRAME

Files = dict[str, str | bytes]
TODAY = date(2026, 11, 17)
OBSIDIAN = {".obsidian/app.json": "{}"}
ONBOARDING = "---\ndate: 2026-10-21\n---\n# Onboarding\n\nWe use embeddings for RAG. Orlando leads it.\n"
RAW = "raw/vault/Onboarding.md"
SUMMARY = "sources/2026-10-21-onboarding.md"
SUMMARY_TEXT = f"""---
type: source
title: Onboarding
sources:
  - resource: ../{RAW}
    title: Onboarding
---
# Onboarding

## Origin

[Snapshot](../{RAW}), from `Onboarding.md` in the vault.

## Pages updated

* [Embeddings](../concepts/embeddings.md)
* [Orlando Ramos](../people/orlando-ramos.md)

# Citations

1. [Onboarding](../{RAW})
"""
EMBEDDINGS = f"""---
type: concept
title: Embeddings
sources:
  - resource: {RAW}
    title: Onboarding
---
# Embeddings

Vectors used for retrieval [1].

# Citations

1. [Onboarding](../{RAW})
2. [Background](https://example.com/embeddings)
"""
ORLANDO = f"""---
type: person
title: Orlando Ramos
sources:
  - ../{RAW}
---
# Orlando Ramos

## Role

Leads the RAG work [1].

## Performance

Strong delivery [1].

# Citations

1. [Onboarding](../{RAW})
"""


def _write(root: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def _done_brain(tmp_path: Path, make_vault: Callable[[Files], Path]) -> Path:
    vault = make_vault({**OBSIDIAN, "Onboarding.md": ONBOARDING})
    brain = tmp_path / "brain"
    init_brain(brain)
    take_snapshot(brain, vault, None, BrainSettings(), TODAY)
    _write(brain, {SUMMARY: SUMMARY_TEXT, "concepts/embeddings.md": EMBEDDINGS, "people/orlando-ramos.md": ORLANDO})
    complete_batch(brain, "b001", TODAY)
    return brain


def _own_warnings(warnings: list[str]) -> list[str]:
    """Warnings besides the inherited `outside bundle: CLAUDE.md`."""
    return [w for w in warnings if w != "outside bundle: CLAUDE.md"]


def _errors_besides_broken_links(errors: list[str]) -> list[str]:
    return [e for e in errors if "broken link" not in e]


def test_completed_brain_validates_clean(tmp_path: Path, make_vault: Callable[[Files], Path]) -> None:
    brain = _done_brain(tmp_path, make_vault)
    report = validate_brain(brain)
    assert report.errors == []
    assert report.warnings == ["outside bundle: CLAUDE.md"]  # never one per raw snapshot


def test_concept_page_in_people_folder(tmp_path: Path, make_vault: Callable[[Files], Path]) -> None:
    brain = _done_brain(tmp_path, make_vault)
    _write(brain, {"people/embeddings.md": EMBEDDINGS})
    assert validate_brain(brain).errors == [
        "people/embeddings.md: type 'concept' does not match its folder people/ (expected 'person')"
    ]


def test_type_checked_at_any_depth(tmp_path: Path, make_vault: Callable[[Files], Path]) -> None:
    brain = _done_brain(tmp_path, make_vault)
    _write(brain, {"people/team/embeddings.md": EMBEDDINGS.replace("../raw", "../../raw")})
    assert validate_brain(brain).errors == [
        "people/team/embeddings.md: type 'concept' does not match its folder people/ (expected 'person')"
    ]


def test_sources_resource_missing(tmp_path: Path, make_vault: Callable[[Files], Path]) -> None:
    brain = _done_brain(tmp_path, make_vault)
    page = brain / "concepts/embeddings.md"
    page.write_text(page.read_text(encoding="utf-8").replace(f"resource: {RAW}", "resource: raw/x/missing.md"))
    assert validate_brain(brain).errors == [
        "concepts/embeddings.md: sources entry raw/x/missing.md is not an existing file under raw/"
    ]


def test_sources_resource_outside_raw(tmp_path: Path, make_vault: Callable[[Files], Path]) -> None:
    brain = _done_brain(tmp_path, make_vault)
    page = brain / "concepts/embeddings.md"
    page.write_text(
        page.read_text(encoding="utf-8").replace(f"resource: {RAW}", "resource: ../people/orlando-ramos.md")
    )
    assert validate_brain(brain).errors == [
        "concepts/embeddings.md: sources entry ../people/orlando-ramos.md is not an existing file under raw/"
    ]


def test_citation_outside_raw(tmp_path: Path, make_vault: Callable[[Files], Path]) -> None:
    brain = _done_brain(tmp_path, make_vault)
    page = brain / "concepts/embeddings.md"
    page.write_text(page.read_text(encoding="utf-8") + "3. [Orlando](../people/orlando-ramos.md)\n")
    assert validate_brain(brain).errors == [
        "concepts/embeddings.md: citation people/orlando-ramos.md is not an existing file under raw/"
    ]


def test_summary_page_without_raw_link(tmp_path: Path, make_vault: Callable[[Files], Path]) -> None:
    brain = _done_brain(tmp_path, make_vault)
    _write(brain, {"sources/2026-10-22-retro.md": "---\ntype: source\ntitle: Retro\n---\n# Retro\n\nNo origin.\n"})
    assert validate_brain(brain).errors == ["sources/2026-10-22-retro.md: source summary page links no raw snapshot"]


def test_raw_snapshot_edited(tmp_path: Path, make_vault: Callable[[Files], Path]) -> None:
    brain = _done_brain(tmp_path, make_vault)
    with (brain / RAW).open("a", encoding="utf-8") as fh:
        fh.write("Edited.\n")
    assert validate_brain(brain).errors == [f"{RAW}: raw snapshot was edited"]


def test_summary_page_deleted(tmp_path: Path, make_vault: Callable[[Files], Path]) -> None:
    brain = _done_brain(tmp_path, make_vault)
    (brain / SUMMARY).unlink()
    errors = validate_brain(brain).errors
    assert _errors_besides_broken_links(errors) == [
        f"{SUMMARY}: summary page of ingested source vault:Onboarding.md is missing"
    ]


def test_performance_section_with_setting_off_warns(tmp_path: Path, make_vault: Callable[[Files], Path]) -> None:
    brain = _done_brain(tmp_path, make_vault)
    _write(brain, {".okf/brain.yaml": "people:\n  performance: false\n"})
    report = validate_brain(brain)
    assert report.errors == []
    assert _own_warnings(report.warnings) == [
        "people/orlando-ramos.md: has a ## Performance section while people.performance is off"
    ]


def test_personal_section_case_insensitive(tmp_path: Path, make_vault: Callable[[Files], Path]) -> None:
    brain = _done_brain(tmp_path, make_vault)
    _write(brain, {".okf/brain.yaml": "people:\n  personal: false\n"})
    page = brain / "people/orlando-ramos.md"
    page.write_text(page.read_text(encoding="utf-8").replace("## Role", "## PERSONAL\n\nTwo kids.\n\n## Role"))
    report = validate_brain(brain)
    assert report.errors == []
    assert _own_warnings(report.warnings) == [
        "people/orlando-ramos.md: has a ## Personal section while people.personal is off"
    ]


def test_deleted_origin_is_not_an_error(tmp_path: Path, make_vault: Callable[[Files], Path]) -> None:
    brain = _done_brain(tmp_path, make_vault)
    (tmp_path / "vault/Onboarding.md").unlink()
    result = take_snapshot(brain, tmp_path / "vault", None, BrainSettings(), TODAY)
    assert result.missing == ["vault:Onboarding.md"]
    report = validate_brain(brain)
    assert report.errors == []
    assert _own_warnings(report.warnings) == []


def test_missing_snapshot_file_warns(tmp_path: Path, make_vault: Callable[[Files], Path]) -> None:
    brain = _done_brain(tmp_path, make_vault)
    (brain / RAW).unlink()
    report = validate_brain(brain)
    assert f"{RAW}: raw snapshot of vault:Onboarding.md is missing" in report.warnings
    assert all("raw snapshot was edited" not in e for e in report.errors)


def test_workdir_is_never_part_of_the_bundle(tmp_path: Path, make_vault: Callable[[Files], Path]) -> None:
    brain = _done_brain(tmp_path, make_vault)
    _write(brain, {".okf-ingest/previous/raw/vault/Old.md": "# no frontmatter\n"})
    report = validate_brain(brain)
    assert report.errors == []
    assert _own_warnings(report.warnings) == []


QUOTE = "We use embeddings for RAG."


def _task(**changes: object) -> dict[str, object]:
    body: dict[str, object] = {
        "text": "Share the RAG notes",
        "owner": "me",
        "status": "open",
        "due": "2026-11-20",
        "sources": [{"origin": "vault:Onboarding.md", "raw_path": RAW, "quote": QUOTE}],
        "page": None,
        "inferred": [],
        "manual": [],
        "created": "2026-11-17",
        "updated": "2026-11-17",
        "closed": None,
    }
    return {**body, **changes}


def _write_tasks(brain: Path, tasks: dict[str, dict[str, object]]) -> None:
    _write(brain, {".okf/tasks.json": json.dumps({"tasks": tasks})})


def _task_messages(items: list[str]) -> list[str]:
    return [m for m in items if m.startswith("tasks.json")]


def test_valid_tasks_clean(tmp_path: Path, make_vault: Callable[[Files], Path]) -> None:
    brain = _done_brain(tmp_path, make_vault)
    _write_tasks(brain, {"aaaaaaaa": _task()})
    report = validate_brain(brain)
    assert _task_messages(report.errors) == []
    assert _task_messages(report.warnings) == []


def test_task_errors(tmp_path: Path, make_vault: Callable[[Files], Path]) -> None:
    brain = _done_brain(tmp_path, make_vault)
    source = {"origin": "vault:Onboarding.md", "raw_path": RAW, "quote": QUOTE}
    _write_tasks(
        brain,
        {
            "00000001": _task(sources=[]),
            "00000002": _task(sources=[{**source, "origin": "vault:Nope.md"}]),
            "00000003": _task(sources=[{**source, "raw_path": "raw/vault/missing.md"}]),
            "00000004": _task(owner="people/nobody.md"),
            "00000005": _task(page="projects/gone.md"),
            "00000006": _task(due="Friday"),
            "XYZ": _task(),
            "00000008": _task(status="later"),
            "00000009": _task(closed="2026-11-18"),
        },
    )
    errors = _task_messages(validate_brain(brain).errors)
    assert len(errors) == 9
    for tid in ("00000001", "00000002", "00000003", "00000004", "00000005", "00000006", "XYZ", "00000008", "00000009"):
        assert sum(e.startswith(f"tasks.json: {tid}:") for e in errors) == 1


def test_task_page_must_be_wiki_page(tmp_path: Path, make_vault: Callable[[Files], Path]) -> None:
    brain = _done_brain(tmp_path, make_vault)
    (brain / "CLAUDE.md").write_text("x", encoding="utf-8")
    _write_tasks(brain, {"00000001": _task(page=RAW), "00000002": _task(page="CLAUDE.md"), "00000003": _task()})
    errors = _task_messages(validate_brain(brain).errors)
    assert len(errors) == 2
    assert all("is not an existing wiki page" in e for e in errors)


def test_task_closed_on_waiting_message(tmp_path: Path, make_vault: Callable[[Files], Path]) -> None:
    brain = _done_brain(tmp_path, make_vault)
    _write_tasks(brain, {"00000001": _task(status="waiting", closed="2026-11-18")})
    assert _task_messages(validate_brain(brain).errors) == [
        "tasks.json: 00000001: closed is set on a task with status waiting"
    ]


def test_task_closed_missing_on_done(tmp_path: Path, make_vault: Callable[[Files], Path]) -> None:
    brain = _done_brain(tmp_path, make_vault)
    _write_tasks(brain, {"aaaaaaaa": _task(status="done")})
    assert len(_task_messages(validate_brain(brain).errors)) == 1


def test_task_quote_gone_warns(tmp_path: Path, make_vault: Callable[[Files], Path]) -> None:
    brain = _done_brain(tmp_path, make_vault)
    gone = [{"origin": "vault:Onboarding.md", "raw_path": RAW, "quote": "Never written."}]
    _write_tasks(brain, {"aaaaaaaa": _task(sources=gone)})
    report = validate_brain(brain)
    assert _task_messages(report.errors) == []
    assert len(_task_messages(report.warnings)) == 1
    _write_tasks(brain, {"aaaaaaaa": _task(sources=gone, status="done", closed="2026-11-18")})
    assert _task_messages(validate_brain(brain).warnings) == []


def test_unreadable_task_store_raises(tmp_path: Path, make_vault: Callable[[Files], Path]) -> None:
    brain = _done_brain(tmp_path, make_vault)
    _write(brain, {".okf/tasks.json": "[1]"})
    with pytest.raises(ValueError, match=r"tasks\.json"):
        validate_brain(brain)


# --- tracked pages ---------------------------------------------------------

_FIX = Path(__file__).parent / "fixtures" / "jira"
_TRACK_TODAY = date(2026, 11, 20)
_MS = "milestones/xy-m1-2-1-example-milestone.md"
_INI = "initiatives/xy-m1-2-example-initiative.md"


def _tracked_brain(tmp_path: Path, key: str = "ABC-10") -> Path:
    fix = Path(shutil.copytree(_FIX, tmp_path / "fixtures"))
    brain = tmp_path / "brain"
    init_brain(brain)
    result = track(
        brain,
        key,
        FakeFetcher(fix),
        BrainSettings(tracking_teams=("Team X",)),
        _TRACK_TODAY,
        TrackOptions(),
        confluence=FakeConfluence(),
    )
    assert not result.failed
    return brain


def _write_root_index(brain: Path) -> None:
    """A root index as the ingest flow leaves it."""
    (brain / "index.md").write_text(f'---\nokf_version: "{OKF_VERSION}"\n---\n\n# Brain\n', encoding="utf-8")


def _fill(brain: Path, rel: str) -> None:
    """Fill every empty frame section with one cited sentence and add a Citations list, as Claude would."""
    path = brain / rel
    text = path.read_text(encoding="utf-8")
    snapshot = parse(text).data["snapshot"]
    out = []
    for line in text.splitlines(keepends=True):
        out.append(line)
        if line.startswith("## ") and line.strip()[3:] in (*INITIATIVE_FRAME, *MILESTONE_FRAME):
            out.append("\nStated in the source [1].\n")
    path.write_text("".join(out) + f"\n# Citations\n\n1. [Jira]({snapshot})\n", encoding="utf-8")


def _edit(brain: Path, rel: str, old: str, new: str) -> None:
    path = brain / rel
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


BASELINE = ["outside bundle: CLAUDE.md"]  # pre-existing: validate emits it for every init_brain brain


def test_fresh_brain_emits_only_the_baseline_warning(tmp_path: Path) -> None:
    brain = tmp_path / "brain"
    init_brain(brain)
    _write_root_index(brain)
    report = validate_brain(brain)
    assert report.errors == []
    assert report.warnings == BASELINE


def test_tracked_brain_validates_clean(tmp_path: Path) -> None:
    brain = _tracked_brain(tmp_path)
    for rel in (_MS, _INI):
        _fill(brain, rel)
    report = validate_brain(brain)
    assert report.errors == []
    assert report.warnings == BASELINE  # tracking adds no warnings to the baseline


def test_unfilled_frame_sections_are_not_flagged(tmp_path: Path) -> None:
    report = validate_brain(_tracked_brain(tmp_path))
    assert report.errors == []
    assert report.warnings == BASELINE


def test_tracked_page_needs_a_jira_key(tmp_path: Path) -> None:
    brain = _tracked_brain(tmp_path)
    _edit(brain, _MS, "jira: ABC-10\n", "")
    assert f"{_MS}: initiative and milestone pages need a jira key" in validate_brain(brain).errors


def test_unpaired_marker(tmp_path: Path) -> None:
    brain = _tracked_brain(tmp_path)
    _edit(brain, _MS, "<!-- /okf-track:status -->\n", "")
    assert f"{_MS}: unpaired okf-track:status marker" in validate_brain(brain).errors


def test_snapshot_must_exist_under_raw(tmp_path: Path) -> None:
    brain = _tracked_brain(tmp_path)
    _edit(brain, _MS, "snapshot: ../raw/jira/ABC-10/2026-11-20.md", "snapshot: ../raw/jira/ABC-10/2026-01-01.md")
    errors = validate_brain(brain).errors
    assert f"{_MS}: snapshot ../raw/jira/ABC-10/2026-01-01.md is not an existing file under raw/" in errors


def test_alias_used_by_two_pages(tmp_path: Path) -> None:
    brain = _tracked_brain(tmp_path)
    alias = parse((brain / _MS).read_text(encoding="utf-8")).data["aliases"][0]
    _edit(brain, _INI, "aliases:\n", f"aliases:\n- {alias.lower()}\n")
    assert f"alias {alias.lower()} is used by {_INI} and {_MS}" in validate_brain(brain).errors


def test_jira_key_used_by_two_pages(tmp_path: Path) -> None:
    brain = _tracked_brain(tmp_path)
    copy = "milestones/copy.md"
    (brain / copy).write_bytes((brain / _MS).read_bytes().replace(b"- XY-M1.2.1\n", b"- Copy\n"))
    assert validate_brain(brain).errors == [f"jira ABC-10 is tracked by {copy} and {_MS}"]


def test_missing_frame_section_warns(tmp_path: Path) -> None:
    brain = _tracked_brain(tmp_path)
    _edit(brain, _MS, "## Outcomes\n", "## Results\n")
    assert f"{_MS}: frame section ## Outcomes is missing" in validate_brain(brain).warnings


def test_adopted_page_validates(tmp_path: Path) -> None:
    fix = Path(shutil.copytree(_FIX, tmp_path / "fixtures"))
    brain = tmp_path / "brain"
    init_brain(brain)
    (brain / "projects").mkdir(exist_ok=True)
    (brain / "raw" / "notes").mkdir(parents=True, exist_ok=True)
    (brain / "raw" / "notes" / "example.md").write_text("Example notes.\n", encoding="utf-8")
    (brain / "projects" / "m1-2-1-example.md").write_text(_PROJECT, encoding="utf-8")
    settings = BrainSettings(tracking_teams=("Team X",))
    options = TrackOptions(adopt={"ABC-10": "projects/m1-2-1-example.md"})
    track(brain, "ABC-10", FakeFetcher(fix), settings, _TRACK_TODAY, options, confluence=FakeConfluence())
    _write_root_index(brain)
    adopted = "milestones/m1-2-1-example.md"
    assert (brain / adopted).is_file()
    report = validate_brain(brain)
    assert report.errors == []
    assert not [w for w in report.warnings if "Status notes" in w or "Goal" in w]
    assert f"{adopted}: frame section ## Problem is missing" in report.warnings
    _edit(
        brain,
        adopted,
        "# Citations\n",
        "".join(f"## {h}\n\nStated in the source.\n\n" for h in MILESTONE_FRAME) + "# Citations\n",
    )
    assert not [w for w in validate_brain(brain).warnings if "frame section" in w]


_PROJECT = """\
---
type: project
subtype: value-milestone
title: M1.2.1 Example milestone notes
status: inferred
sources:
  - resource: ../raw/notes/example.md
    title: Example notes
---

# M1.2.1 Example milestone notes

## Goal

Ship the example roll-up [1].

## Status

Testing in progress.

# Citations

1. [Example notes](../raw/notes/example.md)
"""


# --- design pages and superseded decisions ---------------------------------------------------------------------

_BODY = "# Design\n\n## Summary\n\nx\n\n## Changes\n\ny\n"


def _brain_with(tmp_path: Path, files: dict[str, str]) -> Path:
    brain = tmp_path / "brain"
    init_brain(brain)
    _write_root_index(brain)
    for rel, text in files.items():
        path = brain / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return brain


def _design(body: str = _BODY, **fields: str | None) -> str:
    base: dict[str, str | None] = {
        "type": "design",
        "design_source": "confluence",
        "confluence": "1000001",
        "milestones": "\n  - ../milestones/m1.md",
    }
    base.update(fields)
    lines = [f"{k}: {v}" if not (v or "").startswith("\n") else f"{k}:{v}" for k, v in base.items() if v is not None]
    return "---\n" + "\n".join(lines) + "\n---\n" + body


_M1 = "---\ntype: milestone\njira: ABC-1\n---\n# M1\n\n" + "".join(f"## {h}\n\nx\n\n" for h in MILESTONE_FRAME)


def _errors(brain: Path) -> list[str]:
    return validate_brain(brain).errors


def test_valid_design_is_clean(tmp_path: Path) -> None:
    brain = _brain_with(tmp_path, {"designs/a.md": _design(), "milestones/m1.md": _M1})
    report = validate_brain(brain)
    assert report.errors == []
    assert report.warnings == BASELINE


def test_design_index_is_not_a_design(tmp_path: Path) -> None:
    brain = _brain_with(tmp_path, {"designs/index.md": "---\ntype: design\n---\n# Designs\n"})
    assert not [e for e in _errors(brain) if "designs/index.md" in e and "design page" in e]


def test_design_needs_source(tmp_path: Path) -> None:
    brain = _brain_with(tmp_path, {"designs/a.md": _design(confluence=None), "milestones/m1.md": _M1})
    assert "designs/a.md: a confluence design needs a confluence page id" in _errors(brain)


def test_design_needs_owner(tmp_path: Path) -> None:
    brain = _brain_with(tmp_path, {"designs/a.md": _design(milestones="[]")})
    assert "designs/a.md: a design page needs at least one milestone or initiative" in _errors(brain)


def test_design_without_owner_fields_needs_owner(tmp_path: Path) -> None:
    brain = _brain_with(tmp_path, {"designs/a.md": _design(milestones=None)})
    assert "designs/a.md: a design page needs at least one milestone or initiative" in _errors(brain)


def test_unlinked_design_with_empty_owner_lists_is_valid(tmp_path: Path) -> None:
    brain = _brain_with(tmp_path, {"designs/a.md": _design(milestones="[]", initiatives="[]")})
    assert not [e for e in _errors(brain) if "needs at least one milestone" in e]


def test_unlinked_design_with_unlinked_line_is_valid(tmp_path: Path) -> None:
    body = (
        "# Design\n\n## Source\n\n<!-- okf-track:source -->\n"
        "No longer linked from any tracked milestone (as of 2026-11-01).\n<!-- /okf-track:source -->\n\n"
        "## Summary\n\nx\n\n## Changes\n\ny\n"
    )
    brain = _brain_with(tmp_path, {"designs/a.md": _design(body=body, milestones="[]")})
    assert not [e for e in _errors(brain) if "needs at least one milestone" in e]


def test_owner_must_resolve(tmp_path: Path) -> None:
    brain = _brain_with(
        tmp_path,
        {"designs/a.md": _design(milestones="\n  - ../milestones/gone.md", initiatives="\n  - ../initiatives/gone.md")},
    )
    errors = _errors(brain)
    assert "designs/a.md: milestones entry ../milestones/gone.md does not resolve" in errors
    assert "designs/a.md: initiatives entry ../initiatives/gone.md does not resolve" in errors


def test_attached_must_be_an_owner(tmp_path: Path) -> None:
    files = {
        "designs/a.md": _design(attached="\n  - ../milestones/m1.md\n  - ../milestones/m2.md\n  - ../milestones/zz.md"),
        "milestones/m1.md": _M1,
        "milestones/m2.md": _M1.replace("ABC-1", "ABC-2"),
    }
    errors = _errors(_brain_with(tmp_path, files))
    assert "designs/a.md: attached entry ../milestones/m2.md is not one of its milestones or initiatives" in errors
    assert "designs/a.md: attached entry ../milestones/zz.md is not one of its milestones or initiatives" in errors
    assert not [e for e in errors if "m1.md is not one" in e]


def test_part_of_and_related_must_be_designs(tmp_path: Path) -> None:
    files = {
        "designs/a.md": _design(part_of="../milestones/m1.md", related="\n  - ../designs/nope.md"),
        "milestones/m1.md": _M1,
    }
    errors = _errors(_brain_with(tmp_path, files))
    assert "designs/a.md: part_of ../milestones/m1.md is not a design page" in errors
    assert "designs/a.md: related ../designs/nope.md is not a design page" in errors


def test_part_of_cycle(tmp_path: Path) -> None:
    files = {
        "designs/a.md": _design(part_of="b.md"),
        "designs/b.md": _design(confluence="1000002", part_of="a.md"),
        "milestones/m1.md": _M1,
    }
    errors = _errors(_brain_with(tmp_path, files))
    assert "designs/a.md: part_of cycle: designs/a.md, designs/b.md, designs/a.md" in errors


def test_two_designs_one_confluence_page(tmp_path: Path) -> None:
    files = {"designs/a.md": _design(), "designs/b.md": _design(), "milestones/m1.md": _M1}
    assert "confluence page 1000001 is tracked by designs/a.md and designs/b.md" in _errors(
        _brain_with(tmp_path, files)
    )


def test_two_designs_one_jira_hld(tmp_path: Path) -> None:
    def jira(**f: str | None) -> str:
        return _design(design_source="jira", confluence=None, hld="\n  - ABC-31", **f)

    files = {"designs/a.md": jira(), "designs/b.md": jira(), "milestones/m1.md": _M1}
    assert "jira HLD ABC-31 is used by designs/a.md and designs/b.md" in _errors(_brain_with(tmp_path, files))


def test_snapshots_must_be_under_raw(tmp_path: Path) -> None:
    files = {
        "designs/a.md": _design(snapshot="../raw/missing.md", extracted_snapshot="b.md"),
        "designs/b.md": _design(confluence="1000002"),
        "milestones/m1.md": _M1,
    }
    errors = _errors(_brain_with(tmp_path, files))
    assert "designs/a.md: snapshot ../raw/missing.md is not an existing file under raw/" in errors
    assert "designs/a.md: extracted_snapshot b.md is not an existing file under raw/" in errors


def test_design_unpaired_marker_and_missing_frame(tmp_path: Path) -> None:
    body = "# D\n\n<!-- okf-track:source -->\nx\n"
    brain = _brain_with(tmp_path, {"designs/a.md": _design(body), "milestones/m1.md": _M1})
    report = validate_brain(brain)
    assert "designs/a.md: unpaired okf-track:source marker" in report.errors
    assert "designs/a.md: frame section ## Summary is missing" in report.warnings
    assert "designs/a.md: frame section ## Changes is missing" in report.warnings


def test_duplicate_alias_across_design_and_tracked(tmp_path: Path) -> None:
    files = {
        "designs/a.md": _design(aliases="\n  - Shared"),
        "milestones/m1.md": "---\ntype: milestone\njira: ABC-1\naliases:\n  - shared\n---\n# M1\n",
    }
    assert "alias shared is used by milestones/m1.md and designs/a.md" in _errors(_brain_with(tmp_path, files))


def test_superseded_by_must_resolve(tmp_path: Path) -> None:
    files = {
        "decisions/x.md": "---\ntype: decision\nsuperseded_by: ../decisions/y.md\n---\n# X\n",
        "decisions/ok.md": "---\ntype: decision\nsuperseded_by: x.md\n---\n# Ok\n",
    }
    errors = _errors(_brain_with(tmp_path, files))
    assert "decisions/x.md: superseded_by ../decisions/y.md does not resolve" in errors
    assert not [e for e in errors if e.startswith("decisions/ok.md")]


def test_design_source_must_be_known(tmp_path: Path) -> None:
    files = {
        "designs/a.md": _design(design_source=None, confluence=None, milestones="[]"),
        "designs/b.md": _design(design_source="confluense"),
        "milestones/m1.md": _M1,
    }
    errors = _errors(_brain_with(tmp_path, files))
    assert "designs/a.md: design_source must be confluence or jira" in errors
    assert "designs/a.md: a design page needs at least one milestone or initiative" in errors
    assert "designs/b.md: design_source must be confluence or jira" in errors


def test_jira_design_needs_hld(tmp_path: Path) -> None:
    files = {"designs/a.md": _design(design_source="jira", confluence="1000001"), "milestones/m1.md": _M1}
    assert "designs/a.md: a jira design needs an hld key" in _errors(_brain_with(tmp_path, files))


_ASSET_HEAD = "---\ntype: asset\n{extra}title: {title}\ndescription: {title}.\ntags: []\n---\n\n{title}.\n"
_SNAPSHOT = "raw/okf-bundles/example-service/2026-12-15/overview.md"


def _asset(brain: Path, stem: str, **fields: str) -> str:
    _write_root_index(brain)
    extra = "".join(f"{k}: {v}\n" for k, v in {"subtype": "odc-service", **fields}.items())
    rel = f"assets/{stem}.md"
    _write(brain, {rel: _ASSET_HEAD.format(extra=extra, title=stem.upper())})
    return rel


def test_asset_needs_subtype(brain: Path) -> None:
    _write_root_index(brain)
    _write(brain, {"assets/x.md": _ASSET_HEAD.format(extra="", title="X")})
    assert "assets/x.md: an asset page needs a subtype" in validate_brain(brain).errors


def test_odc_service_without_owner_warns(brain: Path) -> None:
    _asset(brain, "x")
    assert "assets/x.md: ## Owner is missing" in validate_brain(brain).warnings


def test_bundle_linked_twice(brain: Path) -> None:
    _write(brain, {_SNAPSHOT: "# Example service\n"})
    for stem in ("a", "b"):
        _asset(brain, stem, okf_bundle="example-service", bundle_snapshot=f"../{_SNAPSHOT}")
    errors = validate_brain(brain).errors
    assert "bundle example-service is linked from assets/a.md and assets/b.md" in errors


def test_bundle_snapshot_must_exist(brain: Path) -> None:
    _asset(brain, "a", okf_bundle="example-service")
    _asset(brain, "b", okf_bundle="other", bundle_snapshot="../raw/okf-bundles/other/missing.md")
    errors = validate_brain(brain).errors
    assert "assets/a.md: bundle_snapshot None is not an existing file under raw/" in errors
    missing = "../raw/okf-bundles/other/missing.md"
    assert f"assets/b.md: bundle_snapshot {missing} is not an existing file under raw/" in errors


def test_depends_on_must_be_asset(brain: Path) -> None:
    _write(brain, {"concepts/c.md": "---\ntype: concept\ntitle: C\ndescription: C.\ntags: []\n---\n\nC.\n"})
    _asset(brain, "a", depends_on="[../concepts/c.md]")
    assert "assets/a.md: depends_on ../concepts/c.md is not an asset page" in validate_brain(brain).errors


def test_asset_unpaired_marker(brain: Path) -> None:
    rel = _asset(brain, "a")
    page = brain / rel
    page.write_text(page.read_text(encoding="utf-8") + "\n<!-- okf-track:bundle -->\n", encoding="utf-8")
    assert "assets/a.md: unpaired okf-track:bundle marker" in validate_brain(brain).errors


def test_imported_page_is_valid(brain: Path, okf) -> None:
    _write_root_index(brain)
    write_hand_page(brain)
    settings = BrainSettings(assets_okf_bundles=str(okf.checkout))
    run_assets(
        brain, "example-service", settings, date(2026, 12, 15), AssetOptions(bundle="example-service"), okf.cache
    )
    assert validate_brain(brain).errors == []
