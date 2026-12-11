"""Jira-tracked pages: resolve a ref (key, URL, alias, title or stem) and run `track` to create or refresh them."""

import posixpath
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING
from urllib.parse import unquote

from okfmig.adf import AdfError
from okfmig.brain import RAW, WIKI_FOLDERS, BrainSettings
from okfmig.confluence import ConfluenceFetcher
from okfmig.frontmatter import first_h1, is_empty_value, parse, set_fields, strip
from okfmig.ingest import similar_pages
from okfmig.jira import ChildRef, Fetcher, Issue, JiraError, children, get_issue
from okfmig.jirasnap import Snapshot, description_md, write_snapshot
from okfmig.links import linked_paths, relative_href, rewrite_md_targets
from okfmig.mdtext import code_ranges, in_ranges
from okfmig.planner import kebab
from okfmig.reserved import (
    Entry,
    add_log_entry,
    has_log_entry,
    is_generated,
    render_generated_index,
    update_curated_index,
)
from okfmig.tasks import STORE, TaskStore, load_store, save_store
from okfmig.trackpage import (
    INITIATIVE_FRAME,
    MANAGED,
    MILESTONE_FRAME,
    NOTES,
    BlockError,
    VmRow,
    alias_code,
    is_closed,
    is_ours,
    jira_url,
    project_of,
    render_contributions,
    render_design_work,
    render_initiative_designs,
    render_status,
    render_vm_table,
    replace_block,
    skeleton,
    strip_code_prefix,
    teams_of,
)

if TYPE_CHECKING:
    from okfmig.designtrack import DesignPage, DesignRun

TRACKED = ("initiatives", "milestones")
DESIGNS = "designs"
_KEY = re.compile(r"^[A-Z][A-Z0-9]+-\d+$")
_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
_URL = re.compile(r"/browse/([A-Z][A-Z0-9]+-\d+)(?![A-Za-z0-9])")


class TrackError(Exception):
    """A refusal; the CLI maps it to exit 1."""


@dataclass
class TrackedPage:
    path: str
    key: str
    title: str
    aliases: tuple[str, ...]
    meta: dict


def _norm(text: str) -> str:
    return text.strip().casefold()


def _aliases(value: object) -> tuple[str, ...]:
    if isinstance(value, str):
        return (value,)
    if isinstance(value, list):
        return tuple(str(v) for v in value if isinstance(v, (str, int, float)))
    return ()


def tracked_pages(brain: Path) -> list[TrackedPage]:
    pages: list[TrackedPage] = []
    for folder in TRACKED:
        for md in sorted((brain / folder).glob("*.md")):
            if md.name == "index.md":
                continue
            try:
                parsed = parse(md.read_text(encoding="utf-8"))
            except OSError, UnicodeDecodeError:
                continue
            data = parsed.data
            if not data or not isinstance(data.get("jira"), str):
                continue
            title = data.get("title")
            if not isinstance(title, str) or not title.strip():
                title = first_h1(parsed.body) or md.stem
            pages.append(TrackedPage(f"{folder}/{md.name}", data["jira"], title, _aliases(data.get("aliases")), data))
    return pages


def _name_hits(pages: list[TrackedPage], text: str) -> list[TrackedPage]:
    """The tracked pages whose alias, title or file stem is `text`."""
    wanted = _norm(text)
    return [
        p
        for p in pages
        if wanted in {_norm(a) for a in p.aliases} or wanted == _norm(p.title) or wanted == _norm(Path(p.path).stem)
    ]


def resolve_ref(brain: Path, ref: str) -> str:
    text = ref.strip()
    if _KEY.match(text):
        return text
    url = _URL.search(text)
    if url:
        return url.group(1)
    hits = _name_hits(tracked_pages(brain), text)
    if not hits:
        raise TrackError(f"no tracked page matches {ref}")
    if len({p.path for p in hits}) > 1:
        raise TrackError(f"{ref} matches several tracked pages:\n" + "\n".join(p.path for p in hits))
    return hits[0].key


def alias_owner(brain: Path, alias: str) -> str | None:
    """The tracked or design page that has `alias`, or None."""
    from okfmig.designtrack import design_pages  # noqa: PLC0415  (designtrack imports this module)

    wanted = _norm(alias)
    for p in [*tracked_pages(brain), *design_pages(brain)]:
        if wanted in {_norm(a) for a in p.aliases}:
            return p.path
    return None


# -- the track run -------------------------------------------------------------

INITIATIVE = "Initiative"
VALUE_MILESTONE = "Value Milestone"
LOG = "log.md"
NO_TEAMS = "tracking.teams is empty; no epics are marked as yours"
NOTHING_WRITTEN = "an adoption failed; nothing was written"
_KIND = {"initiatives": "initiative", "milestones": "milestone"}
_FOLDER = {"initiative": "initiatives", "milestone": "milestones"}

Kid = tuple[ChildRef, Issue]
_CELL = re.compile(r"(?<!\\)\|")
_LINK_CELL = re.compile(r"^\[.*\]\(([^()\s]+)\)$")
_TABLE_COLUMNS = 4


@dataclass
class TrackOptions:
    alias: str | None = None
    all_milestones: bool = False
    adopt: dict[str, str] = field(default_factory=dict)
    no_adopt: frozenset[str] = frozenset()
    design: str | None = None
    no_design: str | None = None
    extract: bool = False


@dataclass
class AdoptCandidate:
    key: str
    summary: str
    hits: list[tuple[str, str, float]]


@dataclass
class TrackResult:
    lines: list[str] = field(default_factory=list)
    needs_framing: list[str] = field(default_factory=list)
    status_changes: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    truncated: list[str] = field(default_factory=list)
    adopt_needed: list[AdoptCandidate] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    needs_summary: list[str] = field(default_factory=list)
    needs_change: list[str] = field(default_factory=list)  # the text after `needs change entry: `
    skipped: list[str] = field(default_factory=list)
    images_missing: list[str] = field(default_factory=list)


