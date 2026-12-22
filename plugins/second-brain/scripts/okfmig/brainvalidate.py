"""Second brain validation: the OKF checks plus the brain's own rules."""

import hashlib
import posixpath
import re
from datetime import date
from pathlib import Path, PurePosixPath
from urllib.parse import unquote

from okfmig import typerules
from okfmig.assetpage import ASSETS, asset_pages
from okfmig.brain import RAW, WIKI_FOLDERS, BrainSettings, load_settings
from okfmig.designpage import UNLINKED
from okfmig.designtrack import DESIGNS, DesignPage, design_pages
from okfmig.frontmatter import is_empty_value, parse
from okfmig.gitutil import ignored_under
from okfmig.links import linked_paths
from okfmig.snapshot import SOURCES, LedgerEntry, load_ledger
from okfmig.tasks import ACTIVE, Task, collapse_whitespace, load_store
from okfmig.tracking import TRACKED, _as_list, _target, tracked_pages
from okfmig.trackpage import frame_headings_present
from okfmig.validate import Report, validate
from okfmig.vault import Note, discover

_HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$")
_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
_RAW = PurePosixPath(RAW)
_PEOPLE = "people"
_DECISIONS = "decisions"
_DESIGN_SOURCES = ("confluence", "jira")
_PERSON_SECTIONS = {"personal": "Personal", "performance": "Performance"}
_TASK_ID = re.compile(r"^[0-9a-f]{8}$")
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_STATUSES = ("open", "waiting", "done", "dropped")
_KINDS = {"initiatives": "initiative", "milestones": "milestone"}
_UNLINKED_LINE = re.compile(re.escape(UNLINKED).replace(re.escape("{day}"), r"\d{4}-\d{2}-\d{2}"))
_MARKER = re.compile(r"<!-- (/?)okf-track:([A-Za-z0-9_-]+) -->")


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _in_raw(brain: Path, path: PurePosixPath | None) -> bool:
    return path is not None and path.is_relative_to(_RAW) and path != _RAW and (brain / path).is_file()


def _brain_path(base: PurePosixPath, target: str) -> PurePosixPath | None:
    """`target` resolved against the brain-relative folder `base`; None when it climbs out of the brain."""
    joined = posixpath.normpath(posixpath.join(str(base), target))
    if joined == ".." or joined.startswith("../") or posixpath.isabs(joined):
        return None
    return PurePosixPath(joined)


def _resource_ok(brain: Path, page: PurePosixPath, resource: str) -> bool:
    """A `sources` resource, relative to the page's folder or to the brain root, names an existing raw file."""
    for target in dict.fromkeys((resource, unquote(resource))):
        for base in (page.parent, PurePosixPath(".")):
            if _in_raw(brain, _brain_path(base, target)):
                return True
    return False


def _resources(value: object) -> list[str] | None:
    """Resource strings of a `sources` value (entries are `{resource: ...}` mappings or plain strings)."""
    if value is None:
        return []
    if not isinstance(value, list):
        return None
    found: list[str] = []
    for entry in value:
        resource = entry.get("resource") if isinstance(entry, dict) else entry
        found.append(resource if isinstance(resource, str) else "")
    return found


def _section(body: str, level: int, title: str) -> str:
    """Lines after a heading of `level` named `title` (any case), up to the next heading of that level or higher."""
    lines: list[str] = []
    inside = False
    for line in body.splitlines():
        heading = _HEADING.match(line)
        if heading and len(heading.group(1)) <= level:
            inside = len(heading.group(1)) == level and heading.group(2).strip().casefold() == title.casefold()
            continue
        if inside:
            lines.append(line)
    return "\n".join(lines)


def _has_heading(body: str, level: int, title: str) -> bool:
    for line in body.splitlines():
        heading = _HEADING.match(line)
        if heading and len(heading.group(1)) == level and heading.group(2).strip().casefold() == title.casefold():
            return True
    return False


def _check_folder_rules(brain: Path, note: Note, data: dict, body: str, report: Report) -> None:
    folder = note.path.parts[0]
    if note.path.parent != PurePosixPath(folder) or note.path.name == "index.md":
        return
    if folder in TRACKED:
        _check_tracked(brain, note, data, body, report)
    elif folder == DESIGNS:
        _check_design(brain, note, data, body, report)
    elif folder == ASSETS:
        _check_asset(brain, note, data, body, report)
    elif folder == _DECISIONS:
        _check_decision(brain, note, data, report)


