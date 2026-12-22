import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest
from okfmig import brain
from okfmig.brain import BrainSettings, init_brain, load_settings, outer_vault
from okfmig.ingest import similar_pages
from okfmig.typerules import load

Files = dict[str, str | bytes]


def _settings(root: Path, text: str) -> Path:
    (root / ".okf").mkdir(parents=True)
    (root / ".okf" / "brain.yaml").write_text(text, encoding="utf-8")
    return root


def test_settings_defaults_and_overrides(tmp_path: Path) -> None:
    assert load_settings(tmp_path / "none") == BrainSettings()
    root = _settings(tmp_path / "a", "review:\n  mode: source\n")
    s = load_settings(root)
    assert s.review_mode == "source" and s.batch_size == 10
    assert s.effective_batch_size(False) == 1
    root = _settings(tmp_path / "b", "review:\n  mode: autonomous\n  batch_size: 5\npeople:\n  personal: false\n")
    s = load_settings(root)
    assert s.effective_batch_size(False) == 5 and s.effective_batch_size(True) == 1
    assert s.people_personal is False and s.people_performance is True


def test_settings_invalid(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match=r"review\.mode"):
        load_settings(_settings(tmp_path / "a", "review:\n  mode: weekly\n"))
    with pytest.raises(ValueError, match=r"batch_size"):
        load_settings(_settings(tmp_path / "b", "review:\n  batch_size: 0\n"))
    with pytest.raises(ValueError, match=r"people\.personal"):
        load_settings(_settings(tmp_path / "c", "people:\n  personal: maybe\n"))


def test_task_settings_defaults(tmp_path: Path) -> None:
    s = load_settings(_settings(tmp_path / "a", "review:\n  mode: batch\n"))
    assert (s.tasks_stale_days, s.tasks_default_owner, s.tasks_max_age_days) == (14, "me", 30)


def test_task_settings_read(tmp_path: Path) -> None:
    text = "tasks:\n  stale_days: 7\n  default_owner: people/ana.md\n  max_age_days: 90\n"
    s = load_settings(_settings(tmp_path / "a", text))
    assert (s.tasks_stale_days, s.tasks_default_owner, s.tasks_max_age_days) == (7, "people/ana.md", 90)


@pytest.mark.parametrize("line", ["stale_days: 0", "max_age_days: true", 'default_owner: ""'])
def test_task_settings_invalid(tmp_path: Path, line: str) -> None:
    with pytest.raises(ValueError, match=r"tasks\."):
        load_settings(_settings(tmp_path / "a", f"tasks:\n  {line}\n"))


def test_init_writes_task_settings(tmp_path: Path) -> None:
    root = tmp_path / "brain"
    root.mkdir()
    init_brain(root)
    text = (root / ".okf" / "brain.yaml").read_text(encoding="utf-8")
    assert "stale_days: 14" in text and "max_age_days: 30" in text


def test_init_creates_layout(tmp_path: Path) -> None:
    root = tmp_path / "brain"
    root.mkdir()
    changed = init_brain(root)
    for folder in brain.WIKI_FOLDERS:
        assert (root / folder).is_dir()
    assert (root / "raw").is_dir()
    assert "review:" in (root / ".okf" / "brain.yaml").read_text(encoding="utf-8")
    cfg = load(root / ".okf" / "types.yaml")
    assert [(r.kind, r.pattern, r.type) for r in cfg.rules] == [
        ("folder", f"{f}/**", t) for f, t in brain.WIKI_FOLDERS.items()
    ]
    assert cfg.exclude == ["raw/**"]
    text = (root / "CLAUDE.md").read_text(encoding="utf-8")
    assert brain.MARKER_START in text and brain.MARKER_END in text
    assert "CLAUDE.md" in changed and ".okf/types.yaml" in changed
    assert init_brain(root) == []


