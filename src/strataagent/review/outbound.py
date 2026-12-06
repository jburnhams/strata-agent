"""The outbound text check (agent-design `spec/keel/tools-and-agents.md` §4d, decision "Outbound text", 2026-11-23): every
string that leaves for a pull request passes through here first.

A post is the one write whose effect its readers choose. A model that quotes a log, a comment or the PR's own text can
notify people, close issues, switch off CI or issue commands to other bots just by repeating what it read. The rewrite
keeps the content and removes the effect:

- `@name` mentions are broken with a zero-width space unless `name` is in `mention_allow` (code spans do not notify
  on GitHub, so they are left alone);
- closing keywords followed by an issue reference (`fixes #12`, `closes org/repo#3`) are broken, unless the reference is
  one of `own_refs`;
- CI directives (`[skip ci]`, `skip-checks: true`, `***NO_CI***`) are removed;
- a line that starts with a slash command (`/review`, `/approve`) is put in a code span so no bot runs it;
- `disclosure` goes first, as its own line, so a reader always knows a program wrote this.

Every change is returned as a `Rewrite`, so the run records an `outbound_rewrite` event for each."""

import re
from collections.abc import Iterable
from dataclasses import dataclass

ZWSP = "​"
CODE = re.compile(r"(```.*?```|`[^`\n]+`)", re.DOTALL)
MENTION = re.compile(r"(?<![\w.`/@])@([A-Za-z0-9][A-Za-z0-9-]*(?:/[A-Za-z0-9._-]+)?)")
CLOSING = re.compile(r"\b((?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)[\s:]+)((?:[\w.-]+/[\w.-]+)?#\d+)", re.IGNORECASE)
CI_DIRECTIVE = re.compile(
    r"\[(?:skip ci|ci skip|no ci|skip actions|actions skip)\]|\*\*\*NO_CI\*\*\*|skip-checks:\s*true", re.IGNORECASE
)
SLASH_COMMAND = re.compile(r"^(\s*)(/[A-Za-z][\w-]*.*)$")


@dataclass(frozen=True)
class Rewrite:
    kind: str  # mention | closing_keyword | ci_directive | command_line | disclosure
    before: str


def rewrite_outbound(
    text: str,
    *,
    mention_allow: Iterable[str] = (),
    own_refs: Iterable[str] = (),
    disclosure: str = "",
) -> tuple[str, list[Rewrite]]:
    """`text` with the effects removed, and what was changed. Idempotent: running it again changes nothing."""
    allowed = {m.lower().lstrip("@") for m in mention_allow}
    own = {r.lower() for r in own_refs}
    changes: list[Rewrite] = []

    def mention(m: re.Match[str]) -> str:
        if m.group(1).lower() in allowed:
            return m.group(0)
        changes.append(Rewrite("mention", m.group(0)))
        return f"@{ZWSP}{m.group(1)}"

    def closing(m: re.Match[str]) -> str:
        if m.group(2).lower() in own:
            return m.group(0)
        changes.append(Rewrite("closing_keyword", m.group(0)))
        return f"{m.group(1)}{ZWSP}{m.group(2)}"

    def ci(m: re.Match[str]) -> str:
        changes.append(Rewrite("ci_directive", m.group(0)))
        return ""

    # CI directives first: removing one can join the text around it into a mention or closing keyword (`@[skip ci]user`).
    text = CI_DIRECTIVE.sub(ci, text)
    parts = CODE.split(text)
    # Odd indexes are code spans and fences (the split keeps the delimiters' text): GitHub notifies and links nothing
    # inside them, but a CI directive in a commit-like context still counts, so that rewrite runs everywhere.
    for i in range(0, len(parts), 2):
        part = MENTION.sub(mention, parts[i])
        parts[i] = CLOSING.sub(closing, part)
    joined = "".join(parts)

    lines: list[str] = []
    in_fence = False
    for line in joined.split("\n"):
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
            lines.append(line)
            continue
        m = SLASH_COMMAND.match(line)
        if m and not in_fence:
            changes.append(Rewrite("command_line", line))
            lines.append(f"{m.group(1)}`{m.group(2).strip()}`")
        else:
            lines.append(line)
    out = "\n".join(lines)
    if disclosure and not out.startswith(disclosure):
        changes.append(Rewrite("disclosure", disclosure))
        out = f"{disclosure}\n\n{out}"
    return out, changes
