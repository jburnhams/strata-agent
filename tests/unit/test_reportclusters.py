"""Grouping problem reports and learnings by what they say (`reportclusters.py`): the grouping itself, identity across refreshes,
naming, the worker step, and the API and CLI that read and resolve groups. The embedder is a stand-in that gives a text the direction of
its topic word; everything else (database, engine runs, HTTP, CLI) is real."""

import json

import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from strataagent import cli, db, llm, reportclusters, settings
from strataagent.models import LearningCandidate, ProblemReport, ReportCluster, ReportVector
from strataagent.reportclusters import RefreshResult

TOPICS = ["chatrole", "labels", "judge", "palette"]
VARIANTS = ["lesson", "quota"]  # two ways one topic goes wrong: alike enough to be one issue, not one group of reports


def embedder(texts: list[str]) -> np.ndarray:
    """A text points at its topic's axis (and its variant's), a little off it by a hash of the text so members are alike but not equal."""
    width = len(TOPICS) + len(VARIANTS) + 1
    out = np.zeros((len(texts), width), dtype=np.float32)
    for i, text in enumerate(texts):
        for k, topic in enumerate(TOPICS):
            if topic in text:
                out[i, k] = 1.0
        for k, variant in enumerate(VARIANTS):
            if variant in text:
                out[i, len(TOPICS) + k] = 1.0
        out[i, -1] = (hash(text) % 7) / 40.0
        if not out[i, :-1].any():
            out[i, -1] = 1.0
    return out


class Namer:
    """Plays the naming model: gives each group in the request a title built from its first line, and counts its calls."""

    def __init__(self, answer: str | None = None) -> None:
        self.calls = 0
        self.answer = answer
        self.seen: list[str] = []

    def complete(self, req: llm.LlmRequest) -> llm.LlmResponse:
        self.calls += 1
        self.seen.append(req.messages[0]["content"] if isinstance(req.messages[0]["content"], str) else "")
        if self.answer is not None:
            return llm.LlmResponse(text=self.answer)
        groups: list[dict[str, object]] = []
        lines = self.seen[-1].splitlines()
        for n, line in enumerate(lines):
            if line.startswith("Group "):
                gid = int(line.split()[1])
                topic = next(
                    (x for x in TOPICS if x in lines[n + 1]), "other"
                )  # the first member's topic names the group
                groups.append({"id": gid, "title": f"{topic} issue", "summary": f"{topic} fails."})
        return llm.LlmResponse(text=json.dumps({"clusters": groups}))

    def submit_async(self, req: llm.LlmRequest) -> int:  # pragma: no cover
        raise AssertionError("not used")

    def poll_async(self, job_id: int) -> llm.LlmResponse | None:  # pragma: no cover
        raise AssertionError("not used")


def add_problem(
    s: Session, topic: str, n: int = 0, priority: str = "blocker", run_id: int | None = None
) -> ProblemReport:
    p = ProblemReport(
        run_id=run_id,
        template_name="diagram.specialist",
        subject_kind="tool",
        subject_name=f"{topic}-tool",
        priority=priority,
        problem=f"{topic} fails in a way number {n}",
        expected="fix it",
    )
    s.add(p)
    s.commit()
    return p


def add_learning(s: Session, topic: str, n: int = 0) -> LearningCandidate:
    item = LearningCandidate(
        run_id=None,
        template_name="story.write",
        category="procedure",
        subject_kind="tool",
        subject_name=f"{topic}-tool",
        observation=f"{topic} observation {n}",
        implication="do this",
        evidence="seen",
        confidence="observed_once",
    )
    s.add(item)
    s.commit()
    return item


def partition(groups: list[int]) -> set[frozenset[int]]:
    by: dict[int, set[int]] = {}
    for i, g in enumerate(groups):
        by.setdefault(g, set()).add(i)
    return {frozenset(v) for v in by.values()}


def unit(vectors: list[list[float]]) -> np.ndarray:
    v = np.array(vectors, dtype=np.float32)
    return v / np.linalg.norm(v, axis=1, keepdims=True)


# ---- the grouping ---------------------------------------------------------------------------------------------------------------


def test_average_link_groups_close_vectors_and_keeps_far_ones_apart() -> None:
    vecs = unit([[1, 0, 0], [1, 0.05, 0], [0, 1, 0], [0.02, 1, 0], [0, 0, 1]])
    labels = reportclusters.average_link(vecs, 0.9)
    assert labels == [0, 0, 1, 1, 2]


def test_average_link_extremes_and_empty() -> None:
    vecs = unit([[1, 0], [1, 0.3], [0, 1]])
    assert reportclusters.average_link(vecs, 0.99) == [0, 1, 2]  # nothing that alike
    assert reportclusters.average_link(vecs, 0.0) == [0, 0, 0]  # everything merges
    assert reportclusters.average_link(vecs[:0], 0.9) == []
    assert reportclusters.average_link(vecs[:1], 0.9) == [0]


def test_average_link_does_not_depend_on_the_order_of_the_rows() -> None:
    rng = np.random.default_rng(3)
    centres = rng.normal(size=(5, 16))
    vecs = unit([list(centres[i % 5] + rng.normal(scale=0.15, size=16)) for i in range(60)])
    base = partition(reportclusters.average_link(vecs, 0.8))
    assert len(base) == 5
    for seed in range(5):
        order = np.random.default_rng(seed).permutation(len(vecs))
        shuffled = reportclusters.average_link(vecs[order], 0.8)
        # map the shuffled rows back to the original row numbers before comparing the partitions
        back = {int(order[i]): g for i, g in enumerate(shuffled)}
        assert partition([back[i] for i in range(len(vecs))]) == base


