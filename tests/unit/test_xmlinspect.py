"""Unit tests for `InspectXml` and `xmlinspect`: look into an XML artifact in bounded modes."""

import json
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from strataagent import artifacts, builtins, engine, xmlinspect
from strataagent.tools import ToolContext

NS = 'xmlns="http://www.w3.org/2000/svg"'
SVG = (
    f'<svg {NS} width="120" height="80" viewBox="0 0 120 80">'
    + "".join(f'<rect x="{i}" y="0" width="5" height="5" fill="#000000"/>' for i in range(20))
    + '<g id="hen"><circle cx="5" cy="5" r="3" fill="#aa0000"/><path d="M0 0L5 5"/></g>'
    + '<text id="t" x="1" y="9" font-size="12">hi</text></svg>'
).encode()


def test_summary_counts_and_names_the_namespaces():
    s = xmlinspect.summary(SVG)
    assert s["root"] == "svg"
    assert s["elements"] == 1 + 20 + 3 + 1
    assert s["common_tags"]["rect"] == 20
    assert s["namespaces"] == {"(default)": "http://www.w3.org/2000/svg"}
    assert s["svg"]["viewBox"] == "0 0 120 80"
    assert s["elements_with_id"] == 2


def test_structure_is_a_tree_with_groups_by_tag():
    svg = (
        f"<svg {NS}><defs><linearGradient><stop/><stop/></linearGradient><linearGradient/><linearGradient/></defs>"
        '<g id="background"><rect/></g><g id="grid">' + "<circle/>" * 2500 + "</g></svg>"
    ).encode()
    assert xmlinspect.structure(svg) == "\n".join(
        [
            "svg",
            "├── defs",
            "│   └── linearGradient × 3",
            "│       └── stop × 2",
            '├── g [id="background"]',
            "│   └── rect × 1",
            '└── g [id="grid"]',
            "    └── circle × 2500",
        ]
    )


def test_structure_is_bounded_and_can_start_under_an_id():
    out = xmlinspect.structure(SVG)
    assert "rect × 20" in out
    assert 'g [id="hen"]' in out
    assert len(out.splitlines()) < 10
    assert xmlinspect.structure(SVG, under="hen").startswith('g [id="hen"]')
    assert "more:" in xmlinspect.structure(SVG, max_lines=2)
    assert xmlinspect.structure(SVG, depth=0) == "svg"
    with pytest.raises(xmlinspect.XmlProblem, match="no element with id"):
        xmlinspect.structure(SVG, under="cow")


def test_text_is_an_excerpt_with_the_offset_to_go_on_from():
    a = xmlinspect.text(SVG, length=50)
    assert a["text"] == SVG.decode()[:50]
    assert a["next_start"] == 50
    b = xmlinspect.text(SVG, start=a["next_start"], length=10**6)
    assert len(b["text"]) == xmlinspect.TEXT_MAX or b["next_start"] is None
    assert xmlinspect.text(b"<a/>", start=99)["text"] == ""


def test_validate_names_the_position_and_refuses_entity_tricks():
    assert xmlinspect.validate(SVG)["well_formed"] is True
    bad = xmlinspect.validate(b"<svg>\n<rect width=1/>\n</svg>")
    assert bad["well_formed"] is False
    assert "line 2" in bad["error"]
    with pytest.raises(xmlinspect.XmlProblem, match="DOCTYPE"):
        xmlinspect.summary(b'<!DOCTYPE x [<!ENTITY a "b">]><x/>')
    with pytest.raises(xmlinspect.XmlProblem, match="the most"):
        xmlinspect.summary(b"<a>" + b"x" * xmlinspect.MAX_XML_BYTES + b"</a>")


@pytest.fixture
def ctx(db_session: Session, tmp_path: Path) -> ToolContext:
    spec = engine.RunSpec(
        template_name="t",
        system_prompt="s",
        model="m",
        initial_user_message="u",
        budgets=engine.RunBudgets(max_turns=2),
    )
    run = engine.create_run(db_session, spec)
    return ToolContext(session=db_session, run_id=run.id, artifact_root=tmp_path)


def _store(ctx: ToolContext, data: bytes, media: str) -> str:
    ref = artifacts.store_bytes(
        ctx.session, data, kind="t", media_type=media, produced_by_run_id=ctx.run_id, root=ctx.artifact_root
    )
    return f"artifact://{ref.sha256}"


