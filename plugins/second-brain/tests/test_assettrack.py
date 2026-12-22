import json
import re
from datetime import date
from pathlib import Path

import pytest
from assetfix import HEAD, two_asset_pages, write_hand_page
from okfmig.assetpage import asset_pages
from okfmig.assettrack import AssetOptions, mark_asset_framed, relate_assets, run_assets
from okfmig.brain import BrainSettings
from okfmig.bundle import latest_bundle_snapshot
from okfmig.frontmatter import parse
from okfmig.tracking import TrackError

D15, D16 = date(2026, 12, 15), date(2026, 12, 16)
PAGE = "assets/example-service.md"


@pytest.fixture
def settings(okf) -> BrainSettings:
    return BrainSettings(assets_okf_bundles=str(okf.checkout))


@pytest.fixture
def hand(brain: Path) -> Path:
    return write_hand_page(brain)


def _import(brain, okf, settings, ref="example-service", today=D15, **kw):
    return run_assets(brain, ref, settings, today, AssetOptions(**{"bundle": "example-service", **kw}), okf.cache)


def _refresh(brain, okf, settings, today=D16):
    return run_assets(brain, None, settings, today, AssetOptions(), okf.cache)


def _meta(brain: Path, rel: str = PAGE) -> dict:
    return parse((brain / rel).read_text(encoding="utf-8")).data


def _log(brain: Path) -> str:
    return (brain / "log.md").read_text(encoding="utf-8")


def test_first_import(brain, okf, settings, hand):
    r = _import(brain, okf, settings)
    page = (brain / PAGE).read_text()
    assert r.lines == [f"imported {PAGE}"] and r.needs_summary == [PAGE]
    assert r.needs_change == [] and "- 2026-12-15: first imported, code 3f9a1c2." in page
    assert "okf_bundle: example-service" in page
    assert (brain / "raw/okf-bundles/example-service/2026-12-15/overview.md").is_file()


def test_first_import_frontmatter_and_bundle_block(brain, okf, settings, hand):
    _import(brain, okf, settings)
    meta = _meta(brain)
    snap = "../raw/okf-bundles/example-service/2026-12-15"
    assert meta["bundle_snapshot"] == f"{snap}/overview.md"
    assert meta["code_url"] == "https://github.com/example-org/example-service"
    assert meta["code_commit"] == HEAD and meta["bundle_verified"] == "2026-12-14T17:32:44Z"
    assert str(meta["bundle_synced"]) == "2026-12-15"
    assert meta["changes_sha256"] == meta["content_sha256"] and meta["changes_commit"] == HEAD
    assert meta["changes_snapshot"] == f"{snap}/"
    assert {"resource": f"{snap}/overview.md", "title": "example-service OKF bundle 2026-12-15"} in meta["sources"]
    text = (brain / PAGE).read_text()
    assert text.index("## Changes") < text.index("## Bundle") < text.index("# Citations")
    assert f"[overview]({snap}/overview.md)" in text
    assert "* **Asset**: 1 changed, 0 unchanged" in _log(brain)


def test_refresh_unchanged_advances_commit_only(brain, okf, settings, hand):
    _import(brain, okf, settings)
    okf.status(head="b" * 40)
    r = _refresh(brain, okf, settings)
    assert r.lines == [f"unchanged {PAGE}"]
    assert "code_commit: " + "b" * 40 in (brain / PAGE).read_text()
    assert latest_bundle_snapshot(brain, "example-service").endswith("2026-12-15")
    assert r.needs_change == [] and "code bbbbbbb" not in _log(brain)


def test_refresh_with_changes_snapshots_and_logs(brain, okf, settings, hand):
    _import(brain, okf, settings)
    okf.edit("api/get-order.md", okf.read("api/get-order.md") + "\nOne.\n")
    okf.status(head="b" * 40)
    r = _refresh(brain, okf, settings)
    meta = _meta(brain)
    assert r.lines == [f"updated {PAGE}"]
    assert meta["bundle_snapshot"] == "../raw/okf-bundles/example-service/2026-12-16/overview.md"
    assert meta["changes_snapshot"] == "../raw/okf-bundles/example-service/2026-12-15/"
    assert [s["title"] for s in meta["sources"]] == [
        "example-service OKF bundle 2026-12-15",
        "example-service OKF bundle 2026-12-16",
    ]
    assert r.needs_change == [
        f"{PAGE} raw/okf-bundles/example-service/2026-12-15 raw/okf-bundles/example-service/2026-12-16 "
        "3f9a1c2 -> bbbbbbb"
    ]
    log = _log(brain)
    assert "* **Asset**: 1 changed, 0 unchanged" in log
    assert "* **Asset**: example-service: code 3f9a1c2 -> bbbbbbb" in log


