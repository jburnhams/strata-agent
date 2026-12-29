import pytest

from strataagent.authoring.kinds import round_spec, round_template
from strataagent.flashtap_rounds import WHAT_A_ROUND_MAY_ASK
from strataagent.roundreview import harness


@pytest.mark.parametrize(
    "prompt",
    [
        round_template.SYSTEM_PROMPT,
        round_spec.SYSTEM_PROMPT,
        harness.SYSTEM_PROMPT,
        round_template.SANITY_PROMPT.format(rule=WHAT_A_ROUND_MAY_ASK, words="", template="", sources="", rounds=""),
        round_spec.SANITY_PROMPT.format(rule=WHAT_A_ROUND_MAY_ASK, spec="", sources="", rounds=""),
    ],
)
def test_every_model_that_writes_or_judges_a_round_is_told_what_it_may_ask(prompt: str) -> None:
    assert WHAT_A_ROUND_MAY_ASK in prompt