def _check_page(brain: Path, note: Note, settings: BrainSettings, report: Report) -> None:
    folder = note.path.parts[0]
    parsed = parse(note.text)
    data = parsed.data if isinstance(parsed.data, dict) else {}
    expected = WIKI_FOLDERS[folder]
    actual = data.get("type")
    if isinstance(actual, str) and actual.strip() and actual != expected:
        report.errors.append(
            f"{note.path}: type {actual!r} does not match its folder {folder}/ (expected {expected!r})"
        )

    resources = _resources(data.get("sources"))
    if resources is None:
        report.errors.append(f"{note.path}: sources must be a list")
    for resource in resources or []:
        if _SCHEME.match(resource):
            continue  # external material, nothing to check on disk
        if not _resource_ok(brain, note.path, resource):
            report.errors.append(f"{note.path}: sources entry {resource} is not an existing file under raw/")

    for target in sorted(linked_paths(_section(parsed.body, 1, "Citations"), note.path)):
        if not _in_raw(brain, target):
            report.errors.append(f"{note.path}: citation {target} is not an existing file under raw/")

    if folder == SOURCES and not any(_in_raw(brain, p) for p in linked_paths(parsed.body, note.path)):
        report.errors.append(f"{note.path}: source summary page links no raw snapshot")

    _check_folder_rules(brain, note, data, parsed.body, report)

    if folder == _PEOPLE:
        enabled = {"personal": settings.people_personal, "performance": settings.people_performance}
        for key, title in _PERSON_SECTIONS.items():
            if not enabled[key] and _has_heading(parsed.body, 2, title):
                report.warnings.append(f"{note.path}: has a ## {title} section while people.{key} is off")


def _check_markers(note: Note, body: str, report: Report) -> None:
    counts: dict[str, list[int]] = {}
    for m in _MARKER.finditer(body):
        counts.setdefault(m.group(2), [0, 0])[1 if m.group(1) else 0] += 1
    for name, (opened, closed) in sorted(counts.items()):
        if opened != closed:
            report.errors.append(f"{note.path}: unpaired okf-track:{name} marker")


def _check_design_source(path: str, data: dict, report: Report) -> None:
    source = data.get("design_source")
    if source not in _DESIGN_SOURCES:
        report.errors.append(f"{path}: design_source must be confluence or jira")
    elif source == "confluence" and is_empty_value(data.get("confluence")):
        report.errors.append(f"{path}: a confluence design needs a confluence page id")
    elif source == "jira" and not _as_list(data.get("hld")):
        report.errors.append(f"{path}: a jira design needs an hld key")


def _unlinked(data: dict, body: str) -> bool:
    """An unlinked design keeps both owner lists, empty, or says so in its Source block."""
    lists = all(k in data and not _as_list(data.get(k)) for k in ("milestones", "initiatives"))
    return lists or _UNLINKED_LINE.search(body) is not None


def _check_design(brain: Path, note: Note, data: dict, body: str, report: Report) -> None:
    path = str(note.path)
    _check_design_source(path, data, report)
    owners: set[str] = set()
    for key in ("milestones", "initiatives"):
        for href in _as_list(data.get(key)):
            target = _target(path, href)
            if target is None:
                continue
            owners.add(target)
            if not _brain_file(brain, target):
                report.errors.append(f"{path}: {key} entry {href} does not resolve")
    if not owners and not _unlinked(data, body):
        report.errors.append(f"{path}: a design page needs at least one milestone or initiative")
    for href in _as_list(data.get("attached")):
        target = _target(path, href)
        if target is None or target not in owners or not _brain_file(brain, target):
            report.errors.append(f"{path}: attached entry {href} is not one of its milestones or initiatives")
    for key in ("snapshot", "extracted_snapshot"):
        if key in data and (not isinstance(data[key], str) or not _resource_ok(brain, note.path, data[key])):
            report.errors.append(f"{path}: {key} {data[key]} is not an existing file under raw/")
    _check_markers(note, body, report)
    for heading in frame_headings_present(body, "design"):
        report.warnings.append(f"{path}: frame section ## {heading} is missing")


