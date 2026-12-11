"""Filling in what the pull-request query does not carry (patches, repository facts) and computing the full feature record.

`features_json` of a pull request is the `f2` record: the `f1` Git-only counts (`features.py`), the patch counters
(`patchfeatures.py`), process (`contextfeatures.py`), repository facts and history, as one flat dictionary plus
`groups`, a list of the groups that were really computed (a group is left out, not zeroed, when its input is missing, so a
learner can tell "no such edits" from "not read"). The patches are stored in `rd_files`, so a changed or new feature
definition is recomputed from the database (`recompute`) without calling GitHub again; only a pull request whose patches
were never fetched needs the network."""

import datetime
import json
from collections.abc import Callable
from typing import Any, cast

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from strataagent.models import RdFile, RdPr, RdRepo
from strataagent.reviewdata import contextfeatures, features, methods, patchfeatures
from strataagent.reviewdata.features import as_dict, as_list

VERSION = "f2"
MAX_PATCH = 200_000
REPO_MAX_AGE = datetime.timedelta(days=1)

_REPO_QUERY = """
query($owner: String!, $name: String!) {
  repository(owner: $owner, name: $name) {
    isPrivate isArchived isFork createdAt pushedAt diskUsage stargazerCount forkCount
    primaryLanguage { name }
    languages(first: 12, orderBy: {field: SIZE, direction: DESC}) { edges { size node { name } } }
    defaultBranchRef { target { ... on Commit { history { totalCount } } } }
    issues(states: OPEN) { totalCount }
    pullRequests(states: OPEN) { totalCount }
    root: object(expression: "HEAD:") { ... on Tree { entries { name } } }
    workflows: object(expression: "HEAD:.github/workflows") { ... on Tree { entries { name } } }
    claude: object(expression: "HEAD:CLAUDE.md") { ... on Blob { byteSize } }
    agents: object(expression: "HEAD:AGENTS.md") { ... on Blob { byteSize } }
    copilot: object(expression: "HEAD:.github/copilot-instructions.md") { ... on Blob { byteSize } }
    codeowners: object(expression: "HEAD:.github/CODEOWNERS") { ... on Blob { byteSize } }
  }
}
"""


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC)


def repo_facts(graphql: Callable[[str, dict[str, Any]], dict[str, Any]], repo: str) -> dict[str, Any]:
    """What GitHub says about a repository today, flattened to the facts `contextfeatures.repo_features` reads."""
    owner, _, name = repo.partition("/")
    r = as_dict(graphql(_REPO_QUERY, {"owner": owner, "name": name}).get("repository"))
    langs = {
        str(as_dict(e["node"])["name"]): int(e["size"])
        for e in map(as_dict, as_list(as_dict(r.get("languages")).get("edges")))
    }

    def size(key: str) -> int:
        return int(as_dict(r.get(key)).get("byteSize") or 0)

    branch = as_dict(as_dict(r.get("defaultBranchRef")).get("target"))
    entries = [str(as_dict(e).get("name")) for e in as_list(as_dict(r.get("root")).get("entries"))]
    return {
        "private": bool(r.get("isPrivate")),
        "archived": bool(r.get("isArchived")),
        "fork": bool(r.get("isFork")),
        "created": r.get("createdAt"),
        "pushed": r.get("pushedAt"),
        "disk_kb": int(r.get("diskUsage") or 0),
        "stars": int(r.get("stargazerCount") or 0),
        "forks": int(r.get("forkCount") or 0),
        "primary_language": str(as_dict(r.get("primaryLanguage")).get("name") or ""),
        "languages": langs,
        "commits": int(as_dict(branch.get("history")).get("totalCount") or 0),
        "open_issues": int(as_dict(r.get("issues")).get("totalCount") or 0),
        "open_prs": int(as_dict(r.get("pullRequests")).get("totalCount") or 0),
        "root": entries,
        "workflows": len(as_list(as_dict(r.get("workflows")).get("entries"))),
        "instruction_bytes": size("claude") + size("agents") + size("copilot"),
        "copilot_instructions": bool(size("copilot")),
        "codeowners": bool(size("codeowners")),
    }


def store_repo(s: Session, repo: str, facts: dict[str, Any]) -> RdRepo:
    row = s.scalars(select(RdRepo).where(RdRepo.repo == repo)).one_or_none()
    if row is None:
        row = RdRepo(repo=repo, facts_json=json.dumps(facts, sort_keys=True), collected=_now())
        s.add(row)
    else:
        row.facts_json, row.collected = json.dumps(facts, sort_keys=True), _now()
    s.flush()
    return row


def ensure_repo(s: Session, graphql: Callable[[str, dict[str, Any]], dict[str, Any]], repo: str) -> RdRepo:
    """The repository's facts, read again when older than a day."""
    row = s.scalars(select(RdRepo).where(RdRepo.repo == repo)).one_or_none()
    collected = row.collected if row is not None else None
    if row is not None and collected is not None:
        collected = collected if collected.tzinfo else collected.replace(tzinfo=datetime.UTC)
        if _now() - collected < REPO_MAX_AGE:
            return row
    return store_repo(s, repo, repo_facts(graphql, repo))


