# Second brain onboarding: design

## Intent

Developers should be able to install `second-brain`, understand what it is for, get a working brain and settle into a daily habit without asking anyone. Many of them have never heard of a "second brain" and may not know Obsidian. Today the only documentation is four dense paragraphs in the root `README.md`, written for plugin contributors (script internals, ledgers, batch ids), with no getting-started path.

## Audience

Developers. They are comfortable with git, `uv`, environment variables and Claude Code. They may not know the second brain idea or Obsidian.

## Goals

- A developer who has never heard the term understands, within a minute, what a second brain is and what they get from it.
- A first working brain in about five steps, from install to a first `/brain-today`.
- At any point, inside Claude Code, a user can ask "where am I and what do I do next?" and get an answer based on their actual setup.
- Every feature (ingest, concepts, tasks, migrate) has a "when to use it" and an example.

## Non-goals

- A setup wizard that creates repos or edits settings for the user.
- Changing what the skills or the script do.
- An Obsidian tutorial (one short section says what it adds and that it is optional).

## Anti-goals

- User docs that mention script internals (ledgers, batch ids, `snapshot`/`next`/`done`). Those move to a contributor section.
- Two copies of the same instructions that drift apart. The README is the single source of truth; `/brain-help` reads it.

## Approaches

1. **Docs only.** A plugin README with the concept, a quick-start and a command reference. Cheap, but it only helps people who read it.
2. **Docs plus in-plugin help (chosen).** The same README, plus a read-only `/second-brain:brain-help` command that checks the user's setup and points to the next step, and one-line "next step" hints at the end of the commands. It reaches users where they get stuck (inside Claude Code) and costs only prompt text.
3. **Guided setup wizard.** An interactive `/brain-setup` that creates the repo, sets the env var and runs a first ingest. It gives the smoothest first run, but it is the most work, it is hard to keep correct, and it is overkill for developers.

The user picked 2.

## Design

### `plugins/second-brain/README.md` (new, user-facing)

1. **What is a second brain?** Three or four sentences: you keep scattered notes (meeting notes, 1:1s, docs). Claude distils them into a linked wiki of concepts, projects, areas, people and decisions, where every claim cites the original note, and pulls out your own follow-ups as a task list. Plain Markdown in a git repo that you own. (Karpathy's "LLM wiki" idea gets one mention and a link.)
2. **Worked example.** One short, made-up meeting note, then what comes out of it: the source summary, a concept page, a person page, and a task as `/brain-today` shows it. Short excerpts, not full pages.
3. **What you need.** Claude Code, `uv`, git, and an empty folder that is its own git repo. Obsidian is optional: it adds a graph view and click-through browsing. Without it the brain is still readable in any editor or on GitHub.
4. **Quick start.** Install the plugin → `git init ~/brain` → add `"env": {"SECOND_BRAIN": "~/brain"}` to the Claude Code settings → `/second-brain:brain-init` → commit → `/second-brain:brain-ingest <notes folder>` → `/second-brain:brain-today`. Each step shows what you should see. A closing line points to `/second-brain:brain-help` for anyone who gets stuck.
5. **A typical week.** Ingest after meetings, run `/brain-today` each morning, close or defer tasks with `/brain-task`, and run `/new-concept` when a term keeps coming up. Commit after each change.
6. **Command reference.** A table with columns command | when to use it | example, covering `brain-help`, `brain-init`, `brain-ingest`, `brain-today`, `brain-task`, `brain-track`, `new-concept`, and `okf-migrate` (no command: ask Claude to "migrate my vault to OKF"; for an existing Obsidian vault you want to use as a brain or source).
7. **Settings.** A short table of the `.okf/brain.yaml` keys a user would change: `review.mode`, `review.batch_size`, `people.*`, `tasks.max_age_days`, `tasks.stale_days`.
8. **Safety.** Never commits, never edits your sources, `raw/` is immutable, and how to undo an ingest (link to the skill's undo section).
9. **Troubleshooting.** The refusals people actually hit: `SECOND_BRAIN` not set, brain not a git repo, uncommitted changes block an ingest, batches still pending, the outer-Obsidian-vault warning.
10. **For contributors.** The internals currently in the root README (script subcommands, ledger, tests).

The root `README.md` keeps install instructions and a two-line plugin summary that links to the plugin README.

### `/second-brain:brain-help` (new command, read-only)

`argument-hint: "[question]"`. It reads `${CLAUDE_PLUGIN_ROOT}/README.md` as its reference. Then:

- **With no argument:** it checks the setup and prints a checklist with one line per item: `uv` on PATH; `SECOND_BRAIN` set and the folder exists; the folder is in git; `.okf/brain.yaml` exists (the brain is initialised); `validate` passes; batches pending (from `next`); open tasks. It ends with the single next step for the first item that fails, or with the "typical week" when everything passes. If no brain is set up yet, it opens with the three-sentence "what is a second brain" paragraph.
- **With a question** ("how do I add a concept?"): it answers from the README and names the command to run.
- It never changes anything.

### Next-step hints in existing commands

Each command gets one added instruction to end with a single next-step line:

- `brain-init` → "Commit, then run `/second-brain:brain-ingest <notes folder>`."
- `brain-today` → already points to `/brain-task`; no change.
- `new-concept` → "Commit the new pages."
- `brain-ingest` → the skill hand-off already suggests `today`; add the full command name `/second-brain:brain-today`.

The "SECOND_BRAIN not set" message in every command also points to `/second-brain:brain-help`.

### Plugin description (my call)

Update `plugin.json` and `marketplace.json` from "Manage an Obsidian second brain in the Open Knowledge Format (OKF)" to something that makes sense to someone new to the idea, for example "Turn your notes into a linked, cited wiki and a follow-up list, kept as Markdown in git (Obsidian optional)". Bump the version to 0.5.0 (0.4.0 shipped with Jira tracking).

## Left to the builder

- The exact wording and the made-up example note (fictional names; no real people or customers).
- Whether the README needs a small diagram of the flow: notes → raw snapshot → wiki pages + tasks.
- Check every command, flag and setting named in the README against the current commands and `okf_brain.py` before finishing.
