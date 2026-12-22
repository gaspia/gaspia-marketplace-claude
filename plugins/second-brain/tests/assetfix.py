"""Fixtures for the asset import tests: a synthetic okf-bundles checkout and repository cache."""

import json
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

import pytest

NAME = "example-service"
HEAD = "3f9a1c2e4b5d6a7b8c9d0e1f2a3b4c5d6e7f8a9b"
_RUN = (
    "generated:\n  by: docs-writer/claude-opus-5-5\n  at: 2026-11-05T17:32:44Z\n"
    "verified:\n  - by: docs-verifier/claude-opus-5-5\n    at: 2026-11-05T17:34:14Z\n"
)
CATALOG = (
    "apiVersion: backstage.io/v1alpha1\nkind: Component\nmetadata:\n  name: example-service\n"
    "spec:\n  type: service\n  lifecycle: production\n  owner: team-example\n"
)


def _concept(title: str, sibling: str) -> str:
    return f"---\ntitle: {title}\n{_RUN}---\n\n# {title}\n\nSee [{sibling}]({sibling}.md).\n"


FILES = {
    "overview.md": "# Example service\n\nHandles orders.\n",
    "index.md": "# Index\n\n* [Sync](sync/index.md)\n* [API](api/index.md)\n",
    "log.md": "## 2026-12-14\n\n* bootstrap\n",
    "sync/index.md": _concept("Sync", "order-events"),
    "sync/order-events.md": _concept("Order events", "index"),
    "api/index.md": _concept("API", "get-order"),
    "api/get-order.md": _concept("Get order", "index"),
    ".okf-docs/source.json": json.dumps({"url": f"https://github.com/example-org/{NAME}"}),
    ".okf-docs/status.json": json.dumps(
        {"mode": "bootstrap", "outcome": "succeeded", "head": HEAD, "end": "2026-12-14T17:32:44Z"}
    ),
    ".okf-docs/gaps.json": "[]",
    ".okf-docs/drift.json": json.dumps({"findings": []}),
    ".okf-docs/folders.json": json.dumps({"folders": ["sync", "api"]}),
    ".okf-docs/state/last-run.json": json.dumps({"step": "done"}),
}


@dataclass
class OkfFix:
    checkout: Path
    cache: Path
    bundle: Path

    def read(self, rel: str) -> str:
        return (self.bundle / rel).read_text(encoding="utf-8")

    def edit(self, rel: str, text: str) -> None:
        path = self.bundle / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def status(self, **fields: object) -> None:
        path = self.bundle / ".okf-docs" / "status.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data.update(fields)
        path.write_text(json.dumps(data), encoding="utf-8")

    def add_bundle(self, name: str, head: str = "c" * 40) -> Path:
        """A second bundle in the checkout: a copy of the example bundle with its own source url and head."""
        folder = self.checkout / "docs" / "bundles" / name
        shutil.copytree(self.bundle, folder)
        (folder / ".okf-docs" / "source.json").write_text(
            json.dumps({"url": f"https://github.com/example-org/{name}"}), encoding="utf-8"
        )
        status = folder / ".okf-docs" / "status.json"
        data = json.loads(status.read_text(encoding="utf-8"))
        data["head"] = head
        status.write_text(json.dumps(data), encoding="utf-8")
        return folder


def write_hand_page(
    brain: Path,
    rel: str = "assets/example-service.md",
    title: str = "Example Service",
    repo: str = f"https://github.com/example-org/{NAME}",
) -> Path:
    """A valid hand-written asset page citing a raw note it also creates."""
    stem = Path(rel).stem
    note = brain / "raw" / "notes" / f"{stem}.md"
    note.parent.mkdir(parents=True, exist_ok=True)
    note.write_text(f"# {title}\n\n{title} takes orders. Team X owns it.\n", encoding="utf-8")
    page = brain / rel
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_text(
        f"---\ntype: asset\nsubtype: odc-service\ntitle: {title}\ndescription: {title} takes orders.\n"
        f"tags: [odc-service]\nrepo: {repo}\n---\n\n"
        f"{title} takes orders [1].\n\n## Purpose\n\nTakes orders [1].\n\n## Owner\n\n- Team X [1].\n\n"
        f"# Citations\n\n1. [{title} notes](../raw/notes/{stem}.md)\n",
        encoding="utf-8",
    )
    return page


def two_asset_pages(brain: Path) -> None:
    """Valid asset pages `assets/a.md` (title A) and `assets/b.md` (title B)."""
    for stem in ("a", "b"):
        title = stem.upper()
        write_hand_page(brain, f"assets/{stem}.md", title, f"https://github.com/example-org/{stem}")


def set_okf_bundles(brain: Path, checkout: Path) -> None:
    """Point `assets.okf_bundles` in the brain's settings at a checkout, keeping the rest of the file."""
    path = brain / ".okf" / "brain.yaml"
    text = path.read_text(encoding="utf-8")
    new = re.sub(r"^(\s*okf_bundles:).*$", lambda m: f"{m.group(1)} {json.dumps(str(checkout))}", text, flags=re.M)
    assert new != text
    path.write_text(new, encoding="utf-8")


@pytest.fixture
def okf(tmp_path: Path) -> OkfFix:
    checkout, cache = tmp_path / "okf-bundles", tmp_path / "cache"
    fix = OkfFix(checkout, cache, checkout / "docs" / "bundles" / NAME)
    for rel, text in FILES.items():
        fix.edit(rel, text)
    clone = cache / "example-org" / NAME
    clone.mkdir(parents=True)
    (clone / "README.md").write_text("# Example service\n\nHandles orders.\n", encoding="utf-8")
    (clone / "catalog-info.yaml").write_text(CATALOG, encoding="utf-8")
    return fix
