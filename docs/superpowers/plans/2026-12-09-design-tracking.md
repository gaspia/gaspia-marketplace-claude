# Design Tracking Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Track the Architecture Designs (ADs) of tracked milestones and initiatives as `design` pages: found from HLD items or attached by URL, snapshotted with their images on every content change, summarised and change-logged by Claude, related to each other, and mined for decisions and concepts on request.

**Architecture:** `okfmig/confluence.py` wraps `koda tool confluence` behind an injectable fetcher. `okfmig/designsrc.py` finds design sources in an HLD issue. `okfmig/designsnap.py` stores images content-addressed and writes design snapshots. `okfmig/designpage.py` renders design page text. `okfmig/designtrack.py` owns design pages: refs, discovery and refresh inside a `track` run, attach and detach, relations, extraction bookkeeping. `tracking.py` calls it and links designs from milestone and initiative pages. `braincli.py`, `brainvalidate.py` and `commands/brain-track.md` gain the commands, rules and the Claude half.

**Tech Stack:** Python 3.14 via `uv`, stdlib, `ruamel.yaml`, pytest, Black and Ruff at line length 120.

**Spec:** `docs/superpowers/specs/2026-12-09-design-tracking-design.md` (builds on `docs/superpowers/specs/2026-11-20-initiative-tracking-design.md`).

All paths below are relative to `plugins/second-brain/`. Run commands from there: tests with `uv run pytest -q`, lint with `uv run ruff check scripts tests && uv run black --check scripts tests`.

## Global Constraints

- **The repo is public.** Fixtures are synthetic: `example.atlassian.net`, keys like `ABC-31`, page ids like `1000001`, people like `Ana Silva`, invented text and tiny generated PNG bytes. Never commit anything fetched from the real Confluence or Jira.
- `raw/` is immutable: snapshot and image files are created with mode `"x"` and never rewritten or deleted.
- Confluence only through `koda tool confluence get <page-id> --out <dir> --json` (reply `{pageId, spaceKey, title, url, version, content, warnings}`) and `koda tool confluence search --cql "id = <page-id>" --limit 1 --json` (reply `{results: [{lastModified, ...}]}`; its `author` is the creator and is never used).
- Jira attachments only through `koda tool jira workitem attachment download <KEY> --out <dir>`.
- Jira view fields gain `customfield_15827` ("Link to deliverable"). The HLD issue type is exactly `HLD`.
- New page type `design`, folder `designs/`. Design page sections in order: `## Summary`, `## Changes`, managed `## Source`, managed `## Related designs` (only when non-empty), managed `## Extracted` (only once extracted), notes `## Decisions`, `## Open questions`, then `# Citations`.
- First-seen change entry, exact: `- <YYYY-MM-DD>: first seen, v<N>.` (Confluence) or `- <YYYY-MM-DD>: first seen.` (Jira description).
- Unlinked design line in Source, exact: `No longer linked from any tracked milestone (as of <YYYY-MM-DD>).`
- Images stored at `raw/confluence/<pageId>/images/<sha256[:12]>-<original-name>` or `raw/jira/<KEY>/images/<sha256[:12]>-<original-name>`.
- Script output lines (exact prefixes): `needs summary: <path>`, `needs change entry: <path> <previous-snapshot> <new-snapshot>[ v<old> -> v<new>]`, `skipped: <KEY>: design on <Google Doc|other link>, not supported yet`, `images missing: <path>: <N>[ (<koda warning>)]`, `extract: <path> <latest-snapshot>[ previous: <snapshot>]`, `failed: <design-path-or-id>: <message>`.
- Exit codes: 0 ok, 1 refused or failed, 2 usage error. The full existing suite passes, with only the expected text changes (initiative pages gain a `## Designs` block).
- Plain punctuation in docs and output: no em dashes.

## Review Focus

1. **Confluence link forms.** `/wiki/spaces/K/pages/123/Title`, `/wiki/pages/viewpage.action?pageId=123`, with `#anchor` or trailing punctuation, all give page id `123`; a tiny link (`/wiki/x/AbC`) has no id and is reported `skipped: ... other link`. Test in Task 3.
2. **One AD reached twice in one run** (two HLDs, or two VMs, or an HLD plus `--design`): one page, one fetch, both milestones listed. Test in Task 6.
3. **Image references koda writes** may be absolute or relative to `--out`, and names may contain spaces or parentheses; each must be stored and relinked, and only references that do not resolve count as missing. Test in Task 4.
4. **A second refresh the same day with new content** writes `<date>-2.md` and reuses unchanged images. Test in Task 4.
5. **Hand-written text survives refresh.** Change entries Claude wrote, notes sections and the Summary are byte-for-byte unchanged when only managed blocks change; a source title change updates `title` but never renames the file. Test in Task 6.

---

### Task 1: The `design` page type

**Files:**
- Modify: `scripts/okfmig/brain.py` (`WIKI_FOLDERS`)
- Modify: `scripts/okfmig/templates/schema.md` (folder list and type table)
- Modify: `skills/ingest/references/page-types.md` (new `### design`; `### decision` gains `superseded`, `superseded_by`, `## Design`)
- Modify: `scripts/okfmig/trackpage.py` (`MANAGED`, `_FRAMES`)
- Modify: `scripts/okfmig/tracking.py` (`_Run._blocks` returns `"designs": "None.\n"` for initiatives, so compose finds every managed block; Task 7 fills it)
- Test: `tests/test_brain.py`, `tests/test_trackpage.py`

