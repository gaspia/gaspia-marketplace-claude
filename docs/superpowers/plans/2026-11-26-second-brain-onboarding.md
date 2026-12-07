# Second Brain Onboarding Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give developers who have never heard of a second brain a user-facing README, a read-only `/second-brain:brain-help` command and next-step hints, so they can set up and use the plugin without help.

**Architecture:** `plugins/second-brain/README.md` is the single source of user instructions. `/brain-help` reads that README at run time and checks the user's setup, so the README and the command can't drift apart. A small pytest module keeps the README in sync with `commands/*.md` and the settings in `brain.py`.

**Tech Stack:** Markdown (Claude Code plugin commands with YAML frontmatter), Python 3 + pytest via `uv run pytest`.

**Spec:** `docs/superpowers/specs/2026-11-26-second-brain-onboarding-design.md`

## Global Constraints

- User docs never mention script internals (`snapshot`, `next`, `done`, ledger, batch ids) outside the "For contributors" section.
- `/brain-help` never changes anything: no `init`, no writes, no commits.
- Example content is fictional: no real people, customers or projects.
- Commands are written as `/second-brain:<name>` in user-facing text.
- Plugin description: "Turn your notes into a linked, cited wiki and a follow-up list, kept as Markdown in git (Obsidian optional)". Version `0.5.0` in both `plugin.json` and `marketplace.json`.
- Setting defaults quoted in the README must match `DEFAULT_BRAIN_YAML` in `scripts/okfmig/brain.py`: `review.mode` batch, `review.batch_size` 10, `people.personal` true, `people.performance` true, `tasks.stale_days` 14, `tasks.default_owner` me, `tasks.max_age_days` 30.

## Review Focus

- A command added later but missing from the README: `test_readme_lists_every_command` catches it (Task 1).
- A setting added to `DEFAULT_BRAIN_YAML` but missing from the README: `test_readme_lists_every_setting` catches it (Task 1).
- `plugin.json` and `marketplace.json` versions drift apart: `test_plugin_versions_match` (Task 3).
- `/brain-help` run with `SECOND_BRAIN` unset, or pointing at a folder that doesn't exist: it must open with the concept paragraph and give one next step, not error out (Task 2, manual check in Task 4).
- `/brain-help` run on a brain with pending batches: it must point to `/second-brain:brain-ingest` to resume, not to `init` (Task 2, manual check in Task 4).

---

### Task 1: User README and docs consistency tests

**Files:**
- Create: `plugins/second-brain/README.md`
- Create: `plugins/second-brain/tests/test_docs.py`

**Interfaces:**
- Produces: the README headings `## What is a second brain?`, `## Quick start`, `## Commands`, `## Settings`, `## Troubleshooting` and `## For contributors`. `/brain-help` (Task 2) refers to them by name.

- [ ] **Step 1: Write the failing tests** in `tests/test_docs.py`. Paths are resolved from `Path(__file__).parents[1]` (the plugin root).

```python
def test_readme_lists_every_command():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for cmd in sorted((ROOT / "commands").glob("*.md")):
        assert f"/second-brain:{cmd.stem}" in readme, cmd.stem

def test_readme_lists_every_setting():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for key in _setting_keys(DEFAULT_BRAIN_YAML):  # dotted keys, e.g. "review.mode", "tasks.max_age_days"
        assert f"`{key}`" in readme, key

def test_every_command_has_description():
    for cmd in (ROOT / "commands").glob("*.md"):
        assert re.search(r"^description: .+$", cmd.read_text(encoding="utf-8"), re.M), cmd.name
```

