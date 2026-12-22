"""The `asset` run: link asset pages to OKF bundles, snapshot the bundles, refresh, create and adopt pages."""

import posixpath
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path, PurePosixPath
from typing import Literal

from okfmig.assetpage import (
    ASSETS,
    AssetPage,
    add_change_entry,
    asset_pages,
    asset_skeleton,
    render_bundle,
    render_used_by,
    resolve_asset,
    set_asset_block,
)
from okfmig.brain import BrainSettings
from okfmig.bundle import (
    CACHE_ROOT,
    BundleError,
    BundleInfo,
    bundle_hash,
    latest_bundle_snapshot,
    next_bundle_snapshot,
    normalize_repo,
    owner_repo,
    read_bundle,
    safe_name,
    write_bundle_snapshot,
    write_catalog_snapshot,
)
from okfmig.designtrack import _targets
from okfmig.frontmatter import parse, set_fields
from okfmig.ingest import similar_pages
from okfmig.planner import kebab
from okfmig.tracking import TrackError, _as_list, _day, _href, _index, _log, _read, _target
from okfmig.trackpage import BlockError

_CATALOG_TITLES = ("README", "Backstage catalog-info")
_MAX_ADOPT = 3  # AskUserQuestion takes 4 options: the hits and "Create a new page"
_BASELINE = ("content_sha256", "changes_sha256", "changes_snapshot")
# What one asset page can raise (bad markers, bad YAML, I/O, odd frontmatter): that asset fails, the others go on.
_PAGE_ERRORS = (BlockError, ValueError, OSError, TypeError, BundleError)


@dataclass
class AssetOptions:
    bundle: str | None = None
    adopt: str | None = None
    create: bool = False


@dataclass
class AssetResult:
    lines: list[str] = field(default_factory=list)
    needs_catalog: list[str] = field(default_factory=list)  # the text after `needs catalog: `
    needs_summary: list[str] = field(default_factory=list)
    needs_change: list[str] = field(default_factory=list)  # the text after `needs change entry: `
    failed: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    adopt_needed: list[tuple[str, str, float]] = field(default_factory=list)


def _snap_dir(page_path: str, href: object) -> str:
    """The brain-relative snapshot folder an href names (`.../<dir>/overview.md` or `.../<dir>/`); `none` if unset."""
    target = _target(page_path, href)
    if target is None:
        return "none"
    return posixpath.dirname(target) if target.endswith(".md") else target


def _seven(commit: object) -> str:
    return str(commit)[:7] if isinstance(commit, str) and commit else "none"


def _adopt_page(brain: Path, rel: str) -> AssetPage:
    wanted = PurePosixPath(rel.strip()).as_posix()
    for page in asset_pages(brain):
        if page.path == wanted:
            return page
    raise TrackError(f"{rel} is not an asset page")


def _refuse_linked_elsewhere(brain: Path, name: str, path: str | None) -> None:
    for page in asset_pages(brain):
        if page.bundle == name and page.path != path:
            raise TrackError(f"bundle {name} is already linked from {page.path}")


def _candidates(brain: Path, ref: str, info: BundleInfo) -> list[tuple[str, str, float]]:
    """The best few asset pages that may already describe `ref`: `similar` hits under `assets/`, and pages with the
    bundle's repo or already linked to the bundle."""
    best: dict[str, tuple[str, str, float]] = {}
    for query in dict.fromkeys((ref, info.name)):
        for path, title, score in similar_pages(brain, query):
            if path.startswith(f"{ASSETS}/") and (path not in best or score > best[path][2]):
                best[path] = (path, title, score)
    repo = normalize_repo(info.code_url)
    for page in asset_pages(brain):
        same_repo = bool(repo) and page.repo is not None and normalize_repo(page.repo) == repo
        if same_repo or page.bundle == info.name:
            best[page.path] = (page.path, page.title, 1.0)
    return sorted(best.values(), key=lambda h: (-h[2], h[0]))[:_MAX_ADOPT]


