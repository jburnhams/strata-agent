"""Unit tests for linting and auto-fixing the SVG an author writes."""

import pytest
from diagram_support import FONT, make_brief

from strataagent import sandbox
from strataagent.diagrams import lint, script, svgsource

NS = 'xmlns="http://www.w3.org/2000/svg"'
BRIEF = make_brief()


def test_autofix_strips_the_fence_text_declaration_and_adds_xmlns():
    text = 'Here you go:\n```svg\n<?xml version="1.0"?>\n<svg><rect width="1" height="1" fill="#000000"/></svg>\n```'
    out, fixes = lint.autofix(text)
    assert out.startswith(f"<svg {NS}")
    assert out.endswith("</svg>")
    assert any("code fence" in f for f in fixes)
    assert len(fixes) == 2
    svgsource.parse(out)


def test_autofix_escapes_a_bare_ampersand_but_not_an_entity():
    out, fixes = lint.autofix(f"<svg {NS}><text>a & b &amp; c</text></svg>")
    assert "a &amp; b &amp; c" in out
    assert fixes == ["escaped a bare & as &amp;"]


def test_autofix_leaves_a_clean_document_alone():
    clean = f"<svg {NS}/>"
    assert lint.autofix(clean) == (clean, [])


def test_a_parse_error_names_line_column_and_shows_the_line():
    with pytest.raises(ValueError, match=r"line 2, column \d+") as e:
        svgsource.parse(f"<svg {NS}>\n<rect width=1/>\n</svg>")
    assert "^" in str(e.value)


@pytest.mark.parametrize(
    ("d", "expect"),
    [
        ("M0 0 L10 10 Z", None),
        ("M0,0 C1 2 3 4 5 6 7 8 9 10 11 12", None),
        ("L0 0", "must start with M"),
        ("M0 0 L10", "takes 2 numbers"),
        ("M0 0 X5 5", "not a path command"),
        ("M0 0 A5 5 0 2 1 9 9", "flag"),
        ("", "empty"),
        ("M0 0 Z 5", "takes no numbers"),
    ],
)
def test_path_problem(d: str, expect: str | None):
    got = lint.path_problem(d)
    assert (got is None) if expect is None else (expect in (got or ""))


def _lint(body: str) -> list[str]:
    root = svgsource.parse(f"<svg {NS}>{body}</svg>")
    return lint.lint(root, BRIEF)


@pytest.mark.parametrize(
    ("body", "match"),
    [
        ('<rect id="a" width="0" height="5" fill="#000000"/>', "needs width and height"),
        ('<circle id="a" cx="5" cy="5" fill="#000000"/>', "needs r"),
        ('<path id="a" d="M0 0 L5" fill="#000000"/>', "will not draw"),
        ('<polygon id="a" points="1,2 3" fill="#000000"/>', "pairs"),
        ('<text id="a" font-size="14">x</text>', "needs x and y"),
        ('<text id="a" x="1" y="9" font-size="6">x</text>', "too small"),
        ('<use id="a" href="#nowhere"/>', "not an id"),
        ('<g id="a"/>', "empty group"),
        ('<rect id="a" width="5" height="5"/>', "painted black"),
        ('<rect id="a" width="5" height="5" fill="url(#g)"/>', "#g"),
        ('<rect id="a" x="900" y="0" width="5" height="5" fill="#000000"/>', "outside"),
    ],
)
def test_lint_warnings(body: str, match: str):
    assert any(match in w for w in _lint(body)), _lint(body)


def test_lint_is_quiet_on_good_shapes():
    assert _lint('<rect id="a" width="5" height="5" fill="#000000"/><g fill="#000000"><circle r="3"/></g>') == []


def test_contrast_ratio():
    assert lint.contrast("#000000", "#ffffff") == pytest.approx(21)
    assert lint.contrast("#777777", "#7a7a7a") < 1.1


def test_layout_lints_flag_overlap_and_edges_as_problems_and_contrast_as_warning():
    boxes = [
        ("a", (10.0, 10.0, 60.0, 30.0), "#202020"),
        ("b", (40.0, 20.0, 90.0, 40.0), "#202020"),
        ("c", (0.0, 50.0, 40.0, 70.0), "#202020"),
        ("d", (100.0, 100.0, 140.0, 120.0), BRIEF.background),
    ]
    problems, warnings = lint.layout_lints(boxes, BRIEF)
    assert any("a and b overlap" in p for p in problems)
    assert any(p.startswith("c ") and "edge" in p for p in problems)
    assert any(w.startswith("d:") for w in warnings)


