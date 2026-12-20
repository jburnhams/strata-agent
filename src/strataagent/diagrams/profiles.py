"""What the svg-arm author is given, as a ladder, so that each step's worth can be measured against the one below it.

Jonathan, 2026-12-14: the comparison that matters is against ordinary direct LLM output. The configurations, each adding
one thing to the one before:

| profile          | purpose                      | the author has                                                              |
|------------------|------------------------------|-----------------------------------------------------------------------------|
| `direct_xml`     | the baseline                 | writes SVG itself (whole, a part, a patch), `check`, `render`, `judge`      |
| `monty_strings`  | minimal procedural generation| + `run_python`: Python that builds SVG strings by hand and `emit`s them     |
| `monty_xml`      | structured generation        | + XML helpers on the drawing from code (find, set_attrs, translate, ...)    |
| `monty_domain`   | higher-level abstractions    | + the domain library (shapes, rings, rows, grids, stars, colour mixing)     |
| `monty_inspect`  | iterative verification       | + inspection: lint, measure, compare, check from code, InspectImage/Xml     |

`monty_specialist` (not on the ladder) is `monty_xml` plus `specialist_part`: a specialist model of strata-models draws one element for the author to place.
`full` is everything (and section sub-agents), the product default. `diagram-arms --ladder` runs the five on the same briefs."""

from dataclasses import dataclass
from typing import Literal

CORE = frozenset(
    {
        "write_svg",
        "set_part",
        "patch_svg",
        "remove_part",
        "get_svg",
        "list_parts",
        "render",
        "check",
        "judge",
        "rollback",
    }
)
PYTHON = frozenset({"run_python", "get_python_docs"})
INSPECT = frozenset({"lint", "measure", "compare"})
SECTION = frozenset({"draw_section"})
SPECIALIST = frozenset({"specialist_part"})  # a specialist text-to-SVG model draws one element (diagrams/specialist.py)
# Built-ins the baseline does not get: looking at an artifact again, or into an XML one.
INSPECTION_BUILTINS = frozenset({"InspectImage", "InspectXml"})

HostGroup = Literal["xml", "inspect"]


@dataclass(frozen=True)
class Profile:
    name: str
    purpose: str
    tools: frozenset[str] | None  # None: every tool of the group
    python: bool
    shapes_library: bool  # the domain library is in the Python session
    host: frozenset[HostGroup]  # which tool calls the code can make
    inspection_builtins: bool


PROFILES: dict[str, Profile] = {
    p.name: p
    for p in (
        Profile(
            "full",
            "everything, with section sub-agents (the product default)",
            None,
            True,
            True,
            frozenset({"xml", "inspect"}),
            True,
        ),
        Profile("direct_xml", "baseline: the model writes the SVG itself", CORE, False, False, frozenset(), False),
        Profile(
            "monty_strings",
            "minimal procedural generation: Python builds strings",
            CORE | PYTHON,
            True,
            False,
            frozenset(),
            False,
        ),
        Profile(
            "monty_xml",
            "structured generation: XML helpers on the drawing",
            CORE | PYTHON,
            True,
            False,
            frozenset({"xml"}),
            False,
        ),
        Profile(
            "monty_specialist",
            "monty_xml plus a specialist text-to-SVG model that draws single elements",
            CORE | PYTHON | SPECIALIST,
            True,
            False,
            frozenset({"xml"}),
            False,
        ),
        Profile(
            "monty_domain",
            "higher-level abstractions: the domain library",
            CORE | PYTHON,
            True,
            True,
            frozenset({"xml"}),
            False,
        ),
        Profile(
            "monty_inspect",
            "iterative verification: inspection tools",
            CORE | PYTHON | INSPECT,
            True,
            True,
            frozenset({"xml", "inspect"}),
            True,
        ),
    )
}
LADDER = ("direct_xml", "monty_strings", "monty_xml", "monty_domain", "monty_inspect")
DEFAULT = "full"


def get(name: str | None) -> Profile:
    p = PROFILES.get(name or DEFAULT)
    if p is None:
        raise ValueError(f"There is no profile {name!r}. Profiles: {', '.join(PROFILES)}.")
    return p


def offers(p: Profile, tool: str) -> bool:
    """Whether the author is given `tool` under profile `p`."""
    if tool in SPECIALIST:  # needs a model of strata-models: only a profile that names it, never "every tool"
        return p.tools is not None and tool in p.tools
    return p.tools is None or tool in p.tools