class _AssetRun:
    def __init__(
        self, brain: Path, settings: BrainSettings, today: date, options: AssetOptions, cache_root: Path
    ) -> None:
        self.brain, self.settings, self.today = brain, settings, today
        self.options, self.cache_root = options, cache_root
        self.result = AssetResult()
        self.counts = {"imported": 0, "updated": 0, "unchanged": 0, "created": 0}
        self.code_lines: list[str] = []

    def checkout(self) -> Path:
        if not self.settings.assets_okf_bundles.strip():
            raise TrackError("assets.okf_bundles is not set in .okf/brain.yaml")
        return Path(self.settings.assets_okf_bundles).expanduser()

    def _bundle(self, label: str, name: str) -> BundleInfo | None:
        try:
            return read_bundle(self.checkout(), name)
        except BundleError as exc:
            self.result.failed.append(f"{label}: {exc}")
            return None

    def refresh(self, path: str, name: str) -> None:
        info = self._bundle(path, name)
        if info is None:
            return
        try:
            self._sync(path, _read(self.brain / path), info)
        except _PAGE_ERRORS as exc:
            self.result.failed.append(f"{path}: {exc}")

    def create(self, ref: str, name: str) -> None:
        self.checkout()
        stem = kebab(ref)
        if not stem:
            raise TrackError(f"{ref} gives no file name; use letters or digits")
        path = f"{ASSETS}/{stem}.md"
        if (self.brain / path).exists():
            if any(p.path == path for p in asset_pages(self.brain)):
                raise TrackError(f"{path} exists; pass --adopt {path} or use its title")
            raise TrackError(f"{path} exists but is not a readable asset page")
        info = self._bundle(ref, name)
        if info is None:
            return
        if not self.options.create:
            hits = _candidates(self.brain, ref, info)
            if hits:
                self.result.adopt_needed = hits
                return
        readme, catalog, warnings = None, None, [f"bundle {name} documents no GitHub repo ({info.code_url})"]
        pair = owner_repo(info.code_url)
        if pair is not None:
            owner, repo = pair
            readme, catalog, warnings = write_catalog_snapshot(
                self.brain, self.cache_root / owner / repo, owner, repo, self.today
            )
        self.result.warnings += [f"{path}: {w}" for w in warnings]
        sources = [
            {"resource": _href(path, snap), "title": title}
            for snap, title in zip((readme, catalog), _CATALOG_TITLES, strict=True)
            if snap is not None
        ]
        text = set_fields(asset_skeleton(ref), {"repo": info.code_url, "sources": sources or None})
        first = len(self.result.lines)
        try:
            self._sync(path, text, info)
        except _PAGE_ERRORS as exc:
            self.result.failed.append(f"{path}: {exc}")
            return
        self.result.lines.insert(first, f"created {path}")
        self.result.needs_catalog.append(f"{path} {readme or 'none'} {catalog or 'none'}")
        self.counts["created"] += 1

    def _planned_snapshot(self, info: BundleInfo, sha: str) -> tuple[str, bool]:
        """The snapshot folder for content `sha`: the latest one when identical, else a new one (True: to write)."""
        latest = latest_bundle_snapshot(self.brain, info.name)
        if latest is not None and bundle_hash(self.brain / latest) == sha:
            return latest, False
        return next_bundle_snapshot(self.brain, info.name, self.today), True

    def _sync(self, path: str, text: str, info: BundleInfo) -> None:
        """Import or refresh `info` into the page at `path` (current text `text`), writing the page once.

        The new page text is built before a new snapshot is written, so a page that cannot take it leaves none."""
        data = parse(text).data or {}
        linked, sha = data.get("okf_bundle"), bundle_hash(info.folder)
        if linked != info.name or not all(data.get(k) for k in _BASELINE):
            status = "imported"
        elif data.get("content_sha256") == sha and data.get("bundle_snapshot"):
            status = "unchanged"
        else:
            status = "updated"
        snap, write = _snap_dir(path, data.get("bundle_snapshot")), False
        if status != "unchanged":
            snap, write = self._planned_snapshot(info, sha)
        new = self._page_text(path, text, info, sha, snap, status)
        if write:
            written = write_bundle_snapshot(self.brain, info, self.today)
            if written != snap:
                snap, new = written, self._page_text(path, text, info, sha, written, status)
        target = self.brain / path
        if not target.exists() or _read(target) != new:
            target.write_bytes(new.encode("utf-8"))
        self.result.lines.append(f"{status} {path}")
        self.counts[status] += 1
        if status == "updated":
            self.code_lines.append(
                f"{PurePosixPath(path).stem}: code {_seven(data.get('code_commit'))} -> {_seven(info.head)}"
            )
        repo = data.get("repo")
        if isinstance(repo, str) and repo.strip() and normalize_repo(repo) != normalize_repo(info.code_url):
            self.result.warnings.append(f"{path}: bundle documents {info.code_url}, page repo is {repo}")
        self._needs(path, new)

    def _page_text(  # noqa: PLR0913, PLR0917
        self, path: str, text: str, info: BundleInfo, sha: str, snap: str, status: str
    ) -> str:
        """The page at `path` with `info` (content `sha`, snapshot `snap`) in its frontmatter and Bundle block."""
        data = parse(text).data or {}
        linked = data.get("okf_bundle")
        snap_href = _href(path, f"{snap}/overview.md")
        fields: dict[str, object] = {
            "okf_bundle": info.name,
            "bundle_snapshot": snap_href,
            "code_url": info.code_url,
            "code_commit": info.head,
            "bundle_verified": info.finished,
            "bundle_synced": _day(self.today),
            "content_sha256": sha,
        }
        if status == "imported":
            fields |= {"changes_sha256": sha, "changes_snapshot": _href(path, snap) + "/", "changes_commit": info.head}
            how = f"now imported from bundle {info.name}" if linked and linked != info.name else "first imported"
            text = add_change_entry(text, f"- {self.today.isoformat()}: {how}, code {info.head[:7]}.")
        sources = _as_list(data.get("sources"))
        if not any(isinstance(s, dict) and s.get("resource") == snap_href for s in sources):
            title = f"{info.name} OKF bundle {PurePosixPath(snap).name}"
            fields["sources"] = [*sources, {"resource": snap_href, "title": title}]
        text = set_fields(text, fields)
        block = render_bundle(
            name=info.name,
            snapshot_dir=snap,
            page_path=path,
            code_url=info.code_url,
            head=info.head,
            verified=info.finished,
            synced=self.today,
            gaps=info.gaps,
            drift=info.drift,
        )
        return set_asset_block(text, "Bundle", "bundle", block)

    def _needs(self, path: str, text: str) -> None:
        data = parse(text).data or {}
        sha = data.get("content_sha256")
        if data.get("summary_sha256") != sha:
            self.result.needs_summary.append(path)
        if data.get("changes_sha256") != sha:
            before, after = _snap_dir(path, data.get("changes_snapshot")), _snap_dir(path, data.get("bundle_snapshot"))
            commits = f"{_seven(data.get('changes_commit'))} -> {_seven(data.get('code_commit'))}"
            self.result.needs_change.append(f"{path} {before} {after} {commits}")

    def finish(self) -> None:
        if self.counts["created"]:
            _index(self.brain, ASSETS)
        c, failed = self.counts, len(self.result.failed)
        if not (any(c.values()) or failed):
            return
        line = f"* **Asset**: {c['imported'] + c['updated']} changed, {c['unchanged']} unchanged"
        line += f", {c['created']} created" if c["created"] else ""
        line += f", {failed} failed" if failed else ""
        _log(self.brain, self.today, [line, *(f"* **Asset**: {s}" for s in self.code_lines)])