def test_average_link_uses_the_mean_of_all_pairs_not_the_closest_pair() -> None:
    # a chain a-b-c: a~b and b~c are close, a~c is far; single-link would make one group, average-link must not join c to {a, b}
    vecs = unit([[1, 0], [1, 0.5], [0.4, 1]])
    assert reportclusters.average_link(vecs, 0.93) != [0, 0, 0]


def test_match_identities_continues_a_group_that_kept_most_members() -> None:
    old = {1: 10, 2: 10, 3: 10, 4: 20, 5: 20}
    new = {1: 0, 2: 0, 3: 0, 4: 1, 5: 1, 6: 1}  # 6 is new, 4 and 5 stay together
    assert reportclusters.match_identities(old, new) == {0: 10, 1: 20}


def test_match_identities_gives_an_old_group_to_one_new_group_only() -> None:
    old = dict.fromkeys(range(1, 7), 7)
    new = {1: 0, 2: 0, 3: 0, 4: 1, 5: 1, 6: 1}  # a split: the larger overlap (ties: lower label) keeps the old identity
    got = reportclusters.match_identities(old, new)
    assert got == {0: 7, 1: None}


def test_match_identities_ignores_a_small_overlap() -> None:
    old = {1: 5, 2: 5, 3: 5, 4: 5, 5: 5}
    new = {1: 0, 6: 0, 7: 0, 8: 0, 9: 0}  # one of five shared: a different group
    assert reportclusters.match_identities(old, new) == {0: None}


# ---- vectors --------------------------------------------------------------------------------------------------------------------


def test_embed_missing_embeds_once_and_again_when_the_text_changes(db_session: Session) -> None:
    p = add_problem(db_session, "judge")
    assert reportclusters.embed_missing(db_session, "problem", embedder) == 1
    assert reportclusters.embed_missing(db_session, "problem", embedder) == 0
    stored = db_session.scalars(select(ReportVector)).one()
    assert stored.dim == len(TOPICS) + len(VARIANTS) + 1
    assert np.isclose(np.linalg.norm(np.frombuffer(stored.vector, dtype="<f4")), 1.0, atol=1e-5)
    p.problem = "palette is wrong now"
    db_session.commit()
    assert reportclusters.embed_missing(db_session, "problem", embedder) == 1
    assert len(db_session.scalars(select(ReportVector)).all()) == 1  # replaced, not added


def test_embed_missing_refuses_a_short_answer(db_session: Session) -> None:
    add_problem(db_session, "judge")
    add_problem(db_session, "labels")
    with pytest.raises(RuntimeError, match="1 vectors for 2 texts"):
        reportclusters.embed_missing(db_session, "problem", lambda texts: embedder(texts)[:1])


# ---- a refresh ------------------------------------------------------------------------------------------------------------------


def test_refresh_groups_by_topic_and_keeps_identity_as_reports_arrive(db_session: Session) -> None:
    for n in range(4):
        add_problem(db_session, "chatrole", n)
    for n in range(3):
        add_problem(db_session, "labels", n)
    first = reportclusters.refresh(db_session, embedder=embedder, similarity=0.85)
    assert [(r.kind, r.reports, r.clusters, r.embedded) for r in first] == [("problem", 7, 2, 7), ("learning", 0, 0, 0)]
    before = {
        c.id: sorted(v.item_id for v in reportclusters.members_of(db_session, c))
        for c in db_session.scalars(select(ReportCluster))
    }
    assert sorted(len(v) for v in before.values()) == [3, 4]

    add_problem(db_session, "chatrole", 9)
    add_problem(db_session, "judge", 0)
    second = reportclusters.refresh(db_session, embedder=embedder, similarity=0.85)
    assert second[0].embedded == 2
    assert second[0].clusters == 3
    after = {
        c.id: sorted(v.item_id for v in reportclusters.members_of(db_session, c))
        for c in db_session.scalars(select(ReportCluster))
    }
    for cid, members in before.items():
        assert set(members) <= set(after[cid])  # the old groups kept their ids
    assert len(after[max(before, key=lambda c: len(before[c]))]) == 5  # and the chatrole group grew by one


def test_refresh_drops_groups_whose_reports_are_gone_and_leaves_no_vectors_behind(db_session: Session) -> None:
    gone = [add_problem(db_session, "palette", n) for n in range(2)]
    add_problem(db_session, "judge")
    reportclusters.refresh(db_session, embedder=embedder, similarity=0.85)
    for p in gone:
        db_session.delete(p)
    db_session.commit()
    result = reportclusters.refresh(db_session, embedder=embedder, similarity=0.85)
    assert result[0].reports == 1
    assert result[0].clusters == 1
    assert len(db_session.scalars(select(ReportVector)).all()) == 1
    assert len(db_session.scalars(select(ReportCluster)).all()) == 1


def test_refresh_groups_learnings_apart_from_problems(db_session: Session) -> None:
    add_problem(db_session, "judge")
    add_learning(db_session, "judge", 1)
    add_learning(db_session, "judge", 2)
    result = {r.kind: r for r in reportclusters.refresh(db_session, embedder=embedder, similarity=0.85)}
    assert (result["problem"].clusters, result["learning"].clusters) == (1, 1)
    assert result["learning"].reports == 2


