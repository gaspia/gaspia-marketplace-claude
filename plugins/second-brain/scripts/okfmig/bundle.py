"""Read, hash and snapshot an okf-bundles bundle (`docs/bundles/<name>/`) and its repository's catalog files."""

import hashlib
import json
import re
import shutil
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from okfmig.brain import RAW
from okfmig.frontmatter import parse

CACHE_ROOT: Path = Path.home() / ".cache" / "okf-docs" / "repos"
_META = ".okf-docs"
_STATE = f"{_META}/state"
_SNAPSHOT = re.compile(r"(\d{4}-\d{2}-\d{2})(?:-(\d+))?")
_GITHUB = re.compile(r"(?:https?://|git@)?(?:www\.)?github\.com[/:]([^/\s]+)/([^/\s]+)", re.IGNORECASE)
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
_CATALOG_FILES = ("README.md", "catalog-info.yaml")
_RUN_KEYS = frozenset({"generated", "verified"})


class BundleError(Exception):
    pass


@dataclass(frozen=True)
class BundleInfo:
    name: str
    folder: Path
    code_url: str
    head: str
    finished: str
    gaps: int
    drift: int


def safe_name(name: str) -> bool:
    """True for a plain folder name (a bundle, GitHub owner or repo) that cannot leave its parent folder."""
    return bool(_NAME.fullmatch(name)) and ".." not in name


def _load_json(path: Path, name: str, rel: str) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise BundleError(f"bundle {name} has an unreadable {rel}: {exc}") from exc


def _count(path: Path, name: str, rel: str, key: str) -> int:
    if not path.is_file():
        return 0
    data = _load_json(path, name, rel)
    if isinstance(data, dict):
        data = data.get(key)
    return len(data) if isinstance(data, list) else 0


def read_bundle(checkout: Path, name: str) -> BundleInfo:
    if not safe_name(name):
        raise BundleError(f"bundle name {name} is not a plain folder name")
    folder = Path(checkout) / "docs" / "bundles" / name
    if not folder.is_dir():
        raise BundleError(f"bundle {name} not found in {Path(checkout) / 'docs' / 'bundles'}")
    for rel in ("overview.md", "index.md", f"{_META}/source.json", f"{_META}/status.json"):
        if not (folder / rel).is_file():
            raise BundleError(f"bundle {name} has no {rel}")
    source = _load_json(folder / _META / "source.json", name, f"{_META}/source.json")
    status = _load_json(folder / _META / "status.json", name, f"{_META}/status.json")
    source = source if isinstance(source, dict) else {}
    status = status if isinstance(status, dict) else {}
    if status.get("outcome") != "succeeded":
        raise BundleError(f"bundle {name} last docs run did not succeed (outcome: {status.get('outcome')})")
    if not status.get("head"):
        raise BundleError(f"bundle {name} has no head commit in {_META}/status.json")
    return BundleInfo(
        name=name,
        folder=folder,
        code_url=str(source.get("url") or ""),
        head=str(status["head"]),
        finished=str(status.get("end") or ""),
        gaps=_count(folder / _META / "gaps.json", name, f"{_META}/gaps.json", "gaps"),
        drift=_count(folder / _META / "drift.json", name, f"{_META}/drift.json", "findings"),
    )


def normalize_repo(url: str) -> str:
    text = url.strip().lower().rstrip("/")
    if text.endswith(".git"):
        text = text[: -len(".git")]
    return text.rstrip("/")


def owner_repo(url: str) -> tuple[str, str] | None:
    match = _GITHUB.match(url.strip())
    if not match:
        return None
    owner, repo = match.group(1).lower(), match.group(2).lower()
    if repo.endswith(".git"):
        repo = repo[: -len(".git")]
    return (owner, repo) if safe_name(owner) and safe_name(repo) else None


def _excluded(rel: str) -> bool:
    return rel in ("log.md", f"{_META}/status.json", _STATE) or rel.startswith(_STATE + "/")