def test_init_merges_existing(tmp_path: Path) -> None:
    root = tmp_path / "brain"
    (root / ".okf").mkdir(parents=True)
    (root / "CLAUDE.md").write_text("# Mine\nkeep me\n", encoding="utf-8")
    custom = 'rules:\n  - folder: "notes/**"\n    type: note\n  - folder: "concepts/**"\n    type: concept\n'
    (root / ".okf" / "types.yaml").write_text(custom, encoding="utf-8")
    init_brain(root)
    claude = (root / "CLAUDE.md").read_text(encoding="utf-8")
    assert claude.startswith(f"# Mine\nkeep me\n\n{brain.MARKER_START}\n")
    cfg = load(root / ".okf" / "types.yaml")
    assert [r.pattern for r in cfg.rules][:2] == ["notes/**", "concepts/**"]
    assert len(cfg.rules) == 11 and cfg.exclude == ["raw/**"]
    snapshot = {p: p.read_bytes() for p in (root / "CLAUDE.md", root / ".okf" / "types.yaml")}
    assert init_brain(root) == []
    assert all(p.read_bytes() == data for p, data in snapshot.items())


def test_init_keeps_crlf_and_existing_exclude(tmp_path: Path) -> None:
    root = tmp_path / "brain"
    (root / ".okf").mkdir(parents=True)
    (root / "CLAUDE.md").write_bytes(b"# Mine\r\nkeep\r\n")
    (root / ".okf" / "types.yaml").write_text("exclude:\n  - drafts/**\n", encoding="utf-8")
    init_brain(root)
    data = (root / "CLAUDE.md").read_bytes()
    assert data.startswith(b"# Mine\r\nkeep\r\n\r\n<!--") and b"\n" not in data.replace(b"\r\n", b"")
    assert load(root / ".okf" / "types.yaml").exclude == ["drafts/**", "raw/**"]
    assert init_brain(root) == []


def test_init_replaces_schema_block(tmp_path: Path) -> None:
    root = tmp_path / "brain"
    root.mkdir()
    old = f"before\n\n{brain.MARKER_START}\nold text\n{brain.MARKER_END}\n\nafter\n"
    (root / "CLAUDE.md").write_text(old, encoding="utf-8")
    init_brain(root)
    new = (root / "CLAUDE.md").read_text(encoding="utf-8")
    assert new.startswith(f"before\n\n{brain.MARKER_START}\n") and new.endswith(f"{brain.MARKER_END}\n\nafter\n")
    assert "old text" not in new and "Three layers" in new
    assert new.count(brain.MARKER_START) == 1


def test_outer_vault(tmp_path: Path) -> None:
    (tmp_path / "V" / ".obsidian").mkdir(parents=True)
    (tmp_path / "V" / "second-brain").mkdir()
    assert outer_vault(tmp_path / "V" / "second-brain") == (tmp_path / "V").resolve()
    (tmp_path / "solo").mkdir()
    (tmp_path / "solo" / ".obsidian").mkdir()
    assert outer_vault(tmp_path / "solo") is None


def _excludes(root: Path) -> list[str]:
    return (root / ".git" / "info" / "exclude").read_text(encoding="utf-8").splitlines()


def test_init_git_exclude_subfolder_and_top(git_vault: Callable[[Files], Path], tmp_path: Path) -> None:
    root = git_vault({"second-brain/a.md": "x"})
    init_brain(root / "second-brain")
    assert "second-brain/.okf-ingest/" in _excludes(root)
    other = tmp_path / "own"
    other.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=other, check=True)
    init_brain(other)
    assert ".okf-ingest/" in _excludes(other)


def test_schema_template_mirrors_page_types() -> None:
    text = brain.SCHEMA_TEMPLATE.read_text(encoding="utf-8")
    for rule in (
        "sources/<YYYY-MM-DD>-<slug>.md",
        "When a page earns its place",
        "never placeholder text",
        "`# Citations`",
        "Read `index.md` if it exists",
        "every open and waiting task in `.okf/tasks.json`",
    ):
        assert rule in text, rule
    assert "—" not in text


def test_tracking_settings_defaults(tmp_path: Path) -> None:
    s = load_settings(_settings(tmp_path / "a", "review:\n  mode: batch\n"))
    assert s.tracking_teams == ()
    assert s.tracking_project_teams == ()
    assert s.tracking_closed_statuses == ("Discarded", "Cancelled", "Won't Do")
    assert s.tracking_jira_base_url == ""


def test_tracking_jira_base_url_read(tmp_path: Path) -> None:
    text = "tracking:\n  jira_base_url: https://example.atlassian.net/\n"
    assert load_settings(_settings(tmp_path / "a", text)).tracking_jira_base_url == "https://example.atlassian.net/"


