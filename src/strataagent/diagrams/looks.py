"""Named looks: a colour scheme and a few style rules a whole set of diagrams shares, so they look like one family.

A brief may name a look (`look="child-vivid"`). The look then supplies the background and a palette of roles built the
way the colour research recommends (see ux-research `ux-colour-science.md`): every hue is generated at the same OKLCH
lightness and chroma and varies only in hue, each hue has a light tint and a dark shade so a region, its outline and its
label stay one family, the neutrals are tinted towards the ground instead of grey, and the ink on the ground and on every
base and tint colour is checked in the tests against WCAG 4.5:1. The brief's own palette entries still win and add to it.

A look also carries guidelines (line weight, corner rounding, smallest text, how much detail) that the author reads and
the scorer marks the picture against, so "make it fun for a child" is a defined target and not an adjective.

Looks are looked up leniently (case, spaces, dashes, underscores and a few plain words such as "kids" or "textbook" all
work); an unknown name is refused with the list of looks."""

import math
from dataclasses import dataclass, field

# OKLab (Ottosson). The inverse matrices turn an OKLCH colour into linear sRGB; gamut is mapped by lowering chroma at the
# same lightness and hue, never by clipping channels (clipping shifts the hue).


def _linear_to_srgb(c: float) -> float:
    return 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055


def _srgb_to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _oklch_to_linear(lightness: float, chroma: float, hue: float) -> tuple[float, float, float]:
    a, b = chroma * math.cos(math.radians(hue)), chroma * math.sin(math.radians(hue))
    l_ = lightness + 0.3963377774 * a + 0.2158037573 * b
    m_ = lightness - 0.1055613458 * a - 0.0638541728 * b
    s_ = lightness - 0.0894841775 * a - 1.2914855480 * b
    lc, mc, sc = l_**3, m_**3, s_**3
    return (
        4.0767416621 * lc - 3.3077115913 * mc + 0.2309699292 * sc,
        -1.2684380046 * lc + 2.6097574011 * mc - 0.3413193965 * sc,
        -0.0041960863 * lc - 0.7034186147 * mc + 1.7076147010 * sc,
    )


def oklch_hex(lightness: float, chroma: float, hue: float) -> str:
    """The sRGB hex of an OKLCH colour, its chroma lowered until it fits the gamut."""
    c = chroma
    while True:
        rgb = _oklch_to_linear(lightness, c, hue)
        if all(-0.0005 <= v <= 1.0005 for v in rgb) or c <= 0:
            break
        c -= 0.002
    out = [min(1.0, max(0.0, _linear_to_srgb(max(0.0, v)))) for v in _oklch_to_linear(lightness, max(c, 0), hue)]
    return "#" + "".join(f"{round(v * 255):02x}" for v in out)


def hex_to_oklab(colour: str) -> tuple[float, float, float]:
    """(L, a, b) of a hex colour, the space where distance matches how different two colours look."""
    c = colour.lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    r, g, b = (_srgb_to_linear(int(c[i : i + 2], 16) / 255) for i in (0, 2, 4))
    lm = 0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b
    mm = 0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b
    sm = 0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b
    l_, m_, s_ = lm ** (1 / 3), mm ** (1 / 3), sm ** (1 / 3)
    return (
        0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_,
        1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_,
        0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_,
    )


def distance(a: str, b: str) -> float:
    """How far apart two hex colours look, OKLab distance times 100 (about 2 is the least a person notices)."""
    la, aa, ba = hex_to_oklab(a)
    lb, ab, bb = hex_to_oklab(b)
    return 100 * math.sqrt((la - lb) ** 2 + (aa - ab) ** 2 + (ba - bb) ** 2)


def contrast(a: str, b: str) -> float:
    """WCAG contrast ratio of two hex colours (1 to 21)."""

    def lum(colour: str) -> float:
        c = colour.lstrip("#")
        if len(c) == 3:
            c = "".join(ch * 2 for ch in c)
        r, g, bl = (_srgb_to_linear(int(c[i : i + 2], 16) / 255) for i in (0, 2, 4))
        return 0.2126 * r + 0.7152 * g + 0.0722 * bl

    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def nearest(colour: str, palette: dict[str, str]) -> tuple[str, str]:
    """The (role, hex) of the palette entry that looks closest to `colour`."""
    role = min(palette, key=lambda r: distance(colour, palette[r]))
    return role, palette[role]


def text_on(fill: str, palette: dict[str, str]) -> str:
    """Of the palette's ink and paper, the one that reads better on `fill` (the ink when they tie)."""
    options = [palette[k] for k in ("ink", "paper") if k in palette] or ["#000000", "#ffffff"]
    return max(options, key=lambda c: contrast(c, fill))


