"""Labelling pull requests from the judged reviews: the three sets, the grades, and the weak and strong fix signals."""

import datetime
import io
import json
from typing import Any

from sqlalchemy.orm import Session

from strataagent.models import RdFile, RdItem, RdPr
from strataagent.reviewdata import golden

T0 = datetime.datetime(2026, 12, 1, tzinfo=datetime.UTC)


def pr(
    s: Session, number: int, *, title: str = "change", days: float = 0, merged: bool = True, repo: str = "ada/app"
) -> RdPr:
    when = T0 + datetime.timedelta(days=days)
    p = RdPr(
        repo=repo,
        number=number,
        title=title,
        author="ada",
        author_is_bot=False,
        state="merged" if merged else "open",
        draft=False,
        created=when,
        head_sha="a" * 40,
        base_ref="main",
        additions=1,
        deletions=0,
        changed_files=1,
        commits=1,
        body_chars=0,
        labels_json="[]",
        features_json="{}",
        features_version="f2",
        github_updated=when,
        collected=when,
        merged_at=when if merged else None,
    )
    s.add(p)
    s.flush()
    return p


def item(s: Session, p: RdPr, gid: int, reviewer: str, cls: str, **kw: Any) -> RdItem:
    base: dict[str, Any] = {
        "pr_id": p.id,
        "kind": "inline",
        "github_id": gid,
        "reviewer": reviewer,
        "reviewer_is_bot": True,
        "created": T0,
        "body": "x",
        "cls": cls,
        "valid": "unclear",
        "severity": "medium",
        "category": "correctness",
        "path": "a.py",
        "line": 3,
    }
    it = RdItem(**{**base, **kw})
    s.add(it)
    s.flush()
    return it


def test_grade_combines_the_judge_and_the_thread(db_session: Session) -> None:
    p = pr(db_session, 1)
    resolved = item(db_session, p, 1, "bot", "finding", resolved=True)
    outdated = item(db_session, p, 2, "bot", "finding", outdated=True)
    replied = item(db_session, p, 3, "bot", "finding", author_replied=True)
    idle_yes = item(db_session, p, 4, "bot", "finding", valid="yes")
    idle_unclear = item(db_session, p, 5, "bot", "finding")
    resolved_but_invalid = item(db_session, p, 6, "bot", "finding", resolved=True, valid="no")
    review = item(db_session, p, 7, "bot", "finding", kind="review", valid="yes")
    assert [golden.outcome(i) for i in (resolved, outdated, replied, idle_yes, review)] == [
        "addressed",
        "addressed",
        "engaged",
        "ignored",
        "ignored",
    ]
    assert [golden.grade(i) for i in (resolved, outdated, replied)] == ["confirmed"] * 3
    assert golden.grade(idle_yes) == "plausible"
    assert golden.grade(idle_unclear) == "rejected"  # nothing says it was real
    assert golden.grade(resolved_but_invalid) == "rejected"  # the judge's no outweighs a tidy-up click
    assert golden.grade(review) == "plausible"


def test_a_code_change_decides_and_a_resolved_thread_only_stands_in_while_it_is_not_known(db_session: Session) -> None:
    p = pr(db_session, 1)
    changed = item(db_session, p, 1, "bot", "finding", acted="symbol")
    clicked = item(db_session, p, 2, "bot", "finding", acted="none", resolved=True)
    clicked_real = item(db_session, p, 3, "bot", "finding", acted="none", resolved=True, valid="yes")
    answered = item(db_session, p, 4, "bot", "finding", acted="none", resolved=True, author_replied=True)
    left = item(db_session, p, 5, "bot", "finding", acted="none")
    untold = item(db_session, p, 6, "bot", "finding", acted="unknown", resolved=True)
    assert [golden.outcome(i) for i in (changed, clicked, clicked_real, answered, left, untold)] == [
        "addressed", "claimed", "claimed", "engaged", "ignored", "addressed",
    ]  # fmt: skip
    # A click with no change is no proof: the finding needs the judge's yes, like one nobody touched.
    assert [golden.grade(i) for i in (changed, clicked, clicked_real)] == ["confirmed", "rejected", "plausible"]


