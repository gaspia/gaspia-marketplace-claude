import re
from datetime import date

import pytest
from okfmig.assetpage import (
    add_change_entry,
    asset_pages,
    asset_skeleton,
    render_bundle,
    render_used_by,
    resolve_asset,
    set_asset_block,
)
from okfmig.tracking import TrackError

HAND = (
    "---\ntype: asset\nsubtype: odc-service\ntitle: Example Service\naliases: [ES]\n"
    "repo: https://github.com/example-org/example-service\n---\n\n"
    "Intro [1].\n\n## Purpose\n\nDoes things [1].\n\n## Owner\n\n- Team X [1].\n\n# Citations\n\n1. [R](../raw/r.md)\n"
)


def test_blocks_go_above_citations_and_keep_hand_text():
    body = add_change_entry(HAND, "- 2026-12-15: first imported, code 3f9a1c2.")
    body = set_asset_block(body, "Bundle", "bundle", "B.\n")
    assert body.index("## Owner") < body.index("## Changes") < body.index("## Bundle") < body.index("# Citations")
    assert body.count("Does things [1].") == 1
    assert HAND.split("---\n", 2)[2].split("# Citations", maxsplit=1)[0].strip() in body
    assert body.endswith("# Citations\n\n1. [R](../raw/r.md)\n")


def test_only_inserted_bytes_differ_from_hand_page():
    body = set_asset_block(add_change_entry(HAND, "- a."), "Bundle", "bundle", "B.\n")
    cut = HAND.index("# Citations")
    assert body.startswith(HAND[:cut]) and body.endswith(HAND[cut:])


def test_blocks_go_at_end_without_citations():
    page = "---\ntype: asset\n---\n\n## Owner\n\n- Team X.\n"
    body = set_asset_block(add_change_entry(page, "- a."), "Bundle", "bundle", "B.\n")
    assert body.startswith(page) and body.index("## Changes") < body.index("## Bundle")


def test_change_entry_goes_on_top():
    body = add_change_entry(add_change_entry(HAND, "- a."), "- b.")
    assert body.index("- b.") < body.index("- a.")
    assert body.count("## Changes") == 1


def test_change_entry_into_empty_existing_section():
    body = add_change_entry("## Changes\n\n## Owner\n\nX.\n", "- a.")
    assert body == "## Changes\n\n- a.\n\n## Owner\n\nX.\n"


def test_used_by_sits_between_changes_and_bundle():
    body = set_asset_block(
        add_change_entry(set_asset_block(HAND, "Bundle", "bundle", "B.\n"), "- a."),
        "Used by",
        "used-by",
        "- [X](x.md)\n",
    )
    assert body.index("## Changes") < body.index("## Used by") < body.index("## Bundle")
    assert "## Used by" not in set_asset_block(body, "Used by", "used-by", "")


def test_block_is_replaced_in_place():
    once = set_asset_block(HAND, "Bundle", "bundle", "B.\n")
    twice = set_asset_block(once, "Bundle", "bundle", "C.\n")
    assert "C." in twice and "B." not in twice and twice.count("## Bundle") == 1
    assert set_asset_block(HAND, "Used by", "used-by", "") == HAND


@pytest.mark.parametrize(
    "ref",
    [
        "ES",
        "example service",
        "example-service",
        "assets/example-service.md",
        "https://github.com/example-org/example-service",
        "https://github.com/Example-Org/example-service.git/",
    ],
)
def test_resolve_asset(tmp_path, ref):
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "example-service.md").write_text(HAND, encoding="utf-8")
    assert resolve_asset(tmp_path, ref).path == "assets/example-service.md"


def test_resolve_asset_misses_and_ambiguity(tmp_path):
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "example-service.md").write_text(HAND, encoding="utf-8")
    (tmp_path / "assets" / "other.md").write_text(
        HAND.replace("title: Example Service", "title: Other"), encoding="utf-8"
    )
    (tmp_path / "assets" / "note.md").write_text("---\ntype: project\ntitle: P\n---\n", encoding="utf-8")
    assert [p.path for p in asset_pages(tmp_path)] == ["assets/example-service.md", "assets/other.md"]
    assert resolve_asset(tmp_path, "nothing") is None
    with pytest.raises(TrackError, match="matches several asset pages"):
        resolve_asset(tmp_path, "ES")


def test_asset_skeleton_round_trips(tmp_path):
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "x.md").write_text(asset_skeleton("Example: Service"), encoding="utf-8")
    page = asset_pages(tmp_path)[0]
    assert page.title == "Example: Service" and page.meta["type"] == "asset"


def test_render_bundle_leaves_out_zero_counts():
    text = render_bundle(
        name="example-service",
        snapshot_dir="raw/okf-bundles/example-service/2026-12-15",
        page_path="assets/example-service.md",
        code_url="https://github.com/example-org/example-service",
        head="3f9a1c2e" + "0" * 32,
        verified="2026-12-14T17:32:44Z",
        synced=date(2026, 12, 15),
        gaps=0,
        drift=2,
    )
    assert "../raw/okf-bundles/example-service/2026-12-15/index.md" in text and "code at 3f9a1c2" in text
    assert "../raw/okf-bundles/example-service/2026-12-15/overview.md" in text
    assert "Gaps" not in text and "Drift: 2" in text


def test_render_used_by_sorts_by_title():
    assert render_used_by([("Zed", "z.md"), ("alpha", "a.md")]) == "- [alpha](a.md)\n- [Zed](z.md)\n"


def _bundle_text(code_url: str) -> str:
    return render_bundle(
        name="example-service",
        snapshot_dir="raw/okf-bundles/example-service/2026-12-15",
        page_path="assets/example-service.md",
        code_url=code_url,
        head="3f9a1c2e" + "0" * 32,
        verified="2026-12-14T17:32:44Z",
        synced=date(2026, 12, 15),
        gaps=0,
        drift=0,
    )


def test_render_bundle_links_a_github_repo():
    text = _bundle_text("https://github.com/example-org/example-service.git")
    assert "of [example-org/example-service](https://github.com/example-org/example-service)," in text


@pytest.mark.parametrize("url", ["javascript:alert(1)", "https://github.com/../..", "https://github.com/a/b) [x](y"])
def test_render_bundle_shows_other_urls_as_plain_text(url):
    text = _bundle_text(url)
    assert f"]({url}" not in text and len(re.findall(r"(?<!\\)\]\(", text)) == 2
