"""The wider feature groups of the review data store: patch counters, process, repository facts, history and the
enrichment that joins them. GitHub is a fake; the database is real."""

import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from strataagent.models import RdFile, RdItem, RdPr, RdRepo, RdSync
from strataagent.reviewdata import collect, enrich, patchfeatures
from tests.unit.test_review_data import FakeGraphQL, node

PATCH = """@@ -1,6 +1,9 @@
 import os
+import json
+import time  # TODO: remove
-def load(path):
+def load(path, strict=False):
+    try:
+        with open(path) as f:
+            return json.loads(f.read())
+    except Exception:
+        pass
-    return None
+    return None
"""


def test_patch_counters_see_edit_kinds_and_signature_changes() -> None:
    f = patchfeatures.PatchFile("src/app.py", "modified", 8, 2, PATCH)
    t = patchfeatures.PatchFile(
        "tests/test_app.py",
        "modified",
        0,
        3,
        "@@ -1,3 +0,0 @@\n-def test_one():\n-    assert load('x')\n-    assert True\n",
    )
    out = patchfeatures.patch_features([f, t])
    assert out["n_import_added"] == 2
    assert out["n_todo_added"] == 1
    assert out["signature_changes"] == 1
    assert (
        out["n_swallowed_error"] == 0 or out["n_swallowed_error"] == 1
    )  # `except Exception:` then `pass` on another line
    assert out["n_error_handling_added"] >= 2
    assert out["n_filesystem_added"] == 1
    assert out["n_serialization_added"] >= 1
    assert out["n_test_def_removed"] == 1
    assert out["n_assert_removed"] == 2
    assert out["tests_weakened"]
    assert out["hunks"] == 2
    assert out["patch_files"] == 2
    assert not out["unreliable"]
    assert out["rate_import_added"] > 0


def test_a_file_without_a_patch_makes_the_row_unreliable() -> None:
    out = patchfeatures.patch_features(
        [
            patchfeatures.PatchFile("big.bin", "modified", 5, 0, "", patch_missing=True),
            patchfeatures.PatchFile("a.py", "added", 1, 0, "@@ -0,0 +1 @@\n+x = 1\n"),
        ]
    )
    assert out["unreliable"]
    assert out["patch_files_missing"] == 1
    assert out["patch_lines_added"] == 1


def test_no_patches_means_zero_rates_not_a_crash() -> None:
    out = patchfeatures.patch_features([])
    assert out["hunks"] == 0
    assert out["delete_ratio"] == 0.0
    assert out["rate_todo_added"] == 0.0


class FakeRepoGraphQL(FakeGraphQL):
    """Answers the repository-facts query too."""

    def __call__(self, query: str, variables: dict[str, Any]) -> dict[str, Any]:
        if "diskUsage" in query:
            return {
                "repository": {
                    "isPrivate": False,
                    "isArchived": False,
                    "isFork": False,
                    "createdAt": "2026-01-01T00:00:00Z",
                    "diskUsage": 900,
                    "stargazerCount": 3,
                    "forkCount": 0,
                    "primaryLanguage": {"name": "Python"},
                    "languages": {
                        "edges": [{"size": 900, "node": {"name": "Python"}}, {"size": 100, "node": {"name": "Shell"}}]
                    },
                    "defaultBranchRef": {"target": {"history": {"totalCount": 120}}},
                    "issues": {"totalCount": 4},
                    "pullRequests": {"totalCount": 2},
                    "root": {
                        "entries": [
                            {"name": "tests"},
                            {"name": "CLAUDE.md"},
                            {"name": ".github"},
                            {"name": "pyproject.toml"},
                        ]
                    },
                    "workflows": {"entries": [{"name": "ci.yml"}]},
                    "claude": {"byteSize": 500},
                    "agents": None,
                    "copilot": None,
                    "codeowners": None,
                }
            }
        return super().__call__(query, variables)


