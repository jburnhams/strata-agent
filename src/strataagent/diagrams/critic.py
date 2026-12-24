"""A second pair of eyes for a picture, beside the judge: an art director that is asked to find fault, and CLIP.

The judge checks a drawing against its brief and says when it is good enough; a drawing can meet every line of a brief and
still be a poor likeness. For a look that asks for it (`Look.critic`) the judge's reading of each kept drawing also asks a
vision model, adversarially, what is wrong or unrealistic with the picture, how to improve it and how to bring it closer
to the look, and measures with CLIP whether the picture still reads as its subject. The points go back to the author, and
a major one holds "done" for the first few judgements. Both are advice from outside the gate: when either cannot be had,
the drawing is judged as before."""

import io
import json
import logging
import re
import tempfile
from pathlib import Path
from typing import Any, cast

import numpy as np
from PIL import Image
from strata_python.clients import models as strata
from strata_python.clients.models import encode_image_block

from strataagent import llm, settings
from strataagent.diagrams import looks
from strataagent.diagrams.brief import DiagramBrief

log = logging.getLogger(__name__)

# Judgements (the first ones of a run) on which a major point keeps the run going; after these the judge alone says done.
ROUNDS = 5
MAX_POINTS = 4
CLIP_TIMEOUT_S = 60
# Pixels an unattached island needs before it is worth naming: smaller is a speck or a glint.
MIN_ISLAND = 40
CLIP_MODEL = "clip-vit-bigg"


def subject(brief: DiagramBrief) -> str:
    return brief.title.split("(")[0].strip() or brief.overview


def prompt(brief: DiagramBrief, look: looks.Look, parts: str = "", earlier: tuple[str, ...] = ()) -> str:
    rules = "\n".join(f"- {line}" for line in (*look.guidelines, *(f"Avoid: {a}" for a in look.avoid)))
    return (
        f"You are a harsh art director. The picture is meant to show: {brief.overview}\n"
        f"First picture to yourself how the best emoji of {subject(brief)} is built: the view, the few big shapes, their "
        "proportions, and the features that make it unmistakable. Then compare this drawing with it.\n"
        "First judge the proportions, before any detail: how big the main parts of the real thing are beside each other "
        "and where they sit (heights, lengths, spacing), then the same measured in this picture. A thing that looks "
        "squashed, stretched or has a part the wrong size or place is `major` and comes first, with the sizes and places it "
        "should have, even when every part asked for is there.\n"
        "Then check that it holds together: a part that floats, a gap where two parts should join, a head, limb, "
        'handle or wheel not attached. Report each as `major`, in plain words first ("the head is not attached to the '
        'body").\n'
        "Then ask yourself three things: what is wrong or unrealistic with this picture of "
        f"{subject(brief)}; how would you improve it; and how would you make it look more like this style: {look.summary}\n"
        f"The style's rules:\n{rules}\n"
        "What it must show and must not (do not ask for anything that breaks these):\n"
        + "\n".join(f"- {r}" for r in brief.requirements)
        + (
            "\nJudge what you see, not the code. The artist is a weak draughtsman and ignores vague advice, so say each change "
            "plainly and exactly: which part, what shape it should be, where it goes and how big, as fractions of the picture "
            f"or pixels ({brief.width} by {brief.height}). The parts, by name, with where each sits now:\n{parts}"
            if parts
            else ""
        )
        + (
            "\nAlready asked for and still not right (do not repeat them as they were: give a simpler or more exact way, or "
            "drop one that does not work):\n" + "\n".join(f"- {e}" for e in earlier)
            if earlier
            else ""
        )
        + f'\nAnswer with JSON only: {{"proportions": "the real thing against this picture, as ratios", "points": [{{"severity": "major" or "minor", "fix": "..."}}]}}, at most '
        f"{MAX_POINTS}, the most important first. Each fix is one concrete change to the drawing (which shape, its proportion, "
        "curve, angle, colour or a missing part). `major` means a person would call the picture wrong, odd or amateur "
        "because of it. An empty list when it is genuinely good."
    )


_SHAPE = (
    "This emoji drawing is meant to show: {subject}. Look only at the picture, as someone who knows exactly what the real "
    "thing looks like. Is its overall shape right, or does it look squashed, stretched or have a part the wrong size or in "
    "the wrong place? Be strict: an emoji simplifies detail but keeps the shape people know. First say in words how the real "
    "one is built (what stands above what, what is longer than what), then how this picture is built. Answer with JSON "
    'only: {{"real": "...", "picture": "...", "shape_wrong": true or false, "fix": "..."}}'
)


def shape_wrong(client: llm.LlmClient, brief: DiagramBrief, png: bytes, model: str, run_id: int) -> str:
    """What to change when a model shown nothing but the picture finds its shape wrong, else empty. A judge that has
    followed the drawing from blank passes one that has every part asked for, however squashed; fresh eyes do not."""
    content = [
        {"type": "text", "text": _SHAPE.format(subject=subject(brief))},
        strata.encode_image_block("image/png", png),
    ]
    try:
        answer = client.complete(
            llm.LlmRequest(
                model=model,
                system="You are a strict art director.",
                messages=[{"role": "user", "content": content}],
                max_tokens=4000,
                run_id=run_id or None,
            )
        ).text
        got: Any = json.loads(answer[answer.find("{") : answer.rfind("}") + 1])
    except (llm.LlmError, ValueError) as e:
        log.warning("the shape could not be checked: %s", e)
        return ""
    if not isinstance(got, dict) or cast("dict[str, Any]", got).get("shape_wrong") is not True:
        return ""
    return str(cast("dict[str, Any]", got).get("fix") or "")[:900]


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


def parse(text: str) -> list[dict[str, str]]:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return []
    try:
        data = cast("dict[str, Any]", json.loads(m.group(0)))
    except ValueError:
        return []
    out: list[dict[str, str]] = []
    for p in cast("list[Any]", data.get("points") or []):
        if isinstance(p, dict) and str(cast("dict[str, Any]", p).get("fix") or "").strip():
            point = cast("dict[str, Any]", p)
            severity = "major" if point.get("severity") == "major" else "minor"
            out.append({"severity": severity, "fix": str(point["fix"]).strip()[:900]})
    return out[:MAX_POINTS]


def criticise(
    client: llm.LlmClient,
    brief: DiagramBrief,
    look: looks.Look,
    png: bytes,
    run_id: int,
    parts: str = "",
    earlier: tuple[str, ...] = (),
) -> list[dict[str, str]]:
    content = [{"type": "text", "text": prompt(brief, look, parts, earlier)}, encode_image_block("image/png", png)]
    try:
        answer = client.complete(
            llm.LlmRequest(
                model=settings.diagram_critic_model(),
                priority="high",
                messages=[{"role": "user", "content": content}],
                max_tokens=8000,
                run_id=run_id or None,
            )
        )
    except llm.LlmError as e:
        log.warning("the art director could not be asked: %s", e)
        return []
    return parse(answer.text)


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
