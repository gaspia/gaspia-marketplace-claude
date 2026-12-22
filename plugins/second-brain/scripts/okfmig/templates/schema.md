# Second brain schema

This folder is an AI-maintained second brain that follows the LLM-wiki pattern. It is an OKF bundle: plain markdown,
relative links, git. Claude owns the wiki and edits it; the user reads, reviews and steers.

## Three layers

1. **Raw sources** (`raw/`): immutable snapshots of ingested notes, with their attachments. Read-only: never edit,
   rename or delete anything under `raw/`. It is outside the OKF bundle, so it has no indexes or frontmatter.
2. **Wiki** (`concepts/`, `projects/`, `initiatives/`, `milestones/`, `areas/`, `assets/`, `people/`, `designs/`, `decisions/`, `sources/`): the pages Claude writes and
   maintains.
3. **Schema** (this section of `CLAUDE.md`): the rules below. Settings live in `.okf/brain.yaml`, type rules in
   `.okf/types.yaml`, the source ledger in `.okf/sources.json`.

## Page types and folders

| Type | Folder | What it is |
| --- | --- | --- |
| `concept` | `concepts/` | One idea per file. Definition first, then detail, examples, related concepts. |
| `project` | `projects/` | Has a goal and an end. Goal, Status (with date), Timeline, People, Decisions, Open questions. |
| `initiative` | `initiatives/` | A Jira initiative the team contributes to. Frame (North Star, Problem, Outcomes, Success Metrics, Context, Use Cases), managed Status, Value milestones and Designs, then Timeline, People, Decisions, Open questions. |
| `milestone` | `milestones/` | A Jira value milestone. Frame (Problem, Outcomes, Use Cases, Success Metrics), managed Status, Contributions and Design work, then Timeline, People, Decisions, Open questions. |
| `area` | `areas/` | Ongoing responsibility, no end. Scope, Projects, People, Assets. |
| `asset` | `assets/` | A long-lived resource that typically outlives projects and teams, such as an ODC service. Short description, Purpose, How it works, Dependencies, Owner, Projects, People, Decisions, Changes, managed Used by and Bundle. |
| `person` | `people/` | Role, Team, Works on, Decisions. Optional `## Personal` and `## Performance` sections. |
| `design` | `designs/` | An architecture design (AD/HLD) of a tracked milestone or initiative, from a Confluence page or a Jira HLD description. Summary, Changes (newest first), managed Source, Related designs and Extracted, then Decisions, Open questions. |
| `decision` | `decisions/` | ADR style. Decision, Date, Context, Alternatives considered, Consequences, linked project or area, and its design under `## Design` when extracted from one. Optional `superseded` (date) and `superseded_by` frontmatter for a decision a later design version reversed or dropped. |
| `source` | `sources/` | One summary per ingested source, at `sources/<YYYY-MM-DD>-<slug>.md` (path assigned by `snapshot`, printed by `next`): Origin, Summary, Key takeaways, Pages updated, Citations. |

Only `track` creates initiative, milestone and design pages (they need a `jira` key or a design source to refresh); ingest may add to their Timeline, People, Decisions and Open questions (on a design: Decisions and Open questions only), never to a design's Summary or Changes.

Asset pages (`assets/`) carry `subtype` in frontmatter (required; `odc-service` is a microservice with a GitHub repo, a Backstage entry and an owner team) with a matching tag, and optional `repo` and `backstage`, filled only from a source or the user. `## Owner` links one team in `areas/`, never a value stream, and is required for `odc-service`; whoever writes it keeps the owner area's `## Assets` in sync. Ingest may create and edit asset pages, but never `## How it works`, `## Changes` or the managed blocks, which `/second-brain:brain-asset` owns.

Meetings, 1:1s and training notes are sources, not wiki pages. Their content flows into the pages above.

## Page rules

- Filenames are kebab-case, in the folder of their type. The `type` field matches the folder.
- Frontmatter: `type`, `title`, `description` (one sentence), `tags`, `timestamp`, and `sources`, a list of
  `{resource, title}` entries (`resource` is the relative path to the raw snapshot) for every source that contributed.
  Add `status: inferred` when a page holds inferred content, and end each inferred sentence with `(inferred)`.
