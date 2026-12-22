# Tracking: framing rules

Read this once before framing tracked pages (`initiative` and `milestone`) or writing a design's Summary and change entries (`design`, see [Designs](#designs)). `track` writes the Jira and Confluence facts into managed blocks and the snapshots; you write the frame, the sections that distill the source.

## Which pages need framing

`track` prints `needs framing: <path>` for a page with no `frame_sha256`, or whose `frame_sha256` differs from `description_sha256` (the description changed). Read the page's latest snapshot, the file named by its `snapshot` frontmatter (page-relative, under `raw/jira/<KEY>/`), and write the frame from that.

## Frame sections

Headings, exact and in this order, at the top of the page:

- Initiative: `## North Star`, `## Problem`, `## Outcomes`, `## Success Metrics`, `## Context`, `## Use Cases`.
- Milestone: `## Problem`, `## Outcomes`, `## Use Cases`, `## Success Metrics`.

Map the description's own headings onto them: "Problem Statement" is Problem, "Main Use Cases / JTBDs" is Use Cases, and so on. Text under a heading the frame does not have goes under the closest frame section, or is left out when it is only about status, people or links (the managed blocks already hold those).

## Distill, do not improve

- A faithful, cited distillation of the description. Shorten and tidy it; never add, infer, sharpen or reword a claim into something it does not say.
- Problem is the pain, Outcomes the value, Success Metrics as stated (ideally "from baseline to target within timeframe", but only when the source says so). Do not fix a weak metric: write it as the source has it.
- Cite the snapshot as `[n]` after each claim. The page ends with `# Citations`, a numbered list linking the snapshots. Reuse the number of a snapshot already listed; a refresh adds the new snapshot as the next number. Add the snapshot to the page's `sources` as `{resource, title}` when it is not there already. Never drop a `sources` entry.

## A section the description does not cover

Write exactly `Not defined in the source (as of <YYYY-MM-DD>).` with the date of the snapshot you read. A missing North Star or missing success metrics is itself information. This is the only placeholder text the brain allows, and only in frame sections.

## On refresh

- Replace only the text of frame sections. Keep every other part of the page as it is.
- Never touch notes sections (`## Timeline`, `## People`, `## Decisions`, `## Open questions`), extra sections, or any section outside the frame. On an adopted page the hand-written sections that collided with the frame or managed headings were renamed `## <Heading> notes`: leave them alone too.
- Never write inside `<!-- okf-track:NAME -->` markers: `track` owns that text and replaces it on every run. Do not move, add or remove a marker.
- Do not edit the `jira*`, `status_since`, `synced`, `snapshot`, `description_sha256` or `frame_sha256` frontmatter. `track-framed` sets `frame_sha256` after you finish.

## Style

Plain punctuation: no em dashes. Keep the source's own terms and names.

## Designs

A `design` page (`designs/`) tracks one architecture design (AD/HLD) of a tracked milestone or initiative, from a Confluence page or an HLD's Jira description. Its sections, in order: `## Summary` and `## Changes` (yours), managed `## Source`, `## Related designs` and `## Extracted` (the script's), notes `## Decisions` and `## Open questions`, then `# Citations`. Snapshots live under `raw/confluence/<pageId>/` or `raw/jira/<KEY>/`, their images under `images/` next to them; snapshot `.md` files link the images by relative path, so open the image files to see the diagrams.

`track` prints `needs summary: <path>` when the content changed since the Summary was written, and `needs change entry: <path> <previous> <new>[ v<old> -> v<new>]` when it changed since the last change entry. After writing both, `track-framed <path>` records them.

### Summary

- What the design proposes now: a short paragraph, then a few bullets: the solution, the impacted assets and their owning teams, the key directions or decisions, and the open questions. Only what the latest snapshot says, cited `[n]`; the same "distill, do not improve" rules as the frame.
- Read the diagrams as well as the text. When the design has a main architecture diagram, embed it below the paragraph with a page-relative path, for example `![Release dashboard components](../raw/confluence/1000001/images/3f9a1c2e4b5d-architecture.png)`.
- An inferred relation gets one cited line saying why, for example `Details the notifications part of [Release management AD](release-management-ad.md) [2].`
- Rewrite the whole Summary each time; it describes the current version only. History belongs in Changes.

