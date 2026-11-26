from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest
from jirafake import FakeFetcher
from okfmig.brain import BrainSettings
from okfmig.jira import children, get_issue
from okfmig.trackpage import (
    BlockError,
    VmRow,
    alias_code,
    frame_headings_present,
    jira_url,
    render_contributions,
    render_design_work,
    render_status,
    render_vm_table,
    replace_block,
    skeleton,
    strip_code_prefix,
    teams_of,
)

FIX = Path(__file__).parent / "fixtures" / "jira"
DAY = date(2026, 11, 20)
BASE = "https://example.atlassian.net"
BODY = (
    "# Title\n\n## Problem\n\nP\n\n## Outcomes\n\nO\n\n## Use Cases\n\nU\n\n## Success Metrics\n\nS\n\n"
    "## Timeline\n\nhand\n\n# Citations\n\n- x\n"
)


def kids():
    f = FakeFetcher(FIX)
    refs, _ = children(f, "ABC-10")
    return [(r, get_issue(f, r.key)) for r in refs]


def test_replace_block_inserts_in_order() -> None:
    body = replace_block(BODY, "milestone", "Contributions", "contributions", "c\n")
    body = replace_block(body, "milestone", "Status", "status", "s\n")
    assert body.index("## Status") < body.index("## Contributions") < body.index("## Timeline")
    assert body.index("## Success Metrics") < body.index("## Status")
    assert "<!-- okf-track:status -->\ns\n<!-- /okf-track:status -->\n\n## Contributions" in body
    assert body.endswith("## Timeline\n\nhand\n\n# Citations\n\n- x\n")


def test_replace_block_replaces_only_between_markers() -> None:
    body = replace_block(BODY, "milestone", "Status", "status", "old\n")
    before, after = body.split("old\n")
    new = replace_block(body, "milestone", "Status", "status", "new\nlines\n")
    assert new == before + "new\nlines\n" + after
    assert replace_block(new, "milestone", "Status", "status", "new\nlines\n") == new


def test_replace_block_refuses_unpaired_markers() -> None:
    with pytest.raises(BlockError):
        replace_block("## Status\n\n<!-- okf-track:status -->\nx\n", "milestone", "Status", "status", "y\n")
    with pytest.raises(BlockError):
        replace_block("<!-- /okf-track:status -->\n<!-- okf-track:status -->\n", "milestone", "Status", "status", "y\n")


def test_skeleton_and_frame() -> None:
    sk = skeleton("milestone", date(2026, 11, 20))
    assert frame_headings_present(sk, "milestone") == []
    assert "## Status\n\n<!-- okf-track:status -->\n<!-- /okf-track:status -->\n" in sk
    assert "Timeline" not in sk
    assert replace_block(sk, "milestone", "Status", "status", "s\n").count("okf-track:status") == 2
    assert frame_headings_present("## Problem\n", "milestone") == ["Outcomes", "Use Cases", "Success Metrics"]


def test_render_contributions_groups() -> None:
    settings = replace(BrainSettings(), tracking_teams=("Team X",), tracking_jira_base_url=BASE)
    out = render_contributions(kids(), settings, "ABC", DAY)
    assert out.index("### Team X") < out.index("### Team Alpha")
    assert "TEAMY-7" not in out and "DES-3" not in out
    assert "Build the status roll-up, In Progress, Bruno Costa" in out
    assert "- [ABC-20](https://example.atlassian.net/browse/ABC-20) Build" in out
    assert "Expose milestone data, To Do, unassigned" in out
    assert out.endswith("\n\n1 discarded epic not shown.\n\nAs of 2026-11-20.\n")


def test_render_design_work() -> None:
    out = render_design_work(kids(), replace(BrainSettings(), tracking_jira_base_url=BASE + "/"))
    assert out == "- [DES-3](https://example.atlassian.net/browse/DES-3) HLD: HLD: status roll-up design, Done\n"