def test_the_tool_answers_each_mode_and_previews_an_svg_as_an_image(ctx: ToolContext):
    tool = builtins.make_inspect_xml_tool()
    ref = _store(ctx, SVG, "image/svg+xml")
    for mode in ("summary", "structure", "text", "validate"):
        got = tool.handler(ctx, {"id": ref, "mode": mode})
        assert not got.is_error, got.text
        assert json.loads(got.text)["mode"] == mode
    preview = tool.handler(ctx, {"id": ref, "mode": "preview"})
    assert not preview.is_error, preview.text
    assert preview.image_refs == [preview.artifacts[0].sha256]
    assert preview.artifacts[0].media_type == "image/png"
    assert json.loads(preview.text)["size"] == [120, 80]


def test_the_tool_refuses_what_it_cannot_do_and_says_so(ctx: ToolContext):
    tool = builtins.make_inspect_xml_tool()
    assert tool.handler(ctx, {"id": "artifact://" + "0" * 64}).is_error
    assert "mode must be" in tool.handler(ctx, {"id": "x", "mode": "zoom"}).text
    png = _store(ctx, b"\x89PNG\r\n\x1a\n", "image/png")
    assert "InspectImage" in tool.handler(ctx, {"id": png}).text
    other = _store(ctx, b"<note><to>x</to></note>", "text/xml")
    assert "only SVG renders" in tool.handler(ctx, {"id": other, "mode": "preview"}).text
    assert tool.handler(ctx, {"id": other, "mode": "summary"}).is_error is False
    broken = _store(ctx, b"<a><b></a>", "text/xml")
    assert "line 1" in tool.handler(ctx, {"id": broken, "mode": "summary"}).text


def test_the_artifact_stub_points_xml_at_inspect_xml(ctx: ToolContext):
    ref = artifacts.get_meta(ctx.session, _store(ctx, SVG, "image/svg+xml").removeprefix("artifact://"))
    stub = artifacts.format_stub(ref, "")
    assert "InspectXml" in stub
    assert "InspectImage" not in stub
    assert "InspectXml" in {t.name for t in builtins.keel_builtin_tools()}


XSD = (
    b'<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema"><xs:element name="a"><xs:complexType><xs:sequence>'
    b'<xs:element name="b" type="xs:int" maxOccurs="unbounded"/></xs:sequence></xs:complexType></xs:element></xs:schema>'
)


def test_validate_against_a_schema_lists_the_violations_with_their_paths():
    ok = xmlinspect.validate(b"<a><b>1</b><b>2</b></a>", XSD)
    assert ok["conforms"] is True
    assert ok["errors"] == []
    bad = xmlinspect.validate(b"<a><b>1</b><b>x</b><c/></a>", XSD)
    assert bad["conforms"] is False
    assert bad["violations"] == 2
    assert {e["path"] for e in bad["errors"]} == {"/a/b[2]", "/a"}
    assert xmlinspect.validate(b"<a/>")["schema"].startswith("not checked")


def test_a_schema_import_is_blocked_not_fetched_and_a_non_schema_is_refused():
    imp = b'<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema"><xs:import namespace="urn:x" schemaLocation="http://example.invalid/x.xsd"/></xs:schema>'
    with pytest.warns(Warning, match="block access"):  # the import is blocked, never fetched
        got = xmlinspect.validate(b"<a/>", imp)
    assert got["conforms"] is False
    with pytest.raises(xmlinspect.XmlProblem, match="cannot be used"):
        xmlinspect.validate(b"<a/>", b"<a/>")
    with pytest.raises(xmlinspect.XmlProblem, match="DOCTYPE"):
        xmlinspect.validate(b"<a/>", b'<!DOCTYPE x [<!ENTITY a "b">]><x/>')


def test_the_tool_takes_a_schema_artifact(ctx: ToolContext):
    tool = builtins.make_inspect_xml_tool()
    data = _store(ctx, b"<a><b>x</b></a>", "application/xml")
    xsd = _store(ctx, XSD, "application/xml")
    got = json.loads(tool.handler(ctx, {"id": data, "mode": "validate", "schema": xsd}).text)
    assert got["conforms"] is False
    assert tool.handler(ctx, {"id": data, "mode": "validate", "schema": "artifact://" + "0" * 64}).is_error
