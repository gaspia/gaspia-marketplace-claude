from datetime import date

from okfmig.designpage import (
    design_skeleton,
    render_extracted,
    render_related,
    render_source,
    set_block,
)
from okfmig.trackpage import frame_headings_present, replace_block

TODAY = date(2026, 12, 9)
U = "https://example.atlassian.net/wiki/spaces/ARCH/pages/1000001/Status+Rollup+AD"
SNAP = "../raw/confluence/1000001/2026-12-09.md"
OWNER = ("XY-M1.2.1 Example Milestone", "../milestones/m.md")


def source(**kw):
    args = dict(
        kind="confluence",
        url=U,
        version=17,
        last_modified=None,
        asof=TODAY,
        snapshot_href=SNAP,
        owners=[OWNER],
        hlds=[("HLD-31", None, "In Review")],
        unlinked=False,
    )
    args.update(kw)
    return render_source(**args)


def test_skeleton_first_seen():
    text = design_skeleton(date(2026, 11, 28), 14)
    assert "## Changes\n\n- 2026-11-28: first seen, v14.\n" in text and "okf-track:source" in text
    assert "okf-track:related" not in text and "okf-track:extracted" not in text
    assert frame_headings_present(text, "design") == []
    assert "first seen.\n" in design_skeleton(TODAY, None)
    with_related = replace_block(text, "design", "Related designs", "related", "Related: x\n")
    assert text.index("okf-track:source") < with_related.index("okf-track:related")


def test_source_without_last_modified():
    text = source()
    assert text.startswith(f"[Confluence]({U}) v17 (as of 2026-12-09")
    assert "last modified" not in text and "HLD: HLD-31, In Review." in text
    assert "Tracked by: [XY-M1.2.1 Example Milestone](../milestones/m.md)." in text


def test_source_with_last_modified_and_links():
    text = source(
        last_modified="2026-12-08", hlds=[("ABC-31", "https://example.atlassian.net/browse/ABC-31", "In Review")]
    )
    assert f"v17, last modified 2026-12-08 (as of 2026-12-09, [copy]({SNAP}))." in text
    assert "HLD: [ABC-31](https://example.atlassian.net/browse/ABC-31), In Review." in text


def test_source_jira_and_empty_lists():
    text = source(kind="jira", url=None, version=None, owners=[])
    assert "Confluence" not in text and "Tracked by" not in text and "HLD-31" in text
    assert "HLD:" not in source(hlds=[])


def test_unlinked_line():
    assert source(unlinked=True).startswith("No longer linked from any tracked milestone (as of 2026-12-09).")


def test_related_and_extracted():
    assert render_related(None, [], []) == ""
    out = render_related(("P", "p.md", False), [("C", "c.md", True)], [("R", "r.md", False)])
    assert out == "Part of: [P](p.md)\nParts: [C](c.md) (inferred)\nRelated: [R](r.md)\n"
    ex = render_extracted([("A", "a.md", False), ("B", "b.md", True)], TODAY, 3)
    assert ex == "- [A](a.md)\n- [B](b.md) (superseded)\n\nLast extracted 2026-12-09, from v3.\n"
    assert render_extracted([], TODAY, None).endswith("from the Jira description.\n")


def test_set_block_removes_empty_related():
    body = set_block(design_skeleton(TODAY, 1), "Related designs", "related", "Related: [B](b.md)\n")
    assert "okf-track:related" in body
    gone = set_block(body, "Related designs", "related", "")
    assert "okf-track:related" not in gone and "## Related designs" not in gone
    assert gone == design_skeleton(TODAY, 1)
    assert set_block(gone, "Related designs", "related", "") == gone


def test_titles_are_made_safe():
    out = render_related(("A <!-- x", "a.md", False), [], [])
    assert "<!--" not in out
