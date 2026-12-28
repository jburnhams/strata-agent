"""Detailed trees and bushes for a game board, in metres at their real size (the game scales them to its squares).

Foliage is lumpy clumps with leaves standing off them, all in one family of greens, which is what Etch repaints."""

import math
import random

import bmesh
from kit import _add, ball, model, tube
from mathutils import Vector, noise
from plant_1 import BARK, blade, soft

GREENS = ("#5a9e2f", "#6cae2c", "#82c03c")


def clump(at, r, colour, seed, squash=0.85, bumps=0.18, detail=3):
    """A lumpy ball of foliage: an icosphere pushed in and out, shaded smooth."""
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=detail, radius=r)
    for v in bm.verts:
        push = noise.noise(v.co * (2.6 / r) + Vector((seed * 3.1, seed, seed * 1.7)))
        v.co *= 1 + bumps * 2 * push
        v.co.z *= squash
        v.co += Vector(at)
    return soft(_add(bm, colour, "clump"))


def sprigs(at, r, colour, seed, n, length, squash=0.85):
    """Leaves standing off a clump, to break up its outline."""
    rng = random.Random(seed)
    for i in range(n):
        z = 1 - 2 * (i + 0.5) / n
        a = i * 2.39996 + rng.uniform(-0.3, 0.3)
        out = Vector((math.sqrt(1 - z * z) * math.cos(a), math.sqrt(1 - z * z) * math.sin(a), z))
        base = Vector(at) + Vector((out.x, out.y, out.z * squash)) * r * 0.86
        blade(base, out + Vector((0, 0, rng.uniform(-0.2, 0.4))), length, length * 0.62, colour, lift=-0.15, n=3)


def crown(clumps, seed, leaf, per=22, greens=GREENS, detail=3, squash=0.85):
    for i, (at, r) in enumerate(clumps):
        clump(at, r, greens[i % len(greens)], seed + i, squash, detail=detail)
        sprigs(at, r, greens[(i + 1) % len(greens)], seed + i, per, leaf, squash)


def limb(points, r0, r1, colour=BARK, sides=10):
    n = len(points) - 1
    soft(tube(points, [r0 + (r1 - r0) * i / n for i in range(n + 1)], colour, sides))


def roots(r, colour=BARK):
    for i in range(5):
        a = 2 * math.pi * i / 5 + 0.4
        limb([(0, 0, r * 1.6), (math.cos(a) * r * 1.3, math.sin(a) * r * 1.3, 0.05),
              (math.cos(a) * r * 2.4, math.sin(a) * r * 2.4, 0.02)], r * 0.6, r * 0.12, colour, 7)


@model("deciduous tree", "oak")
def oak():
    roots(0.24)
    limb([(0, 0, 0), (0.04, 0, 0.7), (-0.03, 0, 1.3), (0, 0, 1.9)], 0.3, 0.17, sides=14)
    for end in ((1.0, -0.2, 2.25), (-1.05, 0.1, 2.15), (0.2, 0.75, 2.4), (-0.1, -0.6, 2.5)):
        limb([(0, 0, 1.3), (end[0] * 0.5, end[1] * 0.5, 1.85), end], 0.13, 0.05)
    crown([((0, 0, 3.0), 0.9), ((1.0, -0.2, 2.6), 0.66), ((-1.05, 0.1, 2.5), 0.66), ((0.2, 0.7, 2.75), 0.64),
           ((-0.1, -0.65, 2.7), 0.6), ((0.55, 0.1, 3.4), 0.6), ((-0.55, -0.1, 3.4), 0.6)], 3, 0.24, per=24)


