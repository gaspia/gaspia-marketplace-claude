"""Architecture designs in a track run: found from the HLD children of refreshed milestones, fetched, snapshotted.

`tracking` calls in through `DesignRun` and `resolve_design` only; this module imports from `tracking`.
"""

import json
import posixpath
import re
import shutil
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path, PurePosixPath

from okfmig.adf import AdfError, media_names
from okfmig.brain import WORKDIR
from okfmig.confluence import ConfluenceError, ConfluenceFetcher, ConfluencePage, get_page, page_id_of
from okfmig.designpage import UNLINKED, design_skeleton, render_extracted, render_related, render_source, set_block
from okfmig.designsnap import DesignSnapshot, write_confluence_snapshot, write_jira_design_snapshot
from okfmig.designsrc import sources_of
from okfmig.frontmatter import first_h1, is_empty_value, parse, set_fields
from okfmig.jira import Issue
from okfmig.planner import kebab
from okfmig.tracking import (
    TrackError,
    _aliases,
    _as_list,
    _day,
    _href,
    _norm,
    _Page,
    _read,
    _Run,
    _target,
)
from okfmig.trackpage import BlockError, _end, _start, is_closed, jira_url

DESIGNS = "designs"
HLD = "HLD"
_KINDS = ("confluence", "jira")
_UNLINKED = re.compile(re.escape(UNLINKED).replace(re.escape("{day}"), r"(\d{4}-\d{2}-\d{2})"))


@dataclass
class DesignPage:
    path: str
    kind: str
    id: str
    title: str
    aliases: tuple[str, ...]
    meta: dict


def design_pages(brain: Path) -> list[DesignPage]:
    """Pages in `designs/` that name their source: `design_source` plus `confluence` or `hld`."""
    pages: list[DesignPage] = []
    for md in sorted((brain / DESIGNS).glob("*.md")):
        if md.name == "index.md":
            continue
        try:
            parsed = parse(_read(md))
        except OSError, UnicodeDecodeError:
            continue
        data = parsed.data
        if not isinstance(data, dict) or data.get("design_source") not in _KINDS:
            continue
        kind = data["design_source"]
        hlds = [str(h) for h in _as_list(data.get("hld"))]
        if kind == "confluence" and not is_empty_value(data.get("confluence")):
            source_id = str(data["confluence"])
        elif kind == "jira" and hlds:
            source_id = hlds[0]
        else:
            continue
        title = data.get("title")
        if not isinstance(title, str) or not title.strip():
            title = first_h1(parsed.body) or md.stem
        pages.append(DesignPage(f"{DESIGNS}/{md.name}", kind, source_id, title, _aliases(data.get("aliases")), data))
    return pages


def resolve_design(brain: Path, ref: str) -> DesignPage | None:
    """The design page `ref` names (alias, title, stem, path, Confluence page id or URL, HLD key); None when none."""
    text = ref.strip()
    wanted, page_id = _norm(text), page_id_of(text)
    hits = {
        p.path: p
        for p in design_pages(brain)
        if wanted in {_norm(a) for a in p.aliases}
        or wanted in {_norm(p.title), _norm(Path(p.path).stem), _norm(p.path)}
        or text == p.id
        or (page_id is not None and p.kind == "confluence" and p.id == page_id)
    }
    if len(hits) > 1:
        raise TrackError(f"{ref} matches several design pages:\n" + "\n".join(sorted(hits)))
    return next(iter(hits.values()), None)


def mark_design_framed(brain: Path, ref: str) -> str:
    """Record that the Summary and the change log are written up to the latest snapshot."""
    page = resolve_design(brain, ref)
    if page is None:
        raise TrackError(f"no design page matches {ref}")
    sha = page.meta.get("content_sha256")
    if not isinstance(sha, str) or not sha:
        raise TrackError(f"{page.path} has no content_sha256; run track first")
    fields: dict[str, object] = {
        "summary_sha256": sha,
        "changes_sha256": sha,
        "changes_snapshot": page.meta.get("snapshot"),
    }
    if page.kind == "confluence":
        fields["changes_version"] = page.meta.get("confluence_version")
    path = brain / page.path
    old = _read(path)
    try:
        new = set_fields(old, fields)
    except ValueError as exc:
        raise TrackError(f"{page.path}: {exc}") from exc
    if new != old:
        path.write_bytes(new.encode("utf-8"))
    return page.path


_EXTRACTED_ITEM = re.compile(
    r"^- \[(?P<title>(?:\\.|[^\]\\])*)\]\((?P<href>.*?)\)(?P<sup> \(superseded\))?$"
)  # what `render_extracted` writes: link text with `[` and `]` escaped


def _page_entry(file: Path, rel: str) -> tuple[str, bool]:
    """Title and superseded flag read from the decision or concept page `file`."""
    try:
        data = parse(_read(file)).data
    except (OSError, UnicodeDecodeError) as exc:
        raise TrackError(f"cannot read {rel}: {exc}") from exc
    data = data if isinstance(data, dict) else {}
    title = data.get("title")
    return (title if isinstance(title, str) and title.strip() else file.stem), not is_empty_value(
        data.get("superseded")
    )