@dataclass(frozen=True)
class Look:
    """A named look: its colours and the rules its pictures follow."""

    name: str
    summary: str
    aliases: tuple[str, ...]
    ground: str
    palette: dict[str, str]
    guidelines: tuple[str, ...]
    avoid: tuple[str, ...] = field(default=())
    # The scorer's one-sentence version, asked as the "look" item of the fidelity score.
    standard: str = ""
    # A picture in this look is stored without its ground, like an emoji, so it sits on whatever page shows it.
    transparent: bool = False
    # Checks a picture in this look has to pass, which the judge can cite; `lines` only advise the author.
    requirements: tuple[str, ...] = ()
    # The judge's reading of a kept drawing also asks an art director to find fault and measures CLIP (`critic.py`).
    critic: bool = False
    # The palette is what to reach for, not a rule: a real thing has colours no short list holds (a snail's grey-brown).
    open_palette: bool = False

    def lines(self) -> list[str]:
        """The look as the author reads it."""
        out = [f"Look: {self.name}: {self.summary}"]
        out += [f"- {g}" for g in self.guidelines]
        out += [f"- Avoid: {a}" for a in self.avoid]
        return out

    def score_item(self) -> str:
        """What the scorer marks the picture against."""
        return f"{self.name}: {self.summary} " + " ".join(g.rstrip(".") + "." for g in self.guidelines)


def _ramp(
    hues: dict[str, float],
    base: tuple[float, float],
    light: tuple[float, float],
    dark: tuple[float, float],
    lifted: dict[str, float] | None = None,
) -> dict[str, str]:
    """Each named hue at one shared lightness and chroma, with its light tint and dark shade. Yellows only look yellow
    when lighter than the rest (at the shared lightness they turn mustard), so `lifted` raises a named hue's base."""
    out: dict[str, str] = {}
    for name, h in hues.items():
        out[name] = oklch_hex((lifted or {}).get(name, base[0]), base[1], h)
        out[f"{name}-light"] = oklch_hex(light[0], light[1], h)
        out[f"{name}-dark"] = oklch_hex(dark[0], dark[1], h)
    return out


def _neutrals(h: float, ground_l: float, ink_l: float, soft_l: float, c: float = 0.012) -> dict[str, str]:
    """Ground, paper, ink and a quiet line colour, all tinted towards one hue instead of grey."""
    return {
        "ground": oklch_hex(ground_l, c, h),
        "paper": oklch_hex(0.995, c / 3, h),
        "ink": oklch_hex(ink_l, c * 2.5, h),
        "line": oklch_hex(soft_l, c * 2, h),
    }


# Hues and tones taken from the Noto emoji set (most used fills 2026-12: #F44336, #FFCA28, #689F38, #40C4FF, #6D4C41).
_CHILD_HUES: dict[str, float] = {
    "red": 30,
    "orange": 52,
    "yellow": 85,
    "green": 135,
    "teal": 205,
    "blue": 245,
    "purple": 295,
    "pink": 0,
}
_CHILD = {
    **_neutrals(250, 0.99, 0.27, 0.62, 0.008),
    **_ramp(_CHILD_HUES, base=(0.67, 0.21), light=(0.9, 0.08), dark=(0.51, 0.18), lifted={"yellow": 0.86}),
    # Wood, fur, soil, skin and metal: what a picture of a real thing is mostly made of besides the bright hues.
    **_ramp({"brown": 45}, base=(0.46, 0.07), light=(0.88, 0.055), dark=(0.33, 0.05)),
    **_ramp({"tan": 70}, base=(0.78, 0.075), light=(0.94, 0.04), dark=(0.52, 0.08)),
    **_ramp({"grey": 235}, base=(0.72, 0.03), light=(0.91, 0.015), dark=(0.42, 0.03)),
}
_EDU_HUES: dict[str, float] = {
    "red": 25,
    "orange": 60,
    "gold": 95,
    "green": 150,
    "teal": 195,
    "blue": 245,
    "violet": 295,
}
_EDU = {
    **_neutrals(240, 0.985, 0.26, 0.6, 0.008),
    **_ramp(_EDU_HUES, base=(0.66, 0.11), light=(0.94, 0.04), dark=(0.42, 0.1), lifted={"gold": 0.8}),
}
_SOFT_HUES: dict[str, float] = {"rose": 10, "peach": 50, "butter": 95, "mint": 160, "sky": 225, "lavender": 290}
_SOFT = {
    **_neutrals(280, 0.98, 0.34, 0.7, 0.01),
    **_ramp(_SOFT_HUES, base=(0.82, 0.09), light=(0.95, 0.035), dark=(0.5, 0.09)),
}
_TECH_HUES: dict[str, float] = {"blue": 255, "orange": 55, "green": 150, "red": 25}
_TECH = {
    **_neutrals(255, 0.99, 0.24, 0.6, 0.006),
    **_ramp(_TECH_HUES, base=(0.54, 0.14), light=(0.95, 0.03), dark=(0.38, 0.11)),
}


