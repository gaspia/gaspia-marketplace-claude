import json
import re
from datetime import date
from pathlib import Path

from okfmig.brain import DEFAULT_BRAIN_YAML
from ruamel.yaml import YAML

ROOT = Path(__file__).parents[1]


def _readme() -> str:
    return (ROOT / "README.md").read_text(encoding="utf-8")


def _setting_keys(text: str) -> list[str]:
    data = YAML(typ="safe").load(text)
    return [f"{section}.{key}" for section, values in data.items() for key in values]


def test_readme_lists_every_command():
    readme = _readme()
    for cmd in sorted((ROOT / "commands").glob("*.md")):
        assert f"/second-brain:{cmd.stem}" in readme, cmd.stem


def test_readme_lists_every_setting():
    readme = _readme()
    for key in _setting_keys(DEFAULT_BRAIN_YAML):
        assert f"`{key}`" in readme, key


def test_every_command_has_description():
    for cmd in (ROOT / "commands").glob("*.md"):
        assert re.search(r"^description: .+$", cmd.read_text(encoding="utf-8"), re.M), cmd.name


def test_every_command_in_readme_exists():
    for name in set(re.findall(r"/second-brain:([a-z-]+)", _readme())):
        assert (ROOT / "commands" / f"{name}.md").exists(), name


def test_plugin_versions_match():
    plugin = json.loads((ROOT / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
    market = json.loads((ROOT.parents[1] / ".claude-plugin/marketplace.json").read_text(encoding="utf-8"))
    entry = next(p for p in market["plugins"] if p["name"] == "second-brain")
    assert plugin["version"] == entry["version"] == "0.7.0"
    assert plugin["description"] == entry["description"]


def test_brain_asset_command_runs_framed_and_validate():
    text = (ROOT / "commands" / "brain-asset.md").read_text(encoding="utf-8")
    assert (
        text.index('okf_brain.py" asset ')
        < text.index('okf_brain.py" asset-framed')
        < text.index('okf_brain.py" validate')
    )


def _brain_help() -> str:
    return (ROOT / "commands" / "brain-help.md").read_text(encoding="utf-8")


def test_brain_help_checks_pending_batches_before_validate():
    # A half-written batch fails validate; the fix is to resume, not to migrate.
    text = _brain_help()
    assert text.index('okf_brain.py" next') < text.index('okf_brain.py" validate')


def test_brain_help_explains_concept_whenever_no_brain_is_confirmed():
    assert "If any of checks 1 to 5 fails" in _brain_help()


def test_readme_weekdays_match_dates():
    for weekday, day in re.findall(r"\b(Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday) (\d{4}-\d{2}-\d{2})", _readme()):
        assert date.fromisoformat(day).strftime("%A") == weekday, f"{weekday} {day}"


def test_readme_example_task_is_due_on_the_day_shown():
    readme = _readme()
    shown = re.search(r"On \w+ (\d{4}-\d{2}-\d{2}), `/second-brain:brain-today` shows", readme)
    assert shown, "example must say on which day brain-today runs"
    assert re.search(rf"Due today \(1\)\n  \w{{8}}  {shown.group(1)}  ", readme)


def test_readme_does_not_promise_new_notes_on_resume():
    assert "before taking anything new" not in _readme()
