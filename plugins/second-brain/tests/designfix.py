"""Shared fixtures and helpers for the design tracking tests."""

import json
import shutil
from datetime import date
from pathlib import Path

import pytest
from confluencefake import FakeConfluence
from jirafake import FakeFetcher
from okfmig.brain import BrainSettings, init_brain
from okfmig.frontmatter import parse
from okfmig.tracking import TrackOptions, track

FIX = Path(__file__).parent / "fixtures"
TODAY = date(2026, 11, 20)
NEXT = date(2026, 11, 21)
LATER = date(2026, 11, 22)
SETTINGS = BrainSettings(tracking_teams=("Team X",))
MS = "milestones/xy-m1-2-1-example-milestone.md"
AD = "designs/status-rollup-ad.md"
AD2 = "designs/rollup-storage-ad.md"
JD = "designs/milestone-flow-diagram.md"
URL_1 = "https://example.atlassian.net/wiki/spaces/ARCH/pages/1000001/Status+Rollup+AD"


@pytest.fixture
def brain(tmp_path: Path) -> Path:
    root = tmp_path / "brain"
    init_brain(root)
    return root


@pytest.fixture
def fix(tmp_path: Path) -> Path:
    return Path(shutil.copytree(FIX / "jira", tmp_path / "jira"))


@pytest.fixture
def conf(tmp_path: Path) -> FakeConfluence:
    return FakeConfluence(
        shutil.copytree(FIX / "confluence", tmp_path / "confluence"), modified={"1000001": "2026-11-19"}
    )


@pytest.fixture
def conf_failing(tmp_path: Path) -> FakeConfluence:
    return FakeConfluence(shutil.copytree(FIX / "confluence", tmp_path / "confluence"), fail={"1000001"})


def run(brain: Path, ref: str | None, fix: Path, today: date = TODAY, *, confluence=None, **kw: object):
    fetcher = FakeFetcher(fix)
    result = track(brain, ref, fetcher, SETTINGS, today, TrackOptions(**kw), confluence=confluence)
    return result, fetcher


def meta(brain: Path, rel: str) -> dict:
    return parse((brain / rel).read_text(encoding="utf-8")).data


def read(brain: Path, rel: str) -> str:
    return (brain / rel).read_text(encoding="utf-8")


def edit_page(conf: FakeConfluence, page_id: str, **changes: object) -> None:
    path = conf.dir / f"{page_id}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data.update(changes)
    path.write_text(json.dumps(data), encoding="utf-8")


def point_hld_at(fix: Path, key: str, page_id: str) -> None:
    path = fix / f"{key}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["fields"]["customfield_15827"] = f"https://example.atlassian.net/wiki/spaces/ARCH/pages/{page_id}/X"
    path.write_text(json.dumps(data), encoding="utf-8")


def drop_child(fix: Path, vm: str, key: str) -> None:
    path = fix / f"search-{vm}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["Issues"] = [i for i in data["Issues"] if i["Key"] != key]
    path.write_text(json.dumps(data), encoding="utf-8")