def test_tracking_settings_read(tmp_path: Path) -> None:
    text = "tracking:\n  teams: [Team Alpha]\n  project_teams: {TEAMX: Team X}\n  closed_statuses: [Gone]\n"
    s = load_settings(_settings(tmp_path / "a", text))
    assert s.tracking_teams == ("Team Alpha",)
    assert s.tracking_project_teams == (("TEAMX", "Team X"),)
    assert s.tracking_closed_statuses == ("Gone",)


@pytest.mark.parametrize(
    "line",
    ["teams: Team Alpha", "project_teams: [a]", "closed_statuses: [1]", "jira_base_url: [a]", "jira_base_url: example"],
)
def test_tracking_settings_invalid(tmp_path: Path, line: str) -> None:
    with pytest.raises(ValueError, match=r"tracking\."):
        load_settings(_settings(tmp_path / "a", f"tracking:\n  {line}\n"))


def test_init_creates_tracking_folders(tmp_path: Path) -> None:
    root = tmp_path / "brain"
    root.mkdir()
    init_brain(root)
    assert (root / "initiatives").is_dir() and (root / "milestones").is_dir()
    rules = {(r.pattern, r.type) for r in load(root / ".okf" / "types.yaml").rules}
    assert {("initiatives/**", "initiative"), ("milestones/**", "milestone")} <= rules
    assert list(brain.WIKI_FOLDERS)[:4] == ["concepts", "projects", "initiatives", "milestones"]


def test_init_appends_tracking_section(tmp_path: Path) -> None:
    root = tmp_path / "brain"
    old = "review:\n  mode: source\n"
    _settings(root, old)
    changed = init_brain(root)
    path = root / ".okf" / "brain.yaml"
    text = path.read_text(encoding="utf-8")
    assert ".okf/brain.yaml" in changed
    assert text.startswith(old + "\ntracking:\n") and text.count("tracking:") == 1
    assert load_settings(root).tracking_closed_statuses == ("Discarded", "Cancelled", "Won't Do")
    assert '  jira_base_url: ""' in text and "# e.g. https://your-site.atlassian.net" in text
    assert load_settings(root).tracking_jira_base_url == ""
    init_brain(root)
    assert path.read_text(encoding="utf-8") == text


def test_init_creates_designs_folder(tmp_path: Path) -> None:
    init_brain(tmp_path / "b")
    assert (tmp_path / "b" / "designs").is_dir()
    assert "`designs/`" in (tmp_path / "b" / "CLAUDE.md").read_text(encoding="utf-8")


def test_init_creates_assets_folder_and_rule(tmp_path: Path) -> None:
    init_brain(tmp_path / "b")
    assert (tmp_path / "b" / "assets").is_dir()
    assert "assets/**" in (tmp_path / "b" / ".okf" / "types.yaml").read_text(encoding="utf-8")
    assert "`assets/`" in (tmp_path / "b" / "CLAUDE.md").read_text(encoding="utf-8")


def test_init_appends_assets_setting_once(tmp_path: Path) -> None:
    brain = _settings(tmp_path / "b", "review:\n  mode: batch\n")
    assert ".okf/brain.yaml" in init_brain(brain)
    assert ".okf/brain.yaml" not in init_brain(brain)
    assert load_settings(brain).assets_okf_bundles == ""


def test_assets_okf_bundles_setting(tmp_path: Path) -> None:
    brain = _settings(tmp_path / "b", 'assets:\n  okf_bundles: "/src/okf-bundles"\n')
    assert load_settings(brain).assets_okf_bundles == "/src/okf-bundles"


def test_assets_okf_bundles_must_be_a_string(tmp_path: Path) -> None:
    brain = _settings(tmp_path / "b", "assets:\n  okf_bundles: [1]\n")
    with pytest.raises(ValueError, match=r"assets\.okf_bundles"):
        load_settings(brain)


def test_similar_finds_assets(tmp_path: Path) -> None:
    init_brain(tmp_path / "b")
    (tmp_path / "b" / "assets" / "example-service.md").write_text(
        "---\ntype: asset\ntitle: Example Service\n---\n", encoding="utf-8"
    )
    assert similar_pages(tmp_path / "b", "Example Service")[0][0] == "assets/example-service.md"
