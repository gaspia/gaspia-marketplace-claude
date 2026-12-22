"""Command-line interface for the second brain ingest skill."""

import argparse
import sys
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path

from okfmig import gitutil
from okfmig.assettrack import AssetOptions, mark_asset_framed, relate_assets, run_assets
from okfmig.brain import init_brain, load_settings, outer_vault
from okfmig.brainvalidate import validate_brain
from okfmig.bundle import CACHE_ROOT
from okfmig.confluence import ConfluenceFetcher, KodaConfluence
from okfmig.designtrack import mark_design_framed, mark_extracted, relate, resolve_design
from okfmig.ingest import BatchError, complete_batch, similar_pages
from okfmig.jira import Fetcher, KodaFetcher
from okfmig.snapshot import load_batches, load_ledger, take_snapshot
from okfmig.tasks import (
    BUCKETS,
    STORE,
    TaskError,
    load_store,
    mark_today_run,
    save_store,
    similar_tasks,
    today_buckets,
    transition,
)
from okfmig.tracking import TrackError, TrackOptions, TrackResult, mark_framed, track

FETCHER_FACTORY: Callable[[], Fetcher] = KodaFetcher
CONFLUENCE_FACTORY: Callable[[], ConfluenceFetcher] = KodaConfluence
ASSET_CACHE_ROOT = CACHE_ROOT

COMMANDS = {
    "init": "Create or update the brain layout, settings, type rules and schema",
    "snapshot": "Copy new and changed sources into raw/ and queue them in batches",
    "next": "Print the next pending batch",
    "similar": "List existing wiki pages close to a title",
    "done": "Mark a batch ingested: normalize pages, update the ledger and log",
    "validate": "Validate the brain: OKF checks plus the brain rules",
    "today": "Show tasks that are overdue, due today, waiting, stale or new",
    "task": "Mark a task done, defer, delegate or drop it",
    "task-similar": "List active tasks close to a text",
    "track": "Create or refresh Jira-tracked initiative, milestone and design pages",
    "track-relate": "Relate designs: part of, related, or remove a relation",
    "track-extracted": "Record that decisions and concepts were extracted from a design's latest snapshot",
    "track-framed": "Mark a tracked page's frame, or a design's summary and change log, as written",
    "asset": "Link asset pages to OKF bundles and import or refresh them",
    "asset-framed": "Mark an asset's How it works and change log as written",
    "asset-relate": "Record or remove a dependency between asset pages",
}


class _Exit(Exception):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="okf_brain", description="Ingest notes into an OKF second brain")
    sub = parser.add_subparsers(dest="command", required=True)
    parsers = {}
    for name, help_text in COMMANDS.items():
        p = sub.add_parser(name, help=help_text, description=help_text)
        p.add_argument("brain", type=Path, help="path to the brain directory")
        parsers[name] = p
    parsers["snapshot"].add_argument("source", type=Path, help="source vault, folder or single .md note")
    parsers["snapshot"].add_argument("--name", help="source name (default: source folder name in kebab-case)")
    parsers["similar"].add_argument("title", help="title of the page you are about to create")
    parsers["done"].add_argument("batch_id", help="batch id, as printed by next")
    parsers["task"].add_argument("action", choices=("done", "defer", "delegate", "drop"), help="what to do")
    parsers["task"].add_argument("id", help="task id, as printed by today")
    parsers["task"].add_argument("--to", help="person to delegate to (delegate only)")
    parsers["task"].add_argument(
        "--until", type=date.fromisoformat, default=None, help="new due date, YYYY-MM-DD (defer only)"
    )
    parsers["task-similar"].add_argument("text", help="text of the task you are about to add")
    parsers["track"].add_argument(
        "ref", nargs="?", help="Jira key, URL, tracked page title or alias, or design page (title, alias, page id)"
    )
    parsers["track"].add_argument("--alias", help="alias to record on the tracked or design page (needs a ref)")
    parsers["track"].add_argument("--all-milestones", action="store_true", help="include milestones of other teams")
    parsers["track"].add_argument(
        "--adopt", action="append", default=[], metavar="KEY=PAGE", help="adopt an existing project page for KEY"
    )
    parsers["track"].add_argument(
        "--no-adopt", action="append", default=[], metavar="KEY", help="create a new page for KEY, adopting nothing"
    )
    parsers["track"].add_argument("--design", metavar="URL", help="attach this Confluence page as a design of the ref")
    parsers["track"].add_argument("--no-design", metavar="DESIGN", help="detach this attached design from the ref")
    parsers["track"].add_argument(
        "--extract", action="store_true", help="print the design's latest snapshot to extract from; fetch nothing"
    )
    parsers["track-extracted"].add_argument("ref", help="design page (title, alias, page id, HLD key)")
    parsers["track-extracted"].add_argument("pages", nargs="+", help="brain-relative pages extracted from the design")
    parsers["track-framed"].add_argument("ref", help="Jira key, URL, tracked page title or alias, or design page")
    parsers["track-relate"].add_argument("ref", help="design page (title, alias, page id, HLD key)")
    how = parsers["track-relate"].add_mutually_exclusive_group(required=True)
    how.add_argument("--part-of", metavar="DESIGN", help="this design details a part of DESIGN")
    how.add_argument("--related", metavar="DESIGN", help="this design is related to DESIGN")
    how.add_argument("--unrelate", metavar="DESIGN", help="remove any relation to DESIGN")
    parsers["track-relate"].add_argument("--inferred", action="store_true", help="mark the relation as inferred")
    parsers["asset"].add_argument(
        "ref", nargs="?", help="asset page (title, alias, repo URL or path); default: all linked"
    )
    parsers["asset"].add_argument("--bundle", metavar="NAME", help="link the asset to this bundle (needs a ref)")
    choice = parsers["asset"].add_mutually_exclusive_group()
    choice.add_argument("--adopt", metavar="PAGE", help="adopt this existing asset page for the ref")
    choice.add_argument("--create", action="store_true", help="create a new page for the ref, adopting nothing")
    parsers["asset-framed"].add_argument("ref", help="asset page (title, alias, repo URL or path)")
    parsers["asset-relate"].add_argument("ref", help="asset page (title, alias, repo URL or path)")
    direction = parsers["asset-relate"].add_mutually_exclusive_group(required=True)
    direction.add_argument("--depends-on", metavar="ASSET", help="this asset depends on ASSET")
    direction.add_argument("--undepend", metavar="ASSET", help="remove the dependency on ASSET")
    parsers["asset-relate"].add_argument("--inferred", action="store_true", help="mark the dependency as inferred")
    for name in ("snapshot", "done", "today", "task", "track", "track-extracted", "asset"):
        parsers[name].add_argument(
            "--today", type=date.fromisoformat, default=None, help="as-of date, YYYY-MM-DD (default: today)"
        )
    return parser


