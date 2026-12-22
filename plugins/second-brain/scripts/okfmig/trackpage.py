"""Pure text helpers for Jira-tracked initiative and milestone pages: managed blocks and rendering."""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date

from okfmig.brain import BrainSettings
from okfmig.jira import ChildRef, Issue

INITIATIVE_FRAME = ("North Star", "Problem", "Outcomes", "Success Metrics", "Context", "Use Cases")
MILESTONE_FRAME = ("Problem", "Outcomes", "Use Cases", "Success Metrics")
DESIGN_FRAME = ("Summary", "Changes")
NOTES = ("Timeline", "People", "Decisions", "Open questions")
MANAGED = {
    "initiative": (("Status", "status"), ("Value milestones", "value-milestones"), ("Designs", "designs")),
    "milestone": (("Status", "status"), ("Contributions", "contributions"), ("Design work", "design-work")),
    "design": (("Source", "source"), ("Related designs", "related"), ("Extracted", "extracted")),
    "asset": (("Used by", "used-by"), ("Bundle", "bundle")),
}

_FRAMES = {"initiative": INITIATIVE_FRAME, "milestone": MILESTONE_FRAME, "design": DESIGN_FRAME, "asset": ()}
_HEADING = re.compile(r"^(#{1,2}) +(.+?)[ \t]*$", re.MULTILINE)
_ALIAS = re.compile(r"^(?:[A-Z]{1,5}-)?M\d+(?:\.\d+)*")
_PROJECT_PREFIX = "R&D - "
TEAM_NOT_SET = "Team not set"
_H2 = 2


class BlockError(Exception):
    pass


def _start(name: str) -> str:
    return f"<!-- okf-track:{name} -->"


def _end(name: str) -> str:
    return f"<!-- /okf-track:{name} -->"


def _block(heading: str, name: str, content: str) -> str:
    return f"## {heading}\n\n{_start(name)}\n{content}{_end(name)}\n"


def _normalize(content: str) -> str:
    return content.rstrip("\n") + "\n" if content.strip("\n") else ""


def skeleton(kind: str, today: date) -> str:
    parts = [f"## {h}\n\n" for h in _FRAMES[kind]]
    parts += [_block(heading, name, "") + "\n" for heading, name in MANAGED[kind]]
    return "".join(parts).rstrip("\n") + "\n"


def frame_headings_present(body: str, kind: str) -> list[str]:
    titles = {m.group(1) for m in re.finditer(r"^#{1,6} +(.+?)[ \t]*$", body, re.MULTILINE)}
    return [h for h in _FRAMES[kind] if h not in titles]


def _insert_at(body: str, kind: str, name: str) -> int:
    heads = [(m.start(), len(m.group(1)), m.group(2)) for m in _HEADING.finditer(body)]

    def section_end(pos: int) -> int:
        return next((p for p, _, _ in heads if p > pos), len(body))

    def section_start(index: int) -> int:
        before = [p for p, _, _ in heads if p <= index]
        return before[-1] if before else body.rfind("\n", 0, index) + 1

    names = [n for _, n in MANAGED[kind]]
    later = [n for n in names[names.index(name) + 1 :] if _start(n) in body]
    if later:
        return section_start(min(body.index(_start(n)) for n in later))
    earlier = [n for n in names[: names.index(name)] if _start(n) in body]
    if earlier:
        return section_end(body.index(_start(earlier[-1])))
    frame = _FRAMES[kind]
    frame_pos = [p for p, level, t in heads if level == _H2 and t in frame]
    if frame_pos:
        return section_end(frame_pos[-1])
    managed_titles = {h for h, _ in MANAGED[kind]}
    for p, level, t in heads:
        if (level == _H2 and t not in managed_titles) or (level == 1 and t == "Citations"):
            return p
    return len(body)


def replace_block(body: str, kind: str, heading: str, name: str, content: str) -> str:
    start, end = _start(name), _end(name)
    if body.count(start) > 1 or body.count(end) > 1:
        raise BlockError(f"duplicate markers for {name}")
    has_start, has_end = start in body, end in body
    if has_start != has_end:
        raise BlockError(f"unpaired marker for {name}")
    content = _normalize(content)
    if has_start:
        s, e = body.index(start) + len(start), body.index(end)
        if s > e:
            raise BlockError(f"end marker before start marker for {name}")
        return f"{body[:s]}\n{content}{body[e:]}"
    pos = _insert_at(body, kind, name)
    head, tail = body[:pos], body[pos:]
    if head and not head.endswith("\n\n"):
        head += "\n" if head.endswith("\n") else "\n\n"
    new = _block(heading, name, content)
    return head + new + ("\n" + tail if tail else "")


def project_of(key: str) -> str:
    """The project key of an issue key (`ABC` of `ABC-10`)."""
    return key.rpartition("-")[0]


def teams_of(issue: Issue, settings: BrainSettings, vm_project: str | None = None) -> tuple[str, ...]:
    """The Teams field; else the `project_teams` mapping; else the project name without `R&D - `.

    An epic in the VM's own project (a shared program project) names no team: it is `Team not set`.
    """
    if issue.teams:
        return issue.teams
    mapped = dict(settings.tracking_project_teams).get(issue.project_key)
    if mapped:
        return (mapped,)
    if vm_project is not None and issue.project_key == vm_project:
        return (TEAM_NOT_SET,)
    name = issue.project_name.removeprefix(_PROJECT_PREFIX).strip()
    return (name,) if name else (TEAM_NOT_SET,)


