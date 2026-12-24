"""The art director and CLIP beside the judge (`diagrams/critic.py`)."""

import json
from types import SimpleNamespace
from typing import Any, cast

import pytest
from strata_python.clients import models as strata
from strata_python.svg import render

from strataagent import llm
from strataagent.authoring.kind import ReaderContext
from strataagent.authoring.kinds import diagram_svg
from strataagent.diagrams import critic, looks
from strataagent.diagrams.brief import DiagramBrief


def brief() -> DiagramBrief:
    return DiagramBrief.model_validate(
        {"title": "teapot", "look": "child-vivid", "elements": [{"id": "body", "what": "a round body"}],
         "overview": "A red teapot", "width": 64, "height": 64, "requirements": ["a teapot"]}
    )  # fmt: skip


class Says:
    def __init__(self, text: str) -> None:
        self.text = text
        self.asked: list[llm.LlmRequest] = []

    def complete(self, req: llm.LlmRequest) -> llm.LlmResponse:
        self.asked.append(req)
        return llm.LlmResponse(text=self.text)


def test_the_art_director_is_asked_adversarially_about_the_picture_and_the_look():
    points = {"points": [{"severity": "major", "fix": "thicken the spout"}, {"severity": "odd", "fix": "x"}, {}]}
    client = Says(f"Here:\n{json.dumps(points)}")
    look = looks.resolve("child-vivid")
    got = critic.criticise(cast(llm.LlmClient, client), brief(), look, b"png", 0)
    assert got == [{"severity": "major", "fix": "thicken the spout"}, {"severity": "minor", "fix": "x"}]
    text = client.asked[0].messages[0]["content"][0]["text"]
    for phrase in ("wrong or unrealistic", "improve it", "look more like this style", "teapot", look.summary):
        assert phrase in text


@pytest.mark.parametrize("answer", ["", "no json", "{not json}"])
def test_an_unusable_answer_is_no_advice(answer: str):
    assert critic.parse(answer) == []


def test_clip_scores_each_picture_against_the_subject_and_is_skipped_when_it_cannot_be_had(
    monkeypatch: pytest.MonkeyPatch,
):
    def answer(*args: Any, **kwargs: Any) -> dict[str, Any]:
        return {"images": [[1.0, 0.0], [0.0, 1.0]], "texts": [[1.0, 0.0]], "dim": 2}

    monkeypatch.setattr(strata, "run", answer)
    assert critic.clip_score(brief(), [b"a", b"b"]) == [1.0, 0.0]

    def down(*args: Any, **kwargs: Any) -> dict[str, Any]:
        raise strata.Unavailable("strata-models is not reachable")

    monkeypatch.setattr(strata, "run", down)
    assert critic.clip_score(brief(), [b"a"]) == []


@pytest.mark.parametrize(("judged", "severity", "hold"), [(1, "major", True), (9, "major", False), (1, "minor", False)])
def test_a_major_point_holds_done_for_the_first_judgements_only(
    monkeypatch: pytest.MonkeyPatch, judged: int, severity: str, hold: bool
):
    events = [SimpleNamespace(kind="tool_call", seq=i, payload_json='{"name": "judge"}') for i in range(judged)]

    def scalars(_query: Any) -> list[SimpleNamespace]:
        return events

    def says(*_args: Any) -> list[dict[str, str]]:
        return [{"severity": severity, "fix": "thicken"}]

    def scores(*_args: Any) -> list[float]:
        return [0.4, 0.3]

    session = SimpleNamespace(scalars=scalars, commit=lambda: None)
    rc = ReaderContext(tool=SimpleNamespace(session=session, run_id=1), client=object())
    monkeypatch.setattr(critic, "criticise", says)
    monkeypatch.setattr(critic, "clip_score", scores)
    monkeypatch.setattr(critic, "shape_wrong", lambda *_args: "")  # type: ignore[misc]
    got = diagram_svg._advice(brief(), rc, "- body", [], b"now", b"before", "m")  # pyright: ignore[reportPrivateUsage]
    assert got["hold"] is hold
    passed, why = diagram_svg.judge_passes({"verdict": "better", **got})
    assert passed
    assert why == [
        f"art director, {severity}: thicken",
        "CLIP likeness to the subject: 0.4 (the approved drawing before: 0.3)",
    ]