def _message(key: str, exc: Exception) -> str:
    if isinstance(exc, JiraError):
        return f"{key}: {exc}"
    return f"{key}: unreadable Jira reply ({type(exc).__name__}: {exc})"


def _key_order(key: str) -> tuple[str, int, str]:
    project, _, number = key.rpartition("-")
    return (project, int(number), key) if number.isdigit() else (key, 0, key)


class _Fetch:
    """Every Jira read of one run, cached by key; any failure is recorded as `<KEY>: <message>`."""

    def __init__(self, fetcher: Fetcher) -> None:
        self.fetcher = fetcher
        self.issues: dict[str, Issue] = {}
        self.view_errors: dict[str, str] = {}
        self.searches: dict[tuple[str, str | None], list[ChildRef]] = {}
        self.search_errors: dict[tuple[str, str | None], str] = {}
        self.subtrees: dict[str, tuple[list[Kid], list[str]]] = {}
        self.truncated: list[str] = []

    def view(self, key: str) -> Issue | None:
        if key not in self.issues and key not in self.view_errors:
            try:
                self.issues[key] = get_issue(self.fetcher, key)
            except Exception as exc:  # a malformed reply fails only the pages that need this key
                self.view_errors[key] = _message(key, exc)
        return self.issues.get(key)

    def search(self, key: str, issuetype: str | None = None) -> list[ChildRef] | None:
        wanted = (key, issuetype)
        if wanted not in self.searches and wanted not in self.search_errors:
            try:
                refs, truncated = children(self.fetcher, key, issuetype)
            except Exception as exc:
                self.search_errors[wanted] = _message(key, exc)
            else:
                self.searches[wanted] = sorted(refs, key=lambda r: _key_order(r.key))
                if truncated and key not in self.truncated:
                    self.truncated.append(key)
        return self.searches.get(wanted)

    def errors(self, key: str, issuetype: str | None = None) -> list[str]:
        found = [self.view_errors.get(key), self.search_errors.get((key, issuetype))]
        return [e for e in found if e]

    def subtree(self, vm: str) -> tuple[list[Kid], list[str]]:
        """The VM's children, each viewed, and the failures (empty when complete)."""
        if vm not in self.subtrees:
            refs = self.search(vm)
            kids: list[Kid] = []
            failures = [] if refs is not None else [self.search_errors[(vm, None)]]
            for ref in refs or []:
                issue = self.view(ref.key)
                if issue is None:
                    failures.append(self.view_errors[ref.key])
                else:
                    kids.append((ref, issue))
            self.subtrees[vm] = (kids, failures)
        return self.subtrees[vm]


@dataclass
class _Page:
    key: str
    kind: str
    path: str
    issue: Issue | None
    old: str | None
    meta: dict
    failures: list[str]
    aliases: list[str] = field(default_factory=list)


def _vm_stub(ref: ChildRef) -> Issue:
    """A VM as the typed child search reports it: the initiative's snapshot never depends on which VMs were viewed."""
    raw = {"Key": ref.key, "Summary": ref.summary, "Status": ref.status, "Assignee": ref.assignee}
    return Issue(
        ref.key, ref.summary, VALUE_MILESTONE, ref.status, "", "", ref.assignee, (), None, None, None, None, raw
    )


def _day(day: date) -> date:
    """A fresh date object: ruamel writes one object used twice as a YAML anchor and alias."""
    return date(day.year, day.month, day.day)


def _href(source: str, target: str) -> str:
    return relative_href(PurePosixPath(source), PurePosixPath(target))


def _target(source: str, href: object) -> str | None:
    if not isinstance(href, str) or not href.strip():
        return None
    return posixpath.normpath(posixpath.join(posixpath.dirname(source), unquote(href.strip())))


def _as_list(value: object) -> list:
    if value is None:
        return []
    return list(value) if isinstance(value, list) else [value]


def _read(path: Path) -> str:
    return path.read_bytes().decode("utf-8")


def _work_list(pages: list[TrackedPage], key: str | None) -> list[str]:
    if key is not None:
        return [key]
    initiatives = {p.path for p in pages if p.path.startswith("initiatives/")}
    work = [p.key for p in pages if p.path in initiatives]
    work += [
        p.key
        for p in pages
        if p.path.startswith("milestones/") and _target(p.path, p.meta.get("initiative")) not in initiatives
    ]
    return list(dict.fromkeys(work))


# -- adoption ------------------------------------------------------------------

PROJECTS = "projects"
_FRAME = {"initiative": INITIATIVE_FRAME, "milestone": MILESTONE_FRAME}
_H12 = re.compile(r"^(#{1,2}) +(.+?)[ \t]*$", re.MULTILINE)
_H2 = 2


def _meta(brain: Path, rel: str) -> dict:
    try:
        data = parse(_read(brain / rel)).data
    except OSError, UnicodeDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _has_code(brain: Path, rel: str, code: str) -> bool:
    """The page names the alias code exactly: `M1.2` is in `XY-M1.2 notes` but not in `M1.2.1 notes`."""
    data = _meta(brain, rel)
    names = [PurePosixPath(rel).stem, data.get("title"), *_aliases(data.get("aliases"))]
    forms = "|".join(re.escape(c) for c in dict.fromkeys((code, code.replace(".", "-"))))
    pattern = re.compile(rf"(?<![A-Za-z0-9.])(?:{forms})(?![0-9]|[.-][0-9])", re.IGNORECASE)
    return any(isinstance(n, str) and pattern.search(n) for n in names)


def _candidates(brain: Path, page: _Page) -> list[tuple[str, str, float]]:
    """`projects/` pages that may already describe the page about to be created, best first."""
    assert page.issue is not None
    code = alias_code(page.issue.summary)
    queries = [(page.issue.summary, None)]
    if code:
        queries += [(c, c) for c in dict.fromkeys((code, strip_code_prefix(code)))]
    best: dict[str, tuple[str, str, float]] = {}
    for query, exact in queries:
        for path, title, score in similar_pages(brain, query):
            if not path.startswith(f"{PROJECTS}/") or (exact and not _has_code(brain, path, exact)):
                continue
            jira = _meta(brain, path).get("jira")
            if isinstance(jira, str) and jira and jira != page.key:
                continue
            if path not in best or score > best[path][2]:
                best[path] = (path, title, score)
    return sorted(best.values(), key=lambda h: (-h[2], h[0]))


