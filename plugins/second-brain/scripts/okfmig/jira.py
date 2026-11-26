"""Read-only Jira access through the koda CLI."""

import json
import subprocess
from dataclasses import dataclass
from typing import Protocol

VIEW_FIELDS = "summary,issuetype,status,parent,project,assignee,duedate,updated,description,customfield_15370"
SEARCH_LIMIT = 200
_TEAM_FIELD = "customfield_15370"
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


@dataclass(frozen=True)
class ChildRef:
    key: str
    summary: str
    status: str
    assignee: str | None


class Fetcher(Protocol):
    def view(self, key: str) -> dict: ...

    def search(self, jql: str) -> dict: ...


class KodaFetcher:
    def view(self, key: str) -> dict:
        return self._run(["view", key, "--fields", VIEW_FIELDS, "--json"])

    def search(self, jql: str) -> dict:
        return self._run(["search", jql, "--limit", str(SEARCH_LIMIT), "--json"])

    @staticmethod
    def _run(args: list[str]) -> dict:
        try:
            result = subprocess.run([*_BASE, *args], check=False, capture_output=True, text=True)
        except FileNotFoundError:
            raise JiraError("koda not found on PATH") from None
        if result.returncode != 0:
            lines = (result.stderr or "").strip().splitlines()
            raise JiraError(lines[0] if lines else f"koda exited with code {result.returncode}")
        try:
            return json.loads(result.stdout)
        except json.JSONDecodeError:
            raise JiraError("invalid JSON from koda") from None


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
