"""`ViewImage`: look at a changed picture (a screenshot baseline, an icon, a render), before and after.

Why: a pull request that changes PNG baselines gave the reviewer nothing to check ("binary file"), and two reviews ended saying so (problem
reports, December 2026). With `compare` the reviewer gets one picture: the base version, the head version and the pixels that differ.
Offered only when the pull request changes a raster image and the reviewer's model takes images."""

import io
import tempfile
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops, ImageDraw, UnidentifiedImageError
from strata_python.gitrepo import CheckoutError

from strataagent import repogit
from strataagent.builtins import make_inspect_image_tool
from strataagent.repotools import RepoView, err, safe_path
from strataagent.review.diff import ReviewDiff
from strataagent.tools import ToolContext, ToolResult, ToolSpec

SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".webp")
# Reviewer models that take a picture in a tool result. Others would refuse the whole request, so they are not offered the tool.
VISION_MODELS = ("codex/", "claude-code/", "agy/", "claude-", "gemini-")
MAX_IMAGE_BYTES = 8_000_000
MAX_PIXELS = 40_000_000
PANEL_GAP = 16
LABEL_HEIGHT = 16


def sees_images(model: str) -> bool:
    return model.startswith(VISION_MODELS)


def changed_images(diff: ReviewDiff) -> list[str]:
    return [f.path for f in diff.files if f.path.lower().endswith(SUFFIXES)]


def _bytes_of(ws: RepoView, rel: str, sha: str) -> bytes | None:
    """The picture at commit `sha`, under the name it had then; None when it was not there."""
    entry = repogit.tree_entry(ws.co, sha, rel)
    if entry is None:
        before = repogit.renamed_from(ws.co, sha, rel)
        entry = repogit.tree_entry(ws.co, sha, before) if before else None
        if before is None or entry is None:
            return None
        rel = before
    if entry[0] != "blob" or entry[1] > MAX_IMAGE_BYTES:
        raise ValueError(f"{rel} is {entry[1]:,} bytes: too large to view (limit {MAX_IMAGE_BYTES:,}).")
    return repogit.binary_blob(ws.co, sha, rel)


def _open(data: bytes) -> Image.Image:
    im = Image.open(io.BytesIO(data))
    if im.width * im.height > MAX_PIXELS:
        raise ValueError(f"the picture is {im.width}x{im.height}: too large to view.")
    return im.convert("RGBA")


def side_by_side(base: Image.Image, head: Image.Image) -> tuple[Image.Image, str]:
    """Base, head and the changed pixels (red on a faded head) in one picture, and what differs in words."""
    width, height = max(base.width, head.width), max(base.height, head.height)

    def padded(im: Image.Image) -> Image.Image:
        out = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        out.paste(im, (0, 0))
        return out

    a, b = padded(base), padded(head)
    bands = ImageChops.difference(a, b).split()
    worst = bands[0]
    for band in bands[1:]:
        worst = ImageChops.lighter(worst, band)
    mask = worst.point(lambda v: 255 if v else 0)
    changed = mask.histogram()[255]
    marked = Image.blend(Image.new("RGBA", (width, height), (255, 255, 255, 255)), b, 0.3)
    marked.paste(Image.new("RGBA", (width, height), (255, 0, 0, 255)), (0, 0), mask)
    sheet = Image.new("RGBA", (width * 3 + PANEL_GAP * 2, height + LABEL_HEIGHT), (128, 128, 128, 255))
    draw = ImageDraw.Draw(sheet)
    for n, (label, panel) in enumerate((("base", a), ("head", b), ("changed pixels", marked))):
        x = n * (width + PANEL_GAP)
        draw.text((x + 2, 2), label, fill=(255, 255, 255, 255))
        sheet.alpha_composite(panel, (x, LABEL_HEIGHT))
    size = f"base {base.width}x{base.height}, head {head.width}x{head.height}"
    box = mask.getbbox()
    if box is None:
        return sheet, f"{size}: no pixel differs."
    share = 100 * changed / (width * height)
    return sheet, f"{size}: {changed:,} pixels differ ({share:.2f}%), within x={box[0]}-{box[2]}, y={box[1]}-{box[3]}."


def make_view_image(ws: RepoView) -> ToolSpec:
    inspect = make_inspect_image_tool()

    def shown(ctx: ToolContext, im: bytes, region: Any, note: str) -> ToolResult:
        with tempfile.TemporaryDirectory(prefix="strata-image-") as tmp:
            path = Path(tmp) / "picture.png"
            path.write_bytes(im)
            got = inspect.handler(ctx, {"id": str(path), **({"region": region} if region else {})})
        if not got.is_error:
            got.text = f"{note}\n{got.text}"
        return got

    def handle(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        found = safe_path(ws.co.path, str(args.get("path") or ""))
        if isinstance(found, str):
            return err(found)
        rel = found[1]
        if not rel.lower().endswith(SUFFIXES):
            return err(f"{rel} is not a picture ({', '.join(SUFFIXES)}); read SVG and other text files with ReadFile.")
        at = str(args.get("at") or "").strip()
        compare = bool(args.get("compare")) if "compare" in args else not at
        try:
            if compare:
                before, after = _bytes_of(ws, rel, ws.co.base_sha), _bytes_of(ws, rel, ws.co.head_sha)
                if before is not None and after is not None:
                    sheet, what = side_by_side(_open(before), _open(after))
                    out = io.BytesIO()
                    sheet.save(out, "PNG")
                    return shown(ctx, out.getvalue(), args.get("region"), f"{rel}: {what}")
                at = "base" if after is None else "head"
            ref = repogit.resolve_ref(ws.co, at or "head")
            if isinstance(ref, str):
                return err(ref)
            data = _bytes_of(ws, rel, ref[0])
            if data is None:
                return err(f"{rel} does not exist at {ref[1]}.")
            only = " (only version: the pull request adds or removes it)" if compare else ""
            picture = io.BytesIO()
            _open(data).save(picture, "PNG")
            return shown(ctx, picture.getvalue(), args.get("region"), f"{rel} at {ref[1]}{only}")
        except (ValueError, UnidentifiedImageError, CheckoutError, OSError) as e:
            # A Git LFS pointer or a damaged file ends here.
            return err(f"cannot view {rel}: {e}")

    return ToolSpec(
        name="ViewImage",
        description=(
            "Look at a picture in the repository (png, jpeg, gif, webp). By default a changed picture is shown as one image: the base "
            "version, the head version and the changed pixels in red, with how much differs. `at` (`base`, `head` or a commit) shows one "
            "version alone. `region` ({x, y, width, height} in the shown image's pixels) zooms in. The picture is visible for one turn: "
            "note what you see."
        ),
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "at": {"type": "string", "description": "One version only: `base`, `head` or a commit."},
                "compare": {"type": "boolean", "description": "Base, head and difference (default unless `at`)."},
                "region": {
                    "type": "object",
                    "properties": {k: {"type": "integer"} for k in ("x", "y", "width", "height")},
                },
            },
            "required": ["path"],
        },
        handler=handle,
        read_only=True,
    )