def test_two_unprocessed_changes_diff_from_baseline(brain, okf, settings, hand):
    _import(brain, okf, settings)
    okf.edit("api/get-order.md", okf.read("api/get-order.md") + "\nOne.\n")
    _refresh(brain, okf, settings)
    okf.edit("api/get-order.md", okf.read("api/get-order.md") + "\nTwo.\n")
    r = _refresh(brain, okf, settings)
    assert (brain / "raw/okf-bundles/example-service/2026-12-16-2/overview.md").is_file()
    assert r.needs_change == [
        f"{PAGE} raw/okf-bundles/example-service/2026-12-15 raw/okf-bundles/example-service/2026-12-16-2 "
        "3f9a1c2 -> 3f9a1c2"
    ]


def test_import_reuses_identical_latest_snapshot(brain, okf, settings, hand):
    _import(brain, okf, settings)
    okf.add_bundle("other-service")
    run_assets(brain, "example-service", settings, D15, AssetOptions(bundle="other-service"), okf.cache)
    write_hand_page(brain, "assets/twin.md", title="Twin")
    run_assets(brain, "Twin", settings, D16, AssetOptions(bundle="example-service"), okf.cache)
    assert _meta(brain, "assets/twin.md")["bundle_snapshot"].endswith("2026-12-15/overview.md")
    assert not (brain / "raw/okf-bundles/example-service/2026-12-16").exists()


def test_creates_missing_page(brain, okf, settings):
    (brain / "projects").mkdir(exist_ok=True)
    (brain / "projects/example-service.md").write_text("---\ntype: project\ntitle: Example Service\n---\n")
    r = _import(brain, okf, settings, ref="Example Service")
    assert r.lines == [f"created {PAGE}", f"imported {PAGE}"] and r.adopt_needed == []
    assert r.needs_catalog == [
        f"{PAGE} raw/github/example-org/example-service/2026-12-15/README.md "
        "raw/github/example-org/example-service/2026-12-15/catalog-info.yaml"
    ]
    meta = _meta(brain)
    assert meta["type"] == "asset" and meta["title"] == "Example Service"
    assert meta["repo"] == "https://github.com/example-org/example-service"
    resources = [s["resource"] for s in meta["sources"]]
    assert resources[:2] == [
        "../raw/github/example-org/example-service/2026-12-15/README.md",
        "../raw/github/example-org/example-service/2026-12-15/catalog-info.yaml",
    ]
    assert "first imported, code 3f9a1c2." in (brain / PAGE).read_text()
    assert "example-service.md" in (brain / "assets/index.md").read_text()
    assert "* **Asset**: 1 changed, 0 unchanged, 1 created" in _log(brain)


def test_create_warns_on_missing_catalog_file(brain, okf, settings):
    (okf.cache / "example-org/example-service/catalog-info.yaml").unlink()
    r = _import(brain, okf, settings)
    assert r.needs_catalog == [f"{PAGE} raw/github/example-org/example-service/2026-12-15/README.md none"]
    assert any(w.startswith(f"{PAGE}: no catalog-info.yaml in ") for w in r.warnings)


def test_repo_match_asks_to_adopt(brain, okf, settings):
    write_hand_page(brain, "assets/es.md", title="ES service")
    r = _import(brain, okf, settings, ref="Order Thing")
    assert r.adopt_needed == [("assets/es.md", "ES service", 1.0)]
    assert not (brain / "assets/order-thing.md").exists()
    assert not (brain / "raw/okf-bundles").exists() and not (brain / "raw/github").exists()


