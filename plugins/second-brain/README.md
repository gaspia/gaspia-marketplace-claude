# second-brain

Turn your notes into a linked, cited wiki and a follow-up list, kept as Markdown in git (Obsidian optional).

New here? Read the next two sections, then follow [Quick start](#quick-start). Stuck at any point? Run `/second-brain:brain-help` in Claude Code: it checks your setup and tells you the next step.

## What is a second brain?

You already take notes: meeting notes, 1:1s, design discussions, training. They pile up in folders and you rarely read them again. A second brain is a small wiki built from those notes: one page per concept, project, area, person and decision, linked to each other, so that what you learned in a meeting last month is one click away when you need it.

This plugin has Claude build and maintain that wiki for you, in the style of Andrej Karpathy's "LLM wiki" idea. You point it at your notes; it keeps an untouched copy of each one, writes or updates the wiki pages it affects, and cites the original note for every claim. It also picks out the things *you* said you would do, so `/second-brain:brain-today` can tell you what is overdue or due today.

The brain is plain Markdown files in a git repo you own. Claude never commits: you review every change with `git diff` and commit it yourself.

## An example

Say you ingest this note:

```markdown
# Checkout sync 2026-12-03

Sam Rivera (payments lead) explained the Retry Budget: each caller may retry
at most 10% of its requests, so a slow dependency can't be flooded by retries.
We agreed to adopt it for the Checkout Service before the January launch.
I will send Sam the load-test results by Friday 2026-12-04.
```

Claude proposes a review (pages to create or update, possible duplicates, actions found) and, once you approve it, writes:

`concepts/retry-budget.md`

```markdown
A Retry Budget caps how many requests a caller may retry, so a slow dependency
is not flooded by retries [1].

## Details

Each caller may retry at most 10% of its requests [1].

# Citations

1. [Checkout sync 2026-12-03](../raw/notes/checkout-sync.md)
```

`people/sam-rivera.md`

```markdown
## Role

Payments lead [1].

## Works on

- [Checkout Service](../projects/checkout-service.md) [1]
```

`projects/checkout-service.md` gets a decision line ("Adopt the [Retry Budget](../concepts/retry-budget.md) before the January launch [1]"), `sources/2026-12-03-checkout-sync.md` summarises the note and lists every page it touched, and `raw/notes/checkout-sync.md` is the untouched copy every citation points to.

On Friday 2026-12-04, `/second-brain:brain-today` shows:

```text
Due today (1)
  3f9a1c2e  2026-12-04  me  Send Sam the load-test results  (sources/2026-12-03-checkout-sync.md)
```

## What you need

- [Claude Code](https://docs.claude.com/en/docs/claude-code) with this plugin installed.
- [`uv`](https://docs.astral.sh/uv/getting-started/installation/) on your `PATH`. The plugin's script runs through it.
- git. The brain must be a git repo (or a folder inside one).
- Optional: [Obsidian](https://obsidian.md). Open the brain folder as a vault to get a graph view, backlinks and click-through browsing. Without it the brain reads fine in any editor or on GitHub.
- Optional, for `/second-brain:brain-track` only: the `koda` CLI signed in to Jira (and Confluence, for designs).
- Optional, for `/second-brain:brain-asset` only: a local checkout of okf-bundles, where you generate the asset's bundle with the `okf-operations` plugin.

## Quick start

1. **Install the plugin** (once):

   ```text
   /plugin marketplace add gaspia/gaspia-marketplace-claude
   /plugin install second-brain@gaspia-marketplace
   ```

2. **Create the brain repo:**

   ```bash
   mkdir ~/brain && git init ~/brain
   ```

3. **Tell the plugin where it is.** Add this to `~/.claude/settings.json` (use the absolute path), then restart Claude Code:

   ```json
   { "env": { "SECOND_BRAIN": "/Users/you/brain" } }
   ```

4. **Set it up:** run `/second-brain:brain-init`. You should see the folders it created (`concepts`, `projects`, `people`, `sources`, `raw` and so on), `.okf/brain.yaml`, `CLAUDE.md`, and a validation result with `0 errors`. Then commit:

   ```bash
   git -C ~/brain add -A && git -C ~/brain commit -m "chore(brain): init"
   ```

5. **Ingest your first notes:** run `/second-brain:brain-ingest ~/notes/meetings` (a folder, a vault or one `.md` file). Claude shows a review for each batch of up to 10 notes; approve or correct it, and it writes the pages. Commit after each batch.

6. **See your follow-ups:** run `/second-brain:brain-today`.

That's it. From here on, the [typical week](#a-typical-week) is all you need.

## A typical week

- **After a meeting or a 1:1**, ingest the note: `/second-brain:brain-ingest <note or folder>`. Re-ingesting a folder only processes notes that are new or changed. Commit.
- **Each morning**, run `/second-brain:brain-today`: overdue, due today, waiting on others, stale and new tasks.
- **When you finish, postpone or hand off something**, close it with `/second-brain:brain-task` (`done`, `defer --until`, `delegate --to`, `drop`).
- **When a term keeps coming up**, run `/second-brain:new-concept <name>`. Claude gathers what the brain already knows, searches further only if needed, and links the concept from the pages that mention it.
- **If you follow Jira initiatives**, run `/second-brain:brain-track` now and then to refresh their pages and see what changed in their [designs](#tracking-designs).
- **If you work on services**, run `/second-brain:brain-asset` after regenerating their bundles to see what changed in the code (see [Importing assets](#importing-assets)).

## Commands

| Command | Use it when | Example |
| --- | --- | --- |
| `/second-brain:brain-help` | You're unsure what to do next, or something isn't working. Checks your setup and changes nothing. Also answers questions. | `/second-brain:brain-help how do I undo an ingest?` |
| `/second-brain:brain-init` | Setting up a new brain, or after updating the plugin (safe to re-run). | `/second-brain:brain-init` |
| `/second-brain:brain-ingest` | You have notes to add: a vault, a folder or one note. Also resumes an unfinished ingest. | `/second-brain:brain-ingest ~/notes/meetings` |
| `/second-brain:brain-today` | Starting your day: what's overdue, due, waiting, stale or new. | `/second-brain:brain-today` |
| `/second-brain:brain-task` | Closing, postponing, handing off or dropping one task. Takes the task id, or its text. | `/second-brain:brain-task defer 3f9a1c2e --until 2026-12-12` |
| `/second-brain:new-concept` | A term deserves its own page, or an existing concept needs more sources. | `/second-brain:new-concept Retry Budget` |
| `/second-brain:brain-track` | Following a Jira initiative or value milestone and its architecture designs. With no argument, refreshes everything tracked. | `/second-brain:brain-track ABC-1 --alias checkout` |
| `/second-brain:brain-asset` | Importing a service's OKF bundle (generated from its code) onto its asset page, creating the page if needed. With no argument, refreshes every linked asset. | `/second-brain:brain-asset example-service --bundle Example.Service` |
| *(no command)* `okf-migrate` | You have an existing Obsidian vault you want to use as a brain, or `validate` reports pages that aren't in the brain's format. Ask Claude: "migrate my vault to OKF". | "migrate ~/vault to OKF" |

## Tracking designs

A value milestone's cross-team "how" usually lives in an architecture design (AD), linked from the milestone's `HLD` Jira items. `/second-brain:brain-track` follows those designs along with the milestone, so you can see how a design changes without re-reading it.

- **What gets tracked.** For each open `HLD` child of a tracked milestone: the Confluence page in its "Link to deliverable" field, or else the Confluence pages its description links, or else the description itself. Each design gets one page in `designs/`, linked both ways with its milestones. A design on a Google Doc or another site is reported as `skipped:` and not fetched (not supported yet).
- **What a design page shows.** A cited `## Summary` of the current design (with its main architecture diagram), a `## Changes` log (newest first: date, versions, what changed in the design), the Confluence version and last-modified date, related designs, and the pages extracted from it. Every version is kept as an untouched copy under `raw/`, with its images, so you can open any version and its diagrams later.
- **Refreshing.** `/second-brain:brain-track` (everything) or `/second-brain:brain-track ABC-12` (one milestone and its designs) notices a changed design, keeps the new copy and has Claude write the change entry, for example:

  ```markdown
  - 2026-12-09, v14 → v17: switched from polling to events for dependency updates;
    added Asset Catalog (team Apollo) to impacted assets. [3]
  ```

Flags, with synthetic examples:

| Flag | What it does | Example |
| --- | --- | --- |
| `--design URL` | Attach a Confluence page that Jira does not link as a design of a milestone or an initiative. Remembered on later refreshes. | `/second-brain:brain-track ABC-12 --design https://example.atlassian.net/wiki/spaces/ARCH/pages/1000001` |
| `--no-design DESIGN` | Detach an attached design from that milestone or initiative (a design linked through an HLD is changed in Jira instead). The page stays. | `/second-brain:brain-track ABC-12 --no-design release-dashboard-ad` |
| `--part-of DESIGN` | This design details a part of a more general one. | `/second-brain:brain-track release-dashboard-ui-ad --part-of release-management-ad` |
| `--related DESIGN` | The two designs are related. | `/second-brain:brain-track release-dashboard-ad --related audit-log-ad` |
| `--unrelate DESIGN` | Remove a wrong relation, inferred or not. | `/second-brain:brain-track release-dashboard-ad --unrelate audit-log-ad` |
| `--extract` | Extract the design's decisions and concepts into `decisions/` and `concepts/` (see below). | `/second-brain:brain-track release-dashboard-ad --extract` |
| `--alias NAME` | Give the design a short name to refer to it by. | `/second-brain:brain-track 1000001 --alias dashboard-ad` |

A design can be referred to by its title, file name, alias, Confluence page id or URL, or its HLD key. Claude also links designs it finds related in their content (marked `(inferred)`); a relation you set or remove is never changed by Claude again.

**Images (one-time sign-in).** Diagrams are usually Confluence attachments. If the run reports `images missing: ... (missing Confluence attachment permission)`, run `koda tool atlassian auth login` once, then `/second-brain:brain-track` again: the next refresh downloads them (its change entry reads `images now available, no change to the design`).

**Extraction, only when you ask.** `/second-brain:brain-track <design> --extract` has Claude read the latest version, find the decisions the design states as made and the concepts it relies on, check them for duplicates and show you a review (per `review.mode`) before writing any page. Each page cites the design version and the design page lists it under `## Extracted`. Run it again after the design changes: Claude works from what changed, updates the pages and marks a reversed or dropped decision as superseded instead of deleting it. Extraction never creates tasks.

## Importing assets

An asset page (`assets/`) describes a long-lived resource such as a microservice: what it is for, who owns it, the projects and people around it. `/second-brain:brain-asset` adds how it works, from an OKF bundle that okf-bundles generates from the service's code.

- **What an asset page holds.** A short description, `## Purpose` and `## Owner` (from the repo's README and Backstage `catalog-info.yaml`), a cited `## How it works` (components and data flow, entry points, owned data, external dependencies, architecture rules, and links into the bundle), `## Dependencies` on other assets (mirrored as `## Used by` on theirs), a `## Changes` log (newest first: date, code commits, what changed in the asset), and a `## Bundle` block linking the imported bundle, its code commit and how many gaps and drift points it reports.
- **Generate the bundle first.** In your local okf-bundles checkout, add the service's repo and run `/okf-operations:bootstrap <repo>`. Then set `assets.okf_bundles` in `.okf/brain.yaml` to the checkout's path. A bundle whose last docs run did not succeed is not imported.
- **First import.** `/second-brain:brain-asset example-service --bundle Example.Service` links the page to the bundle `docs/bundles/Example.Service/` and imports it. If there is no page yet, it creates one from the repo's README and catalog file, asking you first when a similar asset page already exists (adopt it or create a new one). Claude then writes the catalog half, How it works and Dependencies, and shows you a review per `review.mode`.
- **Refreshing.** After regenerating a bundle, `/second-brain:brain-asset` (every linked asset) or `/second-brain:brain-asset example-service` (one) keeps a new copy when the bundle changed and has Claude write the change entry, for example:

  ```markdown
  - 2026-12-09, code 3f9a1c2 → 7b1d0e4: added the GET /widgets/{id}/history endpoint;
    now consumes Example Events for cache resets. [4]
  ```

  A run that only re-verified the bundle against a newer commit makes no new copy and no change entry.
- **The snapshot folder.** Each changed bundle is kept as an untouched full copy under `raw/okf-bundles/<bundle>/<YYYY-MM-DD>/` (a second one the same day gets `-2`), and a created page's README and catalog file under `raw/github/<owner>/<repo>/<YYYY-MM-DD>/`. Relative links inside a copy keep working, so you can open any version later. If the bundle pages crowd Obsidian's search and graph, add `raw/okf-bundles/` to Obsidian's Excluded files (Settings, Files and links).
- **Dependencies.** Claude records the dependencies the bundle shows (marked inferred). `/second-brain:brain-asset example-service --depends-on example-gateway` or `--undepend example-gateway` sets or removes one by hand; a pair you set or remove is never changed by Claude again.
- **Who reads what.** Coding agents working on the service read the bundle itself, in okf-bundles or the snapshot; the asset page is for you and links into it.

## Settings

Settings live in `<brain>/.okf/brain.yaml`, created by `/second-brain:brain-init`. Edit and commit them like any other file.

| Setting | Default | What it does |
| --- | --- | --- |
| `review.mode` | `batch` | When Claude shows you its review before writing: `source` (one per note), `batch` (one per batch) or `autonomous` (no review; duplicate questions are still asked). |
| `review.batch_size` | `10` | Notes per batch in `batch` mode. |
| `people.personal` | `true` | Allow a `## Personal` section on person pages (family, interests). |
| `people.performance` | `true` | Allow a `## Performance` section on person pages (feedback, growth areas). |
| `tasks.stale_days` | `14` | A task untouched this long shows as stale in `/second-brain:brain-today`. |
| `tasks.default_owner` | `me` | Owner of a commitment that names no one. |
| `tasks.max_age_days` | `30` | Notes older than this produce no tasks (only pages). |
| `tracking.teams` | `[]` | Your team names as they appear in Jira's Teams field. Used by `/second-brain:brain-track`. |
| `tracking.project_teams` | `{}` | `PROJECT_KEY: Team name`, when a Jira project's name is not the team's. |
| `tracking.closed_statuses` | `[Discarded, Cancelled, "Won't Do"]` | Jira statuses treated as closed. |
| `tracking.jira_base_url` | `""` | Your Jira site (`https://your-site.atlassian.net`), to turn Jira keys into links. |
| `assets.okf_bundles` | `""` | Path to a local okf-bundles checkout, used to import asset bundles. Used by `/second-brain:brain-asset`. |

The brain's `CLAUDE.md` holds the page rules Claude follows. You can add your own conventions above the generated section; for example, a `## Concept sources` section tells `/second-brain:new-concept` where to search.

## Safety

- Claude never commits and never runs git write commands. Every change shows up in `git status` for you to review.
- Your source notes are never edited. The brain keeps an untouched copy of each one under `raw/`, and nothing there is changed or deleted.
- Every claim cites a note. Anything Claude inferred rather than read is marked `(inferred)`.
- To undo an ingest before you commit it, see "Undo a batch" in [the ingest skill](skills/ingest/SKILL.md#undo-a-batch), or ask `/second-brain:brain-help how do I undo an ingest?`.

## Troubleshooting

**"SECOND_BRAIN is not set" / the command asks for the brain path.** Add the `env` entry from [Quick start](#quick-start) step 3 and restart Claude Code.

**`error: <path> is not inside a git repository`.** Run `git init <brain>`, or move the brain into a repo.

**`error: uncommitted changes in the brain (commit or stash them first)`.** An ingest needs a clean brain so you can review exactly what it changed. Commit (or stash) the files it lists, then run the ingest again.

**`pending batches exist`.** A previous ingest stopped before it finished. Run `/second-brain:brain-ingest` again: it finishes the pending batches first. Any new notes you gave it are not picked up in that run, so run it once more for them afterwards.

**`warning: this brain is inside the Obsidian vault ...`.** Your brain folder sits inside another Obsidian vault, so its notes would show up twice there. Add the printed `"<folder>/**"` glob to that vault's `.okf/types.yaml` under `exclude`, or move the brain out into its own folder.

**`validate` reports errors on notes you wrote before.** Those notes aren't in the brain's format yet. Ask Claude to "migrate my brain to OKF" (`okf-migrate`), commit, then ingest.

**`/second-brain:brain-track` fails with an authentication error.** Run `koda tool atlassian auth status` and sign in.

**`refused: assets.okf_bundles is not set` from `/second-brain:brain-asset`.** Set `assets.okf_bundles` in `<brain>/.okf/brain.yaml` to your okf-bundles checkout, and generate the bundle there with `/okf-operations:bootstrap <repo>` first.

**`images missing:` after `/second-brain:brain-track`.** The design's diagrams could not be downloaded, usually for lack of the Confluence attachment permission. Run `koda tool atlassian auth login` once and refresh again.

## For contributors

The commands are thin wrappers: each one runs `scripts/okf_brain.py` (or a skill) and shows its output. Tests: `cd plugins/second-brain && uv run pytest`. `tests/test_docs.py` fails when a command or a `brain.yaml` setting is missing from this README.

### okf-migrate

`okf-migrate` converts a vault (a clean git repo) into an OKF bundle and can be re-run as the vault grows: every note gets `type`, `title` and `timestamp` frontmatter (existing keys are kept as written), wikilinks and embeds become relative markdown links, every folder gets an `index.md`, and the root gets an `okf_version` index and a `log.md` entry. A bundled Python script (`uv run plugins/second-brain/scripts/okf_migrate.py scan|plan|apply|validate <vault>`) does the mechanical work, so it also runs without Claude. Type rules live in `<vault>/.okf/types.yaml`. Nothing is written before you review the plan, and the tool never commits and never deletes notes (a reserved-name rename moves a file).

### ingest

`ingest` distills notes from any Obsidian vault, folder or single note into a second brain in the style of Karpathy's LLM wiki. `uv run plugins/second-brain/scripts/okf_brain.py init|snapshot|next|similar|done|validate <brain>` does the bookkeeping: `snapshot` copies each source byte for byte into the brain's `raw/` folder (immutable, with its attachments), records hashes in a ledger so re-runs skip unchanged notes and process only what changed, and queues batches; `done` regenerates indexes and appends to `log.md`; `validate` checks OKF conformance, citations and snapshot integrity. Claude reads each batch, drafts a review (takeaways, pages to create or update, possible duplicates found with `similar`, inferred items) and then edits concept, project, area, person, decision and source summary pages, citing the raw snapshots. The brain must be in git; the skill never commits and never edits a source vault.

### concept

`concept` creates or enriches one concept page, also as the command `/second-brain:new-concept <name>`. It checks for duplicates with `similar`, gathers what the brain already has, and searches outside sources (those set in the brain's `CLAUDE.md` under `## Concept sources`, other connected sources, the web, or any the user names) only when the brain lacks a cited definition or enough facts. It recommends which sources to ingest or skip, shows one review draft per `review.mode`, ingests approved sources through the `ingest` workflow, writes the concept with citations, and links it from the concepts index, related concepts and the projects and areas that mention it.

### Tasks

`ingest` also extracts action items: commitments with a stated actor, from sources dated within `tasks.max_age_days`, limited to the user's own follow-ups (team backlog work stays in Jira). Each one cites a verbatim quote from its snapshot and lands in `<brain>/.okf/tasks.json`, a store only the script writes. `okf_brain.py today <brain>` lists overdue, due today, waiting on others, stale and new tasks; `task <brain> done|defer|delegate|drop <id>` changes one; `task-similar` finds likely duplicates; `validate` checks the store.

### Tracking

`track` adds Jira-tracked `initiative` and `milestone` pages (folders `initiatives/` and `milestones/`). `okf_brain.py track <brain> [<KEY | alias>] [--alias NAME] [--all-milestones]` reads Jira through `koda tool jira`, writes immutable snapshots under `raw/jira/<KEY>/`, and keeps managed blocks (status, value milestones, contributions, design work) between `okf-track` markers; with no reference it refreshes everything tracked. Milestone pages are created for value milestones where a team in `tracking.teams` has an open epic, or for all with `--all-milestones`. Set `tracking.jira_base_url` to link Jira keys and record `jira_url` on each page; while it is empty, keys are written as plain text. Existing `project` pages for the same initiative or milestone can be adopted instead of duplicated (`--adopt KEY=PAGE`, `--no-adopt KEY`). Claude writes the frame sections (North Star, Problem, Outcomes and so on) as a cited distillation of the Jira description, then `track-framed` records it. `/second-brain:brain-track [<ref>]` runs the whole flow.

Designs add `design` pages (folder `designs/`): `track` finds them through each milestone's `HLD` items (`--design URL` and `--no-design DESIGN` attach and detach one by hand), fetches Confluence pages with `koda tool confluence get` and their images, and writes immutable snapshots under `raw/confluence/<pageId>/` (images under `images/`, content-addressed). It prints `needs summary:` and `needs change entry:` for Claude, who writes the Summary and the change entry and runs `track-framed`; `track-relate <brain> <design> (--part-of D | --related D | --unrelate D) [--inferred]` records relations; `track <brain> <design> --extract` prints `extract:` for Claude, who writes the decision and concept pages and runs `track-extracted <brain> <design> <page>...`.

### Assets

`asset` pages (folder `assets/`) link to OKF bundles generated by okf-bundles in the checkout set by `assets.okf_bundles`. `bundle.py` reads and checks a bundle (`overview.md`, `index.md`, `.okf-docs/source.json`, a succeeded `status.json`), hashes it (leaving out what every docs run moves) and writes immutable snapshots under `raw/okf-bundles/<bundle>/<YYYY-MM-DD>[-N]/`, plus catalog snapshots of the repo's `README.md` and `catalog-info.yaml` from the okf-docs clone cache. `assetpage.py` resolves asset refs (title, stem, alias, `repo` URL) and renders the managed `## Used by` and `## Bundle` blocks and the script's change entries. `assettrack.py` runs the import: `okf_brain.py asset <brain> [<asset>] [--bundle NAME] [--adopt PAGE | --create]` links, creates, adopts or refreshes pages and prints `needs catalog:`, `needs summary:` and `needs change entry:` for Claude; `asset-framed <brain> <asset>` records How it works and the change log as written; `asset-relate <brain> <asset> (--depends-on A | --undepend A) [--inferred]` writes `depends_on` and re-renders `## Used by`. `/second-brain:brain-asset [<asset>]` runs the whole flow.