def _check_adopt(brain: Path, rel: str, key: str | None) -> None:
    path = PurePosixPath(rel)
    inside = path.parts[:1] == (PROJECTS,) and len(path.parts) > 1 and ".." not in path.parts
    if not inside or path.suffix != ".md" or path.name == "index.md" or not (brain / rel).is_file():
        raise TrackError(f"--adopt {rel}: not an existing page under {PROJECTS}/")
    jira = _meta(brain, rel).get("jira")
    if isinstance(jira, str) and jira and jira != key:
        raise TrackError(f"{rel} already tracks {jira}" + (f"; cannot adopt it for {key}" if key else ""))


def _adoption_gate(
    brain: Path, new_pages: list[_Page], options: TrackOptions, warnings: list[str]
) -> tuple[dict[str, str], list[AdoptCandidate]]:
    """Step 4: per page about to be created, adopt a `projects/` page, create it, or ask.

    Returns the adoptions (key -> project page) and the keys that need a decision.
    """
    targets: dict[str, str] = {}
    for key, rel in options.adopt.items():
        _check_adopt(brain, rel, key)
        if rel in targets:
            raise TrackError(f"--adopt {rel} is given for both {targets[rel]} and {key}")
        targets[rel] = key
    creating = {p.key for p in new_pages}
    for key, rel in options.adopt.items():
        if key not in creating:
            warnings.append(f"{key} is not created in this run; --adopt {rel} ignored")
    decisions: dict[str, str] = {}
    needed: list[AdoptCandidate] = []
    for page in new_pages:
        assert page.issue is not None
        if page.key in options.adopt:
            decisions[page.key] = options.adopt[page.key]
        elif page.key not in options.no_adopt:
            hits = _candidates(brain, page)
            if hits:
                needed.append(AdoptCandidate(page.key, page.issue.summary, hits))
    return decisions, needed


def _heads(body: str) -> list[tuple[int, int, str]]:
    ranges = code_ranges(body)
    return [(m.start(), len(m.group(1)), m.group(2)) for m in _H12.finditer(body) if not in_ranges(m.start(), ranges)]


def _chunks(body: str) -> list[tuple[int, str, str]]:
    """The body cut at level 1 and 2 headings: (level, title, text); the text before the first is level 0."""
    heads = _heads(body)
    starts = [0] + [p for p, _, _ in heads if p > 0]
    found = {p: (level, title) for p, level, title in heads}
    ends = [*starts[1:], len(body)]
    return [(*found.get(s, (0, "")), body[s:e]) for s, e in zip(starts, ends, strict=True)]


def _rename_colliding(body: str, kind: str) -> str:
    """A hand-written `## <H>` that the script or the framing step would write becomes `## <H> notes`.

    `<H>` is a frame heading of `kind` or a managed heading without its marker; `## <H> notes 2`, 3... when taken.
    """
    chunks = _chunks(body)
    taken = {title for _, title, _ in chunks}
    managed = dict(MANAGED[kind])
    parts = []
    for level, title, text in chunks:
        hand = title in _FRAME[kind] or (title in managed and f"<!-- okf-track:{managed[title]} -->" not in text)
        if level == _H2 and hand:
            name, n = f"{title} notes", 1
            while name in taken:
                n += 1
                name = f"{title} notes {n}"
            taken.add(name)
            first, nl, rest = text.partition("\n")
            parts.append(first.replace(title, name, 1) + nl + rest)
        else:
            parts.append(text)
    return "".join(parts)


def _separated(text: str) -> str:
    text = text if text.endswith("\n") else text + "\n"
    return text if text.endswith("\n\n") else text + "\n"


def _move_out_of_frame(body: str, kind: str) -> str:
    """Sections not in the layout that sit before a frame or managed heading go after the layout sections."""
    chunks = _chunks(body)
    h2 = [i for i, (level, _, _) in enumerate(chunks) if level == _H2]
    if not h2:
        return body
    stop = next((i for i, (level, _, _) in enumerate(chunks) if level == 1 and i > h2[0]), len(chunks))
    region = range(h2[0], stop)
    anchors = set(_FRAME[kind]) | {h for h, _ in MANAGED[kind]}
    layout = anchors | set(NOTES)
    last_anchor = max((i for i in region if chunks[i][1] in anchors), default=None)
    if last_anchor is None:
        return body
    movable = [i for i in region if i < last_anchor and chunks[i][1] not in layout]
    if not movable:
        return body
    last_layout = max(i for i in region if chunks[i][1] in layout)
    order = [i for i in region if i not in movable and i <= last_layout] + movable
    order += [i for i in region if i > last_layout]
    texts = [_separated(chunks[i][2]) if n < len(order) - 1 else chunks[i][2] for n, i in enumerate(order)]
    if stop < len(chunks):
        texts[-1] = _separated(texts[-1])
    return "".join(c[2] for c in chunks[: h2[0]]) + "".join(texts) + "".join(c[2] for c in chunks[stop:])


@dataclass(frozen=True)
class _Move:
    new: str
    kind: str
    summary: str | None  # the Jira summary that becomes the title; None outside a track run


def _rebased_sources(brain: Path, data: dict, old: str, new: str) -> list | None:
    """`sources` with page-relative resources re-pointed from `new`, or None when no entry changes."""
    sources = data.get("sources")
    if not isinstance(sources, list):
        return None
    rebased, changed = [], False
    for entry in sources:
        resource = entry.get("resource") if isinstance(entry, dict) else entry
        target = _target(old, resource) if isinstance(resource, str) and not _SCHEME.match(resource) else None
        if target is None or target.startswith("../") or not (brain / target).is_file():
            rebased.append(entry)
            continue
        href = _href(new, target)
        changed |= href != resource
        rebased.append({**entry, "resource": href} if isinstance(entry, dict) else href)
    return rebased if changed else None


