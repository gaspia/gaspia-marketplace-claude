# Initiative Tracking Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Track Jira initiatives and value milestones as `initiative` and `milestone` pages in the second brain, refreshed by one script command, framed by Claude, addressable by alias, adopting existing `project` pages.

**Architecture:** `okfmig/adf.py` converts Jira ADF to markdown. `okfmig/jira.py` wraps `koda` behind an injectable `Fetcher` and parses issues. `okfmig/jirasnap.py` writes dated immutable snapshots under `raw/jira/<KEY>/`. `okfmig/trackpage.py` owns page text: frontmatter updates, managed blocks, skeletons, rendering of the managed content. `okfmig/tracking.py` resolves refs and aliases, orchestrates a run (fetch, then per-page atomic writes, adoption, indexes, log). `braincli.py` gains `track` and `track-framed`; `brainvalidate.py` gains the tracked-page rules; `commands/brain-track.md` drives the Claude half (adopt prompts and framing).

**Tech Stack:** Python 3.14 via `uv`, stdlib (`subprocess`, `json`, `hashlib`, `re`, `dataclasses`), `ruamel.yaml`, pytest, Black and Ruff at line length 120.

**Spec:** `docs/superpowers/specs/2026-11-20-initiative-tracking-design.md`

All paths below are relative to `plugins/second-brain/`. Run commands from there.

## Global Constraints

- **The repo is public.** Test fixtures are synthetic: invented keys (`ABC-1`, `ABC-10`, `TEAMX-5`), people (`Ana Silva`), teams (`Team Alpha`), and text. Never commit JSON captured from the real Jira, and never commit snapshots from the user's brain.
- Reuse the `okfmig` package; no second entry script. Black and Ruff at 120.
- `raw/` is immutable: a snapshot file is never rewritten or deleted.
- Exit codes: 0 ok, 1 refused or failed, 2 usage or preflight error.
- Jira only through `koda tool jira workitem view <KEY> --fields <list> --json` and `koda tool jira workitem search <JQL> --limit 200 --json`. View fields: `summary,issuetype,status,parent,project,assignee,duedate,updated,description,customfield_15370`.
- Search output shape: `{"Issues": [{"Key", "Summary", "Status", "Assignee"}], "IsLast": bool}`. View output shape: `{"key": ..., "fields": {...}}`.
- Frame headings, exact and in order. Initiative: `North Star`, `Problem`, `Outcomes`, `Success Metrics`, `Context`, `Use Cases`. Milestone: `Problem`, `Outcomes`, `Use Cases`, `Success Metrics`.
- Empty frame section text, exact: `Not defined in the source (as of <YYYY-MM-DD>).`
- Notes headings, in order: `Timeline`, `People`, `Decisions`, `Open questions`.
- Settings defaults: `tracking.teams: []`, `tracking.project_teams: {}`, `tracking.closed_statuses: [Discarded, Cancelled, "Won't Do"]`.
- Team fallback strips a leading `R&D - ` from the project name.
- Plain punctuation in docs and output: no em dashes.
- The full existing suite passes unchanged.

## Review Focus

- Re-running `track` when nothing changed in Jira: no new snapshot, pages byte-identical, no log line (Task 7 `test_track_rerun_is_noop`).
- A page whose managed block lost one marker (the user deleted it while editing): that page is reported failed and left untouched, never clobbered (Task 5 `test_replace_block_refuses_unpaired_markers`, Task 7 `test_track_unpaired_marker_fails_page_only`).
- A VM with no children, an initiative with no VMs: blocks render `No epics yet.` / `No value milestones yet.` instead of an empty table (Task 5 `test_render_empty_blocks`).
- Two different issues whose summaries kebab to the same filename, or a filename taken by an unrelated page: the second gets `-2` (Task 7 `test_track_filename_clash_gets_suffix`).
- An issue with no description (`description: null`) or with media and unknown ADF nodes: snapshot renders `(no description)` or placeholders, never crashes (Task 2 `test_adf_null_and_unknown_nodes`, Task 4 `test_snapshot_without_description`).

---

### Task 1: Folders, settings, schema text

**Files:**
- Modify: `scripts/okfmig/brain.py` (`WIKI_FOLDERS`, `DEFAULT_BRAIN_YAML`, `BrainSettings`, `load_settings`, `init_brain`)
- Modify: `scripts/okfmig/templates/schema.md` (page types table, settings bullets)
- Modify: `skills/ingest/references/page-types.md` (types table, a short `### initiative` and `### milestone` entry saying only `track` creates them and ingest may add to the notes sections)
- Test: `tests/test_brain.py`

**Interfaces:**
- Produces: `WIKI_FOLDERS` gains `"initiatives": "initiative"`, `"milestones": "milestone"` (inserted after `"projects"`). `BrainSettings` gains, appended last: `tracking_teams: tuple[str, ...] = ()`, `tracking_project_teams: tuple[tuple[str, str], ...] = ()`, `tracking_closed_statuses: tuple[str, ...] = ("Discarded", "Cancelled", "Won't Do")`.