def test_the_fallback_title_is_the_subject_of_the_member_nearest_the_centre(db_session: Session) -> None:
    offsets = {"high": 0.2, "middle": 0.0, "low": -0.2}

    def by_offset(texts: list[str]) -> np.ndarray:
        return np.array([[1.0, next(v for k, v in offsets.items() if k in t)] for t in texts], dtype=np.float32)

    for name in offsets:
        db_session.add(
            ProblemReport(
                run_id=None,
                template_name="t",
                subject_kind="tool",
                subject_name=f"{name}-tool",
                priority="note",
                problem=f"{name} fails",
                expected="fix it",
            )
        )
    db_session.commit()
    reportclusters.refresh(db_session, embedder=by_offset, similarity=0.85)
    cluster = db_session.scalars(select(ReportCluster)).one()
    assert (cluster.title, cluster.title_source, cluster.summary) == ("tool:middle-tool", "auto", "")


# ---- naming ---------------------------------------------------------------------------------------------------------------------


def test_refresh_names_groups_of_two_or_more_and_not_singletons(db_session: Session) -> None:
    for n in range(3):
        add_problem(db_session, "judge", n)
    add_problem(db_session, "palette")
    namer = Namer()
    result = reportclusters.refresh(db_session, embedder=embedder, similarity=0.85, client=namer, title_model="namer")
    assert result[0].named == 1
    assert namer.calls == 1
    named = db_session.scalars(select(ReportCluster).where(ReportCluster.title_source == "model")).one()
    assert (named.title, named.summary, named.title_size) == ("judge issue", "judge fails.", 3)
    single = db_session.scalars(select(ReportCluster).where(ReportCluster.title_source == "auto")).one()
    assert single.title == "tool:palette-tool"
    assert "judge fails" in namer.seen[0]
    assert "palette fails" not in namer.seen[0]


def test_a_named_group_is_not_named_again_until_it_has_grown_well_past_its_size(db_session: Session) -> None:
    for n in range(4):
        add_problem(db_session, "judge", n)
    namer = Namer()
    reportclusters.refresh(db_session, embedder=embedder, similarity=0.85, client=namer, title_model="namer")
    assert namer.calls == 1
    add_problem(db_session, "judge", 10)  # 5 of a title written for 4
    reportclusters.refresh(db_session, embedder=embedder, similarity=0.85, client=namer, title_model="namer")
    assert namer.calls == 1
    for n in range(11, 14):  # 8 = twice the size the title was written for
        add_problem(db_session, "judge", n)
    reportclusters.refresh(db_session, embedder=embedder, similarity=0.85, client=namer, title_model="namer")
    assert namer.calls == 2
    assert db_session.scalars(select(ReportCluster)).one().title_size == 8


def test_a_naming_answer_that_is_not_json_keeps_the_fallback_and_raises(db_session: Session) -> None:
    for n in range(2):
        add_problem(db_session, "judge", n)
    with pytest.raises(ValueError, match="clusters list"):
        reportclusters.refresh(
            db_session, embedder=embedder, similarity=0.85, client=Namer("sorry, no"), title_model="namer"
        )
    cluster = db_session.scalars(select(ReportCluster)).one()  # grouped and kept all the same
    assert (cluster.title, cluster.title_source) == ("tool:judge-tool", "auto")
    assert reportclusters.unnamed(db_session)


def test_parse_titles_skips_what_it_cannot_use() -> None:
    text = 'noise {"clusters": [{"id": 1, "title": " A ", "summary": "s"}, {"id": "x", "title": "B"}, {"id": 3}, 5, {"id": 4, "title": ""}]} tail'
    assert reportclusters._parse_titles(text) == {1: ("A", "s")}  # pyright: ignore[reportPrivateUsage]


# ---- the worker's step ----------------------------------------------------------------------------------------------------------


def test_auto_refresh_works_only_when_something_is_new_and_backs_off_after_a_failure(db_session: Session) -> None:
    now = [0.0]
    calls: list[int] = []

    def flaky(texts: list[str]) -> np.ndarray:
        calls.append(len(texts))
        if len(calls) == 1:
            raise RuntimeError("the model service is down")
        return embedder(texts)

    step = reportclusters.AutoRefresh(flaky, backoff_s=100, clock=lambda: now[0])
    assert step(db_session, None) == []
    assert calls == []  # nothing to do: no model call
    add_problem(db_session, "judge")
    assert step(db_session, None) == []
    assert calls == [1]  # failed
    assert step(db_session, None) == []
    assert calls == [1]  # backing off
    now[0] = 101.0
    done = step(db_session, None)
    assert calls == [1, 1]
    assert [r.reports for r in done] == [1, 0]
    assert step(db_session, None) == []
    assert calls == [1, 1]  # up to date


