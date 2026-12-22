# Design Tracking: Design

Status: draft for approval, 2026-12-09.
Builds on: `2026-11-20-initiative-tracking-design.md` (initiative and milestone tracking). Terms, conventions and exceptions defined there apply here unless restated.

## Intent

The user tracks the value milestones (VMs) their team contributes to. Each VM's cross-team "how" lives in a High-Level Architecture document, which Shapers calls an Architecture Design (AD). Today the brain only lists the VM's HLD Jira item (key, summary, status) under `## Design work`; the design itself is never read.

ADs keep changing while a VM is shaped and built: options are dropped, assets and teams are added, decisions are reversed. The user wants to **keep up with how a design changes** without re-reading it, and, **when they ask**, pull the decisions and concepts it contains into the brain's existing decision and concept pages.

## Goals

- Each AD of a tracked VM gets its own page, linked both ways with its milestone page.
- ADs are found automatically from the VM's HLD Jira items; one can also be attached to a VM by its Confluence URL.
- Every refresh notices when an AD changed, keeps a dated copy of each version, and records on the AD page what changed, in a few readable lines per change.
- The AD page carries a short summary of the current design.
- Every version keeps its images (architecture and sequence diagrams are usually images), viewable in Obsidian next to the text, and a changed diagram is part of the change entry.
- On request, decisions and concepts are extracted from the latest version into `decisions/` and `concepts/` pages, cited to the AD version; a re-extract after changes updates them and marks reversed decisions superseded.

## Non-goals