- [ ] **Step 1: Write the failing tests** in `tests/test_brain.py`:
  - `test_tracking_settings_defaults`: no `tracking:` → the three defaults above.
  - `test_tracking_settings_read`: `tracking: {teams: [Team Alpha], project_teams: {TEAMX: Team X}, closed_statuses: [Gone]}` → `("Team Alpha",)`, `(("TEAMX", "Team X"),)`, `("Gone",)`.
  - `test_tracking_settings_invalid`: `teams: Team Alpha` (not a list), `project_teams: [a]`, `closed_statuses: [1]` → `pytest.raises(ValueError, match="tracking\\.")`.
  - `test_init_creates_tracking_folders`: `init_brain` creates `initiatives/` and `milestones/`, and `.okf/types.yaml` has rules for both.
  - `test_init_appends_tracking_section`: an existing `brain.yaml` without `tracking:` gains the block (text appended, earlier text byte-identical); re-running `init_brain` does not append twice.
- [ ] **Step 2: Run** `uv run pytest tests/test_brain.py -v`. Expected: new tests FAIL.
- [ ] **Step 3: Implement.** Add to `DEFAULT_BRAIN_YAML`:
  ```yaml
  tracking:
    teams: []          # your team names as they appear in Jira's Teams field
    project_teams: {}  # PROJECT_KEY: Team name, when a project's name is not the team
    closed_statuses: [Discarded, Cancelled, "Won't Do"]
  ```
  `init_brain` appends that block (with a leading blank line) to an existing `brain.yaml` whose parsed mapping lacks `tracking`, and lists `.okf/brain.yaml` as changed. Schema and page-types text per the spec's "Page types and folders", "Frame exception" and "Managed blocks" paragraphs, a few lines each.
- [ ] **Step 4: Run** `uv run pytest -q && uv run ruff check . && uv run black --check .`. Expected: all PASS.
- [ ] **Step 5: Commit** `feat(tracking): initiative and milestone folders and tracking settings`

---

### Task 2: ADF to markdown

**Files:**
- Create: `scripts/okfmig/adf.py`
- Test: `tests/test_adf.py`

**Interfaces:**
- Produces: `adf_to_md(doc: dict | None) -> str`. Returns `""` for `None` or an empty doc. Output ends with exactly one `\n` when non-empty.

- [ ] **Step 1: Write the failing tests** (synthetic ADF built inline):
  - `test_adf_paragraphs_and_headings`: heading level 1 `Problem Statement` + paragraph → `"# Problem Statement\n\nText.\n"`.
  - `test_adf_marks_and_links`: strong, em, code marks, link mark with `attrs.href` → `**b** *i* \`c\` [label](https://x)`.
  - `test_adf_lists_nested`: bulletList with nested orderedList → `- a\n  1. b\n`.
  - `test_adf_table`: 2x2 table with header row → pipe table with `| --- | --- |` separator.
  - `test_adf_rule_and_hardbreak`: `rule` → `---`; `hardBreak` → newline inside the paragraph.
  - `test_adf_null_and_unknown_nodes`: `None` → `""`; `mediaSingle` → `[image]`; unknown node type `fooBar` with text children → `[fooBar]` followed by its text; never raises.
