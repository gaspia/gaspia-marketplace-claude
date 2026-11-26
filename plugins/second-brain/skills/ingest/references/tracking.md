# Tracking: framing rules

Read this once before framing tracked pages (`initiative` and `milestone`). `track` writes the Jira facts into managed blocks and the snapshot; you write the frame, the sections that distill the Jira description.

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
