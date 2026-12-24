"""The judge of a drawing in a look with `critic` (`Look.critic`): an art director that reviews it like code, and CLIP.

A judge asked whether a drawing passes says yes too readily: one passed a squashed bicycle that had every part. This one is
asked only what to change, each finding rated major or minor, and code decides: done with no major and few minor ones,
or when more rounds stop making it better. CLIP's likeness score is advice beside it."""

import hashlib
import io
import json
import logging
import re
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

import numpy as np
from PIL import Image
from sqlalchemy.orm import Session
from strata_python.clients import models as strata

from strataagent import artifacts, engine, llm, settings
from strataagent.builtins import make_complete_tool, make_inspect_image_tool, make_read_tool
from strataagent.diagrams import looks
from strataagent.diagrams.brief import DiagramBrief
from strataagent.models import AgentRun
from strataagent.tools import ToolContext, ToolGroup, ToolResult, ToolSpec

log = logging.getLogger(__name__)

MAX_POINTS = 6
# A drawing passes with no major finding and at most this many minor ones.
MAX_MINOR = 2
# It also stops after this many reviews in a row that bring no kept drawing with less wrong than the best before.
STALL = 3
MAX_TURNS = 12
TEMPLATE = "diagram.art_director"
CLIP_TIMEOUT_S = 60
# Pixels an unattached island needs before it is worth naming: smaller is a speck or a glint.
MIN_ISLAND = 40
CLIP_MODEL = "clip-vit-bigg"


def subject(brief: DiagramBrief) -> str:
    return brief.title.split("(")[0].strip() or brief.overview


SYSTEM = """You are a demanding art director reviewing one drawing the way a good engineer reviews a pull request: your job is to
make it better, not to approve it. Read it closely, assume there is something to fix, and report every change worth making,
each naming where it is, what is wrong and what to do, and how much it matters. No compliments. You never decide to pass a
drawing: your findings and their weight decide that.
You have tools. Look at image 1 alone first. You may call ReferencePicture to see how a good picture of the same or a
similar thing is built (a guide to shape and construction, not something to copy), zoom into a join or an odd spot with
InspectImage (`region`), and read the source when you need it to say exactly what to change.
Finish by calling Complete with status "done" and, as the summary, the JSON object asked for and nothing else."""


def prompt(
    brief: DiagramBrief, look: looks.Look, parts: str = "", earlier: tuple[str, ...] = (), approved: bool = False
) -> str:
    what = subject(brief)
    return (
        f"The drawing is meant to show: {brief.overview}\nImage 1 is the drawing to review."
        + (" Image 2 is the version approved before it." if approved else "")
        + f"\nStyle: {look.summary}\nIts parts: {', '.join(e.id for e in brief.elements)}."
        + "".join(f"\n{r}" for r in brief.requirements if r.startswith("Forbidden: "))
        + f"\n\nAnswer three questions about it. What is wrong or unrealistic with this picture of {what}? How would you "
        f"improve it? How would you make it look more like a good emoji of {what}?"
        + (
            "\nThe artist is a weak draughtsman and ignores vague advice, so say each change plainly and exactly: which "
            "part, what shape it should be, where it goes and how big, as fractions of the picture or pixels "
            f"({brief.width} by {brief.height}). Where each part sits now:\n{parts}"
            if parts
            else ""
        )
        + (
            "\nThis is a follow-up review. These were asked for last time: check each, do not raise one that is now done, "
            "and for one still wrong give a simpler or more exact way:\n" + "\n".join(f"- {e}" for e in earlier)
            if earlier
            else ""
        )
        + "\n\nThe JSON: {"
        + ('"verdict": "better", "same" or "worse" (image 1 against image 2), ' if approved else "")
        + '"points": [{"severity": "major" or "minor", "fix": "where: what is wrong -> the change to make"}]}. '
        "Rate each by what a person looking at the picture would think. `major`: they would call it wrong (not recognisable "
        "as the thing, a wrong shape or proportion, a part that floats, gaps or is detached, an expected part missing or "
        "unreadable, something that does not belong). `minor`: it would only be nicer (finish, shading, thickness, a small "
        f"detail). At most {MAX_POINTS} points, the most important first. An empty list only when you cannot name any change "
        "that would make the picture better."
    )


