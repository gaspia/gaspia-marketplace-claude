"""Asset pages: discovery, refs and the text the script owns (Changes entries, Used by and Bundle blocks)."""

import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from okfmig.bundle import normalize_repo, owner_repo
from okfmig.frontmatter import first_h1, parse, set_fields
from okfmig.tracking import TrackError, _aliases, _href, _norm, _read
from okfmig.trackpage import _block, _end, _link_text, _normalize, _start, replace_block, safe

ASSETS = "assets"
_ORDER = (("Changes", ""), ("Used by", "used-by"), ("Bundle", "bundle"))
_LIST_LINE = re.compile(r"^[-*] ", re.MULTILINE)
_NEXT_HEADING = re.compile(r"^#{1,2} +\S", re.MULTILINE)
_CITATIONS = re.compile(r"^# +Citations[ \t]*$", re.MULTILINE)


@dataclass
class AssetPage:
    path: str
    title: str
    aliases: tuple[str, ...]
    repo: str | None
    bundle: str | None
    meta: dict


def asset_pages(brain: Path) -> list[AssetPage]:
    """Pages in `assets/` whose frontmatter `type` is `asset`."""
    pages: list[AssetPage] = []
    for md in sorted((brain / ASSETS).glob("*.md")):
        if md.name == "index.md":
            continue
        try:
            parsed = parse(_read(md))
        except OSError, UnicodeDecodeError:
            continue
        data = parsed.data
        if not isinstance(data, dict) or data.get("type") != "asset":
            continue
        title = data.get("title")
        if not isinstance(title, str) or not title.strip():
            title = first_h1(parsed.body) or md.stem
        repo, bundle = data.get("repo"), data.get("okf_bundle")
        pages.append(
            AssetPage(
                f"{ASSETS}/{md.name}",
                title,
                _aliases(data.get("aliases")),
                repo if isinstance(repo, str) and repo.strip() else None,
                bundle if isinstance(bundle, str) and bundle.strip() else None,
                data,
            )
        )
    return pages


def resolve_asset(brain: Path, ref: str) -> AssetPage | None:
    """The asset page `ref` names (alias, title, stem, path or repo URL in any spelling); None when none."""
    wanted, repo = _norm(ref), normalize_repo(ref)
    hits = {
        p.path: p
        for p in asset_pages(brain)
        if wanted in {_norm(a) for a in p.aliases}
        or wanted in {_norm(p.title), _norm(Path(p.path).stem), _norm(p.path)}
        or (p.repo is not None and repo == normalize_repo(p.repo))
    }
    if len(hits) > 1:
        raise TrackError(f"{ref} matches several asset pages:\n" + "\n".join(sorted(hits)))
    return next(iter(hits.values()), None)


def asset_skeleton(title: str) -> str:
    return set_fields("", {"type": "asset", "title": title})


def _heading_at(body: str, heading: str) -> re.Match[str] | None:
    return re.search(rf"^## +{re.escape(heading)}[ \t]*$", body, re.MULTILINE)


def _insert_pos(body: str, heading: str) -> int:
    """Right before the nearest later section of Changes, Used by, Bundle; else before `# Citations`; else the end."""
    names = [h for h, _ in _ORDER]
    for later in names[names.index(heading) + 1 :]:
        found = _heading_at(body, later)
        if found:
            return found.start()
    cit = _CITATIONS.search(body)
    return cit.start() if cit else len(body)


def _insert(body: str, heading: str, text: str) -> str:
    pos = _insert_pos(body, heading)
    head, tail = body[:pos], body[pos:]
    if head and not head.endswith("\n\n"):
        head += "\n" if head.endswith("\n") else "\n\n"
    return head + text + ("\n" + tail if tail else "")


def add_change_entry(body: str, entry: str) -> str:
    """`entry` as the first list line under `## Changes`; the section is created when missing."""
    found = _heading_at(body, "Changes")
    if not found:
        return _insert(body, "Changes", f"## Changes\n\n{entry}\n")
    start = found.end()
    nxt = _NEXT_HEADING.search(body, start)
    end = nxt.start() if nxt else len(body)
    item = _LIST_LINE.search(body, start, end)
    if item:
        return f"{body[: item.start()]}{entry}\n{body[item.start() :]}"
    pos = start
    while body.startswith("\n", pos):
        pos += 1
    rest = body[pos:]
    gap = "" if not rest or rest.startswith("\n") else "\n"
    return f"{body[:start]}\n\n{entry}\n{gap}{rest}"


def set_asset_block(body: str, heading: str, name: str, content: str) -> str:
    """Replace the managed block `name`, insert it in its place when missing, or remove it when `content` is empty."""
    if _start(name) in body:
        if content.strip("\n"):
            return replace_block(body, "asset", heading, name, content)
        pattern = re.compile(
            rf"^## +{re.escape(heading)}[ \t]*\n+{re.escape(_start(name))}.*?{re.escape(_end(name))}\n*",
            re.DOTALL | re.MULTILINE,
        )
        return pattern.sub("", body, count=1)
    if not content.strip("\n"):
        return body
    return _insert(body, heading, _block(heading, name, _normalize(content)))


def _repo_ref(code_url: str) -> str:
    """A link to the GitHub repo `code_url` names, built from its checked owner and repo; anything else as text."""
    pair = owner_repo(code_url)
    if pair is None:
        return _link_text(safe(" ".join(code_url.split()))) or "an unknown repo"
    owner, repo = pair
    return f"[{owner}/{repo}](https://github.com/{owner}/{repo})"


def render_bundle(  # noqa: PLR0913
    *,
    name: str,
    snapshot_dir: str,
    page_path: str,
    code_url: str,
    head: str,
    verified: str,
    synced: date,
    gaps: int,
    drift: int,
) -> str:
    index = _href(page_path, f"{snapshot_dir}/index.md")
    overview = _href(page_path, f"{snapshot_dir}/overview.md")
    text = (
        f"[OKF bundle]({index}) of {_repo_ref(code_url)}, code at {head[:7]}, "
        f"verified {verified[:10]} (imported {synced.isoformat()}). Start at the [overview]({overview})."
    )
    if gaps:
        text += f" Gaps: {gaps}."
    if drift:
        text += f" Drift: {drift} places where the repo's own docs disagree with its code."
    return text + "\n"


def render_used_by(entries: list[tuple[str, str]]) -> str:
    ordered = sorted(entries, key=lambda e: (e[0].casefold(), e[1]))
    return "".join(f"- [{_link_text(safe(t))}]({h})\n" for t, h in ordered)