def _adopted_text(brain: Path, old: str, move: _Move) -> str:
    """The project page as a tracked page: `type` set, `subtype` dropped, hand-written text kept.

    A title other than the Jira summary is kept as an alias, since compose replaces `title` with the summary.
    """
    text = _read(brain / old)
    fields: dict[str, object] = {"type": move.kind, "subtype": None}
    data = parse(text).data
    if isinstance(data, dict):
        sources = _rebased_sources(brain, data, old, move.new)
        if sources is not None:  # only a page moved from a subfolder: `projects/x.md`, `milestones/x.md` share depth
            fields["sources"] = sources
        title, aliases = data.get("title"), _as_list(data.get("aliases"))
        known = {str(a).casefold() for a in aliases}
        if isinstance(title, str) and title.strip() and move.summary is not None:
            if title.strip().casefold() != move.summary.casefold() and title.strip().casefold() not in known:
                fields["aliases"] = [*aliases, title.strip()]
    adopted = set_fields(text, fields)
    body = parse(adopted).body
    head = adopted[: len(adopted) - len(body)]
    return head + _move_out_of_frame(_rename_colliding(body, move.kind), move.kind)


def _new_path(brain: Path, old: str, kind: str, taken: set[str]) -> str:
    folder, stem = _FOLDER[kind], PurePosixPath(old).stem
    path, n = f"{folder}/{stem}.md", 1
    while path in taken or (brain / path).exists():
        n += 1
        path = f"{folder}/{stem}-{n}.md"
    taken.add(path)
    return path


def _link_files(brain: Path) -> list[str]:
    """Every page that can link to a wiki page: wiki folders (indexes included), the root index and the log."""
    found = {
        p.relative_to(brain).as_posix()
        for folder in WIKI_FOLDERS
        for p in (brain / folder).rglob("*.md")
        if p.is_file()
    }
    found |= {name for name in ("index.md", LOG) if (brain / name).is_file()}
    return sorted(found)


@dataclass
class _Adoption:
    moves: dict[str, str]  # old path -> new path
    writes: dict[str, str]  # path -> new text, the moved pages under their new path
    store: TaskStore | None  # the task store to save, when a task's page moved


def _plan_adoption(brain: Path, moves: dict[str, _Move]) -> _Adoption:
    """Every text adoption writes, computed before anything is written; raises ValueError when one cannot be."""
    texts: dict[str, str] = {}
    for old, move in moves.items():
        try:
            texts[old] = _adopted_text(brain, old, move)
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            raise ValueError(f"{old}: {exc}") from exc
    renames = {PurePosixPath(old): PurePosixPath(move.new) for old, move in moves.items()}
    writes: dict[str, str] = {}
    for rel in _link_files(brain):
        if rel in texts:
            text = texts[rel]
        else:
            try:
                text = _read(brain / rel)
            except (OSError, UnicodeDecodeError) as exc:  # a link to the old path may hide in it: adopt nothing
                raise ValueError(f"{rel}: unreadable, cannot rewrite its links ({type(exc).__name__})") from exc
        source = PurePosixPath(rel)
        new, _ = rewrite_md_targets(text, source, renames.get(source, source), renames)
        if rel in moves:
            writes[moves[rel].new] = new
        elif new != text:
            writes[rel] = new
    store = load_store(brain) if (brain / STORE).is_file() else None
    moved = False
    for task in store.tasks.values() if store else []:
        if task.page in moves:
            task.page = moves[task.page].new
            moved = True
    return _Adoption({old: move.new for old, move in moves.items()}, writes, store if moved else None)


def _apply_adoption(brain: Path, adoption: _Adoption) -> list[str]:
    """Write the moved pages, then the linking pages, then the task store; delete the old pages last.

    Returns the files changed.
    """
    moved = list(adoption.moves.values())
    changed = moved + [rel for rel in adoption.writes if rel not in moved]
    for rel in changed:
        target = brain / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(adoption.writes[rel].encode("utf-8"))
    if adoption.store is not None:
        save_store(brain, adoption.store)
        changed.append(STORE.as_posix())
    for old in adoption.moves:
        (brain / old).unlink()
        changed.append(old)
    gone = {PurePosixPath(p) for p in (*adoption.moves, *moved)}
    for folder in sorted({PurePosixPath(old).parent for old in adoption.moves}):
        index = (folder / "index.md").as_posix()
        if _drop_from_index(brain, index, gone) and index not in changed:
            changed.append(index)
    return changed


_ENTRY = re.compile(r"^\* \[(.*)\]\((\S+)\)(?: - (.*))?$")
_LIST_LINE = re.compile(r"^[ \t]*[-*+][ \t]")
_SUBFOLDERS = "# Subfolders"


def _generated_entries(text: str) -> tuple[str, list[Entry], list[Entry]]:
    """Title, note entries and subfolder entries of an index written by `render_generated_index`."""
    title, notes, subs = "", [], []
    target = notes
    for line in strip(text).splitlines():
        if line.startswith("# "):
            if not title:
                title = line[2:].strip()
            elif line.strip() == _SUBFOLDERS:
                target = subs
            continue
        match = _ENTRY.match(line)
        if match:
            target.append(Entry(match.group(1), match.group(2), match.group(3)))
    return title, notes, subs


def _write_if_changed(path: Path, old: str | None, new: str) -> bool:
    if new == old:
        return False
    path.write_bytes(new.encode("utf-8"))
    return True


def _drop_from_index(brain: Path, index: str, gone: set[PurePosixPath]) -> bool:
    """Drop the entries of `index` that link to a moved page; True when the file changed."""
    path = brain / index
    if not path.is_file():
        return False
    old = _read(path)
    source = PurePosixPath(index)

    def moved(text: str) -> bool:
        return bool(linked_paths(text, source) & gone)

    if is_generated(old):
        title, notes, subs = _generated_entries(old)
        keep = [e for e in notes if not moved(f"[x]({e.href})")]
        new = render_generated_index(title, keep, subs, False) if len(keep) != len(notes) else old
    else:
        lines = old.splitlines(keepends=True)
        new = "".join(line for line in lines if not (_LIST_LINE.match(line) and moved(line)))
    return _write_if_changed(path, old, new)