**Interfaces:**
- Produces: `WIKI_FOLDERS["designs"] == "design"`; `trackpage.DESIGN_FRAME = ("Summary", "Changes")`; `MANAGED["design"] = (("Source", "source"), ("Related designs", "related"), ("Extracted", "extracted"))`; `MANAGED["initiative"]` gains `("Designs", "designs")` after `value-milestones`; `_FRAMES["design"] = DESIGN_FRAME`, so `replace_block` and `frame_headings_present` accept kind `"design"`.

- [ ] **Step 1: Write the failing tests**

```python
def test_init_creates_designs_folder(tmp_path):
    init_brain(tmp_path / "b")
    assert (tmp_path / "b" / "designs").is_dir()
    assert "`designs/`" in (tmp_path / "b" / "CLAUDE.md").read_text(encoding="utf-8")

def test_design_blocks_insert_after_changes():
    body = "## Summary\n\nText.\n\n## Changes\n\n- 2026-12-09: first seen, v3.\n\n## Decisions\n\nD.\n"
    out = replace_block(body, "design", "Source", "source", "S.\n")
    assert out.index("## Source") > out.index("- 2026-12-09") and out.index("## Source") < out.index("## Decisions")

def test_initiative_gets_designs_block_after_value_milestones():
    body = skeleton("initiative", date(2026, 12, 9))
    assert body.index("okf-track:designs") > body.index("okf-track:value-milestones")
```

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/test_brain.py tests/test_trackpage.py -q`
Expected: 3 failures (`designs` missing, KeyError `design`, no designs marker).

- [ ] **Step 3: Implement the registrations above and the docs text**

`page-types.md` `### design`: created only by `track`; sections as in Global Constraints; ingest may add to `## Decisions` and `## Open questions` only, never to Summary, Changes or managed blocks. `### decision`: optional `superseded: <date>` and `superseded_by: <page>` frontmatter, the first line under `## Decision` (`Superseded on <date> by [<new>](...), per [<design>](...) v<N>.` or `Dropped from [<design>](...) v<N> on <date>.`), optional `## Design` link; `status` keeps meaning `inferred` only.

- [ ] **Step 4: Run the full suite**

Run: `uv run pytest -q`
Expected: PASS, except existing tests asserting exact initiative page text; update those expectations to include the `## Designs` block reading `None.`.

- [ ] **Step 5: Commit**

```bash
git add -A scripts skills tests && git commit -m "feat(design): design page type and blocks"
```

### Task 2: Jira deliverable field and attachment download

**Files:**
- Modify: `scripts/okfmig/jira.py`
- Modify: `tests/jirafake.py`
- Create: `tests/fixtures/jira/HLD-31.json`, `HLD-32.json`, `HLD-33.json`, `HLD-34.json`, `tests/fixtures/jira/attachments/HLD-33/flow.png`
- Test: `tests/test_jira.py`

**Interfaces:**
- Produces: `VIEW_FIELDS` ends with `,customfield_15827`; `Issue.deliverable: str | None` (last field, default `None`), the first http(s) URL in the field's value (string or ADF; trailing `.,;:!?` and an unbalanced `)` trimmed); `first_url(text: str) -> str | None`; `Fetcher.download_attachments(self, key: str, out: Path) -> None`; `KodaFetcher.download_attachments` runs `attachment download <key> --out <out>`, raising `JiraError` like `_run` (no JSON parsing). `FakeFetcher.download_attachments` copies `fixtures/jira/attachments/<key>/*` into `out` (nothing when absent; raises `JiraError("boom")` for keys in `fail`).
- Fixtures (all parented to `ABC-10`, type `HLD`, added to `search-ABC-10.json` with `"Type": "HLD"`): `HLD-31` deliverable `https://example.atlassian.net/wiki/spaces/ARCH/pages/1000001/Status+Rollup+AD`; `HLD-32` no deliverable, description with an inlineCard to page `1000002` and a link mark to `https://docs.google.com/document/d/abc`; `HLD-33` no deliverable, description text with a `mediaSingle` whose media `attrs.alt` is `flow.png`; `HLD-34` deliverable a Google Doc URL. `DES-3` stays as is (Done, empty description).

- [ ] **Step 1: Write the failing tests**

```python
def test_deliverable_first_url_trimmed():
    raw = {"key": "HLD-31", "fields": {"customfield_15827": "See https://example.atlassian.net/wiki/x/1)."}}
    assert parse_issue(raw).deliverable == "https://example.atlassian.net/wiki/x/1"

def test_deliverable_in_adf_value():
    value = {"type": "doc", "content": [{"type": "paragraph", "content": [{"type": "inlineCard", "attrs": {"url": "https://example.atlassian.net/wiki/spaces/A/pages/7/T"}}]}]}
    assert parse_issue({"key": "X-1", "fields": {"customfield_15827": value}}).deliverable.endswith("/pages/7/T")

def test_view_fields_include_deliverable():
    assert VIEW_FIELDS.split(",")[-1] == "customfield_15827"
```

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/test_jira.py -q`
Expected: FAIL (`deliverable` attribute missing).

- [ ] **Step 3: Implement the fields, `first_url`, `download_attachments` and fixtures above**

`first_url` searches `json.dumps(value)` when the value is not a string.

- [ ] **Step 4: Run the full suite**

Run: `uv run pytest -q`
Expected: PASS (new fixtures do not change existing milestone output except new `## Design work` lines for the HLDs; update those expectations).

