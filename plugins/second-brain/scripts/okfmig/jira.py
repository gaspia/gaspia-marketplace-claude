"""Read-only Jira access through the koda CLI."""

import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

VIEW_FIELDS = (
    "summary,issuetype,status,parent,project,assignee,duedate,updated,description,customfield_15370,customfield_15827"
)
SEARCH_LIMIT = 200
_TEAM_FIELD = "customfield_15370"
_DELIVERABLE_FIELD = "customfield_15827"
_URL = re.compile(r"https?://[^\s\"'<>\\]+")
_BASE = ["koda", "tool", "jira", "workitem"]


class JiraError(Exception):
    pass


@dataclass(frozen=True)
class Issue:
    key: str
    summary: str
    issuetype: str
    status: str
    project_key: str
    project_name: str
    assignee: str | None
    teams: tuple[str, ...]
    parent_key: str | None
    description: dict | None
    updated: str | None
    duedate: str | None
    raw: dict
    deliverable: str | None = None


@dataclass(frozen=True)
class ChildRef:
    key: str
    summary: str
    status: str
    assignee: str | None


class Fetcher(Protocol):
    def view(self, key: str) -> dict: ...

    def search(self, jql: str) -> dict: ...

    def download_attachments(self, key: str, out: Path) -> None: ...


class KodaFetcher:
    def view(self, key: str) -> dict:
        return self._run(["view", key, "--fields", VIEW_FIELDS, "--json"])

    def search(self, jql: str) -> dict:
        return self._run(["search", jql, "--limit", str(SEARCH_LIMIT), "--json"])

    def download_attachments(self, key: str, out: Path) -> None:
        self._exec(["attachment", "download", key, "--out", str(out)])

    @classmethod
    def _run(cls, args: list[str]) -> dict:
        stdout = cls._exec(args)
        try:
            return json.loads(stdout)
        except json.JSONDecodeError:
            raise JiraError("invalid JSON from koda") from None

    @staticmethod
    def _exec(args: list[str]) -> str:
        try:
            result = subprocess.run([*_BASE, *args], check=False, capture_output=True, text=True)
        except FileNotFoundError:
            raise JiraError("koda not found on PATH") from None
        if result.returncode != 0:
            lines = (result.stderr or "").strip().splitlines()
            raise JiraError(lines[0] if lines else f"koda exited with code {result.returncode}")
        return result.stdout


def trim_url(url: str) -> str:
    """Strip trailing punctuation that is not part of a URL."""
    while url:
        if url[-1] in ".,;:!?" or (url[-1] == ")" and url.count(")") > url.count("(")):
            url = url[:-1]
        else:
            break
    return url


def urls_in(text: str) -> list[str]:
    """All http(s) URLs in text, in order, trimmed of trailing punctuation."""
    return [u for u in (trim_url(m.group(0)) for m in _URL.finditer(text)) if u]


def first_url(text: str) -> str | None:
    """First http(s) URL in text (or in the JSON form of a non-string value), trimmed of trailing punctuation."""
    if not isinstance(text, str):
        text = json.dumps(text)
    found = urls_in(text)
    return found[0] if found else None


def parse_issue(raw: dict) -> Issue:
    fields = raw.get("fields") or {}
    project = fields.get("project") or {}
    parent = fields.get("parent") or {}
    assignee = fields.get("assignee") or {}
    teams = tuple(o["value"] for o in (fields.get(_TEAM_FIELD) or []) if o.get("value"))
    return Issue(
        key=raw["key"],
        summary=fields.get("summary") or "",
        issuetype=(fields.get("issuetype") or {}).get("name") or "",
        status=(fields.get("status") or {}).get("name") or "",
        project_key=project.get("key") or "",
        project_name=project.get("name") or "",
        assignee=assignee.get("displayName") or None,
        teams=teams,
        parent_key=parent.get("key") or None,
        description=fields.get("description") or None,
        updated=fields.get("updated"),
        duedate=fields.get("duedate"),
        raw=raw,
        deliverable=first_url(fields.get(_DELIVERABLE_FIELD)) if fields.get(_DELIVERABLE_FIELD) else None,
    )


def get_issue(fetcher: Fetcher, key: str) -> Issue:
    return parse_issue(fetcher.view(key))


def children(fetcher: Fetcher, key: str, issuetype: str | None = None) -> tuple[list[ChildRef], bool]:
    jql = f"parent = {key}"
    if issuetype:
        jql += f' AND issuetype = "{issuetype}"'
    data = fetcher.search(jql)
    refs = [
        ChildRef(i["Key"], i.get("Summary") or "", i.get("Status") or "", i.get("Assignee") or None)
        for i in data.get("Issues") or []
    ]
    return refs, not data.get("IsLast", True)