- [ ] **Step 2: Run** `uv run pytest tests/test_adf.py -v`. Expected: FAIL (module missing).
- [ ] **Step 3: Implement `adf_to_md`** as a recursive walk; blocks separated by one blank line; `panel`, `blockquote`, `expand` render their children (blockquote prefixed `> `); `mention` → its `attrs.text`; `emoji` → `attrs.text` or `shortName`; `inlineCard` → `<attrs.url>`; `​` and `\xa0` stripped/normalized to space.
- [ ] **Step 4: Run** `uv run pytest tests/test_adf.py -v && uv run ruff check . && uv run black --check .`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(tracking): ADF to markdown converter`

---

### Task 3: Jira access through koda

**Files:**
- Create: `scripts/okfmig/jira.py`
- Create: `tests/fixtures/jira/` (synthetic JSON: `ABC-1.json` initiative, `ABC-10.json` and `ABC-11.json` VMs, `ABC-20.json`, `TEAMX-5.json`, `TEAMY-7.json`, `TEAMY-8.json` epics, `DES-3.json` HLD, and `search-ABC-1.json`, `search-ABC-10.json`, `search-ABC-11.json`)
- Create: `tests/jirafake.py` (`FakeFetcher`)
- Test: `tests/test_jira.py`

Fixture tree: `ABC-1` (Initiative, "XY-M1.2 Example Initiative", status Definition) → VMs `ABC-10` ("XY-M1.2.1: Example Milestone", Solution Design) and `ABC-11` ("XY-M1.2.2: Other Milestone", To Do). `ABC-10` children: `ABC-20` Epic In Progress with `customfield_15370: [{"value": "Team Alpha"}]` in project ABC; `TEAMX-5` Epic To Do, no team, project name `R&D - Team X`; `TEAMY-7` Epic Discarded, project `R&D - Team Y`; `DES-3` HLD Done. `ABC-11` children: `TEAMY-8` Epic To Do. `ABC-10` description: ADF with headings Problem Statement, Outcomes, Main Use Cases, Success Metrics and one paragraph each. `ABC-11` description: `null`.

**Interfaces:**
- Produces (in `okfmig.jira`):
  - `class JiraError(Exception)`
  - `@dataclass(frozen=True) class Issue: key: str; summary: str; issuetype: str; status: str; project_key: str; project_name: str; assignee: str | None; teams: tuple[str, ...]; parent_key: str | None; description: dict | None; updated: str | None; duedate: str | None; raw: dict`
  - `@dataclass(frozen=True) class ChildRef: key: str; summary: str; status: str; assignee: str | None`
  - `class Fetcher(Protocol): def view(self, key: str) -> dict: ...; def search(self, jql: str) -> dict: ...`
  - `class KodaFetcher` implementing `Fetcher` via `subprocess.run([... ], capture_output=True, text=True)`; nonzero exit or invalid JSON → `JiraError` carrying koda's stderr (first line) or `invalid JSON from koda`. A missing `koda` binary → `JiraError("koda not found on PATH")`.
  - `VIEW_FIELDS: str` (the constant from Global Constraints); `SEARCH_LIMIT = 200`
  - `parse_issue(raw: dict) -> Issue` (teams from `customfield_15370` option `value`s; empty list or null → `()`)
  - `get_issue(fetcher: Fetcher, key: str) -> Issue`
  - `children(fetcher: Fetcher, key: str, issuetype: str | None = None) -> tuple[list[ChildRef], bool]`: JQL `parent = KEY` or `parent = KEY AND issuetype = "<type>"`; bool is `truncated` (`IsLast` false). Empty `Assignee` string → `None`.
  - `tests/jirafake.py`: `FakeFetcher(dir: Path, fail: set[str] = frozenset())` reading `<KEY>.json` for view and `search-<KEY>.json` for any JQL starting `parent = <KEY>` (filtering by issuetype when the JQL has one, using a `"Type"` field present only in fixtures); keys in `fail` raise `JiraError("boom")`; records `calls: list[str]`.

- [ ] **Step 1: Write the fixtures and failing tests:**
  - `test_parse_issue_team_field`: `ABC-20` → `teams == ("Team Alpha",)`, `project_key == "ABC"`, `parent_key == "ABC-10"`.
  - `test_parse_issue_no_team`: `TEAMX-5` → `teams == ()`, `project_name == "R&D - Team X"`.
  - `test_children_filters_by_type`: `children(fake, "ABC-1", "Value Milestone")` → keys `["ABC-10", "ABC-11"]`, `truncated is False`.
  - `test_children_truncated`: a search fixture with `IsLast: false` → `truncated is True`.
  - `test_koda_fetcher_errors` (monkeypatch `subprocess.run`): exit 1 with stderr `auth expired` → `JiraError` message contains `auth expired`; stdout `not json` → `JiraError` `invalid JSON from koda`; `FileNotFoundError` → `koda not found on PATH`.
  - `test_koda_fetcher_command`: captured argv for `view("ABC-1")` equals `["koda", "tool", "jira", "workitem", "view", "ABC-1", "--fields", VIEW_FIELDS, "--json"]`; for search, `[..., "search", "parent = ABC-1", "--limit", "200", "--json"]`.
- [ ] **Step 2: Run** `uv run pytest tests/test_jira.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** `okfmig/jira.py` and `tests/jirafake.py` per the interfaces.
- [ ] **Step 4: Run** `uv run pytest tests/test_jira.py -v && uv run ruff check . && uv run black --check .`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(tracking): koda-backed Jira fetcher with synthetic fixtures`

---

### Task 4: Dated snapshots

**Files:**
- Create: `scripts/okfmig/jirasnap.py`
- Test: `tests/test_jirasnap.py`

**Interfaces:**
- Consumes: `Issue`, `ChildRef` (Task 3), `adf_to_md` (Task 2), `brain.RAW`.
- Produces (in `okfmig.jirasnap`):
  - `@dataclass(frozen=True) class Snapshot: md_path: str; json_path: str; created: bool; description_sha256: str` (paths brain-relative POSIX, e.g. `raw/jira/ABC-10/2026-11-20.md`)
  - `description_md(issue: Issue) -> str` (`adf_to_md(issue.description)` or `"(no description)\n"`)
  - `render_snapshot(issue: Issue, kids: list[tuple[ChildRef, Issue | None]]) -> str`: `# <KEY> <summary>`, then `- Type: `, `- Status: `, `- Assignee: ` (or `none`), `- Teams: ` (comma list or `none`), `- Project: `, `- Parent: ` (or `none`), `- Updated: `; `## Description` with `description_md`, demoting its headings by one level (`#` → `##`, capped at `######`); `## Children` with `- <KEY> <issuetype or ?>: <summary>, <status>` lines in key order (omitted when no children).
  - `write_snapshot(brain: Path, issue: Issue, kids: list[tuple[ChildRef, Issue | None]], today: date) -> Snapshot`: compares the rendered text with the latest `.md` in `raw/jira/<KEY>/` (latest = greatest by (date, suffix number)); identical → returns that one with `created=False`; otherwise writes `<date>.md` and `<date>.json` (the JSON is `{"issue": issue.raw, "children": [child raw or {"Key":...} ...]}`, sorted keys, indent 2), using `<date>-2`, `-3`... when `<date>.md` exists.
  - `latest_snapshot(brain: Path, key: str) -> str | None`
  - `description_sha256` is sha256 hex of `description_md(issue)` encoded UTF-8.