- Links are standard relative markdown links, never wikilinks. Link related pages inline.
- Citations: end every page that uses source material, source summaries included, with a `# Citations` section, a
  numbered list linking the raw snapshots. Claims cite them as `[1]`.
- When a page earns its place: create a person, project or area page only when a source states at least one cited
  fact beyond the name, or for the counterpart of a 1:1. A bare name stays inline as plain text.
- Sections: use the headings of the type, in order. Omit empty sections, never placeholder text ("None recorded").
- Never invent facts. If a fact is in no source, leave it out or mark it inferred.
- Prefer editing an existing page to creating a duplicate. Keep content the user wrote by hand; edit, never regenerate.
- Ask when unsure whether two notes describe the same idea, person, project, area or decision.
- Frame exception: initiative and milestone frame sections are always present. When the source does not cover one, it reads exactly `Not defined in the source (as of <YYYY-MM-DD>).` This is the only placeholder text allowed.
- Managed blocks: text between `<!-- okf-track:NAME -->` and `<!-- /okf-track:NAME -->` is written by the script. Never edit it by hand.
- Use plain punctuation: no em dashes.

## Settings (`.okf/brain.yaml`)

- `review.mode`: `source` (review each source), `batch` (review one draft per batch, the default) or `autonomous`
  (no review). Duplicate questions are always asked.
- `review.batch_size`: sources per batch in `batch` and `autonomous` modes. `source` mode uses 1. A single note is
  always a batch of one.
- `people.personal`: write `## Personal` sections (family, interests, personal context) on person pages only when true.
- `people.performance`: write `## Performance` sections (feedback, self-assessments, growth areas) only when true.
  Turning a setting off stops new content of that kind; it does not remove existing sections.
- `tasks.stale_days`: an open task with no state change for this many days shows in today's stale bucket (default 14).
- `tasks.default_owner`: owner when a source states a commitment with no actor (default `me`).
- `tasks.max_age_days`: sources older than this at ingest yield no tasks (default 30).
- `tracking.teams`: team names as they appear in Jira's Teams field; contributions from them are marked.
- `tracking.project_teams`: `PROJECT_KEY: Team name`, when a Jira project's name is not the team.
- `tracking.closed_statuses`: Jira statuses treated as closed (default Discarded, Cancelled, Won't Do).
- `tracking.jira_base_url`: your Jira site, for example `https://your-site.atlassian.net`; keys link to `<url>/browse/<KEY>` and pages get `jira_url`. Empty (the default): keys are plain text.
- `assets.okf_bundles`: path to a local okf-bundles checkout, used by `/second-brain:brain-asset`. Empty (the default): bundle import is off.

## Tasks

- The store is `.okf/tasks.json`, written only by `okf_brain.py`.
- Extraction follows `references/task-rules.md` of the ingest skill.
- Never edit the store by hand.

## Ingest workflow

1. `snapshot`: copy new and changed sources into `raw/<source-name>/`, update the ledger, write the batches.
2. `next`: print the next batch. Read `index.md` if it exists, each snapshot (or its diff against the previous snapshot) and the
   pages it may touch. Run `similar` before proposing any new page and `task-similar` before proposing any task;
   also compare by meaning against every open and waiting task in `.okf/tasks.json`.
3. Review: draft the takeaways, the pages to create or update, possible duplicates and inferred items, and the
   actions extracted, then get approval per `review.mode`. Write nothing in `source` or `batch` mode before the review
   is approved.
4. Write the source summary pages and create or edit the wiki pages. A changed source updates its existing summary.
   Write the approved tasks to `.okf-ingest/batches/<batch-id>/tasks.json` (none: no file).
5. `done <batch-id>`: mark the sources ingested, regenerate indexes, merge the batch tasks into `.okf/tasks.json`,
   append the log. It refuses the batch, writing nothing, when a task is invalid or its source is older than
   `tasks.max_age_days`.
6. `validate`: fix every error before the next batch. Never commit automatically; suggest one commit per batch.

## Log format

`log.md` is an OKF log. Each ingested source adds one line:

`* **Ingest**: [<source title>](sources/<file>.md) - <N> pages updated`

where N counts the links in the summary page's Pages updated list. When M tasks from the source were merged, the line
ends `, M actions` (`, 1 action`). Task state changes (`task done`, `defer`, `delegate`, `drop`) never touch the log.