def test_findings_clean_and_own_sets(db_session: Session) -> None:
    found = pr(db_session, 1)
    item(db_session, found, 1, "codex", "finding", resolved=True)
    item(db_session, found, 2, "strata-agent", "finding", resolved=True)  # ours: labelled, never gold
    only_ours = pr(db_session, 2)
    item(db_session, only_ours, 3, "strata-agent", "finding", resolved=True)
    clean = pr(db_session, 3)
    item(db_session, clean, 4, "codex", "no_issues", kind="comment")
    clean_but_open = pr(db_session, 4, merged=False)
    item(db_session, clean_but_open, 5, "codex", "no_issues", kind="comment")
    mixed = pr(db_session, 5)
    item(db_session, mixed, 6, "codex", "no_issues", kind="comment")
    item(db_session, mixed, 7, "gemini", "finding", valid="yes")
    rejected_only = pr(db_session, 6)
    item(db_session, rejected_only, 8, "codex", "no_issues", kind="comment")
    item(db_session, rejected_only, 9, "gemini", "finding", valid="no")
    own_comment = item(db_session, found, 10, "ada", "finding")  # the author's own comment is not a review
    assert own_comment.reviewer == "ada"

    by = {lab.number: lab for lab in golden.build(db_session)}
    assert by[1].sets == ["findings"]
    assert [f.own for f in by[1].findings] == [False, True]
    assert len(by[1].findings) == 2  # the author's comment is left out
    assert by[2].sets == []  # only our own finding: no third-party gold
    assert by[3].sets == ["clean"]
    assert by[3].clean_by == ["codex"]
    assert by[4].sets == []  # not merged: not a clean example
    assert by[5].sets == ["findings"]
    assert by[6].sets == ["clean"]  # the only finding was rejected, so a reviewer read it and found nothing real

    summ = golden.summary(list(by.values()))
    assert summ["sets"] == {"findings": 2, "clean": 2}
    assert summ["gold_findings"] == {"confirmed": 1, "plausible": 1, "rejected": 1}
    codex = next(r for r in summ["reviewers"] if r["reviewer"] == "codex")
    assert codex["confirmed_share"] == 1.0


def test_needed_a_fix_by_revert_and_by_overlapping_lines(db_session: Session) -> None:
    a = pr(db_session, 10, title="Add cache")
    b = pr(db_session, 11, title="Fix cache eviction", days=3)
    c = pr(db_session, 12, title="Fix config typo", days=4)
    cfg = pr(db_session, 19, title="Add settings", days=3)
    cfg_fix = pr(db_session, 20, title="Fix settings doc", days=5)
    d = pr(db_session, 13, title="Add retries", days=1)
    pr(db_session, 14, title='Revert "Add retries" (#13)', days=8)
    far = pr(db_session, 15, title="Fix cache again", days=60)
    other = pr(db_session, 16, title="Fix cache", days=2, repo="ada/other")
    e = pr(db_session, 17, title="Add logging", days=5)
    f = pr(db_session, 18, title="Fix logging format", days=6)
    patches = [
        (a, {"cache.py": "@@ -8,3 +10,11 @@\n+x\n"}),  # the new code sits at lines 10-20
        (b, {"cache.py": "@@ -12,3 +12,3 @@\n-y\n+z\n", "x.py": "@@ -1 +1 @@\n"}),  # and this fix changes lines 12-14
        (c, {"cfg.py": "@@ -1 +1 @@\n"}),
        (cfg, {"docs/settings.md": "@@ -1,2 +1,9 @@\n"}),
        (cfg_fix, {"docs/settings.md": "@@ -2,1 +2,1 @@\n"}),  # the same lines of a document: not code
        (d, {"retry.py": "@@ -1,2 +1,9 @@\n"}),
        (far, {"cache.py": "@@ -12,3 +12,3 @@\n"}),
        (other, {"cache.py": "@@ -12,3 +12,3 @@\n"}),
        (e, {"log.py": "@@ -1,2 +1,9 @@\n"}),
        (f, {"log.py": "@@ -80,2 +80,2 @@\n"}),  # the same file but lines far away
    ]
    for p, paths in patches:
        for path, patch in paths.items():
            db_session.add(
                RdFile(
                    pr_id=p.id, path=path, status="modified", additions=1, deletions=0, patch=patch, previous_path=""
                )
            )
    for p in (a, d, e, c):
        item(db_session, p, p.number, "codex", "no_issues", kind="comment")
    db_session.commit()
    by = {lab.number: lab for lab in golden.build(db_session)}
    assert by[10].sets == ["clean", "needed_a_fix"]
    assert by[10].fix == {"pr": 11, "how": "lines", "sure": "medium", "files": ["cache.py"]}
    assert by[13].fix is not None
    assert by[13].fix["how"] == "revert"
    assert by[13].fix["sure"] == "strong"
    assert by[13].fix["pr"] == 14
    assert "needed_a_fix" in by[13].sets
    assert by[17].fix == {"pr": 18, "how": "same_files", "sure": "weak", "files": ["log.py"]}
    assert by[17].sets == ["clean"]
    assert (
        19 not in by or "needed_a_fix" not in by[19].sets
    )  # a fix of a document only is not a fix of code  # a shared file alone is recorded but is not a member of the set
    assert not any(lab.fix and lab.fix["pr"] in (15, 16) for lab in by.values())  # outside the window, other repository


