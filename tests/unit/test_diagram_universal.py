"""Unit tests for the universal checks: hard failures versus graduated soft findings."""

from diagram_support import FONT, make_brief

from strataagent.diagrams import checks, svgsource, universal

NS = 'xmlns="http://www.w3.org/2000/svg"'
BRIEF = make_brief(
    palette={"ground": "#e8f0d8", "barn": "#b04030", "hen": "#f0e0c0", "ink": "#202020", "white": "#ffffff"},
    background="#e8f0d8",
    width=300,
    height=160,
)


def _doc(body: str) -> str:
    return (
        f'<svg {NS} width="300" height="160" viewBox="0 0 300 160">'
        '<rect id="bg" x="0" y="0" width="300" height="160" fill="#e8f0d8"/>'
        '<rect id="barn" x="170" y="40" width="100" height="90" fill="#b04030"/>'
        '<circle id="hen" cx="60" cy="100" r="30" fill="#f0e0c0"/>' + body + "</svg>"
    )


def _report(body: str) -> checks.CheckReport:
    return svgsource.check_source(_doc(body), BRIEF, [FONT])


def _ids(rep: checks.CheckReport, severity: str) -> set[str]:
    return {f.id for f in rep.findings if f.severity == severity}


GOOD = (
    '<text id="t1" x="40" y="60" font-size="16" font-family="Silkscreen" fill="#202020">hen</text>'
    '<text id="t2" x="190" y="30" font-size="16" font-family="Silkscreen" fill="#202020">barn</text>'
)


def test_a_clean_picture_has_no_hard_findings_and_a_high_quality():
    rep = _report(GOOD)
    assert not _ids(rep, "hard")
    assert universal.quality(rep.findings) > 0.6


def test_text_hidden_under_a_later_shape_is_hard_and_says_how_to_fix_it():
    rep = _report(
        '<text id="t1" x="190" y="90" font-size="16" font-family="Silkscreen" fill="#ffffff">barn</text>'
        '<rect id="cover" x="180" y="70" width="90" height="40" fill="#b04030"/>'
    )
    assert "text-hidden" in _ids(rep, "hard")
    assert any("draw the label after" in p for p in rep.problems)
    assert not rep.ok


def test_text_you_cannot_read_against_its_backdrop_is_hard_and_a_middling_contrast_is_soft():
    hard = _report('<text id="t1" x="190" y="90" font-size="16" font-family="Silkscreen" fill="#b84436">barn</text>')
    assert "contrast" in _ids(hard, "hard")
    soft = _report('<text id="t1" x="190" y="90" font-size="16" font-family="Silkscreen" fill="#e0a090">barn</text>')
    assert "contrast" in _ids(soft, "soft")
    assert "contrast" not in _ids(soft, "hard")
    first = next(f for f in soft.findings if f.id == "contrast")
    assert 0 < first.penalty < 1


def test_tiny_text_is_hard_and_smallish_text_is_a_graded_soft_finding():
    tiny = _report('<text id="t1" x="40" y="60" font-size="6" font-family="Silkscreen" fill="#202020">hen</text>')
    assert "text-too-small" in _ids(tiny, "hard")
    smallish = _report('<text id="t1" x="40" y="60" font-size="10" font-family="Silkscreen" fill="#202020">hen</text>')
    assert "text-small" in _ids(smallish, "soft")
    assert "text-too-small" not in _ids(smallish, "hard")


def test_labels_closer_than_a_few_pixels_are_a_soft_crowding_finding():
    rep = _report(
        '<text id="t1" x="40" y="60" font-size="16" font-family="Silkscreen" fill="#202020">hen</text>'
        '<text id="t2" x="40" y="72" font-size="16" font-family="Silkscreen" fill="#202020">barn</text>'
    )
    assert "text-layout" not in _ids(rep, "hard")
    assert "text-crowded" in _ids(rep, "soft")