- [ ] **Step 5: Commit**

```bash
git add -A scripts tests && git commit -m "feat(design): jira deliverable field and attachment download"
```

### Task 3: Confluence access and design discovery

**Files:**
- Create: `scripts/okfmig/confluence.py`, `scripts/okfmig/designsrc.py`
- Create: `tests/confluencefake.py`, `tests/fixtures/confluence/1000001.json`, `1000002.json`, `tests/fixtures/confluence/images/1000001/arch diagram (v2).png`
- Test: `tests/test_confluence.py`, `tests/test_designsrc.py`

**Interfaces:**
- Produces (`confluence.py`): `class ConfluenceError(Exception)`; `ConfluencePage(page_id: str, title: str, url: str, version: int, content: str, warnings: tuple[str, ...], raw: dict)` frozen; `class ConfluenceFetcher(Protocol)` with `get(self, page_id: str, out: Path) -> dict` and `last_modified(self, page_id: str) -> str | None` (`YYYY-MM-DD` of the first result's `lastModified`, `None` when no result); `KodaConfluence` implementing both; `get_page(fetcher, page_id, out) -> ConfluencePage`; `page_id_of(url: str) -> str | None` (`/pages/<digits>` or `pageId=<digits>`, only on `.atlassian.net/wiki/` URLs).
- Produces (`designsrc.py`): `DesignSource(kind: str, id: str, url: str | None)` frozen, kind `"confluence"` (id = page id) or `"jira"` (id = HLD key); `Skipped(hld: str, what: str)` with what `"Google Doc"` or `"other link"`; `sources_of(hld: Issue) -> tuple[list[DesignSource], list[Skipped]]`.
- `FakeConfluence(dir: Path, fail: set[str] = frozenset(), modified: dict[str, str] | None = None)`: `get` loads `<id>.json`, copies `images/<id>/*` into `out`, replaces `{OUT}` in `content` with `str(out)`, records `calls`; `last_modified` returns `modified.get(id)`.

`sources_of` rules, first that applies: deliverable is Confluence with a page id → that page; deliverable is a Google Doc → `Skipped(key, "Google Doc")`; deliverable is any other URL (tiny Confluence links included) → `Skipped(key, "other link")`; the description links Confluence pages (link marks, `inlineCard`/`blockCard` `attrs.url`, bare URLs in text) → each distinct page id in document order, plus a `Skipped` per Google Doc link; the description links only Google Docs → those `Skipped`; non-empty description → `DesignSource("jira", key, None)`; else nothing.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("url", [
    "https://example.atlassian.net/wiki/spaces/ARCH/pages/123/Title",
    "https://example.atlassian.net/wiki/spaces/ARCH/pages/123/Title#Solution",
    "https://example.atlassian.net/wiki/pages/viewpage.action?pageId=123",
])
def test_page_id_forms(url):
    assert page_id_of(url) == "123"

def test_tiny_link_has_no_id():
    assert page_id_of("https://example.atlassian.net/wiki/x/AbC") is None

def test_sources_of_fixtures(fix):  # fix: issues parsed from tests/fixtures/jira
    assert sources_of(fix["HLD-31"]) == ([DesignSource("confluence", "1000001", ANY_URL)], [])
    assert sources_of(fix["HLD-32"]) == ([DesignSource("confluence", "1000002", ANY_URL)], [Skipped("HLD-32", "Google Doc")])
    assert sources_of(fix["HLD-33"]) == ([DesignSource("jira", "HLD-33", None)], [])
    assert sources_of(fix["HLD-34"]) == ([], [Skipped("HLD-34", "Google Doc")])
    assert sources_of(fix["DES-3"]) == ([], [])

def test_tiny_deliverable_is_other_link():
    assert sources_of(issue_with(deliverable="https://example.atlassian.net/wiki/x/AbC"))[1] == [Skipped("X-1", "other link")]

def test_get_page_parses(tmp_path):
    page = get_page(FakeConfluence(CONF), "1000001", tmp_path)
    assert (page.version, page.title) == (17, "Status Rollup AD") and str(tmp_path) in page.content
```

(`ANY_URL` is a helper object equal to any string; `issue_with` builds an `Issue` from keyword overrides.)

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/test_confluence.py tests/test_designsrc.py -q`
Expected: FAIL (modules missing).

- [ ] **Step 3: Implement `confluence.py`, `designsrc.py` and the fake**

`KodaConfluence` mirrors `KodaFetcher._run` (first stderr line as the error, `koda not found on PATH`, invalid JSON).

- [ ] **Step 4: Run the tests**

Run: `uv run pytest tests/test_confluence.py tests/test_designsrc.py -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add -A scripts tests && git commit -m "feat(design): confluence fetcher and design discovery"
```

### Task 4: Images and design snapshots

**Files:**
- Create: `scripts/okfmig/designsnap.py`
- Modify: `scripts/okfmig/adf.py` (optional image map), `scripts/okfmig/jirasnap.py` (pass it through)
- Test: `tests/test_designsnap.py`, `tests/test_adf.py`

**Interfaces:**
- Consumes: `ConfluencePage` (Task 3), `Issue` (Task 2).
- Produces: `adf_to_md(doc, images: dict[str, str] | None = None)` renders a media node whose `attrs.alt` (else `attrs.id`) is a key of `images` as `![<alt>](<href>)`, else `[image]` as today; `adf.media_names(doc) -> list[str]`; `description_md(issue, images=None)` and `write_snapshot(brain, issue, kids, today, images=None)` pass it through.
- Produces (`designsnap.py`): `DesignSnapshot(md_path: str, json_path: str, created: bool, content_sha256: str, missing_images: int)` frozen; `store_images(brain: Path, folder: str, files: Iterable[Path]) -> dict[Path, str]` (brain-relative raw folder in, each file to its stored path relative to `folder`, `images/<sha12>-<name>`; existing identical file reused, never rewritten); `link_images(markdown: str, out: Path, stored: dict[Path, str]) -> tuple[str, int]` (rewrites `![alt](target)` whose target, absolute or relative to `out`, is a stored file; returns the count of image references left unresolved); `write_confluence_snapshot(brain, page, out, last_modified, today) -> DesignSnapshot`; `write_jira_design_snapshot(brain, issue, out, today) -> DesignSnapshot`; `latest_design_snapshot(brain, kind, id) -> str | None`.

Confluence snapshot: `raw/confluence/<pageId>/<date>[-n].md` (`# <title>`, `- Confluence: <url>`, `- Version: <N>`, `- Last modified: <date or unknown>`, blank line, the relinked content with headings demoted as `jirasnap._demote` does) and `.json` (`{"page": raw, "last_modified": ..., "content_sha256": ...}`). `content_sha256` is the sha256 of the relinked content only. A new snapshot is written only when `content_sha256` differs from the latest `.json`'s; otherwise the latest is returned with `created=False`. Jira design: download attachments is the caller's job; this stores `out`'s files under `raw/jira/<KEY>/images/`, maps them by file name, calls `write_snapshot(..., images=...)`, and hashes `description_md(issue, images)`. `missing_images` for Jira is `len(media_names) - matched`.

- [ ] **Step 1: Write the failing tests**

```python
def test_images_stored_content_addressed_and_relinked(brain, tmp_path):
    out = staged(tmp_path, {"arch diagram (v2).png": PNG_A})  # writes files into tmp_path/out
    page = page_with(content=f"Intro\n\n![arch]({out / 'arch diagram (v2).png'})\n\n![gone](missing.png)\n")
    snap = write_confluence_snapshot(brain, page, out, "2026-12-08", TODAY)
    text = (brain / snap.md_path).read_text(encoding="utf-8")
    assert re.search(r"!\[arch\]\(images/[0-9a-f]{12}-arch%20diagram%20%28v2%29\.png\)|!\[arch\]\(<images/[0-9a-f]{12}-arch diagram \(v2\)\.png>\)", text)
    assert snap.missing_images == 1

def test_relative_targets_resolve_against_out(brain, tmp_path): ...  # "![a](a.png)" with out/a.png stored, missing 0

def test_same_content_new_version_no_snapshot(brain, tmp_path):
    first = write_confluence_snapshot(brain, page_with(version=14), out, None, TODAY)
    again = write_confluence_snapshot(brain, page_with(version=17), out, None, NEXT)
    assert again.created is False and again.md_path == first.md_path

def test_same_day_change_gets_suffix_and_reuses_images(brain, tmp_path):
    a = write_confluence_snapshot(brain, page_with(content=TEXT_1 + IMG), out, None, TODAY)
    b = write_confluence_snapshot(brain, page_with(content=TEXT_2 + IMG), out, None, TODAY)
    assert b.md_path.endswith(f"{TODAY.isoformat()}-2.md")
    assert len(list((brain / "raw/confluence/1000001/images").iterdir())) == 1

def test_diagram_only_change_is_a_change(brain, tmp_path): ...  # same text, PNG_B instead of PNG_A -> created, new sha

def test_jira_media_linked_to_attachment(brain, tmp_path):
    snap = write_jira_design_snapshot(brain, issue("HLD-33"), out_with("flow.png"), TODAY)
    assert "![flow.png](images/" in (brain / snap.md_path).read_text(encoding="utf-8") and snap.missing_images == 0

def test_adf_media_without_map_unchanged():
    assert adf_to_md(MEDIA_DOC) == "[image]\n"
```

(The relink test accepts either percent-encoding or angle-bracket targets; pick one in the implementation and tighten the assertion to it.)

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/test_designsnap.py tests/test_adf.py -q`
Expected: FAIL (module missing; new ADF test fails).

- [ ] **Step 3: Implement the functions above**

Files are opened with mode `"x"`; json first, md last, as in `jirasnap.write_snapshot`.

- [ ] **Step 4: Run the tests**

Run: `uv run pytest tests/test_designsnap.py tests/test_adf.py tests/test_jirasnap.py -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add -A scripts tests && git commit -m "feat(design): content-addressed images and design snapshots"
```

### Task 5: Design page text

**Files:**
- Create: `scripts/okfmig/designpage.py`
- Modify: `scripts/okfmig/trackpage.py` (`render_design_work`, new `render_initiative_designs`)
- Test: `tests/test_designpage.py`, `tests/test_trackpage.py`

**Interfaces:**
- Produces: `design_skeleton(first_seen: date, version: int | None) -> str` (Summary heading, Changes with the first-seen entry, then the `source` managed block; no related or extracted block); `render_source(*, kind: str, url: str | None, version: int | None, last_modified: str | None, asof: date, snapshot_href: str, owners: list[tuple[str, str]], hlds: list[tuple[str, str | None, str]], unlinked: bool) -> str` (owners are `(title, href)` of milestones and initiatives; hlds are `(key, jira_url or None, status)`; text as in the spec's `## Source` example, the last-modified clause omitted when `None`, the unlinked line from Global Constraints prepended when `unlinked`); `render_related(part_of: tuple[str, str, bool] | None, parts: list[tuple[str, str, bool]], related: list[tuple[str, str, bool]]) -> str` (each `(title, href, inferred)`, lines `Part of: ...`, `Parts: ...`, `Related: ...`, ` (inferred)` suffix, empty string when all are empty); `render_extracted(entries: list[tuple[str, str, bool]], last: date, version: int | None) -> str` (`- [title](href)` with ` (superseded)`, then `Last extracted <date>, from v<N>.`; `from the Jira description` when version is `None`); `set_block(body: str, heading: str, name: str, content: str) -> str` (calls `replace_block(body, "design", ...)` but removes an existing block, heading included, and inserts nothing when `content` is empty).
- `render_design_work(kids, settings, designs: dict[str, list[tuple[str, str]]] | None = None, attached: list[tuple[str, str]] = ())`: an HLD key in `designs` gets ` → [design](href)` per design (titles not repeated); attached designs follow as `- Design (attached): [<title>](<href>)`. Hrefs are computed by the caller.
- `render_initiative_designs(designs: list[tuple[str, str, list[tuple[str, str]]]]) -> str`: `- [<title>](<href>)` per design with its parts indented `  - [<title>](<href>)`; `None.\n` when empty.

- [ ] **Step 1: Write the failing tests**

```python
def test_skeleton_first_seen():
    text = design_skeleton(date(2026, 11, 28), 14)
    assert "## Changes\n\n- 2026-11-28: first seen, v14.\n" in text and "okf-track:source" in text
    assert "okf-track:related" not in text

def test_source_without_last_modified():
    text = render_source(kind="confluence", url=U, version=17, last_modified=None, asof=TODAY, snapshot_href="../raw/confluence/1000001/2026-12-09.md", owners=[("XY-M1.2.1 Example Milestone", "../milestones/m.md")], hlds=[("HLD-31", None, "In Review")], unlinked=False)
    assert text.startswith("[Confluence](https://example.atlassian.net/wiki/spaces/ARCH/pages/1000001/Status+Rollup+AD) v17 (as of 2026-12-09")
    assert "last modified" not in text and "HLD: HLD-31, In Review." in text

def test_unlinked_line():
    assert render_source(..., unlinked=True).startswith("No longer linked from any tracked milestone (as of 2026-12-09).")

def test_set_block_removes_empty_related():
    body = set_block(design_skeleton(TODAY, 1), "Related designs", "related", "Related: [B](b.md)\n")
    assert "okf-track:related" in body
    assert "okf-track:related" not in set_block(body, "Related designs", "related", "")

def test_design_work_links_designs():
    out = render_design_work(KIDS, SETTINGS, {"HLD-31": [("Status Rollup AD", "../designs/status-rollup-ad.md")]}, [("Extra AD", "../designs/extra-ad.md")])
    assert "HLD-31 HLD: " in out and "→ [design](../designs/status-rollup-ad.md)" in out
    assert out.rstrip().endswith("- Design (attached): [Extra AD](../designs/extra-ad.md)")
```

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/test_designpage.py tests/test_trackpage.py -q`
Expected: FAIL

- [ ] **Step 3: Implement the functions above**

Jira text and titles go through `trackpage.safe` and link text escaping as the other managed blocks do.

- [ ] **Step 4: Run the tests**

Run: `uv run pytest tests/test_designpage.py tests/test_trackpage.py -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add -A scripts tests && git commit -m "feat(design): design page rendering"
```

### Task 6: Designs in a track run

**Files:**
- Create: `scripts/okfmig/designtrack.py`
- Modify: `scripts/okfmig/tracking.py` (call into designs; Design work and Designs blocks; design refs; log; result fields)
- Modify: `scripts/okfmig/braincli.py` (`track` output, Confluence fetcher factory)
- Test: `tests/test_design_run.py`, `tests/test_braincli.py`

**Interfaces:**
- Consumes: Tasks 2 to 5.
- Produces:
  - `DesignPage(path: str, kind: str, id: str, title: str, aliases: tuple[str, ...], meta: dict)`; `design_pages(brain) -> list[DesignPage]` (pages in `designs/` with `design_source` and `confluence` or `hld`); `resolve_design(brain, ref) -> DesignPage | None` (alias, title, stem, Confluence page id or URL; several hits → `TrackError` listing them; none → `None`).
  - `track(..., *, now=None, confluence: ConfluenceFetcher | None = None)`. With `confluence=None`, a Confluence design is reported `failed: <page-id>: no Confluence access`.
  - `TrackResult` gains `needs_summary: list[str]`, `needs_change: list[str]` (each the full text after `needs change entry: `), `skipped: list[str]`, `images_missing: list[str]`.
  - `TrackOptions` gains `design: str | None = None`, `no_design: str | None = None`, `extract: bool = False` (used in Tasks 7 and 9).
  - `braincli.CONFLUENCE_FACTORY = KodaConfluence`, patched in tests like `FETCHER_FACTORY`.
- Frontmatter written by the script (spec's Frontmatter section), plus my calls: `attached: [<owner paths>]` (owners added by `--design`, kept across refreshes), `changes_snapshot` and `changes_version` (the snapshot and version the last change entry was written up to). At creation the script sets `changes_sha256`, `changes_snapshot`, `changes_version` to the first snapshot (the first-seen entry is its own), leaves `summary_sha256` unset.

Run order inside `track`: after `run.plan()`, `DesignRun.discover(pages)` reads the HLD children of each planned milestone from `run.fetch.subtree` (status not in `closed_statuses`), applies `sources_of`, adds attached designs of each planned milestone or initiative, fetches each distinct source once (Confluence into a temp `--out` dir, plus `last_modified`; Jira: `download_attachments` of the HLD), and names new pages (kebab of the Confluence title or HLD summary, unique in `designs/`). Milestone and initiative blocks then render with the design links. After `run.write_all`, `DesignRun.write_all()` writes snapshots then pages, atomically per design; `designs/index.md` is regenerated and `TRACKED` root index linking covers `designs`. A design whose owners from this run's refreshed VMs drop to none (and no attached owner) gets the unlinked line and is not fetched on later runs. A design ref refreshes the design's owners but writes only that design page among designs. Log: the run's summary line gains `, <n> designs changed, <m> created` and a sub-bullet per changed design (`* **Track**: <stem> v14 -> v17`, or `<stem> changed` for Jira designs).

- [ ] **Step 1: Write the failing tests**

```python
def test_discovered_designs_created(brain, fix, conf):
    result, _ = run(brain, "ABC-10", fix, confluence=conf)
    page = "designs/status-rollup-ad.md"
    assert f"created {page}" in result.lines and meta(brain, page)["confluence_version"] == 17
    assert meta(brain, page)["milestones"] == ["../milestones/xy-m1-2-1-example-milestone.md"]
    assert "skipped: HLD-34: design on Google Doc, not supported yet" in [f"skipped: {s}" for s in result.skipped]
    assert "→ [design](../designs/status-rollup-ad.md)" in read(brain, MS)
    assert page in result.needs_summary and not result.needs_change

def test_content_change_needs_change_entry(brain, fix, conf):
    run(brain, "ABC-10", fix, confluence=conf); mark_design_framed(brain, "status-rollup-ad")
    edit_page(conf, "1000001", version=19, content="Changed.\n")
    result, _ = run(brain, "ABC-10", fix, NEXT, confluence=conf)
    assert result.needs_change == ["designs/status-rollup-ad.md raw/confluence/1000001/2026-11-20.md raw/confluence/1000001/2026-11-21.md v17 -> v19"]

def test_version_bump_same_content_only_refreshes(brain, fix, conf): ...  # no new snapshot, no needs lines, version updated

def test_one_page_two_hlds_one_fetch(brain, fix, conf):  # Review Focus 2
    point_hld_at(fix, "HLD-32", "1000001")
    _, _ = run(brain, "ABC-10", fix, confluence=conf)
    assert conf.calls.count("get 1000001") == 1 and sorted(meta(brain, "designs/status-rollup-ad.md")["hld"]) == ["HLD-31", "HLD-32"]

def test_handwritten_text_kept_and_no_rename(brain, fix, conf):  # Review Focus 5
    run(brain, "ABC-10", fix, confluence=conf)
    append(brain, "designs/status-rollup-ad.md", summary="My summary.", change="- 2026-11-20, v17: note.", notes="## Decisions\n\nMine.\n")
    edit_page(conf, "1000001", title="Renamed AD", version=18)
    run(brain, "ABC-10", fix, NEXT, confluence=conf)
    text = read(brain, "designs/status-rollup-ad.md")
    assert "My summary." in text and "- 2026-11-20, v17: note." in text and "Mine." in text
    assert meta(brain, "designs/status-rollup-ad.md")["title"] == "Renamed AD"

def test_confluence_failure_fails_design_only(brain, fix, conf_failing):
    result, _ = run(brain, "ABC-10", fix, confluence=conf_failing)
    assert any(f.startswith("1000001: ") for f in result.failed) and (brain / MS).exists()

def test_unlinked_design_kept(brain, fix, conf): ...  # remove HLD-31 from search, refresh: unlinked line, not fetched next run
def test_missing_images_reported(brain, fix, conf): ...  # warnings + unresolved ref -> images_missing entry; page written
def test_jira_description_design(brain, fix, conf): ...  # HLD-33 -> designs/<hld summary>.md, image under raw/jira/HLD-33/images/
def test_design_ref_refreshes_only_that_design(brain, fix, conf): ...
def test_cli_prints_design_lines(...): ...  # needs summary / needs change entry / skipped / images missing lines
```

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/test_design_run.py -q`
Expected: FAIL

- [ ] **Step 3: Implement `designtrack.py` and the `tracking.py` and `braincli.py` changes**

Reuse `tracking._index`, `_log`, `_href`, `_day` and `set_fields`; `designtrack` imports from `tracking`, never the other way except the `DesignRun` entry points.

- [ ] **Step 4: Run the full suite**

Run: `uv run pytest -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add -A scripts tests && git commit -m "feat(design): track designs of tracked milestones"
```

### Task 7: Attach, detach, initiative designs, `track-framed` for designs

**Files:**
- Modify: `scripts/okfmig/designtrack.py`, `scripts/okfmig/tracking.py`, `scripts/okfmig/braincli.py`
- Test: `tests/test_design_attach.py`

**Interfaces:**
- Produces: `--alias NAME` accepted with a design ref (alias uniqueness checked across tracked and design pages, as `_check_alias` does today); `--design URL` and `--no-design DESIGN` on `track` (`TrackOptions.design`, `.no_design`); `mark_design_framed(brain, ref) -> str` sets `summary_sha256`, `changes_sha256` to `content_sha256` and `changes_snapshot`, `changes_version` to `snapshot`, `confluence_version`; CLI `track-framed` tries `resolve_design` first, then `mark_framed`.

Rules: `--design` needs a ref that is a VM or an initiative, and a URL with a page id; refused (exit 1) otherwise, or when `koda` cannot read the page. Attaching adds the owner to `milestones` or `initiatives` and to `attached`. An initiative's designs render in its `## Designs` block via `render_initiative_designs`, parts from `part_of`. `--no-design` removes the owner from `attached` and the owner list; refused when the owner links the design through an HLD (`detach it in Jira`).

- [ ] **Step 1: Write the failing tests**

```python
def test_attach_to_vm_and_kept(brain, fix, conf):
    run(brain, "ABC-10", fix, confluence=conf, design="https://example.atlassian.net/wiki/spaces/ARCH/pages/1000009/Extra+AD")
    assert "- Design (attached): [Extra AD](../designs/extra-ad.md)" in read(brain, MS)
    run(brain, "ABC-10", fix, NEXT, confluence=conf)
    assert "extra-ad.md" in read(brain, MS)

def test_attach_to_initiative(brain, fix, conf):
    run(brain, "ABC-1", fix, confluence=conf, design=URL_9)
    assert "- [Extra AD](../designs/extra-ad.md)" in read(brain, INI)

def test_attach_same_page_to_two_vms(brain, fix, conf): ...  # milestones lists both
def test_attach_refused_for_epic_and_tiny_link(brain, fix, conf): ...  # TrackError
def test_detach(brain, fix, conf): ...  # owner gone; with no owner left -> unlinked line
def test_detach_hld_linked_refused(brain, fix, conf): ...
def test_track_framed_design(brain, fix, conf): ...  # needs summary cleared next run
def test_alias_on_design_and_conflict(brain, fix, conf): ...  # alias added; an alias of a milestone refused
```

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/test_design_attach.py -q`
Expected: FAIL

- [ ] **Step 3: Implement the options, rules and CLI flags**

- [ ] **Step 4: Run the full suite**

Run: `uv run pytest -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add -A scripts tests && git commit -m "feat(design): attach and detach designs, initiative designs"
```

### Task 8: Relations between designs

**Files:**
- Modify: `scripts/okfmig/designtrack.py`, `scripts/okfmig/braincli.py`
- Test: `tests/test_design_relate.py`

**Interfaces:**
- Produces: `relate(brain: Path, ref: str, other: str, how: str, inferred: bool) -> list[str]` with `how` in `"part_of" | "related" | "unrelate"`, returning every page whose text changed; CLI `track-relate <brain> <ref> (--part-of R | --related R | --unrelate R) [--inferred]` printing `related <path>` per changed page. Frontmatter per the spec (`part_of`, `part_of_inferred`, `related`, `related_inferred`, `relations_pinned`, all hrefs relative to the page).

Rules: `related` is written on both pages; `part_of` on the part only (a design has at most one; setting a new one replaces it); `unrelate` removes either relation in both directions. Without `--inferred` the pair is added to `relations_pinned` on both pages; with `--inferred` a pinned pair is refused (`TrackError`, exit 1) and the relation is marked inferred. A `part_of` that creates a cycle is refused. Every page involved gets its `## Related designs` block re-rendered with `set_block` (parts found by scanning `design_pages` for `part_of`). `track` re-renders this block on refresh too.

- [ ] **Step 1: Write the failing tests**

```python
def test_part_of_renders_both_sides(designs_brain):
    relate(designs_brain, "extra-ad", "status-rollup-ad", "part_of", False)
    assert "Part of: [Status Rollup AD](status-rollup-ad.md)" in read(designs_brain, "designs/extra-ad.md")
    assert "Parts: [Extra AD](extra-ad.md)" in read(designs_brain, "designs/status-rollup-ad.md")

def test_inferred_refused_on_pinned_pair(designs_brain):
    relate(designs_brain, "extra-ad", "status-rollup-ad", "unrelate", False)
    with pytest.raises(TrackError):
        relate(designs_brain, "extra-ad", "status-rollup-ad", "related", True)

def test_inferred_marked(designs_brain): ...  # " (inferred)" on both sides
def test_cycle_refused(designs_brain): ...
def test_unrelate_removes_block_when_empty(designs_brain): ...
```

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/test_design_relate.py -q`
Expected: FAIL

- [ ] **Step 3: Implement `relate` and the CLI**

- [ ] **Step 4: Run the tests**

Run: `uv run pytest tests/test_design_relate.py -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add -A scripts tests && git commit -m "feat(design): relations between designs"
```

### Task 9: Extraction bookkeeping

**Files:**
- Modify: `scripts/okfmig/designtrack.py`, `scripts/okfmig/tracking.py`, `scripts/okfmig/braincli.py`
- Test: `tests/test_design_extract.py`

**Interfaces:**
- Produces: `extract_target(brain, ref) -> tuple[str, str, str | None]` (page, latest snapshot, previous `extracted_snapshot` or `None`; refused when the ref is not a design); `track <brain> <design-ref> --extract` prints `extract: ...` and fetches nothing; `mark_extracted(brain: Path, ref: str, pages: list[str], today: date) -> str` sets `extracted_sha256`, `extracted_snapshot` and merges `pages` (brain-relative) into `## Extracted`, keeping earlier entries, reading `superseded` from each decision page; CLI `track-extracted <brain> <ref> <page>... [--today]` prints `extracted <path>`.

- [ ] **Step 1: Write the failing tests**

```python
def test_extract_prints_target_without_fetch(designs_brain, fix, conf):
    result, fetcher = run(designs_brain, "status-rollup-ad", fix, confluence=conf, extract=True)
    assert result.lines == ["extract: designs/status-rollup-ad.md raw/confluence/1000001/2026-11-20.md"]
    assert fetcher.calls == [] and conf.calls == []

def test_mark_extracted_merges(designs_brain):
    mark_extracted(designs_brain, "status-rollup-ad", ["decisions/use-events.md"], TODAY)
    mark_extracted(designs_brain, "status-rollup-ad", ["concepts/asset-catalog.md"], NEXT)
    text = read(designs_brain, "designs/status-rollup-ad.md")
    assert "use-events.md" in text and "asset-catalog.md" in text and "Last extracted 2026-11-21, from v17." in text

def test_superseded_marker(designs_brain): ...  # decision page with superseded: -> " (superseded)"
def test_previous_reported_after_extraction(designs_brain, fix, conf): ...
def test_extract_refused_for_milestone(designs_brain, fix, conf): ...
```

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/test_design_extract.py -q`
Expected: FAIL

- [ ] **Step 3: Implement the functions and CLI**

- [ ] **Step 4: Run the tests**

Run: `uv run pytest tests/test_design_extract.py -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add -A scripts tests && git commit -m "feat(design): extraction bookkeeping"
```

### Task 10: Validation

**Files:**
- Modify: `scripts/okfmig/brainvalidate.py`
- Test: `tests/test_brainvalidate.py`

**Interfaces:**
- Consumes: `design_pages` (Task 6).
- Produces errors: design page without `confluence` and `hld`; a `milestones` or `initiatives` entry that does not resolve, or none at all; `part_of` or `related` not resolving to a design page; a `part_of` cycle; a Confluence page id, or a Jira-description HLD, used by two design pages; `snapshot` or `extracted_snapshot` not under `raw/`; unpaired `okf-track` markers; a decision `superseded_by` that does not resolve. Duplicate aliases across tracked and design pages are errors (extend `_check_aliases`). Warnings: missing `## Summary` or `## Changes`.

- [ ] **Step 1: Write the failing tests**

One test per rule, each building a minimal brain with `init_brain` and hand-written pages, asserting the exact message, for example:

```python
def test_design_needs_owner(brain):
    write(brain, "designs/a.md", design_page(milestones=[]))
    assert "designs/a.md: a design page needs at least one milestone or initiative" in validate_brain(brain).errors

def test_two_designs_one_confluence_page(brain): ...  # "confluence page 1000001 is tracked by designs/a.md and designs/b.md"
def test_superseded_by_must_resolve(brain): ...       # "decisions/x.md: superseded_by ../decisions/y.md does not resolve"
```

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/test_brainvalidate.py -q`
Expected: FAIL

- [ ] **Step 3: Implement the rules**

- [ ] **Step 4: Run the full suite**

Run: `uv run pytest -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add -A scripts tests && git commit -m "feat(design): validate design pages and superseded decisions"
```

### Task 11: The Claude half, docs and release

**Files:**
- Modify: `commands/brain-track.md`, `skills/ingest/references/tracking.md`, `README.md`, `commands/brain-help.md` (only if it lists page types or tracking steps), `.claude-plugin/plugin.json` and `../../.claude-plugin/marketplace.json` (version `0.6.0`)
- Test: `tests/test_docs.py` (existing checks must pass)

**Interfaces:**
- Consumes: every output line in Global Constraints; `track-framed`, `track-relate`, `track-extracted`.

`brain-track.md`: argument hint `[<ref>] [--alias NAME] [--all-milestones] [--design URL] [--no-design DESIGN] [--part-of DESIGN | --related DESIGN | --unrelate DESIGN] [--extract]`; relation flags map to `track-relate` without `--inferred`; after `track`, per `needs change entry`: read both snapshots, `diff -u`, look at new or changed images, write the entry at the top of `## Changes` (date, versions, what changed in the design, `wording only, no change to the design` or `images now available, no change to the design` when that is all), cite the new snapshot, never edit earlier entries; per `needs summary`: read the Summaries of the other designs of the same owners and the designs the content links or names, record supported relations with `track-relate --inferred` (skip refusals), rewrite `## Summary` with the main architecture diagram embedded when there is one; then `track-framed`. With `extract:` lines, the extraction steps 1 to 6 of the spec's "The plugin command" section, ending with `track-extracted` and `validate`. Report designs created, changed (with the entry text), unchanged, skipped and images missing; when any were missing for lack of permission, tell the user once to run `koda tool atlassian auth login`. Never commit.

`tracking.md` gains the design reading rules (Summary content, change entry content, relation inference evidence). `README.md` documents designs, the new flags and the one-time sign-in for images.

- [ ] **Step 1: Update the docs and versions**

- [ ] **Step 2: Run the full suite and linters**

Run: `uv run pytest -q && uv run ruff check scripts tests && uv run black --check scripts tests`
Expected: PASS (Black's pre-existing failures on `vault.py`, `gitutil.py`, `ingest.py` excepted; no new ones).

- [ ] **Step 3: Commit**

```bash
git add -A . ../../.claude-plugin && git commit -m "docs(design): brain-track designs, README, v0.6.0"
```
