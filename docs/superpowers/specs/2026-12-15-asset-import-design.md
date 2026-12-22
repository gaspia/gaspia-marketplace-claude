# Asset Import: Design

Status: draft for approval, 2026-12-15.
Builds on: `2026-12-09-design-tracking-design.md` (design tracking) and `2026-11-20-initiative-tracking-design.md`. Terms, conventions and exceptions defined there apply here unless restated.

## Intent

The user wants the brain to hold detailed information about **assets** (long-lived resources such as ODC services) for two readers:

- **People**, to understand how an asset is built, how it works and how it relates to other assets.
- **AI coding agents**, as context when they implement bug fixes or new features in the asset's code.

The brain already has asset pages, written by hand from a repo's README and Backstage `catalog-info` (`assets/example-service.md` and five others), under an `asset` type the user added to their own brain. They hold the catalog half: purpose, APIs, dependencies, owner, value stream. The "how it works" half is missing.

That half already exists elsewhere: **okf-bundles** generates one OKF v0.2 documentation bundle per repository from the code. A team of agents writes it, a verifier checks every claim against the cited code on `main`, and git history marks a concept stale when its code changes. The brain must not regenerate code-level docs: a second copy would go stale and compete with the code-checked one.

So the brain becomes the **hub** for each asset: catalog facts, a short cited "how it works" distilled from the bundle, links to other assets, and the bundle itself kept as an immutable snapshot under `raw/` for the detail. Coding agents use the bundle (the user's answer); the snapshot lets them, and people in Obsidian, read it without the VPN-only bundle server.

## Goals

- `asset` is a page type of the plugin (folder `assets/`), with the conventions the user's brain already uses, so `brain-init` sets it up and `similar` finds assets.
- An asset page can be linked to an OKF bundle. Importing it keeps an immutable, browsable copy of the whole bundle under `raw/okf-bundles/`.
- Every refresh notices when the bundle changed, keeps a copy of the new version, and records on the asset page what changed in the asset, in a few readable lines.
- The asset page carries a short, cited `## How it works` distilled from the current bundle, with links into the snapshot for the detail.
- Asset pages record which other assets they depend on, and each asset shows which assets use it.

## Non-goals

- Generating or updating bundles. That is okf-bundles' job (`/okf-operations:bootstrap` and `update`, run by a person in an okf-bundles checkout).
- Reading bundles from GitHub or the bundle server (later, once bundles live in the shared repo).
- Converting bundle concepts into brain pages (concepts, decisions). The bundle stays whole under `raw/`.
- Linking assets to design pages automatically.
- Tasks from bundles.

## Anti-goals (failure even if it "works")

- Bundle concepts showing up as brain wiki pages, mixing the bundle's code-verified claims with the brain's note-distilled ones.
- An edited snapshot: the copy under `raw/` must be byte-for-byte what okf-bundles produced.
- A change log that is noise: entries for re-verifications that changed nothing about the asset, or entries that paraphrase the whole bundle.
- A `## How it works` that repeats the bundle at length. It is a map, not a copy.
- Real company content in this public repository (tests, examples, fixtures, commit messages).

## Constraints

- Same stack and rules as tracking: Python via `uv`, the `okfmig` package, atomic writes per page, the script never commits.
- A bundle is a folder `docs/bundles/<name>/` in an okf-bundles checkout: `overview.md` (type `Overview`), `index.md` (root holds `okf_version`), `log.md`, sub-folders of concepts (each with `index.md`), and `.okf-docs/`. In `.okf-docs/`: `source.json` (code repo `url`, `code`/`tests`/`docs` paths, `applied`), `status.json` (last run: `mode`, `outcome` `succeeded` or `failed`, counts, `head` code commit, start, end), `gaps.json`, `drift.json` (`findings` list), `folders.json`, and `state/` (run scratch and records, partly git-ignored).
- Bundle concepts link each other with relative links (`./x.md`, `../sub/index.md`) and cite code as `https://github.com/<owner>/<repo>/blob/main/<path>`. Diagrams are Mermaid blocks inside the `.md`; there are no image files.
- A bundle is 150 to 220 files for a typical service.
- A single okf-operations command does not commit, so a freshly bootstrapped bundle may be uncommitted in the checkout. The import cannot rely on the okf-bundles commit.
- The brain's `types.yaml` excludes `raw/**`, and `validate` only accepts citations and `sources` under `raw/`.

## Approaches considered

1. **A script-backed command, `/second-brain:brain-asset` (chosen).** An `asset` subcommand of `okf_brain.py` copies the bundle into `raw/okf-bundles/`, detects changes by content, and prints `needs summary:` and `needs change entry:` for Claude, the same way designs work. Copying and change detection are exact, tested and repeatable.
2. **A skill only.** Claude copies the files and compares versions by following instructions. Quick to build, but copying about 200 files and judging what changed by hand is error-prone and untestable, against the plugin's pattern.
3. **A flag on `brain-track`.** Same as 1, but one refresh for everything. `brain-track` is Jira-centred and already has 8 flags.

The user picked 1, and asked to make `asset` a plugin type first.

## Decisions made with the user

- Asset information comes from both catalog sources (README, Backstage) and the code, through okf-bundles (option 3 of the first discussion).
- Coding agents use the bundle; the brain links into it.
- Bundles are imported as OKF Markdown files, kept as snapshots in their own folder under `raw/`, not as wiki pages.
- `asset` becomes a plugin type.
- Approach 1: a new command, `/second-brain:brain-asset`.
- Pilot: Example Service. Its bundle does not exist yet; the user generates it in a local okf-bundles checkout first (see Pilot).
- `brain-asset` creates a missing asset page, from the repo's README and Backstage `catalog-info.yaml` (the catalog half, cited) plus the bundle (the "how it works" half), so one command takes an asset from nothing to complete. It never creates a duplicate of an existing page.

## Design

### The `asset` page type

New entry in `WIKI_FOLDERS`, the schema template, `page-types.md` and the default type rules written by `init`:

| Type | Folder | Use for |
| --- | --- | --- |
| `asset` | `assets/` | A long-lived resource that typically outlives projects and teams, such as an ODC service. |

This codifies the conventions in the user's brain `CLAUDE.md` today:

- Frontmatter adds `subtype` (required; the only value for now is `odc-service`: a microservice with a GitHub repo, a Backstage entry and an owner team), a tag matching the subtype, and optional `repo` (GitHub URL) and `backstage` (catalog entry URL), filled only from a source or the user.
- Sections, in order: a short description (no heading), `## Purpose`, `## How it works`, `## Dependencies`, `## Owner`, `## Projects`, `## People`, `## Decisions`, `## Changes`, managed `## Used by`, managed `## Bundle`, then `# Citations`. Omit empty ones. `## How it works`, `## Dependencies`, `## Changes`, `## Used by` and `## Bundle` are new.
- `## Owner` links one owner team in `areas/`, never a value stream; required for `odc-service` (a `validate` warning when missing).
- Ownership is recorded both ways: the owner team's area page lists its assets under `## Assets`. `page-types.md` adds `## Assets` to the `area` sections, with the rule that whoever writes an asset's `## Owner` (ingest or Claude) keeps the area's `## Assets` in sync. It is a page rule, not a script-managed block: there is no machine-readable owner field, and `brain-asset` never touches `## Owner`. (Claude's call, after the builder check.)
- The user's six existing asset pages already pass these rules (checked 2026-12-15: `type: asset`, `subtype`, every `sources` entry and citation resolves under `raw/`, sections `## Purpose`, `## Owner`, `## Projects`), so no migration step is needed. Their top-level `resource:` key (the repo URL) is kept as written.
- Ingest may create and edit asset pages as it does other pages, except the sections `brain-asset` owns: `## How it works` and `## Changes` (Claude, from the bundle) and the managed blocks.

