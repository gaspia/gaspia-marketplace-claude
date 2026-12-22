---
description: Import an asset's OKF bundle into the second brain, create a missing asset page, or refresh every linked asset
argument-hint: [<asset>] [--bundle NAME] [--adopt PAGE | --create] [--depends-on ASSET | --undepend ASSET]
---

Brain: the path in the `SECOND_BRAIN` environment variable (`printenv SECOND_BRAIN`). If it is not set, ask the user for the path and suggest adding `"env": {"SECOND_BRAIN": "<path>"}` to their Claude Code settings, and mention `/second-brain:brain-help` for a setup check.

An `<asset>` (and an `ASSET`) is an asset page's title, stem, alias or `repo` URL. `NAME` is a bundle name: the folder under `docs/bundles/` in the okf-bundles checkout (for example `Example.Service`).

**Dependency flags.** If `$ARGUMENTS` has `--depends-on ASSET` or `--undepend ASSET`, they are not `asset` flags. Ask for the asset if none was given, then run instead, with exactly one of the two:

```bash
uv run "${CLAUDE_PLUGIN_ROOT}/scripts/okf_brain.py" asset-relate "<brain>" <asset> --depends-on <ASSET>
```

Never add `--inferred` here: a dependency the user sets or removes is pinned, and inference leaves it alone from then on. It prints `related <path>` for every page whose `depends_on` or `## Used by` changed. A `refused: ...` (exit 1, for example an `ASSET` that is not an asset page, or an asset that would depend on itself) is shown as is. Report the pages and stop.

Otherwise run:

```bash
uv run "${CLAUDE_PLUGIN_ROOT}/scripts/okf_brain.py" asset "<brain>" $ARGUMENTS
```

With no arguments it refreshes every asset page linked to a bundle (`okf_bundle`). With an asset and `--bundle NAME` it links that page to the bundle and imports it, creating the page when none exists; `--bundle` on a page already linked to another bundle replaces the link. Lines starting `warning:` go to stderr: show them (for example, `bundle documents <url>, page repo is <repo>`, `no README.md in <clone>` or `no clone at <clone>`: the catalog file could not be copied, and the page is created without it).

**Refusals** (exit 1, `refused: ...` on stderr; nothing was written):

- `refused: assets.okf_bundles is not set ...`: tell the user to set `assets.okf_bundles` in `<brain>/.okf/brain.yaml` to the path of their local okf-bundles checkout, and, if the asset has no bundle there yet, to generate it first by running `/okf-operations:bootstrap <repo>` in that checkout. Stop.
- `refused: <path> is not linked to a bundle; pass --bundle`: the page exists but has no bundle yet. Tell the user to re-run with `--bundle NAME` (ask for the name if they have not given it). Stop.
- `refused: no asset page matches <asset>`: there is no such asset page. To create one, re-run with `--bundle NAME`.
- `refused: bundle NAME is already linked from <path>`: a bundle belongs to one asset page. Tell the user which page has it (`<path>`), and that they can re-run with `--adopt <path>` to link the asset there, or `--bundle` with the other page's asset to move the link. Stop.
- `refused: <asset> gives no file name; use letters or digits`: a new page's file name comes from the asset's letters and digits. Ask the user for a name that has some, and re-run with it. Stop.
- `refused: <path> exists; pass --adopt <path> or use its title`: a page with that file name exists under another title. Ask the user whether it is the same asset; if yes, re-run with `--adopt <path>`. Stop.
- Any other `refused:` (for example `--adopt` naming a page that is not an asset, or `--bundle` without an asset): show the message and stop.

**Adoption.** If the output has an `adopt? <asset>` line followed by `  <score>  <path>  <title>` hits (at most 3), nothing was written: the brain may already have a page for it. Ask the user with `AskUserQuestion`: one option per hit path, plus "Create a new page". Then run the same command again, adding `--adopt PAGE` (the chosen path) to link the bundle to that page, or `--create` for a new one.

**Each asset.** Read the Assets rules in `${CLAUDE_PLUGIN_ROOT}/skills/ingest/references/tracking.md` once, before the first asset. Paths in these lines are brain-relative. For each asset page that has any of the lines below, handle them in this order, then mark it:

