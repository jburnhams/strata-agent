"""The school year a band of the curriculum is met in, for writers and reviewers of rounds.

"The review / judge agent should be given a target age / school year and asked if the round is an age appropriate way to
test that particular skill" (the owner, 2027-01-01). A band's id means nothing to a model, and its title ("Early Core
Foundations") hardly more; a school year does. The years are read off the curriculum's own links from each band's skills
to the English programmes (EYFS, Key Stage 1, ...). They say who a round is *for*: what a learner gets next is still
decided by what they have shown, never by age."""

from collections.abc import Mapping
from typing import Any, cast

YEARS = {
    "L0.1": "Nursery (age 3 to 4)",
    "L0.2": "Nursery and the start of Reception (age 3 to 5)",
    "L0.3": "Reception (age 4 to 5)",
    "L0.4": "the end of Reception (age 5)",
    "L1.1": "Year 1 (age 5 to 6)",
    "L1.2": "the end of Year 1 and the start of Year 2 (age 6)",
    "L1.3": "Year 2 (age 6 to 7)",
    "L2.1": "Years 3 and 4 (age 7 to 9)",
    "L3.1": "Years 5 and 6 (age 9 to 11)",
    "L4.1": "Years 7 to 9 (age 11 to 14)",
    "L5.1": "Years 10 and 11 (age 14 to 16)",
}

WRITERS = (
    "WHO IT IS FOR. Write for the school year of the skill's band: "
    + "; ".join(f"{band}: {year}" for band, year in YEARS.items())
    + ". Ask the skill as a good teacher of that year would, with the things, numbers and words they would use. The skill "
    "is right for its year; if your round is not, the round reads the skill wrongly, so change the round."
)


def of(kind: Mapping[str, Any]) -> str | None:
    """The school year a kit's kind is for; None for a kit that names no band."""
    band = kind.get("band")
    return YEARS.get(str(cast(Mapping[str, Any], band).get("id") or "")) if isinstance(band, Mapping) else None
