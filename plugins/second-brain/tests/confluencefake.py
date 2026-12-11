"""Fixture-backed ConfluenceFetcher for tests."""

import json
import shutil
from pathlib import Path

from okfmig.confluence import ConfluenceError

FIXTURES = Path(__file__).parent / "fixtures" / "confluence"


class FakeConfluence:
    def __init__(self, dir: Path = FIXTURES, fail: set[str] = frozenset(), modified: dict[str, str] | None = None):
        self.dir = Path(dir)
        self.fail = set(fail)
        self.modified = dict(modified or {})
        self.calls: list[str] = []

    def get(self, page_id: str, out: Path) -> dict:
        self.calls.append(f"get {page_id}")
        if page_id in self.fail:
            raise ConfluenceError("boom")
        data = json.loads((self.dir / f"{page_id}.json").read_text(encoding="utf-8"))
        src = self.dir / "images" / page_id
        if src.is_dir():
            Path(out).mkdir(parents=True, exist_ok=True)
            for f in sorted(src.iterdir()):
                shutil.copy(f, Path(out) / f.name)
        data["content"] = data.get("content", "").replace("{OUT}", str(out))
        return data

    def last_modified(self, page_id: str) -> str | None:
        self.calls.append(f"modified {page_id}")
        if page_id in self.fail:
            raise ConfluenceError("boom")
        return self.modified.get(page_id)
