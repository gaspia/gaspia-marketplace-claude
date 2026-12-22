# Initiative Tracking: Design

Date: 2026-11-20
Status: Approved

## Intent

The user's team contributes to initiatives and value milestones (VMs) owned by others. Today what they know about them is spread across Jira, Confluence and their own 1:1 and meeting notes, and the brain has no page type that holds "what is this initiative for, where does it stand, and what is my team doing in it".

This design adds two tracked page types to the second-brain plugin, `initiative` and `milestone`, kept current from Jira by a script, and framed (what the work is for) by Claude from the Jira description. The user's own notes keep flowing into the same pages through the existing ingest.

The why, in the user's words: "these are initiatives the team contributes to and I want to ensure a well-structured tracking capability". The user is a tracker, not the author: the framing is mirrored from the source, not graded or rewritten.

The format reuses the initiative frame of the shapers workspace repo (`.claude/templates/initiative-template.md`): North Star, Problem, Outcomes, Success Metrics, Context, Use Cases, with a fixed wording for an empty section. The VM frame follows the headings real VMs use in Jira (Problem Statement, Outcomes, Main Use Cases / JTBDs, Success Metrics).

## Goals

- One page per tracked initiative and one per tracked VM, each with the frame, the current Jira status with an "as of" date, and links between them.
- On a VM page, every team's contribution: its epics grouped by team, with key, title, status and assignee; the user's team first.
- A cheap, repeatable refresh: re-running one command updates statuses and contributions without a Claude pass and without touching hand-written content.
- Address any tracked page by Jira key or by an alias (the VM code such as `XY-M1.2.1`, or a name the user chooses).
- Every mirrored fact traceable to a dated, immutable Jira snapshot under `raw/`.
- The brain stays OKF-conformant and passes `validate`.

## Non-goals

- Progress inside an epic (stories done out of total, story points, dates). Deferred by the user; the design leaves room for it.
- ProductBoard import. Jira is the system of record for this tracking; ProductBoard may come later.
- Writing anything back to Jira.
- Grading the frame with the shapers review rubric. The user does not author these initiatives.
- Running on a schedule. Refresh happens when the user asks.

## Anti-goals (failure even if it "works")

- A refresh that overwrites text the user or ingest wrote on the page.
- A status shown without the date it was true, or one Claude copied by hand and could get wrong.
- Editing a file under `raw/` (validate treats it as an error; snapshots are history).
- A frame section that states something the Jira description does not say.
- Every refresh producing a new source summary page or a log line per item: refresh is bookkeeping, not ingestion.

## Constraints

- The plugin is Python run with `uv` (`scripts/okf_brain.py`, package `scripts/okfmig/`), tested with `pytest`. No Node.
- Jira access goes through the `koda` CLI (`koda tool jira workitem view|search`), installed and authenticated on the user's machine. The Atlassian MCP here sits on a deprecated endpoint and is not available to subagents.
- `koda tool jira workitem search` returns only `Key`, `Summary`, `Status`, `Assignee` (in an `Issues` list, with `IsLast`), and has no field selection. Issue type, project and team need one `view` per child (about 0.9 s each).
- `raw/` snapshots are immutable; the ledger (`.okf/sources.json`) flags an edited snapshot as an error.
- Page rules from `skills/ingest/references/page-types.md` and the schema template apply unless this design states an exception.

## The Jira shape (illustrated with synthetic keys)

```
Initiative  ABC-1       issuetype "Initiative"        status Definition
└─ VM       ABC-10      issuetype "Value Milestone"   status Solution Design
   ├─ Epic          ABC-20      In Progress  customfield_15370 = [Team Alpha]
   ├─ Epic          TEAMX-5     To Do        no team field; project "R&D - Team X"
   ├─ Epic          TEAMY-1..3  Discarded
   ├─ HLD           DES-3, DES-4  Done
   └─ Threat Model  ABC-11      To Do
```