def test_adopt_links_the_named_page(brain, okf, settings):
    write_hand_page(brain, "assets/es.md", title="ES service")
    r = _import(brain, okf, settings, ref="Order Thing", adopt="assets/es.md")
    assert r.lines == ["imported assets/es.md"] and r.adopt_needed == []
    assert _meta(brain, "assets/es.md")["okf_bundle"] == "example-service"


def test_create_skips_the_candidates(brain, okf, settings):
    write_hand_page(brain, "assets/es.md", title="ES service")
    r = _import(brain, okf, settings, ref="Order Thing", create=True)
    assert r.lines[0] == "created assets/order-thing.md"
    assert _meta(brain, "assets/order-thing.md")["okf_bundle"] == "example-service"


def test_create_refuses_to_overwrite_unreadable_page(brain, okf, settings):
    (brain / "assets").mkdir(exist_ok=True)
    (brain / PAGE).write_text("---\ntype: [unclosed\n---\n")
    with pytest.raises(TrackError, match=re.escape(f"{PAGE} exists but is not a readable asset page")):
        _import(brain, okf, settings)
    assert (brain / PAGE).read_text() == "---\ntype: [unclosed\n---\n"


def test_rebind_resets_baseline(brain, okf, settings, hand):
    okf.add_bundle("other-service", head="c" * 40)
    _import(brain, okf, settings)
    r = run_assets(brain, "example-service", settings, D16, AssetOptions(bundle="other-service"), okf.cache)
    text = (brain / PAGE).read_text()
    meta = _meta(brain)
    assert r.lines == [f"imported {PAGE}"] and r.needs_change == [] and r.needs_summary == [PAGE]
    assert "- 2026-12-16: now imported from bundle other-service, code ccccccc." in text
    assert text.index("now imported") < text.index("first imported")
    assert meta["okf_bundle"] == "other-service" and meta["changes_commit"] == "c" * 40
    assert meta["changes_snapshot"] == "../raw/okf-bundles/other-service/2026-12-16/"
    assert (brain / "raw/okf-bundles/example-service/2026-12-15").is_dir()
    assert r.warnings == [
        f"{PAGE}: bundle documents https://github.com/example-org/other-service, "
        "page repo is https://github.com/example-org/example-service"
    ]


def test_failed_bundle_leaves_page(brain, okf, settings, hand):
    okf.status(outcome="failed")
    before = (brain / PAGE).read_bytes()
    r = _import(brain, okf, settings)
    assert r.failed and r.failed[0].startswith(f"{PAGE}: bundle example-service last docs run did not succeed")
    assert (brain / PAGE).read_bytes() == before
    assert "* **Asset**: 0 changed, 0 unchanged, 1 failed" in _log(brain)


def test_failure_on_one_page_does_not_stop_others(brain, okf, settings, hand):
    okf.add_bundle("other-service")
    write_hand_page(brain, "assets/other.md", title="Other", repo="https://github.com/example-org/other-service")
    _import(brain, okf, settings)
    run_assets(brain, "Other", settings, D15, AssetOptions(bundle="other-service"), okf.cache)
    okf.status(outcome="failed")
    r = _refresh(brain, okf, settings)
    assert r.lines == ["unchanged assets/other.md"] and len(r.failed) == 1
    assert r.failed[0].startswith(f"{PAGE}: ")


def test_unset_setting_refused(brain, okf):
    with pytest.raises(TrackError, match=r"assets\.okf_bundles is not set"):
        run_assets(brain, "example-service", BrainSettings(), D15, AssetOptions(bundle="example-service"), okf.cache)


def test_refresh_with_nothing_linked_needs_no_setting(brain, okf, hand):
    r = run_assets(brain, None, BrainSettings(), D15, AssetOptions(), okf.cache)
    assert r.lines == [] and not (brain / "log.md").exists()


@pytest.mark.parametrize(
    ("ref", "options", "message"),
    [
        ("nothing-here", AssetOptions(), "no asset page matches nothing-here"),
        (None, AssetOptions(bundle="example-service"), "--bundle needs an asset ref"),
        ("x", AssetOptions(bundle="example-service", adopt="projects/p.md"), "projects/p.md is not an asset page"),
    ],
)
def test_refusals(brain, okf, settings, ref, options, message):  # noqa: PLR0913, PLR0917
    with pytest.raises(TrackError, match=message):
        run_assets(brain, ref, settings, D15, options, okf.cache)