@model("deciduous tree", "birch")
def birch():
    bark, mark = "#e9e4da", "#4a443e"
    limb([(0, 0, 0), (0.05, 0, 1.0), (-0.03, 0, 2.0), (0.02, 0, 3.2)], 0.15, 0.05, bark, 14)
    for i, z in enumerate((0.35, 0.75, 1.05, 1.5, 1.85)):
        a = i * 2.4
        r = 0.15 - z * 0.029
        ball(0.045, (math.cos(a) * r + 0.02, math.sin(a) * r, z), mark, scale=(1, 1, 0.3), sides=8)
    for end in ((0.55, 0, 2.5), (-0.5, 0.1, 2.2), (0.1, -0.45, 2.8)):
        limb([(0, 0, end[2] - 0.7), end], 0.05, 0.025, bark, 8)
    crown([((0.02, 0, 3.4), 0.5), ((0.55, 0, 2.6), 0.44), ((-0.52, 0.1, 2.35), 0.46), ((0.12, -0.45, 2.95), 0.4),
           ((-0.25, 0.2, 3.05), 0.42), ((0.3, 0.3, 3.0), 0.36)], 11, 0.2, per=30)


@model("deciduous tree", "willow")
def willow():
    roots(0.2)
    limb([(0, 0, 0), (0.08, 0, 0.8), (0, 0, 1.6), (0, 0, 2.3)], 0.26, 0.13, sides=14)
    crown([((0, 0, 2.85), 0.85), ((0.6, 0, 2.6), 0.55), ((-0.6, 0.05, 2.6), 0.55), ((0, 0.5, 2.6), 0.5),
           ((0, -0.5, 2.6), 0.5)], 21, 0.2, per=10, squash=0.7)
    rng = random.Random(5)
    for i in range(24):  # hanging strands, each with leaves down it
        a = i * 2.39996
        reach = 0.65 + 0.3 * rng.random()
        top = Vector((math.cos(a) * reach * 0.8, math.sin(a) * reach * 0.8, 2.75 + rng.uniform(-0.2, 0.25)))
        out = Vector((math.cos(a), math.sin(a), 0))
        low = rng.uniform(0.7, 1.45)
        pts = [top, top + out * 0.3 - Vector((0, 0, 0.3)), top + out * 0.38 - Vector((0, 0, low))]
        tube(pts, [0.016, 0.012, 0.006], GREENS[0], 5)
        for k in range(1, 6):
            t = k / 6
            p = pts[1].lerp(pts[2], t)
            for s in (-1, 1):
                side = Vector((-out.y, out.x, 0)) * s
                blade(p, side + Vector((0, 0, -1.6)), 0.2, 0.075, GREENS[1 + k % 2], n=3)


@model("deciduous tree", "poplar")
def poplar():
    limb([(0, 0, 0), (0, 0, 0.6), (0, 0, 1.2)], 0.17, 0.11, sides=12)
    crown([((0, 0, 1.55), 0.55), ((0.06, 0, 2.15), 0.6), ((-0.05, 0.02, 2.8), 0.55), ((0.03, 0, 3.4), 0.45),
           ((0, 0, 3.9), 0.32), ((0, 0, 4.25), 0.18)], 31, 0.19, per=34, squash=1.15)


@model("deciduous tree", "apple")
def apple():
    roots(0.18)
    limb([(0, 0, 0), (-0.05, 0, 0.6), (0.03, 0, 1.2)], 0.22, 0.14, sides=12)
    for end in ((0.65, 0, 1.85), (-0.65, 0.1, 1.8), (0.0, -0.4, 2.0)):
        limb([(0, 0, 1.05), end], 0.1, 0.05)
    clumps = [((0, 0, 2.4), 0.82), ((0.7, 0, 2.05), 0.55), ((-0.7, 0.1, 2.0), 0.55), ((0, -0.5, 2.1), 0.5),
              ((0.1, 0.55, 2.15), 0.5)]
    crown(clumps, 41, 0.2, per=20)
    rng = random.Random(9)
    for (x, y, z), r in clumps:
        for _ in range(3):
            a, up = rng.uniform(math.pi, 2 * math.pi), rng.uniform(-0.4, 0.5)
            flat = math.sqrt(1 - up * up)
            soft(ball(0.085, (x + math.cos(a) * flat * r, y + math.sin(a) * flat * r, z + up * r * 0.85), "#e0362c",
                      sides=10))


