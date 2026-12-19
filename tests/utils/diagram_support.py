"""Shared helpers of the diagram tests: a scripted model for the author and the judge, a small brief, and shapes."""

import json
import re
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session
from strata_python.svg import Shape

from strataagent import llm, retrospective
from strataagent.diagrams import fidelity, harness, judge
from strataagent.diagrams.brief import DiagramBrief
from strataagent.models import RunEvent
from strataagent.redraw import judge as redraw_judge

FONT = str(Path(__file__).parent.parent / "data" / "fonts" / "Silkscreen-Regular.ttf")


def make_brief(**over: Any) -> DiagramBrief:
    base: dict[str, Any] = {
        "title": "A hen beside a barn",
        "width": 300,
        "height": 160,
        "font_family": "Silkscreen",
        "palette": {"ground": "#e8f0d8", "barn": "#b04030", "hen": "#f0e0c0", "ink": "#202020"},
        "elements": [{"id": "barn", "what": "a red barn"}, {"id": "hen", "what": "a small cream hen"}],
        "labels": ["hen", "barn"],
        "relations": [{"a": "hen", "relation": "left_of", "b": "barn"}],
        "requirements": ["The hen is smaller than the barn", "Both are labelled"],
    }
    return DiagramBrief.model_validate({**base, **over})


def rect(sid: str, x: float, y: float, w: float, h: float, fill: str) -> Shape:
    return Shape(id=sid, kind="rect", params={"x": x, "y": y, "w": w, "h": h}, fill=fill)


def label(sid: str, words: str, x: float, y: float) -> Shape:
    return Shape(id=sid, kind="text", params={"x": x, "y": y, "size": 14, "text": words}, fill="#202020")


class AuthorAndJudge:
    """Scripted `LlmClient`: the author draws then asks for a judgement then completes; the judge answers by `verdicts`,
    one `(closer, good_enough)` per judge call, in order. The judge is asked with exactly two images and no reference."""

    def __init__(self, verdicts: list[tuple[str, str]], author_steps: list[list[llm.LlmToolCall]]) -> None:
        self.verdicts = list(verdicts)
        self.author_steps = list(author_steps)
        self.judge_calls = 0
        self.judge_requests: list[llm.LlmRequest] = []
        self.models: list[str] = []
        self.score = 8

    def complete(self, req: llm.LlmRequest) -> llm.LlmResponse:
        self.models.append(req.model)
        if req.system == retrospective.PROMPT:
            return llm.LlmResponse(text=json.dumps({"findings": []}))
        if req.system == fidelity.PROMPT:
            return llm.LlmResponse(text=json.dumps(self.scores(req)))
        if req.system == judge.JUDGE_PROMPT:
            assert not req.tools
            self.judge_requests.append(req)
            closer, good = self.verdicts[self.judge_calls]
            self.judge_calls += 1
            verdict = {
                "closer": closer,
                "good_enough": good,
                "worst_part": "the hen is not small",
                "worst_element": "hen",
                "reason": "r",
            }
            return llm.LlmResponse(text=json.dumps(verdict))
        assert req.system != redraw_judge.JUDGE_PROMPT, "the redraw judge was used where the diagram judge belongs"
        # Out of script: look at the list until the turn budget ends the run.
        return llm.LlmResponse(tool_calls=self.author_steps.pop(0) if self.author_steps else [call(0, "list_shapes")])

    def scores(self, req: llm.LlmRequest) -> dict[str, Any]:
        """The scorer's answer: `self.score` out of 10 for every item the request lists."""
        text = " ".join(str(m.get("content")) for m in req.messages)
        item = {"score": self.score, "flaw": "" if self.score >= 9 else "a flaw"}
        return {
            "checks": dict.fromkeys(re.findall(r'checks\["([^"]+)"\]', text), item),
            "requirements": [item for _ in re.findall(r"requirements\[\d+\]", text)],
            "composition": item,
            "style": item,
            "polish": item,
        }

    def submit_async(self, req: llm.LlmRequest) -> int:
        raise AssertionError("no batch in this test")

    def poll_async(self, job_id: int) -> llm.LlmResponse | None:
        return None


def call(i: int, name: str, **args: Any) -> llm.LlmToolCall:
    return llm.LlmToolCall(id=f"a{i}", name=name, arguments=args)


def complete(*requirements: str) -> llm.LlmToolCall:
    return call(
        9,
        "Complete",
        status="done",
        summary="done",
        criteria=[
            {"criterion": r, "status": "met", "evidence": "seen"} for r in requirements or make_brief().criteria()
        ],
    )


def shape(sid: str, x: float, y: float, w: float, h: float, fill: str) -> dict[str, Any]:
    return {"id": sid, "kind": "rect", "params": {"x": x, "y": y, "w": w, "h": h}, "fill": fill}


def text(sid: str, words: str, x: float, y: float) -> dict[str, Any]:
    return {"id": sid, "kind": "text", "params": {"x": x, "y": y, "size": 14, "text": words}, "fill": "#202020"}


FIRST = [
    shape("barn", 170, 40, 100, 80, "#b04030"),
    shape("hen", 40, 80, 40, 40, "#f0e0c0"),
    text("hen_label", "hen", 40, 140),
    text("barn_label", "barn", 190, 140),
]


def run(db: Session, tmp_path: Path, client: AuthorAndJudge, brief: DiagramBrief | None = None, **kw: Any):
    kw.setdefault("judge_review", False)  # these tests script the pairwise judge; the reviewer has its own tests
    return harness.run_diagram(
        db,
        brief or make_brief(),
        font_files=[FONT],
        llm_client=client,
        root=tmp_path,
        max_turns=kw.pop("max_turns", 10),
        **kw,
    )


def results(db: Session, run_id: int) -> list[dict[str, Any]]:
    rows = db.query(RunEvent).filter(RunEvent.run_id == run_id, RunEvent.kind == "tool_result").order_by(RunEvent.seq)
    return [json.loads(r.payload_json) for r in rows]


def pairwise_compare(*args: Any, **kw: Any):
    """`arms.compare` with the pairwise judge these tests script; the reviewer is the default and has its own tests."""
    from strataagent.diagrams import arms

    kw.setdefault("judge_review", False)
    return arms.compare(*args, **kw)
