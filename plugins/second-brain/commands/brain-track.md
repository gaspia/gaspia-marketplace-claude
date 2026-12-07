---
description: Track a Jira initiative or value milestone in the second brain, or refresh everything tracked
argument-hint: [<KEY | alias>] [--alias NAME] [--all-milestones]
---

Brain: the path in the `SECOND_BRAIN` environment variable (`printenv SECOND_BRAIN`). If it is not set, ask the user for the path and suggest adding `"env": {"SECOND_BRAIN": "<path>"}` to their Claude Code settings, and mention `/second-brain:brain-help` for a setup check.

Run:

```bash
uv run "${CLAUDE_PLUGIN_ROOT}/scripts/okf_brain.py" track "<brain>" $ARGUMENTS
```

With no arguments it refreshes every tracked initiative and milestone. Lines starting `warning:` go to stderr: show them (for example, `tracking.teams` is empty in `.okf/brain.yaml`). If the pages show Jira keys without links, suggest setting `tracking.jira_base_url` (for example `https://your-site.atlassian.net`) in `.okf/brain.yaml`.

**Adoption.** If the output has `adopt? <KEY> <summary>` lines, each followed by `  <score>  <path>  <title>` hits, nothing was written. For each key, ask the user with `AskUserQuestion`: one option per hit path, plus "Create a new page". Then run the same command again, adding `--adopt KEY=PAGE` for a chosen page or `--no-adopt KEY` for a new one.

**Framing.** For each `needs framing: <path>` line:

1. Read `skills/ingest/references/tracking.md` once, before the first page.
2. Read the page, then the snapshot its `snapshot` frontmatter points to (page-relative).
3. Write the frame sections as that reference says, touching nothing else on the page.
4. Run `uv run "${CLAUDE_PLUGIN_ROOT}/scripts/okf_brain.py" track-framed "<brain>" <path or key>`. It prints `framed <path>`.

**Report** to the user:

- Status changes (`status: <KEY> <old> -> <new>`).
- Pages created, updated, refreshed (`refreshed <path>`: only the refresh dates changed), adopted (`adopted <old> -> <new>`) and framed, pages whose links an adoption rewrote (`relinked <path>`), and the final summary line.
- Anything marked `truncated:`.
- Every `failed:` entry. If a failure is a `koda` authentication error, tell the user to run `koda tool atlassian auth status`.

Exit 1 means a page failed, adoption is needed, or the run was refused (`refused: ...` on stderr, for example unreadable settings): show the message. Exit 2 is a usage error: show the correct form from the argument hint. Never commit and never run git write commands: the user reviews the changes in git.