def adopt_page(brain: Path, old: str, kind: str) -> tuple[str, list[str]]:
    """Move the `projects/` page `old` into the folder for `kind` and rewrite every link and task to it."""
    _check_adopt(brain, old, None)
    new = _new_path(brain, old, kind, set())
    adoption = _plan_adoption(brain, {old: _Move(new, kind, None)})
    return new, _apply_adoption(brain, adoption)


class _Run:
    def __init__(  # noqa: PLR0913, PLR0917
        self,
        brain: Path,
        fetcher: Fetcher,
        settings: BrainSettings,
        today: date,
        options: TrackOptions,
        ref: str | None,
        now: datetime | None,
    ) -> None:
        self.brain, self.settings, self.today, self.options, self.ref = brain, settings, today, options, ref
        self.stamp = now.isoformat(timespec="seconds") if now else f"{today.isoformat()}T00:00:00+00:00"
        self.gathered: set[str] = set()
        self.fetch = _Fetch(fetcher)
        self.tracked = tracked_pages(brain)
        self.by_key: dict[str, TrackedPage] = {}
        for page in self.tracked:
            self.by_key.setdefault(page.key, page)
        self.initiatives: list[str] = []
        self.milestones: list[str] = []
        self.result = TrackResult()
        self.paths: dict[str, str] = {k: p.path for k, p in self.by_key.items()}
        self.vm_teams: dict[str, tuple[str, ...]] = {}
        self.adopted: dict[str, str] = {}  # new path -> old path
        self.planned_aliases: dict[str, str] = {}  # casefolded alias -> path of the page this run gives it
        self.designs: DesignRun | None = None

    # -- fetch phase -------------------------------------------------------

    def gather(self, key: str) -> None:
        if key in self.gathered:
            return
        self.gathered.add(key)
        issue = self.fetch.view(key)
        if issue is None:
            self.fail(self.fetch.errors(key))
            return
        if issue.issuetype == INITIATIVE:
            self._gather_initiative(issue)
        elif issue.issuetype == VALUE_MILESTONE:
            self._need(self.milestones, key)
            self.fetch.subtree(key)
            parent = issue.parent_key
            if parent:
                found = self.fetch.view(parent)
                if found is None or found.issuetype == INITIATIVE:
                    self._need(self.initiatives, parent)
                if found is not None and found.issuetype == INITIATIVE:
                    self.fetch.search(parent, VALUE_MILESTONE)
        else:
            refusal = f"{key} is a {issue.issuetype}, not an initiative or value milestone"
            if self.ref is not None:
                raise TrackError(refusal)
            self.fail([f"{self.by_key[key].path}: {refusal}"])

    def _gather_initiative(self, issue: Issue) -> None:
        self._need(self.initiatives, issue.key)
        for vm in self.fetch.search(issue.key, VALUE_MILESTONE) or []:
            kids, failures = self.fetch.subtree(vm.key)
            ours = not failures and is_ours(self._teams(vm.key, kids), self.settings)
            if vm.key in self.by_key or self.options.all_milestones or ours or failures:
                self._need(self.milestones, vm.key)

    @staticmethod
    def _need(needs: list[str], key: str) -> None:
        if key not in needs:
            needs.append(key)

    def fail(self, failures: list[str]) -> None:
        for failure in failures:
            if failure not in self.result.failed:
                self.result.failed.append(failure)

    def _teams(self, vm: str, kids: list[Kid]) -> tuple[str, ...]:
        teams = {
            t
            for ref, issue in kids
            if issue.issuetype == "Epic" and not is_closed(ref.status, self.settings)
            for t in teams_of(issue, self.settings, project_of(vm))
        }
        return tuple(sorted(teams))

    # -- plan --------------------------------------------------------------

    def plan(self) -> list[_Page]:
        pages: list[_Page] = []
        for kind, keys in (("initiative", self.initiatives), ("milestone", self.milestones)):
            for key in keys:
                issue = self.fetch.view(key)
                failures = self.fetch.errors(key)
                if kind == "initiative":
                    failures += self.fetch.errors(key, VALUE_MILESTONE)
                else:
                    failures += self.fetch.subtree(key)[1]
                existing = self.by_key.get(key)
                if existing is not None:
                    old = _read(self.brain / existing.path)
                    page_kind = _KIND[existing.path.split("/", 1)[0]]
                    if page_kind != kind and issue is not None:
                        failures.append(f"{existing.path}: folder says {page_kind} but {key} is a {issue.issuetype}")
                    pages.append(_Page(key, page_kind, existing.path, issue, old, existing.meta, failures))
                else:
                    pages.append(_Page(key, kind, "", issue, None, {}, failures))
        for vm, (kids, failures) in self.fetch.subtrees.items():
            if not failures:
                self.vm_teams[vm] = self._teams(vm, kids)
        return pages

    def adopt(self, pages: list[_Page], decisions: dict[str, str]) -> _Adoption | None:
        """Plan the adoptions: each adopted page then reads as an existing page at its new path.

        Returns None, with the pages reported failed, when any adoption cannot be computed.
        """
        if not decisions:
            return None
        taken: set[str] = set()
        moves: dict[str, _Move] = {}
        for page in pages:
            if page.key in decisions and page.issue is not None:
                old = decisions[page.key]
                moves[old] = _Move(_new_path(self.brain, old, page.kind, taken), page.kind, page.issue.summary)
        try:
            adoption = _plan_adoption(self.brain, moves)
        except ValueError as exc:  # unreadable page, frontmatter or task store: the run writes nothing
            self.fail([str(exc)])
            self.result.warnings.append(NOTHING_WRITTEN)
            return None
        for page in pages:
            if page.key in decisions:
                old = decisions[page.key]
                page.path, page.old = adoption.moves[old], adoption.writes[adoption.moves[old]]
                page.meta = parse(page.old).data or {}
                self.paths[page.key] = page.path
                self.adopted[page.path] = old
            elif page.old is not None and page.path in adoption.writes:  # links rewritten on a page this run writes
                page.old = adoption.writes[page.path]
        return adoption

    def name_new(self, pages: list[_Page]) -> None:
        taken: set[str] = set(self.adopted)
        for page in pages:
            if page.old is not None or page.failures or page.issue is None:
                continue
            folder = _FOLDER[page.kind]
            stem = kebab(page.issue.summary) or page.key.lower()
            path, n = f"{folder}/{stem}.md", 1
            while path in taken or (self.brain / path).exists():
                n += 1
                path = f"{folder}/{stem}-{n}.md"
            taken.add(path)
            page.path = path
            self.paths[page.key] = path

    def aliases(self, page: _Page) -> None:
        assert page.issue is not None
        wanted = [alias_code(page.issue.summary)]
        if self.options.alias and page.key == self.ref:
            wanted.append(self.options.alias)
        for alias in wanted:
            if not alias:
                continue
            owner = alias_owner(self.brain, alias)
            if owner is None or owner == page.path:
                owner = self.planned_aliases.get(alias.casefold())
            if owner is not None and owner != page.path:
                warning = f"alias {alias} is already used by {owner}; not added to {page.path}"
                if warning not in self.result.warnings:
                    self.result.warnings.append(warning)
                continue
            self.planned_aliases.setdefault(alias.casefold(), page.path)
            page.aliases.append(alias)

    # -- page text ---------------------------------------------------------

    def _old_rows(self, page: _Page) -> dict[str, tuple[tuple[str, ...], bool]]:
        """Teams and Ours per VM key from the page's current `value-milestones` table."""
        if page.old is None:
            return {}
        start, end = "<!-- okf-track:value-milestones -->", "<!-- /okf-track:value-milestones -->"
        s, e = page.old.find(start), page.old.find(end)
        if s < 0 or e < s:
            return {}
        by_path = {p: k for k, p in self.paths.items()}
        rows: dict[str, tuple[tuple[str, ...], bool]] = {}
        for line in page.old[s + len(start) : e].splitlines():
            cells = [c.strip().replace("\\|", "|") for c in _CELL.split(line.strip())[1:-1]]
            if len(cells) != _TABLE_COLUMNS:
                continue
            link = _LINK_CELL.match(cells[0])
            key = by_path.get(_target(page.path, link.group(1)) or "") if link else cells[0].split(" ", 1)[0]
            if key:
                rows[key] = (tuple(t for t in cells[2].split(", ") if t), cells[3] == "yes")
        return rows

    def _vm_rows(self, page: _Page) -> list[VmRow]:
        rows = []
        old_rows = self._old_rows(page)
        for ref in self.fetch.searches[(page.key, VALUE_MILESTONE)]:
            target = self.paths.get(ref.key)
            if target and not target.startswith("milestones/"):
                target = None
            teams = self.vm_teams.get(ref.key)
            if teams is None and ref.key in self.by_key:
                stored = self.by_key[ref.key].meta.get("teams")
                teams = tuple(str(t) for t in stored) if isinstance(stored, list) else None
            ours = is_ours(teams or (), self.settings)
            if teams is None and ref.key in old_rows:  # not fetched in this run and no page: keep what the table said
                teams, ours = old_rows[ref.key]
            href = _href(page.path, target) if target else None
            rows.append(VmRow(ref.key, ref.summary, ref.status, href, teams, ours))
        return rows

    def snapshot_kids(self, page: _Page) -> list[Kid]:
        if page.kind == "initiative":
            return [(ref, _vm_stub(ref)) for ref in self.fetch.searches[(page.key, VALUE_MILESTONE)]]
        return self.fetch.subtree(page.key)[0]

    def _blocks(self, page: _Page, since: object, asof: date, snap_href: str) -> dict[str, str]:
        assert page.issue is not None
        blocks = {"status": render_status(page.issue.status, str(since), asof, snap_href, page.issue.assignee)}
        if page.kind == "initiative":
            blocks["value-milestones"] = render_vm_table(self._vm_rows(page), asof)
            blocks["designs"] = render_initiative_designs(
                self.designs.initiative_designs(page) if self.designs is not None else []
            )
        else:
            kids = self.fetch.subtree(page.key)[0]
            blocks["contributions"] = render_contributions(kids, self.settings, project_of(page.key), asof)
            links, attached = self.designs.links(page) if self.designs is not None else ({}, [])
            blocks["design-work"] = render_design_work(kids, self.settings, links, attached)
        return blocks

    def _fields(self, page: _Page, data: dict, since: object, synced: date, snap: Snapshot) -> dict[str, object]:
        issue = page.issue
        assert issue is not None
        snap_href = _href(page.path, snap.md_path)
        fields: dict[str, object] = {"type": page.kind, "title": issue.summary}
        if is_empty_value(data.get("description")):
            fields["description"] = f"Tracked {issue.issuetype} in Jira: {issue.summary}."
        if "tags" not in data:
            fields["tags"] = []
        fields["timestamp"] = self.stamp
        fields["jira"] = page.key
        url = jira_url(page.key, self.settings.tracking_jira_base_url)
        if url:
            fields["jira_url"] = url
        fields |= {
            "jira_status": issue.status,
            "status_since": _day(since) if isinstance(since, date) else since,
            "synced": _day(synced),
            "snapshot": snap_href,
            "description_sha256": snap.description_sha256,
        }
        if page.kind == "milestone":
            parent = self.paths.get(issue.parent_key or "")
            if parent and parent.startswith("initiatives/"):
                fields["initiative"] = _href(page.path, parent)
            fields["teams"] = list(self.vm_teams[page.key])
        aliases = _as_list(data.get("aliases"))
        known = {str(a).casefold() for a in aliases}
        fields["aliases"] = aliases + [a for a in page.aliases if a.casefold() not in known]
        sources = _as_list(data.get("sources"))
        entry = {"resource": snap_href, "title": f"Jira {page.key} {self.today.isoformat()}"}
        if snap.created and not any(isinstance(s, dict) and s.get("resource") == snap_href for s in sources):
            sources.append(entry)
        fields["sources"] = sources
        return {k: v for k, v in fields.items() if k not in data or data[k] != v}

    def compose(self, page: _Page, snap: Snapshot, asof: date) -> str:
        """The page's full new text; `asof` is the refresh date stated on the page (synced and the status block)."""
        assert page.issue is not None
        text = page.old if page.old is not None else "\n" + skeleton(page.kind, self.today)
        parsed = parse(text)
        if parsed.has_block and parsed.data is None:
            raise ValueError(f"cannot set frontmatter fields: {parsed.error}")
        data = parsed.data or {}
        same = data.get("jira_status") == page.issue.status and not is_empty_value(data.get("status_since"))
        since = data["status_since"] if same else self.today
        body = parsed.body
        blocks = self._blocks(page, since, asof, _href(page.path, snap.md_path))
        for heading, name in MANAGED[page.kind]:
            body = replace_block(body, page.kind, heading, name, blocks[name])
        rebuilt = text[: len(text) - len(parsed.body)] + body
        fields = self._fields(page, data, since, asof, snap)
        without = {k: v for k, v in fields.items() if k != "timestamp"}
        new = set_fields(rebuilt, without)
        return new if new == page.old else set_fields(rebuilt, fields)

    def status_change(self, page: _Page) -> str | None:
        assert page.issue is not None
        old = page.meta.get("jira_status")
        if isinstance(old, str) and old and old != page.issue.status:
            return f"{page.key}: {old} -> {page.issue.status}"
        return None

    # -- write phase -------------------------------------------------------

    def ready(self, pages: list[_Page]) -> list[_Page]:
        """The pages whose new text can be computed, sorted by path; every other page is reported failed."""
        ready: list[_Page] = []
        for page in pages:
            if page.failures:
                self.fail(page.failures)
                continue
            try:
                description_md(page.issue)
            except AdfError:
                self.fail([f"{page.key}: description could not be converted"])
                continue
            self.aliases(page)
            try:  # a trial with a stand-in snapshot: nothing is written for a page whose text cannot be computed
                self.compose(page, Snapshot(f"{RAW}/jira/{page.key}/trial.md", "", True, ""), self.today)
            except (BlockError, ValueError) as exc:
                self.fail([f"{self.adopted.get(page.path, page.path)}: {exc}"])
                continue
            ready.append(page)
        return sorted(ready, key=lambda p: p.path)

    def write_all(self, pages: list[_Page]) -> dict[str, int]:
        """Write the pages; count those created and those updated beyond the refresh dates.

        A page whose only change is the refresh dates (synced, timestamp, as-of) is `refreshed`, not `updated`.
        """
        counts = {"created": 0, "updated": 0, "adopted": 0}
        for page in pages:
            verb, changed = self.write(page)
            if verb == "updated" and not changed:
                verb = "refreshed"
            if page.path in self.adopted:
                verb, changed = "adopted", True
                self.result.lines.append(f"adopted {self.adopted[page.path]} -> {page.path}")
            else:
                self.result.lines.append(f"{verb} {page.path}")
            if verb != "unchanged":
                change = self.status_change(page)
                if change:
                    self.result.status_changes.append(change)
                if changed:
                    counts[verb] += 1
            if self.needs_framing(page):
                self.result.needs_framing.append(page.path)
        return counts

    def write(self, page: _Page) -> tuple[str, bool]:
        """Write one page (snapshot first); return its verb and whether it changed beyond the refresh dates."""
        assert page.issue is not None
        snap = write_snapshot(self.brain, page.issue, self.snapshot_kids(page), self.today)
        new = self.compose(page, snap, self.today)
        if new == page.old:
            return "unchanged", False
        target = self.brain / page.path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(new.encode("utf-8"))
        if page.old is None:
            return "created", True
        previous = page.meta.get("synced")
        if snap.created or self.status_change(page) or not isinstance(previous, date):
            return "updated", True
        return "updated", self.compose(page, snap, previous) != page.old

    def needs_framing(self, page: _Page) -> bool:
        data = parse(_read(self.brain / page.path)).data or {}
        return data.get("frame_sha256") != data.get("description_sha256")