def _brain_relative(page_path: str, href: object) -> str | None:
    return _target(page_path, href)


def extract_target(brain: Path, ref: str) -> tuple[str, str, str | None]:
    """The design page, its latest snapshot and the snapshot last extracted from (brain-relative paths)."""
    page = _design_ref(brain, ref)
    latest = _brain_relative(page.path, page.meta.get("snapshot"))
    if latest is None:
        raise TrackError(f"{page.path} has no snapshot; run track first")
    return page.path, latest, _brain_relative(page.path, page.meta.get("extracted_snapshot"))


def _existing_extracted(body: str) -> list[tuple[str, str, bool]]:
    start, end = _start("extracted"), _end("extracted")
    if start not in body or end not in body:
        return []
    items = []
    for line in body[body.index(start) + len(start) : body.index(end)].splitlines():
        m = _EXTRACTED_ITEM.match(line.strip())
        if m:
            title = re.sub(r"\\([\[\]])", r"\1", m["title"])
            items.append((title, m["href"], m["sup"] is not None))
    return items


_EXTRACTABLE = ("decisions", "concepts")


def mark_extracted(brain: Path, ref: str, pages: list[str], today: date) -> str:
    """Record that decisions and concepts were extracted from the latest snapshot; merge `pages` into the block."""
    page = _design_ref(brain, ref)
    sha = page.meta.get("content_sha256")
    if not isinstance(sha, str) or not sha:
        raise TrackError(f"{page.path} has no content_sha256; run track first")
    fresh = []
    for rel in pages:
        target = posixpath.normpath(rel.strip().replace("\\", "/"))
        if posixpath.isabs(target) or Path(rel.strip()).is_absolute() or target.split("/")[0] == "..":
            raise TrackError(f"{rel} is not a page in the brain")
        if target.split("/")[0] not in _EXTRACTABLE:
            raise TrackError(f"{rel} is not under decisions/ or concepts/")
        file = brain / target
        if not file.is_file():
            raise TrackError(f"no page {rel} in the brain")
        title, sup = _page_entry(file, rel)
        fresh.append((title, _href(page.path, target), sup))
    path = brain / page.path
    old = _read(path)
    fields: dict[str, object] = {"extracted_sha256": sha, "extracted_snapshot": page.meta.get("snapshot")}
    try:
        text = set_fields(old, fields)
        parsed = parse(text)
        entries = []
        for old_title, href, old_sup in _existing_extracted(parsed.body):
            target, (title, sup) = _target(page.path, href), (old_title, old_sup)
            try:  # the marker is read from the page each time; an unreadable target keeps its line as written
                if target and (brain / target).is_file():
                    title, sup = _page_entry(brain / target, target)
            except TrackError:
                pass
            entries.append((title, href, sup))
        seen = {_target(page.path, h) for _, h, _ in entries}
        for title, href, sup in fresh:
            if _target(page.path, href) not in seen:
                seen.add(_target(page.path, href))
                entries.append((title, href, sup))
        version = page.meta.get("confluence_version") if page.kind == "confluence" else None
        content = render_extracted(entries, today, version if isinstance(version, int) else None)
        body = set_block(parsed.body, "Extracted", "extracted", content)
        text = text[: len(text) - len(parsed.body)] + body
    except (ValueError, BlockError) as exc:
        raise TrackError(f"{page.path}: {exc}") from exc
    if text != old:
        path.write_bytes(text.encode("utf-8"))
    return page.path


def _targets(page_path: str, value: object) -> list[str]:
    return [t for t in (_target(page_path, h) for h in _as_list(value)) if t]


def _related_text(
    pages: dict[str, DesignPage], path: str, data: dict, title_of: Callable[[DesignPage], str] | None = None
) -> str:
    """The managed `## Related designs` content of the design at `path`, read from the pages' frontmatter."""

    def title(page: DesignPage) -> str:
        return title_of(page) if title_of else page.title

    def entry(target: str, inferred: bool) -> tuple[str, str, bool] | None:
        other = pages.get(target)
        return (title(other), _href(path, other.path), inferred) if other is not None else None

    inferred_of = set(_targets(path, data.get("related_inferred")))
    whole = _target(path, data.get("part_of"))
    part_of = entry(whole, data.get("part_of_inferred") is True) if whole else None
    parts = sorted(
        (
            (title(p), _href(path, p.path), p.meta.get("part_of_inferred") is True)
            for p in pages.values()
            if _target(p.path, p.meta.get("part_of")) == path
        ),
        key=lambda e: (e[0].casefold(), e[1]),
    )
    related = [entry(t, t in inferred_of) for t in _targets(path, data.get("related"))]
    return render_related(part_of, parts, [e for e in related if e is not None])


