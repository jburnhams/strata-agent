import io
import re
import urllib.error
import urllib.request
from email.message import Message

import pytest

from strataagent import saferegex, service


def test_saferegex_says_why_a_pattern_cannot_run(monkeypatch: pytest.MonkeyPatch) -> None:
    assert saferegex.lines("b", 0, "a\nb") == [2]
    assert saferegex.spans("b", 0, [("t", "abb")]) == {"t": [(1, 2), (2, 3)]}
    assert "not a valid" in str(saferegex.spans("(", 0, [("t", "a")]))
    monkeypatch.setattr(saferegex, "TIMEOUT_S", 0.5)
    assert "took longer" in str(saferegex.lines("(a+)+$", re.M, "a" * 40 + "!"))
    monkeypatch.setattr(saferegex, "MAX_TOTAL_CHARS", 1)
    assert "too much text" in str(saferegex.lines("a", 0, "aa"))


def test_the_service_call_says_what_went_wrong(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(service.ServiceError, match="http"):
        service.call("file:///etc")

    answers = iter(
        [
            io.BytesIO(b'{"ok": true}'),
            urllib.error.HTTPError("http://x", 409, "no", Message(), io.BytesIO(b"busy")),
            OSError("refused"),
        ]
    )

    def urlopen(*_a: object, **_k: object) -> io.BytesIO:
        got = next(answers)
        if isinstance(got, Exception):
            raise got
        return got

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    assert service.call("http://x", {"a": 1}) == {"ok": True}
    with pytest.raises(service.ServiceError, match=r"409.*busy"):
        service.call("http://x")
    with pytest.raises(service.ServiceError, match="Cannot reach"):
        service.call("http://x")