- [ ] **Step 1: Write the failing tests:**
  - `test_snapshot_first_write`: writes `raw/jira/ABC-10/2026-11-20.md` and `.json`; `created is True`; md contains `- Teams: none` for ABC-10 and the child line `- ABC-20 Epic: ..., In Progress`; description headings start at `##` level under `## Description`.
  - `test_snapshot_unchanged_reuses_latest`: second call same day and next day with the same issue → `created is False`, same path, no new files.
  - `test_snapshot_change_same_day_suffix`: status changed same day → `2026-11-20-2.md`; `latest_snapshot` returns it.
  - `test_snapshot_without_description`: ABC-11 → md contains `(no description)`.
  - `test_description_sha_stable`: hash independent of status changes.
- [ ] **Step 2: Run** `uv run pytest tests/test_jirasnap.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** per the interfaces.
- [ ] **Step 4: Run** `uv run pytest tests/test_jirasnap.py -v && uv run ruff check . && uv run black --check .`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(tracking): dated immutable Jira snapshots`

---

### Task 5: Page text: frontmatter, managed blocks, rendering

**Files:**
- Modify: `scripts/okfmig/frontmatter.py` (add `set_fields`)
- Create: `scripts/okfmig/trackpage.py`
- Test: `tests/test_frontmatter.py`, `tests/test_trackpage.py`

**Interfaces:**
- Consumes: `Issue`, `ChildRef`, `BrainSettings`.
- Produces:
  - `frontmatter.set_fields(text: str, fields: dict[str, object]) -> str`: set or replace top-level keys (scalars and lists of scalars or of `{resource, title}` dicts) with ruamel round-trip, preserving other keys, their order and comments; a key set to `None` is removed; text without frontmatter gets a new block.
  - In `okfmig.trackpage`:
    - `INITIATIVE_FRAME`, `MILESTONE_FRAME`, `NOTES` (tuples, values from Global Constraints)
    - `MANAGED = {"initiative": (("Status", "status"), ("Value milestones", "value-milestones")), "milestone": (("Status", "status"), ("Contributions", "contributions"), ("Design work", "design-work"))}`
    - `class BlockError(Exception)`
    - `replace_block(body: str, kind: str, heading: str, name: str, content: str) -> str`: markers `<!-- okf-track:<name> -->` / `<!-- /okf-track:<name> -->`. Both present → replace between them. Neither present → insert `## <heading>\n\n<start>\n<content><end>\n` after the last frame section of `kind` and before the first notes heading, extra section or `# Citations` (in that order of preference), keeping later managed blocks after earlier ones. Exactly one present, or start after end → `BlockError`.
    - `skeleton(kind: str, today: date) -> str`: body with each frame heading and an empty line under it, then the managed headings with empty marker pairs, then nothing else (no notes, no citations).
    - `frame_headings_present(body: str, kind: str) -> list[str]` (missing ones)
    - `teams_of(issue: Issue, settings: BrainSettings) -> tuple[str, ...]`: `issue.teams`, else `project_teams[project_key]`, else project name minus a leading `R&D - `.
    - `is_ours(teams: Iterable[str], settings) -> bool` (casefold match against `tracking_teams`)
    - `is_closed(status: str, settings) -> bool` (casefold match against `tracking_closed_statuses`)
    - `alias_code(summary: str) -> str | None`: regex `^(?:[A-Z]{1,5}-)?M\d+(?:\.\d+)*` (`"XY-M1.2.1: Example"` → `"XY-M1.2.1"`); `strip_code_prefix(code) -> str` (`"XY-M1.2.1"` → `"M1.2.1"`).
    - `render_status(status: str, since: str, today: date, snapshot_href: str, assignee: str | None) -> str`: `<status>, first seen <since> (as of <today>, [Jira](<href>)). Assignee: <name or none>.\n`
    - `render_contributions(kids: list[tuple[ChildRef, Issue]], settings) -> str`: epics only; `### <Team>` groups, ours first then casefold alphabetical; an epic with several teams listed under each; line `- [<KEY>](https://example.atlassian.net/browse/<KEY>) <summary>, <status>, <assignee or unassigned>`; closed epics omitted and counted in a final `N discarded epics not shown.` line (`1 discarded epic not shown.`); none → `No epics yet.\n`.
    - `render_design_work(kids, settings) -> str`: non-epics as `- [<KEY>](url) <issuetype>: <summary>, <status>`; none → `None.\n`
    - `render_vm_table(rows: list[VmRow]) -> str` with `@dataclass(frozen=True) class VmRow: key: str; summary: str; status: str; href: str | None; teams: tuple[str, ...] | None; ours: bool`: header `| Value milestone | Status | Teams | Ours |`; first cell `[<summary>](<href>)` or `<KEY> <summary>`; teams `, `-joined or empty; ours `yes` or empty; none → `No value milestones yet.\n`.