def _swap_related(text: str, pages: dict[str, DesignPage], path: str, title_of=None) -> str:
    parsed = parse(text)
    content = _related_text(pages, path, parsed.data or {}, title_of)
    body = set_block(parsed.body, "Related designs", "related", content)
    return text[: len(text) - len(parsed.body)] + body


def relate(brain: Path, ref: str, other: str, how: str, inferred: bool) -> list[str]:
    """Set (`part_of`, `related`) or remove (`unrelate`) a relation; return the pages whose text changed."""
    if how not in ("part_of", "related", "unrelate"):
        raise TrackError(f"unknown relation {how}")
    a, b = (_design_ref(brain, r) for r in (ref, other))
    if a.path == b.path:
        raise TrackError(f"{a.path} cannot be related to itself")
    pinned = b.path in _targets(a.path, a.meta.get("relations_pinned")) or a.path in _targets(
        b.path, b.meta.get("relations_pinned")
    )
    if inferred and pinned:
        raise TrackError(f"{a.path} and {b.path} were related or unrelated by hand; inference leaves them alone")
    pages = {p.path: p for p in design_pages(brain)}
    previous_whole = _target(a.path, a.meta.get("part_of"))
    if inferred and how == "part_of" and previous_whole in _targets(a.path, a.meta.get("relations_pinned")):
        raise TrackError(f"{a.path} was made part of {previous_whole} by hand; inference leaves it alone")
    if how == "part_of" and _makes_cycle(pages, a.path, b.path):
        raise TrackError(f"{a.path} part of {b.path} would make a cycle")
    fields = {a.path: _relation_fields(a, b, how, inferred), b.path: _relation_fields(b, a, how, inferred, False)}
    touched = [a.path, b.path]
    if how == "part_of" and previous_whole and previous_whole not in touched and previous_whole in pages:
        touched.append(previous_whole)
    # compute every final text in memory first: nothing is written unless all of them can be composed
    originals, texts, fresh = {}, {}, dict(pages)
    try:
        for path in touched:
            originals[path] = _read(brain / path)
            texts[path] = set_fields(originals[path], fields[path]) if path in fields else originals[path]
            fresh[path] = replace(pages[path], meta=parse(texts[path]).data or {})
        for path in touched:
            texts[path] = _swap_related(texts[path], fresh, path)
    except (ValueError, BlockError, OSError) as exc:
        raise TrackError(f"cannot relate {a.path} and {b.path}: {exc}") from exc
    changed = [path for path in touched if texts[path] != originals[path]]
    for path in changed:
        (brain / path).write_bytes(texts[path].encode("utf-8"))
    return sorted(changed)


def _makes_cycle(pages: dict[str, DesignPage], part: str, whole: str) -> bool:
    """True when `whole`, or a design it is part of, is `part`."""
    seen, step = {part}, whole
    while step and step not in seen:
        seen.add(step)
        step = _target(step, pages[step].meta.get("part_of")) if step in pages else None
    return step == part


def _design_ref(brain: Path, ref: str) -> DesignPage:
    page = resolve_design(brain, ref)
    if page is None:
        raise TrackError(f"{ref} is not a design page")
    return page


def _relation_fields(page: DesignPage, peer: DesignPage, how: str, inferred: bool, owner: bool = True) -> dict:
    """The frontmatter `page` changes to relate (or unrelate) `peer`; `owner` is the page `part_of` is set on."""
    meta = page.meta
    fields: dict[str, object] = {}
    href = _href(page.path, peer.path)

    def listed(key: str) -> list[str]:
        return [h for h in _as_list(meta.get(key)) if _target(page.path, h) != peer.path]

    related, flagged, pins = listed("related"), listed("related_inferred"), listed("relations_pinned")
    if how == "part_of" and owner:
        fields["part_of"], fields["part_of_inferred"] = href, True if inferred else None
    elif how == "related":
        related.append(href)
        flagged += [href] if inferred else []
    elif how == "unrelate":
        if _target(page.path, meta.get("part_of")) == peer.path:
            fields["part_of"], fields["part_of_inferred"] = None, None
    if how in {"related", "unrelate"}:
        fields["related"], fields["related_inferred"] = related or None, flagged or None
    if not inferred:
        pins.append(href)
    fields["relations_pinned"] = pins or None
    return fields


def owner_paths(page: DesignPage) -> list[str]:
    """The milestone and initiative pages a design page lists, as brain paths."""
    hrefs = _as_list(page.meta.get("milestones")) + _as_list(page.meta.get("initiatives"))
    return [t for t in (_target(page.path, h) for h in hrefs) if t]


# -- one run -----------------------------------------------------------------------


@dataclass
class _Info:
    """What the page states about its source: fetched in this run, or read back from the page (restated)."""

    title: str
    url: str | None
    version: int | None
    last_modified: str | None
    snapshot: str  # brain path of the snapshot .md
    sha: str
    created: bool
    warnings: tuple[str, ...] = ()
    missing: int = 0


