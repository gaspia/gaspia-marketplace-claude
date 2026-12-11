"""Find the design documents an HLD issue points at."""

import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

from okfmig.adf import adf_to_md
from okfmig.confluence import page_id_of
from okfmig.jira import Issue, urls_in

_WIKI_TINY = re.compile(r"^https?://[^/\s]+\.atlassian\.net/wiki/x/")


@dataclass(frozen=True)
class DesignSource:
    kind: str
    id: str
    url: str | None


@dataclass(frozen=True)
class Skipped:
    hld: str
    what: str


def _is_google_doc(url: str) -> bool:
    return urlparse(url).netloc.lower() == "docs.google.com"


def _dict(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _is_tiny_link(url: str) -> bool:
    """A Confluence short link (`/wiki/x/...`): it names a page but not its id."""
    return bool(_WIKI_TINY.match(url))


def _links(node: Any) -> list[str]:
    """URLs in an ADF tree, in document order: link marks, card urls, bare text URLs."""
    found: list[str] = []
    if isinstance(node, list):
        for item in node:
            found += _links(item)
    elif isinstance(node, dict):
        attrs = _dict(node.get("attrs"))
        if node.get("type") in ("inlineCard", "blockCard") and isinstance(attrs.get("url"), str):
            found += urls_in(attrs["url"])
        marks = node.get("marks")
        for item in marks if isinstance(marks, list) else []:
            mark = _dict(item)
            href = _dict(mark.get("attrs")).get("href") if mark.get("type") == "link" else None
            if isinstance(href, str):
                found += urls_in(href)
        if isinstance(node.get("text"), str):
            found += urls_in(node["text"])
        found += _links(node.get("content"))
    return found


def sources_of(hld: Issue) -> tuple[list[DesignSource], list[Skipped]]:
    key = hld.key
    if hld.deliverable:
        page = page_id_of(hld.deliverable)
        if page:
            return [DesignSource("confluence", page, hld.deliverable)], []
        what = "Google Doc" if _is_google_doc(hld.deliverable) else "other link"
        return [], [Skipped(key, what)]
    sources: list[DesignSource] = []
    skipped: list[Skipped] = []
    seen: set[str] = set()
    tiny = False
    for url in _links(hld.description):
        page = page_id_of(url)
        if page:
            if page not in seen:
                seen.add(page)
                sources.append(DesignSource("confluence", page, url))
        elif _is_google_doc(url) and Skipped(key, "Google Doc") not in skipped:
            skipped.append(Skipped(key, "Google Doc"))
        elif _is_tiny_link(url):
            tiny = True
    if tiny and not sources:
        skipped.append(Skipped(key, "other link"))
    if sources or skipped:
        return sources, skipped
    if hld.description and adf_to_md(hld.description).strip():
        return [DesignSource("jira", key, None)], []
    return [], []