def test_hunk_ranges_reads_the_header_forms() -> None:
    old, new = golden.hunk_ranges("@@ -1 +1 @@\n@@ -10,0 +11,4 @@ def f():\n@@ -20,5 +25,0 @@\n")
    assert old == [(1, 1), (10, 10), (20, 24)]
    assert new == [(1, 1), (11, 14), (25, 25)]


def test_clean_needs_a_verdict_or_two_readers(db_session: Session) -> None:
    one_reader = pr(db_session, 1)
    item(db_session, one_reader, 1, "coderabbit", "summary", kind="comment")
    two_readers = pr(db_session, 2)
    item(db_session, two_readers, 2, "coderabbit", "summary", kind="comment")
    item(db_session, two_readers, 3, "gemini", "summary", kind="comment")
    skipped = pr(db_session, 3)
    item(db_session, skipped, 4, "codex", "skipped", kind="comment")
    item(db_session, skipped, 5, "gemini", "skipped", kind="comment")
    by = {lab.number: lab for lab in golden.build(db_session)}
    assert by[1].sets == []
    assert by[2].sets == ["clean"]
    assert 3 not in by or by[3].sets == []  # a review that was skipped is not a read


def test_dump_writes_one_json_line_each(db_session: Session) -> None:
    p = pr(db_session, 1)
    item(db_session, p, 1, "codex", "finding", resolved=True)
    out = io.StringIO()
    assert golden.dump(golden.build(db_session), out) == 1
    row = json.loads(out.getvalue())
    assert row["version"] == golden.LABEL_VERSION
    assert row["sets"] == ["findings"]
    assert row["findings"][0]["grade"] == "confirmed"


def test_clean_is_not_blocked_by_a_rejected_finding_but_is_by_review_text(db_session: Session) -> None:
    rejected = pr(db_session, 1)
    item(db_session, rejected, 1, "coderabbit", "summary", kind="comment")
    item(db_session, rejected, 2, "gemini", "summary", kind="comment")
    item(db_session, rejected, 3, "gemini", "finding", valid="no")
    wrapper = pr(db_session, 2)
    item(db_session, wrapper, 4, "coderabbit", "summary", kind="comment")
    item(db_session, wrapper, 5, "gemini", "review_text", kind="review")
    by = {lab.number: lab for lab in golden.build(db_session)}
    assert by[1].sets == ["clean"]  # a rejected finding is not a real one
    assert by[2].sets == []  # a review body may hold findings nobody read: one reader left, not two


def test_build_can_be_limited_to_several_repositories(db_session: Session) -> None:
    for repo in ("ada/a", "ada/b", "ada/c"):
        p = pr(db_session, 1, repo=repo)
        item(db_session, p, hash(repo) % 1000, "codex", "finding", resolved=True)
    assert {lab.repo for lab in golden.build(db_session, repos={"ada/a", "ada/c"})} == {"ada/a", "ada/c"}
    assert len(golden.build(db_session)) == 3
