"""Text of design pages: skeleton, managed blocks and block removal."""

import re
from datetime import date

from okfmig.trackpage import _end, _link_text, _start, replace_block, safe, skeleton

UNLINKED = "No longer linked from any tracked milestone (as of {day})."


def design_skeleton(first_seen: date, version: int | None) -> str:
    entry = f"- {first_seen.isoformat()}: first seen" + (f", v{version}." if version is not None else ".")
    text = skeleton("design", first_seen)
    text = text.replace("## Changes\n\n", f"## Changes\n\n{entry}\n\n", 1)
    for heading, name in (("Related designs", "related"), ("Extracted", "extracted")):
        text = set_block(text, heading, name, "")
    return text


def _md_link(title: str, href: str) -> str:
    return f"[{_link_text(safe(title))}]({href})"


def render_source(  # noqa: PLR0913
    *,
    kind: str,
    url: str | None,
    version: int | None,
    last_modified: str | None,
    asof: date,
    snapshot_href: str,
    owners: list[tuple[str, str]],
    hlds: list[tuple[str, str | None, str]],
    unlinked: bool,
) -> str:
    when = f"as of {asof.isoformat()}, [copy]({snapshot_href})"
    if kind == "confluence" and url:
        head = f"[Confluence]({url})"
        if version is not None:
            head += f" v{version}"
        if last_modified:
            head += f", last modified {safe(last_modified)} ({when})."
        else:
            head += f" ({when})."
    else:
        head = f"Jira description ({when})."
    parts = [head]
    if owners:
        parts.append("Tracked by: " + ", ".join(_md_link(t, h) for t, h in owners) + ".")
    if hlds:
        items = [f"[{k}]({u}), {safe(s)}" if u else f"{k}, {safe(s)}" for k, u, s in hlds]
        parts.append("HLD: " + "; ".join(items) + ".")
    text = " ".join(parts) + "\n"
    if unlinked:
        text = UNLINKED.format(day=asof.isoformat()) + "\n\n" + text
    return text


def render_related(
    part_of: tuple[str, str, bool] | None,
    parts: list[tuple[str, str, bool]],
    related: list[tuple[str, str, bool]],
) -> str:
    def items(entries: list[tuple[str, str, bool]]) -> str:
        return ", ".join(_md_link(t, h) + (" (inferred)" if inferred else "") for t, h, inferred in entries)

    lines = []
    if part_of:
        lines.append(f"Part of: {items([part_of])}")
    if parts:
        lines.append(f"Parts: {items(parts)}")
    if related:
        lines.append(f"Related: {items(related)}")
    return "\n".join(lines) + "\n" if lines else ""


def render_extracted(entries: list[tuple[str, str, bool]], last: date, version: int | None) -> str:
    lines = [f"- {_md_link(t, h)}" + (" (superseded)" if sup else "") for t, h, sup in entries]
    origin = f"v{version}" if version is not None else "the Jira description"
    lines.append("")
    lines.append(f"Last extracted {last.isoformat()}, from {origin}.")
    return "\n".join(lines) + "\n"


def set_block(body: str, heading: str, name: str, content: str) -> str:
    if content.strip("\n"):
        return replace_block(body, "design", heading, name, content)
    pattern = re.compile(
        rf"^## +{re.escape(heading)}[ \t]*\n+{re.escape(_start(name))}.*?{re.escape(_end(name))}\n*",
        re.DOTALL | re.MULTILINE,
    )
    return pattern.sub("", body, count=1) if pattern.search(body) else body