def run_assets(  # noqa: PLR0913, PLR0917
    brain: Path,
    ref: str | None,
    settings: BrainSettings,
    today: date,
    options: AssetOptions,
    cache_root: Path = CACHE_ROOT,
) -> AssetResult:
    """Link (`--bundle`), create, adopt or refresh asset pages; one page with `ref`, every linked page without."""
    if options.bundle and ref is None:
        raise TrackError("--bundle needs an asset ref")
    if options.bundle and not safe_name(options.bundle):
        raise TrackError(f"bundle name {options.bundle} is not a plain folder name")
    adopted = _adopt_page(brain, options.adopt) if options.adopt else None
    run = _AssetRun(brain, settings, today, options, Path(cache_root))
    if ref is None:
        linked = [(p.path, b) for p in asset_pages(brain) if isinstance(b := p.meta.get("okf_bundle"), str) and b]
        if linked:
            run.checkout()
        for path, name in linked:
            run.refresh(path, name)
    else:
        page = resolve_asset(brain, ref)
        if page is None and not options.bundle:
            raise TrackError(f"no asset page matches {ref}")
        page = page or adopted
        if options.bundle and (page is not None or options.create):
            _refuse_linked_elsewhere(brain, options.bundle, page.path if page else None)
        if page is None:
            assert options.bundle is not None
            run.create(ref, options.bundle)
        else:
            name = options.bundle or page.meta.get("okf_bundle")
            if not isinstance(name, str) or not name:
                raise TrackError(f"{page.path} is not linked to a bundle; pass --bundle")
            run.checkout()
            run.refresh(page.path, name)
    run.finish()
    return run.result


