"""Immutable snapshots of design pages (Confluence and Jira descriptions) with content-addressed images."""

import hashlib
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from urllib.parse import quote

from okfmig.adf import media_names
from okfmig.brain import RAW
from okfmig.confluence import ConfluencePage
from okfmig.jira import Issue
from okfmig.jirasnap import _FENCE, _demote, _latest, _next_stem, _rel, write_snapshot

_IMAGE_OPEN = "!["
_EXTERNAL = re.compile(r"(?:[A-Za-z][A-Za-z0-9+.-]*:|//)")
_CODE_SPAN = re.compile(r"(`+[^`\n]*`+)")
_IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".bmp"})


@dataclass(frozen=True)
class DesignSnapshot:
    md_path: str
    json_path: str
    created: bool
    content_sha256: str
    missing_images: int


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def store_images(brain: Path, folder: str, files: Iterable[Path]) -> dict[Path, str]:
    """Copy each file to `<brain>/<folder>/images/<sha12>-<name>`; return its path relative to `folder`."""
    stored: dict[Path, str] = {}
    for file in files:
        data = Path(file).read_bytes()
        rel = f"images/{_sha(data)[:12]}-{Path(file).name}"
        target = brain / folder / rel
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                with target.open("xb") as f:
                    f.write(data)
            except FileExistsError:
                pass  # created by a concurrent run: same name, same content hash
        stored[Path(file)] = rel
    return stored


def _href(rel: str) -> str:
    return quote(rel, safe="/")


def _spellings(path: Path, out: Path, rel: str) -> list[tuple[str, str]]:
    """(text as written in the markdown, replacement href) for every way a stored file may be referenced."""
    names = [str(path), path.as_posix()]
    try:
        inside = path.relative_to(out).as_posix()
        names += [inside, f"./{inside}"]
    except ValueError:
        pass
    href = _href(rel)
    out_spellings = []
    for name in dict.fromkeys(names):
        for written in (name, quote(name, safe="/"), f"<{name}>"):
            out_spellings.append((written, href))
    return out_spellings


def _out_prefixes(out: Path) -> list[str]:
    """The ways a target under `out` may start (absolute, posix, percent-encoded), longest first."""
    names = {str(out), out.as_posix()}
    names |= {quote(n, safe="/") for n in names}
    return sorted((n.rstrip("/\\") + sep for n in names for sep in ("/", "\\")), key=len, reverse=True)


def _unpin(text: str, at: int, prefixes: list[str]) -> str:
    """The text from `at` with a leading `out` directory dropped, so the reference reads as a bare name."""
    rest = text[at:]
    bracket = "<" if rest.startswith("<") else ""
    for prefix in prefixes:
        if rest.startswith(bracket + prefix):
            return bracket + rest[len(bracket) + len(prefix) :]
    return rest


def _link_segment(text: str, spellings: list[tuple[str, str]], prefixes: list[str]) -> tuple[str, int]:
    parts, pos, missing = [], 0, 0
    while True:
        start = text.find(_IMAGE_OPEN, pos)
        if start < 0:
            break
        close = text.find("](", start)
        alt = text[start + 2 : close] if close >= 0 else ""
        if close < 0 or "]" in alt:
            parts.append(text[pos : start + 2])
            pos = start + 2
            continue
        target_at = close + 2
        hit = next((s for s in spellings if text.startswith(s[0] + ")", target_at)), None)
        if hit is None:
            if not _EXTERNAL.match(text[target_at:]):
                missing += 1
                text = text[:target_at] + _unpin(text, target_at, prefixes)
            parts.append(text[pos:target_at])
            pos = target_at
        else:
            parts.append(f"{text[pos:start]}![{alt}]({hit[1]})")
            pos = target_at + len(hit[0]) + 1
    parts.append(text[pos:])
    return "".join(parts), missing


