"""Convert Jira's Atlassian Document Format (ADF) to markdown. Pure stdlib; odd input renders as placeholders."""

from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any


class AdfError(ValueError):
    """The description could not be converted (a converter failure, not odd input)."""


_IMAGE_TYPES = {"mediaSingle", "mediaGroup", "media", "mediaInline"}
_IMAGES: ContextVar[dict[str, str] | None] = ContextVar("adf_images", default=None)
_TRANSPARENT = {"panel", "expand", "nestedExpand", "doc", "listItem", "tableCell", "tableHeader"}


def _media_name(node: dict) -> str:
    return _attr_text(node, "alt", "id")


def media_names(doc: dict | None) -> list[str]:
    """Names (`attrs.alt`, else `attrs.id`) of the named attachment media (`attrs.type == "file"`), in order."""
    names: list[str] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            if node.get("type") in ("media", "mediaInline") and (node.get("attrs") or {}).get("type") == "file":
                if name := _media_name(node):
                    names.append(name)
            walk(node.get("content"))
        elif isinstance(node, list):
            for child in node:
                walk(child)

    walk(doc)
    return names


def _image(node: dict) -> str:
    images = _IMAGES.get()
    name = _media_name(node)
    if images and name in images:
        return f"![{name}]({images[name]})"
    return "[image]"


def _media_group(node: dict) -> str:
    if _IMAGES.get():
        media = [c for c in _children(node) if c.get("type") in ("media", "mediaInline")]
        if media:
            return "\n\n".join(_image(m) for m in media)
    return "[image]"


def adf_to_md(doc: dict | None, images: dict[str, str] | None = None) -> str:
    """Render an ADF document as markdown ending in one newline; `""` for None or empty.

    A media node whose name is a key of `images` renders as `![name](href)`, any other as `[image]`.
    Raises AdfError when the converter itself fails (for example a document nested too deep).
    """
    if not isinstance(doc, dict):
        return ""
    token = _IMAGES.set(images)
    try:
        out = _blocks(doc.get("content")).strip("\n")
    except Exception as exc:  # never a silent "(no description)": the caller fails the page instead
        raise AdfError(f"{type(exc).__name__}: {exc}") from exc
    finally:
        _IMAGES.reset(token)
    return f"{out}\n" if out else ""


def _children(node: dict) -> list[dict]:
    content = node.get("content")
    return [c for c in content if isinstance(c, dict)] if isinstance(content, list) else []


def _blocks(nodes: Any) -> str:
    if not isinstance(nodes, list):
        return ""
    parts = [_block(n) for n in nodes if isinstance(n, dict)]
    return "\n\n".join(p for p in parts if p)


def _clean(value: str) -> str:
    return value.replace("\u200b", "").replace("\xa0", " ")


_MAX_HEADING = 6


def _heading(node: dict) -> str:
    level = (node.get("attrs") or {}).get("level")
    level = level if isinstance(level, int) and 1 <= level <= _MAX_HEADING else 1
    return f"{'#' * level} {_inline(node)}"


def _quote(node: dict) -> str:
    return "\n".join(f"> {line}" if line else ">" for line in _blocks(node.get("content")).split("\n"))


def _code(node: dict) -> str:
    lang = (node.get("attrs") or {}).get("language") or ""
    return f"```{lang}\n{_plain(node)}\n```"


def _block(node: dict) -> str:
    kind = node.get("type")
    renderer = _BLOCK_RENDERERS.get(kind)
    if renderer:
        return renderer(node)
    if kind in ("mediaSingle", "mediaGroup"):
        return _media_group(node)
    if kind in _IMAGE_TYPES:
        return _image(node)
    if kind in _TRANSPARENT:
        return _blocks(node.get("content"))
    if kind in _INLINE_RENDERERS:
        return _inline({"content": [node]})
    return _unknown(node)


def _unknown(node: dict) -> str:
    body = _blocks(node.get("content"))
    label = f"[{node.get('type')}]"
    return f"{label} {body}" if body else label


def _plain(node: dict) -> str:
    return "".join(_clean(str(c.get("text", ""))) if c.get("type") == "text" else _plain(c) for c in _children(node))


def _list(node: dict) -> str:
    ordered = node.get("type") == "orderedList"
    start = (node.get("attrs") or {}).get("order")
    number = start if isinstance(start, int) else 1
    lines: list[str] = []
    for item in _children(node):
        marker = f"{number}. " if ordered else "- "
        number += 1
        rendered = (_block(c) for c in _children(item))
        body = "\n".join(r for r in rendered if r).split("\n")
        lines.append(marker + body[0])
        lines.extend(f"{' ' * len(marker)}{line}" if line else "" for line in body[1:])
    return "\n".join(lines)


def _table(node: dict) -> str:
    rows = [[_cell(c) for c in _children(r)] for r in _children(node)]
    rows = [r for r in rows if r]
    if not rows:
        return ""
    width = max(len(r) for r in rows)
    lines = []
    for index, row in enumerate(rows):
        padded = row + [""] * (width - len(row))
        lines.append("| " + " | ".join(padded) + " |")
        if index == 0:
            lines.append("| " + " | ".join(["---"] * width) + " |")
    return "\n".join(lines)


def _cell(node: dict) -> str:
    return _blocks(node.get("content")).replace("\n", " ").replace("|", "\\|").strip()


def _inline(node: dict) -> str:
    return "".join(_inline_node(c) for c in _children(node))


def _attr_text(node: dict, *keys: str) -> str:
    attrs = node.get("attrs") or {}
    return _clean(str(next((attrs[k] for k in keys if attrs.get(k)), "")))


_INLINE_RENDERERS = {
    "text": lambda n: _marked(_clean(str(n.get("text", ""))), n.get("marks")),
    "hardBreak": lambda n: "\n",
    "mention": lambda n: _attr_text(n, "text"),
    "emoji": lambda n: _attr_text(n, "text", "shortName"),
    "inlineCard": lambda n: f"<{(n.get('attrs') or {}).get('url', '')}>",
    "status": lambda n: _attr_text(n, "text"),
    "date": lambda n: _date(_attr_text(n, "timestamp")),
}


def _date(value: str) -> str:
    """An epoch-milliseconds timestamp as an ISO date (UTC); any other value as it is."""
    try:
        return datetime.fromtimestamp(int(value) / 1000, UTC).date().isoformat()
    except ValueError, OverflowError, OSError:
        return value


def _inline_node(node: dict) -> str:
    kind = node.get("type")
    renderer = _INLINE_RENDERERS.get(kind)
    if renderer:
        return renderer(node)
    if kind in _IMAGE_TYPES:
        return _image(node)
    return _unknown(node)


def _marked(value: str, marks: Any) -> str:
    if not value or not isinstance(marks, list):
        return value
    for mark in (m for m in marks if isinstance(m, dict)):
        kind = mark.get("type")
        if kind == "code":
            value = f"`{value}`"
        elif kind == "strong":
            value = f"**{value}**"
        elif kind == "em":
            value = f"*{value}*"
        elif kind == "strike":
            value = f"~~{value}~~"
        elif kind == "link":
            href = (mark.get("attrs") or {}).get("href")
            if href:
                value = f"[{value}]({href})"
    return value


_BLOCK_RENDERERS = {
    "paragraph": _inline,
    "heading": _heading,
    "bulletList": _list,
    "orderedList": _list,
    "table": _table,
    "rule": lambda n: "---",
    "blockquote": _quote,
    "codeBlock": _code,
}