`_setting_keys` parses the YAML with `yaml.safe_load` (already a dependency; check `pyproject.toml`, and if it isn't, walk two levels of indentation with a regex) and returns `section.key` strings. Import `DEFAULT_BRAIN_YAML` from `okfmig.brain` the same way the existing tests import it (see `tests/conftest.py`).

- [ ] **Step 2: Run them to verify they fail**

Run: `cd plugins/second-brain && uv run pytest tests/test_docs.py -v`
Expected: FAIL, because `README.md` doesn't exist.

- [ ] **Step 3: Write `README.md`** with the ten sections from the spec, in this order:
  1. `## What is a second brain?`
  2. `## An example`
  3. `## What you need`
  4. `## Quick start`
  5. `## A typical week`
  6. `## Commands`
  7. `## Settings`
  8. `## Safety`
  9. `## Troubleshooting`
  10. `## For contributors`

  Section details:
  - **The example:** one fictional meeting note of about 8 lines, followed by excerpts of the summary page, one concept page, one person page and one `/brain-today` task line. Before writing them, check the page shapes against `skills/ingest/references/page-types.md` and the task line against the output of `okf_brain.py today`.
  - **The Commands table:** rows for `brain-help`, `brain-init`, `brain-ingest`, `brain-today`, `brain-task`, `new-concept`, plus a row for `okf-migrate` that says "no command: ask Claude to migrate your vault to OKF".
  - **The Settings table:** every key in `DEFAULT_BRAIN_YAML`, with the defaults from Global Constraints.
  - **Troubleshooting:** one entry each for:
    - `SECOND_BRAIN` not set
    - the brain isn't a git repo
    - uncommitted changes block an ingest
    - batches still pending
    - the outer-Obsidian-vault warning from `init`
  - **For contributors:** move the internals paragraphs from the root `README.md` here, unchanged apart from the headings.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `uv run pytest tests/test_docs.py -v`
Expected: PASS (the test only checks that existing commands appear in the README; the `brain-help` row is already there for Task 2). Then run the full suite with `uv run pytest`: PASS.

- [ ] **Step 5: Commit**

```bash
git add plugins/second-brain/README.md plugins/second-brain/tests/test_docs.py
git commit -m "docs(second-brain): user README with concept, quick start and command reference"
```

### Task 2: `/second-brain:brain-help` command

**Files:**
- Create: `plugins/second-brain/commands/brain-help.md`

**Interfaces:**
- Consumes: the `README.md` section headings from Task 1; `okf_brain.py validate|next|today` (exit codes 0 = ok, 1 = refused or errors, 2 = usage or preflight).

- [ ] **Step 1: Write the command.**
  - **Frontmatter:**
    - `description: Explain the second brain, check your setup and tell you the next step (changes nothing)`
    - `argument-hint: "[question]"`
  - **Body, matching the style of the other commands:**
    1. Read `${CLAUDE_PLUGIN_ROOT}/README.md`.
    2. If `$ARGUMENTS` is a question, answer it from the README, name the exact command to run, and stop.
    3. Otherwise run these checks in order and print one `✓`/`✗` line per check:
       - `command -v uv`
       - `printenv SECOND_BRAIN`
       - the folder exists
       - `git -C "<brain>" rev-parse` succeeds
       - `<brain>/.okf/brain.yaml` exists
       - `validate "<brain>"` exits 0
       - `next "<brain>"` reports no pending batches
       - open-task count from `today "<brain>"`
    4. Stop running checks after the first failure. The checks after it can't be trusted.
    5. End with exactly one next step for the first failure. Map each failure to:

       | First failure | Next step |
       |---|---|
       | `uv` missing | install link |
       | `SECOND_BRAIN` unset | the settings snippet and the Quick start section |
       | folder missing / not git | `git init <path>` |
       | brain not initialised | `/second-brain:brain-init` |
       | `validate` errors | show them, and suggest `okf-migrate` if pages aren't OKF |
       | batches pending | `/second-brain:brain-ingest` to resume |
       | all pass | the "A typical week" summary |

    6. If `SECOND_BRAIN` is unset, or `.okf/brain.yaml` is missing, start the reply with the README's "What is a second brain?" paragraph.
    7. Include a hard line: "Never run `init`, `task`, `snapshot` or `done`, never write files and never commit."
  - **Note:** `today` writes its run date to `.okf/tasks.json`, so for the open-task count read `<brain>/.okf/tasks.json` directly instead of running `today`. Count tasks whose state is `open` or `waiting`, using the field names from `scripts/okfmig/tasks.py`.

- [ ] **Step 2: Run the docs tests**

Run: `cd plugins/second-brain && uv run pytest tests/test_docs.py -v`
Expected: PASS. All commands are now in the README.

- [ ] **Step 3: Commit**

```bash
git add plugins/second-brain/commands/brain-help.md
git commit -m "feat(second-brain): read-only brain-help command"
```

### Task 3: Next-step hints, description and version (0.5.0)

**Files:**
- Modify: `plugins/second-brain/commands/brain-init.md`
- Modify: `plugins/second-brain/commands/brain-ingest.md`
- Modify: `plugins/second-brain/commands/brain-today.md`
- Modify: `plugins/second-brain/commands/brain-task.md`
- Modify: `plugins/second-brain/commands/new-concept.md`
- Modify: `plugins/second-brain/skills/ingest/SKILL.md` (Hand-off step)
- Modify: `plugins/second-brain/.claude-plugin/plugin.json`
- Modify: `.claude-plugin/marketplace.json`
- Modify: `README.md` (repo root)
- Test: `plugins/second-brain/tests/test_docs.py`

- [ ] **Step 1: Write the failing test**

```python
def test_plugin_versions_match():
    plugin = json.loads((ROOT / ".claude-plugin/plugin.json").read_text())
    market = json.loads((ROOT.parents[1] / ".claude-plugin/marketplace.json").read_text())
    entry = next(p for p in market["plugins"] if p["name"] == "second-brain")
    assert plugin["version"] == entry["version"] == "0.5.0"
    assert plugin["description"] == entry["description"]
```

- [ ] **Step 2: Run it to verify it fails**

Run: `uv run pytest tests/test_docs.py::test_plugin_versions_match -v`
Expected: FAIL, because the version is `0.3.0`.

- [ ] **Step 3: Make the edits**
  - **Version and description:** in both JSON files, set the version to `0.4.0` and the description to the one in Global Constraints.
  - **The `SECOND_BRAIN` sentence:** each of the four commands has the sentence "If it is not set, ask the user for the path and suggest adding …". Append to it: "and mention `/second-brain:brain-help` for a setup check".
  - **`brain-init.md`:** end with "Finish with one line: commit, then run `/second-brain:brain-ingest <notes folder>`."
  - **`new-concept.md`:** end with "Finish by suggesting a commit of the new and changed pages."
  - **`ingest/SKILL.md` Hand-off:** change "Suggest `today <brain>`" to "Suggest `/second-brain:brain-today` (or `today <brain>` outside the command)".
  - **Root `README.md`:** keep the Usage section and the `## Development` section. Replace the `### second-brain` body with two lines: the new description and a link to `plugins/second-brain/README.md`.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `uv run pytest`
Expected: PASS, the full suite included.

- [ ] **Step 5: Commit**

```bash
git add -A README.md .claude-plugin plugins/second-brain
git commit -m "feat(second-brain): next-step hints, newcomer description, v0.5.0"
```

### Task 4: Fresh-eyes check of the quick start

**Files:** none, unless the check finds problems.

- [ ] **Step 1: Check the README's claims.** Check every command, flag, setting and refusal message the README names against `commands/*.md`, `scripts/okfmig/braincli.py` and `brain.py`. Run `uv run scripts/okf_brain.py --help` and `uv run scripts/okf_brain.py today --help` and compare. Fix any mismatch in the README.
- [ ] **Step 2: Walk through the quick start.** Make a throwaway brain in the scratchpad: `git init`, then `uv run scripts/okf_brain.py init <tmp>`, then `validate <tmp>`. Confirm the "what you should see" lines in the README match the real output.
- [ ] **Step 3: Check `/brain-help`.** In an interactive Claude Code session with the plugin loaded from this worktree, run `/second-brain:brain-help` three times:
  - with `SECOND_BRAIN` unset. Expected: the concept paragraph, then the settings snippet.
  - with it pointing at an un-initialised git folder. Expected: `/second-brain:brain-init`.
  - with it pointing at the initialised throwaway brain. Expected: all `✓` and the typical week.

  Check that `git status` in the throwaway brain shows no change after each run. Record the results in the PR description. If this step can't run in the session, say so; don't mark it done.
- [ ] **Step 4: Commit any fixes**

```bash
git add plugins/second-brain/README.md
git commit -m "docs(second-brain): align README with actual command output"
```