- Every level links through Jira's native `parent` field: `parent = <KEY>` lists the children of an initiative or a VM.
- A VM's children span projects and are not all epics.
- The team is the `customfield_15370` ("Teams") option values when set; otherwise only the project says it.
- `duedate` was empty on every issue checked.
- The description is ADF (`fields.description`, `{"type": "doc", ...}`).

## Approaches considered

- **A. Script mirrors Jira, Claude writes the frame (chosen).** A `track` command fetches with `koda`, writes dated snapshots and rewrites only marked blocks on each page. Claude writes the frame sections from the snapshot, on first import and when the description changes. Refresh is fast, deterministic and cannot mis-copy a status.
- **B. Everything through ingest.** Fetch each issue to a markdown file and ingest it like a note. Least new code, but every refresh is a Claude pass over every VM, statuses are copied by hand, and each refresh adds a source summary page.
- **C. Call the shapers Node scripts** (`jira-extract.mjs`, `assemble-vm-import.mjs`, `jira-adf.mjs`). Proven ADF conversion, but brings Node and four `@atlaskit` packages into a Python plugin, and their output has no frontmatter, so the brain-specific half is still ours.

The user chose A, and asked that a VM can be addressed by an alias instead of its Jira key in update operations.

## Decisions made with the user

- A new `initiative` page type, rather than reusing `project`.
- The pages are for tracking work the team contributes to, not for shaping it.
- Each of the team's VMs gets its own page, its status refreshed from Jira.
- A VM is made of several teams' contributions, each team using one or more epics; the VM page shows them all, grouped by team.
- Per-epic progress is out of scope for now; status only.
- Approach A.
- Aliases usable instead of the Jira key in update operations.
- Existing `project` pages that already describe an initiative or VM are adopted, not duplicated (see "Adopting existing pages").

## Design

### Page types and folders

Two new entries in `WIKI_FOLDERS` (`scripts/okfmig/brain.py`), in the schema template, in `page-types.md`, and in the default type rules written by `init`:

| Type | Folder | Use for |
| --- | --- | --- |
| `initiative` | `initiatives/` | An initiative the team contributes to, tracked from Jira. |
| `milestone` | `milestones/` | A value milestone, tracked from Jira. |

`init` is idempotent and already re-run after plugin updates (`/second-brain:brain-init`), so existing brains pick up the folders and the schema text.

Filenames: kebab-case of the Jira summary (`xy-m1-2-1-release-dashboard.md`). `title` is the full summary. A page is never renamed on refresh, even if the summary changes (`title` is updated; links stay valid).

Ingest may also write to these pages (a 1:1 that mentions a VM adds to its Decisions or Open questions), but never creates one: only `track` creates or adopts initiative and milestone pages, because a page without a `jira` key cannot be refreshed. `similar` matches them like any wiki page, so ingest finds them.

### Frontmatter

Common fields as for every page (`type`, `title`, `description`, `tags`, `timestamp`, `sources`, `aliases`), plus:

```yaml
jira: ABC-10
jira_url: https://example.atlassian.net/browse/ABC-10
jira_status: Solution Design
status_since: 2026-11-13      # first refresh that saw the current jira_status
synced: 2026-11-20            # date of the last refresh that fetched this issue
snapshot: ../raw/jira/ABC-10/2026-11-20.md   # latest snapshot
description_sha256: 9f2c...   # of the latest snapshot's description
frame_sha256: 9f2c...         # description hash the frame was last written from; absent until framed
initiative: ../initiatives/xy-m1-2-release-management.md   # milestone only
```

The script owns `jira*`, `status_since`, `synced`, `snapshot`, `description_sha256`, `initiative`, and appends to `sources` and `aliases`. It never drops an `aliases` or `sources` entry.

### Page bodies

Sections in this order. **Frame** sections are written by Claude; **managed** blocks by the script; **notes** sections by ingest or the user.

Initiative:

1. Frame: `## North Star`, `## Problem`, `## Outcomes`, `## Success Metrics`, `## Context`, `## Use Cases`.
2. Managed: `## Status`, `## Value milestones`.
3. Notes: `## Timeline`, `## People`, `## Decisions`, `## Open questions` (omitted while empty, as on any page).
4. `# Citations`.

