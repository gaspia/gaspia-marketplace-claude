import pytest
from okfmig import adf
from okfmig.adf import AdfError, adf_to_md


def doc(*content: dict) -> dict:
    return {"type": "doc", "version": 1, "content": list(content)}


def para(*content: dict) -> dict:
    return {"type": "paragraph", "content": list(content)}


def text(value: str, *marks: dict) -> dict:
    node: dict = {"type": "text", "text": value}
    if marks:
        node["marks"] = list(marks)
    return node


def test_adf_paragraphs_and_headings():
    d = doc(
        {"type": "heading", "attrs": {"level": 1}, "content": [text("Problem Statement")]},
        para(text("Text.")),
    )
    assert adf_to_md(d) == "# Problem Statement\n\nText.\n"


def test_adf_marks_and_links():
    d = doc(
        para(
            text("b", {"type": "strong"}),
            text(" "),
            text("i", {"type": "em"}),
            text(" "),
            text("c", {"type": "code"}),
            text(" "),
            text("label", {"type": "link", "attrs": {"href": "https://x"}}),
        )
    )
    assert adf_to_md(d) == "**b** *i* `c` [label](https://x)\n"


def test_adf_lists_nested():
    inner = {"type": "orderedList", "content": [{"type": "listItem", "content": [para(text("b"))]}]}
    d = doc({"type": "bulletList", "content": [{"type": "listItem", "content": [para(text("a")), inner]}]})
    assert adf_to_md(d) == "- a\n  1. b\n"


def test_adf_table():
    def cell(kind: str, value: str) -> dict:
        return {"type": kind, "content": [para(text(value))]}

    d = doc(
        {
            "type": "table",
            "content": [
                {"type": "tableRow", "content": [cell("tableHeader", "h1"), cell("tableHeader", "h2")]},
                {"type": "tableRow", "content": [cell("tableCell", "a"), cell("tableCell", "b")]},
            ],
        }
    )
    assert adf_to_md(d) == "| h1 | h2 |\n| --- | --- |\n| a | b |\n"


def test_adf_rule_and_hardbreak():
    d = doc(para(text("one"), {"type": "hardBreak"}, text("two")), {"type": "rule"})
    assert adf_to_md(d) == "one\ntwo\n\n---\n"


def test_adf_null_and_unknown_nodes():
    assert adf_to_md(None) == ""
    assert adf_to_md({"type": "doc", "content": []}) == ""
    assert adf_to_md(doc({"type": "mediaSingle", "content": [{"type": "media", "attrs": {}}]})) == "[image]\n"
    assert adf_to_md(doc({"type": "fooBar", "content": [text("inner")]})) == "[fooBar] inner\n"
    assert adf_to_md({"content": "garbage"}) == ""  # type: ignore[arg-type]


def test_adf_containers_and_inline_nodes():
    d = doc(
        {"type": "panel", "content": [para(text("in panel"))]},
        {"type": "blockquote", "content": [para(text("quoted"))]},
        {"type": "expand", "content": [para(text("hidden"))]},
        para(
            {"type": "mention", "attrs": {"text": "@Ana Silva"}},
            text(" "),
            {"type": "emoji", "attrs": {"shortName": ":tada:"}},
            text(" "),
            {"type": "inlineCard", "attrs": {"url": "https://x/ABC-1"}},
        ),
        para(text("a\u200bb\xa0c")),
    )
    assert adf_to_md(d) == "in panel\n\n> quoted\n\nhidden\n\n@Ana Silva :tada: <https://x/ABC-1>\n\nab c\n"


def test_adf_date_node_renders_iso_date():
    d = doc(
        para(
            {"type": "date", "attrs": {"timestamp": "1767225600000"}},
            text(" "),
            {"type": "date", "attrs": {"timestamp": "soon"}},
        )
    )
    assert adf_to_md(d) == "2026-01-01 soon\n"


def test_adf_conversion_failure_raises(monkeypatch: pytest.MonkeyPatch):
    def boom(node: dict) -> str:
        raise RecursionError("too deep")

    monkeypatch.setattr(adf, "_block", boom)
    with pytest.raises(AdfError):
        adf_to_md(doc(para(text("x"))))


def test_adf_nested_list_renders_each_child_once(monkeypatch: pytest.MonkeyPatch):
    calls: list[str] = []
    real = adf._block

    def counting(node: dict) -> str:
        calls.append(node.get("type", ""))
        return real(node)

    monkeypatch.setattr(adf, "_block", counting)
    item = {"type": "listItem", "content": [para(text("leaf"))]}
    for _ in range(6):
        item = {"type": "listItem", "content": [para(text("x")), {"type": "bulletList", "content": [item]}]}
    adf_to_md(doc({"type": "bulletList", "content": [item]}))
    assert calls.count("paragraph") == 7


MEDIA_DOC = doc({"type": "mediaSingle", "content": [{"type": "media", "attrs": {"id": "a1b2", "alt": "flow.png"}}]})


def test_adf_media_without_map_unchanged():
    assert adf_to_md(MEDIA_DOC) == "[image]\n"
    assert adf_to_md(MEDIA_DOC, {}) == "[image]\n"


def test_adf_media_with_map_links_by_alt_then_id():
    assert adf_to_md(MEDIA_DOC, {"flow.png": "images/x-flow.png"}) == "![flow.png](images/x-flow.png)\n"
    by_id = doc({"type": "mediaSingle", "content": [{"type": "media", "attrs": {"id": "a1b2"}}]})
    assert adf_to_md(by_id, {"a1b2": "images/y"}) == "![a1b2](images/y)\n"
    assert adf_to_md(MEDIA_DOC, {"other.png": "images/z"}) == "[image]\n"


def test_adf_media_group_renders_one_image_per_media_node():
    group = doc(
        {
            "type": "mediaGroup",
            "content": [
                {"type": "media", "attrs": {"alt": "a.png", "type": "file"}},
                {"type": "media", "attrs": {"alt": "b.png", "type": "file"}},
            ],
        }
    )
    assert adf_to_md(group, {"a.png": "images/a", "b.png": "images/b"}) == "![a.png](images/a)\n\n![b.png](images/b)\n"
    assert adf.media_names(group) == ["a.png", "b.png"]


def test_adf_media_names_only_named_attachments():
    nodes = [
        {"type": "media", "attrs": {"type": "external", "url": "https://e.com/x.png"}},
        {"type": "media", "attrs": {"type": "file"}},
        {"type": "media", "attrs": {"type": "file", "id": "q1"}},
    ]
    assert adf.media_names(doc({"type": "mediaGroup", "content": nodes})) == ["q1"]
