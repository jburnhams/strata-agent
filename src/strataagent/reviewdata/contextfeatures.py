"""Features of the pull request's process, the repository it is in and the history before it.

Three groups, each meant to be what was knowable when the pull request was opened or reviewed (never what happened after
the review: comments, merges, time to merge and who took part are outcomes, not inputs). Where GitHub only gives the final
state (force pushes, review requests, assignees, the checks at the head), a record of an old pull request is as of when it
was read, which may be after the review; a record made at review time (`live.py`) is as of then:

- `process`: title, body, branch, commits, checks, requests and timing, read from GitHub (`collect.py` stores the raw
  facts in `RdPr.process_json`; this turns them into numbers).
- `repo`: size, languages, age, activity and conventions (root files, instruction files, workflows) from `RdRepo`.
- `history`: how many pull requests the author and the repository had before this one, and how much review feedback they
  drew, counted from the store itself with a cutoff at this pull request's creation. The judged findings it counts are
  the store's own screening, so these are as noisy as that is."""

import datetime
import json
import math
import re
import statistics
from typing import Any, cast

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from strataagent.models import RdItem, RdPr

_CONVENTIONAL = re.compile(
    r"^(feat|fix|docs|style|refactor|perf|test|build|ci|chore|revert|bump|deps?|release|merge|wip)\b[(:!\s]", re.I
)
_TITLE_WORDS = {
    "fix": r"\b(fix(es|ed)?|bug|hotfix|patch)\b",
    "feature": r"\b(add(s|ed)?|implement(s|ed)?|introduce|support|new)\b",
    "refactor": r"\b(refactor|cleanup|clean up|rename|move|simplif\w+|extract)\b",
    "bump": r"\b(bump|upgrade|update[sd]? (dep|package)|dependabot|renovate)\b",
    "revert": r"\brevert\b",
    "wip": r"\b(wip|draft|do not merge|dnm)\b",
    "security": r"\b(security|vuln\w*|cve|xss|csrf|inject\w*)\b",
    "perf": r"\b(perf\w*|faster|speed|optimi[sz]\w*|cache)\b",
    "test": r"\b(test|tests|coverage|flaky)\b",
    "docs": r"\b(docs?|readme|changelog|typo)\b",
    "breaking": r"\b(breaking|major|migrat\w+)\b",
}
_TITLE_RX = {k: re.compile(v, re.I) for k, v in _TITLE_WORDS.items()}


def _utc(t: str | datetime.datetime | None) -> datetime.datetime | None:
    if t is None or t == "":
        return None
    if isinstance(t, datetime.datetime):
        return t if t.tzinfo else t.replace(tzinfo=datetime.UTC)
    return datetime.datetime.fromisoformat(t.replace("Z", "+00:00"))


