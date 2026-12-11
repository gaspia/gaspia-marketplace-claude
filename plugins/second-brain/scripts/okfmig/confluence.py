"""Read-only Confluence access through the koda CLI."""

import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

_BASE = ["koda", "tool", "confluence"]
_PAGE_ID = re.compile(r"/pages/(\d+)(?:[/?#]|$)|[?&]pageId=(\d+)")
_WIKI = re.compile(r"^https?://[^/\s]+\.atlassian\.net/wiki/")


class ConfluenceError(Exception):
    pass


@dataclass(frozen=True)
class ConfluencePage:
    page_id: str
    title: str
    url: str
    version: int
    content: str
    warnings: tuple[str, ...]
    raw: dict


class ConfluenceFetcher(Protocol):
    def get(self, page_id: str, out: Path) -> dict: ...

    def last_modified(self, page_id: str) -> str | None: ...


class KodaConfluence:
    def get(self, page_id: str, out: Path) -> dict:
        return self._run(["get", page_id, "--out", str(out), "--json"])

    def last_modified(self, page_id: str) -> str | None:
        data = self._run(["search", "--cql", f"id = {page_id}", "--limit", "1", "--json"])
        results = data.get("results") or []
        first = results[0] if results else None
        stamp = first.get("lastModified") if isinstance(first, dict) else None
        return str(stamp)[:10] if stamp else None

    @classmethod
    def _run(cls, args: list[str]) -> dict:
        try:
            result = subprocess.run([*_BASE, *args], check=False, capture_output=True, text=True)
        except FileNotFoundError:
            raise ConfluenceError("koda not found on PATH") from None
        if result.returncode != 0:
            lines = (result.stderr or "").strip().splitlines()
            raise ConfluenceError(lines[0] if lines else f"koda exited with code {result.returncode}")
        try:
            data = json.loads(result.stdout)
        except json.JSONDecodeError:
            raise ConfluenceError("invalid JSON from koda") from None
        if not isinstance(data, dict):
            raise ConfluenceError("unexpected reply from koda")
        return data


def page_id_of(url: str) -> str | None:
    if not _WIKI.match(url):
        return None
    match = _PAGE_ID.search(url)
    return (match.group(1) or match.group(2)) if match else None


def get_page(fetcher: ConfluenceFetcher, page_id: str, out: Path) -> ConfluencePage:
    raw = fetcher.get(page_id, out)
    try:
        return ConfluencePage(
            page_id=str(raw.get("pageId") or page_id),
            title=raw.get("title") or "",
            url=raw.get("url") or "",
            version=int(raw.get("version") or 0),
            content=raw.get("content") or "",
            warnings=tuple(str(w) for w in raw.get("warnings") or []),
            raw=raw,
        )
    except TypeError, ValueError, AttributeError:
        raise ConfluenceError("unexpected reply from koda") from None
