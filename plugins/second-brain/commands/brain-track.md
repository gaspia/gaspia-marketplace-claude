---
description: Track a Jira initiative or value milestone and its architecture designs in the second brain, or refresh everything tracked
argument-hint: [<ref>] [--alias NAME] [--all-milestones] [--design URL] [--no-design DESIGN] [--part-of DESIGN | --related DESIGN | --unrelate DESIGN] [--extract]
---

Brain: the path in the `SECOND_BRAIN` environment variable (`printenv SECOND_BRAIN`). If it is not set, ask the user for the path and suggest adding `"env": {"SECOND_BRAIN": "<path>"}` to their Claude Code settings, and mention `/second-brain:brain-help` for a setup check.

A `<ref>` is a Jira key or URL, a tracked page's title, stem or alias, or a design page (its title, stem, alias, Confluence page id or URL, or HLD key). `DESIGN` is a design ref.

**Relation flags.** If `$ARGUMENTS` has `--part-of DESIGN`, `--related DESIGN` or `--unrelate DESIGN`, they are not `track` flags. The ref must be a design (ask for one if none was given). Run instead, with exactly one of the three:

```bash
uv run "${CLAUDE_PLUGIN_ROOT}/scripts/okf_brain.py" track-relate "<brain>" <ref> --part-of <DESIGN>
```

Never add `--inferred` here: a relation the user sets or removes is pinned, and inference leaves it alone from then on. It prints `related <path>` for every page whose `## Related designs` changed. A `refused: ...` (exit 1, for example a `--part-of` that would make a cycle) is shown as is. Report the pages and stop.

Otherwise run:

```bash
uv run "${CLAUDE_PLUGIN_ROOT}/scripts/okf_brain.py" track "<brain>" $ARGUMENTS
```

With no arguments it refreshes every tracked initiative, milestone and design. Lines starting `warning:` go to stderr: show them (for example, `tracking.teams` is empty in `.okf/brain.yaml`). If the pages show Jira keys without links, suggest setting `tracking.jira_base_url` (for example `https://your-site.atlassian.net`) in `.okf/brain.yaml`.

`--design URL` on a milestone or initiative ref attaches that Confluence page as one of its designs; `--no-design DESIGN` detaches an attached design again (refused for a design linked through an HLD: that link is changed in Jira). `--extract` on a design ref fetches nothing and prints an `extract:` line (see Extraction).

**Adoption.** If the output has `adopt? <KEY> <summary>` lines, each followed by `  <score>  <path>  <title>` hits, nothing was written. For each key, ask the user with `AskUserQuestion`: one option per hit path, plus "Create a new page". Then run the same command again, adding `--adopt KEY=PAGE` for a chosen page or `--no-adopt KEY` for a new one.

**Framing.** For each `needs framing: <path>` line:

1. Read `${CLAUDE_PLUGIN_ROOT}/skills/ingest/references/tracking.md` once, before the first page.
2. Read the page, then the snapshot its `snapshot` frontmatter points to (page-relative).
3. Write the frame sections as that reference says, touching nothing else on the page.
4. Run `uv run "${CLAUDE_PLUGIN_ROOT}/scripts/okf_brain.py" track-framed "<brain>" <path or key>`. It prints `framed <path>`.

**Designs.** A design page (`designs/`) has `needs change entry` and `needs summary` lines; handle both for a design before marking it. Read the design rules in `tracking.md` first (once per run). All paths in these lines are brain-relative.