def fetch_files(pages: Callable[..., Any], repo: str, number: int) -> list[patchfeatures.PatchFile]:
    """The files of a pull request with their patches (REST `pulls/N/files`, GitHub lists at most 3000; 300 are read)."""
    rows = cast(list[dict[str, Any]], pages(f"/repos/{repo}/pulls/{number}/files", {}, max_items=300))
    out: list[patchfeatures.PatchFile] = []
    for f in rows:
        patch = str(f.get("patch") or "")
        out.append(
            patchfeatures.PatchFile(
                path=str(f["filename"]),
                status=str(f.get("status") or "modified"),
                additions=int(f.get("additions") or 0),
                deletions=int(f.get("deletions") or 0),
                patch=patch[:MAX_PATCH],
                # No patch for a changed file (binary, or too large for GitHub), or one cut here: the counters are partial.
                patch_missing=(not patch and int(f.get("changes") or 0) > 0) or len(patch) > MAX_PATCH,
                previous_path=str(f.get("previous_filename") or ""),
            )
        )
    return out


def store_files(s: Session, pr: RdPr, files: list[patchfeatures.PatchFile]) -> None:
    s.execute(delete(RdFile).where(RdFile.pr_id == pr.id))
    for f in files:
        s.add(
            RdFile(
                pr_id=pr.id,
                path=f.path[:1000],
                status=f.status[:16],
                additions=f.additions,
                deletions=f.deletions,
                patch=f.patch,
                patch_missing=f.patch_missing,
                previous_path=f.previous_path[:1000],
            )
        )
    pr.files_fetched = True
    s.flush()


def stored_files(s: Session, pr: RdPr) -> list[patchfeatures.PatchFile]:
    return [
        patchfeatures.PatchFile(r.path, r.status, r.additions, r.deletions, r.patch, r.patch_missing, r.previous_path)
        for r in s.scalars(select(RdFile).where(RdFile.pr_id == pr.id).order_by(RdFile.path))
    ]


_KINDS = {"added": "ADDED", "removed": "DELETED", "renamed": "RENAMED", "copied": "COPIED", "modified": "MODIFIED"}


def full_features(s: Session, pr: RdPr, *, with_history: bool = True) -> dict[str, Any]:
    """The `f2` record of `pr` from what the store holds. Groups whose input is missing are left out of `groups`."""
    groups: list[str] = []
    files = stored_files(s, pr) if pr.files_fetched else []
    labels = cast(list[str], json.loads(pr.labels_json))
    process = cast(dict[str, Any], json.loads(pr.process_json)) if pr.process_json else {}
    if files:
        changes = [
            features.FileChange(f.path, f.additions, f.deletions, _KINDS.get(f.status, "CHANGED")) for f in files
        ]
    else:  # the file list the pull-request query carried (up to 100 files), until the patches are fetched
        changes = [features.FileChange(str(p), int(a), int(d), str(c)) for p, a, d, c in as_list(process.get("files"))]
    base = features.pr_features(
        changes,
        title=pr.title,
        body_chars=pr.body_chars,
        draft=pr.draft,
        commits=pr.commits,
        labels=labels,
        changed_files=pr.changed_files,
    )
    out: dict[str, Any] = {k: v for k, v in base.items() if k != "version"}
    groups.append("size" if files else "size_summary_only")
    if files:
        out.update(patchfeatures.patch_features(files, expected_files=pr.changed_files))
        groups.append("patch")
    if pr.process_json:
        out.update(contextfeatures.process_features(pr, process))
        groups.append("process")
    repo = s.scalars(select(RdRepo).where(RdRepo.repo == pr.repo)).one_or_none()
    if repo is not None:
        out.update(contextfeatures.repo_features(cast(dict[str, Any], json.loads(repo.facts_json)), pr.created))
        groups.append("repo")
    if with_history:
        out.update(contextfeatures.history_features(s, pr))
        groups.append("history")
    errors: dict[str, str] = {}
    for name, compute in sorted(methods.FEATURE_GROUPS.items()):  # groups registered by optional methods (`methods.py`)
        try:
            out.update(compute(s, pr))
            groups.append(name)
        except Exception as e:  # one broken extractor does not cost the pull request its other features
            errors[name] = f"{type(e).__name__}: {e}"[:200]
    if errors:
        out["group_errors"] = errors
    out["version"] = VERSION
    out["groups"] = groups
    return out


def recompute(s: Session, pr: RdPr, *, with_history: bool = True) -> dict[str, Any]:
    """Compute and store the feature record; returns it."""
    feat = full_features(s, pr, with_history=with_history)
    pr.features_json = json.dumps(feat, sort_keys=True, default=str)
    pr.features_version = VERSION
    s.flush()
    return feat