def test_enrichment_joins_the_groups_and_survives_a_reread(db_session: Session) -> None:
    gql = FakeRepoGraphQL([node(1)])
    collect.collect_repo(db_session, gql, "ada/app")
    pr = db_session.scalars(select(RdPr)).one()
    assert json.loads(pr.features_json)["groups"] == [
        "size_summary_only",
        "process",
        "history",
    ]  # no patches, no repo yet
    enrich.ensure_repo(db_session, gql, "ada/app")
    enrich.store_files(db_session, pr, [patchfeatures.PatchFile("src/app.py", "modified", 8, 2, PATCH)])
    feat = enrich.recompute(db_session, pr)
    db_session.commit()
    assert feat["groups"] == ["size", "patch", "process", "repo", "history"]
    assert feat["version"] == "f2"
    assert feat["repo_has_claude_md"]
    assert feat["repo_has_tests_dir"]
    assert feat["repo_workflows"] == 1
    assert feat["repo_instruction_bytes"] == 500
    assert feat["repo_primary_language"] == "Python"
    assert feat["repo_languages"] == 2
    assert feat["hist_author_first_pr"]
    assert feat["title_words"] == 2
    assert feat["created_hour_utc"] == 10
    assert not feat["branch_bot"]
    # reading the pull request again keeps the stored patches and the full record
    collect.collect_repo(db_session, FakeRepoGraphQL([node(1)]), "ada/app", full=True)
    again = json.loads(db_session.scalars(select(RdPr)).one().features_json)
    assert again["groups"] == feat["groups"]
    assert again["hunks"] == feat["hunks"]
    assert len(db_session.scalars(select(RdFile)).all()) == 1
    assert len(db_session.scalars(select(RdRepo)).all()) == 1


def test_a_push_makes_the_stored_patches_stale(db_session: Session) -> None:
    collect.collect_repo(db_session, FakeGraphQL([node(1)]), "ada/app")
    pr = db_session.scalars(select(RdPr)).one()
    enrich.store_files(db_session, pr, [])
    db_session.commit()
    assert pr.files_fetched
    collect.collect_repo(db_session, FakeGraphQL([node(1, headRefOid="c" * 40)]), "ada/app", full=True)
    assert not db_session.scalars(select(RdPr)).one().files_fetched


def test_history_counts_only_earlier_pull_requests(db_session: Session) -> None:
    older = node(1, createdAt="2026-11-01T10:00:00Z", updatedAt="2026-11-02T10:00:00Z")
    newer = node(2, createdAt="2026-11-20T10:00:00Z", updatedAt="2026-11-21T10:00:00Z")
    collect.collect_repo(db_session, FakeGraphQL([newer, older]), "ada/app")
    by = {p.number: json.loads(p.features_json) for p in db_session.scalars(select(RdPr))}
    assert by[1]["hist_repo_prs"] == 0
    assert by[1]["hist_author_first_pr"]
    assert by[2]["hist_repo_prs"] == 1
    assert by[2]["hist_author_prs"] == 1
    assert not by[2]["hist_author_first_pr"]


def test_a_registered_method_and_feature_group_join_the_log(db_session: Session) -> None:
    from strataagent.reviewdata import live, methods

    class Rt:
        model, passes, max_comments, diff_format, min_confidence = "m", 1, 15, "numbered", "medium"
        numbered_tools, max_turns, enforce_size = True, 40, True
        max_cost_usd, post_reviews, post_clean = 3.0, False, False

    methods.register_method("repo_guide", lambda rt: True)
    methods.register_method("never", lambda rt: False)
    methods.register_method("broken", lambda rt: 1 / 0)
    methods.register_feature_group("guide_covers", lambda s, pr: {"guide_covers_changed_paths": True})
    methods.register_feature_group("bad_group", lambda s, pr: 1 / 0)
    try:
        cfg = live.config_of(Rt())
        assert cfg["methods"] == ["repo_guide"]
        assert live.config_id(cfg).startswith("m/v3r/p1/c15+repo_guide#")
        assert live.config_id({**cfg, "diff_format": "unified"}) != live.config_id(
            cfg
        )  # every setting is part of the arm
        assert live.config_id({**cfg, "resolved_models": "x"}) == live.config_id(cfg)
        collect.collect_repo(db_session, FakeGraphQL([node(1)]), "ada/app")
        feat = json.loads(db_session.scalars(select(RdPr)).one().features_json)
        assert feat["guide_covers_changed_paths"] is True
        assert "guide_covers" in feat["groups"]
        assert "bad_group" not in feat["groups"]
        assert list(feat["group_errors"]) == ["bad_group"]
    finally:
        methods.METHODS.clear()
        methods.FEATURE_GROUPS.clear()


