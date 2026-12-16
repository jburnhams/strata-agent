"""Annealing over author, judge and scorer models (diagrams/search.py), on a made-up scoring function."""

import random

import pytest

from strataagent.diagrams import search as S

SPACE = S.Space(("a1", "a2", "a3"), ("j1", "j2", "a1"), ("s1", "s2"))
TITLES = [f"brief {i}" for i in range(20)]
GOOD = S.Combo("a2", "j1", "s1")


def score(c: S.Combo) -> float:
    return 0.9 if c == GOOD else 0.5 if c.author == "a2" else 0.2


def fake(calls: list | None = None):
    def evaluate(c, titles):
        if calls is not None:
            calls.append((c, list(titles)))
        return S.Result({t: score(c) for t in titles}, {t: score(c) + 0.05 for t in titles}, cost=0.01 * len(titles))

    return evaluate


def test_the_space_never_lets_a_model_judge_its_own_work():
    combos = SPACE.combos()
    assert all(c.author != c.judge for c in combos)
    assert S.Combo("a1", "a1", "s1") not in combos
    assert len(combos) == 16  # 18 minus a1 judging itself under each of the two scorers


def test_a_neighbour_changes_exactly_one_factor_and_stays_valid():
    rng = random.Random(1)  # noqa: S311
    for _ in range(50):
        c = SPACE.start(rng)
        n = SPACE.neighbour(c, rng)
        assert n != c
        assert SPACE.valid(n)
        assert (
            sum(x != y for x, y in zip((c.author, c.judge, c.scorer), (n.author, n.judge, n.scorer), strict=True)) == 1
        )
    lone = S.Space(("a",), ("j",), ("s",))
    assert lone.neighbour(S.Combo("a", "j", "s"), rng) == S.Combo("a", "j", "s")


def test_a_space_with_no_valid_combination_is_refused():
    with pytest.raises(ValueError, match="no valid combination"):
        S.anneal(S.Space(("x",), ("x",), ("s",)), TITLES, fake())


def test_the_search_converges_on_the_best_combination_without_trying_them_all():
    calls: list = []
    records, trail = S.anneal(SPACE, TITLES, fake(calls), steps=30, seed=3)
    top = S.ranking(records)[0]
    assert top.combo == GOOD
    assert top.mean == pytest.approx(0.9)
    assert len(trail) == 30
    assert trail[0].accepted
    assert trail[-1].best == GOOD
    # briefs a combination was asked about are never repeated for it
    seen: dict = {}
    for c, titles in calls:
        assert not set(titles) & seen.setdefault(c, set())
        seen[c].update(titles)
    assert len(records) < len(SPACE.combos()) * 2  # and the walk revisited combinations instead of one pass over all


def test_the_same_seed_gives_the_same_walk():
    a = S.anneal(SPACE, TITLES, fake(), steps=10, seed=5)[1]
    b = S.anneal(SPACE, TITLES, fake(), steps=10, seed=5)[1]
    assert [t.combo for t in a] == [t.combo for t in b]
    assert [t.accepted for t in a] == [t.accepted for t in b]


def test_a_clear_loser_gets_only_its_probe_and_a_contender_gets_more():
    calls: list = []
    records, _ = S.anneal(SPACE, TITLES, fake(calls), steps=25, probe=3, top_up=6, margin=0.1, seed=2)
    behind = [r for r in records.values() if r.mean is not None and r.mean < 0.5 and r.combo != GOOD]
    assert behind
    assert all(r.n <= 3 + 6 for r in behind)
    assert records[GOOD].n >= 9


def test_infrastructure_losses_are_left_out_and_asked_again():
    asked: list = []

    def evaluate(c, titles):
        asked.append(list(titles))
        if len(asked) == 1:
            return S.Result(dict.fromkeys(titles))  # the whole first probe lost to a rate limit
        return S.Result(dict.fromkeys(titles, 0.5))

    records, trail = S.anneal(S.Space(("a",), ("j",), ("s",)), TITLES, evaluate, steps=3, probe=2, top_up=2, seed=0)
    r = records[S.Combo("a", "j", "s")]
    assert trail[0].mean is None
    assert trail[0].accepted
    assert set(asked[0]) <= set(asked[1])
    assert r.n >= 2
    assert r.mean == 0.5