1. `needs catalog: <path> <readme|none> <catalog|none>` (a page the run just created): read the two catalog snapshots (`none` means that file was missing) and write the catalog half as the Assets rules say: `description`, `aliases`, `subtype` and its tag (ask the user when no known subtype fits), `backstage` only when the Backstage site is known, `## Purpose`, and `## Owner` (run `uv run "${CLAUDE_PLUGIN_ROOT}/scripts/okf_brain.py" similar "<brain>" "<spec.owner>"` and keep the hits under `areas/`: one clear hit is linked and its `## Assets` gets the asset; several or none, ask the user). In `source` and `batch` review mode (`review.mode` in `<brain>/.okf/brain.yaml`), show the draft page and wait for approval before going on; in `autonomous` mode ask only the questions. When both snapshots are `none` there is nothing to cite: ask the user for the `subtype`, and leave the rest of the catalog half to ingest or the user.
2. `needs change entry: <path> <old-dir> <new-dir> <old7> -> <new7>`: diff the two snapshot folders, skipping what every docs run moves:

   ```bash
   diff -ru -x status.json -x log.md "<brain>/<old-dir>" "<brain>/<new-dir>"
   ```

   Write one entry at the top of `## Changes`, above every earlier entry: `- <today>, code <old7> → <new7>: <what changed in the asset>. [n]`, citing the new snapshot's `overview.md`. Say what changed in the asset: endpoints or message contracts added or removed, new dependencies, configuration, architecture rules, behaviour. When only wording changed, the entry text is exactly `wording only, no change to the asset`. Never edit, reorder or remove earlier entries, the script's `first imported` and `now imported from bundle` entries included.
3. `needs summary: <path>`: read the latest snapshot (the page's `bundle_snapshot`, page-relative): its `overview.md`, its root and area `index.md` files and the concepts they point to as needed (not all of them), and the existing asset pages. Rewrite `## How it works` and `## Dependencies` per the Assets rules. For each dependency on an asset that has a page, run `uv run "${CLAUDE_PLUGIN_ROOT}/scripts/okf_brain.py" asset-relate "<brain>" <path> --depends-on <other> --inferred`. For each inferred dependency in `depends_on_inferred` that the bundle no longer supports, run the same with `--undepend <other> --inferred`. A `refused: ... by hand; inference leaves them alone` means the user decided that pair: skip it and do not retry. When the run replaced the bundle (`now imported from bundle`), re-check every inferred dependency against the new bundle.
4. Then run `uv run "${CLAUDE_PLUGIN_ROOT}/scripts/okf_brain.py" asset-framed "<brain>" <path>` once for that asset. It prints `framed <path>`.

Write nothing else on an asset page: `## Used by` and `## Bundle` are managed blocks between `okf-track` markers, and the bundle fields of the frontmatter belong to the script (`asset-framed` and `asset-relate` set the rest).

**Validate.** After the last asset, run `uv run "${CLAUDE_PLUGIN_ROOT}/scripts/okf_brain.py" validate "<brain>"` and fix every error (never by editing `raw/`).

**Schema note.** Once per run, if `<brain>/CLAUDE.md` still has hand-written bullets about asset pages above the generated section (the `<!-- okf-brain:schema -->` block), tell the user they now repeat the schema and may be deleted. Never edit them yourself.

**Report** to the user, per asset:

- Created (`created <path>`), with what you wrote for the catalog half and any question still open.
- Imported (`imported <path>`: first import, or a new bundle), changed (`updated <path>`, with the change entry you wrote, in full), unchanged (`unchanged <path>`), and the final summary line.
- Dependencies you recorded or removed, and the pairs you skipped as set by hand.
- Every `warning:` line.
- Every `failed: <asset>: <reason>` line: that asset was left unchanged and the others went on. A bundle that is missing, incomplete, or whose last docs run did not succeed is refused this way: tell the user to (re)generate it in the okf-bundles checkout with `/okf-operations:bootstrap <repo>`.

Exit 1 means an asset failed, adoption is needed, or the run was refused: show the message. When exit 1 comes from `failed:` lines, the other assets were still imported or refreshed: handle their `needs ...` lines as above all the same. Exit 2 is a usage error: show the correct form from the argument hint. Never commit and never run git write commands: the user reviews the changes in git.