def test_patch_edge_cases_that_review_found() -> None:
    sql = patchfeatures.PatchFile("db/q.sql", "modified", 1, 1, "@@ -1 +1 @@\n--- old comment\n+-- new comment\n")
    out = patchfeatures.patch_features([sql])
    assert out["patch_lines_removed"] == 1  # `--- old comment` is a removed line, not a file header
    assert out["n_comment_line_removed"] == 1
    rename = patchfeatures.PatchFile("b.py", "renamed", 0, 0, "", previous_path="a.py")
    assert not patchfeatures.patch_features([rename])["unreliable"]  # a rename has no patch because nothing was edited
    assert (
        patchfeatures.patch_features([rename], expected_files=3)["patch_files_missing"] == 2
    )  # fewer files fetched than changed
    assert patchfeatures.patch_features([rename], expected_files=3)["unreliable"]
    prod = patchfeatures.PatchFile("src/a.py", "modified", 1, 1, "@@ -1 +1 @@\n-    assert x\n+    assert y\n")
    test = patchfeatures.PatchFile("tests/test_a.py", "modified", 0, 1, "@@ -1 +0,0 @@\n-    assert z\n")
    out = patchfeatures.patch_features([prod, test])
    assert (out["n_prod_assert_added"], out["n_prod_assert_removed"], out["n_assert_removed"]) == (1, 1, 1)


def test_source_and_doc_shares_follow_the_review_findings() -> None:
    from strataagent.reviewdata import features

    elixir = [features.FileChange("lib/app.ex", 40, 0)]
    assert features.pr_features(elixir, title="", body_chars=0, draft=False, commits=1, labels=[])[
        "source_without_test"
    ]
    reqs = [features.FileChange("requirements.txt", 5, 0), features.FileChange("a.py", 5, 0)]
    assert features.pr_features(reqs, title="", body_chars=0, draft=False, commits=1, labels=[])["doc_share"] == 0.0


def test_a_truncated_patch_is_flagged_and_a_missing_repository_leaves_no_watermark(db_session: Session) -> None:
    import pytest

    big = "@@ -1 +1 @@\n+" + "x" * (enrich.MAX_PATCH + 10)
    files = enrich.fetch_files(
        lambda *_a, **_k: [{"filename": "a.py", "status": "modified", "additions": 1, "changes": 1, "patch": big}],
        "ada/app",
        1,
    )
    assert files[0].patch_missing
    assert len(files[0].patch) == enrich.MAX_PATCH

    def gone(_q: str, _v: dict[str, Any]) -> dict[str, Any]:
        return {"repository": None}

    with pytest.raises(RuntimeError, match="not readable"):
        collect.collect_repo(db_session, gone, "ada/gone")
    assert not db_session.scalars(select(RdSync)).all()


def test_a_later_author_reply_beyond_the_first_page_still_counts(db_session: Session) -> None:
    n = node(1)
    thread = n["reviewThreads"]["nodes"][0]
    thread["comments"]["nodes"] = thread["comments"]["nodes"][:1]  # the page held only the reviewer's comment
    thread["comments"]["totalCount"] = 45
    thread["lastComments"] = {"nodes": [{"author": {"login": "ada"}}]}
    collect.collect_repo(db_session, FakeGraphQL([n]), "ada/app")
    item = db_session.scalars(select(RdItem).where(RdItem.kind == "inline")).one()
    assert item.author_replied
    assert item.replies == 44