def test_framed_moves_baseline(brain, okf, settings, hand):
    _import(brain, okf, settings)
    okf.edit("sync/order-events.md", "---\ntitle: Order events\n---\n\n# Order events\n\nChanged text.\n")
    result = _refresh(brain, okf, settings)
    assert result.needs_summary == [PAGE] and len(result.needs_change) == 1
    assert mark_asset_framed(brain, "example-service") == PAGE
    meta = _meta(brain)
    assert meta["changes_snapshot"] == "../raw/okf-bundles/example-service/2026-12-16/"
    assert meta["changes_snapshot"] == meta["bundle_snapshot"].removesuffix("overview.md")
    assert meta["changes_commit"] == meta["code_commit"]
    result = _refresh(brain, okf, settings, D16)
    assert result.needs_summary == result.needs_change == []


def test_framed_needs_content_sha(brain, hand):
    with pytest.raises(TrackError, match="has no content_sha256; run asset first"):
        mark_asset_framed(brain, "example-service")


def test_asset_page_reads_okf_bundle(brain, okf, settings, hand):
    _import(brain, okf, settings)
    assert asset_pages(brain)[0].bundle == _meta(brain)["okf_bundle"] == "example-service"


def test_relate_writes_both_sides(brain):
    two_asset_pages(brain)
    assert relate_assets(brain, "a", "b", "depends_on", True) == ["assets/a.md", "assets/b.md"]
    assert "depends_on:\n- b.md" in (brain / "assets/a.md").read_text()
    assert "## Used by" in (b := (brain / "assets/b.md").read_text()) and "[A](a.md)" in b
    assert _meta(brain, "assets/a.md")["depends_on_inferred"] == ["b.md"]


def test_undepend_removes_used_by(brain):
    two_asset_pages(brain)
    relate_assets(brain, "a", "b", "depends_on", True)
    relate_assets(brain, "a", "b", "undepend", True)
    assert "## Used by" not in (brain / "assets/b.md").read_text()
    assert "depends_on" not in _meta(brain, "assets/a.md")


def test_pinned_pair_refuses_inference(brain):
    two_asset_pages(brain)
    relate_assets(brain, "a", "b", "undepend", False)
    with pytest.raises(TrackError, match="by hand"):
        relate_assets(brain, "a", "b", "depends_on", True)


def test_relate_refusals(brain):
    two_asset_pages(brain)
    with pytest.raises(TrackError, match="itself"):
        relate_assets(brain, "a", "a", "depends_on", False)
    with pytest.raises(TrackError, match="not an asset page"):
        relate_assets(brain, "a", "nothing", "depends_on", False)


@pytest.mark.parametrize("name", ["../bundles/example-service", "a/b"])
def test_bundle_name_with_path_parts_refused(brain, okf, settings, hand, name):
    with pytest.raises(TrackError, match="is not a plain folder name"):
        _import(brain, okf, settings, bundle=name)
    assert not (brain / "raw/okf-bundles").exists() and not (brain / "raw/bundles").exists()


def _files(root: Path) -> set[str]:
    return {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}


def test_bad_source_url_writes_nothing_outside_raw(brain, okf, settings, tmp_path):
    okf.edit(".okf-docs/source.json", json.dumps({"url": "https://github.com/../.."}))
    cache = tmp_path / "deep" / "cache"
    cache.mkdir(parents=True)
    (tmp_path / "README.md").write_text("# Planted\n", encoding="utf-8")
    before = _files(brain)
    r = run_assets(brain, "Order Thing", settings, D15, AssetOptions(bundle="example-service", create=True), cache)
    new = _files(brain) - before
    assert new and all(f.startswith(("raw/okf-bundles/", "assets/")) or f == "log.md" for f in new)
    assert "assets/order-thing.md: bundle example-service documents no GitHub repo (https://github.com/../..)" in (
        r.warnings
    )
    assert "](https://github.com/../..)" not in (brain / "assets/order-thing.md").read_text()