def _check_asset(brain: Path, note: Note, data: dict, body: str, report: Report) -> None:
    path = str(note.path)
    subtype = data.get("subtype")
    if not isinstance(subtype, str) or not subtype.strip():
        report.errors.append(f"{path}: an asset page needs a subtype")
    elif subtype.strip() == "odc-service" and not _has_heading(body, 2, "Owner"):
        report.warnings.append(f"{path}: ## Owner is missing")
    if not is_empty_value(data.get("okf_bundle")):
        snapshot = data.get("bundle_snapshot")
        if not isinstance(snapshot, str) or not _resource_ok(brain, note.path, snapshot):
            report.errors.append(f"{path}: bundle_snapshot {snapshot} is not an existing file under raw/")
    _check_markers(note, body, report)


def _check_decision(brain: Path, note: Note, data: dict, report: Report) -> None:
    href = data.get("superseded_by")
    if is_empty_value(href):
        return
    target = _target(str(note.path), href)
    if target is None or not _brain_file(brain, target):
        report.errors.append(f"{note.path}: superseded_by {href} does not resolve")


def _check_designs(brain: Path, report: Report) -> None:
    pages = {p.path: p for p in design_pages(brain)}
    for page in pages.values():
        for key in ("part_of", "related"):
            for href in _as_list(page.meta.get(key)):
                target = _target(page.path, href)
                if target is not None and target not in pages:
                    report.errors.append(f"{page.path}: {key} {href} is not a design page")
        cycle = _part_of_cycle(pages, page)
        if cycle and page.path == min(cycle):
            report.errors.append(f"{page.path}: part_of cycle: {', '.join([*cycle, cycle[0]])}")
    users: dict[tuple[str, str], list[str]] = {}
    for page in pages.values():
        users.setdefault((page.kind, page.id.strip()), []).append(page.path)
    for (kind, ident), paths in sorted(users.items()):
        if len(paths) > 1:
            what = f"confluence page {ident} is tracked by" if kind == "confluence" else f"jira HLD {ident} is used by"
            report.errors.append(f"{what} {' and '.join(paths)}")


def _check_assets(brain: Path, report: Report) -> None:
    pages = asset_pages(brain)
    known = {p.path for p in pages}
    for page in pages:
        for href in _as_list(page.meta.get("depends_on")):
            target = _target(page.path, href)
            if target is not None and target not in known:
                report.errors.append(f"{page.path}: depends_on {href} is not an asset page")
    users: dict[str, list[str]] = {}
    for page in pages:
        if page.bundle:
            users.setdefault(page.bundle.strip(), []).append(page.path)
    for name, paths in sorted(users.items()):
        if len(paths) > 1:
            report.errors.append(f"bundle {name} is linked from {' and '.join(paths)}")


def _part_of_cycle(pages: dict[str, DesignPage], start: DesignPage) -> list[str] | None:
    """The `part_of` chain from `start` back to itself, or None."""
    chain = [start.path]
    step = _target(start.path, start.meta.get("part_of"))
    while step in pages and step not in chain:
        chain.append(step)
        step = _target(step, pages[step].meta.get("part_of"))
    return chain if step == start.path else None


def _check_tracked(brain: Path, note: Note, data: dict, body: str, report: Report) -> None:
    kind = _KINDS[note.path.parts[0]]
    jira = data.get("jira")
    if not isinstance(jira, str) or not jira.strip():
        report.errors.append(f"{note.path}: initiative and milestone pages need a jira key")
    _check_markers(note, body, report)
    if "snapshot" in data:
        snapshot = data["snapshot"]
        if not isinstance(snapshot, str) or not _resource_ok(brain, note.path, snapshot):
            report.errors.append(f"{note.path}: snapshot {snapshot} is not an existing file under raw/")
    for heading in frame_headings_present(body, kind):
        report.warnings.append(f"{note.path}: frame section ## {heading} is missing")


def _check_aliases(brain: Path, report: Report) -> None:
    users: dict[str, list[str]] = {}
    spelled: dict[str, str] = {}
    for page in [*tracked_pages(brain), *design_pages(brain)]:
        for alias in dict.fromkeys(a.strip() for a in page.aliases if a.strip()):
            key = alias.casefold()
            spelled.setdefault(key, alias)
            users.setdefault(key, []).append(page.path)
    for key, paths in sorted(users.items()):
        if len(paths) > 1:
            report.errors.append(f"alias {spelled[key]} is used by {' and '.join(paths)}")


def _check_jira_keys(brain: Path, report: Report) -> None:
    users: dict[str, list[str]] = {}
    for page in tracked_pages(brain):
        users.setdefault(page.key.strip(), []).append(page.path)
    for key, paths in sorted(users.items()):
        if key and len(paths) > 1:
            report.errors.append(f"jira {key} is tracked by {' and '.join(paths)}")