### Change entries

- One entry per refresh that found changes, however many versions it spans, at the top of `## Changes` (newest first): `- <YYYY-MM-DD>, v<old> → v<new>: <what changed>. [n]` for Confluence, `- <YYYY-MM-DD>: <what changed>. [n]` for a Jira description. The date is the day you write it; cite the new snapshot.
- Say what changed in the design: the solution, requirements, impacted assets and teams, sequencing, decisions, analyses filled in or removed, open questions added or closed. A few clauses separated by semicolons, not a paraphrase of the document, and not wording edits.
- Read the diff and look at every new or changed image (and the one it replaces, when you can tell by name or position). A changed diagram is a change: say what it now shows differently.
- When only the wording changed, the entry text is exactly `wording only, no change to the design`. When the only difference is images that were missing before and are now downloaded, it is exactly `images now available, no change to the design`.
- Never edit, reorder or remove earlier entries, including the script's `first seen` entry.

### Relations

Relations come from evidence in the design's own content, never from similar titles or a shared milestone alone:

- `part_of` (at most one): the design says it details, extends or covers a part of another tracked design, or is a sub-design of it, and links its Confluence page or names it.
- `related`: the design links or names another tracked design as a dependency, a counterpart or required reading, without being part of it.
- No such evidence: no relation. Candidates are the other designs of the same milestones and initiatives (read their Summaries) and any tracked design the content links (Confluence URL or page id) or names.

Record each with `track-relate <path> --part-of <other> --inferred` or `--related <other> --inferred`. A refusal for a pair set or removed by hand is final for inference: skip it. Never use `--unrelate` yourself; removing a relation is the user's call.

### What you never touch on a design page

The managed blocks between `<!-- okf-track:NAME -->` markers, the frontmatter (the script and `track-framed` / `track-extracted` set it, including `summary_sha256`, `changes_sha256` and `extracted*`), and the notes sections, which ingest fills.

## Assets

An `asset` page (`assets/`) describes a long-lived resource such as an ODC service. Its sections, in order: a short description (no heading), `## Purpose`, `## How it works`, `## Dependencies`, `## Owner`, `## Projects`, `## People`, `## Decisions`, `## Changes`, managed `## Used by` and `## Bundle`, then `# Citations`. Omit empty ones. `/second-brain:brain-asset` imports the asset's OKF bundle (generated in okf-bundles from the code) as an immutable snapshot under `raw/okf-bundles/<bundle>/<YYYY-MM-DD>[-N]/`, a full copy whose relative links work; a page it creates also gets the repo's `README.md` and `catalog-info.yaml` copied under `raw/github/<owner>/<repo>/<YYYY-MM-DD>[-N]/`.

`asset` prints `needs catalog: <path> <readme|none> <catalog|none>` for a page it created, `needs summary: <path>` when the bundle changed since How it works was written, and `needs change entry: <path> <old-dir> <new-dir> <old7> -> <new7>` when it changed since the last change entry. After handling them, `asset-framed <path>` records it. A `failed: <path>: <reason>` line means that page was left unchanged; the other assets' `needs ...` lines are handled all the same.

A bundle belongs to one asset page: `asset` refuses `bundle NAME is already linked from <path>` (tell the user which page has it), and a new page needs letters or digits in its name (`<asset> gives no file name`). When the asset has no page, `asset` may first list at most 3 existing pages to adopt (`adopt? <asset>`): ask the user which, or whether to create one.

### Catalog half

Only for a page `asset` created, from the two catalog snapshots, every fact cited `[n]` to the snapshot it comes from (add each snapshot you cite to `sources`):