def _asset_ref(brain: Path, ref: str) -> AssetPage:
    page = resolve_asset(brain, ref)
    if page is None:
        raise TrackError(f"{ref} is not an asset page")
    return page


def mark_asset_framed(brain: Path, ref: str) -> str:
    """Move the summary and change baselines to the page's current bundle; return the page path."""
    page = _asset_ref(brain, ref)
    sha = page.meta.get("content_sha256")
    if not isinstance(sha, str) or not sha:
        raise TrackError(f"{page.path} has no content_sha256; run asset first")
    snap = _snap_dir(page.path, page.meta.get("bundle_snapshot"))
    fields: dict[str, object] = {
        "summary_sha256": sha,
        "changes_sha256": sha,
        "changes_snapshot": _href(page.path, snap) + "/" if snap != "none" else None,
        "changes_commit": page.meta.get("code_commit"),
    }
    path = brain / page.path
    text = set_fields(_read(path), fields)
    path.write_bytes(text.encode("utf-8"))
    return page.path


def _dependency_fields(page: AssetPage, peer: AssetPage, how: str, inferred: bool) -> dict[str, object]:
    """The frontmatter `page` changes to depend on (or stop depending on) `peer`."""

    def listed(key: str) -> list[str]:
        return [h for h in _as_list(page.meta.get(key)) if _target(page.path, h) != peer.path]

    href = _href(page.path, peer.path)
    depends, flagged, pins = listed("depends_on"), listed("depends_on_inferred"), listed("relations_pinned")
    if how == "depends_on":
        depends.append(href)
        flagged += [href] if inferred else []
    if not inferred:
        pins.append(href)
    return {
        "depends_on": depends or None,
        "depends_on_inferred": flagged or None,
        "relations_pinned": pins or None,
    }


def relate_assets(
    brain: Path, ref: str, other: str, how: Literal["depends_on", "undepend"], inferred: bool
) -> list[str]:
    """Make asset `ref` depend on `other` (or stop); refresh `## Used by` on the pages whose dependants changed."""
    if how not in ("depends_on", "undepend"):
        raise TrackError(f"unknown relation {how}")
    a, b = _asset_ref(brain, ref), _asset_ref(brain, other)
    if a.path == b.path:
        raise TrackError(f"{a.path} cannot depend on itself")
    pinned = b.path in _targets(a.path, a.meta.get("relations_pinned")) or a.path in _targets(
        b.path, b.meta.get("relations_pinned")
    )
    if inferred and pinned:
        raise TrackError(f"{a.path} and {b.path} were related or unrelated by hand; inference leaves them alone")
    pages = {p.path: p for p in asset_pages(brain)}
    originals, texts = {}, {}
    try:
        originals[a.path] = _read(brain / a.path)
        texts[a.path] = set_fields(originals[a.path], _dependency_fields(a, b, how, inferred))
        pages[a.path] = replace(a, meta=parse(texts[a.path]).data or {})
        originals[b.path] = _read(brain / b.path)
        texts[b.path] = originals[b.path]
        for path in (a.path, b.path):
            entries = [
                (q.title, _href(path, q.path))
                for q in pages.values()
                if path in _targets(q.path, q.meta.get("depends_on"))
            ]
            texts[path] = set_asset_block(texts[path], "Used by", "used-by", render_used_by(entries))
    except (ValueError, BlockError, OSError) as exc:
        raise TrackError(f"cannot relate {a.path} and {b.path}: {exc}") from exc
    changed = [path for path in texts if texts[path] != originals[path]]
    for path in changed:
        (brain / path).write_bytes(texts[path].encode("utf-8"))
    return sorted(changed)
