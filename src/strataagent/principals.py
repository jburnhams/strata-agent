"""Who may answer a gate (agent-design `common.schema.json` `PrincipalSetRule`, `formats.md` §5a).

A run carries a list of rules, and each is resolved when a reply arrives, not when the question was asked, so a
reassigned issue's new assignee can answer and the old one cannot. `principal` is the people allowed to direct the
bot (the review `tag_allow` list, else the repository owner); `requested_by` and `trigger_owner` are whoever asked for
the run; `pr_author`, `issue_reporter` and `issue_assignee` are read from GitHub when the reply arrives; `named` is one
login; `team` is `org/team-slug`, checked against GitHub team membership. The owner at the run page is always allowed:
that is the one authenticated person using this app."""

from typing import Literal

from strata_python.contracts import ApiModel

RuleName = Literal["principal", "requested_by", "issue_assignee", "issue_reporter", "pr_author", "trigger_owner"]


class Named(ApiModel):
    type: Literal["user", "service", "team"] = "user"
    id: str


class NamedRule(ApiModel):
    named: Named


class TeamRule(ApiModel):
    team: str


PrincipalRule = RuleName | NamedRule | TeamRule

DEFAULT_RULES: list[PrincipalRule] = ["principal"]


def describe(rule: PrincipalRule) -> str:
    """The rule in words, for the line that says who may answer."""
    if isinstance(rule, NamedRule):
        return f"`{rule.named.id}`"
    if isinstance(rule, TeamRule):
        return f"members of `{rule.team}`"
    return {
        "principal": "the people allowed to direct this bot",
        "requested_by": "the person who requested the run",
        "trigger_owner": "the person who requested the run",
        "pr_author": "the pull request author",
        "issue_reporter": "the issue reporter",
        "issue_assignee": "the issue assignees",
    }[rule]
