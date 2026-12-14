import datetime
from pathlib import Path
from typing import Any

import numpy as np

from strataagent.reviewdata import hints, replay

D = datetime.datetime


def v(*xs: float) -> np.ndarray:
    return hints._unit(np.array(xs, dtype=np.float32))


def gold(text: str, severity: str = "high", path: str = "a.py") -> dict[str, Any]:
    return {"text": text, "severity": severity, "path": path}


def test_diff_chunks_are_capped_and_spread_over_the_diff() -> None:
    files = [(f"f{i:03}.py", "x" * 1400) for i in range(200)]
    chunks = hints.diff_chunks(files)
    assert len(chunks) == hints.CHUNKS
    assert all(len(c) <= hints.CHUNK_CHARS for c in chunks)
    assert "f000.py" in chunks[0]
    assert "f199.py" in chunks[-1]


def test_a_similar_hint_uses_only_earlier_pull_requests_of_the_same_repository() -> None:
    created = {
        ("o/r", 1): D(2026, 1, 1),
        ("o/r", 2): D(2026, 2, 1),
        ("o/r", 3): D(2026, 3, 1),  # later than the one reviewed
        ("o/other", 9): D(2026, 1, 1),  # another repository
    }
    emb = hints.Embeddings(
        prs={k: v(1, 0.1 * i) for i, k in enumerate(created)},
        gold={
            ("o/r", 1): [(gold("Close the file handle"), v(1, 0))],
            ("o/r", 3): [(gold("FUTURE finding"), v(1, 0))],
            ("o/other", 9): [(gold("OTHER repo finding"), v(1, 0))],
        },
    )
    text = hints.similar_hint(("o/r", 2), created, emb)
    assert "Close the file handle" in text
    assert "FUTURE" not in text
    assert "OTHER" not in text
    assert "#1" in text


def test_no_similar_hint_when_nothing_is_close_or_there_is_no_history() -> None:
    created = {("o/r", 1): D(2026, 1, 1), ("o/r", 2): D(2026, 2, 1)}
    far = hints.Embeddings(prs={("o/r", 1): v(1, 0), ("o/r", 2): v(0, 1)}, gold={("o/r", 1): [(gold("x"), v(1, 0))]})
    assert hints.similar_hint(("o/r", 2), created, far) == ""
    assert hints.similar_hint(("o/r", 1), created, far) == ""


def test_cluster_groups_close_vectors() -> None:
    vecs = np.array([v(1, 0), v(0.99, 0.05), v(0, 1), v(0.02, 1)])
    groups = hints.cluster(vecs)
    assert sorted(map(sorted, groups)) == [[0, 1], [2, 3]]


def test_theme_rules_need_three_findings_from_two_pull_requests() -> None:
    same = [(("o/r", 1), gold("a"), v(1, 0)), (("o/r", 1), gold("b"), v(1, 0.01)), (("o/r", 1), gold("c"), v(1, 0.02))]
    asked: list[str] = []

    def ask(prompt: str) -> str:
        asked.append(prompt)
        return "Always close file handles."

    extra = [(("o/r", n), gold(f"z{n}"), v(0, 1)) for n in (5, 6, 7)]
    # one pull request's three findings: no rule; three pull requests with one finding each: a rule
    assert hints.theme_rules(same + [(("o/r", 9), gold("q"), v(0.5, 0.5))] * 3, ask) == []
    rules = hints.theme_rules(extra + [(("o/r", 8), gold("w"), v(0.7, 0.7))] * 3, ask)
    assert rules == ["Always close file handles."]
    assert len(asked) == 1
    assert "z5" in asked[0]
    none = hints.theme_rules(extra + [(("o/r", 8), gold("w"), v(0.7, 0.7))] * 3, lambda _p: "NONE")
    assert none == []


