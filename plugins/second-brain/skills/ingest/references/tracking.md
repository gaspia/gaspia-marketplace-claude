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