1. For each `needs change entry: <path> <previous> <new>[ v<old> -> v<new>]`:
   - Read both snapshots and their diff: `diff -u "<brain>/<previous>" "<brain>/<new>"`. When `<previous>` is `none`, there is nothing to compare: say what the new snapshot holds in one line.
   - Look at every image that is new or changed between the two snapshots (the image links under `raw/.../images/`; a changed diagram has a new file name), and at its predecessor when you can tell which one it replaces by name or position. Say what changed in the diagram.
   - Write one entry at the top of `## Changes`, above every earlier entry: `- <today>, v<old> → v<new>: <what changed in the design>. [n]` (a Jira design has no versions: `- <today>: <what changed>. [n]`; a Confluence design whose line has no ` v<old> -> v<new>` suffix: `- <today>, v<new>: <what changed>. [n]` with `<new>` from the page's `confluence_version`, or `- <today>: <what changed>. [n]` when that is missing too), citing the new snapshot. Follow the change entry rules in `tracking.md`; when only wording changed, the entry text is `wording only, no change to the design`, and when only images that were missing arrived, `images now available, no change to the design`.
   - Never edit, reorder or remove earlier entries, the script's `first seen` entry included.
2. For each `needs summary: <path>`:
   - Read the page's `milestones` and `initiatives`, the `## Summary` of every other design of those milestones and initiatives, and the designs the latest snapshot links (Confluence URL or page id) or names.
   - For each relation the content supports (the relation evidence rules in `tracking.md`), run `uv run "${CLAUDE_PLUGIN_ROOT}/scripts/okf_brain.py" track-relate "<brain>" <path> --part-of <other> --inferred` (or `--related <other> --inferred`). A `refused: ... by hand; inference leaves them alone` (or `leaves it alone`) means the user decided that pair: skip it and do not retry. Any other refusal (a cycle): skip it and mention it in the report.
   - Rewrite `## Summary` from the latest snapshot (its `snapshot` frontmatter), looking at its diagrams as well as the text, per the Summary rules in `tracking.md`. Embed the main architecture diagram with a page-relative path (`![<what it shows>](../raw/confluence/<pageId>/images/<file>)` or `../raw/jira/<KEY>/images/<file>`) when the design has one.
3. Then run `uv run "${CLAUDE_PLUGIN_ROOT}/scripts/okf_brain.py" track-framed "<brain>" <path>` once for that design. It prints `framed <path>`.

Write nothing else on a design page: `## Source`, `## Related designs` and `## Extracted` are managed blocks, and the frontmatter belongs to the script (`track-framed` and `track-extracted` set the hashes).

**Extraction.** For an `extract: <path> <latest>[ previous: <snapshot>]` line (from `--extract`), extract the decisions and concepts of that design. This is the only way they are written: never extract without `--extract`, and never write tasks from a design.

1. Read `${CLAUDE_PLUGIN_ROOT}/skills/ingest/references/page-types.md`, the latest snapshot `<brain>/<latest>`, the design page and every page already listed under its `## Extracted`. With `previous:`, diff it against the latest (`diff -u`) and work from what changed, as ingest does for a changed source; without it, read the whole snapshot.
2. Look at the diagrams as well as the text. Find the decisions the design states as made (its Advice & Decisions section, decision rows, an option chosen against rejected ones) and the concepts it defines or relies on that the brain should know. Run `uv run "${CLAUDE_PLUGIN_ROOT}/scripts/okf_brain.py" similar "<brain>" "<title>"` for each; every hit is a duplicate question.
3. Draft the review per `review.mode` in `<brain>/.okf/brain.yaml`, with the same rules as ingest: `source` and `batch` show the draft (decisions and concepts to create or update, each with a one-line gist; decisions to mark superseded or dropped; the duplicate questions), `autonomous` shows none but still asks the duplicate questions. Wait for approval and apply the user's corrections.
4. Write the pages per `page-types.md`, citing the design snapshot (`raw/...`) in `# Citations` and `sources`. A decision page links its design under `## Design` and the milestone under `## Project`. A concept that already exists gets a section citing the design, never a rewrite.
5. A decision the new version reverses or replaces is never deleted. Add `superseded: <today>` and `superseded_by: <new decision page>` to its frontmatter and make the first line under `## Decision` read `Superseded on <today> by [<new>](...), per [<design>](...) v<N>.` A decision only dropped from the design, with nothing replacing it, gets `superseded: <today>` with no `superseded_by` and the line `Dropped from [<design>](...) v<N> on <today>.` (a Jira design has no version: leave out ` v<N>`). Leave `status` alone: it only means `inferred`.
6. Run `uv run "${CLAUDE_PLUGIN_ROOT}/scripts/okf_brain.py" track-extracted "<brain>" <path> <page>...` with every page written or updated (brain-relative, for example `decisions/use-nats-events.md`), superseded decisions included. It prints `extracted <path>`. Then run `uv run "${CLAUDE_PLUGIN_ROOT}/scripts/okf_brain.py" validate "<brain>"` and fix every error.

**Report** to the user:

- Status changes (`status: <KEY> <old> -> <new>`).
- Pages created, updated, refreshed (`refreshed <path>`: only the refresh dates changed), unchanged, adopted (`adopted <old> -> <new>`) and framed, pages whose links an adoption rewrote (`relinked <path>`), and the final summary line.
- Designs: created, changed (with the change entry you wrote, in full), unchanged; relations you inferred; with `--extract`, the pages written and the decisions marked superseded.
- Every `skipped:` line (a design on a Google Doc or another link, not supported yet).
- Every `images missing:` line. When any of them mentions a missing Confluence attachment permission, tell the user once, at the end, to run `koda tool atlassian auth login` and then `/second-brain:brain-track` again: the next refresh downloads the images.
- Anything marked `truncated:`.
- Every `failed:` entry. If a failure is a `koda` authentication error, tell the user to run `koda tool atlassian auth status`.

Exit 1 means a page failed, adoption is needed, or the run was refused (`refused: ...` on stderr, for example unreadable settings or `--extract` on a ref that is not a design): show the message. Exit 2 is a usage error: show the correct form from the argument hint. Never commit and never run git write commands: the user reviews the changes in git.