LOOKS: dict[str, Look] = {
    look.name: look
    for look in (
        Look(
            name="child-vivid",
            summary="a bright, chunky, friendly emoji picture, in the style of Google's Noto emoji, clear to a young child.",
            aliases=("child", "children", "kid", "kids", "fun", "vivid", "playful", "young", "emoji", "noto-style"),
            ground=_CHILD["ground"],
            palette=_CHILD,
            guidelines=(
                "No outlines: never give a filled shape an `ink` or black stroke; parts stand apart by their colours.",
                "Make each main part three tones of one hue: the base colour, a `-dark` shade as a crescent or band along its lower or right side, and a small `-light` or `paper` highlight stroke near its top left (a `clipPath` keeps shading inside the shape).",
                "Draw big, chunky, rounded forms with smooth curves (`path` with curves), slightly exaggerated; the subject fills about nine tenths of the picture.",
                "Draw the thing itself in its most recognisable view (often three quarters or front), with the few details that make it unmistakable (a stem and leaf, a dial's ticks, window panes); no ground, scenery or background shapes unless the brief asks.",
                "An animal or character has a simple face: dark oval eyes with a tiny `paper` glint and a small nose or mouth.",
                "Lines are only for thin details (whiskers, clock hands, spokes), in a `-dark` shade with round caps.",
                "Print any labels large (at least 22 px) in `ink`, on empty ground.",
            ),
            avoid=(
                "black outlines around shapes",
                "flat one-tone shapes with no shade or highlight",
                "muted or washed-out colours",
                "bare geometric stand-ins (plain circles and rectangles)",
                "tiny detail",
            ),
            standard="it would sit unnoticed among Google's Noto emoji: glossy, shaded, chunky and instantly clear",
            transparent=True,
            critic=True,
            open_palette=True,
            requirements=(
                "Shaded like an emoji: every main part shows its base colour, a darker shade of it along one side and a "
                "small light highlight, not one flat tone",
                "No dark or black outline runs round any shape",
                "The subject is large: it spans at least four fifths of the picture's width or height",
            ),
        ),
        Look(
            name="educational",
            summary="clear and friendly, a good textbook or lesson figure: honest colour and every part easy to name.",
            aliases=("education", "textbook", "lesson", "learning", "school", "teaching", "clear"),
            ground=_EDU["ground"],
            palette=_EDU,
            guidelines=(
                "Colour carries meaning: the same kind of thing is always the same hue, and each hue appears with a reason a reader can see.",
                "Outline shapes with a medium (2 px) line in the `-dark` shade of their own fill, or `ink` for main outlines; round the corners a little (rx 6 to 8).",
                "Fill with base colours and `-light` tints; keep text and lines in `ink` or the `-dark` shades.",
                "Print labels at 16 px or larger, close to what they name, with a short leader line where they cannot touch it.",
                "Show the real structure faithfully; add detail only where it teaches something.",
                "Keep the picture balanced with clear reading order and even spacing.",
            ),
            avoid=(
                "decoration that teaches nothing",
                "colours that mean different things",
                "labels far from their part",
            ),
            standard="a teacher would put it in a lesson: accurate, uncluttered, colour used to explain",
        ),
        Look(
            name="soft-pastel",
            summary="gentle, calm and warm, like a picture book: soft colours, rounded forms, no harsh contrast.",
            aliases=("soft", "pastel", "storybook", "gentle", "calm", "warm", "picture-book"),
            ground=_SOFT["ground"],
            palette=_SOFT,
            guidelines=(
                "Use the soft base colours and `-light` tints for most shapes; keep `-dark` for small accents and line work.",
                "Outline with a thin to medium (2 px) line in the `-dark` shade of the fill; round corners generously.",
                "Print labels at 18 px or larger in `ink`.",
                "Keep contrast gentle but every label readable; keep shapes simple and rounded.",
            ),
            avoid=("saturated primary colours", "black outlines", "sharp corners"),
            standard="calm, soft and cohesive, like a picture-book page",
        ),
        Look(
            name="clean-technical",
            summary="precise and neutral: one blue for emphasis, orange for attention, thin exact lines.",
            aliases=("technical", "clean", "minimal", "plain", "neutral", "diagram", "engineering"),
            ground=_TECH["ground"],
            palette=_TECH,
            guidelines=(
                "Use `ink` and `line` for structure, `-light` tints for areas, and a base colour only to emphasise.",
                "Outline with a thin (1.5 px) line; square or slightly rounded corners (rx 2 to 4); align things to a grid.",
                "Print labels at 14 px or larger in `ink`.",
                "Use at most two base hues in a picture.",
            ),
            avoid=("decoration", "gradients", "more than two accent hues"),
            standard="precise, restrained and aligned, with colour used only to emphasise",
        ),
    )
}


def _key(name: str) -> str:
    return "".join(ch for ch in name.lower() if ch.isalnum())


def resolve(name: str) -> Look:
    """The look called `name` (case, spaces, dashes and underscores do not matter, plain-word aliases work), or a
    ValueError that lists the looks."""
    wanted = _key(name)
    for look in LOOKS.values():
        if wanted == _key(look.name) or wanted in {_key(a) for a in look.aliases}:
            return look
    listing = "; ".join(f"{look.name} ({look.summary.split(':')[0]})" for look in LOOKS.values())
    raise ValueError(f"unknown look {name!r}. The looks are: {listing}. Leave look empty for none.")
