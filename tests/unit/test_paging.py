import datetime

import pytest

from strataagent.paging import decode_cursor, encode_cursor


@pytest.mark.parametrize(
    "value",
    [3, 2.5, "owner/name", datetime.datetime(2026, 12, 12, 1, 2, 3, tzinfo=datetime.UTC)],
)
def test_a_cursor_carries_the_sort_value_and_the_id(value: object) -> None:
    assert decode_cursor(encode_cursor(value, 41)) == (value, 41)


@pytest.mark.parametrize("bad", ["", "not-base64!", "e30=", "eyJ0IjoieCIsInYiOjEsImlkIjoxfQ=="])
def test_a_cursor_this_list_did_not_give_out_is_refused(bad: str) -> None:
    with pytest.raises(ValueError, match="not a cursor"):
        decode_cursor(bad)