def _check_ledger(brain: Path, report: Report) -> None:
    for origin, entry in sorted(load_ledger(brain).items()):
        raw = brain / entry.raw_path
        if not raw.is_file():
            report.warnings.append(f"{entry.raw_path}: raw snapshot of {origin} is missing")
        elif _sha256(raw) != entry.origin_sha256:
            report.errors.append(f"{entry.raw_path}: raw snapshot was edited")
        if entry.ingested_sha256 is not None and not (brain / entry.summary_page).is_file():
            report.errors.append(f"{entry.summary_page}: summary page of ingested source {origin} is missing")


def _iso_date(value: str) -> bool:
    if not _ISO_DATE.match(value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _brain_file(brain: Path, rel: str) -> bool:
    path = _brain_path(PurePosixPath("."), rel)
    return path is not None and (brain / path).is_file()


def _wiki_path(rel: str) -> bool:
    return PurePosixPath(rel).parts[0] in WIKI_FOLDERS


def _task_problems(brain: Path, ledger: dict[str, LedgerEntry], tid: str, task: Task) -> list[str]:
    problems = []
    if not _TASK_ID.match(tid):
        problems.append("id is not 8 lowercase hex characters")
    if task.status not in _STATUSES:
        problems.append(f"status {task.status!r} is not one of {', '.join(_STATUSES)}")
    elif task.status in ACTIVE and task.closed is not None:
        problems.append(f"closed is set on a task with status {task.status}")
    elif task.status not in ACTIVE and task.closed is None:
        problems.append(f"closed is missing on a {task.status} task")
    for name in ("due", "created", "updated", "closed"):
        value = getattr(task, name)
        if value is not None and not _iso_date(value):
            problems.append(f"{name} {value!r} is not an ISO date")
    if task.owner.startswith("people/") and not _brain_file(brain, task.owner):
        problems.append(f"owner {task.owner} is not an existing file")
    if task.page is not None and not (_brain_file(brain, task.page) and _wiki_path(task.page)):
        problems.append(f"page {task.page} is not an existing wiki page")
    if not task.sources:
        problems.append("has no sources")
    for source in task.sources:
        if source.origin not in ledger:
            problems.append(f"source origin {source.origin} is not in the ledger")
        if not _in_raw(brain, _brain_path(PurePosixPath("."), source.raw_path)):
            problems.append(f"source raw_path {source.raw_path} is not an existing file under raw/")
    return problems


def _quote_gone(brain: Path, task: Task) -> bool:
    """True when snapshots exist for the sources and none of them still holds a quote."""
    snapshots = []
    for source in task.sources:
        if _in_raw(brain, _brain_path(PurePosixPath("."), source.raw_path)):
            text = collapse_whitespace((brain / source.raw_path).read_text(encoding="utf-8", errors="replace"))
            snapshots.append(collapse_whitespace(source.quote) in text)
    return bool(snapshots) and not any(snapshots)


def _check_tasks(brain: Path, report: Report) -> None:
    ledger = load_ledger(brain)
    for tid, task in sorted(load_store(brain).tasks.items()):
        report.errors.extend(f"tasks.json: {tid}: {p}" for p in _task_problems(brain, ledger, tid, task))
        if task.status in ACTIVE and _quote_gone(brain, task):
            report.warnings.append(f"tasks.json: {tid}: no source quote appears in its snapshot any more")


def validate_brain(brain: Path) -> Report:
    """`validate` on the brain plus the brain rules; ValueError on unreadable settings, type rules or ledger."""
    cfg = typerules.load(brain / ".okf" / "types.yaml")
    settings = load_settings(brain)
    ignored = ignored_under(brain)
    report = validate(brain, cfg, ignored=ignored)
    # raw/ is outside the bundle by design; one warning per snapshot would only bury the real warnings
    report.warnings = [w for w in report.warnings if not w.startswith(f"outside bundle: {RAW}/")]
    for note in discover(brain, cfg.exclude, ignored).notes:
        if len(note.path.parts) > 1 and note.path.parts[0] in WIKI_FOLDERS:
            _check_page(brain, note, settings, report)
    _check_aliases(brain, report)
    _check_designs(brain, report)
    _check_assets(brain, report)
    _check_jira_keys(brain, report)
    _check_ledger(brain, report)
    _check_tasks(brain, report)
    return report