def test_refresh_all_isolates_a_broken_page(brain, okf, settings, hand):
    okf.add_bundle("other-service")
    write_hand_page(brain, "assets/other.md", title="Other", repo="https://github.com/example-org/other-service")
    _import(brain, okf, settings)
    run_assets(brain, "Other", settings, D15, AssetOptions(bundle="other-service"), okf.cache)
    page = brain / PAGE
    page.write_text(page.read_text() + "\n<!-- okf-track:bundle -->\n")
    before = page.read_bytes()
    for name in ("example-service", "other-service"):
        path = okf.checkout / "docs/bundles" / name / "api/get-order.md"
        path.write_text(path.read_text() + "\nNew.\n")
    r = _refresh(brain, okf, settings)
    assert r.lines == ["updated assets/other.md"]
    assert len(r.failed) == 1 and r.failed[0].startswith(f"{PAGE}: duplicate markers for bundle")
    assert page.read_bytes() == before
    assert not (brain / "raw/okf-bundles/example-service/2026-12-16").exists()
    assert (brain / "raw/okf-bundles/other-service/2026-12-16").is_dir()
    assert "* **Asset**: 1 changed, 0 unchanged, 1 failed" in _log(brain)


@pytest.mark.parametrize("extra", [{}, {"content_sha256": "0" * 64}])
def test_hand_set_bundle_without_baseline_imports(brain, okf, settings, hand, extra):
    text = hand.read_text()
    hand.write_text(
        text.replace(
            "---\n\n",
            "okf_bundle: example-service\n" + "".join(f"{k}: '{v}'\n" for k, v in extra.items()) + "---\n\n",
            1,
        )
    )
    r = _refresh(brain, okf, settings, today=D15)
    meta = _meta(brain)
    assert r.lines == [f"imported {PAGE}"] and r.needs_change == []
    assert "- 2026-12-15: first imported, code 3f9a1c2." in hand.read_text()
    assert meta["changes_sha256"] == meta["content_sha256"]
    assert meta["changes_snapshot"] == "../raw/okf-bundles/example-service/2026-12-15/"


def test_bundle_linked_elsewhere_refused(brain, okf, settings, hand):
    _import(brain, okf, settings)
    twin = write_hand_page(brain, "assets/twin.md", title="Twin")
    before = twin.read_bytes()
    message = re.escape(f"bundle example-service is already linked from {PAGE}")
    with pytest.raises(TrackError, match=message):
        _import(brain, okf, settings, ref="Twin")
    with pytest.raises(TrackError, match=message):
        _import(brain, okf, settings, ref="Order Thing", create=True)
    assert twin.read_bytes() == before and not (brain / "assets/order-thing.md").exists()


def test_linked_page_is_an_adopt_candidate(brain, okf, settings):
    write_hand_page(brain, "assets/elsewhere.md", title="Elsewhere", repo="https://github.com/example-org/elsewhere")
    _import(brain, okf, settings, ref="Elsewhere")
    r = _import(brain, okf, settings, ref="Order Thing")
    assert ("assets/elsewhere.md", "Elsewhere", 1.0) in r.adopt_needed


def test_ref_without_letters_or_digits_refused(brain, okf, settings):
    with pytest.raises(TrackError, match=re.escape("!!! gives no file name; use letters or digits")):
        _import(brain, okf, settings, ref="!!!")
    assert not (brain / "assets/.md").exists()


def test_adopt_hits_capped_at_three(brain, okf, settings):
    for n in range(5, 0, -1):
        write_hand_page(brain, f"assets/p{n}.md", title=f"P{n}")
    r = _import(brain, okf, settings, ref="Order Thing")
    assert [h[0] for h in r.adopt_needed] == ["assets/p1.md", "assets/p2.md", "assets/p3.md"]


def test_existing_file_for_unresolved_ref_says_adopt(brain, okf, settings):
    write_hand_page(brain, "assets/order-thing.md", title="Something Else", repo="https://github.com/example-org/x")
    message = re.escape("assets/order-thing.md exists; pass --adopt assets/order-thing.md or use its title")
    with pytest.raises(TrackError, match=message):
        _import(brain, okf, settings, ref="Order Thing")