def _picture_tool(drawing_sha: str) -> ToolSpec:
    """Etch's picture of a thing, so a shape is compared with a good one and not only with the judge's memory of it."""

    def look_up(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        name = str(args.get("name") or "").strip().lower()
        if not name:
            return ToolResult(text="Error: pass the `name` of the thing.", is_error=True)
        base = settings.etch_url()
        try:
            url = f"{base}/api/v1/pictures/{urllib.parse.quote(name)}?format=png&size=512"
            try:
                with urllib.request.urlopen(url, timeout=20) as got:  # noqa: S310 - the configured Etch service
                    png, sha = got.read(), str(got.headers.get("X-Etch-Sha256") or "")
            except urllib.error.HTTPError:
                sha, png = drawing_sha, b""
            if sha == drawing_sha:  # none, or the drawing itself: offer the nearest names instead
                near = f"{base}/api/concepts/match?name={urllib.parse.quote(name)}&limit=8"
                with urllib.request.urlopen(near, timeout=20) as got:  # noqa: S310 - the configured Etch service
                    matches = cast("list[dict[str, Any]]", json.loads(got.read()))
                names = [str(m["name"]) for m in matches if m.get("picture_id") and str(m["name"]) != name]
                return ToolResult(text=f"No other picture of {name!r}. Ask for one of the nearest: {', '.join(names)}")
        except (OSError, ValueError) as e:
            return ToolResult(text=f"Error: Etch could not be asked: {e}", is_error=True)
        ref = artifacts.store_bytes(
            ctx.session, png, kind="reference_picture", media_type="image/png", produced_by_run_id=ctx.run_id,
            root=ctx.artifact_root,
        )  # fmt: skip
        return ToolResult(text=f"A picture of {name}: artifact://{ref.sha256}", image_refs=[ref.sha256])

    return ToolSpec(
        name="ReferencePicture",
        description="See a well-regarded emoji picture of a thing, by its plain name (`bicycle`, `red apple`).",
        parameters={"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]},
        handler=look_up,
        read_only=True,
    )


def _tools(drawing_sha: str) -> ToolGroup:
    return ToolGroup([make_read_tool(), make_inspect_image_tool(), _picture_tool(drawing_sha), make_complete_tool()])


def loose_parts(
    on_white: bytes, on_black: bytes, boxes: dict[str, tuple[float, float, float, float]], width: int
) -> list[str]:
    """The parts drawn apart from the main body of the picture, found in its pixels: the picture without its
    ground rendered on white and on black (paint looks the same on both), so each island of paint is something that touches nothing else. Several islands are right for some subjects
    (rain, confetti), so this is advice, not a check."""
    renders: list[Any] = []
    for png in (on_white, on_black):
        with Image.open(io.BytesIO(png)) as im:
            renders.append(np.asarray(im.convert("RGB"), dtype=np.int16))
    paint = np.abs(renders[0] - renders[1]).sum(axis=2) < 384
    scale = paint.shape[1] / width
    islands: list[list[tuple[int, int]]] = []
    left = {(int(y), int(x)) for y, x in zip(*np.nonzero(paint), strict=True)}
    while left:
        todo = [left.pop()]
        island: list[tuple[int, int]] = []
        while todo:
            y, x = todo.pop()
            island.append((y, x))
            # Two pixels apart still counts as touching: an antialiased join is not a gap.
            for dy in range(-2, 3):
                for dx in range(-2, 3):
                    if (y + dy, x + dx) in left:
                        left.remove((y + dy, x + dx))
                        todo.append((y + dy, x + dx))
        islands.append(island)
    islands.sort(key=len, reverse=True)
    names: list[str] = []
    for island in islands[1:]:
        if len(island) < MIN_ISLAND:
            continue
        y, x = (sum(p[i] for p in island) / len(island) / scale for i in (0, 1))
        holding = [(n, b) for n, b in boxes.items() if b[0] <= x <= b[2] and b[1] <= y <= b[3]]
        name = min(holding, key=lambda h: (h[1][2] - h[1][0]) * (h[1][3] - h[1][1]))[0] if holding else ""
        if name and name not in names:
            names.append(name)
    return names


@dataclass
class Review:
    verdict: str  # "better" | "same" | "worse", against the approved drawing
    points: list[dict[str, str]]  # changes still worth making, each with its "severity" and "fix"


def parse(text: str) -> Review:
    """The reviewer's answer. Raises ValueError when it holds no list of points: silence is not a pass."""
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("the reviewer's answer holds no JSON")
    data = cast("dict[str, Any]", json.loads(m.group(0)))
    if not isinstance(data.get("points"), list):
        raise ValueError("the reviewer's answer has no list of points")
    points: list[dict[str, str]] = []
    for p in cast("list[Any]", data["points"]):
        if isinstance(p, dict) and str(cast("dict[str, Any]", p).get("fix") or "").strip():
            point = cast("dict[str, Any]", p)
            # Only what is called minor is: an unrated finding must not let a drawing through.
            severity = "minor" if point.get("severity") == "minor" else "major"
            points.append({"severity": severity, "fix": str(point["fix"]).strip()[:900]})
    verdict = str(data.get("verdict") or "better")
    return Review(verdict if verdict in ("better", "same", "worse") else "same", points[:MAX_POINTS])


def weight(findings: list[str]) -> int:
    """How much is wrong, from a review's findings as "major: ..." / "minor: ..." lines: one major outweighs any minors."""
    return sum(10 if f.startswith("major:") else 1 for f in findings)


def passes(findings: list[str]) -> bool:
    return not any(f.startswith("major:") for f in findings) and len(findings) <= MAX_MINOR


def stalled(history: list[int | None]) -> bool:
    """Whether the run has stopped getting better: `history` is each review's weight in order, None for a drawing that
    was not kept. True when the last `STALL` reviews did not beat the best before them."""
    before = [w for w in history[:-STALL] if w is not None]
    return bool(before) and not any(w is not None and w < min(before) for w in history[-STALL:])


def review(
    s: Session,
    client: llm.LlmClient,
    brief: DiagramBrief,
    look: looks.Look,
    png: bytes,
    approved: bytes | None,
    model: str,
    svg: str,
    *,
    parts: str = "",
    earlier: tuple[str, ...] = (),
    attempts: tuple[str, ...] = (),
    parent_run_id: int | None = None,
    artifact_root: Path | None = None,
    context: dict[str, Any] | None = None,
) -> Review:
    """Judge `png` with an agent that can look closer and compare: better or worse than `approved`, good enough or not,
    and what to change. `attempts` are artifact refs of earlier drawings. Raises ValueError when no verdict could be had."""

    def store(data: bytes, kind: str, media_type: str) -> str:
        return artifacts.store_bytes(
            s, data, kind=kind, media_type=media_type, produced_by_run_id=parent_run_id, root=artifact_root
        ).sha256

    images = [store(i, "diagram_render", "image/png") for i in (png, approved) if i is not None]
    source = store(svg.encode(), "diagram_svg", "image/svg+xml")
    task = prompt(brief, look, parts, earlier, approved is not None)
    task += f"\nArtifacts: image 1 is artifact://{images[0]}; its source is artifact://{source}."
    if attempts:
        task += " Earlier attempts, oldest first: " + ", ".join(f"artifact://{a}" for a in attempts) + "."
    spec = engine.RunSpec(
        template_name=TEMPLATE,
        system_prompt=SYSTEM,
        model=model,
        initial_user_message=task,
        initial_image_refs=images,
        max_tokens=8000,
        budgets=engine.RunBudgets(max_turns=MAX_TURNS),
        context=context or {},
    )
    run = engine.create_run(s, spec, parent_run_id=parent_run_id)
    done = engine.drive_or_yield(
        s,
        run.id,
        llm_client=client,
        tools=_tools(hashlib.sha256(svg.encode()).hexdigest()),
        artifact_root=artifact_root,
    )
    row = done or s.get_one(AgentRun, run.id)
    outcome = cast("dict[str, Any]", json.loads(row.outcome_json or "{}"))
    if row.status != "done":
        raise ValueError(str(outcome.get("error") or f"the art director's run ended {row.status}"))
    return parse(str(outcome.get("summary") or ""))


GRADE_TEMPLATE = "diagram.grade"
GRADE_SYSTEM = "You grade emoji drawings. Judge only the overall picture, not details."


@dataclass
class Grade:
    score: int  # 1 to 10, 10 as good as a phone emoji
    problem: str


def parse_grade(text: str) -> Grade:
    """The grader's JSON. Raises ValueError when there is no score."""
    start, end = text.find("{"), text.rfind("}")
    data: Any = json.loads(text[start : end + 1]) if 0 <= start < end else None
    score: Any = cast("dict[str, Any]", data).get("score") if isinstance(data, dict) else None
    if not isinstance(score, int | float):
        raise ValueError(f"the grader gave no score: {text[:200]}")
    return Grade(round(score), str(cast("dict[str, Any]", data).get("problem") or "")[:600])


def grade(
    s: Session,
    client: llm.LlmClient,
    brief: DiagramBrief,
    png: bytes,
    model: str,
    *,
    parent_run_id: int | None = None,
    artifact_root: Path | None = None,
) -> Grade:
    """One look at the whole picture and a score: whether a first draft is good enough to keep."""
    ref = artifacts.store_bytes(
        s, png, kind="diagram_render", media_type="image/png", produced_by_run_id=parent_run_id, root=artifact_root
    ).sha256
    task = (
        f"This is a children's emoji drawing meant to show: {subject(brief)}. It is a simple flat style; missing small "
        "detail is fine. Look at the whole picture once, as a child would. Is the thing itself drawn convincingly (right "
        'overall shape, proportions, parts joined)? Finish by calling Complete with status "done" and, as the summary, '
        'only the JSON {"problem": "the biggest structural problem, or none", "score": 1-10 where 10 is as good as a phone '
        "emoji, 7 is fine to use, 4 is clearly off}."
    )
    spec = engine.RunSpec(
        template_name=GRADE_TEMPLATE,
        system_prompt=GRADE_SYSTEM,
        model=model,
        initial_user_message=task,
        initial_image_refs=[ref],
        max_tokens=4000,
        budgets=engine.RunBudgets(max_turns=4),
    )
    run = engine.create_run(s, spec, parent_run_id=parent_run_id)
    done = engine.drive_or_yield(
        s, run.id, llm_client=client, tools=ToolGroup([make_complete_tool()]), artifact_root=artifact_root
    )
    row = done or s.get_one(AgentRun, run.id)
    outcome = cast("dict[str, Any]", json.loads(row.outcome_json or "{}"))
    if row.status != "done":
        raise ValueError(str(outcome.get("error") or f"the grader's run ended {row.status}"))
    return parse_grade(str(outcome.get("summary") or ""))


def clip_score(brief: DiagramBrief, pngs: list[bytes]) -> list[float]:
    """CLIP similarity of each picture to a plain description of the subject; empty when it cannot be had in time."""
    text = f"a {subject(brief)}, emoji icon"
    with tempfile.TemporaryDirectory(prefix="strata-clip-") as tmp:
        paths: list[str] = []
        for i, data in enumerate(pngs):
            path = Path(tmp) / f"{i}.png"
            path.write_bytes(data)
            paths.append(str(path))
        try:
            made = strata.Embeddings.from_json(
                strata.run(
                    "image-embed", {"paths": paths, "texts": [text]}, "strata-agent", "high", CLIP_MODEL, CLIP_TIMEOUT_S
                )
            )
        except Exception as e:  # a busy GPU, a service down or a changed shape: a score is only advice
            log.warning("no CLIP score: %s", e)
            return []
    if len(made.images) != len(pngs) or not made.texts:
        return []
    return [round(sum(a * b for a, b in zip(image, made.texts[0], strict=True)), 3) for image in made.images]