def _index(brain: Path, folder: str) -> None:
    index_path = PurePosixPath(folder) / "index.md"
    entries: list[tuple[PurePosixPath, Entry]] = []
    for md in sorted((brain / folder).glob("*.md")):
        if md.name == "index.md":
            continue
        rel = PurePosixPath(folder) / md.name
        try:
            data = parse(_read(md)).data or {}
        except OSError, UnicodeDecodeError:
            data = {}
        title, description = data.get("title"), data.get("description")
        entries.append(
            (
                rel,
                Entry(
                    title.strip() if isinstance(title, str) and title.strip() else md.stem,
                    relative_href(index_path, rel),
                    description.strip() if isinstance(description, str) and description.strip() else None,
                ),
            )
        )
    target = brain / index_path
    old = _read(target) if target.exists() else None
    if old is not None and not is_generated(old):
        linked = linked_paths(old, index_path)
        missing = sorted((e for p, e in entries if p not in linked), key=lambda e: e.title.casefold())
        new = update_curated_index(old, missing, False)
    else:
        new = render_generated_index(folder, [e for _, e in entries], [], False)
    if new != old:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(new.encode("utf-8"))


def _root_index(brain: Path) -> None:
    """Keep links from the root index to the tracked folders' indexes (creating a generated root index if none)."""
    wanted = [(PurePosixPath(f) / "index.md", Entry(f, f"{f}/index.md", None)) for f in (*TRACKED, DESIGNS)]
    path = brain / "index.md"
    old = _read(path) if path.exists() else None
    if old is None:
        new = render_generated_index(brain.name, [], [e for _, e in wanted], True)
    elif is_generated(old):
        title, notes, subs = _generated_entries(old)
        hrefs = {e.href for e in subs}
        missing = [e for _, e in wanted if e.href not in hrefs]
        new = render_generated_index(title, notes, subs + missing, True) if missing else old
    else:
        linked = linked_paths(old, PurePosixPath("index.md"))
        missing = [e for p, e in wanted if p not in linked]
        new = update_curated_index(old, missing, True) if missing else old
    _write_if_changed(path, old, new)