def is_ours(teams: Iterable[str], settings: BrainSettings) -> bool:
    ours = {t.casefold() for t in settings.tracking_teams}
    return any(t.casefold() in ours for t in teams)


def is_closed(status: str, settings: BrainSettings) -> bool:
    return status.casefold() in {s.casefold() for s in settings.tracking_closed_statuses}


def alias_code(summary: str) -> str | None:
    m = _ALIAS.match(summary)
    return m.group(0) if m else None


def strip_code_prefix(code: str) -> str:
    return code[code.index("M") :] if "M" in code else code


def safe(text: str) -> str:
    """Jira text made unable to open an HTML comment, so it can never forge or break a block marker."""
    return text.replace("<!--", "&lt;!--")


def _as_of(text: str, today: date) -> str:
    return f"{text}\nAs of {today.isoformat()}.\n"


def render_status(status: str, since: str, today: date, snapshot_href: str, assignee: str | None) -> str:
    when = f"first seen {since} (as of {today.isoformat()}, [Jira]({snapshot_href}))"
    return f"{safe(status)}, {when}. Assignee: {safe(assignee or 'none')}.\n"


def jira_url(key: str, base: str) -> str | None:
    """The browse URL of `key` on the Jira site `base` (`tracking.jira_base_url`); None when no site is set."""
    return f"{base.rstrip('/')}/browse/{key}" if base else None


def _link(key: str, base: str) -> str:
    url = jira_url(key, base)
    return f"[{key}]({url})" if url else key


def render_contributions(
    kids: list[tuple[ChildRef, Issue]], settings: BrainSettings, vm_project: str, today: date
) -> str:
    """Epics grouped by team, ours first; `vm_project` is the VM's project key (see `teams_of`)."""
    groups: dict[str, list[str]] = {}
    closed = 0
    for ref, issue in kids:
        if issue.issuetype != "Epic":
            continue
        if is_closed(ref.status, settings):
            closed += 1
            continue
        link = _link(ref.key, settings.tracking_jira_base_url)
        line = f"- {link} {safe(ref.summary)}, {safe(ref.status)}, {safe(ref.assignee or 'unassigned')}"
        for team in teams_of(issue, settings, vm_project):
            groups.setdefault(team, []).append(line)
    if not groups and not closed:
        return _as_of("No epics yet.\n", today)
    order = sorted(groups, key=lambda t: (not is_ours([t], settings), t.casefold()))
    parts = [f"### {safe(team)}\n\n" + "\n".join(groups[team]) + "\n" for team in order]
    text = "\n".join(parts)
    if closed:
        count = f"{closed} discarded epic not shown." if closed == 1 else f"{closed} discarded epics not shown."
        text = f"{text}\n{count}\n" if text else f"{count}\n"
    return _as_of(text, today)


def render_design_work(
    kids: list[tuple[ChildRef, Issue]],
    settings: BrainSettings,
    designs: dict[str, list[tuple[str, str]]] | None = None,
    attached: Sequence[tuple[str, str]] = (),
) -> str:
    base = settings.tracking_jira_base_url
    designs = designs or {}
    lines = []
    for ref, issue in kids:
        if issue.issuetype == "Epic":
            continue
        line = f"- {_link(ref.key, base)} {safe(issue.issuetype)}: {safe(ref.summary)}, {safe(ref.status)}"
        for _title, href in designs.get(ref.key, ()):
            line += f" \u2192 [design]({href})"
        lines.append(line)
    lines += [f"- Design (attached): [{_link_text(safe(t))}]({h})" for t, h in attached]
    return "\n".join(lines) + "\n" if lines else "None.\n"


def render_initiative_designs(designs: list[tuple[str, str, list[tuple[str, str]]]]) -> str:
    lines = []
    for title, href, parts in designs:
        lines.append(f"- [{_link_text(safe(title))}]({href})")
        lines += [f"  - [{_link_text(safe(t))}]({h})" for t, h in parts]
    return "\n".join(lines) + "\n" if lines else "None.\n"


@dataclass(frozen=True)
class VmRow:
    key: str
    summary: str
    status: str
    href: str | None
    teams: tuple[str, ...] | None
    ours: bool


def _cell(text: str) -> str:
    return safe(text).replace("|", "\\|")


def _link_text(text: str) -> str:
    return text.replace("[", "\\[").replace("]", "\\]")


def render_vm_table(rows: list[VmRow], today: date) -> str:
    if not rows:
        return _as_of("No value milestones yet.\n", today)
    lines = ["| Value milestone | Status | Teams | Ours |", "| --- | --- | --- | --- |"]
    for r in rows:
        first = f"[{_link_text(r.summary)}]({r.href})" if r.href else f"{r.key} {r.summary}"
        lines.append(
            f"| {_cell(first)} | {_cell(r.status)} | {_cell(', '.join(r.teams or ()))} | {'yes' if r.ours else ''} |"
        )
    return _as_of("\n".join(lines) + "\n", today)
