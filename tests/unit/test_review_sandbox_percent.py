"""`review_sandbox_percent`: a whole number from 0 to 100, off by default."""

import pytest

from strataagent import settings


def test_the_percent_setting_takes_whole_numbers_from_0_to_100() -> None:
    assert settings._percent("0") == "0"
    assert settings._percent(" 10% ") == "10"
    assert settings._percent("100") == "100"
    for bad in ("-1", "101", "ten", "2.5", ""):
        with pytest.raises(ValueError, match="review_sandbox_percent"):
            settings._percent(bad)
