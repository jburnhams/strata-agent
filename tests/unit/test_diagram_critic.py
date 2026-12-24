"""The art director and CLIP beside the judge (`diagrams/critic.py`)."""

import io
import json
import urllib.error
import urllib.request
from types import SimpleNamespace
from typing import Any, cast

import pytest
from strata_python.clients import models as strata
from strata_python.svg import render

from strataagent import db, llm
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


class Agent:
    """A scripted art director: looks a reference up, then completes with `answer`."""

    def __init__(self, answer: str) -> None:
        self.answer = answer
        self.asked: list[llm.LlmRequest] = []

    def complete(self, req: llm.LlmRequest) -> llm.LlmResponse:
        self.asked.append(req)
        call = (
            llm.LlmToolCall(id="a1", name="ReferencePicture", arguments={"name": "teapot"})
            if len(self.asked) == 1
            else llm.LlmToolCall(id="a2", name="Complete", arguments={"status": "done", "summary": self.answer})
        )
        return llm.LlmResponse(tool_calls=[call])


class Served(io.BytesIO):
    def __init__(self, data: bytes, sha: str = "other") -> None:
        super().__init__(data)
        self.headers = {"X-Etch-Sha256": sha}


def test_the_art_director_compares_with_a_reference_and_gives_a_verdict(monkeypatch: pytest.MonkeyPatch, db_env: str):
    png = render.render_svg_to_png('<svg xmlns="http://www.w3.org/2000/svg" width="8" height="8"/>', width=8, height=8)
    urls: list[str] = []

    def urlopen(url: str, timeout: float) -> Served:
        urls.append(url)
        return Served(png)

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    points = [{"severity": "minor", "fix": "thicken the spout"}, {"fix": "x"}, {}]
    client = Agent(json.dumps({"verdict": "worse", "points": points}))
    look = looks.resolve("child-vivid")
    with db.session() as s:
        got = critic.review(s, cast(llm.LlmClient, client), brief(), look, png, png, "m", "<svg/>", attempts=("abc",))
    assert got == critic.Review(
        "worse", [{"severity": "minor", "fix": "thicken the spout"}, {"severity": "major", "fix": "x"}]
    )
    assert urls == ["http://127.0.0.1:8376/api/v1/pictures/teapot?format=png&size=512"]
    first = json.dumps(client.asked[0].messages)
    for phrase in ("Image 2 is the version approved before", "Earlier attempts", "artifact://abc", look.summary):
        assert phrase in first
    assert "a round body" not in first  # how a part is drawn is not asked of the judge: it anchored it


@pytest.mark.parametrize("missing", [True, False])
def test_a_drawing_is_never_its_own_reference(monkeypatch: pytest.MonkeyPatch, db_env: str, missing: bool):
    def urlopen(url: str, timeout: float) -> Served:
        if "match" in url:
            return Served(
                json.dumps([{"name": "kettle", "picture_id": 2}, {"name": "cup", "picture_id": None}]).encode()
            )
        if missing:
            raise urllib.error.HTTPError(url, 404, "no", cast(Any, {}), None)
        return Served(b"png", "mine")

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    tool = critic._picture_tool("mine")  # pyright: ignore[reportPrivateUsage]
    ctx = cast(Any, SimpleNamespace())
    assert tool.handler(ctx, {"name": "Teapot"}).text == (
        "No other picture of 'teapot'. Ask for one of the nearest: kettle"
    )
    assert tool.handler(ctx, {}).is_error

    def down(url: str, timeout: float) -> Served:
        raise OSError("refused")

    monkeypatch.setattr(urllib.request, "urlopen", down)
    assert tool.handler(ctx, {"name": "teapot"}).is_error


@pytest.mark.parametrize("answer", ["", "no json", "{not json}", '{"verdict": "better"}'])
def test_an_unusable_answer_is_no_verdict(answer: str):
    with pytest.raises(ValueError, match=r"."):
        critic.parse(answer)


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