@dataclass
class _Design:
    kind: str
    id: str
    existing: DesignPage | None
    path: str = ""
    owners: set[str] = field(default_factory=set)  # refreshed owner paths linking it in this run
    via_hld: set[str] = field(default_factory=set)  # refreshed milestone paths linking it through an HLD
    hlds: list[str] = field(default_factory=list)  # HLD keys linking it in this run
    page: ConfluencePage | None = None
    last_modified: str | None = None
    issue: Issue | None = None
    out: Path | None = None
    failed: bool = False
    milestones: list[str] = field(default_factory=list)  # final milestone paths
    initiatives: list[str] = field(default_factory=list)  # final initiative paths
    attached: list[str] = field(default_factory=list)  # final paths of the owners it was attached to by hand

    @property
    def title(self) -> str:
        if self.page is not None:
            return self.page.title or self.id
        if self.issue is not None and self.kind == "jira":
            return self.issue.summary or self.id
        return self.existing.title if self.existing else self.id


class DesignRun:
    def __init__(self, run: _Run, confluence: ConfluenceFetcher | None, only: DesignPage | None) -> None:
        self.run, self.brain, self.confluence, self.only = run, run.brain, confluence, only
        self.designs: dict[tuple[str, str], _Design] = {}
        self.by_hld: dict[str, list[_Design]] = {}
        self.refreshed: dict[str, _Page] = {}
        self.children: set[str] = set()
        self.unreadable: set[str] = set()
        self.scope: list[_Design] = []
        self._pages: dict[str, DesignPage] | None = None  # every design page on disk, for Related designs
        self.changes: list[str] = []  # log sub-bullets, one per changed design
        self.key: str | None = None  # the tracked ref's Jira key
        self.attach: _Design | None = None  # `--design`: the page to attach to the ref
        self.detach: DesignPage | None = None  # `--no-design`: the design to detach from the ref
        self.attach_to: str | None = None  # the ref's page path, once refreshed, when attaching
        self.detach_from: str | None = None  # the ref's page path, once refreshed, when detaching

    # -- --design and --no-design --------------------------------------------------

    def check(self, key: str | None) -> None:
        """Refuse a `--design` or `--no-design` that cannot apply, before anything is fetched."""
        options = self.run.options
        if options.design is None and options.no_design is None:
            return
        flag = "--design" if options.design is not None else "--no-design"
        if options.design is not None and options.no_design is not None:
            raise TrackError("--design and --no-design cannot be given together")
        if key is None:
            raise TrackError(f"{flag} needs a value milestone or initiative ref")
        self.key = key
        if options.design is not None:
            page_id = page_id_of(options.design.strip())
            if page_id is None:
                raise TrackError(f"--design {options.design}: not a Confluence page URL with a page id")
            existing = next((p for p in design_pages(self.brain) if p.kind == "confluence" and p.id == page_id), None)
            self.attach = self._design("confluence", page_id, existing)
            return
        assert options.no_design is not None
        page = resolve_design(self.brain, options.no_design)
        if page is None:
            raise TrackError(f"no design page matches {options.no_design}")
        tracked = self.run.by_key.get(key)
        owner = tracked.path if tracked else None
        if owner is None or owner not in set(owner_paths(page)) | self._attached(page):
            raise TrackError(f"{page.path} is not a design of {owner or key}")
        if owner not in self._attached(page):
            raise TrackError(f"{page.path} is linked from {owner} through an HLD; detach it in Jira")
        self.detach = page

    def fetch_attached(self) -> None:
        """Read the page `--design` attaches; refused when it cannot be read."""
        if self.attach is None:
            return
        error = self._fetch(self.attach, fail=False)
        if error is not None:
            if self.attach.out is not None:
                shutil.rmtree(self.attach.out, ignore_errors=True)
            raise TrackError(f"--design {self.run.options.design}: cannot read the page: {error}")

    def refuse_hld_detach(self) -> None:
        """Refuse `--no-design` when an open HLD of the ref links the design (after gather, before any write)."""
        if self.detach is None or self.key is None:
            return
        owner = self.run.by_key[self.key].path
        if not owner.startswith("milestones/"):  # no HLD sits under an initiative
            return
        wanted = (self.detach.kind, self.detach.id)
        for ref, issue in self.run.fetch.subtree(self.key)[0]:
            if issue.issuetype != HLD or is_closed(ref.status, self.run.settings):
                continue
            try:
                sources, _ = sources_of(issue)
            except AdfError:  # reported by discover; that HLD keeps its links
                continue
            if any((s.kind, s.id) == wanted for s in sources):
                raise TrackError(f"{self.detach.path} is linked from {owner} through an HLD; detach it in Jira")

    @staticmethod
    def owner_keys(run: _Run, page: DesignPage) -> list[str]:
        """The Jira keys of the tracked pages a design ref refreshes."""
        by_path = {p.path: p.key for p in run.tracked}
        return [by_path[p] for p in owner_paths(page) if p in by_path]

    def _design(self, kind: str, source_id: str, existing: DesignPage | None = None) -> _Design:
        key = (kind, source_id)
        if key not in self.designs:
            self.designs[key] = _Design(kind, source_id, existing, existing.path if existing else "")
        return self.designs[key]

    # -- discover ----------------------------------------------------------------

    def discover(self, ready: list[_Page]) -> None:
        """Find the designs of the refreshed milestones, decide each one's owners and fetch those in scope."""
        run = self.run
        existing: dict[tuple[str, str], DesignPage] = {}
        for page in design_pages(self.brain):
            existing.setdefault((page.kind, page.id), page)
        self.refreshed = {p.path: p for p in ready}
        self._flag_owner()
        for page in self.refreshed.values():
            if page.kind != "milestone":
                continue
            for ref, issue in run.fetch.subtree(page.key)[0]:
                self.children.add(ref.key)
                if issue.issuetype != HLD or is_closed(ref.status, run.settings):
                    continue
                self._link_hld(page.path, issue, existing)
        for page in existing.values():
            self._join(page)
        if self.attach is not None and self.attach_to is not None:
            self.attach.owners.add(self.attach_to)
        self._check_detach()
        for design in self.designs.values():
            self._owners(design)
        wanted = [
            d
            for d in self.designs.values()
            if (self.only is None or d.path == self.only.path)
            and (d.existing is not None or d.milestones or d.initiatives)
        ]
        self.scope = sorted(wanted, key=lambda d: (d.kind, d.id))
        for design in self.designs.values():
            if design not in self.scope and design.out is not None:  # fetched for `--design`, then not written
                shutil.rmtree(design.out, ignore_errors=True)
        for design in self.scope:
            if design.page is None and (design.milestones or design.initiatives):
                self._fetch(design)
        self._name_new()

    def _flag_owner(self) -> None:
        """The page `--design` or `--no-design` applies to: the ref's, once refreshed (when it failed, neither does)."""
        owner = self.run.paths.get(self.key or "")
        if owner in self.refreshed:
            self.attach_to = owner if self.attach is not None else None
            self.detach_from = owner if self.detach is not None else None

    def _join(self, page: DesignPage) -> None:
        """An existing design joins the run when a refreshed page owns it, or when it is the ref."""
        refreshed = set(self.refreshed)
        attached = self._attached(page)
        owners = set(owner_paths(page)) | attached
        if not (owners & refreshed or (self.only and self.only.path == page.path)):
            return
        design = self._design(page.kind, page.id, page)
        unreadable = [str(h) for h in _as_list(page.meta.get("hld")) if str(h) in self.unreadable]
        if unreadable:  # an HLD that could not be read keeps its owners (less a detached one) and its link
            design.owners |= (owners - ({self.detach_from} if self._detaching(page) else set())) & refreshed
            for key in unreadable:
                self.by_hld.setdefault(key, []).append(design)
        design.owners |= attached & refreshed

    def _detaching(self, page: DesignPage) -> bool:
        return self.detach is not None and self.detach.path == page.path and self.detach_from is not None

    def _check_detach(self) -> None:
        """`refuse_hld_detach` already refused a detach from an owner linking the design through an HLD."""
        if self.detach is None or self.detach_from is None:
            return
        design = self.designs.get((self.detach.kind, self.detach.id))
        assert design is None or self.detach_from not in design.via_hld, "HLD-linked detach not refused before writing"

    def _link_hld(self, owner: str, issue: Issue, existing: dict[tuple[str, str], DesignPage]) -> None:
        try:
            sources, skipped = sources_of(issue)
        except AdfError:
            self.unreadable.add(issue.key)
            self.run.fail([f"{issue.key}: description could not be converted"])
            return
        for item in skipped:
            line = f"{item.hld}: design on {item.what}, not supported yet"
            if line not in self.run.result.skipped:
                self.run.result.skipped.append(line)
        for source in sources:
            design = self._design(source.kind, source.id, existing.get((source.kind, source.id)))
            design.owners.add(owner)
            design.via_hld.add(owner)
            if issue.key not in design.hlds:
                design.hlds.append(issue.key)
            if design not in self.by_hld.setdefault(issue.key, []):
                self.by_hld[issue.key].append(design)

    def _attached(self, page: DesignPage) -> set[str]:
        """The owners `page` was attached to by hand, less the one `--no-design` detaches it from."""
        found = {t for t in (_target(page.path, h) for h in _as_list(page.meta.get("attached"))) if t}
        if self._detaching(page):
            found.discard(self.detach_from)
        return found

    def _owners(self, design: _Design) -> None:
        """Owners: those not refreshed in this run are kept; refreshed ones only when they link it now."""
        old = owner_paths(design.existing) if design.existing else []
        owners = {p for p in old if p not in self.refreshed} | design.owners
        design.milestones = sorted(p for p in owners if p.startswith("milestones/"))
        design.initiatives = sorted(p for p in owners if p.startswith("initiatives/"))
        attached = self._attached(design.existing) if design.existing else set()
        if design is self.attach and self.attach_to is not None:
            attached.add(self.attach_to)
        design.attached = sorted(attached)

    def _fetch(self, design: _Design, *, fail: bool = True) -> str | None:
        """Fetch the design's source; on failure report it (`fail`) and return the message."""
        run = self.run
        out = self.brain / WORKDIR / DESIGNS / f"{design.kind}-{design.id}"
        shutil.rmtree(out, ignore_errors=True)
        out.mkdir(parents=True)
        design.out = out
        if design.kind == "confluence":
            error = self._get_confluence(design, out)
            if error is not None and fail:
                self._failed(design, error)
            return error
        issue = run.fetch.view(design.id)
        if issue is None:
            errors = run.fetch.errors(design.id) or [f"{design.id}: not readable"]
            self._failed(design, *errors)
            return errors[0]
        design.issue = issue
        if media_names(issue.description):
            try:
                run.fetch.fetcher.download_attachments(design.id, out)
            except Exception:  # missing images are reported, never a failure
                pass
        return None

    def _get_confluence(self, design: _Design, out: Path) -> str | None:
        if self.confluence is None:
            return f"{design.id}: no Confluence access"
        try:
            design.page = get_page(self.confluence, design.id, out)
        except ConfluenceError as exc:
            return f"{design.id}: {exc}"
        except Exception as exc:  # a malformed reply fails only this design
            return f"{design.id}: unreadable Confluence reply ({type(exc).__name__}: {exc})"
        try:
            design.last_modified = self.confluence.last_modified(design.id)
        except Exception:  # the date is optional: the Source block leaves the clause out
            design.last_modified = None
        return None

    def _failed(self, design: _Design, *messages: str) -> None:
        design.failed = True
        self.run.fail(list(messages))

    def _name_new(self) -> None:
        taken = {p.relative_to(self.brain).as_posix() for p in (self.brain / DESIGNS).glob("*.md")}
        for design in self.scope:
            if design.existing is not None or design.failed:
                continue
            stem = kebab(design.title) or f"{design.kind}-{design.id}".lower()
            path, n = f"{DESIGNS}/{stem}.md", 1
            while path in taken:
                n += 1
                path = f"{DESIGNS}/{stem}-{n}.md"
            taken.add(path)
            design.path = path

    # -- milestone blocks ----------------------------------------------------------

    def links(self, page: _Page) -> tuple[dict[str, list[tuple[str, str]]], list[tuple[str, str]]]:
        """The design links of a milestone's `## Design work`: per HLD key, and attached designs with no HLD."""
        designs: dict[str, list[tuple[str, str]]] = {}
        linked: set[str] = set()
        for ref, _issue in self.run.fetch.subtree(page.key)[0]:
            for design in self.by_hld.get(ref.key, []):
                if design.path:  # an existing page, or a new one fetched in this run
                    designs.setdefault(ref.key, []).append((design.title, _href(page.path, design.path)))
                    linked.add(design.path)
        attached = [
            (d.title, _href(page.path, d.path))
            for d in self.designs.values()
            if d.path and d.path not in linked and page.path in d.attached and page.path in d.milestones
        ]
        return designs, sorted(attached)

    def initiative_designs(self, page: _Page) -> list[tuple[str, str, list[tuple[str, str]]]]:
        """An initiative's `## Designs`: each design that lists it, with the designs whose `part_of` is that one."""
        parts: dict[str, list[tuple[str, str]]] = {}
        for other in design_pages(self.brain):
            whole = _target(other.path, other.meta.get("part_of"))
            if whole:
                parts.setdefault(whole, []).append((self._title_of(other), _href(page.path, other.path)))
        mine = sorted(
            (d for d in self.designs.values() if d.path and page.path in d.initiatives),
            key=lambda d: (d.title.casefold(), d.path),
        )
        return [
            (d.title, _href(page.path, d.path), sorted(parts.get(d.path, []), key=lambda p: (p[0].casefold(), p[1])))
            for d in mine
        ]

    def _title_of(self, page: DesignPage) -> str:
        found = self.designs.get((page.kind, page.id))
        return found.title if found is not None else page.title

    # -- write -------------------------------------------------------------------

    def write_all(self) -> dict[str, int]:
        """Write every design in scope (snapshot, then page); count created and changed designs."""
        counts = {"changed": 0, "created": 0}
        for design in sorted(self.scope, key=lambda d: d.path):
            try:
                if not design.failed and design.path:
                    self._write(design, counts)
            except (BlockError, ValueError, OSError) as exc:
                self.run.fail([f"{design.path}: {exc}"])
            finally:
                if design.out is not None:
                    shutil.rmtree(design.out, ignore_errors=True)
        return counts

    def _write(self, design: _Design, counts: dict[str, int]) -> None:
        run, result = self.run, self.run.result
        old = _read(self.brain / design.path) if design.existing else None
        restate = design.page is None and design.issue is None
        if restate:
            info, asof = self._stored(design), design.existing.meta.get("synced") if design.existing else None
            asof = asof if isinstance(asof, date) else run.today
        else:
            trial = _Info(design.title, None, None, None, f"{design.path}.trial", "", True)
            self._compose(design, old, trial, run.today)  # nothing is written for a page that cannot be composed
            info, asof = self._snapshot(design), run.today
        new = self._compose(design, old, info, asof)
        verb, changed = "unchanged", False
        if new != old:
            (self.brain / design.path).parent.mkdir(parents=True, exist_ok=True)
            (self.brain / design.path).write_bytes(new.encode("utf-8"))
            verb, changed = ("created", True) if old is None else ("updated", True)
            previous = design.existing.meta.get("synced") if design.existing else None
            if old is not None and not info.created and isinstance(previous, date) and not restate:
                changed = self._compose(design, old, info, previous) != old
        if verb == "updated" and not changed:
            verb = "refreshed"
        result.lines.append(f"{verb} {design.path}")
        if verb == "created":
            counts["created"] += 1
        elif info.created:
            counts["changed"] += 1
            self.changes.append(self._change_line(design, info))
        self._needs(design, new, info)

    def _change_line(self, design: _Design, info: _Info) -> str:
        stem = PurePosixPath(design.path).stem
        before = design.existing.meta.get("confluence_version") if design.existing else None
        if design.kind == "confluence" and before is not None:
            return f"{stem} v{before} -> v{info.version}"
        return f"{stem} changed"

    def _snapshot(self, design: _Design) -> _Info:
        today, out = self.run.today, design.out or self.brain / WORKDIR / DESIGNS
        if design.page is not None:
            page = design.page
            snap = write_confluence_snapshot(self.brain, page, out, design.last_modified, today)
            return self._info(snap, page.title or design.id, page.url, page.version, design.last_modified, page)
        assert design.issue is not None
        snap = write_jira_design_snapshot(self.brain, design.issue, out, today)
        info = self._info(snap, design.title, None, None, None, None)
        previous = design.existing.meta.get("content_sha256") if design.existing else None
        if info.created and previous == info.sha:
            # the snapshot also renders the HLD's status, assignee and summary: only a description change counts
            info = replace(info, created=False)
        return info

    @staticmethod
    def _info(  # noqa: PLR0913, PLR0917
        snap: DesignSnapshot,
        title: str,
        url: str | None,
        version: int | None,
        last_modified: str | None,
        page: ConfluencePage | None,
    ) -> _Info:
        warnings = page.warnings if page is not None else ()
        sha, missing = snap.content_sha256, snap.missing_images
        return _Info(title, url, version, last_modified, snap.md_path, sha, snap.created, warnings, missing)

    def _stored(self, design: _Design) -> _Info:
        """A design not fetched in this run: its Source block restated from the page and its snapshot."""
        assert design.existing is not None
        data, path = design.existing.meta, design.existing.path
        snapshot = _target(path, data.get("snapshot")) or ""
        last_modified = None
        try:
            stored = json.loads(_read(self.brain / PurePosixPath(snapshot).with_suffix(".json")))
            last_modified = stored.get("last_modified") if isinstance(stored, dict) else None
        except OSError, UnicodeDecodeError, ValueError:
            pass
        version = data.get("confluence_version")
        url = data.get("confluence_url")
        return _Info(
            design.existing.title,
            url if isinstance(url, str) else None,
            version if isinstance(version, int) else None,
            last_modified if isinstance(last_modified, str) else None,
            snapshot,
            str(data.get("content_sha256") or ""),
            False,
        )

    # -- page text ---------------------------------------------------------------

    def _hld_keys(self, design: _Design) -> list[str]:
        """The HLDs linking the design: this run's, plus old ones held by a milestone not refreshed in this run."""
        old = [str(h) for h in _as_list(design.existing.meta.get("hld"))] if design.existing else []
        keys = [h for h in old if h in self.unreadable or (h not in self.children and self._held_elsewhere(h, design))]
        keys += design.hlds
        if design.kind == "jira":
            keys.insert(0, design.id)
        return list(dict.fromkeys(keys))

    def _held_elsewhere(self, hld: str, design: _Design) -> bool:
        """The HLD's parent is an owner milestone this run did not refresh (unknown parent: kept)."""
        issue = self.run.fetch.view(hld)
        if issue is None or not issue.parent_key:
            return True
        parent = self.run.paths.get(issue.parent_key)
        return parent is not None and parent in design.milestones and parent not in self.refreshed

    def _hld_rows(self, keys: list[str]) -> list[tuple[str, str | None, str]]:
        rows = []
        for key in keys:
            issue = self.run.fetch.view(key)
            rows.append((key, jira_url(key, self.run.settings.tracking_jira_base_url), issue.status if issue else "?"))
        return rows

    def _owner_title(self, path: str) -> str:
        page = self.refreshed.get(path)
        if page is not None and page.issue is not None:
            return page.issue.summary
        found = next((p for p in self.run.tracked if p.path == path), None)
        return found.title if found else PurePosixPath(path).stem

    def _unlinked_day(self, old: str | None) -> str:
        match = _UNLINKED.search(old or "")
        return match.group(1) if match else self.run.today.isoformat()

    def _compose(self, design: _Design, old: str | None, info: _Info, asof: date) -> str:
        run = self.run
        version = info.version if design.kind == "confluence" else None
        text = old if old is not None else "\n" + design_skeleton(run.today, version)
        parsed = parse(text)
        if parsed.has_block and parsed.data is None:
            raise ValueError(f"cannot set frontmatter fields: {parsed.error}")
        data = parsed.data or {}
        owners = design.milestones + design.initiatives
        hlds = self._hld_keys(design)
        source = render_source(
            kind=design.kind,
            url=info.url,
            version=version,
            last_modified=info.last_modified,
            asof=asof,
            snapshot_href=_href(design.path, info.snapshot),
            owners=[(self._owner_title(p), _href(design.path, p)) for p in owners],
            hlds=self._hld_rows(hlds),
            unlinked=False,
        )
        if not owners:
            source = UNLINKED.format(day=self._unlinked_day(old)) + "\n\n" + source
        body = set_block(parsed.body, "Source", "source", source)
        body = set_block(body, "Related designs", "related", self._related(design, data))
        rebuilt = text[: len(text) - len(parsed.body)] + body
        fields = self._fields(design, data, info, asof, hlds, old is None)
        new = set_fields(rebuilt, {k: v for k, v in fields.items() if k != "timestamp"})
        return new if new == old else set_fields(rebuilt, fields)

    def _related(self, design: _Design, data: dict) -> str:
        if self._pages is None:
            self._pages = {p.path: p for p in design_pages(self.brain)}
        return _related_text(self._pages, design.path, data, self._title_of)

    def _fields(  # noqa: PLR0913, PLR0917
        self, design: _Design, data: dict, info: _Info, asof: date, hlds: list[str], new: bool
    ) -> dict[str, object]:
        run = self.run
        snap_href = _href(design.path, info.snapshot)
        origin = "Confluence" if design.kind == "confluence" else f"Jira {design.id}"
        fields: dict[str, object] = {"type": "design", "title": info.title}
        if is_empty_value(data.get("description")):
            fields["description"] = f"Architecture design tracked from {origin}: {info.title}."
        if "tags" not in data:
            fields["tags"] = []
        fields["timestamp"] = run.stamp
        fields["milestones"] = [_href(design.path, p) for p in design.milestones]
        fields["initiatives"] = [_href(design.path, p) for p in design.initiatives]
        fields["attached"] = [_href(design.path, p) for p in design.attached] or None
        alias = self.run.options.alias if self.only is not None and self.only.path == design.path else None
        aliases = _as_list(data.get("aliases"))
        if alias and alias.casefold() not in {str(a).casefold() for a in aliases}:
            fields["aliases"] = [*aliases, alias]
        fields["design_source"] = design.kind
        if design.kind == "confluence":
            fields |= {"confluence": design.id, "confluence_url": info.url, "confluence_version": info.version}
        fields["hld"] = hlds or None
        url = jira_url(hlds[0], run.settings.tracking_jira_base_url) if hlds else None
        if url:
            fields["jira_url"] = url
        fields |= {"synced": _day(asof), "snapshot": snap_href, "content_sha256": info.sha}
        if new:
            fields |= {"changes_sha256": info.sha, "changes_snapshot": snap_href}
            if design.kind == "confluence":
                fields["changes_version"] = info.version
        sources = _as_list(data.get("sources"))
        if info.created and not any(isinstance(s, dict) and s.get("resource") == snap_href for s in sources):
            label = "Confluence" if design.kind == "confluence" else "Jira"
            sources.append({"resource": snap_href, "title": f"{label} {design.id} {run.today.isoformat()}"})
        fields["sources"] = sources
        return {k: v for k, v in fields.items() if (v is not None and data.get(k) != v) or (v is None and k in data)}

    def _needs(self, design: _Design, text: str, info: _Info) -> None:
        result = self.run.result
        data = parse(text).data or {}
        sha = data.get("content_sha256")
        if data.get("summary_sha256") != sha:
            result.needs_summary.append(design.path)
        if data.get("changes_sha256") != sha:
            before = _target(design.path, data.get("changes_snapshot")) or "none"
            after = _target(design.path, data.get("snapshot")) or "none"
            line = f"{design.path} {before} {after}"
            old_v, new_v = data.get("changes_version"), data.get("confluence_version")
            if design.kind == "confluence" and old_v is not None and new_v is not None:
                line += f" v{old_v} -> v{new_v}"
            result.needs_change.append(line)
        if info.missing:
            warning = f" ({'; '.join(info.warnings)})" if info.warnings else ""
            result.images_missing.append(f"{design.path}: {info.missing}{warning}")