def _normalized(path: Path) -> bytes:
    raw = path.read_bytes()
    if path.suffix != ".md":
        return raw
    try:
        parsed = parse(raw.decode("utf-8"))
    except UnicodeDecodeError:
        return raw
    if parsed.error is not None:
        return raw
    data = {k: v for k, v in (parsed.data or {}).items() if k not in _RUN_KEYS}
    try:
        head = json.dumps(data, sort_keys=True, default=str)
    except TypeError:  # keys of mixed types cannot be sorted
        return raw
    return f"{head}\0{parsed.body}".encode()


def bundle_hash(folder: Path) -> str:
    """sha256 of the bundle's content, ignoring run metadata (state, status, root log, generated/verified)."""
    folder = Path(folder)
    digest = hashlib.sha256()
    entries = sorted((p.relative_to(folder).as_posix(), p) for p in folder.rglob("*") if p.is_file())
    for rel, path in entries:
        if _excluded(rel):
            continue
        digest.update(rel.encode() + b"\0")
        digest.update(_normalized(path))
    return digest.hexdigest()


def _rel(brain: Path, path: Path) -> str:
    return path.relative_to(brain).as_posix()


def _order(name: str) -> tuple[str, int] | None:
    match = _SNAPSHOT.fullmatch(name)
    return (match.group(1), int(match.group(2) or 1)) if match else None


def latest_bundle_snapshot(brain: Path, name: str) -> str | None:
    folder = Path(brain) / RAW / "okf-bundles" / name
    if not folder.is_dir():
        return None
    dated = [(order, p) for p in folder.iterdir() if p.is_dir() and (order := _order(p.name))]
    return _rel(Path(brain), max(dated)[1]) if dated else None


def _dated(parent: Path, today: date, n: int) -> Path:
    stem = today.isoformat()
    return parent / (stem if n == 1 else f"{stem}-{n}")


def next_bundle_snapshot(brain: Path, name: str, today: date) -> str:
    """The folder `write_bundle_snapshot` would create now for bundle `name` (nothing is created)."""
    brain, n = Path(brain), 1
    while _dated(brain / RAW / "okf-bundles" / name, today, n).exists():
        n += 1
    return _rel(brain, _dated(brain / RAW / "okf-bundles" / name, today, n))


def _new_dir(parent: Path, today: date) -> Path:
    """Create and return `parent/<date>[-N]`, the first that does not exist yet (suffixes start at -2)."""
    n = 1
    parent.mkdir(parents=True, exist_ok=True)
    while True:
        target = _dated(parent, today, n)
        try:
            target.mkdir(exist_ok=False)
        except FileExistsError:
            n += 1
        else:
            return target


def write_bundle_snapshot(brain: Path, info: BundleInfo, today: date) -> str:
    brain = Path(brain)
    target = _new_dir(brain / RAW / "okf-bundles" / info.name, today)
    shutil.copytree(
        info.folder,
        target,
        copy_function=shutil.copy2,
        dirs_exist_ok=True,
        ignore=lambda directory, names: (
            ["state"] if Path(directory) == info.folder / _META and "state" in names else []
        ),
    )
    return _rel(brain, target)


def write_catalog_snapshot(
    brain: Path, clone: Path, owner: str, repo: str, today: date
) -> tuple[str | None, str | None, list[str]]:
    clone = Path(clone)
    if not clone.is_dir():
        return None, None, [f"no clone at {clone}"]
    present = [name for name in _CATALOG_FILES if (clone / name).is_file()]
    warnings = [f"no {name} in {clone}" for name in _CATALOG_FILES if name not in present]
    if not present:
        return None, None, warnings
    if not (safe_name(owner) and safe_name(repo)):
        raise ValueError(f"{owner}/{repo} is not a GitHub owner and repo")
    brain = Path(brain)
    target = _new_dir(brain / RAW / "github" / owner / repo, today)
    paths: dict[str, str | None] = dict.fromkeys(_CATALOG_FILES)
    for name in present:
        shutil.copy2(clone / name, target / name)
        paths[name] = _rel(brain, target / name)
    return paths["README.md"], paths["catalog-info.yaml"], warnings