def test_auto_refresh_is_off_with_the_setting(db_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    add_problem(db_session, "judge")
    monkeypatch.setattr(settings.SETTINGS, "get", lambda name: "false" if name == "cluster_reports" else "")
    assert reportclusters.AutoRefresh(embedder)(db_session, None) == []
    assert db_session.scalars(select(ReportVector)).all() == []


# ---- reading and resolving ------------------------------------------------------------------------------------------------------


def seeded(db_session: Session) -> None:
    for n in range(3):
        add_problem(db_session, "chatrole", n, "blocker", run_id=None)
    for n in range(2):
        add_problem(db_session, "labels", n, "impairment")
    add_problem(db_session, "judge", 0, "note")
    reportclusters.refresh(db_session, embedder=embedder, similarity=0.85)


def test_list_clusters_ranks_open_blockers_first(db_session: Session) -> None:
    seeded(db_session)
    groups = reportclusters.list_clusters(db_session, "problem")
    assert [(g.size, g.blockers, g.impairments) for g in groups] == [(3, 3, 0), (2, 0, 2), (1, 0, 0)]
    assert groups[0].subjects == ["tool:chatrole-tool"]
    assert groups[0].templates == ["diagram.specialist"]
    assert groups[0].member_ids == [1, 2, 3]
    assert [g.size for g in reportclusters.list_clusters(db_session, "problem", min_size=2)] == [3, 2]


def test_set_cluster_status_changes_every_member_and_drops_the_group_from_the_open_list(db_session: Session) -> None:
    seeded(db_session)
    top = reportclusters.list_clusters(db_session, "problem")[0]
    assert reportclusters.set_cluster_status(db_session, top.id, "resolved") == 3
    assert reportclusters.set_cluster_status(db_session, top.id, "resolved") == 0
    assert top.id not in [g.id for g in reportclusters.list_clusters(db_session, "problem", only_open=True)]
    assert reportclusters.get_cluster(db_session, top.id).open == 0
    with pytest.raises(ValueError, match="problem group's status is one of"):
        reportclusters.set_cluster_status(db_session, top.id, "promoted")
    with pytest.raises(KeyError, match="no report cluster 9999"):
        reportclusters.set_cluster_status(db_session, 9999, "resolved")
    with pytest.raises(KeyError, match="no report cluster 9999"):
        reportclusters.get_cluster(db_session, 9999)


def test_learning_groups_take_learning_statuses(db_session: Session) -> None:
    add_learning(db_session, "judge", 1)
    add_learning(db_session, "judge", 2)
    reportclusters.refresh(db_session, embedder=embedder, similarity=0.85)
    group = reportclusters.list_clusters(db_session, "learning")[0]
    assert reportclusters.set_cluster_status(db_session, group.id, "rejected") == 2
    assert {item.status for item in db_session.scalars(select(LearningCandidate))} == {"rejected"}
    with pytest.raises(ValueError, match="learning group's status is one of"):
        reportclusters.set_cluster_status(db_session, group.id, "resolved")


def test_the_api_lists_shows_and_resolves_groups(client: TestClient) -> None:
    with db.session() as s:
        seeded(s)
    groups = client.get("/api/clusters").json()
    assert [g["size"] for g in groups] == [3, 2, 1]
    assert client.get("/api/clusters", params={"min_size": 2, "only_open": "true"}).json() == groups[:2]
    assert client.get("/api/clusters", params={"kind": "learning"}).json() == []
    top = groups[0]["id"]
    assert client.get(f"/api/clusters/{top}").json() == groups[0]
    done = client.patch(f"/api/clusters/{top}", json={"status": "resolved"})
    assert done.status_code == 200
    assert done.json()["open"] == 0
    assert {p["status"] for p in client.get("/api/problems").json() if p["id"] in groups[0]["member_ids"]} == {
        "resolved"
    }
    assert client.patch(f"/api/clusters/{top}", json={"status": "bogus"}).status_code == 422
    assert client.get("/api/clusters/9999").status_code == 404
    assert client.patch("/api/clusters/9999", json={"status": "open"}).status_code == 404


def test_the_cli_lists_and_resolves_groups(db_env: str, capsys: pytest.CaptureFixture[str]) -> None:
    with db.session() as s:
        seeded(s)
    assert cli.main(["clusters", "--json"]) == 0
    listed = json.loads(capsys.readouterr().out)
    assert [g["size"] for g in listed] == [3, 2, 1]
    assert cli.main(["clusters"]) == 0
    assert "3 reports\t3 open\t3 blockers" in capsys.readouterr().out
    assert cli.main(["clusters", "resolve", str(listed[0]["id"])]) == 0
    assert "3 reports set to resolved" in capsys.readouterr().out
    assert cli.main(["clusters", "set-status", str(listed[0]["id"]), "--status", "triaged"]) == 0
    assert cli.main(["clusters", "reopen", str(listed[0]["id"])]) == 0
    assert "3 reports set to open" in capsys.readouterr().out
    with pytest.raises(SystemExit, match="no report cluster 99"):
        cli.main(["clusters", "resolve", "99"])
    with pytest.raises(SystemExit, match="needs a group id"):
        cli.main(["clusters", "set-status"])


def test_refresh_result_is_a_plain_record() -> None:
    assert RefreshResult(kind="problem").model_dump() == {
        "kind": "problem",
        "embedded": 0,
        "clusters": 0,
        "reports": 0,
        "named": 0,
        "merged": 0,
    }


def test_the_worker_pass_runs_the_grouping_step_after_the_runs(db_session: Session) -> None:
    from strataagent import worker

    add_problem(db_session, "judge", 1)
    add_problem(db_session, "judge", 2)
    step = reportclusters.AutoRefresh(embedder)
    worker.tick(db_session, llm_client=Namer(), cluster_reports=step)
    assert [g.size for g in reportclusters.list_clusters(db_session, "problem")] == [2]
    assert reportclusters.list_clusters(db_session, "problem")[0].named_by_model  # the same pass named it


# ---- the second level: the same issue in other words ----------------------------------------------------------------------------


def two_ways_to_fail(s: Session) -> None:
    """Judge fails in two ways (3 and 2 reports: two groups) and the labels check in one (2), all named."""
    for n in range(3):
        add_problem(s, "judge-lesson", n)
    for n in range(2):
        add_problem(s, "judge-quota", n)
    for n in range(2):
        add_problem(s, "labels", n)


def test_groups_that_say_the_same_thing_in_other_words_are_folded_into_the_oldest(db_session: Session) -> None:
    two_ways_to_fail(db_session)
    result = reportclusters.refresh(db_session, embedder=embedder, similarity=0.85, client=Namer(), title_model="m")
    assert (result[0].clusters, result[0].named, result[0].merged) == (3, 3, 1)
    issues = reportclusters.list_clusters(db_session, "problem")
    assert [(g.size, g.groups, g.title) for g in issues] == [(5, 2, "judge issue"), (2, 1, "labels issue")]
    assert issues[0].member_ids == [1, 2, 3, 4, 5]
    oldest = min(c.id for c in db_session.scalars(select(ReportCluster)) if c.title == "judge issue")
    assert issues[0].id == oldest
    folded = db_session.scalars(select(ReportCluster).where(ReportCluster.merged_into.is_not(None))).one()
    assert folded.merged_into == oldest
    assert folded.id > oldest


def test_a_refresh_with_nothing_new_keeps_the_folding(db_session: Session) -> None:
    two_ways_to_fail(db_session)
    namer = Namer()
    reportclusters.refresh(db_session, embedder=embedder, similarity=0.85, client=namer, title_model="m")
    before = reportclusters.list_clusters(db_session, "problem")
    again = reportclusters.refresh(db_session, embedder=embedder, similarity=0.85, client=namer, title_model="m")
    assert namer.calls == 1
    assert again[0].merged == 1
    assert reportclusters.list_clusters(db_session, "problem") == before


def test_an_issue_is_resolved_with_every_group_folded_into_it(db_session: Session) -> None:
    two_ways_to_fail(db_session)
    reportclusters.refresh(db_session, embedder=embedder, similarity=0.85, client=Namer(), title_model="m")
    folded = db_session.scalars(select(ReportCluster).where(ReportCluster.merged_into.is_not(None))).one()
    # asking by the folded group's id is asking for its issue
    assert reportclusters.get_cluster(db_session, folded.id).size == 5
    assert reportclusters.set_cluster_status(db_session, folded.id, "resolved") == 5
    assert sorted(g.open for g in reportclusters.list_clusters(db_session, "problem")) == [0, 2]
    statuses = {p.subject_name: p.status for p in db_session.scalars(select(ProblemReport))}
    assert statuses == {"judge-lesson-tool": "resolved", "judge-quota-tool": "resolved", "labels-tool": "open"}


def test_a_group_that_is_not_named_is_never_folded(db_session: Session) -> None:
    two_ways_to_fail(db_session)
    result = reportclusters.refresh(db_session, embedder=embedder, similarity=0.85)  # no naming model
    assert result[0].merged == 0
    assert [g.groups for g in reportclusters.list_clusters(db_session, "problem")] == [1, 1, 1]


def test_folding_forgets_a_group_that_lost_its_partner(db_session: Session) -> None:
    two_ways_to_fail(db_session)
    reportclusters.refresh(db_session, embedder=embedder, similarity=0.85, client=Namer(), title_model="m")
    for p in db_session.scalars(select(ProblemReport).where(ProblemReport.subject_name == "judge-quota-tool")):
        db_session.delete(p)
    db_session.commit()
    result = reportclusters.refresh(db_session, embedder=embedder, similarity=0.85, client=Namer(), title_model="m")
    assert result[0].merged == 0
    assert [g.groups for g in reportclusters.list_clusters(db_session, "problem")] == [1, 1]
    assert (
        len(db_session.scalars(select(ReportVector).where(ReportVector.kind == "group")).all()) == 2
    )  # stale vector gone


def test_merge_needs_two_named_groups_and_a_full_answer_from_the_embedder(db_session: Session) -> None:
    assert reportclusters.merge_named(db_session, "problem", embedder, 0.8) == 0
    two_ways_to_fail(db_session)
    reportclusters.refresh(db_session, embedder=embedder, similarity=0.85, client=Namer(), title_model="m")
    for v in db_session.scalars(select(ReportVector).where(ReportVector.kind == "group")):
        db_session.delete(v)
    db_session.commit()
    with pytest.raises(RuntimeError, match="1 vectors for 3 texts"):
        reportclusters.merge_named(db_session, "problem", lambda texts: embedder(texts)[:1], 0.8)


def test_a_failed_embed_leaves_the_earlier_merge_links_alone(db_session: Session) -> None:
    two_ways_to_fail(db_session)
    reportclusters.refresh(db_session, embedder=embedder, similarity=0.85, client=Namer(), title_model="m")
    before = {c.id: c.merged_into for c in db_session.scalars(select(ReportCluster))}
    assert any(v is not None for v in before.values())
    for v in db_session.scalars(select(ReportVector).where(ReportVector.kind == "group")):
        db_session.delete(v)  # the next merge has to embed again, and the service is down
    db_session.commit()

    def down(texts: list[str]) -> list[list[float]]:
        raise RuntimeError("the models service is down")

    with pytest.raises(RuntimeError, match="down"):
        reportclusters.merge_named(db_session, "problem", down, 0.8)
    db_session.rollback()  # what the worker does on failure
    assert {c.id: c.merged_into for c in db_session.scalars(select(ReportCluster))} == before


# ---- corners --------------------------------------------------------------------------------------------------------------------


def naive_average_link(vecs: np.ndarray, similarity: float) -> list[int]:
    """The textbook version, O(n^3), written from the definition (mean pairwise distance), to check the fast one against."""
    groups = [[i] for i in range(len(vecs))]
    dist = 1.0 - vecs @ vecs.T
    while len(groups) > 1:
        best: tuple[float, int, int] | None = None
        for a in range(len(groups)):
            for b in range(a + 1, len(groups)):
                d = float(np.mean([dist[i, j] for i in groups[a] for j in groups[b]]))
                if best is None or d < best[0]:
                    best = (d, a, b)
        assert best is not None
        if best[0] > 1.0 - similarity:
            break
        groups[best[1]].extend(groups.pop(best[2]))
    labels = [0] * len(vecs)
    for g, members in enumerate(sorted(groups, key=min)):
        for i in members:
            labels[i] = g
    return labels


@pytest.mark.parametrize("seed", range(6))
def test_average_link_agrees_with_the_textbook_definition(seed: int) -> None:
    rng = np.random.default_rng(seed)
    vecs = unit(rng.normal(size=(25, 4)).tolist()).astype(np.float64)
    for similarity in (0.2, 0.5, 0.8):
        assert reportclusters.average_link(vecs.astype(np.float32), similarity) == naive_average_link(vecs, similarity)


def test_refresh_after_every_report_is_gone_leaves_nothing(db_session: Session) -> None:
    only = [add_problem(db_session, "judge", n) for n in range(2)]
    reportclusters.refresh(db_session, embedder=embedder, similarity=0.85)
    for p in only:
        db_session.delete(p)
    db_session.commit()
    assert reportclusters.refresh(db_session, embedder=embedder, similarity=0.85)[0].clusters == 0
    assert db_session.scalars(select(ReportCluster)).all() == []
    assert db_session.scalars(select(ReportVector)).all() == []


def test_parse_titles_refuses_text_that_is_not_json() -> None:
    with pytest.raises(ValueError, match="clusters list"):
        reportclusters._parse_titles("{not json}")  # pyright: ignore[reportPrivateUsage]


def test_a_naming_answer_that_leaves_a_group_out_names_the_others_then_raises(db_session: Session) -> None:
    for n in range(2):
        add_problem(db_session, "judge", n)
    for n in range(2):
        add_problem(db_session, "labels", n)
    first_id = None

    class Half(Namer):
        def complete(self, req: llm.LlmRequest) -> llm.LlmResponse:
            nonlocal first_id
            full = json.loads(super().complete(req).text)
            first_id = full["clusters"][0]["id"]
            return llm.LlmResponse(text=json.dumps({"clusters": full["clusters"][:1]}))

    with pytest.raises(RuntimeError, match="left out group"):  # a failure, so the worker waits before it asks again
        reportclusters.refresh(db_session, embedder=embedder, similarity=0.85, client=Half(), title_model="m")
    assert [c.id for c in db_session.scalars(select(ReportCluster).where(ReportCluster.title_source == "model"))] == [
        first_id
    ]
    assert reportclusters.unnamed(db_session)  # the other is asked again after the backoff


def test_the_worker_step_backs_off_after_an_answer_that_leaves_a_group_out(db_session: Session) -> None:
    for topic in ("judge", "labels"):
        for n in range(2):
            add_problem(db_session, topic, n)
    now = [0.0]
    silent = Namer(answer=json.dumps({"clusters": []}))
    step = reportclusters.AutoRefresh(embedder, backoff_s=100, clock=lambda: now[0])
    assert step(db_session, silent) == []
    calls = silent.calls
    assert calls > 0
    assert step(db_session, silent) == []  # inside the backoff: nothing is asked again
    assert silent.calls == calls
    now[0] = 101.0
    step(db_session, silent)
    assert silent.calls > calls


def test_naming_runs_ten_groups_to_a_call_and_keeps_each_batch(db_session: Session) -> None:
    for g in range(12):  # twelve groups of two, each its own topic word, so the batches are 10 and 2
        for n in range(2):
            db_session.add(
                ProblemReport(
                    run_id=None,
                    template_name="t",
                    subject_kind="tool",
                    subject_name=f"s{g}",
                    priority="note",
                    problem=f"topic{g} fails {n}",
                    expected="fix it",
                )
            )
    db_session.commit()

    def spread(texts: list[str]) -> np.ndarray:
        out = np.zeros((len(texts), 13), dtype=np.float32)
        for i, t in enumerate(texts):
            out[i, int(t.split("topic")[1].split()[0]) if "topic" in t else 12] = 1.0  # a group's title is not a report
        return out

    namer = Namer()
    result = reportclusters.refresh(db_session, embedder=spread, similarity=0.85, client=namer, title_model="m")
    assert namer.calls == 2
    assert [b.count("Group ") for b in namer.seen] == [10, 2]
    assert result[0].named == 12


def test_a_naming_run_that_does_not_finish_keeps_the_fallback_and_raises(db_session: Session) -> None:
    for n in range(2):
        add_problem(db_session, "judge", n)

    class Wanders(Namer):
        def complete(self, req: llm.LlmRequest) -> llm.LlmResponse:
            call = llm.LlmToolCall(id="c1", name="NoSuchTool", arguments={})
            return llm.LlmResponse(tool_calls=[call])

    with pytest.raises(RuntimeError, match="naming run #"):
        reportclusters.refresh(db_session, embedder=embedder, similarity=0.85, client=Wanders(), title_model="m")
    assert [c.title_source for c in db_session.scalars(select(ReportCluster))] == ["auto"]


def test_a_changed_title_is_embedded_again_for_folding(db_session: Session) -> None:
    two_ways_to_fail(db_session)
    reportclusters.refresh(db_session, embedder=embedder, similarity=0.85, client=Namer(), title_model="m")
    group = db_session.scalars(select(ReportCluster).where(ReportCluster.title == "labels issue")).one()
    group.title = "labels issue, worded differently"
    db_session.commit()
    reportclusters.merge_named(db_session, "problem", embedder, 0.8)
    stored = db_session.scalars(
        select(ReportVector).where(ReportVector.kind == "group", ReportVector.item_id == group.id)
    ).one()
    assert stored.text_sha == reportclusters._sha(f"{group.title}. {group.summary}")  # pyright: ignore[reportPrivateUsage]


def test_a_report_embedded_but_not_yet_grouped_is_left_out_of_the_list(db_session: Session) -> None:
    add_problem(db_session, "judge")
    reportclusters.embed_missing(db_session, "problem", embedder)
    assert reportclusters.list_clusters(db_session, "problem") == []


def test_an_empty_group_is_not_an_issue(db_session: Session) -> None:
    empty = ReportCluster(kind="problem", title="nothing in it")
    db_session.add(empty)
    db_session.commit()
    with pytest.raises(KeyError, match="has no reports"):
        reportclusters.get_cluster(db_session, empty.id)


def test_the_cli_refresh_embeds_groups_and_reports(
    db_env: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from strataagent.reviewdata import hints

    seen: dict[str, object] = {}

    def fake_embedder(model: str = "", base_url: str | None = None, app: str = "") -> object:
        seen["app"] = app  # the model service is the one true external here: the embedder stands in for it
        return embedder

    monkeypatch.setattr(hints, "strata_embedder", fake_embedder)
    with db.session() as s:
        for n in range(3):
            add_problem(s, "judge", n)
        add_learning(s, "judge", 1)
    assert cli.main(["clusters", "refresh", "--no-names", "--similarity", "0.85"]) == 0
    out = capsys.readouterr().out
    assert "problem: 3 reports in 1 groups (3 embedded, 0 named)" in out
    assert "learning: 1 reports in 1 groups (1 embedded, 0 named)" in out
    assert seen["app"] == reportclusters.EMBED_APP
    assert cli.main(["clusters", "--min-size", "2", "--open"]) == 0
    assert "3 reports\t3 open" in capsys.readouterr().out


def test_the_cli_refresh_says_why_it_failed(db_env: str, monkeypatch: pytest.MonkeyPatch) -> None:
    from strataagent.reviewdata import hints

    def short(texts: list[str]) -> np.ndarray:
        return embedder(texts)[:0]

    monkeypatch.setattr(hints, "strata_embedder", lambda **_: short)
    with db.session() as s:
        add_problem(s, "judge")
    with pytest.raises(SystemExit, match="1 texts"):
        cli.main(["clusters", "refresh", "--no-names"])


def test_refreshing_one_kind_keeps_the_other_kinds_group_vectors(db_session: Session) -> None:
    for topic in ("judge", "labels"):
        for n in range(2):
            add_problem(db_session, topic, n)
            add_learning(db_session, topic, n)
    reportclusters.refresh(db_session, embedder=embedder, similarity=0.85, client=Namer(), title_model="m")
    kept = {v.item_id for v in db_session.scalars(select(ReportVector).where(ReportVector.kind == "group"))}
    named = {c.id for c in db_session.scalars(select(ReportCluster)) if c.title_source == "model"}
    assert len(named) == 4
    assert kept == named  # the learning groups' vectors survive the problem pass and the other way round
    reportclusters.merge_named(db_session, "problem", embedder, 0.8)
    assert {v.item_id for v in db_session.scalars(select(ReportVector).where(ReportVector.kind == "group"))} == named


def test_group_vectors_of_a_deleted_group_go_even_with_fewer_than_two_named(db_session: Session) -> None:
    db_session.add(
        ReportVector(
            kind="group", item_id=999, model=reportclusters.EMBED_MODEL, text_sha="x", dim=1, vector=b"\0\0\0\0"
        )
    )
    db_session.commit()
    assert reportclusters.merge_named(db_session, "problem", embedder, 0.8) == 0
    assert db_session.scalars(select(ReportVector).where(ReportVector.kind == "group")).all() == []


def test_the_worker_step_waits_out_a_database_error_in_its_own_checks(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(_s: Session) -> bool:
        raise RuntimeError("database is locked")

    monkeypatch.setattr(reportclusters, "pending", broken)
    now = [0.0]
    step = reportclusters.AutoRefresh(embedder, backoff_s=100, clock=lambda: now[0])
    assert step(db_session, None) == []
    monkeypatch.undo()
    assert step.retry_at == 100.0


def test_the_cli_resolves_and_reopens_a_learning_group_with_the_statuses_that_fit_it(
    db_env: str, capsys: pytest.CaptureFixture[str]
) -> None:
    with db.session() as s:
        for n in range(2):
            add_learning(s, "judge", n)
        reportclusters.refresh(s, embedder=embedder, similarity=0.85)
        gid = s.scalars(select(ReportCluster).where(ReportCluster.kind == "learning")).one().id
    assert cli.main(["clusters", "resolve", str(gid)]) == 0
    assert "2 reports set to rejected" in capsys.readouterr().out
    assert cli.main(["clusters", "reopen", str(gid)]) == 0
    assert "2 reports set to candidate" in capsys.readouterr().out
    with pytest.raises(SystemExit, match="resolve needs a group id"):
        cli.main(["clusters", "resolve"])
    with pytest.raises(SystemExit, match="set-status needs --status"):
        cli.main(["clusters", "set-status", str(gid)])


def test_idle_checks_count_rows_instead_of_reading_every_report(db_session: Session) -> None:
    seeded(db_session)
    assert not reportclusters.pending(db_session)
    assert reportclusters.unnamed(db_session)  # the groups of two and three have no model title yet
    reportclusters.refresh(db_session, embedder=embedder, similarity=0.85, client=Namer(), title_model="m")
    assert not reportclusters.unnamed(db_session)
    add_problem(db_session, "judge", 99)
    assert reportclusters.pending(db_session)


# ---- the worker step on a thread of its own -------------------------------------------------------------------------------------


def _own_sessions(db_session: Session):
    from contextlib import contextmanager

    @contextmanager
    def factory():
        with Session(db_session.get_bind()) as s:
            yield s

    return factory


def test_the_worker_step_does_not_hold_the_pass_while_the_models_service_is_busy(db_session: Session) -> None:
    import threading

    add_problem(db_session, "judge", 1)
    add_problem(db_session, "judge", 2)
    namer = Namer()
    release, started = threading.Event(), threading.Event()

    def slow(texts: list[str]) -> np.ndarray:
        started.set()
        assert release.wait(10)  # the GPU queue: a low-priority embed waiting behind a render
        return embedder(texts)

    step = reportclusters.AutoRefresh(slow, session_factory=_own_sessions(db_session))
    assert step(db_session, namer) == []  # returns at once
    assert started.wait(10)
    thread = step.thread
    assert thread is not None
    assert step(db_session, namer) == []  # a second pass does not start a second refresh
    assert step.thread is thread
    release.set()
    thread.join(10)
    assert not thread.is_alive()
    db_session.expire_all()
    assert [g.size for g in reportclusters.list_clusters(db_session, "problem")] == [2]
    assert step(db_session, namer) == []  # nothing left to do: no new thread
    assert step.thread is thread


def test_a_background_refresh_that_fails_is_waited_out(db_session: Session) -> None:
    add_problem(db_session, "judge", 1)

    def down(texts: list[str]) -> np.ndarray:
        raise RuntimeError("the models service is down")

    now = [0.0]
    step = reportclusters.AutoRefresh(
        down, backoff_s=100, clock=lambda: now[0], session_factory=_own_sessions(db_session)
    )
    step(db_session, None)
    assert step.thread is not None
    step.thread.join(10)
    assert step.retry_at == 100.0
    first = step.thread
    step(db_session, None)  # inside the backoff
    assert step.thread is first


def test_a_background_refresh_that_cannot_open_a_session_is_waited_out(db_session: Session) -> None:
    from contextlib import contextmanager

    add_problem(db_session, "judge", 1)

    @contextmanager
    def broken():
        raise RuntimeError("no database")
        yield  # pragma: no cover

    now = [0.0]
    step = reportclusters.AutoRefresh(embedder, backoff_s=100, clock=lambda: now[0], session_factory=broken)
    step(db_session, None)
    assert step.thread is not None
    step.thread.join(10)
    assert step.retry_at == 100.0


def test_a_database_error_in_the_foreground_check_is_waited_out(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(_s: Session) -> bool:
        raise RuntimeError("database is locked")

    monkeypatch.setattr(reportclusters, "pending", broken)
    now = [0.0]
    step = reportclusters.AutoRefresh(
        embedder, backoff_s=100, clock=lambda: now[0], session_factory=_own_sessions(db_session)
    )
    assert step(db_session, None) == []
    assert step.thread is None
    assert step.retry_at == 100.0


def test_a_database_error_in_the_background_threads_checks_is_waited_out(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = reportclusters.pending
    calls = [0]

    def second_call_breaks(s: Session) -> bool:
        calls[0] += 1
        if calls[0] > 1:
            raise RuntimeError("database is locked")
        return real(s)

    add_problem(db_session, "judge", 1)
    monkeypatch.setattr(reportclusters, "pending", second_call_breaks)
    now = [0.0]
    step = reportclusters.AutoRefresh(
        embedder, backoff_s=100, clock=lambda: now[0], session_factory=_own_sessions(db_session)
    )
    step(db_session, None)  # the pass's own check sees work and starts the thread, whose check breaks
    assert step.thread is not None
    step.thread.join(10)
    assert step.retry_at == 100.0


def test_no_transaction_is_open_while_the_embedder_waits(db_session: Session) -> None:
    add_problem(db_session, "judge", 1)
    open_during_wait: list[bool] = []

    def waiting(texts: list[str]) -> np.ndarray:
        open_during_wait.append(db_session.in_transaction())
        return embedder(texts)

    reportclusters.embed_missing(db_session, "problem", waiting)
    assert open_during_wait == [False]
    assert db_session.scalars(select(ReportVector)).all()


def test_the_long_running_worker_groups_on_its_own_thread(monkeypatch: pytest.MonkeyPatch, db_env: str) -> None:
    seen: dict[str, object] = {}

    class Recording(reportclusters.AutoRefresh):
        def __init__(self, embedder_: object, **kw: object) -> None:
            seen.update(kw)
            super().__init__(embedder, **kw)  # pyright: ignore[reportArgumentType]

    class FakeTicker:
        def __init__(self, *_a: object, **_k: object) -> None:
            pass

        def start(self) -> None:
            seen["started"] = True

        def stop(self) -> None:
            seen["stopped"] = True

    class Interrupted:
        def wait(self) -> None:
            raise KeyboardInterrupt

    monkeypatch.setattr(reportclusters, "AutoRefresh", Recording)
    monkeypatch.setattr(cli, "Ticker", FakeTicker)
    monkeypatch.setattr(cli.threading, "Event", Interrupted)
    assert cli.main(["worker"]) == 0
    assert seen["started"] is True
    assert seen["session_factory"] is not None  # the one-off `worker --once` passes none and groups inside the pass
