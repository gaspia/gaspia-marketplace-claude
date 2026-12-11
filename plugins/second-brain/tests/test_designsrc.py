import dataclasses
from pathlib import Path

import pytest
from jirafake import FakeFetcher
from okfmig.designsrc import DesignSource, Skipped, sources_of
from okfmig.jira import get_issue

FIX = Path(__file__).parent / "fixtures" / "jira"


class _AnyUrl:
    def __eq__(self, other):
        return isinstance(other, str)

    __hash__ = None


ANY_URL = _AnyUrl()


@pytest.fixture
def fix():
    fetcher = FakeFetcher(FIX)
    return {k: get_issue(fetcher, k) for k in ("HLD-31", "HLD-32", "HLD-33", "HLD-34", "DES-3")}


def issue_with(**kw):
    base = get_issue(FakeFetcher(FIX), "HLD-33")
    return dataclasses.replace(base, **{"key": "X-1", "deliverable": None, "description": None, **kw})


def doc(*paragraphs):
    return {"type": "doc", "version": 1, "content": [{"type": "paragraph", "content": list(p)} for p in paragraphs]}


def text(t, href=None):
    node = {"type": "text", "text": t}
    if href:
        node["marks"] = [{"type": "link", "attrs": {"href": href}}]
    return node


def card(url, kind="inlineCard"):
    return {"type": kind, "attrs": {"url": url}}


WIKI = "https://example.atlassian.net/wiki/spaces/ARCH/pages/{}/T"


def test_sources_of_fixtures(fix):
    assert sources_of(fix["HLD-31"]) == ([DesignSource("confluence", "1000001", ANY_URL)], [])
    assert sources_of(fix["HLD-32"]) == (
        [DesignSource("confluence", "1000002", ANY_URL)],
        [Skipped("HLD-32", "Google Doc")],
    )
    assert sources_of(fix["HLD-33"]) == ([DesignSource("jira", "HLD-33", None)], [])
    assert sources_of(fix["HLD-34"]) == ([], [Skipped("HLD-34", "Google Doc")])
    assert sources_of(fix["DES-3"]) == ([], [])


def test_tiny_deliverable_is_other_link():
    got = sources_of(issue_with(deliverable="https://example.atlassian.net/wiki/x/AbC"))
    assert got == ([], [Skipped("X-1", "other link")])
    assert sources_of(issue_with(deliverable="https://example.com/spec"))[1] == [Skipped("X-1", "other link")]


def test_deliverable_wins_over_description():
    d = doc([card(WIKI.format(2))])
    got = sources_of(issue_with(deliverable=WIKI.format(1), description=d))
    assert got == ([DesignSource("confluence", "1", WIKI.format(1))], [])


def test_description_all_link_forms_deduped_in_order():
    d = doc(
        [text("see "), text("b", WIKI.format(22))],
        [card(WIKI.format(11), "blockCard"), card(WIKI.format(22))],
        [text(f"and {WIKI.format(33)}. Also {WIKI.format(11)}), done")],
        [text("g", "https://docs.google.com/document/d/a"), card("https://docs.google.com/document/d/b")],
    )
    sources, skipped = sources_of(issue_with(description=d))
    assert [s.id for s in sources] == ["22", "11", "33"]
    assert sources[2].url == WIKI.format(33)
    assert skipped == [Skipped("X-1", "Google Doc")]


def test_nested_content_walked():
    d = {
        "type": "doc",
        "content": [
            {
                "type": "bulletList",
                "content": [
                    {"type": "listItem", "content": [{"type": "paragraph", "content": [card(WIKI.format(7))]}]}
                ],
            }
        ],
    }
    assert [s.id for s in sources_of(issue_with(description=d))[0]] == ["7"]


def test_description_without_design_links_is_jira_source():
    d = doc([text("see https://example.com/x")])
    assert sources_of(issue_with(description=d)) == ([DesignSource("jira", "X-1", None)], [])
    assert sources_of(issue_with(description={"type": "doc", "content": []})) == ([], [])


def test_empty_paragraph_description_is_nothing():
    d = {"type": "doc", "version": 1, "content": [{"type": "paragraph"}]}
    assert sources_of(issue_with(description=d)) == ([], [])


def test_malformed_marks_and_attrs_do_not_crash():
    d = doc(
        [{"type": "text", "text": "a", "marks": ["link", None, {"type": "link", "attrs": "x"}]}],
        [{"type": "inlineCard", "attrs": ["not", "a", "dict"]}, card(WIKI.format(5))],
    )
    assert [s.id for s in sources_of(issue_with(description=d))[0]] == ["5"]


def test_tiny_link_in_description_is_other_link():
    d = doc([text("design", "https://example.atlassian.net/wiki/x/AbC")])
    assert sources_of(issue_with(description=d)) == ([], [Skipped("X-1", "other link")])


def test_tiny_link_beside_a_page_link_is_ignored():
    d = doc([text("https://example.atlassian.net/wiki/x/AbC and "), card(WIKI.format(9))])
    assert sources_of(issue_with(description=d)) == ([DesignSource("confluence", "9", WIKI.format(9))], [])