def _today(args: argparse.Namespace) -> date:
    return args.today or date.today()


def _init(args: argparse.Namespace) -> int:
    brain = args.brain
    changed = init_brain(brain)
    for path in changed:
        print(path)
    print(f"{len(changed)} paths created or changed in {brain}")
    outer = outer_vault(brain)
    if outer is not None:
        rel = brain.relative_to(outer).as_posix()
        print(
            f'warning: this brain is inside the Obsidian vault {outer}; add "{rel}/**" to that vault\'s '
            ".okf/types.yaml exclude, or move the brain into its own vault.",
            file=sys.stderr,
        )
    return 0


def _snapshot(args: argparse.Namespace) -> int:
    brain = args.brain
    if gitutil.repo_location(brain) is None:
        raise _Exit(2, f"error: {brain} is not inside a git repository")
    settings = load_settings(brain)
    if load_batches(brain):
        raise _Exit(1, "pending batches exist; run next/done first")
    dirty = gitutil.dirty_under(brain)  # `.obsidian/` and `.okf/` (ledger, settings) never block
    if dirty:
        lines = "\n".join(f"  {p}" for p in dirty)
        raise _Exit(2, f"error: uncommitted changes in the brain (commit or stash them first):\n{lines}")
    result = take_snapshot(brain, args.source, args.name, settings, _today(args))
    print(f"Source: {result.name}")
    print(
        f"new: {len(result.new)}, changed: {len(result.changed)}, unchanged: {len(result.unchanged)}, "
        f"attachments copied: {result.attachments}"
    )
    if result.missing:
        print(f"Origins no longer found ({len(result.missing)}; kept in the ledger):")
        for origin in result.missing:
            print(f"  {origin}")
    print(f"Batches: {', '.join(result.batches) if result.batches else 'none'}")
    return 0


def _next(args: argparse.Namespace) -> int:
    batches = load_batches(args.brain)
    if not batches:
        print("no pending batches")
        return 0
    batch = batches[0]
    print(f"batch {batch.id} ({len(batch.items)} sources, {len(batches)} batches pending)")
    for item in batch.items:
        print(f"- origin: {item.origin}")
        print(f"  raw: {item.raw_path}")
        print(f"  status: {item.status}")
        if item.status == "changed":
            print(f"  previous: {item.previous or 'none kept (read the whole snapshot)'}")
        print(f"  summary page: {item.summary_page}")
    return 0