def test_crossing_leader_lines_are_soft_and_a_shared_end_is_not_a_crossing():
    crossing = _report(
        GOOD + '<line id="l1" x1="10" y1="10" x2="100" y2="150" stroke="#202020"/>'
        '<line id="l2" x1="100" y1="10" x2="10" y2="150" stroke="#202020"/>'
    )
    assert "lines-cross" in _ids(crossing, "soft")
    joined = _report(
        GOOD + '<line id="l1" x1="10" y1="10" x2="100" y2="150" stroke="#202020"/>'
        '<line id="l2" x1="10" y1="10" x2="60" y2="150" stroke="#202020"/>'
    )
    assert "lines-cross" not in _ids(joined, "soft")


def test_quality_falls_with_soft_penalties_and_a_hard_failure_caps_it():
    soft = [checks.Finding(id="a", severity="soft", message="x", penalty=0.4)]
    more = [*soft, checks.Finding(id="b", severity="soft", message="y", penalty=0.4)]
    assert universal.quality([]) == 1.0
    assert universal.quality(more) < universal.quality(soft) < 1.0
    hard = [*soft, checks.Finding(id="c", severity="hard", message="z")]
    assert universal.quality(hard) <= 0.5


def test_feedback_lists_hard_first_and_the_biggest_soft_penalties_first():
    found = [
        checks.Finding(id="a", severity="soft", message="small thing", penalty=0.1),
        checks.Finding(id="b", severity="soft", message="big thing", penalty=0.8),
        checks.Finding(id="c", severity="hard", message="broken"),
    ]
    out = universal.feedback(found, limit=1)
    assert out["fix_first"] == ["broken"]
    assert out["improve"] == ["[0.8] big thing"]
    assert out["improve_more"] == 1


def test_five_text_sizes_are_a_soft_finding_and_a_picture_that_cannot_render_has_none():
    sizes = "".join(
        f'<text id="t{i}" x="{15 + 55 * i}" y="120" font-size="{12 + 5 * i}" font-family="Silkscreen" fill="#202020">hen</text>'
        for i in range(5)
    )
    assert "text-sizes" in _ids(_report(sizes), "soft")
    assert universal._frame_findings("not svg", BRIEF, [FONT]) == []  # pyright: ignore[reportPrivateUsage]


def test_a_small_cross_mark_drawn_as_two_lines_is_not_a_crossing_but_long_or_off_centre_lines_are():
    mark = _report(
        GOOD + '<line id="m1" x1="70" y1="70" x2="86" y2="86" stroke="#202020"/>'
        '<line id="m2" x1="86" y1="70" x2="70" y2="86" stroke="#202020"/>'
    )
    assert "lines-cross" not in _ids(mark, "soft")
    off_centre = _report(  # one line meets the other near its end: a line wandering over another
        GOOD + '<line id="l1" x1="70" y1="70" x2="86" y2="86" stroke="#202020"/>'
        '<line id="l2" x1="84" y1="70" x2="72" y2="82" stroke="#202020"/>'
        '<line id="l3" x1="70" y1="80" x2="88" y2="68" stroke="#202020"/>'
    )
    assert "lines-cross" in _ids(off_centre, "soft")


def test_canvas_width_reads_the_view_box_or_the_width_and_zero_when_neither():
    def root(attrs: str):
        return universal.ET.fromstring(f"<svg xmlns='http://www.w3.org/2000/svg' {attrs}/>")

    assert universal._canvas_width(root('viewBox="0 0 320 200"')) == 320.0  # pyright: ignore[reportPrivateUsage]
    assert universal._canvas_width(root('width="150px"')) == 150.0  # pyright: ignore[reportPrivateUsage]
    assert universal._canvas_width(root("")) == 0.0  # pyright: ignore[reportPrivateUsage]
    assert universal._canvas_width(root('width="wide"')) == 0.0  # pyright: ignore[reportPrivateUsage]