Milestone:

1. Frame: `## Problem`, `## Outcomes`, `## Use Cases`, `## Success Metrics`.
2. Managed: `## Status`, `## Contributions`, `## Design work`.
3. Notes: `## Timeline`, `## People`, `## Decisions`, `## Open questions`.
4. `# Citations`.

**Frame exception to the page rules.** Frame sections are always present. A frame section the description does not cover reads exactly `Not defined in the source (as of <YYYY-MM-DD>).` For a tracked initiative, a missing North Star or missing success metrics is itself information. This is the only placeholder text the brain allows, and only in these sections.

Frame content follows the shapers rubric loosely as a reading guide (Problem: the pain; Outcomes: the value; Success Metrics: as stated, ideally "from baseline to target within timeframe"), but is a faithful, cited distillation of the description, never an improvement on it.

**Managed blocks** sit between markers, the same pattern `brain.py` uses for the schema block:

```markdown
## Contributions

<!-- okf-track:contributions -->
...
<!-- /okf-track:contributions -->
```

The script replaces only what is between the markers, creating heading and markers when absent, and leaves everything else byte for byte. Managed blocks cite with an inline link to the snapshot, not a numbered citation, so the script never renumbers Claude's `# Citations` list. This is the second exception to the page rules.

Managed block contents:

- `## Status`: `Solution Design, first seen 2026-11-13 (as of 2026-11-20, [Jira](../raw/jira/ABC-10/2026-11-20.md)).` plus the assignee. The script only learns of a change at refresh time, so it states when it first saw a status, never when the old one ended. Status changes go to the log (see below). (Claude's call, after the builder check.)
- `## Value milestones` (initiative): a table with VM (link to its milestone page, or plain `KEY title` when not tracked), status, teams, and a marker when one of `tracking.teams` contributes. Status comes from the initiative's child search, so it is always current. Teams come only from VMs whose children were fetched in this run or that have a milestone page (from its last refresh); other rows leave teams empty.
- `## Contributions` (milestone): one `### <Team>` per team, tracked teams first, then alphabetical. Each epic as `- [ABC-20](jira_url) Build the status roll-up, In Progress, Ana Silva`. Discarded epics are not listed; a closing line counts them (`3 discarded epics not shown.`). The block ends with `As of YYYY-MM-DD.`, as does the Value milestones table. Jira text in managed blocks never contains `<!--` (written `&lt;!--`), so it cannot forge or break a marker.
- `## Design work` (milestone): every non-epic child (HLD, Threat Model, ...) as `- [KEY](url) <issuetype>: <summary>, <status>`.

### Snapshots

Per fetched issue, under `raw/jira/<KEY>/`:

- `<YYYY-MM-DD>.json`: the issue fields `track` reads (summary, issuetype, status, parent, project, assignee, duedate, updated, description, `customfield_15370`), plus the children list for a VM or initiative.
- `<YYYY-MM-DD>.md`: a readable rendering: title, key, type, status, assignee, team (not Jira's `updated` time, which changes on every comment or rank change), the description converted from ADF to markdown, and the children as a list. This is the file pages cite.

A new snapshot is written only when the rendered `.md` differs from the latest one; otherwise `synced` advances and the latest snapshot stays. A second refresh on the same day that finds changes adds a suffix (`2026-11-20-2.md`). Snapshots are never edited or deleted. They are not entries in the ingest ledger (they are not ingested through batches), and `validate` must not report them.

ADF to markdown is a small Python converter in the plugin covering what descriptions use: paragraphs, headings, bullet and ordered lists, links, bold/italic/code marks, tables, rules, and text placeholders for media (`[image]`) and unknown nodes (`[<type>]`). It never fails on an unknown node. A failure of the converter itself (for example a document nested too deep) is never a silent `(no description)`: that page is reported `failed: <KEY>: description could not be converted` and nothing is written for it. Date nodes render as ISO dates (UTC).

### Teams

- A child's teams: the values of `customfield_15370` when non-empty; otherwise its project's entry in `tracking.project_teams`; otherwise `Team not set` when the child is in the VM's own project (a shared program project names no team); otherwise the project name with a leading `R&D - ` removed. The same rule gives the milestone's `teams` frontmatter, the Ours marker and the Contributions grouping.
- `tracking.teams` in `.okf/brain.yaml`: the names of the user's team(s). Matching is case-insensitive.
- `tracking.project_teams` (optional map `PROJECT_KEY: Team name`) overrides the project-name fallback.
- `tracking.closed_statuses` (default `[Discarded, Cancelled, "Won't Do"]`): statuses whose epics are counted, not listed.
- `tracking.jira_base_url` (default `""`): the Jira site, for example `https://your-site.atlassian.net`. Keys link to `<url>/browse/<KEY>` and `jira_url` is written; while it is empty, keys in managed blocks are plain text and `jira_url` is not written. The plugin hardcodes no Jira host.

`init` writes these keys with `teams: []` and a comment; `track` warns once per run while `teams` is empty.

### References and aliases

Everywhere a command takes a `<ref>`, it accepts:

1. a Jira key (`ABC-10`) or browse URL;
2. an alias, title or filename stem of an initiative or milestone page, matched case-insensitively and exactly.

A ref that matches more than one page is refused with the list of matches. On creating a milestone or initiative page, `track` adds the code at the start of the summary as an alias when there is one (`XY-M1.2.1` from `XY-M1.2.1: Release Management ...`). `--alias <name>` adds the user's own. An alias already used by another tracked page is refused. `validate` reports duplicate aliases across initiative and milestone pages.

### Commands

Script (`okf_brain.py`):

- `track <brain> <ref> [--alias NAME] [--all-milestones] [--today DATE]`
  - Ref is an initiative: fetch it and its VMs (`parent = KEY AND issuetype = "Value Milestone"`), then each VM's children. Create or update the initiative page. Create milestone pages for VMs where a tracked team has a contribution that is not closed; with `--all-milestones`, for every VM. Update milestone pages that already exist regardless.
  - Ref is a VM: fetch it, its children, and its parent initiative with the parent's VM list (one search, no sibling children). Create or update the milestone page and the initiative page. Sibling VMs get no new pages from this.
  - Ref is anything else: refused (exit 1) naming the issue type.
- `track <brain>` with no ref: refresh everything tracked, fetching each issue once. Each tracked initiative is processed as if passed as a ref (so a VM where a tracked team newly has an epic gets its page); each milestone whose initiative is not tracked is processed as a VM ref. (Claude's call, after the builder check.)
- `--adopt <page>` on `track <ref>` (with `<ref>` a Jira key): adopt an existing page for that issue instead of creating one. See below.

**Failures.** Writes are atomic per page: if any issue a page needs (the issue itself, its child search, or one child's `view`) fails, that page is left unchanged and reported as `failed: <KEY>: <koda message>`; other pages proceed. The run exits 1 when any page failed. No snapshot is written for an issue whose page failed. (Claude's call, after the builder check.)

**Isolation from ingest.** `track` does not need a clean git tree, does not look at pending ingest batches, and never edits pages outside `initiatives/` and `milestones/` except to rewrite links on adoption. It regenerates the `initiatives/index.md` and `milestones/index.md` indexes, with the same index format `done` produces, and does not run the whole-brain planner. It also keeps the root `index.md` linking to those two indexes (a generated root index gets the missing subfolder entries, a curated one gets them under `# Unlisted`, a missing one is created as generated), and after an adoption removes the moved page from its old folder's index (a generated index is re-rendered without it, a curated one loses the list lines linking to it). (Claude's call, after the builder check.)

### Adopting existing pages

The brain already holds initiatives and VMs as `project` pages from earlier notes, marked with `subtype: initiative` or `subtype: value-milestone` (for example `projects/xy-m1-2-release-management.md`, `projects/m1-1-onboarding.md`). None has a Jira key. The user chose to adopt them rather than keep duplicates.

- Before `track` creates a new initiative or milestone page, it runs `similar` with the Jira summary and with the alias code (`XY-M1.2.1`, also tried without the prefix, `M1.2.1`) against `projects/` pages. On hits it does not create the page: it prints the candidates and exits 1 with `adopt?`, and the plugin command asks the user which page (or none) to adopt, then re-runs with `--adopt <page>` or `--no-adopt`.
- Adopting moves the page into `initiatives/` or `milestones/` (keeping its filename unless it clashes), sets `type`, removes `subtype`, adds the tracking frontmatter, and keeps all existing frontmatter (`aliases`, `sources`, `tags`, `productboard`, `parent`, ...) and body text.
- The existing sections become notes sections. `## Goal`, `## Status` and any other section not in the new layout are kept as written, after the notes sections listed for the type, in their original order (a hand-written `## Status` is renamed `## Status notes` so it does not collide with the managed block). Claude then writes the frame above them.
- Every link to the old path is rewritten across the wiki (`links.rewrite_md_targets`), and every task in `.okf/tasks.json` whose `page` is the old path is updated, so `validate` stays clean.
- The move and rewrites happen in one run; `track` prints every file it changed. Nothing is deleted.
- `track-framed <brain> <ref>`: set `frame_sha256` to the page's current `description_sha256`. Claude runs it after writing the frame.

`track` prints one line per page (`created`, `updated`, `refreshed` when only the refresh dates changed, `adopted`, `unchanged`; `relinked` for a page whose links an adoption rewrote), and lists pages that **need framing**: no `frame_sha256`, or `frame_sha256` differs from `description_sha256`. It also prints status changes (`ABC-10: Definition -> Solution Design`). Exit codes follow the existing CLI: 0 done, 1 refused, 2 usage error; a `koda` failure exits 1 with its message and writes nothing for the issues it could not fetch.

Plugin command `/second-brain:brain-track [<ref>] [--alias NAME] [--all-milestones]`: runs `track`, then for each page that needs framing, reads its latest snapshot, writes the frame sections with citations (replacing earlier frame text, keeping notes sections), and runs `track-framed`. It shows the user the status changes and the pages it framed. Brain path from `SECOND_BRAIN`, as the other commands.

### Log and validation

- `track` appends one line to `log.md` per run that changed anything: `* **Track**: 3 pages updated, 1 created, 1 adopted, 2 status changes`, followed by one sub-bullet per status change (`  * ABC-10: Definition -> Solution Design`). This is where status history lives.
- `validate` adds: `initiative` and `milestone` pages must have a `jira` key; every managed block's markers are paired; `snapshot` resolves under `raw/`; a `jira` key used by two tracked pages is an error; duplicate aliases across tracked pages are errors; a frame section missing on a tracked page is a warning.
- Indexes for `initiatives/` and `milestones/` are regenerated the same way `done` regenerates the others.

### Settings

```yaml
tracking:
  teams: []                    # your team names as they appear in Jira's Teams field
  project_teams: {}            # PROJECT_KEY: Team name, when a project's name is not the team
  closed_statuses: [Discarded, Cancelled, "Won't Do"]
```

### Testing

`pytest`, with `koda` behind an injectable fetcher and synthetic JSON fixtures shaped like `koda` output (invented keys such as `ABC-1`, `ABC-10` and its children); nothing captured from a real Jira is committed. Cover: page creation, adoption (move, link and task rewrites, sections kept), per-page failure, idempotent refresh (no new snapshot, no diff), managed-block replacement leaving hand-written text intact, status change detection, team grouping and fallback, closed epics counted, alias resolution and conflicts, ADF conversion of a representative description, validate rules.

## Left to the builder

- Running child fetches in parallel, and how many at once. Child searches must pass `--limit` high enough (200) and report truncation when `IsLast` is false.
- The exact ADF node coverage beyond the list above.
- The wording of `track`'s output lines, within the content listed.
- Whether `track` and `track-framed` share a module with snapshot code or get their own (`tracking.py` is the expected home).