def _similar(args: argparse.Namespace) -> int:
    hits = similar_pages(args.brain, args.title)
    if not hits:
        print("no similar pages")
    for path, title, score in hits:
        print(f"{score:.2f}  {path}  {title}")
    return 0


def _done(args: argparse.Namespace) -> int:
    try:
        lines = complete_batch(args.brain, args.batch_id, _today(args))
    except BatchError as exc:
        raise _Exit(1, f"refused: {exc}") from exc
    for line in lines:
        print(line)
    print(f"Batch {args.batch_id} done.")
    return 0


def _validate(args: argparse.Namespace) -> int:
    report = validate_brain(args.brain)
    for e in report.errors:
        print(f"error: {e}")
    for w in report.warnings:
        print(f"warning: {w}")
    print(f"{len(report.errors)} errors, {len(report.warnings)} warnings")
    return 1 if report.errors else 0


def _today_cmd(args: argparse.Namespace) -> int:
    brain = args.brain
    has_store = (brain / STORE).exists()
    store = load_store(brain)
    today = _today(args)
    buckets = today_buckets(store, today, load_settings(brain).tasks_stale_days)
    ledger = load_ledger(brain)
    shown = False
    for name in BUCKETS:
        tasks = buckets[name]
        if not tasks:
            continue
        shown = True
        print(f"{name[0].upper()}{name[1:]} ({len(tasks)})")
        for task in tasks:
            origin = task.sources[0].origin if task.sources else None
            entry = ledger.get(origin) if origin else None
            page = entry.summary_page if entry else (task.sources[0].raw_path if task.sources else "-")
            print(f"  {task.id}  {task.due or '-'}  {task.owner}  {task.text}  ({page})")
    if not shown:
        print("nothing due, waiting, stale or new")
    if has_store:
        mark_today_run(store, today)
        save_store(brain, store)
    return 0


def _task(args: argparse.Namespace) -> int:
    if args.to and args.action != "delegate":
        raise _Exit(2, "error: --to is only for delegate")
    if args.until and args.action != "defer":
        raise _Exit(2, "error: --until is only for defer")
    if args.action == "defer" and not args.until:
        raise _Exit(2, "error: defer needs --until YYYY-MM-DD")
    if args.action == "delegate" and not args.to:
        raise _Exit(2, "error: delegate needs --to PERSON")
    store = load_store(args.brain)
    try:
        task = transition(args.brain, store, args.id, args.action, _today(args), to=args.to, until=args.until)
    except TaskError as exc:
        raise _Exit(1, f"refused: {exc}") from exc
    save_store(args.brain, store)
    print(f"{task.id} {task.status}: {task.text}")
    return 0


def _task_similar(args: argparse.Namespace) -> int:
    hits = similar_tasks(load_store(args.brain), args.text)
    if not hits:
        print("no similar tasks")
    for task, score in hits:
        print(f"{score:.2f}  {task.id}  {task.status}  {task.owner}  {task.text}")
    return 0


def _print_track(result: TrackResult) -> None:
    """Every outcome line of a track run, in a fixed order, before the counts."""
    for line in result.lines:
        print(line)
    prefixed = [
        ("status", [c.replace(": ", " ", 1) for c in result.status_changes]),
        ("truncated", [f"{k} has more than 200 children; showing the first 200" for k in result.truncated]),
        ("needs framing", result.needs_framing),
        ("needs summary", result.needs_summary),
        ("needs change entry", result.needs_change),
        ("skipped", result.skipped),
        ("images missing", result.images_missing),
        ("failed", result.failed),
    ]
    for prefix, entries in prefixed:
        for entry in entries:
            print(f"{prefix}: {entry}")


def _track(args: argparse.Namespace) -> int:
    adopt: dict[str, str] = {}
    for item in args.adopt:
        key, sep, page = item.partition("=")
        if not sep or not key or not page:
            raise _Exit(2, f"error: --adopt needs KEY=PAGE, got {item!r}")
        adopt[key] = page
    options = TrackOptions(
        alias=args.alias,
        all_milestones=args.all_milestones,
        adopt=adopt,
        no_adopt=frozenset(args.no_adopt),
        design=args.design,
        no_design=args.no_design,
        extract=args.extract,
    )
    now = None if args.today else datetime.now(UTC)
    try:  # unreadable settings, page or task store: a refusal (exit 1), not a usage error
        settings = load_settings(args.brain)
        fetcher, confluence = FETCHER_FACTORY(), CONFLUENCE_FACTORY()
        result = track(args.brain, args.ref, fetcher, settings, _today(args), options, now=now, confluence=confluence)
    except (TrackError, ValueError) as exc:
        raise _Exit(1, f"refused: {exc}") from exc
    for warning in result.warnings:
        print(f"warning: {warning}", file=sys.stderr)
    if result.adopt_needed:
        for candidate in result.adopt_needed:
            print(f"adopt? {candidate.key} {candidate.summary}")
            for path, title, score in candidate.hits:
                print(f"  {score:.2f}  {path}  {title}")
        return 1
    _print_track(result)
    counts = {word: sum(line.startswith(f"{word} ") for line in result.lines) for word in _COUNTED}
    counts["failed"] = len(result.failed)
    print(", ".join(f"{n} {word}" for word, n in counts.items()))
    return 1 if result.failed else 0


