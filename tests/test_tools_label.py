from strataagent.tools import MAX_LABEL, _labelled  # pyright: ignore[reportPrivateUsage]


def test_a_cut_heading_says_so() -> None:
    assert _labelled("a" * MAX_LABEL) == "a" * MAX_LABEL
    assert _labelled("a" * (MAX_LABEL + 1)).endswith("… (cut here)")
