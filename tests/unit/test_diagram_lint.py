"""Unit tests for linting and auto-fixing the SVG an author writes."""

import re
from xml.etree import ElementTree as ET

import pytest
from diagram_support import FONT, make_brief

from strataagent.diagrams import lint, svgsource

NS = 'xmlns="http://www.w3.org/2000/svg"'
BRIEF = make_brief()


def test_autofix_strips_the_fence_text_declaration_and_adds_xmlns():
    text = 'Here you go:\n```svg\n<?xml version="1.0"?>\n<svg><rect width="1" height="1" fill="#000000"/></svg>\n```'
    out, fixes = lint.autofix(text)
    assert out.startswith(f"<svg {NS}")
    assert out.endswith("</svg>")
    assert any("code fence" in f for f in fixes)
    assert len(fixes) == 2
    ET.fromstring(out)  # noqa: S314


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
    root = ET.fromstring(f"<svg {NS}>{body}</svg>")  # noqa: S314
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


# --- code mode: every runner behind the interface gives the same answers ---

RUNNERS = ["monty", "subprocess"]


def _runner(name: str):
    from strataagent.diagrams import script

    r = script.RUNNERS[name]
    if not r.available():
        pytest.skip(f"the {name} runner cannot run here")
    return r


@pytest.mark.parametrize("name", RUNNERS)
def test_a_script_runs_sandboxed_and_prints_parts(name: str):
    r = _runner(name)
    ok = r.run("emit(g('fence', *row(3, 10, 50, 20, lambda x, y, i: rect(x, y, 8, 40, fill='#aa8844'))))")
    assert ok.ok, ok.error
    assert ok.output.count("<rect") == 3
    assert r.run("emit(g('a'))").digest == r.run("emit(g('a'))").digest


def test_both_runners_print_the_same_text():
    code = "emit(g('s', star(50, 50, 20, 8, fill='#ffffff'), *ring(5, 50, 50, 30, lambda x, y, a, i: circle(x, y, 3, fill=mix('#000000', '#ffffff', i / 4)))))"
    a, b = (_runner(n).run(code) for n in RUNNERS)
    assert a.ok, a.error
    assert b.ok, b.error
    assert a.output == b.output


@pytest.mark.parametrize("name", RUNNERS)
@pytest.mark.parametrize(
    ("code", "match"),
    [
        ("1/0", "ZeroDivisionError"),
        ("while True: pass", "(time|Timeout)"),
        ("import socket; socket.create_connection(('1.1.1.1', 80), 2)", "Error"),
        ("print(open('/etc/passwd').read()[:5])", "Error"),
        ("x = [0] * (10**9)", "(MemoryError|memory)"),
        ("print('x' * 1_000_000)", "the most is"),
    ],
)
def test_a_script_that_misbehaves_is_stopped_and_says_why(name: str, code: str, match: str):
    got = _runner(name).run(code)
    assert not got.ok
    assert re.search(match, got.error), got.error


def test_the_configured_runner_is_used_and_none_available_refuses(monkeypatch: pytest.MonkeyPatch):
    from strataagent import settings
    from strataagent.diagrams import script

    monkeypatch.setattr(settings, "diagram_script_runner", lambda: "subprocess")
    got = script.runner()
    assert got is None or got.name == "subprocess"
    monkeypatch.setattr(settings, "diagram_script_runner", lambda: "nonesuch")
    assert script.runner() is None
    assert script.run_script("emit(g('a'))").ok is False