- [ ] **Step 1: Write the failing tests:**
  - `test_set_fields_replaces_and_keeps_order` (frontmatter): existing `type`, `aliases`, comment line; set `jira_status` and replace `aliases` list → other keys and comment kept in place, new key appended.
  - `test_set_fields_none_removes`: `subtype: None` removes the line.
  - `test_replace_block_inserts_in_order`: skeleton-less milestone body with frame sections, `## Timeline` and `# Citations` → inserting `contributions` then `status` yields Status before Contributions, both before `## Timeline`.
  - `test_replace_block_replaces_only_between_markers`: hand text before and after a block is byte-identical after replacement.
  - `test_replace_block_refuses_unpaired_markers`: only the start marker → `BlockError`.
  - `test_render_contributions_groups`: fixture ABC-10 kids with `tracking_teams=("Team X",)` → `### Team X` first, then `### Team Alpha`; `TEAMY-7` absent; ends with `1 discarded epic not shown.`; `DES-3` absent.
  - `test_render_design_work`: `DES-3` line exactly `- [DES-3](https://example.atlassian.net/browse/DES-3) HLD: <summary>, Done`.
  - `test_render_empty_blocks`: no kids → `No epics yet.`; no rows → `No value milestones yet.`
  - `test_teams_of_fallbacks`: team field, `project_teams` override, `R&D - ` stripped.
  - `test_alias_code`: `"XY-M1.2.1: Example"` → `"XY-M1.2.1"`; `"M1.3.2 Onboarding"` → `"M1.3.2"`; `"Plain title"` → `None`.
