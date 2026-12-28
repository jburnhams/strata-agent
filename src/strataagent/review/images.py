"""Pictures through the reading tools: `ReadFile` on a png, jpeg, gif or webp shows it, and `FileDiff` shows it before and after.

Why: a pull request that changes PNG baselines gave the reviewer nothing to check ("binary file"), and two reviews ended saying so (problem
reports, December 2026). `FileDiff` gives one picture: the base version, the head version and the pixels that differ. Only for a reviewer whose model takes images;
otherwise the tools answer as they did."""

import io
import tempfile
from pathlib import Path
from typing import Any, cast

from PIL import Image, ImageChops, ImageDraw, UnidentifiedImageError
from strata_python.gitrepo import CheckoutError

from strataagent import repogit
from strataagent.builtins import make_inspect_image_tool
from strataagent.repotools import RepoView, err, safe_path
from strataagent.tools import ToolContext, ToolResult, ToolSpec

SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".webp")
# Reviewer models that take a picture in a tool result. Others would refuse the whole request, so they are not offered the tool.
VISION_MODELS = ("codex/", "claude-code/", "agy/", "claude-", "gemini-")
MAX_IMAGE_BYTES = 8_000_000
MAX_PIXELS = 40_000_000
PANEL_GAP = 16
MAX_SHOWN = 4
LABEL_HEIGHT = 16


def sees_images(model: str) -> bool:
    return model.startswith(VISION_MODELS)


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


def is_picture(path: object) -> bool:
    return isinstance(path, str) and path.strip().lower().endswith(SUFFIXES)


def merged(results: list[tuple[str, ToolResult]]) -> ToolResult:
    """Several answers as one, each under its name, keeping the pictures of every one."""
    if len(results) == 1:
        return results[0][1]
    return ToolResult(
        text="\n\n".join(f"=== {name}\n{r.text}" for name, r in results),
        is_error=all(r.is_error for _, r in results),
        truncated=any(r.truncated for _, r in results),
        image_refs=[i for _, r in results for i in r.image_refs],
        pinned_image_refs=[i for _, r in results for i in r.pinned_image_refs],
        artifacts=[x for _, r in results for x in r.artifacts],
    )


_INSPECT = make_inspect_image_tool()


def show(ctx: ToolContext, ws: RepoView, args: dict[str, Any], *, compare: bool) -> ToolResult:
    """The picture at `path`: one version (`at`, the head by default), or with `compare` base, head and difference."""
    found = safe_path(ws.co.path, str(args.get("path") or "").strip())
    if isinstance(found, str):
        return err(found)
    rel = found[1]

    def shown(data: bytes, note: str) -> ToolResult:
        with tempfile.TemporaryDirectory(prefix="strata-image-") as tmp:
            path = Path(tmp) / "picture.png"
            path.write_bytes(data)
            region = args.get("region")
            got = _INSPECT.handler(ctx, {"id": str(path), **({"region": region} if region else {})})
        if not got.is_error:
            got.text = f"{note}\n{got.text}"
        return got

    def png(im: Image.Image) -> bytes:
        out = io.BytesIO()
        im.save(out, "PNG")
        return out.getvalue()

    try:
        only = ""
        at = str(args.get("at") or args.get("ref") or "").strip()
        if compare:
            before, after = _bytes_of(ws, rel, ws.co.base_sha), _bytes_of(ws, rel, ws.co.head_sha)
            if before is not None and after is not None:
                sheet, what = side_by_side(_open(before), _open(after))
                return shown(png(sheet), f"{rel}: {what}")
            at = "base" if after is None else "head"
            only = " (only version: the pull request adds or removes it)"
        ref = repogit.resolve_ref(ws.co, at or "head")
        if isinstance(ref, str):
            return err(ref)
        data = _bytes_of(ws, rel, ref[0])
        if data is None:
            return err(f"{rel} does not exist at {ref[1]}.")
        return shown(png(_open(data)), f"{rel} at {ref[1]}{only}")
    except (ValueError, UnidentifiedImageError, CheckoutError, OSError, KeyError) as e:
        # A Git LFS pointer or a damaged file ends here.
        return err(f"cannot view {rel}: {e}")


def with_pictures(spec: ToolSpec, ws: RepoView, *, compare: bool, says: str) -> ToolSpec:
    """`spec` (ReadFile or FileDiff) that shows a picture instead of refusing it, one or several (`paths`) at a time."""

    def handle(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        many = args.get("paths")
        if isinstance(many, list) and any(is_picture(p) for p in cast(list[Any], many)):
            items = [str(p) for p in cast(list[Any], many)]
            results = [(p, handle(ctx, {**args, "paths": None, "path": p})) for p in items[:MAX_SHOWN]]
            if len(items) > MAX_SHOWN:
                results.append(("not shown", ToolResult(text=", ".join(items[MAX_SHOWN:]) + ": ask for these again.")))
            return merged(results)
        if is_picture(args.get("path")):
            return show(ctx, ws, args, compare=compare)
        return spec.handler(ctx, args)

    params = dict(spec.parameters)
    params["properties"] = {
        **cast(dict[str, Any], params["properties"]),
        "region": {
            "type": "object",
            "description": "For a picture: zoom into this part, in the shown image's pixels.",
            "properties": {k: {"type": "integer"} for k in ("x", "y", "width", "height")},
        },
    }
    return ToolSpec(
        name=spec.name,
        aliases=spec.aliases,
        description=f"{spec.description} {says}",
        parameters=params,
        handler=handle,
        read_only=spec.read_only,
    )


READ_SAYS = "A picture (png, jpeg, gif, webp) is shown to you, visible for one turn: note what you see."
DIFF_SAYS = "A picture is shown as one image: the base version, the head version and the changed pixels in red, with how much differs."
