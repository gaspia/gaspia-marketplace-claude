import json
import re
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
    assert plugin["version"] == entry["version"] == "0.5.0"
    assert plugin["description"] == entry["description"]
