"""Fixture-backed Fetcher for tests. Search fixtures carry a `Type` field (absent in real koda output)."""

import json
import re
import shutil
from pathlib import Path

from okfmig.jira import JiraError

_PARENT = re.compile(r"^parent = (\S+)")
_TYPE = re.compile(r'issuetype = "([^"]+)"')


class FakeFetcher:
    def __init__(self, dir: Path, fail: set[str] = frozenset()):
        self.dir = Path(dir)
        self.fail = set(fail)
        self.calls: list[str] = []

    def view(self, key: str) -> dict:
        self.calls.append(f"view {key}")
        if key in self.fail:
            raise JiraError("boom")
        return json.loads((self.dir / f"{key}.json").read_text(encoding="utf-8"))

    def search(self, jql: str) -> dict:
        self.calls.append(f"search {jql}")
        match = _PARENT.match(jql)
        if not match:
            raise JiraError(f"unsupported JQL in fake: {jql}")
        key = match.group(1)
        if key in self.fail:
            raise JiraError("boom")
        data = json.loads((self.dir / f"search-{key}.json").read_text(encoding="utf-8"))
        wanted = _TYPE.search(jql)
        if wanted:
            data["Issues"] = [i for i in data["Issues"] if i.get("Type") == wanted.group(1)]
        return data

    def download_attachments(self, key: str, out: Path) -> None:
        self.calls.append(f"attachments {key}")
        if key in self.fail:
            raise JiraError("boom")
        src = self.dir / "attachments" / key
        if src.is_dir():
            for f in sorted(src.iterdir()):
                shutil.copy(f, Path(out) / f.name)