- [ ] **Step 2: Run** `uv run pytest tests/test_frontmatter.py tests/test_trackpage.py -v`. Expected: new tests FAIL.
- [ ] **Step 3: Implement** per the interfaces.
- [ ] **Step 4: Run** `uv run pytest -q && uv run ruff check . && uv run black --check .`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(tracking): page text helpers and managed block rendering`

---

### Task 6: Refs and aliases

**Files:**
- Create: `scripts/okfmig/tracking.py` (this task: the ref half)
- Test: `tests/test_tracking_refs.py`

**Interfaces:**
- Produces (in `okfmig.tracking`):
  - `class TrackError(Exception)` (refusals; the CLI maps it to exit 1)
  - `TRACKED = ("initiatives", "milestones")`
  - `@dataclass class TrackedPage: path: str; key: str; title: str; aliases: tuple[str, ...]; meta: dict`
  - `tracked_pages(brain: Path) -> list[TrackedPage]` (pages in `TRACKED` with a string `jira`; skips `index.md`)
  - `resolve_ref(brain: Path, ref: str) -> str` → Jira key. Key regex `^[A-Z][A-Z0-9]+-\d+$`; URL with `/browse/<KEY>`; otherwise casefold exact match on any tracked page's aliases, title or filename stem. No match → `TrackError("no tracked page matches <ref>")`; several → `TrackError` listing `path` per line.
  - `alias_owner(brain: Path, alias: str) -> str | None` (path of the tracked page holding it, casefold)

- [ ] **Step 1: Write the failing tests** with tracked pages written inline: `test_resolve_key_and_url`, `test_resolve_alias_case_insensitive` (`xy-m1.2.1` → `ABC-10`), `test_resolve_title_and_stem`, `test_resolve_ambiguous_lists_paths`, `test_resolve_unknown_refused`, `test_tracked_pages_skips_pages_without_jira`.
- [ ] **Step 2: Run** `uv run pytest tests/test_tracking_refs.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** per the interfaces.
- [ ] **Step 4: Run** `uv run pytest tests/test_tracking_refs.py -v && uv run ruff check . && uv run black --check .`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(tracking): resolve refs by key, URL or alias`

---

### Task 7: The track run (no adoption yet)

**Files:**
- Modify: `scripts/okfmig/tracking.py`
- Test: `tests/test_tracking_run.py`

**Interfaces:**
- Consumes: Tasks 3 to 6; `planner.kebab`; `reserved.render_generated_index`, `update_curated_index`, `is_generated`, `Entry`; `reserved.add_log_entry`, `has_log_entry`; `links.relative_href`; `frontmatter.parse`, `set_fields`.
- Produces:
  - `@dataclass class TrackOptions: alias: str | None = None; all_milestones: bool = False; adopt: dict[str, str] = field(default_factory=dict); no_adopt: frozenset[str] = frozenset()`
  - `@dataclass class AdoptCandidate: key: str; summary: str; hits: list[tuple[str, str, float]]`
  - `@dataclass class TrackResult: lines: list[str]; needs_framing: list[str]; status_changes: list[str]; failed: list[str]; truncated: list[str]; adopt_needed: list[AdoptCandidate]; warnings: list[str]`
  - `track(brain: Path, ref: str | None, fetcher: Fetcher, settings: BrainSettings, today: date, options: TrackOptions) -> TrackResult`
  - `mark_framed(brain: Path, ref: str) -> str` (sets `frame_sha256` = `description_sha256`; returns the page path; refuses with `TrackError` when the page has no `description_sha256`)

Run algorithm (decides what the spec leaves to the plan):
1. Resolve ref (Task 6). Ref `None` → work list = every tracked initiative key, plus every tracked milestone whose `initiative` page is not tracked.
2. Fetch phase, no writes. Per work item: view it. Initiative → `children(key, "Value Milestone")`, then for each VM `children(vm)` and view every child. VM → `children(vm)` + view every child, view the parent initiative and `children(parent, "Value Milestone")` (no sibling children). Other issuetype → `TrackError("<KEY> is a <type>, not an initiative or value milestone")`. Each issue fetched at most once per run (cache by key). A `JiraError` marks every page depending on that key failed: `failed: <KEY>: <message>`.
3. Decide pages: initiative page always; milestone pages: those already tracked, the ref VM, and (initiative ref or refresh) VMs with an open epic of ours, or every VM with `all_milestones`.
4. Adoption gate (Task 8 fills it in; in this task, pages are always created).
5. Write phase, per page, atomically (compute the full new text, then write; any `BlockError` → `failed`, page untouched): snapshot (Task 4); frontmatter via `set_fields`: `type`, `title`, `description` (only when absent: `Tracked <issuetype> in Jira: <summary>.`), `tags` (when absent `[]`), `timestamp` (only when the text changed), `jira`, `jira_url`, `jira_status`, `status_since` (unchanged status keeps it; new or changed → today), `synced` (today, but only written when anything else changed, so a no-change re-run stays byte-identical), `snapshot` (page-relative href), `description_sha256`, `initiative` (milestones, page-relative href when the initiative page exists), `teams` (milestones: union of `teams_of` over open epics, sorted), `aliases` (append `alias_code` and `options.alias` when absent), `sources` (append `{resource: <href to the snapshot .md>, title: "Jira <KEY> <date>"}` when the snapshot was created). Body: `skeleton` when new; then `replace_block` for each managed block.
6. New file name: `<folder>/<kebab(summary)>.md`; taken by another file → `-2`, `-3`.
7. VM table rows: status from the child search; `href` when the VM has a milestone page; `teams` from this run's fetch or the milestone page's `teams`; `ours` from those teams.
8. `--alias` already owned by another page → `TrackError` before any write.
9. Indexes: regenerate `initiatives/index.md` and `milestones/index.md` only (generated → re-render; curated → `update_curated_index` with missing entries).
10. Log, only when any page was created, adopted or updated: `* **Track**: N pages updated, N created, N adopted, N status changes`, then one entry per change `* **Track**: <KEY> <old> -> <new>` (each skipped when `has_log_entry`).
11. `needs_framing`: pages whose `frame_sha256` is absent or differs from `description_sha256`. `warnings`: `tracking.teams is empty; no epics are marked as yours` when empty.

- [ ] **Step 1: Write the failing tests** (brain via `init_brain` in `tmp_path`, `FakeFetcher` on the fixtures, `tracking_teams=("Team X",)`, today `2026-11-20`):
  - `test_track_vm_creates_pages`: `track(..., "ABC-10")` creates `milestones/xy-m1-2-1-example-milestone.md` and `initiatives/xy-m1-2-example-initiative.md`; milestone has `jira: ABC-10`, `aliases: [XY-M1.2.1]`, `initiative:` link, frame headings, `### Team X` before `### Team Alpha`; both listed in `needs_framing`.
  - `test_track_initiative_creates_ours_only`: `track(..., "ABC-1")` creates only `ABC-10`'s milestone page (ABC-11 has only `TEAMY-8`, not ours); table row for ABC-11 is plain text with teams `Team Y`.
  - `test_track_all_milestones`: with `all_milestones=True` both milestone pages exist.
  - `test_track_rerun_is_noop`: second run next day: no new files under `raw/`, every page and `log.md` byte-identical, `lines` all `unchanged`.
  - `test_track_status_change`: fixture ABC-10 status edited to `Delivery` → `status_since: 2026-11-21`, status block says `Delivery, first seen 2026-11-21`, `status_changes == ["ABC-10: Solution Design -> Delivery"]`, log gets the change line, new snapshot file.
  - `test_track_keeps_hand_text`: text added under `## Decisions` and a sentence under `## Problem` survive a refresh byte-for-byte.
  - `test_track_unpaired_marker_fails_page_only`: milestone missing its contributions end marker → that page in `failed` and byte-identical; initiative page still updated.
  - `test_track_fetch_failure_isolated`: `FakeFetcher(fail={"TEAMX-5"})` → milestone ABC-10 failed and untouched, no snapshot for ABC-10; exit data lists `failed: TEAMX-5: boom`.
  - `test_track_filename_clash_gets_suffix`: an unrelated `milestones/xy-m1-2-1-example-milestone.md` without `jira` → new page at `...-2.md`.
  - `test_track_refresh_all`: after tracking ABC-10, `track(..., None)` fetches ABC-1's tree and updates both pages.
  - `test_track_alias_conflict_refused`: `alias="shared"` already on another tracked page → `TrackError`, nothing written.
  - `test_mark_framed`: after `mark_framed(brain, "XY-M1.2.1")`, the next `track` no longer lists the page in `needs_framing`.
  - `test_track_indexes_and_log`: `milestones/index.md` lists the page; `log.md` has `* **Track**: 0 pages updated, 2 created, 0 adopted, 0 status changes`.
