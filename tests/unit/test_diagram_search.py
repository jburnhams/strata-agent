"""Annealing over author, judge and scorer models: the diagram-specific part (the space, the evaluator, the command). The walk itself is
strata_python.search, tested there."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from diagram_support import make_brief
from sqlalchemy.orm import Session

from strataagent import cli
from strataagent.diagrams import arms, fidelity, harness
from strataagent.diagrams import search as S


def test_the_space_never_lets_a_model_judge_its_own_work():
    space = S.space(("a1", "a2"), ("a1", "j1"), ("s1", "s2"))
    pts = space.points()
    assert ("a1", "a1", "s1") not in pts
    assert len(pts) == 6  # 2 authors x 2 judges x 2 scorers, less a1 judging a1 under each scorer
    assert S.label(("a2", "j1", "s1")) == "a2+j1+s1"


def corpus(tmp_path: Path) -> Path:
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    for n in range(4):
        (corpus / f"t3-b{n}.json").write_text(make_brief().model_copy(update={"title": f"Brief {n}"}).model_dump_json())
    return corpus


def fake_system(monkeypatch: pytest.MonkeyPatch, seen: list):
    """arms.compare answers per author: `good` met every brief (own fidelity 0.9), others 0.3; Brief 2 is lost to the infrastructure, Brief 3
    could not start a run; the reference scorer gives 0.8."""

    def compare(s, briefs, *, model, judge_model, score_model, experiment, **_kw):
        seen.append((model, judge_model, score_model, experiment))
        return [
            arms.ArmRow(
                brief=b.title,
                arm="svg:monty_xml",
                repeat=1,
                run_id=None if b.title in ("Brief 2", "Brief 3") else 7,
                infra=b.title == "Brief 2",
                error="could not start" if b.title == "Brief 3" else "",
                fidelity=None if b.title == "Brief 3" else 0.9 if model == "good" else 0.3,
                list_cost_usd=0.02 if b.title != "Brief 2" else 0.0,
            )
            for b in briefs
        ]

    monkeypatch.setattr(arms, "compare", compare)
    monkeypatch.setattr(harness, "finalize", lambda s, run_id, root=None: SimpleNamespace(render_sha256="sha"))
    monkeypatch.setattr(
        fidelity,
        "score_run",
        lambda s, rid, brief, sha, *, model, client, root=None: SimpleNamespace(score=0.8, cost_usd=0.002),
    )
    monkeypatch.setattr(arms, "tree_cost", lambda s, rid: SimpleNamespace(list_usd=0.005))


def search_args(corpus: Path, out: Path, *extra: str) -> list[str]:
    return [
        "diagram-search", str(corpus), "--experiment", "t", "--authors", "good,bad", "--judges", "j1,j2",
        "--reference", "ref", "--steps", "12", "--probe", "4", "--top-up", "0", "--parallel", "1", "--allow-paid",
        "--out", str(out), *extra,
    ]  # fmt: skip


def test_the_command_searches_with_the_real_evaluator_and_a_reference_scorer(
    db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    seen: list = []
    fake_system(monkeypatch, seen)
    out = tmp_path / "out.json"
    assert cli.main(search_args(corpus(tmp_path), out)) == 0
    assert "ranking" in capsys.readouterr().out
    data = json.loads(out.read_text())
    assert data["reference"] == "ref"
    assert len(data["steps"]) == 12
    assert all(
        e[3].startswith("t/") and e[0] != e[1] for e in seen
    )  # tagged by combination; the judge is never the author
    combos = {(c["author"], c["scorer"]): c for c in data["combos"]}
    top = next(c for c in data["combos"] if c["author"] == "good")
    # the reference scored the drawings (0.8); the run lost to infrastructure is left out; the one that could not start counts 0
    assert set(top["fidelity"].values()) <= {0.8, 0.0}
    assert "Brief 2" not in top["fidelity"]
    assert top["fidelity"].get("Brief 3", 0.0) == 0.0
    assert top["gap"] == pytest.approx(
        0.1
    )  # its own scorer said 0.9, the reference 0.8: a drawing the run never made is not compared
    # cost per run counts every run, the lost one included (its tokens were spent), and the reference's calls are kept apart
    assert top["cost_per_run"] is not None
    assert top["measuring_cost"] > 0
    assert combos


def test_a_scorer_that_is_the_reference_is_not_asked_twice(
    db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    seen: list = []
    fake_system(monkeypatch, seen)
    asked: list = []
    monkeypatch.setattr(
        fidelity,
        "score_run",
        lambda s, rid, brief, sha, *, model, client, root=None: (
            asked.append(model) or SimpleNamespace(score=0.8, cost_usd=0.0)
        ),
    )
    out = tmp_path / "out.json"
    args = search_args(corpus(tmp_path), out, "--scorers", "ref")
    assert cli.main(args) == 0
    data = json.loads(out.read_text())
    assert asked == []  # the scorer's own score, from the run, was used as it was
    assert {c["scorer"] for c in data["combos"]} == {"ref"}
    assert any(set(c["fidelity"].values()) & {0.9, 0.3} for c in data["combos"])


def test_the_command_refuses_nothing_to_search_and_a_paid_reference_without_permission(tmp_path: Path):
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(SystemExit, match="No briefs"):
        cli.main(
            ["diagram-search", str(empty), "--experiment", "t", "--authors", "a", "--judges", "j", "--reference", "r"]
        )
    briefs = corpus(tmp_path)
    with pytest.raises(SystemExit, match="no valid combination"):
        cli.main(
            [
                "diagram-search",
                str(briefs),
                "--experiment",
                "t",
                "--authors",
                "a",
                "--judges",
                "a",
                "--reference",
                "r",
                "--allow-paid",
            ]
        )
    with pytest.raises(SystemExit, match="not in a free group"):
        cli.main(
            [
                "diagram-search",
                str(briefs),
                "--experiment",
                "t",
                "--authors",
                "a",
                "--judges",
                "j",
                "--reference",
                "claude-sonnet-5-5-api",
            ]
        )
