# Asset Import Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make `asset` a page type of the plugin and add `/second-brain:brain-asset`, which links an asset page to an okf-bundles OKF bundle, keeps immutable snapshots of the bundle under `raw/okf-bundles/`, creates missing asset pages from the repo's README and Backstage `catalog-info.yaml`, and hands Claude the summary, change log, catalog and dependency work.

**Architecture:** `okfmig/bundle.py` reads and checks a bundle in a local okf-bundles checkout, hashes it, and writes bundle and catalog snapshots (filesystem only). `okfmig/assetpage.py` finds and resolves asset pages and renders their script-owned text. `okfmig/assettrack.py` runs an import or refresh, page creation and adoption, `asset-framed` and `asset-relate`. `braincli.py`, `brainvalidate.py`, `commands/brain-asset.md`, the references and the README gain the commands, rules and the Claude half. It mirrors design tracking (`designtrack.py`), reusing its helpers rather than copying them.

**Tech Stack:** Python 3.14 via `uv`, stdlib, `ruamel.yaml`, pytest, Black and Ruff at line length 120.

**Spec:** `docs/superpowers/specs/2026-12-15-asset-import-design.md` (builds on `2026-12-09-design-tracking-design.md`).

All paths below are relative to `plugins/second-brain/`. Run commands from there: tests with `uv run pytest -q`, lint with `uv run ruff check scripts tests && uv run black --check scripts tests`.

## Global Constraints

- **The repo is public.** Fixtures are synthetic: org `example-org`, repo `example-service`, bundle name `example-service`, invented concepts and text. Never commit anything from a real bundle or repo.
- `raw/` is immutable: snapshot files are created in a new directory (`mkdir(exist_ok=False)`) or with mode `"x"`, never rewritten or deleted.
- New page type `asset`, folder `assets/`. Asset sections in order: description (no heading), `## Purpose`, `## How it works`, `## Dependencies`, `## Owner`, `## Projects`, `## People`, `## Decisions`, `## Changes`, managed `## Used by` (marker `used-by`, only when non-empty), managed `## Bundle` (marker `bundle`), then `# Citations`.
- New setting `assets.okf_bundles` (default `""`): path to a local okf-bundles checkout. A bundle is `<checkout>/docs/bundles/<name>/`.
- okf-bundles repository cache: `~/.cache/okf-docs/repos/<owner>/<repo>/`, from `.okf-docs/source.json` `url` `https://github.com/<owner>/<repo>`.
- Bundle snapshot: `raw/okf-bundles/<name>/<YYYY-MM-DD>[-N]/`, a full copy except `.okf-docs/state/`. Catalog snapshot: `raw/github/<owner>/<repo>/<YYYY-MM-DD>[-N]/README.md` and `catalog-info.yaml`. Same-day suffixes start at `-2`.
- `content_sha256` leaves out `.okf-docs/state/**`, `.okf-docs/status.json`, the root `log.md`, and the `generated` and `verified` frontmatter keys of every `.md`.
- Script-written change entries, exact: `- <YYYY-MM-DD>: first imported, code <commit7>.` and `- <YYYY-MM-DD>: now imported from bundle <name>, code <commit7>.`
- Script output lines (exact prefixes): `created <path>`, `imported <path>`, `updated <path>`, `unchanged <path>`, `needs catalog: <path> <readme|none> <catalog|none>`, `needs summary: <path>`, `needs change entry: <path> <old-dir> <new-dir> <old7> -> <new7>`, `failed: <asset>: <reason>`, `adopt? <ref>` then `  <score>  <path>  <title>`; warnings on stderr as `warning: <asset>: ...`. All paths brain-relative.
- Exit codes: 0 ok, 1 refused, failed or adoption needed, 2 usage error. The full existing suite keeps passing.
- Plugin version becomes `0.7.0` (plugin.json, marketplace.json, `test_docs.py`).
- Plain punctuation in docs and output: no em dashes.

## Review Focus