@pytest.mark.parametrize(
    ("severities", "done"),
    [(["major"], "no"), (["minor"] * 3, "no"), (["minor"] * critic.MAX_MINOR, "yes"), ([], "yes")],
)
def test_a_drawing_is_done_with_no_major_and_few_minor_findings(
    monkeypatch: pytest.MonkeyPatch, severities: list[str], done: str
):
    def says(*_args: Any, **_kwargs: Any) -> critic.Review:
        return critic.Review("better", [{"severity": v, "fix": "thicken"} for v in severities])

    def scores(*_args: Any) -> list[float]:
        return [0.4, 0.3]

    session = SimpleNamespace(scalars=lambda _query: [], commit=lambda: None)  # type: ignore[misc]
    rc = ReaderContext(tool=SimpleNamespace(session=session, run_id=1, artifact_root=None), client=object())
    monkeypatch.setattr(critic, "review", says)
    monkeypatch.setattr(critic, "clip_score", scores)
    look = looks.resolve("child-vivid")
    got = diagram_svg._art_director(brief(), rc, look, "- body", [], b"now", b"before", "m", "<svg/>")  # pyright: ignore[reportPrivateUsage]
    assert got["done"] == done
    passed, why = diagram_svg.judge_passes(got)
    assert passed
    assert why == [
        *(f"art director, {v}: thicken" for v in severities),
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


def test_a_clip_answer_with_no_scores_says_nothing(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(strata, "run", lambda *a, **k: {"images": [], "texts": [], "dim": 2})  # type: ignore[misc]
    assert critic.clip_score(brief(), [b"a"]) == []


@pytest.mark.parametrize(
    ("history", "stop"),
    [
        ([20, 20, 20], False),
        ([20, 20, None, 30], True),
        ([20, 30, 12, 20], False),
        ([12, 12, 12, 12], True),
        ([None, None, None, None], False),
    ],
)
def test_a_run_stops_after_three_reviews_that_do_not_improve(history: list[int | None], stop: bool):
    assert critic.stalled(history) is stop


def test_earlier_reviews_are_weighed_from_the_ledger():
    def result(seq: int, problems: list[str]) -> Any:
        return SimpleNamespace(
            seq=seq, kind="tool_result", payload_json=json.dumps({"text": json.dumps({"problems": problems})})
        )

    ledger = [
        result(2, ["the judge said worse: reverted", "art director, major: x"]),
        result(1, ["art director, major: x", "art director, minor: y", "CLIP likeness to the subject: 0.4"]),
    ]
    assert diagram_svg._weights(cast(Any, ledger)) == [11, None]  # pyright: ignore[reportPrivateUsage]


def test_a_grade_is_read_from_the_grader_and_junk_is_refused():
    assert critic.parse_grade('x {"score": 6.4, "problem": "no neck"} y') == critic.Grade(6, "no neck")
    with pytest.raises(ValueError, match="no score"):
        critic.parse_grade("fine")


def _scored(rc: Any) -> Any:
    from strataagent.authoring.kinds import diagram_svg

    return diagram_svg._grade(cast(Any, None), rc, b"", "g")  # pyright: ignore[reportPrivateUsage]


def test_a_redraw_passes_unjudged_and_a_draft_is_only_scored(db_env: str, monkeypatch: pytest.MonkeyPatch):
    rc: Any = SimpleNamespace(
        tool=SimpleNamespace(session=SimpleNamespace(commit=lambda: None), run_id=1, artifact_root=None),
        client=object(),
    )

    def lumpy(*a: Any, **k: Any) -> critic.Grade:
        return critic.Grade(4, "lumpy")

    monkeypatch.setattr(critic, "grade", lumpy)
    assert _scored(rc) == {
        "verdict": "better",
        "done": "yes",
        "grade": 4,
        "problem": "lumpy",
    }

    def broken(*a: Any, **k: Any) -> Any:
        raise ValueError("down")

    monkeypatch.setattr(critic, "grade", broken)
    assert _scored(rc) == {"verdict": "better", "done": "yes"}
