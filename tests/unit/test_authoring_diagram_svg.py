"""The Diagram (SVG) kind: the diagram task's code checks and pairwise judge as a keep-revert kind, the brief's own
requirements as the criteria, and the author shown its picture after every change."""

from typing import Any

import pytest
from diagram_support import make_brief

from strataagent.authoring.kind import KINDS, ReaderContext
from strataagent.authoring.kinds import diagram_svg as dk
from strataagent.redraw.judge import JudgeFailed, Judgement

NS = 'xmlns="http://www.w3.org/2000/svg"'
GOOD = (
    f"<svg {NS}>"
    '<rect id="barn" x="170" y="40" width="100" height="80" fill="#b04030"/>'
    '<g id="hen"><rect x="40" y="80" width="40" height="40" fill="#f0e0c0"/></g>'
    '<text id="hen_label" x="40" y="140" font-size="14" fill="#202020">hen</text>'
    '<text id="barn_label" x="190" y="140" font-size="14" fill="#202020">barn</text>'
    "</svg>"
)
BRIEF: dict[str, Any] = make_brief(font_family="Instrument Sans").model_dump()


def test_the_kind_is_keep_revert_with_the_briefs_requirements_as_its_criteria():
    kind = KINDS["diagram_svg"]
    assert kind.mode == "keep_revert"
    assert kind.criteria_of(BRIEF) == ["The hen is smaller than the barn", "Both are labelled"]
    assert kind.render is dk.render_png
    assert [r.name for r in kind.readers] == ["judge"]
    assert kind.readers[0].wants_context
    assert dk.default_models().keys() == {"author", "judge"}


def test_a_good_document_has_no_code_problem_and_a_missing_element_or_bad_document_has():
    assert dk.code_checks(BRIEF, {"svg": GOOD}) == []
    thin = {"svg": f'<svg {NS}><rect id="barn" x="170" y="40" width="100" height="80" fill="#b04030"/></svg>'}
    assert any("hen" in m for _, m in dk.code_checks(BRIEF, thin))
    assert dk.code_checks(BRIEF, {"svg": "<svg"})
    scripted = {"svg": f"<svg {NS}><script>1</script></svg>"}
    assert dk.code_checks(BRIEF, scripted)


def test_the_artifact_is_the_document_and_a_patch_is_exact_replacements():
    assert dk.shape_problems({"svg": GOOD}) == []
    assert dk.shape_problems({"svg": " "})
    assert dk.shape_problems("x")
    new, errs = dk.apply_patch(BRIEF, {"svg": GOOD}, {"edits": [{"old": ">hen<", "new": ">hens<"}]})
    assert errs == []
    assert ">hens<" in new["svg"]
    same, errs = dk.apply_patch(BRIEF, {"svg": GOOD}, {"edits": [{"old": "not there", "new": "x"}]})
    assert same == {"svg": GOOD}
    assert errs
    assert dk.apply_patch(BRIEF, {"svg": GOOD}, {})[1]


def test_the_author_is_shown_the_render_as_a_png():
    data, media = dk.render_png(BRIEF, {"svg": GOOD})
    assert media == "image/png"
    assert data[:4] == b"\x89PNG"


def test_the_judge_reader_asks_the_reviewing_judge_and_a_broken_position_reverts_without_asking(
    monkeypatch: pytest.MonkeyPatch,
):
    asked: list[Any] = []

    def fake(_ctx: Any, **kw: Any) -> Judgement:
        asked.append(kw)
        return Judgement(
            verdict="better", done="yes", worst_part="none", reason="ok", citation="rubric line", ungrounded="too small"
        )

    monkeypatch.setattr(dk.review, "review_step", fake)
    rc = ReaderContext(tool=object(), client=object())
    got = dk.judge_reader(BRIEF, {"svg": GOOD}, "m", None, rc)
    assert got["verdict"] == "better"
    assert got["done"] == "yes"
    assert dk.judge_passes(got)[0] is True
    assert dk.judge_done(got)
    assert asked[0]["brief"].title == BRIEF["title"]
    assert asked[0]["approved"] != asked[0]["candidate"]  # the blank drawing against the first draft
    assert asked[0]["approved_report"] is not asked[0]["candidate_report"]
    assert asked[0]["candidate_report"].relations  # the candidate's own measurements, not the approved drawing's
    assert got["citation"] == "rubric line"
    assert got["ignored_complaint"] == "too small"
    assert any("set aside" in w for w in dk.judge_passes(got)[1])
    # the hen moves to the right of the barn: a position the approved drawing had right now fails, so no judge is asked
    moved = GOOD.replace('x="40" y="80"', 'x="290" y="80"')
    asked.clear()
    got = dk.judge_reader(BRIEF, {"svg": moved}, "m", {"svg": GOOD}, rc)
    assert got["verdict"] == "reverted"
    assert asked == []
    ok, why = dk.judge_passes(got)
    assert not ok
    assert why


def test_a_judge_that_cannot_run_is_an_error_not_a_verdict(monkeypatch: pytest.MonkeyPatch):
    def boom(_ctx: Any, **_kw: Any) -> Judgement:
        raise JudgeFailed("no answer")

    monkeypatch.setattr(dk.review, "review_step", boom)
    with pytest.raises(RuntimeError, match="could not run"):
        dk.judge_reader(BRIEF, {"svg": GOOD}, "m", None, ReaderContext(tool=object(), client=object()))
    same = {"verdict": "same", "done": "no", "reason": "r", "worst_part": "w", "worst_element": ""}
    assert dk.judge_passes(same)[0] is False
