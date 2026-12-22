from datetime import date

import pytest
from okfmig.bundle import (
    BundleError,
    bundle_hash,
    latest_bundle_snapshot,
    owner_repo,
    read_bundle,
    write_bundle_snapshot,
    write_catalog_snapshot,
)


def test_read_bundle(okf):
    info = read_bundle(okf.checkout, "example-service")
    assert (info.code_url, info.head[:7], info.gaps, info.drift) == (
        "https://github.com/example-org/example-service",
        "3f9a1c2",
        0,
        0,
    )


def test_read_bundle_counts_gaps_and_drift(okf):
    okf.edit(".okf-docs/gaps.json", '{"gaps": [{"id": 1}, {"id": 2}]}')
    okf.edit(".okf-docs/drift.json", '{"findings": [{"id": 1}]}')
    info = read_bundle(okf.checkout, "example-service")
    assert (info.gaps, info.drift) == (2, 1)
    okf.edit(".okf-docs/gaps.json", '[{"id": 1}]')
    assert read_bundle(okf.checkout, "example-service").gaps == 1


def test_read_bundle_absent_gaps_and_drift(okf):
    (okf.bundle / ".okf-docs/gaps.json").unlink()
    (okf.bundle / ".okf-docs/drift.json").unlink()
    info = read_bundle(okf.checkout, "example-service")
    assert (info.gaps, info.drift) == (0, 0)


@pytest.mark.parametrize("outcome", ["failed", None])
def test_read_bundle_refuses_unsuccessful_run(okf, outcome):
    okf.status(outcome=outcome)
    with pytest.raises(BundleError, match=rf"did not succeed \(outcome: {outcome}\)"):
        read_bundle(okf.checkout, "example-service")


def test_read_bundle_refuses_missing(okf):
    with pytest.raises(BundleError, match=r"bundle nope not found in .*docs/bundles"):
        read_bundle(okf.checkout, "nope")


@pytest.mark.parametrize("rel", ["overview.md", "index.md", ".okf-docs/source.json", ".okf-docs/status.json"])
def test_read_bundle_refuses_missing_file(okf, rel):
    (okf.bundle / rel).unlink()
    with pytest.raises(BundleError, match=f"^bundle example-service has no {rel}$"):
        read_bundle(okf.checkout, "example-service")


def test_hash_ignores_run_metadata(okf):
    before = bundle_hash(okf.bundle)
    okf.status(end="2026-12-20T00:00:00Z", head="b" * 40)
    okf.edit("log.md", "## 2026-12-20\n\n* update\n")
    okf.edit(".okf-docs/state/last-run.json", '{"step": "other"}')
    okf.edit(
        "sync/order-events.md",
        okf.read("sync/order-events.md").replace("2026-11-05T17:34:14Z", "2026-12-20T09:00:00Z"),
    )
    assert bundle_hash(okf.bundle) == before == bundle_hash(okf.bundle)


def test_hash_stable_with_yaml_dates(okf):
    okf.edit(
        "api/get-order.md",
        "---\ntitle: Get order\ngenerated:\n  at: 2026-11-05\nverified:\n  - at: 2026-11-05T17:34:14Z\n---\n\nBody.\n",
    )
    first = bundle_hash(okf.bundle)
    assert bundle_hash(okf.bundle) == first
    okf.edit(
        "api/get-order.md",
        "---\ntitle: Get order\ngenerated:\n  at: 2027-01-01\nverified: []\n---\n\nBody.\n",
    )
    assert bundle_hash(okf.bundle) == first
    okf.edit("api/get-order.md", "---\ntitle: Renamed\ngenerated:\n  at: 2027-01-01\n---\n\nBody.\n")
    assert bundle_hash(okf.bundle) != first


def test_hash_sees_content_change(okf):
    before = bundle_hash(okf.bundle)
    okf.edit("api/get-order.md", okf.read("api/get-order.md") + "\nNew paragraph.\n")
    assert bundle_hash(okf.bundle) != before


def test_hash_sees_other_metadata_change(okf):
    before = bundle_hash(okf.bundle)
    okf.edit(".okf-docs/gaps.json", '[{"id": 1}]')
    assert bundle_hash(okf.bundle) != before


def test_hash_of_unparseable_frontmatter_uses_raw_bytes(okf):
    okf.edit("api/get-order.md", "---\ntitle: [unclosed\n---\n\nBody\n")
    before = bundle_hash(okf.bundle)
    okf.edit("api/get-order.md", "---\ntitle: [unclosed\n---\n\nBody changed\n")
    assert bundle_hash(okf.bundle) != before


