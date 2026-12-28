"""Sea birds for a game's sky, in metres at the size they are on a board of 1 m squares.

The game turns each wing about the body, so body and wing are models of their own; heads are to the front (-y). Each
bird's main colour is one material of both, which is what Etch repaints for another shade."""

from kit import ball, cyl, model
from plant_1 import blade

EYE = "#1c1917"


def eyes(y, z, out):
    for s in (-1, 1):
        ball(0.007, (s * out, y, z), EYE, sides=6)


def beak(y, z, length, r, colour):
    cyl(0.002, length, (0, y - length / 2, z), colour, axis="y", r2=r, sides=8)


def body(main, long=1.9, r=0.045):
    ball(r, (0, 0, 0), main, scale=(0.85, long, 0.8), sides=12)


def tail(main, y, length, width, fork=False):
    if fork:
        for s in (-1, 1):
            blade((0, y - 0.01, 0.004), (s * 0.28, 1, 0.05), length, width * 0.4, main, n=4)
    else:
        blade((0, y - 0.01, 0.004), (0, 1, 0.12), length, width, main, shape="petal", n=4)


def wing(main, tip, span, chord):
    blade((-span / 2, 0, 0), (1, 0, 0), span, chord, main, n=8)
    ball(chord * 0.26, (span * 0.38, 0, 0), tip, scale=(1.7, 0.8, 0.25), sides=8)


@model("puffin body")
def puffin():
    main = "#2b2b33"
    body(main, 1.5, 0.05)
    ball(0.036, (0, -0.006, -0.018), "#fbfaf5", scale=(0.9, 1.6, 0.75), sides=10)
    ball(0.034, (0, -0.072, 0.025), main, sides=10)
    for s in (-1, 1):
        ball(0.022, (s * 0.017, -0.085, 0.022), "#fbfaf5", sides=8)
    beak(-0.094, 0.02, 0.045, 0.019, "#ff7a1c")
    eyes(-0.098, 0.036, 0.022)
    tail(main, 0.07, 0.035, 0.05)


@model("puffin wing")
def puffin_wing():
    wing("#2b2b33", "#14141a", 0.15, 0.065)


@model("tern body")
def tern():
    main = "#cfd6de"
    body(main, 2.2, 0.033)
    ball(0.022, (0, -0.07, 0.016), "#fbfaf5", sides=10)
    ball(0.019, (0, -0.066, 0.027), EYE, scale=(1, 1.2, 0.6), sides=8)
    beak(-0.09, 0.012, 0.038, 0.007, "#e8332a")
    eyes(-0.082, 0.02, 0.017)
    tail(main, 0.06, 0.09, 0.05, fork=True)


@model("tern wing")
def tern_wing():
    wing("#cfd6de", "#4a5261", 0.2, 0.05)


@model("goose body")
def goose():
    main = "#8a6f55"
    body(main, 2.0, 0.056)
    ball(0.042, (0, 0.035, -0.022), "#efe8da", scale=(0.9, 1.4, 0.7), sides=10)
    cyl(0.017, 0.1, (0, -0.125, 0.018), EYE, axis="y", r2=0.022, sides=8)
    ball(0.027, (0, -0.185, 0.022), EYE, scale=(0.9, 1.2, 0.95), sides=10)
    ball(0.016, (0, -0.182, 0.012), "#fbfaf5", scale=(1.75, 0.8, 0.9), sides=8)
    beak(-0.208, 0.018, 0.04, 0.012, "#2e2a28")
    eyes(-0.2, 0.033, 0.018)
    tail(main, 0.105, 0.05, 0.06)


@model("goose wing")
def goose_wing():
    wing("#8a6f55", "#3a2f28", 0.27, 0.095)


@model("pelican body")
def pelican():
    main = "#efe3d0"
    body(main, 1.8, 0.068)
    ball(0.035, (0, -0.13, 0.045), main, sides=10)
    cyl(0.018, 0.07, (0, -0.1, 0.03), main, axis="y", r2=0.03, sides=8)
    cyl(0.008, 0.15, (0, -0.22, 0.038), "#f5b31c", axis="y", r2=0.019, sides=8)
    ball(0.026, (0, -0.19, 0.016), "#f08a2a", scale=(0.7, 2.1, 0.8), sides=10)
    eyes(-0.152, 0.058, 0.025)
    tail(main, 0.12, 0.05, 0.075)


@model("pelican wing")
def pelican_wing():
    wing("#efe3d0", "#2e2a28", 0.34, 0.115)


@model("parrot body")
def parrot():
    main = "#d8352c"
    body(main, 1.6, 0.043)
    ball(0.034, (0, -0.062, 0.022), main, sides=10)
    ball(0.019, (0, -0.082, 0.026), "#fbfaf5", scale=(1.55, 0.9, 0.9), sides=8)
    ball(0.017, (0, -0.098, 0.016), "#f5c542", scale=(0.75, 1.1, 1.15), sides=8)
    eyes(-0.089, 0.036, 0.024)
    for s, colour in ((-1, "#2f6fd8"), (0, "#f5c542"), (1, "#2f6fd8")):
        blade((s * 0.01, 0.05, 0), (s * 0.15, 1, -0.05), 0.13 - abs(s) * 0.03, 0.026, colour, n=5)


@model("parrot wing")
def parrot_wing():
    wing("#d8352c", "#2f6fd8", 0.19, 0.075)
