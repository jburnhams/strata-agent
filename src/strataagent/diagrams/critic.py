"""The judge of a drawing in a look with `critic` (`Look.critic`): an art director asked to find fault, and CLIP.

A reviewer of diffs checks a drawing against its brief part by part and passed a squashed bicycle that had every part. For
these looks one call takes the judge's place: it looks at the picture first as a stranger would (is the shape right, does
it hold together), then at what the brief asks and the look, and answers better or worse, good enough or not, and what to
change. CLIP's likeness score is advice beside it."""

import io
import json
import logging
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

import numpy as np
from PIL import Image
from strata_python.clients import models as strata

from strataagent import llm
from strataagent.diagrams import looks
from strataagent.diagrams.brief import DiagramBrief

log = logging.getLogger(__name__)

# Judgements (the first ones of a run) on which a major point keeps the run going even when it is called good enough.
ROUNDS = 5
MAX_POINTS = 4
CLIP_TIMEOUT_S = 60
# Pixels an unattached island needs before it is worth naming: smaller is a speck or a glint.
MIN_ISLAND = 40
CLIP_MODEL = "clip-vit-bigg"


def subject(brief: DiagramBrief) -> str:
    return brief.title.split("(")[0].strip() or brief.overview


def prompt(
    brief: DiagramBrief, look: looks.Look, parts: str = "", earlier: tuple[str, ...] = (), approved: bool = False
) -> str:
    return (
        f"You are a harsh art director judging a drawing meant to show: {brief.overview}\n"
        "Image 1 is the drawing to judge."
        + (" Image 2 is the version approved before it." if approved else "")
        + "\n\nStart with image 1 alone, as a stranger who knows exactly what the real thing looks like, and forget the "
        f"list of parts for now. How is a real {subject(brief)} built: what stands above what, what is longer than what, "
        "how big each main part is beside the others? Then how is this picture built? An emoji simplifies detail but keeps "
        "the shape people know, so a picture that looks squashed, stretched or has a part the wrong size or place is "
        "wrong, however many of the asked parts it has.\n"
        "Then check that it holds together: a part that floats, a gap where two parts should join, a head, limb, handle "
        'or wheel not attached ("the head is not attached to the body").\n'
        "Then: what else is wrong or unrealistic, what would improve it, and what would make it look more like this "
        f"style: {look.summary}\n"
        f"It should show these parts (how each is drawn is up to the artist): {', '.join(e.id for e in brief.elements)}."
        + "".join(f"\n{r}" for r in brief.requirements if r.startswith("Forbidden: "))
        + (
            "\nThe artist is a weak draughtsman and ignores vague advice, so say each change plainly and exactly: which "
            "part, what shape it should be, where it goes and how big, as fractions of the picture or pixels "
            f"({brief.width} by {brief.height}). Where each part sits now:\n{parts}"
            if parts
            else ""
        )
        + (
            "\nAlready asked for and still not right (do not repeat them as they were: give a simpler or more exact way, "
            "or drop one that does not work):\n" + "\n".join(f"- {e}" for e in earlier)
            if earlier
            else ""
        )
        + '\nAnswer with JSON only: {"real": "how the real thing is built", "picture": "how image 1 is built", '
        '"shape_wrong": true or false, '
        + ('"verdict": "better", "same" or "worse" (image 1 against image 2), ' if approved else "")
        + '"good_enough": true or false, "points": [{"severity": "major" or "minor", "fix": "..."}]}. '
        f"At most {MAX_POINTS} points, the most important first, a wrong shape before anything else. Each fix is one "
        "concrete change to the drawing. `major` means a person would call the picture wrong, odd or amateur because of "
        "it. `good_enough` is true only when nothing major is left."
    )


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
    good_enough: bool
    points: list[dict[str, str]]


def parse(text: str) -> Review:
    """The reviewer's answer. Raises ValueError when it holds no usable verdict. A wrong shape is never good enough."""
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("the reviewer's answer holds no JSON")
    data = cast("dict[str, Any]", json.loads(m.group(0)))
    if not isinstance(data.get("good_enough"), bool):
        raise ValueError("the reviewer's answer does not say whether the drawing is good enough")
    points: list[dict[str, str]] = []
    for p in cast("list[Any]", data.get("points") or []):
        if isinstance(p, dict) and str(cast("dict[str, Any]", p).get("fix") or "").strip():
            point = cast("dict[str, Any]", p)
            severity = "major" if point.get("severity") == "major" else "minor"
            points.append({"severity": severity, "fix": str(point["fix"]).strip()[:900]})
    verdict = str(data.get("verdict") or "better")
    return Review(
        verdict if verdict in ("better", "same", "worse") else "same",
        data["good_enough"] and data.get("shape_wrong") is not True,
        points[:MAX_POINTS],
    )


def review(
    client: llm.LlmClient,
    brief: DiagramBrief,
    look: looks.Look,
    png: bytes,
    approved: bytes | None,
    model: str,
    run_id: int,
    parts: str = "",
    earlier: tuple[str, ...] = (),
) -> Review:
    """Judge `png` in one call: better or worse than `approved`, good enough or not, and what to change. Raises
    llm.LlmError or ValueError when no verdict could be had."""
    content = [{"type": "text", "text": prompt(brief, look, parts, earlier, approved is not None)}]
    content += [strata.encode_image_block("image/png", i) for i in (png, approved) if i is not None]
    answer = client.complete(
        llm.LlmRequest(
            model=model,
            priority="high",
            messages=[{"role": "user", "content": content}],
            max_tokens=8000,
            run_id=run_id or None,
        )
    )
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
