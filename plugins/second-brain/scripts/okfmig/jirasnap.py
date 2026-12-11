"""Dated, immutable snapshots of Jira issues under raw/jira/<KEY>/."""

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from okfmig.adf import adf_to_md
from okfmig.brain import RAW
from okfmig.jira import ChildRef, Issue

_NAME = re.compile(r"^(\d{4}-\d{2}-\d{2})(?:-(\d+))?\.md$")
_HEADING = re.compile(r"^(#{1,6})(\s)")
_FENCE = re.compile(r"^\s*(```|~~~)")
_KEY = re.compile(r"^(.*?)-(\d+)$")

Kids = list[tuple[ChildRef, Issue | None]]


@dataclass(frozen=True)
class Snapshot:
    md_path: str
    json_path: str
    created: bool
    description_sha256: str


def description_md(issue: Issue, images: dict[str, str] | None = None) -> str:
    return adf_to_md(issue.description, images) or "(no description)\n"


def _demote(text: str) -> str:
    out, fenced = [], False
    for line in text.splitlines():
        match = None if fenced else _HEADING.match(line)
        if _FENCE.match(line):
            fenced = not fenced
        if match:
            hashes = match.group(1)
            out.append("#" * min(len(hashes) + 1, 6) + line[len(hashes) :])
        else:
            out.append(line)
    return "\n".join(out) + "\n"


def _key_order(key: str) -> tuple[str, int, str]:
    match = _KEY.match(key)
    return (match.group(1), int(match.group(2)), key) if match else (key, 0, key)


def render_snapshot(issue: Issue, kids: Kids, images: dict[str, str] | None = None) -> str:
    lines = [
        f"# {issue.key} {issue.summary}",
        "",
        f"- Type: {issue.issuetype}",
        f"- Status: {issue.status}",
        f"- Assignee: {issue.assignee or 'none'}",
        f"- Teams: {', '.join(issue.teams) or 'none'}",
        f"- Project: {issue.project_key} {issue.project_name}".rstrip(),
        f"- Parent: {issue.parent_key or 'none'}",
        "",
        "## Description",
        "",
        _demote(description_md(issue, images)).rstrip("\n"),
    ]
    if kids:
        lines += ["", "## Children", ""]
        for ref, viewed in sorted(kids, key=lambda k: _key_order(k[0].key)):
            kind = viewed.issuetype if viewed and viewed.issuetype else "?"
            lines.append(f"- {ref.key} {kind}: {ref.summary}, {ref.status}")
    return "\n".join(lines) + "\n"


def _latest(folder: Path) -> Path | None:
    best, best_order = None, None
    if folder.is_dir():
        for path in folder.iterdir():
            match = _NAME.match(path.name)
            if match:
                order = (match.group(1), int(match.group(2) or 1))
                if best_order is None or order > best_order:
                    best, best_order = path, order
    return best


def _next_stem(folder: Path, today: date) -> str:
    stem, n = today.isoformat(), 1
    while (folder / f"{stem}.md").exists() or (folder / f"{stem}.json").exists():
        n += 1
        stem = f"{today.isoformat()}-{n}"
    return stem


def _rel(brain: Path, path: Path) -> str:
    return path.relative_to(brain).as_posix()


def latest_snapshot(brain: Path, key: str) -> str | None:
    latest = _latest(brain / RAW / "jira" / key)
    return _rel(brain, latest) if latest else None


def _child_raw(ref: ChildRef, viewed: Issue | None) -> dict:
    if viewed is not None:
        return viewed.raw
    return {"Key": ref.key, "Summary": ref.summary, "Status": ref.status, "Assignee": ref.assignee}


def write_snapshot(
    brain: Path, issue: Issue, kids: Kids, today: date, images: dict[str, str] | None = None
) -> Snapshot:
    sha = hashlib.sha256(description_md(issue, images).encode("utf-8")).hexdigest()
    text = render_snapshot(issue, kids, images)
    folder = brain / RAW / "jira" / issue.key
    latest = _latest(folder)
    if latest is not None and latest.read_text(encoding="utf-8") == text:
        return Snapshot(_rel(brain, latest), _rel(brain, latest.with_suffix(".json")), False, sha)
    folder.mkdir(parents=True, exist_ok=True)
    stem = _next_stem(folder, today)
    md, js = folder / f"{stem}.md", folder / f"{stem}.json"
    payload = {
        "issue": issue.raw,
        "children": [_child_raw(ref, viewed) for ref, viewed in sorted(kids, key=lambda k: _key_order(k[0].key))],
    }
    # json first, md last: the .md is the "snapshot exists" marker. Mode "x" never overwrites.
    with js.open("x", encoding="utf-8") as f:
        f.write(json.dumps(payload, sort_keys=True, indent=2, ensure_ascii=False) + "\n")
    with md.open("x", encoding="utf-8") as f:
        f.write(text)
    return Snapshot(_rel(brain, md), _rel(brain, js), True, sha)