def test_a_part_drawn_apart_from_the_rest_is_named():
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100">'
        '<rect x="40" y="40" width="50" height="50" fill="#000000"/>'
        '<circle cx="15" cy="15" r="10" fill="#000000"/></svg>'
    )
    boxes = {"body": (40.0, 40.0, 90.0, 90.0), "head": (5.0, 5.0, 25.0, 25.0)}

    def look_at(picture: str) -> list[str]:
        on = [
            render.render_svg_to_png(picture, width=100, height=100, background=ground)
            for ground in ("#ffffff", "#000000")
        ]
        return critic.loose_parts(on[0], on[1], boxes, 100)

    assert look_at(svg) == ["head"]
    assert look_at(svg.replace('cx="15" cy="15"', 'cx="42" cy="42"')) == []


def test_loose_parts_are_looked_for_only_under_a_look_with_an_art_director():
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64">'
        '<rect data-bg="1" width="64" height="64" fill="#fafcfe"/>'
        '<circle cx="40" cy="40" r="20"/><circle cx="8" cy="8" r="6"/></svg>'
    )
    report = cast(Any, SimpleNamespace(boxes={"knob": (2, 2, 14, 14)}))
    assert diagram_svg._loose(brief(), svg, report, []) == ["knob"]  # pyright: ignore[reportPrivateUsage]
    assert diagram_svg._loose(brief().model_copy(update={"look": None}), svg, report, []) == []  # pyright: ignore[reportPrivateUsage]


def test_the_last_art_director_points_are_read_back_from_the_ledger():
    def result(seq: int, text: str) -> Any:
        return SimpleNamespace(seq=seq, kind="tool_result", payload_json=json.dumps({"text": text}))

    ledger = [
        result(1, json.dumps({"problems": ["art director, major: join the lid", "worst: lid"]})),
        result(2, "not json"),
        result(3, json.dumps({"problems": ["worst: spout"]})),
        SimpleNamespace(seq=4, kind="tool_call", payload_json="{}"),
    ]
    assert diagram_svg._asked(cast(Any, ledger)) == ("art director, major: join the lid",)  # pyright: ignore[reportPrivateUsage]
    assert diagram_svg._asked([]) == ()  # pyright: ignore[reportPrivateUsage]


def test_an_art_director_that_cannot_be_asked_and_a_short_clip_answer_say_nothing(monkeypatch: pytest.MonkeyPatch):
    class Down:
        def complete(self, req: llm.LlmRequest) -> llm.LlmResponse:
            raise llm.LlmError("busy")

    look = looks.resolve("child-vivid")
    assert critic.criticise(cast(llm.LlmClient, Down()), brief(), look, b"png", 1) == []
    monkeypatch.setattr(strata, "run", lambda *a, **k: {"images": [], "texts": [], "dim": 2})  # type: ignore[misc]
    assert critic.clip_score(brief(), [b"a"]) == []


@pytest.mark.parametrize(
    ("answer", "fix"),
    [
        ('{"shape_wrong": true, "fix": "raise the saddle"}', "raise the saddle"),
        ('{"shape_wrong": false, "fix": "nothing"}', ""),
        ("no json", ""),
    ],
)
def test_fresh_eyes_say_what_to_change_only_when_the_shape_is_wrong(answer: str, fix: str):
    client = Says(answer)
    assert critic.shape_wrong(cast(llm.LlmClient, client), brief(), b"png", "m", 1) == fix
    assert client.asked[0].model == "m"
