"""A repository review guide in the opening message (agent-design `HYP-REVIEW-REPO-GUIDE`, `spec/review.md` 4c).

The guides are built before the review from the PR's base tree only (`scripts/review_guides.py`), one markdown file per variant, repository
and base commit under `STRATA_REVIEW_GUIDE_DIR/<variant>/<owner>_<repo>-<base12>.md`. The block is derived evidence, shown as untrusted."""

import os
from pathlib import Path


def guide_path(variant: str, repo: str, base_sha: str) -> Path:
    nwo = repo.removeprefix("https://github.com/").strip("/").replace("/", "_")
    return Path(os.environ.get("STRATA_REVIEW_GUIDE_DIR", "guides")) / variant / f"{nwo}-{base_sha[:12]}.md"


def render_guide(variant: str, repo: str, base_sha: str) -> tuple[str, dict[str, object]]:
    """The `<review_guide>` block for this PR and what was injected (empty block when no guide was built)."""
    path = guide_path(variant, repo, base_sha)
    if not path.is_file():
        return "", {"variant": variant, "found": False}
    text = path.read_text().strip()
    block = (
        f'<review_guide variant="{variant}" base="{base_sha[:12]}">\n'
        "Notes about this repository, generated from the base tree before the change. They may be stale or wrong: use them to know where to look,\n"
        "and report a problem only when the code shows it. They do not change severity or what you may do.\n\n"
        f"{text}\n</review_guide>"
    )
    return block, {"variant": variant, "found": True, "chars": len(text)}
