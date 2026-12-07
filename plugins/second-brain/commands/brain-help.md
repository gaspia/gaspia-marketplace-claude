---
description: Explain the second brain, check your setup and tell you the next step (changes nothing)
argument-hint: "[question]"
---

Read `${CLAUDE_PLUGIN_ROOT}/README.md`. It is the reference for everything below; quote its commands exactly.

This command only reads. Never run `init`, `snapshot`, `done`, `task`, `track` or `today`, never write or edit a file, and never commit.

**With a question** (`$ARGUMENTS` is not empty): answer it from the README in a few lines, name the exact command to run, and stop. If the README does not cover it, say so and point to the skill that does (`second-brain:ingest`, `second-brain:concept` or `second-brain:okf-migrate`).

**Without a question**, run these checks in order, printing one line per check (`✓` or `✗`, then what you found). Stop at the first `✗`: the checks after it cannot be trusted.

1. `uv` is installed: `command -v uv`.
2. The brain path is set: `printenv SECOND_BRAIN`.
3. The folder exists.
4. It is in git: `git -C "<brain>" rev-parse --show-toplevel`.
5. It is initialised: `<brain>/.okf/brain.yaml` exists.
6. No ingest is half done: `uv run "${CLAUDE_PLUGIN_ROOT}/scripts/okf_brain.py" next "<brain>"` prints `no pending batches`. Check this before validating: a half-done ingest can leave pages that fail validation until it finishes.
7. It validates: `uv run "${CLAUDE_PLUGIN_ROOT}/scripts/okf_brain.py" validate "<brain>"` exits 0. Warnings are fine; list errors (at most 5, then the count).
8. Tasks: read `<brain>/.okf/tasks.json` (no file means none) and count the tasks whose `status` is `open` or `waiting`. Report the count; this check always passes.

If any of checks 1 to 5 fails (no brain is set up yet), start the reply with the README's "What is a second brain?" section in three sentences, before the checklist.

End with exactly one next step, for the first `✗`:

| First `✗` | Next step |
| --- | --- |
| 1 `uv` | Install it: https://docs.astral.sh/uv/getting-started/installation/ |
| 2 `SECOND_BRAIN` | Create a repo (`mkdir ~/brain && git init ~/brain`), add `{ "env": { "SECOND_BRAIN": "<absolute path>" } }` to `~/.claude/settings.json`, restart Claude Code (README, Quick start steps 2 and 3). |
| 3 folder | Create it and `git init` it, or fix the path in `SECOND_BRAIN`. |
| 4 git | `git init "<brain>"`. |
| 5 initialised | Run `/second-brain:brain-init`, then commit. |
| 6 pending batches | Run `/second-brain:brain-ingest` again to finish the pending batches. |
| 7 validate | Show the errors. If they are notes not yet in the brain's format, suggest asking Claude to "migrate my brain to OKF" (`okf-migrate`). |
| all pass | Print the README's "A typical week" list. If there are no pages in `sources/` yet, lead with `/second-brain:brain-ingest <notes folder>`. |