- `description` and the short description line: what the asset is, in one sentence.
- `aliases`: the Backstage name (`metadata.name`) and the repo name.
- `subtype` and the tag matching it, from the known subtypes (`odc-service`: a microservice with a GitHub repo, a Backstage entry and an owner team). When none fits, ask the user; never invent one.
- `backstage`: the catalog entry URL, only when the Backstage site is known from the catalog file or an existing asset page. Otherwise leave it out; never guess a URL.
- `## Purpose`: what the asset does, the APIs it provides and consumes, its data stores, its system and value stream, as the existing asset pages do.
- `## Owner`: take the catalog's `spec.owner` and run `similar` with it, keeping the hits under `areas/`. One clear hit: link it, and add the asset to that area's `## Assets` (with a link back). Several hits or none: ask the user. An area page is created only with the user's yes, per the page rules. Never link a value stream as the owner.
- The review follows `review.mode`: in `source` and `batch` mode show the draft page and wait for approval before `validate`; in `autonomous` mode ask only the questions.

A refresh never re-reads the catalog files: catalog facts change through ingest or by hand.

### How it works

- A map of the asset for a reader about to work on it, not a copy of the bundle. Distilled from the latest snapshot (the page's `bundle_snapshot`): its `overview.md`, its root and area `index.md` files and the concepts they point to, as needed.
- A short paragraph on how the asset is built: its main components and the data flow between them. Then bullets: the main entry points (APIs, message contracts, jobs), the data it owns, its external dependencies, the architecture rules the code follows (the bundle's tenets), and "where to look" links to the snapshot's area `index.md` files, page-relative, for example `[Catalog sync](../raw/okf-bundles/example-service/2026-12-15/catalog-sync/index.md)`.
- Cite every claim `[n]` to the snapshot file it comes from (`overview.md` or a concept), never to the bundle in general.
- Embed nothing: Mermaid and other diagrams stay in the bundle; link to them instead.
- Rewrite the whole section each time; it describes the current bundle only. History belongs in Changes.
- Distill, do not improve: the same rules as the frame. Say only what the snapshot says; no advice, no gaps filled from elsewhere.

### Dependencies

- One line per other asset this one calls or consumes, with what for, cited to the snapshot file that says so. Link the asset page when the brain has one; otherwise write the name as plain text.
- Record each linked one with `asset-relate <path> --depends-on <other> --inferred`. For an inferred dependency (in `depends_on_inferred`) the bundle no longer supports, run `asset-relate <path> --undepend <other> --inferred`. A refusal for a pair set or removed by hand is final for inference: skip it. Never use these flags without `--inferred` yourself; pinning a pair is the user's call.
- A plain-text dependency (no page) is not recorded with `asset-relate`.
- After a new bundle replaced the old one (`now imported from bundle`), re-check every inferred dependency against the new bundle.

### Change entries

- One entry per refresh that found changes, however many snapshots it spans, at the top of `## Changes` (newest first): `- <YYYY-MM-DD>, code <old7> → <new7>: <what changed in the asset>. [n]`, citing the new snapshot's `overview.md`. The date is the day you write it.
- Work from `diff -ru` of the two snapshot folders the line names, skipping `.okf-docs/status.json` and `log.md` (`-x status.json -x log.md`).
- Say what changed in the asset: endpoints or message contracts added or removed, new dependencies, configuration, architecture rules, behaviour. A few clauses separated by semicolons, not a paraphrase of the diff.
- When only the wording changed, the entry text is exactly `wording only, no change to the asset`.
- Never edit, reorder or remove earlier entries, including the script's `first imported` and `now imported from bundle` entries.

### What you never touch on an asset page

The managed blocks between `<!-- okf-track:NAME -->` markers (`## Used by`, `## Bundle`), the snapshots under `raw/`, and the script-owned frontmatter: `okf_bundle`, `bundle_snapshot`, `code_url`, `code_commit`, `bundle_verified`, `bundle_synced`, `content_sha256`, `summary_sha256`, `changes_sha256`, `changes_snapshot`, `changes_commit`, `depends_on`, `depends_on_inferred` and `relations_pinned` (`asset`, `asset-framed` and `asset-relate` set them).