def test_the_search_stops_when_the_spend_is_reached():
    log: list = []
    _records, trail = S.anneal(SPACE, TITLES, fake(), steps=30, probe=4, top_up=4, max_cost=0.2, log=log.append, seed=1)
    assert len(trail) < 30
    assert any("stopping" in m for m in log)


def test_agreement_is_the_own_scorers_gap_to_the_reference():
    r = S.Record(GOOD)
    r.add(S.Result({"x": 0.8, "y": 0.4, "z": None}, {"x": 0.9, "y": 0.2, "z": 0.7}, 0.1))
    assert r.n == 2
    assert r.mean == pytest.approx(0.6)
    assert r.agreement() == pytest.approx(0.15)
    assert r.cost == 0.1
    assert S.Record(GOOD).mean is None
    assert S.Record(GOOD).agreement() is None
    assert S.ranking({GOOD: S.Record(GOOD)}) == []


def test_the_command_searches_with_the_real_evaluator_and_a_reference_scorer(db_session, tmp_path, monkeypatch, capsys):
    import json
    from types import SimpleNamespace

    from diagram_support import make_brief

    from strataagent import cli
    from strataagent.diagrams import arms, fidelity, harness

    corpus = tmp_path / "corpus"
    corpus.mkdir()
    for n in range(3):
        (corpus / f"t3-b{n}.json").write_text(make_brief().model_copy(update={"title": f"Brief {n}"}).model_dump_json())
    seen: list = []

    def compare(s, briefs, *, model, judge_model, score_model, experiment, **_kw):
        seen.append((model, judge_model, score_model, experiment))
        return [
            arms.ArmRow(
                brief=b.title,
                arm="svg:monty_xml",
                repeat=1,
                run_id=None if b.title == "Brief 2" else 7,
                infra=b.title == "Brief 2",
                fidelity=0.9 if model == "good" else 0.3,
                cost_usd=0.01,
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
    out = tmp_path / "out.json"
    args = [
        "diagram-search", str(corpus), "--experiment", "t", "--authors", "good,bad", "--judges", "j1,j2",
        "--reference", "ref", "--steps", "4", "--probe", "3", "--top-up", "0", "--parallel", "1", "--allow-paid", "--out", str(out),
    ]  # fmt: skip
    assert cli.main(args) == 0
    text = capsys.readouterr().out
    assert "ranking" in text
    assert "step 4/4" in text
    data = json.loads(out.read_text())
    assert data["reference"] == "ref"
    assert len(data["steps"]) == 4
    top = data["combos"][0]
    # the reference scored every drawing (0.8), the infrastructure loss is left out, the scorer's own gap is the difference
    assert top["fidelity"]
    assert set(top["fidelity"].values()) == {0.8}
    assert "Brief 2" not in top["fidelity"]
    assert top["agreement"] == pytest.approx(0.1) or top["agreement"] == pytest.approx(0.5)
    assert all(e[3].startswith("t/") and e[0] != e[1] for e in seen)
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(SystemExit, match="No briefs"):
        cli.main(
            ["diagram-search", str(empty), "--experiment", "t", "--authors", "a", "--judges", "j", "--reference", "r"]
        )
    with pytest.raises(SystemExit, match="no valid combination"):
        cli.main(
            ["diagram-search", str(corpus), "--experiment", "t", "--authors", "a", "--judges", "a", "--reference", "r"]
        )


def test_a_cost_weight_makes_a_cheaper_slightly_worse_combination_win():
    cheap, dear = S.Combo("a1", "j1", "s1"), S.Combo("a2", "j1", "s1")
    space = S.Space(("a1", "a2"), ("j1",), ("s1",))

    def evaluate(c, titles):
        return S.Result(
            dict.fromkeys(titles, 0.8 if c == cheap else 0.85), cost=(0.001 if c == cheap else 0.05) * len(titles)
        )

    for weight, winner in ((0.0, dear), (2.0, cheap)):
        records, _ = S.anneal(space, TITLES, evaluate, steps=6, cost_weight=weight, seed=0)
        top = S.ranking(records, cost_weight=weight)[0]
        assert top.combo == winner
    assert records[dear].cost_per_run == pytest.approx(0.05)
    assert records[dear].value(2.0) == pytest.approx(0.85 - 0.1)