_COUNTED = ("created", "updated", "refreshed", "adopted", "unchanged")


def _track_framed(args: argparse.Namespace) -> int:
    try:
        design = resolve_design(args.brain, args.ref)
        path = mark_design_framed(args.brain, design.path) if design else mark_framed(args.brain, args.ref)
    except TrackError as exc:
        raise _Exit(1, f"refused: {exc}") from exc
    print(f"framed {path}")
    return 0


def _track_extracted(args: argparse.Namespace) -> int:
    try:
        path = mark_extracted(args.brain, args.ref, args.pages, _today(args))
    except (TrackError, ValueError) as exc:
        raise _Exit(1, f"refused: {exc}") from exc
    print(f"extracted {path}")
    return 0


def _track_relate(args: argparse.Namespace) -> int:
    how, other = next(
        (h, v) for h, v in (("part_of", args.part_of), ("related", args.related), ("unrelate", args.unrelate)) if v
    )
    try:
        changed = relate(args.brain, args.ref, other, how, args.inferred)
    except (TrackError, ValueError) as exc:
        raise _Exit(1, f"refused: {exc}") from exc
    for path in changed:
        print(f"related {path}")
    return 0


def _asset(args: argparse.Namespace) -> int:
    options = AssetOptions(bundle=args.bundle, adopt=args.adopt, create=args.create)
    try:
        settings = load_settings(args.brain)
        result = run_assets(args.brain, args.ref, settings, _today(args), options, ASSET_CACHE_ROOT)
    except (TrackError, ValueError) as exc:
        raise _Exit(1, f"refused: {exc}") from exc
    for warning in result.warnings:
        print(f"warning: {warning}", file=sys.stderr)
    if result.adopt_needed:
        print(f"adopt? {args.ref}")
        for path, title, score in result.adopt_needed:
            print(f"  {score:.2f}  {path}  {title}")
        return 1
    for line in result.lines:
        print(line)
    for prefix, entries in (
        ("needs catalog", result.needs_catalog),
        ("needs summary", result.needs_summary),
        ("needs change entry", result.needs_change),
        ("failed", result.failed),
    ):
        for entry in entries:
            print(f"{prefix}: {entry}")
    counts = {word: sum(line.startswith(f"{word} ") for line in result.lines) for word in _ASSET_COUNTED}
    print(", ".join(f"{n} {word}" for word, n in counts.items()))
    return 1 if result.failed else 0


_ASSET_COUNTED = ("created", "imported", "updated", "unchanged")


def _asset_framed(args: argparse.Namespace) -> int:
    try:
        path = mark_asset_framed(args.brain, args.ref)
    except (TrackError, ValueError) as exc:
        raise _Exit(1, f"refused: {exc}") from exc
    print(f"framed {path}")
    return 0


def _asset_relate(args: argparse.Namespace) -> int:
    how, other = ("depends_on", args.depends_on) if args.depends_on else ("undepend", args.undepend)
    try:
        changed = relate_assets(args.brain, args.ref, other, how, args.inferred)
    except (TrackError, ValueError) as exc:
        raise _Exit(1, f"refused: {exc}") from exc
    for path in changed:
        print(f"related {path}")
    return 0


HANDLERS = {
    "init": _init,
    "snapshot": _snapshot,
    "next": _next,
    "similar": _similar,
    "done": _done,
    "validate": _validate,
    "today": _today_cmd,
    "task": _task,
    "task-similar": _task_similar,
    "track": _track,
    "track-extracted": _track_extracted,
    "track-framed": _track_framed,
    "track-relate": _track_relate,
    "asset": _asset,
    "asset-framed": _asset_framed,
    "asset-relate": _asset_relate,
}


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    # on-disk letter case: git paths and the brain-inside-source checks compare spellings
    args.brain = gitutil.canonical(args.brain)
    if args.command != "init" and not args.brain.is_dir():
        print(f"error: brain is not a directory: {args.brain}", file=sys.stderr)
        return 2
    if args.command == "snapshot":
        args.source = gitutil.canonical(args.source)
    try:
        return HANDLERS[args.command](args)
    except _Exit as exc:
        print(str(exc), file=sys.stderr)
        return exc.code
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