def test_snapshot_copies_all_but_state_and_suffixes(okf, tmp_path):
    brain = tmp_path / "brain"
    info = read_bundle(okf.checkout, "example-service")
    first = write_bundle_snapshot(brain, info, date(2026, 12, 15))
    second = write_bundle_snapshot(brain, info, date(2026, 12, 15))
    assert (first, second) == (
        "raw/okf-bundles/example-service/2026-12-15",
        "raw/okf-bundles/example-service/2026-12-15-2",
    )
    assert (brain / first / "sync/order-events.md").read_bytes() == (okf.bundle / "sync/order-events.md").read_bytes()
    assert not (brain / first / ".okf-docs/state").exists()
    assert (brain / first / ".okf-docs/status.json").is_file()
    assert latest_bundle_snapshot(brain, "example-service") == second


def test_latest_bundle_snapshot_orders_by_date_then_suffix(okf, tmp_path):
    brain = tmp_path / "brain"
    assert latest_bundle_snapshot(brain, "example-service") is None
    info = read_bundle(okf.checkout, "example-service")
    write_bundle_snapshot(brain, info, date(2026, 12, 15))
    write_bundle_snapshot(brain, info, date(2026, 12, 15))
    write_bundle_snapshot(brain, info, date(2026, 12, 15))
    older = write_bundle_snapshot(brain, info, date(2026, 12, 1))
    assert latest_bundle_snapshot(brain, "example-service") == "raw/okf-bundles/example-service/2026-12-15-3"
    assert older == "raw/okf-bundles/example-service/2026-12-01"


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com/example-org/example-service",
        "https://github.com/Example-Org/example-service/",
        "https://github.com/example-org/example-service.git",
        "git@github.com:example-org/example-service.git",
    ],
)
def test_owner_repo_spellings(url):
    assert owner_repo(url) == ("example-org", "example-service")


def test_owner_repo_rejects_other_hosts():
    assert owner_repo("https://gitlab.com/example-org/example-service") is None


def test_catalog_snapshot(okf, tmp_path):
    readme, catalog, warnings = write_catalog_snapshot(
        tmp_path / "brain",
        okf.cache / "example-org/example-service",
        "example-org",
        "example-service",
        date(2026, 12, 15),
    )
    assert readme == "raw/github/example-org/example-service/2026-12-15/README.md"
    assert catalog.endswith("/catalog-info.yaml") and warnings == []


def test_catalog_snapshot_partial_and_empty(okf, tmp_path):
    clone = okf.cache / "example-org/example-service"
    (clone / "catalog-info.yaml").unlink()
    brain = tmp_path / "brain"
    readme, catalog, warnings = write_catalog_snapshot(
        brain, clone, "example-org", "example-service", date(2026, 12, 15)
    )
    assert (readme is not None, catalog, warnings) == (True, None, [f"no catalog-info.yaml in {clone}"])
    (clone / "README.md").unlink()
    other = tmp_path / "brain2"
    assert write_catalog_snapshot(other, clone, "example-org", "example-service", date(2026, 12, 15)) == (
        None,
        None,
        [f"no README.md in {clone}", f"no catalog-info.yaml in {clone}"],
    )
    assert not other.exists()


def test_catalog_snapshot_missing_clone(tmp_path):
    assert write_catalog_snapshot(tmp_path / "brain", tmp_path / "none", "o", "r", date(2026, 12, 15)) == (
        None,
        None,
        [f"no clone at {tmp_path / 'none'}"],
    )


@pytest.mark.parametrize("name", ["../bundles/example-service", "a/b", "..", ".hidden", "a..b", ""])
def test_read_bundle_refuses_unsafe_name(okf, name):
    with pytest.raises(BundleError, match="is not a plain folder name"):
        read_bundle(okf.checkout, name)


@pytest.mark.parametrize("head", ["", None])
def test_read_bundle_refuses_empty_head(okf, head):
    okf.status(head=head)
    with pytest.raises(BundleError, match=r"^bundle example-service has no head commit in \.okf-docs/status\.json$"):
        read_bundle(okf.checkout, "example-service")


@pytest.mark.parametrize(
    "url",
    ["https://github.com/../..", "https://github.com/example-org/..", "https://github.com/./x", "git@github.com:../x"],
)
def test_owner_repo_rejects_dot_parts(url):
    assert owner_repo(url) is None


def test_hash_with_mixed_type_keys_does_not_raise(okf):
    okf.edit("api/get-order.md", "---\n1: one\ntitle: x\n---\n\nBody\n")
    before = bundle_hash(okf.bundle)
    okf.edit("api/get-order.md", "---\n1: one\ntitle: x\n---\n\nBody changed\n")
    assert bundle_hash(okf.bundle) != before