1. **A bundle whose concepts carry YAML dates or lists in `generated`/`verified`** (ruamel returns `datetime`): the normalized hash must be stable across two reads and ignore only those two keys. Test in Task 2.
2. **An existing hand-written asset page with `# Citations` at the end** (the user's six pages): `## Changes` and the managed blocks go above `# Citations`, and every other byte of the page is unchanged. Test in Task 3.
3. **Two refreshes the same day, the second with changes**: `<date>-2/` is written and `needs change entry` diffs from the last entry's snapshot, not the newest. Test in Task 4.
4. **A `similar` hit outside `assets/`** (a `projects/example-service.md` exists): it is not an adoption candidate, so the page is created. Test in Task 4.
5. **Repo URL spellings**: `https://github.com/example-org/example-service`, with a trailing `/`, with `.git`, or in another letter case all resolve the same asset and the same cache clone. Test in Task 3 and Task 2.

---

### Task 1: The `asset` page type and the `assets.okf_bundles` setting

**Files:**
- Modify: `scripts/okfmig/brain.py` (`WIKI_FOLDERS`, `ASSETS_YAML`, `BrainSettings`, `load_settings`, `init_brain`)
- Modify: `scripts/okfmig/templates/schema.md` (folder list, type table, the "only `track` creates" paragraph)
- Modify: `skills/ingest/references/page-types.md` (type table row, new `### asset`, `### area` gains `## Assets`)
- Modify: `commands/brain-help.md` (wiki folder list gains `assets/`)
- Test: `tests/test_brain.py`

**Interfaces:**
- Produces: `WIKI_FOLDERS["assets"] == "asset"` (inserted after `"areas"`); `BrainSettings.assets_okf_bundles: str = ""`; `ASSETS_YAML` appended to `DEFAULT_BRAIN_YAML`; `_append_assets(path: Path) -> bool` in `brain.py`, called by `init_brain` like `_append_tracking`.

- [ ] **Step 1: Write the failing tests**

```python
def test_init_creates_assets_folder_and_rule(tmp_path):
    init_brain(tmp_path / "b")
    assert (tmp_path / "b" / "assets").is_dir()
    assert "assets/**" in (tmp_path / "b" / ".okf" / "types.yaml").read_text(encoding="utf-8")
    assert "`assets/`" in (tmp_path / "b" / "CLAUDE.md").read_text(encoding="utf-8")

def test_init_appends_assets_setting_once(tmp_path):
    brain = tmp_path / "b"
    (brain / ".okf").mkdir(parents=True)
    (brain / ".okf" / "brain.yaml").write_text("review:\n  mode: batch\n", encoding="utf-8")
    assert ".okf/brain.yaml" in init_brain(brain)
    assert ".okf/brain.yaml" not in init_brain(brain)
    assert load_settings(brain).assets_okf_bundles == ""

def test_assets_okf_bundles_setting(tmp_path):
    brain = tmp_path / "b"
    (brain / ".okf").mkdir(parents=True)
    (brain / ".okf" / "brain.yaml").write_text('assets:\n  okf_bundles: "/src/okf-bundles"\n', encoding="utf-8")
    assert load_settings(brain).assets_okf_bundles == "/src/okf-bundles"

def test_assets_okf_bundles_must_be_a_string(tmp_path):
    brain = tmp_path / "b"
    (brain / ".okf").mkdir(parents=True)
    (brain / ".okf" / "brain.yaml").write_text("assets:\n  okf_bundles: [1]\n", encoding="utf-8")
    with pytest.raises(ValueError, match="assets.okf_bundles"):
        load_settings(brain)

def test_similar_finds_assets(tmp_path):
    init_brain(tmp_path / "b")
    (tmp_path / "b" / "assets" / "example-service.md").write_text("---\ntype: asset\ntitle: Example Service\n---\n")
    assert similar_pages(tmp_path / "b", "Example Service")[0][0] == "assets/example-service.md"
```

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/test_brain.py -q`
Expected: 5 failures (no `assets` folder, no `assets_okf_bundles` attribute).

- [ ] **Step 3: Implement the registrations and the setting**

`ASSETS_YAML` text, exact:

```yaml
assets:
  okf_bundles: ""    # path to a local okf-bundles checkout, for /second-brain:brain-asset
```

`load_settings` reads `assets.okf_bundles` as a string (`None` means `""`), else `ValueError(f"{path}: assets.okf_bundles {value!r} must be a path string")`; it is stored stripped, with `~` left for the caller to expand. `_append_assets` adds the block only when the file has no `assets` key, preserving the file's line endings (same shape as `_append_tracking`).

Docs text: in `schema.md` and `page-types.md`, the type row is `| asset | assets/ | A long-lived resource that typically outlives projects and teams, such as an ODC service. |`. `### asset` states: frontmatter `subtype` (required; `odc-service` is a microservice with a GitHub repo, a Backstage entry and an owner team) with a matching tag, optional `repo` and `backstage` filled only from a source or the user; the section order from Global Constraints; `## Owner` links one team in `areas/`, never a value stream, required for `odc-service`; whoever writes `## Owner` keeps the owner area's `## Assets` in sync; ingest may create and edit asset pages but never `## How it works`, `## Changes` or the managed blocks, which `/second-brain:brain-asset` owns. `### area` sections become `## Scope`, `## Projects`, `## People`, `## Assets`.

- [ ] **Step 4: Run the full suite**

Run: `uv run pytest -q`
Expected: all pass (update any test that lists `WIKI_FOLDERS` or the default `brain.yaml` text exactly).

- [ ] **Step 5: Commit**

```bash
git add scripts/okfmig/brain.py scripts/okfmig/templates/schema.md skills/ingest/references/page-types.md commands/brain-help.md tests/test_brain.py
git commit -m "feat(second-brain): add the asset page type and the assets.okf_bundles setting"
```

---

### Task 2: Reading, hashing and snapshotting a bundle

**Files:**
- Create: `scripts/okfmig/bundle.py`
- Create: `tests/assetfix.py` (pytest plugin; add it to `pytest_plugins` in `tests/conftest.py`)
- Test: `tests/test_bundle.py`

**Interfaces:**
- Produces, in `bundle.py`:
  - `class BundleError(Exception)`
  - `CACHE_ROOT: Path = Path.home() / ".cache" / "okf-docs" / "repos"`
  - `@dataclass(frozen=True) class BundleInfo: name: str; folder: Path; code_url: str; head: str; finished: str; gaps: int; drift: int`
  - `read_bundle(checkout: Path, name: str) -> BundleInfo`: raises `BundleError` with these exact reasons: `bundle <name> not found in <checkout>/docs/bundles`, `bundle <name> has no <file>` (for `overview.md`, `index.md`, `.okf-docs/source.json`, `.okf-docs/status.json`), `bundle <name> last docs run did not succeed (outcome: <value>)`. `head` and `finished` come from `status.json` (`head`, `end`); `gaps` is the length of `gaps.json`'s gap list (0 when absent); `drift` the length of `drift.json` `findings` (0 when absent).
  - `normalize_repo(url: str) -> str`: lower-case, no trailing `/` or `.git`.
  - `owner_repo(url: str) -> tuple[str, str] | None`: `("example-org", "example-service")` for any GitHub spelling, else None.
  - `bundle_hash(folder: Path) -> str`: sha256 hex as in Global Constraints.
  - `latest_bundle_snapshot(brain: Path, name: str) -> str | None`: brain-relative dir of the newest snapshot (by date, then suffix), or None.
  - `write_bundle_snapshot(brain: Path, info: BundleInfo, today: date) -> str`: copies into a new dated dir; returns its brain-relative path (`raw/okf-bundles/<name>/<date>[-N]`).
  - `write_catalog_snapshot(brain: Path, clone: Path, owner: str, repo: str, today: date) -> tuple[str | None, str | None, list[str]]`: copies `README.md` and `catalog-info.yaml` when present; returns their brain-relative paths (None when missing) and warnings `no <file> in <clone>`; a missing clone gives both None and one warning `no clone at <clone>`. Writes nothing when both are missing.
- Produces, in `tests/assetfix.py`: fixture `okf(tmp_path) -> OkfFix` with `checkout: Path`, `cache: Path`, `bundle: Path` (the bundle folder `docs/bundles/example-service/`), and methods `edit(rel: str, text: str)`, `status(**fields)` (rewrites `status.json`). The bundle holds `overview.md`, `index.md`, `log.md`, `sync/index.md`, `sync/order-events.md`, `api/index.md`, `api/get-order.md` (each concept with `generated: {by: docs-writer/claude-opus-5-5, at: 2026-11-05T17:32:44Z}` and `verified: [{by: docs-verifier/claude-opus-5-5, at: 2026-11-05T17:34:14Z}]` frontmatter in block style, and a relative link to a sibling), and `.okf-docs/{source.json,status.json,gaps.json,drift.json,folders.json,state/last-run.json}`. `source.json` `url` is `https://github.com/example-org/example-service`; `status.json` is `{"mode": "bootstrap", "outcome": "succeeded", "head": "3f9a1c2e4b5d6a7b8c9d0e1f2a3b4c5d6e7f8a9b", "end": "2026-12-14T17:32:44Z"}`. The cache holds `example-org/example-service/README.md` and `catalog-info.yaml` (a Backstage `Component` with `spec.owner: team-example`).

- [ ] **Step 1: Write the failing tests**

```python
def test_read_bundle(okf):
    info = read_bundle(okf.checkout, "example-service")
    assert (info.code_url, info.head[:7], info.gaps, info.drift) == (
        "https://github.com/example-org/example-service", "3f9a1c2", 0, 0)

@pytest.mark.parametrize("outcome", ["failed", None])
def test_read_bundle_refuses_unsuccessful_run(okf, outcome):
    okf.status(outcome=outcome)
    with pytest.raises(BundleError, match="did not succeed"):
        read_bundle(okf.checkout, "example-service")

def test_read_bundle_refuses_missing(okf):
    with pytest.raises(BundleError, match="not found"):
        read_bundle(okf.checkout, "nope")

def test_hash_ignores_run_metadata(okf):
    before = bundle_hash(okf.bundle)
    okf.status(end="2026-12-20T00:00:00Z", head="b" * 40)
    okf.edit("log.md", "## 2026-12-20\n\n* update\n")
    okf.edit("sync/order-events.md", okf.read("sync/order-events.md").replace("2026-11-05T17:34:14Z", "2026-12-20T09:00:00Z"))
    assert bundle_hash(okf.bundle) == before == bundle_hash(okf.bundle)

def test_hash_sees_content_change(okf):
    before = bundle_hash(okf.bundle)
    okf.edit("api/get-order.md", okf.read("api/get-order.md") + "\nNew paragraph.\n")
    assert bundle_hash(okf.bundle) != before

def test_snapshot_copies_all_but_state_and_suffixes(okf, tmp_path):
    brain = tmp_path / "brain"
    info = read_bundle(okf.checkout, "example-service")
    first = write_bundle_snapshot(brain, info, date(2026, 12, 15))
    second = write_bundle_snapshot(brain, info, date(2026, 12, 15))
    assert (first, second) == ("raw/okf-bundles/example-service/2026-12-15", "raw/okf-bundles/example-service/2026-12-15-2")
    assert (brain / first / "sync/order-events.md").read_bytes() == (okf.bundle / "sync/order-events.md").read_bytes()
    assert not (brain / first / ".okf-docs/state").exists()
    assert (brain / first / ".okf-docs/status.json").is_file()
    assert latest_bundle_snapshot(brain, "example-service") == second

@pytest.mark.parametrize("url", ["https://github.com/Example-Org/example-service/", "https://github.com/example-org/example-service.git"])
def test_owner_repo_spellings(url):
    assert owner_repo(url) == ("example-org", "example-service")

def test_catalog_snapshot(okf, tmp_path):
    readme, catalog, warnings = write_catalog_snapshot(
        tmp_path / "brain", okf.cache / "example-org/example-service", "example-org", "example-service", date(2026, 12, 15))
    assert readme == "raw/github/example-org/example-service/2026-12-15/README.md"
    assert catalog.endswith("/catalog-info.yaml") and warnings == []

def test_catalog_snapshot_missing_clone(tmp_path):
    assert write_catalog_snapshot(tmp_path / "brain", tmp_path / "none", "o", "r", date(2026, 12, 15)) == (
        None, None, [f"no clone at {tmp_path / 'none'}"])
```

(`OkfFix.read(rel) -> str` reads a bundle file; add it to the fixture.)

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/test_bundle.py -q`
Expected: collection error, `okfmig.bundle` not found.

- [ ] **Step 3: Implement `bundle.py`**

Hash: walk files sorted by POSIX relative path, skipping the excluded paths; feed `path + "\0"` then the content. For `.md`, the content is `json.dumps(frontmatter minus generated/verified, sort_keys=True, default=str)` plus `"\0"` plus the body (use `frontmatter.parse`); a file whose frontmatter does not parse is fed as raw bytes. Copy with `shutil.copy2` into the new directory, after `mkdir(parents=True, exist_ok=False)` on the dated dir.

- [ ] **Step 4: Run the tests**

Run: `uv run pytest tests/test_bundle.py -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add scripts/okfmig/bundle.py tests/assetfix.py tests/conftest.py tests/test_bundle.py
git commit -m "feat(second-brain): read, hash and snapshot OKF bundles"
```

---

### Task 3: Asset pages: discovery, refs and script-owned text

**Files:**
- Create: `scripts/okfmig/assetpage.py`
- Test: `tests/test_assetpage.py`

**Interfaces:**
- Consumes: `normalize_repo` (Task 2); `trackpage._start`, `_end`, `replace_block`; `tracking._aliases`, `_norm`, `_read`, `_href`, `_target`, `_as_list`, `TrackError`.
- Produces:
  - `ASSETS = "assets"`
  - `@dataclass class AssetPage: path: str; title: str; aliases: tuple[str, ...]; repo: str | None; bundle: str | None; meta: dict`
  - `asset_pages(brain: Path) -> list[AssetPage]`: every `assets/*.md` except `index.md` whose frontmatter `type` is `asset`.
  - `resolve_asset(brain: Path, ref: str) -> AssetPage | None`: matches alias, title, stem, path (via `_norm`) or `normalize_repo(ref) == normalize_repo(repo)`; raises `TrackError("<ref> matches several asset pages:\n...")` on several.
  - `asset_skeleton(title: str) -> str`: the full page text with frontmatter `type: asset`, `title`, and an empty body.
  - `add_change_entry(body: str, entry: str) -> str`: puts `entry` as the first list line under `## Changes`, creating the section when missing.
  - `set_asset_block(body: str, heading: str, name: str, content: str) -> str`: replaces the managed block, or inserts it; removes it when `content` is empty (as `designpage.set_block`).
  - `render_bundle(*, name: str, snapshot_dir: str, page_path: str, code_url: str, head: str, verified: str, synced: date, gaps: int, drift: int) -> str`, the one-paragraph Bundle text from the spec, with page-relative links to `<snapshot_dir>/index.md` and `<snapshot_dir>/overview.md`; the gaps and drift clauses are left out when 0.
  - `render_used_by(entries: list[tuple[str, str]]) -> str`: `- [<title>](<href>)` lines, sorted by title.
- Placement rule for `## Changes`, `## Used by` and `## Bundle` when missing: insert right before the first of these that is present and comes later in the order `Changes`, `Used by`, `Bundle`, else before a level-1 `# Citations`, else at the end.

- [ ] **Step 1: Write the failing tests**

```python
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
    assert HAND.split("---\n", 2)[2].split("# Citations")[0].strip() in body
    assert body.endswith("# Citations\n\n1. [R](../raw/r.md)\n")

def test_change_entry_goes_on_top():
    body = add_change_entry(add_change_entry(HAND, "- a."), "- b.")
    assert body.index("- b.") < body.index("- a.")

def test_used_by_sits_between_changes_and_bundle():
    body = set_asset_block(add_change_entry(set_asset_block(HAND, "Bundle", "bundle", "B.\n"), "- a."), "Used by", "used-by", "- [X](x.md)\n")
    assert body.index("## Changes") < body.index("## Used by") < body.index("## Bundle")
    assert "## Used by" not in set_asset_block(body, "Used by", "used-by", "")

@pytest.mark.parametrize("ref", ["ES", "example service", "example-service", "https://github.com/Example-Org/example-service.git/"])
def test_resolve_asset(tmp_path, ref):
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "example-service.md").write_text(HAND, encoding="utf-8")
    assert resolve_asset(tmp_path, ref).path == "assets/example-service.md"

def test_render_bundle_leaves_out_zero_counts():
    text = render_bundle(name="example-service", snapshot_dir="raw/okf-bundles/example-service/2026-12-15",
                         page_path="assets/example-service.md", code_url="https://github.com/example-org/example-service",
                         head="3f9a1c2e" + "0" * 32, verified="2026-12-14T17:32:44Z", synced=date(2026, 12, 15), gaps=0, drift=2)
    assert "../raw/okf-bundles/example-service/2026-12-15/index.md" in text and "code at 3f9a1c2" in text
    assert "Gaps" not in text and "Drift: 2" in text
```

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/test_assetpage.py -q`
Expected: collection error, `okfmig.assetpage` not found.

- [ ] **Step 3: Implement `assetpage.py`**

Reuse `trackpage.replace_block` with a new kind: add `"asset": ()` to `trackpage._FRAMES` and `MANAGED["asset"] = (("Used by", "used-by"), ("Bundle", "bundle"))`, but compute the insertion point in `assetpage` (the placement rule above) instead of `_insert_at`'s end-of-body default.

- [ ] **Step 4: Run the tests and the suite**

Run: `uv run pytest -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add scripts/okfmig/assetpage.py scripts/okfmig/trackpage.py tests/test_assetpage.py
git commit -m "feat(second-brain): asset page refs and script-owned blocks"
```

---

### Task 4: The `asset` run: link, refresh, create and adopt

**Files:**
- Create: `scripts/okfmig/assettrack.py`
- Test: `tests/test_assettrack.py`

**Interfaces:**
- Consumes: Task 2 (`read_bundle`, `bundle_hash`, `write_bundle_snapshot`, `latest_bundle_snapshot`, `write_catalog_snapshot`, `owner_repo`, `normalize_repo`, `CACHE_ROOT`, `BundleError`), Task 3 (all of `assetpage`), `ingest.similar_pages`, `planner.kebab`, `frontmatter.parse`/`set_fields`, `tracking._index`, `tracking._log`, `TrackError`.
- Produces:
  - `@dataclass class AssetOptions: bundle: str | None = None; adopt: str | None = None; create: bool = False`
  - `@dataclass class AssetResult: lines: list[str]; needs_catalog: list[str]; needs_summary: list[str]; needs_change: list[str]; failed: list[str]; warnings: list[str]; adopt_needed: list[tuple[str, str, float]]` (all default empty)
  - `run_assets(brain: Path, ref: str | None, settings: BrainSettings, today: date, options: AssetOptions, cache_root: Path = CACHE_ROOT) -> AssetResult`
- Frontmatter the run writes (spec "Frontmatter"): `okf_bundle`, `bundle_snapshot` (`../raw/okf-bundles/<name>/<dir>/overview.md`), `code_url`, `code_commit`, `bundle_verified`, `bundle_synced`, `content_sha256`, and on first import or rebind `changes_sha256`, `changes_snapshot`, `changes_commit`; plus a `sources` entry `{resource: <bundle_snapshot>, title: "<name> OKF bundle <dir date>"}` per new snapshot (never dropping one). On creation also `repo` and the catalog snapshot `sources` entries (`README` and `Backstage catalog-info` titles).

Behaviour, in order:

1. `ValueError`-free refusals raise `TrackError`: `assets.okf_bundles is not set in .okf/brain.yaml` (when any import is needed); `no asset page matches <ref>` (no page, no `--bundle`); `<page> is not an asset page` (bad `--adopt`); `--bundle needs an asset ref`.
2. `ref` with `--bundle` and no matching page: candidates are `similar_pages` hits under `assets/` for the ref and for the bundle name, plus asset pages whose `repo` matches the bundle's `code_url` (score `1.0`). With candidates and neither `--adopt` nor `--create`: return `adopt_needed`, write nothing. With `--create` or no candidates: snapshot the catalog from the cache clone, write `assets/<kebab(ref)>.md` (`asset_skeleton`), print `created`, add `needs catalog`, then import as in 3.
3. Import (new link, or `okf_bundle` differs from `--bundle`): reuse `latest_bundle_snapshot` when its `bundle_hash` equals the bundle's, else `write_bundle_snapshot`; write the change entry (`first imported` or `now imported from bundle`), set the change baseline to this snapshot, render `## Bundle`; line `imported <path>`.
4. Refresh (no `--bundle`, or the same bundle): equal hash means only `bundle_synced`, `code_commit`, `bundle_verified` and the Bundle block advance (`unchanged <path>`); a different hash means a new snapshot and fields (`updated <path>`). With no ref: every asset page with `okf_bundle`, sorted by path.
5. After writing, per page: `needs summary` when `summary_sha256 != content_sha256`; `needs change entry: <path> <dir of changes_snapshot> <dir of bundle_snapshot> <changes_commit7> -> <code_commit7>` when `changes_sha256 != content_sha256`.
6. A repo mismatch adds warning `<path>: bundle documents <code_url>, page repo is <repo>`. A `BundleError` for one page adds `failed: <path or ref>: <reason>` and leaves that page unchanged; others continue.
7. `assets/index.md` is regenerated with `tracking._index(brain, "assets")` when a page was created; `log.md` gets `* **Asset**: <n> changed, <n> unchanged[, <n> created][, <n> failed]` and one `* **Asset**: <stem>: code <old7> -> <new7>` per updated page.

- [ ] **Step 1: Write the failing tests**

Use a `brain` built with `init_brain`, `settings = BrainSettings(assets_okf_bundles=str(okf.checkout))`, the `HAND` page from Task 3 at `assets/example-service.md`, and `cache_root=okf.cache`.

```python
def test_first_import(brain, okf):
    r = run_assets(brain, "example-service", settings, D15, AssetOptions(bundle="example-service"), okf.cache)
    page = (brain / "assets/example-service.md").read_text()
    assert r.lines == ["imported assets/example-service.md"] and r.needs_summary == ["assets/example-service.md"]
    assert r.needs_change == [] and "- 2026-12-15: first imported, code 3f9a1c2." in page
    assert "okf_bundle: example-service" in page and (brain / "raw/okf-bundles/example-service/2026-12-15/overview.md").is_file()

def test_refresh_unchanged_advances_commit_only(brain, okf):
    run_assets(brain, "example-service", settings, D15, AssetOptions(bundle="example-service"), okf.cache)
    okf.status(head="b" * 40)
    r = run_assets(brain, None, settings, D16, AssetOptions(), okf.cache)
    assert r.lines == ["unchanged assets/example-service.md"]
    assert "code_commit: " + "b" * 40 in (brain / "assets/example-service.md").read_text()
    assert latest_bundle_snapshot(brain, "example-service").endswith("2026-12-15")

def test_two_unprocessed_changes_diff_from_baseline(brain, okf):
    run_assets(brain, "example-service", settings, D15, AssetOptions(bundle="example-service"), okf.cache)
    okf.edit("api/get-order.md", okf.read("api/get-order.md") + "\nOne.\n")
    run_assets(brain, None, settings, D16, AssetOptions(), okf.cache)
    okf.edit("api/get-order.md", okf.read("api/get-order.md") + "\nTwo.\n")
    r = run_assets(brain, None, settings, D16, AssetOptions(), okf.cache)
    assert r.needs_change == ["assets/example-service.md raw/okf-bundles/example-service/2026-12-15 "
                              "raw/okf-bundles/example-service/2026-12-16-2 3f9a1c2 -> 3f9a1c2"]

def test_creates_missing_page(brain, okf):
    (brain / "projects/example-service.md").write_text("---\ntype: project\ntitle: Example Service\n---\n")
    r = run_assets(brain, "Example Service", settings, D15, AssetOptions(bundle="example-service"), okf.cache)
    assert r.lines[0] == "created assets/example-service.md" and r.adopt_needed == []
    assert r.needs_catalog == ["assets/example-service.md raw/github/example-org/example-service/2026-12-15/README.md "
                               "raw/github/example-org/example-service/2026-12-15/catalog-info.yaml"]

def test_repo_match_asks_to_adopt(brain, okf):
    write_hand_page(brain, "assets/es.md")  # HAND with title "ES service"
    r = run_assets(brain, "Order Thing", settings, D15, AssetOptions(bundle="example-service"), okf.cache)
    assert r.adopt_needed == [("assets/es.md", "ES service", 1.0)] and not (brain / "assets/order-thing.md").exists()

def test_rebind_resets_baseline(brain, okf):
    ...  # second bundle "other-service" in the checkout; --bundle other-service writes "now imported from bundle other-service" and no needs change entry

def test_failed_bundle_leaves_page(brain, okf):
    okf.status(outcome="failed")
    before = (brain / "assets/example-service.md").read_bytes()
    r = run_assets(brain, "example-service", settings, D15, AssetOptions(bundle="example-service"), okf.cache)
    assert r.failed and (brain / "assets/example-service.md").read_bytes() == before

def test_unset_setting_refused(brain, okf):
    with pytest.raises(TrackError, match="assets.okf_bundles is not set"):
        run_assets(brain, "example-service", BrainSettings(), D15, AssetOptions(bundle="example-service"), okf.cache)
```

(`D15`, `D16` are `date(2026, 12, 15)` and `date(2026, 12, 16)`. Write `test_rebind_resets_baseline` fully: the fixture gains `okf.add_bundle("other-service")`, a copy of the example bundle with another `head`.)

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/test_assettrack.py -q`
Expected: collection error, `okfmig.assettrack` not found.

- [ ] **Step 3: Implement `run_assets` per the behaviour above**

Compute each page's new text in memory and write it once at the end of that page's step, so a failure leaves it untouched. Expand `~` in `assets.okf_bundles` with `Path.expanduser`.

- [ ] **Step 4: Run the tests and the suite**

Run: `uv run pytest -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add scripts/okfmig/assettrack.py tests/test_assettrack.py tests/assetfix.py
git commit -m "feat(second-brain): import and refresh OKF bundles on asset pages"
```

---

### Task 5: `asset-framed` and `asset-relate`

**Files:**
- Modify: `scripts/okfmig/assettrack.py`
- Test: `tests/test_assettrack.py`

**Interfaces:**
- Produces:
  - `mark_asset_framed(brain: Path, ref: str) -> str`: sets `summary_sha256` and `changes_sha256` to `content_sha256`, `changes_snapshot` to `bundle_snapshot`, `changes_commit` to `code_commit`; `TrackError` when the page has no `content_sha256` (`<path> has no content_sha256; run asset first`).
  - `relate_assets(brain: Path, ref: str, other: str, how: Literal["depends_on", "undepend"], inferred: bool) -> list[str]`: on page `ref` edits `depends_on`, `depends_on_inferred` and (when not inferred) `relations_pinned` (page-relative hrefs, empty lists removed), then re-renders `## Used by` on every asset page whose set of dependants changed; returns the changed paths, sorted. Refusals (`TrackError`): self-relation; a pair pinned on either page when `inferred` (`... were related or unrelated by hand; inference leaves them alone`); `other` not an asset page. Compute every new text before writing any, as `designtrack.relate` does.

- [ ] **Step 1: Write the failing tests**

```python
def test_framed_moves_baseline(brain, okf): ...  # after a change: framed clears needs summary and needs change entry on the next run

def test_relate_writes_both_sides(brain):
    two_asset_pages(brain)  # assets/a.md, assets/b.md
    assert relate_assets(brain, "a", "b", "depends_on", True) == ["assets/a.md", "assets/b.md"]
    assert "depends_on:\n- b.md" in (brain / "assets/a.md").read_text()
    assert "## Used by" in (b := (brain / "assets/b.md").read_text()) and "[A](a.md)" in b

def test_undepend_removes_used_by(brain):
    two_asset_pages(brain); relate_assets(brain, "a", "b", "depends_on", True)
    relate_assets(brain, "a", "b", "undepend", True)
    assert "## Used by" not in (brain / "assets/b.md").read_text()

def test_pinned_pair_refuses_inference(brain):
    two_asset_pages(brain); relate_assets(brain, "a", "b", "undepend", False)
    with pytest.raises(TrackError, match="by hand"):
        relate_assets(brain, "a", "b", "depends_on", True)
```

Write `test_framed_moves_baseline` fully: import, edit a concept, refresh, `mark_asset_framed`, refresh again, assert `needs_summary == needs_change == []`.

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/test_assettrack.py -q -k "framed or relate or undepend or pinned"`
Expected: ImportError for `mark_asset_framed` and `relate_assets`.

- [ ] **Step 3: Implement both functions**

- [ ] **Step 4: Run the tests and the suite**

Run: `uv run pytest -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add scripts/okfmig/assettrack.py tests/test_assettrack.py
git commit -m "feat(second-brain): asset-framed and asset dependencies"
```

---

### Task 6: CLI commands

**Files:**
- Modify: `scripts/okfmig/braincli.py`
- Test: `tests/test_braincli.py`

**Interfaces:**
- Consumes: Tasks 4 and 5.
- Produces: commands `asset` (`ref` optional; `--bundle NAME`; `--adopt PAGE` and `--create`, mutually exclusive; `--today`), `asset-framed` (`ref`), `asset-relate` (`ref`; `--depends-on ASSET` or `--undepend ASSET`, one required; `--inferred`). Module attribute `ASSET_CACHE_ROOT = bundle.CACHE_ROOT`, passed to `run_assets`, so tests can monkeypatch it.
- Output: `asset` prints warnings to stderr, `adopt?` blocks (exit 1, as `_track`), then `result.lines`, then `needs catalog`, `needs summary`, `needs change entry`, `failed` lines, then a counts line `N created, N imported, N updated, N unchanged`; exit 1 when any failed. `asset-framed` prints `framed <path>`; `asset-relate` prints `related <path>` per changed page. `TrackError` and `ValueError` from settings become `refused: <message>` with exit 1.

- [ ] **Step 1: Write the failing tests**

```python
def test_asset_cli_import(brain, okf, monkeypatch, capsys):
    monkeypatch.setattr(braincli, "ASSET_CACHE_ROOT", okf.cache)
    set_okf_bundles(brain, okf.checkout)
    write_hand_page(brain, "assets/example-service.md")
    assert main(["asset", str(brain), "example-service", "--bundle", "example-service", "--today", "2026-12-15"]) == 0
    out = capsys.readouterr().out
    assert "imported assets/example-service.md" in out and "needs summary: assets/example-service.md" in out

def test_asset_cli_refuses_unset_setting(brain, capsys):
    write_hand_page(brain, "assets/example-service.md")
    assert main(["asset", str(brain), "example-service", "--bundle", "example-service"]) == 1
    assert "refused: assets.okf_bundles is not set" in capsys.readouterr().err

def test_asset_relate_cli(brain, capsys):
    two_asset_pages(brain)
    assert main(["asset-relate", str(brain), "a", "--depends-on", "b"]) == 0
    assert capsys.readouterr().out.splitlines() == ["related assets/a.md", "related assets/b.md"]

def test_adopt_and_create_are_exclusive(brain):
    with pytest.raises(SystemExit) as exc:
        main(["asset", str(brain), "x", "--bundle", "b", "--adopt", "assets/a.md", "--create"])
    assert exc.value.code == 2
```

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/test_braincli.py -q -k asset`
Expected: argparse errors (`invalid choice: 'asset'`).

- [ ] **Step 3: Register the commands, handlers and help texts**

Help texts: `asset`: "Link asset pages to OKF bundles and import or refresh them"; `asset-framed`: "Mark an asset's How it works and change log as written"; `asset-relate`: "Record or remove a dependency between asset pages".

- [ ] **Step 4: Run the tests and the suite**

Run: `uv run pytest -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add scripts/okfmig/braincli.py tests/test_braincli.py
git commit -m "feat(second-brain): asset, asset-framed and asset-relate commands"
```

---

### Task 7: Validation of asset pages

**Files:**
- Modify: `scripts/okfmig/brainvalidate.py`
- Test: `tests/test_brainvalidate.py`

**Interfaces:**
- Consumes: `asset_pages` (Task 3).
- Produces: `_check_asset(brain, note, data, body, report)`, called from the per-page dispatch for `assets/` pages, and `_check_assets(brain, report)`, called from `validate_brain` after `_check_designs`.

Rules, exact messages:
- `<path>: an asset page needs a subtype` (error) when `subtype` is missing or empty.
- `<path>: ## Owner is missing` (warning) when `subtype` is `odc-service` and the body has no `## Owner`.
- `<path>: bundle_snapshot <value> is not an existing file under raw/` (error) when `okf_bundle` is set and `bundle_snapshot` is missing or does not resolve (`_resource_ok`).
- `<path>: depends_on <href> is not an asset page` (error).
- `bundle <name> is linked from <a> and <b>` (error).
- Paired `okf-track` markers, via `_check_markers`.

- [ ] **Step 1: Write the failing tests**

```python
def test_asset_needs_subtype(brain):
    write(brain, "assets/x.md", "---\ntype: asset\ntitle: X\ndescription: X.\ntags: []\n---\n\nX.\n")
    assert "assets/x.md: an asset page needs a subtype" in validate_brain(brain).errors

def test_odc_service_without_owner_warns(brain):
    write(brain, "assets/x.md", "---\ntype: asset\nsubtype: odc-service\ntitle: X\ndescription: X.\ntags: [odc-service]\n---\n\nX.\n")
    assert "assets/x.md: ## Owner is missing" in validate_brain(brain).warnings

def test_bundle_linked_twice(brain, okf):
    ...  # two pages, same okf_bundle and a valid bundle_snapshot each
    assert "bundle example-service is linked from assets/a.md and assets/b.md" in validate_brain(brain).errors

def test_depends_on_must_be_asset(brain):
    ...  # depends_on: [../concepts/c.md] with that concept present
    assert "assets/a.md: depends_on ../concepts/c.md is not an asset page" in validate_brain(brain).errors

def test_imported_page_is_valid(brain, okf):
    ...  # run_assets first import on a HAND page, then validate: no errors
```

Write the `...` setups fully with the Task 2 to 4 fixtures.

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/test_brainvalidate.py -q -k asset`
Expected: 4 failures (the import test may already pass).

- [ ] **Step 3: Implement the rules**

- [ ] **Step 4: Run the tests and the suite**

Run: `uv run pytest -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add scripts/okfmig/brainvalidate.py tests/test_brainvalidate.py
git commit -m "feat(second-brain): validate asset pages"
```

---

### Task 8: The plugin command, Claude's rules, README and version

**Files:**
- Create: `commands/brain-asset.md`
- Modify: `skills/ingest/references/tracking.md` (new `## Assets` section)
- Modify: `README.md` (command table, settings table, new "Importing assets" section, contributors "Assets" paragraph)
- Modify: `../../README.md` (plugin table: add `brain-asset`)
- Modify: `.claude-plugin/plugin.json`, `../../.claude-plugin/marketplace.json` (version `0.7.0`), `tests/test_docs.py` (expected version)
- Test: `tests/test_docs.py`

**Interfaces:**
- Consumes: the CLI lines of Task 6.

- [ ] **Step 1: Bump the expected version in `test_docs.py` to `0.7.0` and add**

```python
def test_brain_asset_command_runs_framed_and_validate():
    text = (ROOT / "commands" / "brain-asset.md").read_text(encoding="utf-8")
    assert text.index('okf_brain.py" asset ') < text.index('okf_brain.py" asset-framed') < text.index('okf_brain.py" validate')
```

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/test_docs.py -q`
Expected: failures (version, missing command file, README lacks `assets.okf_bundles`).

- [ ] **Step 3: Write `commands/brain-asset.md`**

Front matter: `description: Import an asset's OKF bundle into the second brain, create a missing asset page, or refresh every linked asset`; `argument-hint: [<asset>] [--bundle NAME] [--adopt PAGE | --create] [--depends-on ASSET | --undepend ASSET]`. Body, in the style of `commands/brain-track.md`:
1. Brain path from `SECOND_BRAIN`, as in `brain-track.md`.
2. `--depends-on`/`--undepend`: run `asset-relate` without `--inferred`, report, stop.
3. Run `asset "<brain>" $ARGUMENTS`. On `refused: assets.okf_bundles is not set`, tell the user to set it to their okf-bundles checkout in `.okf/brain.yaml` and to generate the bundle there with `/okf-operations:bootstrap <repo>` first. Show `warning:` and `failed:` lines.
4. `adopt?` blocks: `AskUserQuestion` per ref, one option per hit plus "Create a new page"; re-run with `--adopt PAGE` or `--create`.
5. Read `${CLAUDE_PLUGIN_ROOT}/skills/ingest/references/tracking.md` (Assets) once, then per asset: `needs catalog` (catalog half), `needs change entry`, `needs summary` (How it works, Dependencies, `asset-relate --inferred`), then `asset-framed`.
6. Run `validate` and fix every error. Report per asset: created, imported, changed (with the entry text), unchanged, failed.
7. Once per run, when the brain `CLAUDE.md` still has hand-written asset bullets above the generated section, say they now repeat the schema and may be deleted (never edit them).

- [ ] **Step 4: Write the `## Assets` rules in `tracking.md`**

Cover, from the spec: the catalog half (description, aliases, subtype and tag or ask, `backstage` only when the site is known, `## Purpose`, `## Owner` via `similar` over `areas/` with one clear hit or ask, the area's `## Assets`, the review per `review.mode`); `## How it works` (a map, not a copy: components and data flow, then entry points, owned data, external dependencies, architecture rules, "where to look" links to the snapshot's area `index.md` files; cite the snapshot file each claim comes from; no embedded diagrams; rewrite whole each time; "distill, do not improve"); `## Dependencies` (one cited line per asset used, linked when the page exists; `asset-relate --inferred` for linked ones, `--undepend --inferred` for inferred ones the bundle no longer supports, skip pinned pairs); change entries (`diff -ru` skipping `.okf-docs/status.json` and `log.md`; `- <today>, code <old7> → <new7>: <what changed>. [n]` citing the new snapshot's `overview.md`; `wording only, no change to the asset`; never edit earlier entries); never write inside `okf-track` markers or the script-owned frontmatter.

- [ ] **Step 5: Update the READMEs**

Plugin README: command table row for `/second-brain:brain-asset` (example `/second-brain:brain-asset example-service --bundle Example.Service`); settings row `assets.okf_bundles`; an "Importing assets" section covering what an asset page holds, generating a bundle with okf-bundles first, the snapshot folder, the Obsidian Excluded files tip for `raw/okf-bundles/`, and that coding agents read the bundle; a contributors paragraph on `bundle.py`, `assetpage.py`, `assettrack.py` and the three script commands. Root README: add `brain-asset` to the second-brain commands.

- [ ] **Step 6: Bump the version to `0.7.0` in both manifests**

- [ ] **Step 7: Run the suite and lint**

Run: `uv run pytest -q && uv run ruff check scripts tests && uv run black --check scripts tests`
Expected: all pass, no lint findings.

- [ ] **Step 8: Commit**

```bash
git add commands/brain-asset.md skills/ingest/references/tracking.md README.md ../../README.md .claude-plugin/plugin.json ../../.claude-plugin/marketplace.json tests/test_docs.py
git commit -m "feat(second-brain): /second-brain:brain-asset command and docs (v0.7.0)"
```
