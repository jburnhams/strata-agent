from hypothesis import given
from hypothesis import strategies as st

from strataagent.review.outbound import ZWSP, rewrite_outbound


def kinds(text: str, **kw: object) -> list[str]:
    return [r.kind for r in rewrite_outbound(text, **kw)[1]]  # type: ignore[arg-type]


def test_mentions_are_broken_unless_allowed() -> None:
    out, changes = rewrite_outbound("ping @octocat and @jburnhams, cc @org/team", mention_allow=["jburnhams"])
    assert f"@{ZWSP}octocat" in out
    assert "@jburnhams" in out
    assert f"@{ZWSP}org/team" in out
    assert [c.kind for c in changes] == ["mention", "mention"]


def test_emails_and_code_are_left_alone() -> None:
    text = "mail " + "ada" + "@" + "host, use `@dataclass`, and\n```\n@decorator\n```"
    assert rewrite_outbound(text)[0] == text


def test_closing_keywords_are_broken_unless_the_reference_is_the_runs_own() -> None:
    out, changes = rewrite_outbound("Fixes #12 and closes octo/app#3", own_refs=["octo/app#3"])
    assert f"Fixes {ZWSP}#12" in out
    assert "closes octo/app#3" in out
    assert [c.kind for c in changes] == ["closing_keyword"]


def test_ci_directives_are_removed() -> None:
    out, changes = rewrite_outbound("done [skip ci] and [CI SKIP] skip-checks: true ***NO_CI***")
    assert out.split() == ["done", "and"]
    assert len(changes) == 4


def test_slash_command_lines_become_code() -> None:
    out, changes = rewrite_outbound("text\n/review all\n  /approve\n```\n/inside fence\n```")
    assert "`/review all`" in out
    assert "  `/approve`" in out
    assert "\n/inside fence\n" in out
    assert [c.kind for c in changes] == ["command_line", "command_line"]


def test_the_disclosure_goes_first_once() -> None:
    out, changes = rewrite_outbound("body", disclosure="_bot_")
    assert out == "_bot_\n\nbody"
    assert changes[-1].kind == "disclosure"
    again, more = rewrite_outbound(out, disclosure="_bot_")
    assert again == out
    assert more == []


@given(st.text(alphabet=st.characters(blacklist_categories=("Cs",)), max_size=300))
def test_rewriting_is_idempotent_and_leaves_no_effect(text: str) -> None:
    once, _ = rewrite_outbound(text, disclosure="_bot_")
    twice, changes = rewrite_outbound(once, disclosure="_bot_")
    assert twice == once
    assert changes == []


def test_removing_a_ci_directive_cannot_build_a_mention_or_closing_keyword() -> None:
    out, _ = rewrite_outbound("@[skip ci]octocat and Fix[skip ci]es #12")
    assert "@octocat" not in out
    assert "Fixes #12" not in out
    assert rewrite_outbound(out)[0] == out  # idempotent