def _log(brain: Path, today: date, lines: list[str]) -> None:
    log = brain / LOG
    old = _read(log) if log.exists() else None
    text = old
    for line in lines:
        if not has_log_entry(text, today, line):
            text = add_log_entry(text, today, line)
    if text is not None and text != old:
        log.write_bytes(text.encode("utf-8"))


def _check_alias(brain: Path, target: str | None, alias: str | None, has_ref: bool) -> None:
    """Refuse an alias that another tracked or design page has; `target` is the ref's page path, if it has one."""
    if not alias:
        return
    if not has_ref:
        raise TrackError("--alias needs a ref")
    owner = alias_owner(brain, alias)
    if owner is not None and owner != target:
        raise TrackError(f"alias {alias} is already used by {owner}")


def _extract_result(brain: Path, design: DesignPage | None) -> TrackResult:
    from okfmig.designtrack import extract_target  # noqa: PLC0415  (designtrack imports this module)

    if design is None:
        raise TrackError("--extract needs a design page ref")
    page, latest, previous = extract_target(brain, design.path)
    return TrackResult(lines=[f"extract: {page} {latest}" + (f" previous: {previous}" if previous else "")])


def _refuse_ambiguous(brain: Path, ref: str | None, design: DesignPage | None) -> None:
    """Refuse a ref that names both a design page and a tracked initiative or milestone page."""
    if ref is None or design is None:
        return
    text = ref.strip()
    url = _URL.search(text)
    key = text if _KEY.match(text) else (url.group(1) if url else None)
    pages = tracked_pages(brain)
    tracked = [p.path for p in pages if p.key == key] if key else [p.path for p in _name_hits(pages, text)]
    if tracked:
        raise TrackError(f"{ref} matches a design page and a tracked page:\n" + "\n".join([design.path, *tracked]))