- Google Docs, local files or pasted text as AD sources (later; a Google Doc deliverable is reported, not fetched).
- Diagrams drawn by a Confluence macro that `koda` does not export as an image (they stay as the placeholder `koda` gives).
- Technical Designs, Experience Designs and Threat Models (the same machinery could take them later).
- Tasks from ADs: extraction creates no tasks.
- Writing back to Confluence or Jira.
- Reviewing or scoring the design (that is Shapers' `/review-ad`).

## Anti-goals (failure even if it "works")

- A change log that is noise: entries for version bumps that changed nothing readable, or entries that paraphrase the whole document instead of saying what changed.
- Extraction that runs on its own: decisions and concepts are written only when the user asks.
- Extracted decisions that silently disappear or get overwritten when the AD changes; a reversed decision must stay, marked superseded.
- Real Confluence or Jira content in this public repository (tests, examples, fixtures, commit messages).

## Constraints

- Same stack and rules as tracking: Python via `uv`, the `okfmig` package, `koda` as the only Atlassian client, atomic writes per page, the script never commits.
- `koda tool confluence get <id|url> --json` returns `{pageId, spaceKey, title, url, version, content, warnings}`, with `content` as markdown. It does not return who made the version or when.
- `koda tool confluence search --cql "<CQL>" --json` returns results with `author` and `lastModified`; `id = <pageId>` finds one page. `author` is the page's **creator**, not its last editor (checked against pages the user last modified but did not create), and `koda` exposes no last editor. So the brain records when a page was last modified, never who changed it.
- The HLD's design link is Jira's "Link to deliverable" field, `customfield_15827` (the first http(s) URL in it), as in Shapers' `jira-design-source.mjs`. The HLD issue type is named `HLD`.
- `koda tool confluence get <id> --out <dir>` downloads the page's attachment images and points the markdown at the saved files. Without the Confluence attachment permission it downloads nothing, keeps `![name](name.png)` references and puts `could not download N image(s) (missing Confluence attachment permission)` in `warnings` (seen on a real AD whose three diagrams are PNG attachments). The fix is a one-time `koda tool atlassian auth login`.
- `koda tool jira workitem attachment download <KEY> [--id ID ...] --out <dir>` downloads an issue's attachments, for images in an HLD description.
- An HLD with no deliverable link but with a description is itself the design (Shapers imports its description as the AD).

## Approaches considered

1. **Track ADs inside `brain-track` (chosen).** New `design` page type; ADs found through the milestone's HLD children or attached by URL; refresh compares versions, snapshots changes, and Claude writes a change entry and the summary; `--extract` on request. Reuses snapshots, refs and aliases, refresh-everything, failure handling and the plugin command's Claude step. More to build, but the change log sits next to the VM it belongs to, and refreshing everything covers designs too.
2. **ADs as ordinary ingest sources.** The user re-ingests the URL when they think it changed. Cheap, but nothing notices changes and there is no change log, which is the main goal.
3. **A separate `brain-design` command.** Same behaviour as 1, but a second refresh loop to remember and duplicated snapshot and alias machinery.

The user picked 1.

## Decisions made with the user

- Purpose: keep up with how a design changes; pull decisions and concepts out of it when needed.
- Approach 1: designs are tracked by `brain-track`.
- Usage, as shown to and accepted by the user:
  - `/second-brain:brain-track <vm>` picks up the VM's ADs from its HLD items.
  - `/second-brain:brain-track <vm> --design <confluence-url>` attaches an AD that Jira does not link.
  - `/second-brain:brain-track <design> --extract` extracts decisions and concepts.
  - The AD page shows its milestone, Confluence version, a Summary, a Changes log (newest first; date, versions, what changed) and links to the pages extracted from it. The sketch the user saw also named who made each change; `koda` cannot tell (see Constraints), so that is dropped (Claude's call, after the builder check).
- First sources: Confluence pages and HLD Jira descriptions.

## Design

### Page type and folder

New entry in `WIKI_FOLDERS`, the schema template, `page-types.md` and the default type rules written by `init`:

| Type | Folder | Use for |
| --- | --- | --- |
| `design` | `designs/` | An architecture design (AD/HLD) of a tracked milestone, tracked from Confluence or Jira. |

Filename: kebab-case of the source title (the Confluence page title, or the HLD summary for a Jira-description design). Never renamed on refresh; `title` follows the source.

As with initiatives and milestones, only `track` creates design pages. Ingest may add to their notes sections, never to the summary, the change log or the managed blocks.

### Where a design comes from

For each milestone page `track` builds, it already fetches the VM's children. For every child whose issuetype is `HLD` and whose status is not in `tracking.closed_statuses`:

- **Deliverable is a Confluence page**: the design source is that page (kind `confluence`).
- **Deliverable is a Google Doc or another URL**: reported as `skipped: <KEY>: design on <Google Doc|other link>, not supported yet`; nothing written.
- **No deliverable, the description links Confluence pages**: each distinct Confluence page linked in the description (as a link, an inline card or a bare URL) is a design source (kind `confluence`). Google Doc links in the description are reported as skipped, as above.
- **No deliverable, no linked page, non-empty description**: the design source is the HLD issue's description (kind `jira`).
- **No deliverable, empty description**: nothing to track; no line.

A sample of 60 recent HLD items (read-only, 2026-12-09) showed why the description matters: 7 set the deliverable field, 13 link a Confluence page in the description instead, 5 a Google Doc, the rest carry the design as text. All had a Value Milestone or a Solution Enabler as parent, none an initiative, and most VMs had two HLDs.

`VIEW_FIELDS` gains `customfield_15827`, so the deliverable comes from the child `view` calls `track` already makes.

`--design <confluence-url>` on a VM ref attaches a Confluence page to that VM (kind `confluence`, no HLD key). It is remembered on the design page (`milestones` frontmatter), so later refreshes keep tracking it with no flag. `--no-design <design-ref>` on a VM ref detaches it again (the page stays, with the "no longer linked" line once no VM links it).

**One design, several VMs.** A design page is keyed by its source: one page per Confluence page id, or per HLD for a Jira-description design. An AD that several VMs link (through their HLDs, or attached) is one design page whose `milestones` lists each of them; each milestone's `## Design work` links to it. Refreshing any of those VMs refreshes the design. (Claude's call, after the builder check.)

A VM whose HLD disappears, closes or changes its deliverable drops out of that design's `milestones` on the VM's next refresh. A design no VM links any more is not deleted: the page stays, its Source block says `No longer linked from any tracked milestone (as of <date>).`, and refreshes stop fetching it until it is linked again or re-attached with `--design`. When an HLD's deliverable moves to a different Confluence page, that is a new design page; the old one gets the "no longer linked" line.

### Several designs, and how they relate

A VM, or an initiative, often has several ADs: a general one and others for a sub-section, a component or one team's part. Each is simply its own design page, found through its own HLD (or attached with `--design`). How they relate varies too much to detect mechanically (the user: "It varies"), so relations come from two places:

- **Inferred by Claude** from the design's content when it writes the Summary: the AD says it details or extends another tracked design, links its Confluence page, or names it. Claude records it with `track-relate ... --inferred`, and the Summary says why in one cited line.
- **Set by the user**: `/second-brain:brain-track <design> --part-of <other-design>` or `--related <other-design>`, and `--unrelate <other-design>` to remove a wrong one (inferred or not). A relation the user set or removed is never changed by inference again.

Two kinds of relation: `part_of` (this design details a part of a more general one; at most one) and `related` (any number, symmetric). A relation may cross VMs and initiatives.

**Initiative-level designs.** No HLD sits under an initiative, so an initiative-wide AD is attached by hand: `track <brain> <initiative-ref> --design <confluence-url>`. The design page then lists the initiative instead of (or besides) milestones, and the initiative page gets a `## Designs` managed block listing its designs and, indented under each, its parts.

### Frontmatter

Common fields, plus:

```yaml
milestones: [../milestones/xy-m1-2-1-release-dashboard.md]
initiatives: []                    # initiatives this design was attached to
part_of: ../designs/release-management-ad.md        # optional
part_of_inferred: true             # absent when the user set it
related: [../designs/release-dashboard-ui-ad.md]    # optional
related_inferred: [../designs/release-dashboard-ui-ad.md]   # the subset Claude inferred
relations_pinned: [../designs/audit-log-ad.md]      # pairs the user set or removed; inference leaves them alone
design_source: confluence          # confluence | jira
confluence: "1234567"              # page id; confluence only
confluence_url: https://example.atlassian.net/wiki/spaces/ARCH/pages/1234567
confluence_version: 17             # confluence only
hld: [ABC-31]                      # the HLD issues linking this design, when any
jira_url: https://example.atlassian.net/browse/ABC-31   # when jira_base_url is set
synced: 2026-12-09
snapshot: ../raw/confluence/1234567/2026-12-09.md       # or ../raw/jira/ABC-31/2026-12-09.md
content_sha256: 9f2c...            # of the latest snapshot's content
summary_sha256: 9f2c...            # content hash the Summary was last written from
changes_sha256: 9f2c...            # content hash the last change entry was written up to
extracted_sha256: 9f2c...          # content hash of the last extraction; absent until extracted
extracted_snapshot: ../raw/confluence/1234567/2026-11-28.md   # snapshot the last extraction read
```

The script owns everything above except `summary_sha256`, `changes_sha256` and `extracted*`, which are set by the commands Claude runs after writing (`track-framed`, `track-extracted`, below). Aliases and sources follow the tracking rules (appended, never dropped). A design page gets no automatic alias; `--alias` works on design refs as on others.

### Page body

1. Frame (Claude): `## Summary`: what the design proposes now, in a short paragraph and a few bullets (solution, impacted assets and owning teams, key directions, open questions), cited to the latest snapshot. Rewritten whenever the content changed.
2. Claude-owned, append-only: `## Changes`, newest first.
3. Managed (script): `## Source`.
4. Managed (script): `## Related designs`, present when it has any: `Part of`, `Parts` (the designs whose `part_of` is this one) and `Related`, each a link, inferred ones marked `(inferred)`.
5. Managed (script): `## Extracted`, present once an extraction ran.
6. Notes: `## Decisions`, `## Open questions` (omitted while empty).
7. `# Citations`.

`## Source` reads, for Confluence: `[Confluence](<url>) v17, last modified 2026-12-08 (as of 2026-12-09, [copy](../raw/confluence/1234567/2026-12-09.md)). Milestone: [XY-M1.2.1 Release dashboard](../milestones/...). HLD: [ABC-31](...), In Review.` For a Jira-description design, the HLD key and status and the snapshot. The last-modified date comes from the CQL search; when that search fails or returns nothing, the clause is left out and the page is not failed. Several milestones or HLDs are listed comma-separated.

`## Extracted` lists every page ever extracted from this design, as links, a superseded decision marked `(superseded)`, ending with `Last extracted <date>, from v<N>.` It is the record of which decisions came from this design, so a re-extract can find and supersede them. (Claude's call, after the builder check.)

**Change entries.** The first time a design is seen, the entry is `- 2026-11-28: first seen, v14.` written by the script itself (no Claude step needed). Every later entry is written by Claude from the diff between the previous and the new snapshot:

```markdown
- 2026-12-09, v14 → v17: switched from polling to NATS events for dependency updates;
  added Asset Catalog (team Apollo) to impacted assets; Cost analysis filled in. [3]
```

One entry per refresh that found changes, however many Confluence versions it spans. Entries say what changed in the design (solution, requirements, assets and teams, sequencing, decisions, analyses, open questions), not wording edits; an entry for a change that is only wording reads `wording only, no change to the design`. Claude never edits earlier entries.

### Snapshots

- Confluence: `raw/confluence/<pageId>/<YYYY-MM-DD>.md` (the page title, URL, version and the markdown `content`) and `.json` (the `koda` JSON, plus the CQL `lastModified`). Jira-description designs reuse the HLD's existing `raw/jira/<KEY>/` snapshots.
- **Images.** Downloaded on every fetch into a scratch directory, then stored content-addressed under `raw/confluence/<pageId>/images/<sha256-12>-<original-name>` (Jira: `raw/jira/<KEY>/images/...`), written once and never changed. The snapshot `.md` links each image by that relative path, so an Obsidian or markdown preview of the snapshot shows the diagrams. An unchanged image across versions is stored once; a changed one gets a new file, so every version keeps exactly the images it had. For Jira-description designs, the ADF converter renders a media node as a link to its stored image instead of `[image]` when the attachment was downloaded.
- `content_sha256` covers the text and the image hashes, so a diagram-only change is a change: new snapshot and a change entry.
- **Images that could not be downloaded** (permission, a failed attachment) stay as filename references in the snapshot, and the run prints `images missing: <design>: <N> (<koda warning>)`; the page is not failed. A later refresh that gets them writes a new snapshot, with a change entry `images now available, no change to the design` when nothing else changed. The plugin command tells the user once per run to run `koda tool atlassian auth login` when any were missing for lack of permission.
- A new snapshot is written only when the content differs from the latest one; a version bump with identical content only updates `confluence_version` and `synced`. Same-day suffixes, immutability and "not ledger entries" as in tracking.
- `content_sha256` hashes the snapshot's content (for Jira, the description), so the "needs" checks below compare content, not version numbers.

### Commands

Script (`okf_brain.py`):

- `track <brain> <vm-or-initiative-ref> --design <confluence-url>`: refresh the VM or initiative as usual and attach the page as one of its designs. Refused (exit 1) when the ref is neither or when `koda` cannot read the page. `track <brain> <vm-ref> --no-design <design-ref>` detaches an attached design from that VM; refused when the design is linked through an HLD (detach it in Jira).
- `track <brain> [<ref>]`: as today, and for every milestone page it builds, create or refresh that VM's designs. A design ref (alias, title, stem, Confluence page id or URL) refreshes that one design and its milestone. `track <brain>` with no ref refreshes all designs with their milestones.
- After a run, `track` prints, besides today's lines, per design page:
  - `needs summary: <path>` when `summary_sha256` differs from `content_sha256`;
  - `needs change entry: <path> <previous-snapshot> <new-snapshot> v<old> -> v<new>` when `changes_sha256` differs from `content_sha256`.
- `track-framed <brain> <design-ref>`: sets `summary_sha256` and `changes_sha256` to `content_sha256`. Claude runs it after writing the summary and the change entry.
- `track-relate <brain> <design-ref> (--part-of <design-ref> | --related <design-ref> | --unrelate <design-ref>) [--inferred]`: writes the relation on both pages (for `related`) or on the part (for `part_of`, refused when it would make a cycle) and re-renders `## Related designs` on every page involved. With `--inferred` it is refused for a pinned pair; without it, it pins the pair.
- `track-extracted <brain> <design-ref> <page>...`: sets `extracted_sha256` and `extracted_snapshot` to the latest, and merges the given pages into the `## Extracted` block (existing entries kept; the superseded marker read from each decision page).
- `track <brain> <design-ref> --extract`: does not fetch; prints `extract: <path> <latest-snapshot> [previous: <extracted_snapshot>]` for the plugin command to act on. Refused when the ref is not a design.

The milestone's `## Design work` block links an HLD to its design page when one exists (`- [ABC-31](url) HLD: Release dashboard design, In Review → [design](../designs/release-dashboard-design.md)`) and lists attached designs with no HLD as `- Design (attached): [<title>](../designs/...)`.

Failures follow tracking: a design whose fetch fails is reported `failed: <design>: <koda message>` and left unchanged; its milestone page still refreshes. The run exits 1 when any page failed.

Log: the run's `* **Track**` line also counts designs (`2 designs changed, 1 created`), with one sub-bullet per changed design (`  * release-dashboard-design: v14 -> v17`).

### The plugin command

`/second-brain:brain-track [<ref>] [--alias NAME] [--all-milestones] [--design URL] [--no-design DESIGN] [--part-of DESIGN | --related DESIGN | --unrelate DESIGN] [--extract]`. The relation flags take a design ref and call `track-relate` without `--inferred`.

After `track`, besides framing initiatives and milestones:

- For each `needs change entry`: read both snapshots and their `diff -u`; look at every image that is new or changed between them (and its predecessor, when one is identifiable by name or position) to say what changed in the diagram; write the entry at the top of `## Changes` with a citation to the new snapshot.
- For each `needs summary`: read the other designs of the same milestones and initiatives (their Summaries), and the designs the content links or names; record relations it supports with `track-relate --inferred` (skipping pinned pairs). Then rewrite `## Summary` from the latest snapshot, looking at its diagrams; the Summary embeds the main architecture diagram (`![](../raw/confluence/<pageId>/images/...)`) when the AD has one.
- Then `track-framed` for that design.
- Report per design: created, changed (with the change entry's text), unchanged; and the skipped Google Doc designs.

With `--extract`:

1. Read `skills/ingest/references/page-types.md`, the latest snapshot, and the pages already listed under `## Extracted`. On a re-extract (`previous` given), diff the previous extracted snapshot against the latest and work from what changed, as ingest does for a changed source.
2. Look at the diagrams as well as the text. Find the decisions the AD states as made (its Advice & Decisions section, decision rows, chosen options against rejected ones) and the concepts it defines or relies on that the brain should know. Run `similar` for each; every hit is a duplicate question.
3. Draft the review per `review.mode` in `.okf/brain.yaml` (same rules as ingest: show it in `source` and `batch` mode, ask only the duplicate questions in `autonomous`), and wait for approval.
4. Write the pages per `page-types.md`, citing the AD snapshot. A decision page links its design (`## Design`) and the milestone (`## Project`). A concept that already exists gets a section citing the AD, never a rewrite.
5. A decision the new version reverses or replaces is not deleted: its page gets `superseded: <date>` and `superseded_by: <new decision page>` in frontmatter and a first line `Superseded on <date> by [<new>](...), per [<design>](...) v<N>.` under `## Decision`. A decision that was only dropped from the AD (nothing replaces it) gets `superseded: <date>` with no `superseded_by`, and the line `Dropped from [<design>](...) v<N> on <date>.`. These are their own fields, not `status`, which ingest already uses for `inferred`; a decision can be both. (Claude's call, after the builder check.)
6. Run `track-extracted` with every page written or updated, then `validate`.

Extraction does not go through ingest's snapshot, ledger and batches: the AD is already snapshotted, and a second copy and a `sources/` summary page would duplicate the design page. It reuses ingest's page rules, `similar` and review mode instead. Never commits.

### Page-type changes

- `page-types.md`: add `design` (sections above; created only by `track`; ingest may add to Decisions and Open questions only).
- `decision`: optional `superseded` (date) and `superseded_by`, the first-line note, and an optional `## Design` link.

### Validation

`validate` adds, for `design` pages: every `milestones` and `initiatives` entry must resolve, and a design has at least one; `part_of` and `related` resolve to design pages; `part_of` has no cycles; `confluence` or `hld` must be set; a Confluence page id, or a Jira-description HLD, used by two design pages is an error; `snapshot` and `extracted_snapshot` resolve under `raw/`; managed markers are paired; a missing `## Summary` or `## Changes` is a warning; a `superseded_by` that does not resolve is an error.

### Settings

None new. Designs use `tracking.closed_statuses` and `tracking.jira_base_url`.

### Testing

`pytest` with the injectable fetcher extended to Confluence (`get`, CQL `search`) and synthetic fixtures only (`example.atlassian.net`, keys like `ABC-31`, invented page ids and text). Cover: image download stored content-addressed and shared across versions; diagram-only change produces a snapshot; missing images reported without failing, and filled in later; Jira media nodes linked to stored attachments; design discovery from HLD children (Confluence deliverable, Google Doc skipped, description design, closed HLD ignored); `--design` attach and `--no-design` detach; one design linked from two VMs; Confluence links found in an HLD description; an initiative-level design; `track-relate` (both sides written, cycle refused, pinned pairs refused with `--inferred`, unrelate); first-seen entry; content change produces a snapshot and `needs change entry` with the right snapshot pair and versions; version bump with identical content produces neither; date lookup failure leaves the clause out; unlinked design keeps its page with the "no longer linked" line; Design work links; `track-framed` and `track-extracted` bookkeeping; `--extract` output with and without a previous extraction; validate rules; superseded decision validation.

## Left to the builder

- Whether design code lives in `tracking.py` or a new `designtrack.py` module, and how the Confluence fetcher shares the Jira fetcher's interface.
- The exact snapshot `.md` layout, within the content listed.
- Wording of output lines, within the content listed.
- Whether Confluence fetches run in parallel with the Jira child fetches.
- Which attachments count as images (by extension or MIME type), and whether Jira attachments are downloaded selectively by the ids the description's media nodes reference.