def test_render_without_jira_base_url_writes_plain_keys() -> None:
    assert render_design_work(kids(), BrainSettings()) == "- DES-3 HLD: HLD: status roll-up design, Done\n"
    assert "- ABC-20 Build the status roll-up," in render_contributions(kids(), BrainSettings(), "ABC", DAY)
    assert jira_url("ABC-1", "") is None
    assert jira_url("ABC-1", BASE + "/") == "https://example.atlassian.net/browse/ABC-1"


def test_render_empty_blocks() -> None:
    assert render_contributions([], BrainSettings(), "ABC", DAY) == "No epics yet.\n\nAs of 2026-11-20.\n"
    assert render_design_work([], BrainSettings()) == "None.\n"
    assert render_vm_table([], DAY) == "No value milestones yet.\n\nAs of 2026-11-20.\n"


def test_render_vm_table() -> None:
    rows = [
        VmRow("ABC-10", "One", "Done", "../one.md", ("A", "B"), True),
        VmRow("ABC-11", "Two", "To Do", None, None, False),
    ]
    out = render_vm_table(rows, DAY).splitlines()
    assert out[0] == "| Value milestone | Status | Teams | Ours |"
    assert out[2] == "| [One](../one.md) | Done | A, B | yes |"
    assert out[3] == "| ABC-11 Two | To Do |  |  |"
    assert out[4:] == ["", "As of 2026-11-20."]


def test_render_vm_table_escapes_link_text() -> None:
    rows = [VmRow("ABC-10", "One [draft]", "Done", "../one.md", (), False)]
    assert "| [One \\[draft\\]](../one.md) |" in render_vm_table(rows, DAY)


def test_jira_text_cannot_open_a_comment() -> None:
    (ref, issue), *_ = kids()
    ref = replace(ref, summary="Sneaky <!-- okf-track:status -->", status="In <!-- Progress", assignee="A <!--")
    issue = replace(issue, teams=("Team <!-- X",))
    blocks = [
        render_contributions([(ref, issue)], BrainSettings(), "ABC", DAY),
        render_design_work([(ref, replace(issue, issuetype="HLD <!--"))], BrainSettings()),
        render_vm_table([VmRow("ABC-10", "One <!--", "Done <!--", None, ("T <!--",), False)], DAY),
        render_status("Done <!--", "2026-01-02", DAY, "raw/s.md", "A <!--"),
    ]
    for block in blocks:
        assert "<!--" not in block
    assert "Sneaky &lt;!-- okf-track:status -->, In &lt;!-- Progress, A &lt;!--" in blocks[0]
    assert "### Team &lt;!-- X" in blocks[0]


def test_teams_of_fallbacks() -> None:
    f = FakeFetcher(FIX)
    s = BrainSettings()
    assert teams_of(get_issue(f, "ABC-20"), s) == ("Team Alpha",)
    assert teams_of(get_issue(f, "TEAMX-5"), s) == ("Team X",)
    over = replace(s, tracking_project_teams=(("TEAMX", "Mapped"),))
    assert teams_of(get_issue(f, "TEAMX-5"), over) == ("Mapped",)
    assert teams_of(get_issue(f, "TEAMX-5"), over, "TEAMX") == ("Mapped",)


def test_teams_of_epic_in_the_vm_project_has_no_team() -> None:
    f = FakeFetcher(FIX)
    s = BrainSettings()
    shared = replace(get_issue(f, "ABC-20"), teams=())
    assert teams_of(shared, s, "ABC") == ("Team not set",)
    assert teams_of(shared, s, "OTHER") == ("Example Program",)
    assert teams_of(replace(shared, project_name=""), s, "OTHER") == ("Team not set",)
    assert teams_of(get_issue(f, "ABC-20"), s, "ABC") == ("Team Alpha",)


def test_alias_code_and_status() -> None:
    assert alias_code("XY-M1.2.1: Example") == "XY-M1.2.1"
    assert alias_code("M1.3.2 Onboarding") == "M1.3.2"
    assert alias_code("Plain title") is None
    assert strip_code_prefix("XY-M1.2.1") == "M1.2.1"
    assert render_status("Done", "2026-01-02", date(2026, 11, 20), "raw/s.md", None) == (
        "Done, first seen 2026-01-02 (as of 2026-11-20, [Jira](raw/s.md)). Assignee: none.\n"
    )