def track(  # noqa: PLR0913, PLR0917
    brain: Path,
    ref: str | None,
    fetcher: Fetcher,
    settings: BrainSettings,
    today: date,
    options: TrackOptions,
    *,
    now: datetime | None = None,
    confluence: ConfluenceFetcher | None = None,
) -> TrackResult:
    from okfmig.designtrack import DesignRun, resolve_design  # noqa: PLC0415  (designtrack imports this module)

    design = resolve_design(brain, ref) if ref is not None else None
    _refuse_ambiguous(brain, ref, design)
    if options.extract:
        return _extract_result(brain, design)
    key = resolve_ref(brain, ref) if ref is not None and design is None else None
    run = _Run(brain, fetcher, settings, today, options, key, now)
    target = design.path if design is not None else (run.by_key[key].path if key in run.by_key else None)
    _check_alias(brain, target, options.alias, ref is not None)
    designs = DesignRun(run, confluence, design)
    designs.check(key)
    result = run.result
    if not settings.tracking_teams:
        result.warnings.append(NO_TEAMS)
    work_list = DesignRun.owner_keys(run, design) if design is not None else _work_list(run.tracked, key)
    for work in work_list:
        run.gather(work)
    designs.fetch_attached()
    designs.refuse_hld_detach()
    if key is None and design is None:  # a tracked milestone its initiative no longer lists is refreshed as a VM ref
        for page in run.tracked:
            if page.path.startswith("milestones/") and page.key not in run.milestones:
                run.gather(page.key)
    pages = run.plan()
    result.truncated = list(run.fetch.truncated)
    new_pages = [p for p in pages if p.old is None and not p.failures]
    decisions, result.adopt_needed = _adoption_gate(brain, new_pages, options, result.warnings)
    if result.adopt_needed:
        return result
    adoption = run.adopt(pages, decisions)
    if decisions and adoption is None:
        return result
    run.name_new(pages)
    ready = run.ready(pages)
    if adoption is not None:
        if any(p.path in run.adopted for p in pages if p not in ready):
            result.warnings.append(NOTHING_WRITTEN)
            return result
        moved = set(adoption.moves.values())
        changed = _apply_adoption(brain, adoption)
        result.lines += [f"relinked {rel}" for rel in changed if rel not in moved and rel not in adoption.moves]
    run.designs = designs
    designs.discover(ready)
    counts = run.write_all(ready)
    design_counts = run.designs.write_all()
    for folder in (*TRACKED, DESIGNS):
        _index(brain, folder)
    _root_index(brain)
    if (
        counts["created"]
        or counts["updated"]
        or counts["adopted"]
        or design_counts["created"]
        or design_counts["changed"]
    ):
        summary = (
            f"* **Track**: {counts['updated']} pages updated, {counts['created']} created, "
            f"{counts['adopted']} adopted, {len(result.status_changes)} status changes, "
            f"{design_counts['changed']} designs changed, {design_counts['created']} created"
        )
        changes = [f"* **Track**: {c.replace(': ', ' ', 1)}" for c in result.status_changes]
        changes += [f"* **Track**: {c}" for c in run.designs.changes]
        _log(brain, today, [summary, *changes])
    return result


def mark_framed(brain: Path, ref: str) -> str:
    key = resolve_ref(brain, ref)
    page = next((p for p in tracked_pages(brain) if p.key == key), None)
    if page is None:
        raise TrackError(f"no tracked page for {key}")
    sha = page.meta.get("description_sha256")
    if not isinstance(sha, str) or not sha:
        raise TrackError(f"{page.path} has no description_sha256; run track first")
    path = brain / page.path
    old = _read(path)
    try:
        new = set_fields(old, {"frame_sha256": sha})
    except ValueError as exc:
        raise TrackError(f"{page.path}: {exc}") from exc
    if new != old:
        path.write_bytes(new.encode("utf-8"))
    return page.path