def test_theme_hints_come_only_from_pull_requests_before_the_month_of_the_one_reviewed(tmp_path: Path) -> None:
    targets = {("o/r", n): {"gold": []} for n in range(1, 8)}
    created = {
        ("o/r", 1): D(2026, 1, 3),
        ("o/r", 2): D(2026, 1, 9),
        ("o/r", 3): D(2026, 1, 20),
        ("o/r", 4): D(2026, 1, 25),
        ("o/r", 5): D(2026, 1, 28),
        ("o/r", 6): D(2026, 1, 29),
        ("o/r", 7): D(2026, 2, 2),  # reviewed in February: January is history
    }
    emb = hints.Embeddings(
        prs={},
        gold={k: [(gold(f"finding {k[1]}"), v(1, 0)), (gold(f"again {k[1]}"), v(1, 0.01))] for k in created},
    )
    seen: list[str] = []

    def ask(prompt: str) -> str:
        seen.append(prompt)
        return "Keep handlers small."

    cache: dict[str, list[str]] = {}
    made = hints.write_hints(tmp_path, ["themes"], targets, created, emb, ask, cache)
    assert made == {"themes": 1}  # only the February pull request has history; January's have none before them
    assert hints.read_hint(tmp_path, "themes", "o/r", 7).startswith(hints.THEMES_HEAD)
    assert "Keep handlers small." in hints.read_hint(tmp_path, "themes", "o/r", 7)
    assert hints.read_hint(tmp_path, "themes", "o/r", 1) == ""
    assert "finding 7" not in seen[0]  # its own findings never reach the rule
    assert {k.rsplit("|", 1)[0] for k in cache} == {
        "o/r|2026-02-01",
        "o/r|2026-01-01",
    }  # each key ends in a fingerprint


def test_hint_arms_exist_and_the_other_arms_keep_their_configuration() -> None:
    table = replay.arms("small")
    assert table["normal-similar"].hints == "similar"
    assert table["normal-themes"].passes == table["normal"].passes
    assert "hints" not in table["normal"].config()
    assert table["normal-themes"].config()["hints"] == "themes"


def test_a_hint_arm_result_is_current_only_for_the_hint_it_was_made_with(tmp_path: Path) -> None:
    import json

    p = tmp_path / "r.json"
    p.write_text(json.dumps({"repo": "o/r", "number": 1, "status": "done", "hint_sha": replay.hint_sha("old")}))
    assert replay.current(p, "old")
    assert not replay.current(p, "new")
    assert not replay.current(p, "")
    assert replay.current(p, None)


def test_review_config_carries_the_hint_as_the_repository_conventions() -> None:
    from strataagent.review.bench import review_config

    assert review_config("o/r", "be careful").for_repo("o/r").conventions == "be careful"
    assert review_config("o/r").for_repo("o/r").conventions == ""


def test_build_embeddings_skips_pull_requests_with_nothing_stored() -> None:
    seen: list[list[str]] = []

    def embedder(texts: list[str]) -> np.ndarray:
        seen.append(texts)
        return np.ones((len(texts), 2))

    targets = {("o/r", 1): {"gold": []}, ("o/r", 2): {"gold": []}}
    emb = hints.build_embeddings({("o/r", 1): ("title", [])}, targets, embedder)
    assert seen
    assert all(seen[0])  # no empty text reached the embedder
    assert ("o/r", 2) not in emb.prs


def test_new_findings_write_new_theme_rules(tmp_path: Path) -> None:
    created = {("o/r", n): D(2026, 1, n) for n in range(1, 7)} | {("o/r", 7): D(2026, 2, 2)}
    targets = {k: {"gold": []} for k in created}
    cache: dict[str, list[str]] = {}
    asked: list[str] = []

    def ask(prompt: str) -> str:
        asked.append(prompt)
        return "Rule."

    def emb(label: str) -> hints.Embeddings:
        return hints.Embeddings(
            prs={},
            gold={k: [(gold(f"{label} {k[1]}"), v(1, 0)), (gold(f"{label}b {k[1]}"), v(1, 0.01))] for k in created},
        )

    hints.write_hints(tmp_path, ["themes"], targets, created, emb("one"), ask, cache)
    hints.write_hints(tmp_path, ["themes"], targets, created, emb("one"), ask, cache)
    n = len(asked)
    hints.write_hints(tmp_path, ["themes"], targets, created, emb("two"), ask, cache)
    assert len(asked) > n  # the same findings reuse the written rules; changed findings do not


def test_strata_embedder_uses_the_configured_models_url_and_batches(monkeypatch: Any) -> None:
    import os
    from types import SimpleNamespace

    from strata_python.clients import models as sm

    calls: list[tuple[int, str]] = []

    def fake_embed(texts: list[str], **kw: Any) -> Any:
        calls.append((len(texts), os.environ["STRATA_MODELS_URL"]))
        return SimpleNamespace(vectors=[[1.0, 0.0]] * len(texts))

    monkeypatch.setattr(sm, "embed_text", fake_embed)
    monkeypatch.setenv("STRATA_MODELS_URL", "http://wrong")
    vectors = hints.strata_embedder("bge-m3", "http://models:1")([f"t{i}" for i in range(300)])
    assert vectors.shape == (300, 2)
    assert calls == [(256, "http://models:1"), (44, "http://models:1")]