def link_images(markdown: str, out: Path, stored: dict[Path, str]) -> tuple[str, int]:
    """Point `![alt](target)` at stored images; return the text and the count of unresolved image references.

    External targets (a URL scheme or `//`), fenced code and inline code spans are left untouched and not counted.
    An unresolved target under `out` loses its `out` directory, so the text never depends on where `out` was.
    """
    prefixes = _out_prefixes(Path(out))
    spellings: list[tuple[str, str]] = []
    for key, rel in stored.items():
        path = Path(key) if Path(key).is_absolute() else Path(out) / key
        spellings += _spellings(path, Path(out), rel)
    spellings.sort(key=lambda s: len(s[0]), reverse=True)
    lines, missing, fenced = [], 0, False
    for line in markdown.splitlines(keepends=True):
        if _FENCE.match(line):
            fenced = not fenced
            lines.append(line)
        elif fenced:
            lines.append(line)
        else:
            pieces = _CODE_SPAN.split(line)
            for i in range(0, len(pieces), 2):
                pieces[i], count = _link_segment(pieces[i], spellings, prefixes)
                missing += count
            lines.append("".join(pieces))
    return "".join(lines), missing


def _files(out: Path) -> list[Path]:
    return sorted(p for p in Path(out).rglob("*") if p.is_file()) if Path(out).is_dir() else []


def _header(page: ConfluencePage, last_modified: str | None) -> str:
    return "\n".join(
        [
            f"# {page.title}",
            "",
            f"- Confluence: {page.url}",
            f"- Version: {page.version}",
            f"- Last modified: {last_modified or 'unknown'}",
            "",
        ]
    )


def write_confluence_snapshot(
    brain: Path, page: ConfluencePage, out: Path, last_modified: str | None, today: date
) -> DesignSnapshot:
    folder = brain / RAW / "confluence" / page.page_id
    images = [p for p in _files(out) if p.suffix.lower() in _IMAGE_SUFFIXES]
    stored = store_images(brain, f"{RAW}/confluence/{page.page_id}", images)
    content, missing = link_images(page.content, Path(out), stored)
    sha = _sha(content.encode("utf-8"))
    latest = _latest(folder)
    if latest is not None:
        try:
            previous = json.loads(latest.with_suffix(".json").read_text(encoding="utf-8")).get("content_sha256")
        except OSError, ValueError:
            previous = None
        if previous == sha:
            return DesignSnapshot(_rel(brain, latest), _rel(brain, latest.with_suffix(".json")), False, sha, missing)
    folder.mkdir(parents=True, exist_ok=True)
    stem = _next_stem(folder, today)
    md, js = folder / f"{stem}.md", folder / f"{stem}.json"
    payload = {"page": page.raw, "last_modified": last_modified, "content_sha256": sha}
    text = _header(page, last_modified) + "\n" + _demote(content)
    # json first, md last: the .md is the "snapshot exists" marker. Mode "x" never overwrites.
    with js.open("x", encoding="utf-8") as f:
        f.write(json.dumps(payload, sort_keys=True, indent=2, ensure_ascii=False) + "\n")
    with md.open("x", encoding="utf-8") as f:
        f.write(text)
    return DesignSnapshot(_rel(brain, md), _rel(brain, js), True, sha, missing)


def write_jira_design_snapshot(brain: Path, issue: Issue, out: Path, today: date) -> DesignSnapshot:
    names = media_names(issue.description)
    wanted = set(names)
    stored = store_images(brain, f"{RAW}/jira/{issue.key}", [p for p in _files(out) if p.name in wanted])
    images = {path.name: _href(rel) for path, rel in stored.items()}
    missing = sum(1 for name in names if name not in images)
    snap = write_snapshot(brain, issue, [], today, images)
    return DesignSnapshot(snap.md_path, snap.json_path, snap.created, snap.description_sha256, missing)


def latest_design_snapshot(brain: Path, kind: str, id: str) -> str | None:
    latest = _latest(brain / RAW / kind / id)
    return _rel(brain, latest) if latest else None