Moving `assets/` into `WIKI_FOLDERS` makes `similar` scan assets, so the brain `CLAUDE.md` note "`similar` does not scan `assets/` yet" goes away. `brain-init` on the user's brain finds the `assets/**` rule already present and adds nothing. Their own `## Brain conventions` asset bullets above the generated section then repeat the schema; the plugin command tells them once that they may delete them (it never edits text outside the generated section).

### Where a bundle comes from

New setting `assets.okf_bundles` in `.okf/brain.yaml`: the path to a local okf-bundles checkout (default `""`). A bundle is named as in okf-bundles, the folder under `docs/bundles/` (for example `Example.Service`). The asset page records only the name (`okf_bundle`), so the brain stays portable across machines; the checkout path lives in the setting. (Claude's call.)

Before reading a bundle the script checks, and refuses that asset (`failed: <asset>: <reason>`, page unchanged) when any fails:

- `assets.okf_bundles` is set and `<checkout>/docs/bundles/<name>/` exists;
- it has `overview.md`, `index.md` and `.okf-docs/source.json`;
- `.okf-docs/status.json` exists with `outcome: succeeded` (a failed or unfinished docs run is not imported).

When `source.json`'s `url` differs from the asset page's `repo`, the run prints `warning: <asset>: bundle documents <url>, page repo is <repo>` and imports anyway.

### Snapshots

- Layout: `raw/okf-bundles/<bundle>/<YYYY-MM-DD>/` holds a full copy of the bundle folder, keeping its internal paths, so its relative links work in Obsidian and for agents. A second import on the same day that finds changes adds a suffix (`<YYYY-MM-DD>-2/`), as in tracking. This replaces the `<date>-<okf-bundles commit>` name floated in discussion, because a bundle can be uncommitted; the code commit is recorded in frontmatter instead (Claude's call).
- Copied: every file of the bundle folder except `.okf-docs/state/`. Kept from `.okf-docs/`: `source.json`, `status.json`, `gaps.json`, `drift.json`, `folders.json`.
- `content_sha256` hashes, over the copied files sorted by relative path, each path and its content, leaving out what every docs run moves without changing the documentation: `.okf-docs/status.json`, the root `log.md`, and the `generated` and `verified` frontmatter keys of each concept. A new snapshot is written only when the hash differs from the latest one. Otherwise nothing is copied, and only `bundle_synced`, `code_commit` and `bundle_verified` advance (the bundle still holds at the newer commit), so a run that only re-verified concepts makes no snapshot and no change entry. (Claude's call, after the builder check.)
- Git stores identical file contents once, so repeated full copies cost little in repository size, only in file count.
- Snapshots are never edited or deleted, are not ingest ledger entries, and are not validated as brain pages (`raw/**` is excluded). `validate` checks only that the paths the asset page names exist.
- Obsidian: if bundle pages crowd search and the graph, the user can add `raw/okf-bundles/` to Obsidian's Excluded files. The README says so.

### Frontmatter

Common fields and the asset fields above, plus, once a bundle is linked (all script-owned except where noted):

```yaml
okf_bundle: Example.Service          # bundle name under docs/bundles/
bundle_snapshot: ../raw/okf-bundles/Example.Service/2026-12-15/overview.md
code_url: https://github.com/example-org/Example.Service   # from source.json
code_commit: 3f9a1c2e4b5d...                     # status.json head of the latest import
bundle_verified: 2026-12-14T17:32:44Z            # status.json end of the latest import
bundle_synced: 2026-12-15
content_sha256: 9f2c...
summary_sha256: 9f2c...                          # set by asset-framed
changes_sha256: 9f2c...                          # set by asset-framed
changes_snapshot: ../raw/okf-bundles/Example.Service/2026-12-01/   # set by asset-framed: snapshot the last change entry was written up to
changes_commit: 0a1b2c3d...                      # set by asset-framed: code commit of that snapshot
depends_on: [../assets/llm-gateway.md]           # Claude, through asset-relate
```

The bundle snapshot is added to `sources` (`{resource: <bundle_snapshot>, title: "<bundle> OKF bundle <date>"}`) on each new snapshot; existing entries are never dropped.

### Page body additions

1. **`## How it works`** (Claude): a map of the asset for a reader about to work on it, distilled from the latest snapshot. A short paragraph on how the asset is built (its main components and data flow), then bullets: the main entry points (APIs, message contracts, jobs), the data it owns, the external dependencies, the architecture rules the code follows (the bundle's tenets), and "where to look" links to the snapshot's area `index.md` files (for example `[Catalog sync](../raw/okf-bundles/<b>/<date>/catalog-sync/index.md)`). Every claim cited to the snapshot file it comes from (`overview.md` or a concept). It may embed nothing; Mermaid diagrams stay in the bundle. Rewritten whenever the content changed. Rules in `tracking.md` (new "Assets" section), with the same "distill, do not improve".
2. **`## Dependencies`** (Claude): the other assets this one calls or consumes, one line each with what for, cited; a link when the brain has the asset page, plain text otherwise. The linked ones are mirrored in `depends_on`.
3. **`## Changes`** (Claude, append-only, newest first), as for designs. The first import gets `- <date>: first imported, code <commit7>.` written by the script, which also sets `changes_sha256`, `changes_snapshot` and `changes_commit` to that import, so no change entry is asked for. Later entries always diff from `changes_snapshot` (the last snapshot with an entry), not from the previous snapshot, so refreshes Claude did not process are covered by one entry. (Claude's call, after the builder check.)
4. **`## Used by`** (managed, between `<!-- okf-track:used-by -->` markers): the asset pages whose `depends_on` lists this one, as links. Present when non-empty. Re-rendered on every page involved when `depends_on` changes.
5. **`## Bundle`** (managed, `<!-- okf-track:bundle -->`): `[OKF bundle](../raw/okf-bundles/<b>/<date>/index.md) of [<repo>](<code_url>), code at <commit7>, verified <bundle_verified date> (imported <bundle_synced>). Start at the [overview](.../overview.md). Gaps: <N>. Drift: <N> places where the repo's own docs disagree with its code.` Gaps and drift counts come from `gaps.json` and `drift.json`, and are left out when 0.

### Creating a missing asset page

When `asset <brain> <ref> --bundle <name>` finds no asset page for `<ref>`:

1. **Duplicate check.** The script looks for an existing page: `similar` on `<ref>` and on the bundle name, plus any asset page whose `repo` equals the bundle's `source.json` `url`. With any hit it writes nothing and prints `adopt? <ref>` followed by `  <score>  <path>  <title>` lines, as `track` does. The plugin command asks the user with one option per hit plus "Create a new page", then re-runs with `--adopt PAGE` (link the bundle to that page) or `--create`.
2. **Catalog snapshots.** okf-bundles keeps a clone of the code repository at `~/.cache/okf-docs/repos/<owner>/<repo>/` (from `source.json` `url`), at `origin/main`. The script copies its root `README.md` and `catalog-info.yaml`, byte for byte, to `raw/github/<owner>/<repo>/<YYYY-MM-DD>/` (same-day suffix rules). A missing clone or file is reported (`warning: <asset>: no <file> in <clone>`) and skipped; the page is still created.
3. **Skeleton page.** The script writes `assets/<kebab-case of ref>.md` with `type: asset`, `title` (the ref), `repo` (the `source.json` `url`), `sources` (the catalog snapshots), then imports the bundle as for an existing page (first-imported entry, Bundle block). It prints `needs catalog: <path> <readme-snapshot|none> <catalog-snapshot|none>` before the `needs summary` line.
4. **Catalog half (Claude).** For `needs catalog`, Claude reads the two snapshots and writes, cited: `description`, `aliases` (the Backstage name and the repo name), `subtype` and its tag (from the known subtypes; when none fits, it asks the user), `backstage` (the catalog entry URL, when the Backstage site is known from the catalog file or an existing asset page; otherwise left out), and `## Purpose` (what the asset does, the APIs it provides and consumes, its data stores, its system and value stream, as the existing asset pages do). For `## Owner`, it takes the catalog's `spec.owner` and runs `similar` over `areas/`: one clear hit is linked, and the area's `## Assets` gets the asset; several hits or none, it asks the user (an area page is created only with their yes, per the page rules). This step follows `review.mode`: in `source` and `batch` mode the draft page is shown for approval before `validate`; in `autonomous` mode only the questions are asked.
5. Then `needs summary` and `asset-framed` as for any asset. A refresh never re-reads the catalog files: catalog facts change through ingest or by hand, as today.

### Relations between assets

`depends_on` is written only through `asset-relate`, so `## Used by` always matches. Claude records a dependency when it writes `## Dependencies` from the bundle (and may from `## Purpose`, which already lists consumed APIs from Backstage). The user can set or remove one by hand with the same command; as with designs, a pair the user set or removed is pinned and inference leaves it alone (`depends_on_inferred`, `relations_pinned`, mirroring the design fields). A dependency on an asset with no page stays as plain text in `## Dependencies` and is not in `depends_on`.

### Commands

Script (`okf_brain.py`):

- `asset <brain> <asset-ref> --bundle <name> [--adopt PAGE | --create]`: link the asset page to a bundle and import it, creating the page when none exists (see Creating a missing asset page). Refused (exit 1) when the bundle fails the checks above, or when `--adopt` names a page that is not an asset. `--bundle` on an asset already linked to another bundle replaces the link and counts as a first import of the new bundle: the script writes `- <date>: now imported from bundle <name>, code <commit7>.`, resets the change baseline to it (no diff across bundles), and prints `needs summary`; Claude then re-checks every inferred dependency against the new bundle. The old snapshots stay. (Claude's call, after the builder check.)
- `asset <brain> [<asset-ref>]`: refresh one linked asset, or with no ref every asset page with `okf_bundle`. An asset ref is the page's title, stem, alias, or `repo` URL.
- After a run, per asset page: `needs summary: <path>` when `summary_sha256` differs from `content_sha256`; `needs change entry: <path> <changes_snapshot> <latest-snapshot-dir> <changes_commit7> -> <code_commit7>` when `changes_sha256` differs. Plus `unchanged: <path>` and `failed: <asset>: <reason>` lines.
- `asset-framed <brain> <asset-ref>`: sets `summary_sha256` and `changes_sha256` to `content_sha256`, and `changes_snapshot` and `changes_commit` to the latest snapshot.
- `asset-relate <brain> <asset-ref> (--depends-on <asset-ref> | --undepend <asset-ref>) [--inferred]`: writes `depends_on` and re-renders `## Used by` on every page involved. With `--inferred`, refused for a pinned pair; without it, pins the pair.
- Log: one `* **Asset**` line per run (`1 asset changed, 1 unchanged`), with a sub-bullet per changed asset (`  * example-service: code 3f9a1c2 -> 7b1d0e4`).
- Failures: an asset whose import fails is reported and left unchanged; the others continue; the run exits 1 when any failed.

### The plugin command

`/second-brain:brain-asset [<asset-ref>] [--bundle NAME] [--depends-on ASSET | --undepend ASSET]`, a thin wrapper like `brain-track`:

- With `--depends-on` or `--undepend`, run `asset-relate` without `--inferred`, report, stop.
- When `assets.okf_bundles` is empty, say how to set it and stop.
- Otherwise run `asset`, show `warning:` and `failed:` lines. On `adopt?` lines, ask the user with `AskUserQuestion` and re-run with `--adopt` or `--create`. Then for each asset:
  - `needs catalog`: write the catalog half as in Creating a missing asset page.
  - `needs change entry`: run `diff -ru` between the two snapshot folders (skipping `.okf-docs/status.json` and `log.md`) and write one entry at the top of `## Changes`: `- <today>, code <old7> → <new7>: <what changed in the asset>. [n]`, citing the new snapshot's `overview.md`. Say what changed in the asset: endpoints or message contracts added or removed, new dependencies, configuration, architecture rules, behaviour. When only wording changed, the entry text is exactly `wording only, no change to the asset`. Never edit earlier entries.
  - `needs summary`: read the snapshot's `overview.md`, its root and area `index.md` files and the concepts they point to as needed (not all ~200), and the existing asset pages. Rewrite `## How it works` and `## Dependencies`; record each dependency on an existing asset page with `asset-relate --inferred` (skip pinned pairs, and remove with `--undepend --inferred` an inferred one the bundle no longer supports).
  - Then `asset-framed`, then `validate`, fixing every error.
- Report per asset: imported, changed (with the change entry text), unchanged, failed.

### Validation

`validate` adds, for `asset` pages: `subtype` present; `## Owner` missing on an `odc-service` is a warning; `bundle_snapshot` resolves under `raw/`; every `depends_on` entry resolves to an asset page; one bundle linked from two asset pages is an error; managed markers are paired.

### Settings

| Setting | Default | What it does |
| --- | --- | --- |
| `assets.okf_bundles` | `""` | Path to a local okf-bundles checkout. Used by `/second-brain:brain-asset`. |

`brain-init` writes it commented in `brain.yaml`; the README settings table and command table gain it and `brain-asset` (`test_docs.py` enforces both).

### Pilot

Not plugin work, but the reason for it. The user:

1. Clones okf-bundles, adds `https://github.com/example-org/Example.Service` to `config/repositories.yaml` (`ignore: []`, `template: none`), and runs `/okf-operations:bootstrap` at its root.
2. Sets `assets.okf_bundles` and runs `/second-brain:brain-asset example-service --bundle Example.Service`.
3. Tries a few real Example Service bugs with a coding agent, with and without the bundle (and the asset page), and compares success and cost. The evidence that repo context helps agents is mixed (Gloaguen et al., 2026), so this decides whether to roll out to the other assets and to propose adding them to the shared okf-bundles repo.

### Testing

`pytest` with synthetic fixtures only: a small fake bundle under `tests/fixtures/okf-bundle/` (invented service, `example` names, a handful of concepts in two areas, `.okf-docs/` files including `state/`). The fixture also includes a fake repository clone (README and `catalog-info.yaml`) placed where the okf-bundles cache would be, via an injectable cache root. Cover: `asset` type in `init` rules, schema and `similar`; creating a missing page (catalog snapshots copied, skeleton written, `needs catalog` printed); `adopt?` on a `similar` hit and on a matching `repo`, then `--adopt` and `--create`; missing clone or file warns and still creates; refusal for an unset setting, a missing bundle, a failed `status.json`, a non-asset ref; first import copies everything but `state/`, keeps relative links resolvable, writes the first-imported entry and the Bundle block; repo mismatch warning; first import asks for no change entry; unchanged bundle writes nothing new; changed concept gives a new snapshot and the right `needs change entry` pair and commits; two unprocessed refreshes give one entry diffed from `changes_snapshot`; same-day suffix; a change only to `status.json`, `log.md` or concept `verified`/`generated` is no change but advances `code_commit`; `--bundle` to a different bundle resets the baseline; `asset-framed`; `asset-relate` both sides, pinned pairs refused with `--inferred`, `--undepend`; `Used by` rendering; refresh of all linked assets; validate rules; log line.

## Left to the builder

- Module layout (for example `assettrack.py`), and how much of `designtrack.py`'s snapshot and framing code to share.
- Exact wording of output lines and the Bundle block, within the content listed.
- How refs resolve when several pages match (follow tracking's ref resolution).
- Whether `asset-relate` reuses `track-relate`'s code paths.
