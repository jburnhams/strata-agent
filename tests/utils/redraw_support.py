"""Pictures for the redraw tests."""

import io

from PIL import Image, ImageDraw


def png(im: Image.Image) -> bytes:
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


def picture() -> bytes:
    """A small stand-in for a still: patterned ground, a plain sheet, a dark panel."""
    im = Image.new("RGB", (160, 120), (200, 170, 120))
    d = ImageDraw.Draw(im)
    for y in range(6, 120, 20):
        for x in range(6, 160, 24):
            d.ellipse((x - 4, y - 4, x + 4, y + 4), fill=(150, 40, 40))
    d.rectangle((50, 20, 110, 100), fill=(245, 245, 240))
    d.rectangle((60, 30, 100, 60), fill=(20, 40, 90))
    return png(im)


def balloons() -> bytes:
    """A pale ground with a grid of dots in two colours and a sheet lying on it."""
    im = Image.new("RGB", (240, 180), (190, 186, 180))
    d = ImageDraw.Draw(im)
    for row, y in enumerate(range(15, 180, 30)):
        for x in range(15, 240, 30):
            d.ellipse((x - 5, y - 7, x + 5, y + 7), fill=(160, 60, 60) if row % 2 else (60, 60, 160))
    d.rectangle((70, 50, 170, 130), fill=(150, 150, 150))
    return png(im)


def card() -> bytes:
    """Dots on a ground, a sheet, a two-colour panel on it and some dark strokes."""
    im = Image.open(io.BytesIO(balloons())).convert("RGB")
    d = ImageDraw.Draw(im)
    d.rectangle((70, 50, 170, 130), fill=(225, 222, 215))
    d.rectangle((75, 55, 105, 85), fill=(30, 60, 120))
    d.ellipse((82, 62, 98, 78), fill=(220, 180, 60))
    for x in (115, 128, 141, 154):
        d.line((x, 100, x, 120), fill=(25, 25, 35), width=3)
    return png(im)