def process_features(pr: RdPr, raw: dict[str, Any]) -> dict[str, Any]:
    """The `process` group from the stored raw facts (`raw` is `RdPr.process_json`)."""
    title, body = pr.title, str(raw.get("body") or "")
    created = cast(datetime.datetime, _utc(pr.created))
    commits = cast(list[dict[str, Any]], raw.get("commit_list") or [])
    msgs = [str(c.get("message") or "") for c in commits]
    dates = [d for c in commits if (d := _utc(c.get("date")))]
    checks = cast(dict[str, Any], raw.get("checks") or {})
    branch = str(raw.get("branch") or "")
    out: dict[str, Any] = {
        "title_words": len(title.split()),
        "title_conventional": bool(_CONVENTIONAL.match(title)),
        "title_upper_start": title[:1].isupper(),
        "title_has_ticket": bool(re.search(r"\b[A-Z]{2,}-\d+\b|#\d+", title)),
        "body_lines": body.count("\n") + 1 if body else 0,
        "body_headings": len(re.findall(r"^#{1,4}\s", body, re.M)),
        "body_checklist_items": len(re.findall(r"^\s*[-*]\s\[[ xX]\]", body, re.M)),
        "body_checklist_done": len(re.findall(r"^\s*[-*]\s\[[xX]\]", body, re.M)),
        "body_code_blocks": body.count("```") // 2,
        "body_urls": len(re.findall(r"https?://", body)),
        "body_images": len(re.findall(r"!\[[^\]]*\]\(|<img\b", body)),
        "body_issue_links": len(re.findall(r"(?i)\b(close[sd]?|fix(e[sd])?|resolve[sd]?)\s+#\d+|#\d+", body)),
        "body_mentions_tests": bool(re.search(r"(?i)\b(tests?|pytest|vitest|jest|ran |verified)\b", body)),
        "body_mentions_breaking": bool(re.search(r"(?i)\b(breaking|migration|backwards?[- ]compat\w*)\b", body)),
        "body_is_template_like": body.count("\n") > 5
        and bool(re.search(r"(?i)\b(summary|test plan|what changed|description)\b", body)),
        "branch_prefix": branch.split("/", 1)[0] if "/" in branch else "",
        "branch_bot": bool(re.match(r"(dependabot|renovate|claude|codex|copilot|cursor|devin|jules)/", branch, re.I)),
        "branch_is_default": branch in ("main", "master"),
        "commits_listed": len(commits),
        "commit_msg_median_chars": statistics.median([len(m) for m in msgs]) if msgs else 0,
        "commit_msg_wip": sum(
            1
            for m in msgs
            if re.search(
                r"(?i)\b(wip|fixup|squash|tmp|temp|typo|oops|address(ed)? (review|feedback)|review (fix|comments?))\b",
                m,
            )
        ),
        "commit_merges": sum(1 for c in commits if int(c.get("parents") or 1) > 1),
        "commit_authors": len({str(c.get("author") or "") for c in commits}),
        "commit_span_hours": round((max(dates) - min(dates)).total_seconds() / 3600, 2) if len(dates) > 1 else 0.0,
        "first_commit_to_open_hours": round((created - min(dates)).total_seconds() / 3600, 2) if dates else None,
        "created_hour_utc": created.hour,
        "created_weekday": created.weekday(),
        "created_weekend": created.weekday() >= 5,
        "force_pushes": int(raw.get("force_pushes") or 0),
        "review_requests": int(raw.get("review_requests") or 0),
        "assignees": int(raw.get("assignees") or 0),
        "has_milestone": bool(raw.get("milestone")),
        "closing_issues": int(raw.get("closing_issues") or 0),
        "is_cross_repository": bool(raw.get("cross_repository")),
        "author_association": str(raw.get("association") or ""),
        "locked": bool(raw.get("locked")),
        "check_total": int(checks.get("total") or 0),
        "check_failed": int(checks.get("failed") or 0),
        "check_pending": int(checks.get("pending") or 0),
        "check_success": int(checks.get("success") or 0),
        "check_state": str(checks.get("state") or ""),
        "labels_names": json.loads(pr.labels_json),
    }
    for k, rx in _TITLE_RX.items():
        out[f"title_{k}"] = bool(rx.search(title))
    return out