- [ ] **Step 2: Run** `uv run pytest tests/test_tracking_run.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** `track` and `mark_framed` per the algorithm.
- [ ] **Step 4: Run** `uv run pytest -q && uv run ruff check . && uv run black --check .`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(tracking): track run with per-page atomic writes`

---

### Task 8: Adopting existing project pages

**Files:**
- Modify: `scripts/okfmig/tracking.py`
- Test: `tests/test_tracking_adopt.py`

**Interfaces:**
- Consumes: `ingest.similar_pages`, `links.rewrite_md_targets`, `tasks.load_store`, `save_store`.
- Produces: `adopt_page(brain: Path, old: str, kind: str) -> tuple[str, list[str]]` (new path, every file changed), used by `track`.

Gate (step 4 of Task 7's algorithm): for each page about to be **created**, unless its key is in `options.no_adopt`: if `options.adopt` has the key, adopt that page; else collect `similar_pages` hits for the summary, the `alias_code` and `strip_code_prefix(code)`, keep only paths under `projects/`, dedupe by path keeping the best score. Any key with hits and no decision → the run returns with `adopt_needed` filled and writes nothing at all.

`adopt_page`: target `<folder>/<old stem>.md` (`-2` on clash); move the file; `set_fields` `type` = kind, `subtype` = None; rename a hand-written `## Status` heading (no okf-track marker under it) to `## Status notes`; sections not in the layout keep their order and go after the notes headings (move them only if they sit before a frame or managed heading; otherwise leave in place); rewrite links in every wiki page and index (`rewrite_md_targets` with `{old: new}`) and in `log.md`; update `Task.page` in `.okf/tasks.json` for tasks pointing at `old`. Then the normal write phase runs on the adopted page.

- [ ] **Step 1: Write the failing tests** (brain with `projects/m1-2-1-example.md`: `type: project`, `subtype: value-milestone`, title `M1.2.1 Example milestone notes`, `## Goal`, `## Status` "Testing in progress", `## People`; `areas/team-x.md` linking to it; a task in `.okf/tasks.json` with `page: projects/m1-2-1-example.md`):
  - `test_track_asks_before_creating`: `track(..., "ABC-10")` → `adopt_needed[0].key == "ABC-10"`, hit path `projects/m1-2-1-example.md`; no file created or changed anywhere.
  - `test_track_adopts`: with `adopt={"ABC-10": "projects/m1-2-1-example.md"}` → file now `milestones/m1-2-1-example.md`, `type: milestone`, no `subtype`, `## Goal` and `## Status notes` text kept, managed `## Status` block present, `areas/team-x.md` links to the new path, the task's `page` updated, `lines` include `adopted projects/m1-2-1-example.md -> milestones/m1-2-1-example.md`.
  - `test_track_no_adopt_creates`: `no_adopt={"ABC-10"}` → new page created, project page untouched.
  (Validation of an adopted page is tested in Task 9, `test_adopted_page_validates`.)
- [ ] **Step 2: Run** `uv run pytest tests/test_tracking_adopt.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** the gate and `adopt_page`.
- [ ] **Step 4: Run** `uv run pytest -q && uv run ruff check . && uv run black --check .`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(tracking): adopt existing project pages`

---

### Task 9: Validation rules

**Files:**
- Modify: `scripts/okfmig/brainvalidate.py`
- Test: `tests/test_brainvalidate.py`

**Interfaces:**
- Consumes: `trackpage.frame_headings_present`, `MANAGED`, marker format; `tracking.tracked_pages`.

Rules: error `<path>: initiative and milestone pages need a jira key`; error `<path>: unpaired okf-track:<name> marker`; error `<path>: snapshot <href> is not an existing file under raw/`; error `alias <a> is used by <p1> and <p2>` (casefold, across tracked pages); warning `<path>: frame section ## <h> is missing`. Snapshots under `raw/jira/` are never reported (they are not in the ledger and `raw/` warnings are already filtered).

- [ ] **Step 1: Write the failing tests**, one per rule, plus `test_tracked_brain_validates_clean` (a brain after `track` on the fixtures, frame sections filled, has zero errors and zero warnings) and the adoption case `test_adopted_page_validates` from Task 8.
- [ ] **Step 2: Run** `uv run pytest tests/test_brainvalidate.py tests/test_tracking_adopt.py -v`. Expected: new tests FAIL.
- [ ] **Step 3: Implement** inside `_check_page` (per page) and a new `_check_aliases` called from `validate_brain`.
- [ ] **Step 4: Run** `uv run pytest -q && uv run ruff check . && uv run black --check .`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(tracking): validate tracked pages`

---

### Task 10: CLI

**Files:**
- Modify: `scripts/okfmig/braincli.py`
- Test: `tests/test_braincli.py`

**Interfaces:**
- Consumes: `track`, `mark_framed`, `TrackOptions`, `TrackError`, `KodaFetcher`.
- Produces: subcommands
  - `track <brain> [ref] [--alias NAME] [--all-milestones] [--adopt KEY=PAGE]... [--no-adopt KEY]... [--today DATE]`
  - `track-framed <brain> <ref>`
  - module attribute `FETCHER_FACTORY: Callable[[], Fetcher] = KodaFetcher` (tests monkeypatch it to `FakeFetcher`).

Output, one per line, in this order: `warning: ...` (stderr); `adopt? <KEY> <summary>` then `  <score>  <path>  <title>` per hit (exit 1, nothing else printed); `created|updated|unchanged|adopted ... -> ...  <path>`; `status: <KEY> <old> -> <new>`; `truncated: <KEY> has more than 200 children; showing the first 200`; `needs framing: <path>`; `failed: <KEY>: <message>`; final `N created, N updated, N adopted, N unchanged, N failed`. Exit 1 when any page failed or adoption is needed; 2 on `ValueError`/usage (`--adopt` without `=`).

- [ ] **Step 1: Write the failing tests** (monkeypatched factory, `main([...])`, `capsys`): `test_cli_track_creates` (exit 0, `needs framing:` lines), `test_cli_track_adopt_prompt_exit_1`, `test_cli_track_adopt_flag`, `test_cli_track_bad_adopt_flag_exit_2`, `test_cli_track_failed_exit_1`, `test_cli_track_framed`, `test_cli_track_unknown_ref_exit_1`.
- [ ] **Step 2: Run** `uv run pytest tests/test_braincli.py -v`. Expected: new tests FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `uv run pytest -q && uv run ruff check . && uv run black --check .`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(tracking): track and track-framed commands`

---

### Task 11: The /brain-track command, framing rules, docs

**Files:**
- Create: `commands/brain-track.md`
- Create: `skills/ingest/references/tracking.md` (framing rules)
- Modify: `README.md` (repo root, second-brain section: one paragraph), `.claude-plugin/plugin.json` (`version` → `0.4.0`)

`commands/brain-track.md` (frontmatter `description: Track a Jira initiative or value milestone in the second brain, or refresh everything tracked`, `argument-hint: [<KEY | alias>] [--alias NAME] [--all-milestones]`). Body, in order: brain path from `SECOND_BRAIN` (same wording as `brain-task.md`); run `uv run "${CLAUDE_PLUGIN_ROOT}/scripts/okf_brain.py" track "<brain>" $ARGUMENTS`; on `adopt?` output, ask the user per key with `AskUserQuestion` (options: each hit path, "Create a new page"), then re-run with `--adopt KEY=PAGE` / `--no-adopt KEY`; for each `needs framing:` page, read `references/tracking.md` once, read the page's latest snapshot (its `snapshot` frontmatter), write the frame sections, then run `track-framed "<brain>" <path or key>`; report status changes, created and adopted pages, and failures (a `koda` auth error: tell the user to run `koda tool atlassian auth status`). Never commit.

`references/tracking.md`: frame sections map from the description (initiative: North Star, Problem, Outcomes, Success Metrics, Context, Use Cases; milestone: Problem, Outcomes, Use Cases, Success Metrics; "Problem Statement" → Problem, "Main Use Cases / JTBDs" → Use Cases); distill, do not improve; cite the snapshot as `[n]` in `# Citations` and in `sources`; an uncovered section gets exactly `Not defined in the source (as of <date>).`; on refresh replace only frame text, never notes, managed blocks or extra sections; never write inside okf-track markers; plain punctuation.

- [ ] **Step 1: Write** the three files and the README paragraph; bump the version.
- [ ] **Step 2: Verify** `uv run pytest -q && uv run ruff check . && uv run black --check .` PASS, and `grep -n "—" commands/brain-track.md skills/ingest/references/tracking.md` prints nothing.
- [ ] **Step 3: Commit** `feat(tracking): /brain-track command and framing rules`

---

### Task 12: Rehearsal against real Jira (not committed)

Run on a throwaway copy of the user's brain; nothing from it is committed.

- [ ] **Step 1:** `git clone "$SECOND_BRAIN" <scratchpad>/brain-rehearsal` (or `cp -r` when the brain is a subfolder of a repo, then `git init` and commit). Set `tracking.teams` to the user's team in its `brain.yaml`.
- [ ] **Step 2:** `uv run scripts/okf_brain.py track <copy> <VM-KEY>` (a real VM key). Expected: exit 0 or an `adopt?` prompt; pages under `milestones/` and `initiatives/`; snapshots under `raw/jira/`.
- [ ] **Step 3:** Re-run the same command. Expected: every line `unchanged`, `git status` in the copy shows no new changes.
- [ ] **Step 4:** Run `uv run scripts/okf_brain.py track <copy> <INITIATIVE-KEY>` (its initiative key) and then `uv run scripts/okf_brain.py validate <copy>`. Expected: validate exits 0 apart from frame warnings for unframed pages.
- [ ] **Step 5:** Report what was off (rendering, team grouping, adoption hits) to the user, with no Jira content pasted into the repo.