@model("evergreen tree", "spruce")
def spruce():
    limb([(0, 0, 0), (0, 0, 1.2), (0, 0, 2.4), (0, 0, 3.5)], 0.17, 0.03, sides=12)
    greens = ("#17763a", "#1f8a44", "#2a9a4e")
    for tier in range(8):  # rings of boughs, shorter as they go up
        z = 0.55 + tier * 0.38
        reach = 1.15 * (1 - tier / 9.5)
        n = 11 - tier // 2
        for i in range(n):
            a = 2 * math.pi * i / n + tier * 0.5
            out = Vector((math.cos(a), math.sin(a), -0.28))
            blade((0, 0, z + 0.16), out, reach, reach * 0.55, greens[(tier + i) % 3], lift=0.22, fold=-0.3, n=6)
    for i, (z, r) in enumerate(((0.9, 0.42), (1.6, 0.32), (2.3, 0.22), (3.0, 0.13))):
        clump((0, 0, z), r, greens[i % 3], 50 + i, 1.2, 0.12, 2)
    blade((0, 0, 3.35), (0, 0, 1), 0.55, 0.2, greens[2], up=(1, 0, 0), n=4)
    for k in range(3):
        blade((0, 0, 3.3), (math.cos(k * 2.1) * 0.4, math.sin(k * 2.1) * 0.4, 1), 0.4, 0.16, greens[1], n=4)


def stems(n, height, spread):
    for i in range(n):
        a = 2 * math.pi * i / n
        limb([(0, 0, 0), (math.cos(a) * spread, math.sin(a) * spread, height)], 0.05, 0.02, sides=6)


def bush_body(seed, per=20, greens=GREENS):
    stems(5, 0.45, 0.35)
    clumps = [((0, 0, 0.55), 0.52), ((0.48, 0.05, 0.36), 0.38), ((-0.46, -0.04, 0.38), 0.4),
              ((0.05, -0.4, 0.32), 0.33), ((-0.06, 0.42, 0.34), 0.34)]
    crown(clumps, seed, 0.15, per=per, greens=greens)
    return clumps


def dots(clumps, colour, r, per, seed, scale=(1, 1, 1)):
    """Berries or flower heads set over the top and sides of a bush."""
    rng = random.Random(seed)
    for (x, y, z), big in clumps:
        for _ in range(per):
            a, up = rng.uniform(0, 2 * math.pi), rng.uniform(0.0, 0.9)
            flat = math.sqrt(1 - up * up)
            at = (x + math.cos(a) * flat * big * 1.02, y + math.sin(a) * flat * big * 1.02, z + up * big * 0.9)
            soft(ball(r, at, colour, scale=scale, sides=8))


@model("bush")
def bush():
    bush_body(61, per=34)


@model("bush", "berry")
def berry_bush():
    dots(bush_body(71, per=22), "#d8262f", 0.05, 6, 3)


@model("bush", "flowering")
def flowering_bush():
    clumps = bush_body(81, per=18)
    rng = random.Random(4)
    for (x, y, z), big in clumps:
        for _ in range(4):
            a, up = rng.uniform(0, 2 * math.pi), rng.uniform(0.15, 0.9)
            out = Vector((math.cos(a) * math.sqrt(1 - up * up), math.sin(a) * math.sqrt(1 - up * up), up))
            at = Vector((x, y, z)) + out * big * 0.98
            side = out.orthogonal().normalized()
            for k in range(5):  # five petals round a yellow middle
                d = side.copy()
                d.rotate(__import__("mathutils").Quaternion(out, k * 2 * math.pi / 5))
                blade(at, d + out * 0.25, 0.085, 0.07, "#ffffff", up=out, shape="petal", n=3)
            soft(ball(0.028, at + out * 0.015, "#ffc61a", sides=8))
