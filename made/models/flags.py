"""Every country's flag on a pole. The flag itself is the public-domain file Wikimedia Commons serves (made/flags.json
names each and pins its bytes); it is fetched once into made/cache/ and drawn with `rsvg-convert`."""

import hashlib
import json
import math
import subprocess
import time
import urllib.parse
import urllib.request
from pathlib import Path

from kit import ball, cyl, image_mat, mesh, model
from PIL import Image

MADE = Path(__file__).resolve().parent.parent
HEIGHT = 0.6  # the flag's, in metres


def picture(entry):
    """The flag as a PNG, about 384 px wide."""
    cache = MADE / "cache"
    cache.mkdir(exist_ok=True)
    svg = cache / f"{entry['sha1']}.svg"
    if not svg.exists() or hashlib.sha1(svg.read_bytes()).hexdigest() != entry["sha1"]:
        url = "https://commons.wikimedia.org/wiki/Special:FilePath/" + urllib.parse.quote(entry["title"][5:])
        request = urllib.request.Request(url, headers={"User-Agent": "strata-threedee-build/1.0"})
        time.sleep(1.5)  # Commons rate-limits bursts
        with urllib.request.urlopen(request) as reply:
            data = reply.read()
        if hashlib.sha1(data).hexdigest() != entry["sha1"]:
            raise ValueError(f"{entry['title']} has changed on Commons; check it and update flags.json.")
        svg.write_bytes(data)
    png = svg.with_suffix(".png")
    subprocess.run(["rsvg-convert", "-w", "384", "--keep-aspect-ratio", "-o", str(png), str(svg)], check=True)
    return png


def pole(width):
    left = -width / 2
    cyl(0.13, 0.05, (left, 0, 0.025), "#6d7278", sides=16, bevel=0.012)
    cyl(0.018, 1.62, (left, 0, 0.82), "#c9ced3", metal=0.6)
    ball(0.034, (left, 0, 1.65), "#d4af37", metal=0.6, sides=12)
    return left


def flag(entry):
    png = picture(entry)
    with Image.open(png) as im:
        aspect = im.width / im.height
    cloth = image_mat(png)
    if entry["name"] == "flag:nepal":  # not a rectangle: cut to its own outline
        outline = [(0, 0), (1, 0), (0.36, 0.47), (0.95, 0.47), (0, 1)]
        tall = 0.72
        wide = tall * aspect
        left = pole(wide)
        for y, order in ((-0.004, 1), (0.004, -1)):
            face = list(range(len(outline)))[::order]
            verts = [(left + u * wide, y, 1.6 - tall + v * tall) for u, v in outline]
            mesh(verts, [face], uvs=[[outline[i] for i in face]], material=cloth)
        return
    wide = HEIGHT * aspect
    left = pole(wide)
    steps = 20
    top, bottom = 1.6, 1.6 - HEIGHT
    wave = [0.045 * (i / steps) * math.sin(i / steps * math.tau) for i in range(steps + 1)]
    for shift, front in ((-0.004, True), (0.004, False)):  # two sides, each reading the right way from the hoist
        verts, faces, uvs = [], [], []
        for i in range(steps + 1):
            x = left + wide * i / steps
            verts += [(x, wave[i] + shift, bottom), (x, wave[i] + shift, top)]
        for i in range(steps):
            a, b, c, d = 2 * i, 2 * i + 2, 2 * i + 3, 2 * i + 1
            u, v = i / steps, (i + 1) / steps
            face, uv = [a, b, c, d], [(u, 0), (v, 0), (v, 1), (u, 1)]
            if not front:
                face, uv = face[::-1], uv[::-1]
            faces.append(face)
            uvs.append(uv)
        mesh(verts, faces, uvs=uvs, material=cloth)


for _entry in json.loads((MADE / "flags.json").read_text("utf-8")):
    model(_entry["name"])(lambda entry=_entry: flag(entry))