def repo_features(facts: dict[str, Any], created: datetime.datetime) -> dict[str, Any]:
    """The `repo` group: what the repository was like (as last read; age is measured to this pull request's creation)."""
    langs = cast(dict[str, int], facts.get("languages") or {})
    total = sum(langs.values()) or 1
    top = sorted(langs.items(), key=lambda kv: -kv[1])
    shares = [v / total for _, v in top]
    root = set(cast(list[str], facts.get("root") or []))
    started = _utc(facts.get("created"))
    out: dict[str, Any] = {
        "repo_primary_language": str(facts.get("primary_language") or ""),
        "repo_languages": len(langs),
        "repo_language_entropy": round(-sum(s * math.log2(s) for s in shares if s), 3),
        "repo_top_language_share": round(shares[0], 3) if shares else 0.0,
        "repo_disk_kb": int(facts.get("disk_kb") or 0),
        "repo_stars": int(facts.get("stars") or 0),
        "repo_forks": int(facts.get("forks") or 0),
        "repo_private": bool(facts.get("private")),
        "repo_archived": bool(facts.get("archived")),
        "repo_default_branch_commits": int(facts.get("commits") or 0),
        "repo_open_issues": int(facts.get("open_issues") or 0),
        "repo_open_prs": int(facts.get("open_prs") or 0),
        "repo_age_days": max(0, (cast(datetime.datetime, _utc(created)) - started).days) if started else None,
        "repo_has_tests_dir": bool(root & {"tests", "test", "spec", "__tests__", "e2e"}),
        "repo_has_ci": ".github" in root or ".circleci" in root or ".gitlab-ci.yml" in root,
        "repo_workflows": int(facts.get("workflows") or 0),
        "repo_has_docs_dir": bool(root & {"docs", "doc", "documentation"}),
        "repo_has_claude_md": "CLAUDE.md" in root,
        "repo_has_agents_md": "AGENTS.md" in root,
        "repo_has_contributing": "CONTRIBUTING.md" in root,
        "repo_has_codeowners": "CODEOWNERS" in root or bool(facts.get("codeowners")),
        "repo_has_copilot_instructions": bool(facts.get("copilot_instructions")),
        "repo_instruction_bytes": int(facts.get("instruction_bytes") or 0),
        "repo_root_entries": len(root),
        "repo_has_lockfile": bool(
            root
            & {"package-lock.json", "uv.lock", "yarn.lock", "pnpm-lock.yaml", "Cargo.lock", "poetry.lock", "go.sum"}
        ),
        "repo_is_monorepo_hint": bool(root & {"packages", "apps", "services", "crates", "libs"}),
    }
    for ecosystem, files in (
        ("python", {"pyproject.toml", "setup.py", "requirements.txt"}),
        ("node", {"package.json"}),
        ("rust", {"Cargo.toml"}),
        ("go", {"go.mod"}),
        ("java", {"pom.xml", "build.gradle", "build.gradle.kts"}),
        ("dotnet", {"global.json"}),
    ):
        out[f"repo_eco_{ecosystem}"] = bool(root & files)
    return out


def history_features(s: Session, pr: RdPr) -> dict[str, Any]:
    """The `history` group: counted from the store, using only pull requests created before this one."""
    before = RdPr.created < pr.created
    in_repo = (RdPr.repo == pr.repo) & before
    by_author = in_repo & (RdPr.author == pr.author)
    n_repo = s.scalar(select(func.count()).select_from(RdPr).where(in_repo)) or 0
    n_author = s.scalar(select(func.count()).select_from(RdPr).where(by_author)) or 0
    merged_author = (
        s.scalar(
            select(func.count())
            .select_from(RdPr)
            .where(by_author, RdPr.merged_at.is_not(None), RdPr.merged_at < pr.created)
        )
        or 0
    )
    recent = (
        s.scalar(
            select(func.count())
            .select_from(RdPr)
            .where(in_repo, RdPr.created > pr.created - datetime.timedelta(days=30))
        )
        or 0
    )
    sizes = [
        int(x)
        for x in s.scalars(
            select(RdPr.additions + RdPr.deletions).where(in_repo).order_by(RdPr.created.desc()).limit(50)
        )
    ]
    findings = (
        s.scalar(
            select(func.count())
            .select_from(RdItem)
            .join(RdPr, RdItem.pr_id == RdPr.id)
            .where(in_repo, RdItem.cls == "finding", RdItem.created < pr.created)
        )
        or 0
    )
    own_prs = (
        s.scalar(
            select(func.count(func.distinct(RdItem.pr_id)))
            .join(RdPr, RdItem.pr_id == RdPr.id)
            .where(by_author, RdItem.cls == "finding", RdItem.created < pr.created)
        )
        or 0
    )
    last_days = s.scalar(select(func.max(RdPr.created)).where(in_repo))
    return {
        "hist_repo_prs": n_repo,
        "hist_repo_prs_30d": recent,
        "hist_author_prs": n_author,
        "hist_author_merged": merged_author,
        "hist_author_first_pr": n_author == 0,
        "hist_repo_median_size": statistics.median(sizes) if sizes else None,
        "hist_repo_findings": findings,
        "hist_repo_findings_per_pr": round(findings / n_repo, 3) if n_repo else None,
        "hist_author_prs_with_findings": own_prs,
        "hist_author_finding_rate": round(own_prs / n_author, 3) if n_author else None,
        "hist_days_since_repo_pr": round(
            (cast(datetime.datetime, _utc(pr.created)) - cast(datetime.datetime, _utc(last_days))).total_seconds()
            / 86400,
            2,
        )
        if last_days
        else None,
    }