def test_a_label_over_another_label_blocks_the_check_on_the_real_render():
    svg = (
        f"<svg {NS}>"
        '<rect id="barn" x="170" y="40" width="100" height="80" fill="#b04030"/>'
        '<rect id="hen" x="40" y="80" width="40" height="40" fill="#f0e0c0"/>'
        '<text id="hen_label" x="40" y="140" font-size="14" fill="#202020">hen</text>'
        '<text id="barn_label" x="42" y="141" font-size="14" fill="#202020">barn</text></svg>'
    )
    text, _ = svgsource.normalise(svg, BRIEF)
    rep = svgsource.check_source(text, BRIEF, [FONT])
    assert any("overlap" in p for p in rep.problems), rep.problems


def test_measure_text_and_grid():
    box = svgsource.measure_text("hen", 14, BRIEF, [FONT])
    assert box is not None
    assert box[2] > 10
    assert box[3] > 5
    grid = svgsource.with_grid(svgsource.empty_source(BRIEF), BRIEF)
    assert 'data-grid="1"' in grid


# --- code mode: the diagram kit, on every runner ---


@pytest.mark.parametrize("name", ["monty", "subprocess"])
def test_the_diagram_kit_emits_parts_on_every_runner(name: str):
    r = sandbox.RUNNERS[name]
    if not r.available():
        pytest.skip(f"the {name} runner cannot run here")
    s = r.open(script.KIT)
    ok = s.feed(
        "def post(x, y, i):\n    return rect(x, y, 8, 40, fill='#aa8844')\nprint('debug')\nemit(g('fence', *row(3, 10, 50, 20, post)))"
    )
    assert ok.ok, ok.error
    parts, printed = script.split_output(ok.output)
    assert len(parts) == 1
    assert parts[0].count("<rect") == 3
    assert printed == "debug"
    assert s.feed("post(0, 0, 0)").value.startswith("'<rect")
    s.close()


def test_both_runners_emit_the_same_text_for_the_kit():
    code = "emit(g('s', star(50, 50, 20, 8, fill='#ffffff'), *ring(5, 50, 50, 30, lambda x, y, a, i: circle(x, y, 3, fill=mix('#000000', '#ffffff', i / 4)))))"
    got = [sandbox.RUNNERS[n] for n in ("monty", "subprocess")]
    if not all(r.available() for r in got):
        pytest.skip("both runners are needed")
    outs: list[str] = []
    for r in got:
        s = r.open(script.KIT)
        outs.append(s.feed(code).output)
        s.close()
    assert outs[0] == outs[1]
    assert outs[0].startswith(script.MARK)


def test_lint_reads_odd_numbers_shapes_and_short_colours():
    brief = make_brief()
    root = svgsource.parse(
        '<svg xmlns="http://www.w3.org/2000/svg"><rect id="a" width="nan" height="3"/><ellipse id="e" rx="0" ry="2"/>'
        '<circle id="c" r="0"/><line id="ln" x1="0" y1="0" x2="inf" y2="1"/></svg>'
    )
    out = "\n".join(lint.lint(root, brief))
    assert "holds a non-number" in out
    assert "an ellipse needs rx and ry" in out
    assert "a circle needs r above 0" in out
    assert lint.path_problem("M 1 2 #") is not None
    assert lint.contrast("#fff", "#000") > 20
    fixed, notes = lint.autofix('<?xml version="1.0"?><svg xmlns="http://www.w3.org/2000/svg"/>')
    assert "removed the XML declaration" in notes
    assert not fixed.startswith("<?xml")


def test_universal_checks_cover_lines_hidden_text_sizes_and_failed_renders():
    from strataagent.diagrams import universal

    brief = make_brief(width=300, height=160)
    crossing = svgsource.parse(
        '<svg xmlns="http://www.w3.org/2000/svg"><line id="l1" x1="0" y1="0" x2="100" y2="100"/>'
        '<line id="l2" x1="0" y1="100" x2="100" y2="0"/><line id="bad" x1="a" y1="0" x2="1" y2="1"/></svg>'
    )
    assert [f.id for f in universal._line_crossings(crossing)] == ["lines-cross"]  # pyright: ignore[reportPrivateUsage]
    many = svgsource.parse(
        '<svg xmlns="http://www.w3.org/2000/svg">' + '<line x1="0" y1="0" x2="1" y2="1"/>' * 81 + "</svg>"
    )
    assert universal._line_crossings(many) == []  # pyright: ignore[reportPrivateUsage]
    assert universal._backdrop_contrast("red", [0, 0, 0]) is None  # pyright: ignore[reportPrivateUsage]
    assert universal._frame_findings("not svg", brief, [FONT]) == []  # pyright: ignore[reportPrivateUsage]
