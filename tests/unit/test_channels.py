"""Gate channels: the question is posted on a GitHub PR, and a principal's reply there answers the gate."""

import datetime as dt
import json
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from strata_python.http_server import ScriptedServer

from strataagent import artifacts, channels, clarify, engine, store, worker
from strataagent.models import AgentRun, ClarifyGate, ClarifyReply
from strataagent.principals import Named, NamedRule, TeamRule
from strataagent.review import config as review_config
from strataagent.review.config import ReviewConfig
from tests.unit.test_approve_action import ACTION, staged_file
from tests.unit.test_clarify import ScriptedLlm, call, tools
from tests.utils.review_fixtures import REPO, LocalGitHub

COMMENTS = f"/repos/{REPO}/issues/7/comments"
CFG = ReviewConfig()  # nobody listed: the repository owner ("octo") may answer


def comment(cid: int, author: str, body: str, kind: str = "User") -> dict[str, object]:
    return {
        "id": cid,
        "user": {"login": author, "type": kind},
        "body": body,
        "created_at": "2026-12-10T10:00:00Z",
    }


def say(server: ScriptedServer, *comments: dict[str, object]) -> None:
    """What the PR conversation holds now."""
    server.routes.pop(("GET", COMMENTS), None)
    server.route("GET", COMMENTS, list(comments))


@pytest.fixture
def github(http_server: ScriptedServer) -> LocalGitHub:
    http_server.route("GET", "/user", {"login": "strata-bot"})
    http_server.route("POST", COMMENTS, {"id": 100})
    say(http_server)
    return LocalGitHub(http_server.url, "unused")


def asking_run(db_session: Session, tmp_path: Path, response: object, **spec: object) -> AgentRun:
    fake = ScriptedLlm([response])  # pyright: ignore[reportArgumentType]
    run = engine.create_run(
        db_session,
        engine.RunSpec(
            initial_user_message="Fix the typo",
            ask_user=True,
            channel=engine.GateChannel(target=f"{REPO}#7"),
            **spec,  # pyright: ignore[reportArgumentType]
        ),
    )
    return engine.drive_run(db_session, run.id, llm_client=fake, tools=tools(), artifact_root=tmp_path)


def clarify_run(db_session: Session, tmp_path: Path) -> AgentRun:
    return asking_run(db_session, tmp_path, call("AskUser", "a1", question="Which colour?", options=["red", "blue"]))


def sync(db_session: Session, github: LocalGitHub) -> None:
    channels.deliver(db_session, github, CFG)
    channels.poll(db_session, github, CFG)


def gate_of(db_session: Session, run: AgentRun) -> ClarifyGate:
    return db_session.scalars(select(ClarifyGate).where(ClarifyGate.run_id == run.id)).one()


def test_the_question_is_posted_once_and_names_who_may_answer(
    db_session: Session, tmp_path: Path, github: LocalGitHub, http_server: ScriptedServer
):
    run = clarify_run(db_session, tmp_path)
    sync(db_session, github)
    sync(db_session, github)
    posts = [r for r in http_server.requests if r.method == "POST"]
    assert len(posts) == 1
    body = posts[0].body.decode()
    assert "Which colour?" in body
    assert "`o1` (red)" in body
    assert "Only `octo` can answer here" in body  # the repository owner, as with an @mention
    gate = gate_of(db_session, run)
    assert gate.external_ref == "100"
    assert clarify.list_for_run(db_session, run.id)[0].channel == f"{REPO}#7"


def test_a_failed_post_is_tried_again_on_the_next_pass(
    db_session: Session, tmp_path: Path, github: LocalGitHub, http_server: ScriptedServer
):
    http_server.routes.pop(("POST", COMMENTS))
    http_server.route("POST", COMMENTS, {"message": "boom"}, status=500, once=True)
    http_server.route("POST", COMMENTS, {"id": 101})
    run = clarify_run(db_session, tmp_path)
    channels.deliver(db_session, github, CFG)
    assert gate_of(db_session, run).external_ref is None
    channels.deliver(db_session, github, CFG)
    assert gate_of(db_session, run).external_ref == "101"


def test_a_principal_option_reply_answers_and_a_participant_note_travels_beside_it(
    db_session: Session, tmp_path: Path, github: LocalGitHub, http_server: ScriptedServer
):
    run = clarify_run(db_session, tmp_path)
    sync(db_session, github)
    say(
        http_server,
        comment(50, "octo", "blue"),  # before the question was posted: answers nothing
        comment(101, "visitor", "I prefer red, honestly"),
        comment(102, "ci-helper[bot]", "red", "Bot"),
        comment(103, "strata-bot", "<!-- strata-gate:9:outcome -->\nmy own comment"),
        comment(104, "OCTO", "Blue."),
    )
    sync(db_session, github)
    sync(db_session, github)  # the same comments again change nothing

    done = clarify.list_for_run(db_session, run.id)[0]
    assert (done.state, done.option_id, done.replied_by) == ("resolved", "o2", "OCTO")
    assert [(r.author, r.sender, r.acted_on) for r in done.replies] == [
        ("visitor", "participant", False),
        ("ci-helper[bot]", "automation", False),
        ("OCTO", "principal", True),
    ]
    resumed = db_session.get_one(AgentRun, run.id, populate_existing=True)
    assert resumed.status == "queued"
    message = json.loads(resumed.state_json)["messages"][-1]["content"]
    assert 'answered your question "Which colour?": blue' in message
    assert 'from="participant" author="visitor">I prefer red, honestly</reply>' in message
    assert "ci-helper" not in message


def test_a_participant_cannot_answer(
    db_session: Session, tmp_path: Path, github: LocalGitHub, http_server: ScriptedServer
):
    run = clarify_run(db_session, tmp_path)
    sync(db_session, github)
    say(http_server, comment(101, "visitor", "blue"))
    sync(db_session, github)
    assert clarify.list_for_run(db_session, run.id)[0].state == "open"
    assert db_session.get_one(AgentRun, run.id, populate_existing=True).status == "waiting_human"


def test_a_written_answer_from_a_principal_resumes_as_text(
    db_session: Session, tmp_path: Path, github: LocalGitHub, http_server: ScriptedServer
):
    run = asking_run(db_session, tmp_path, call("AskUser", "a1", question="What name?"))
    sync(db_session, github)
    say(http_server, comment(101, "octo", "Call it <!-- hidden --> Nova"))
    sync(db_session, github)
    [gate] = clarify.list_for_run(db_session, run.id)
    assert (gate.state, gate.option_id, gate.answer) == ("resolved", None, "Call it  Nova")
    assert gate.replies[0].match == "none"


def test_only_a_principals_exact_yes_starts_the_action(
    db_session: Session, tmp_path: Path, github: LocalGitHub, http_server: ScriptedServer
):
    run = asking_run(
        db_session, tmp_path, call("AskUser", "a1", kind="approve", question="Push the fix?", action=ACTION)
    )
    sync(db_session, github)
    say(http_server, comment(101, "visitor", "approve"), comment(102, "ci-helper[bot]", "approve", "Bot"))
    sync(db_session, github)
    assert clarify.list_for_run(db_session, run.id)[0].state == "open"  # a yes from anyone else approves nothing

    say(http_server, comment(101, "visitor", "approve"), comment(103, "octo", "approve"))
    sync(db_session, github)
    [gate] = clarify.list_for_run(db_session, run.id)
    assert gate.state == "resolved"
    assert gate.execute_run_id is not None
    assert db_session.get_one(AgentRun, run.id, populate_existing=True).status == "done"
    child = db_session.get_one(AgentRun, gate.execute_run_id)
    assert "other_replies" not in child.state_json  # an execute run never gets the other replies


def test_a_conditional_yes_from_a_principal_resumes_the_asking_run(
    db_session: Session, tmp_path: Path, github: LocalGitHub, http_server: ScriptedServer
):
    run = asking_run(
        db_session, tmp_path, call("AskUser", "a1", kind="approve", question="Push the fix?", action=ACTION)
    )
    sync(db_session, github)
    say(http_server, comment(101, "octo", "yes, but on a branch"))
    sync(db_session, github)
    [gate] = clarify.list_for_run(db_session, run.id)
    assert (gate.state, gate.execute_run_id) == ("resolved", None)
    assert db_session.get_one(AgentRun, run.id, populate_existing=True).status == "queued"


def test_a_gate_answered_on_the_run_page_first_takes_no_channel_answer(
    db_session: Session, tmp_path: Path, github: LocalGitHub, http_server: ScriptedServer
):
    run = clarify_run(db_session, tmp_path)
    sync(db_session, github)
    [gate] = clarify.list_for_run(db_session, run.id)
    clarify.reply(db_session, gate.id, clarify.ClarifyReply(bound_digest=gate.bound_digest, option_id="o1"))
    say(http_server, comment(101, "octo", "blue"))
    sync(db_session, github)
    [after] = clarify.list_for_run(db_session, run.id)
    # The run-page answer is kept as an audit row, and the late channel reply is recorded but acted on by nothing.
    assert (after.option_id, after.replied_by) == ("o1", "owner")
    assert [(r.channel, r.acted_on) for r in after.replies] == [("ui", True), ("github_pr", False)]


def test_a_reply_that_loses_the_race_is_recorded_and_changes_nothing(
    db_session: Session, tmp_path: Path, github: LocalGitHub
):
    run = clarify_run(db_session, tmp_path)
    sync(db_session, github)
    gate = gate_of(db_session, run)
    # A principal's reply was recorded, then the run page answered the other way before it could be acted on.
    db_session.add(
        ClarifyReply(
            gate_id=gate.id,
            ref="101",
            author="octo",
            sender="principal",
            text="blue",
            match="exact",
            created=dt.datetime.now(dt.UTC),
            option_id="o2",
        )
    )
    db_session.commit()
    clarify.reply(db_session, gate.id, clarify.ClarifyReply(bound_digest=gate.bound_digest, option_id="o1"))
    channels._answer(db_session, gate)  # pyright: ignore[reportPrivateUsage]
    rows = db_session.scalars(select(ClarifyReply).where(ClarifyReply.channel == "github_pr")).all()
    assert [r.acted_on for r in rows] == [False]
    assert clarify.list_for_run(db_session, run.id)[0].option_id == "o1"


def test_named_principals_replace_the_owner(
    db_session: Session, tmp_path: Path, github: LocalGitHub, http_server: ScriptedServer
):
    cfg = ReviewConfig(tag_allow=["ada"])
    run = clarify_run(db_session, tmp_path)
    channels.deliver(db_session, github, cfg)
    say(http_server, comment(101, "octo", "blue"), comment(102, "ada", "red"))
    channels.poll(db_session, github, cfg)
    [gate] = clarify.list_for_run(db_session, run.id)
    assert (gate.replied_by, gate.option_id) == ("ada", "o1")
    assert next(r for r in gate.replies if r.author == "octo").sender == "participant"
    assert "Only `ada` can answer here" in next(r for r in http_server.requests if r.method == "POST").body.decode()


def test_sync_needs_no_token_or_network_when_no_gate_has_a_channel(db_session: Session, tmp_path: Path):
    engine.create_run(db_session, engine.RunSpec(initial_user_message="go", ask_user=True))
    channels.sync(db_session)  # would build a GitHub client, and fail, if it looked


def test_a_channel_needs_ask_user(db_session: Session):
    with pytest.raises(ValueError, match="needs ask_user"):
        store.create_run_from_input(db_session, store.RunCreateIn(initial_user_message="go", channel=f"{REPO}#7"))
    with pytest.raises(ValueError, match="String should match"):
        store.RunCreateIn(initial_user_message="go", ask_user=True, channel="not a target")
    made = store.create_run_from_input(
        db_session, store.RunCreateIn(initial_user_message="go", ask_user=True, channel=f"{REPO}#7")
    )
    row = db_session.get_one(AgentRun, made.id)
    assert engine.RunSpec.model_validate_json(row.spec_json).channel == engine.GateChannel(target=f"{REPO}#7")


def test_deleting_a_run_removes_its_replies(
    db_session: Session, tmp_path: Path, github: LocalGitHub, http_server: ScriptedServer
):
    run = clarify_run(db_session, tmp_path)
    sync(db_session, github)
    say(http_server, comment(101, "visitor", "hello"))
    sync(db_session, github)
    assert db_session.scalars(select(ClarifyReply)).first() is not None
    store.delete_run(db_session, run.id)
    assert db_session.scalars(select(ClarifyReply)).first() is None


def test_matching_ignores_case_and_trailing_punctuation(db_session: Session, tmp_path: Path):
    run = clarify_run(db_session, tmp_path)
    record = clarify.list_for_run(db_session, run.id)[0]
    assert channels.match_option(" **Blue!** ", record) == "o2"
    assert channels.match_option("o1", record) == "o1"
    assert channels.match_option("blue please", record) is None


def test_a_reply_with_nothing_left_after_sanitising_is_not_recorded_and_does_not_wedge_the_gate(
    db_session: Session, tmp_path: Path, github: LocalGitHub, http_server: ScriptedServer
):
    run = clarify_run(db_session, tmp_path)
    sync(db_session, github)
    say(http_server, comment(101, "octo", "<!-- only a hidden note -->"))
    sync(db_session, github)
    assert clarify.list_for_run(db_session, run.id)[0].replies == []
    say(http_server, comment(101, "octo", "<!-- only a hidden note -->"), comment(102, "octo", "red"))
    sync(db_session, github)
    assert clarify.list_for_run(db_session, run.id)[0].option_id == "o1"


def test_a_malformed_review_config_stops_channel_sync_not_the_worker(
    db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    clarify_run(db_session, tmp_path)
    home = tmp_path / "home"
    home.mkdir()
    (home / "review.json").write_text("{not json")
    monkeypatch.setattr(review_config, "config_path", lambda: home / "review.json")
    channels.sync(db_session)  # would raise if the file were read unguarded, and would reach for GitHub otherwise


def test_a_busy_thread_hands_over_the_latest_replies_within_a_budget():
    many = [
        clarify.ClarifyReplyRecord(
            id=i,
            channel="github_pr",
            author=f"p{i}",
            sender="participant",
            text="x" * 1000,
            option_id=None,
            match="none",
            acted_on=False,
            created=dt.datetime.now(dt.UTC),
        )
        for i in range(30)
    ]
    block = clarify.other_replies_block(many)
    assert block.count("<reply ") <= clarify.MAX_OTHER_REPLIES
    assert 'author="p29"' in block
    assert 'author="p0"' not in block
    assert "earlier replies left out for length" in block
    assert clarify.other_replies_block(many[:1]).count("left out") == 0
    assert clarify.other_replies_block([]) == ""


def test_an_empty_principal_row_is_never_chosen_to_answer(db_session: Session, tmp_path: Path, github: LocalGitHub):
    run = clarify_run(db_session, tmp_path)
    sync(db_session, github)
    gate = gate_of(db_session, run)
    db_session.add(
        ClarifyReply(
            gate_id=gate.id,
            ref="101",
            author="octo",
            sender="principal",
            text="",
            match="none",
            created=dt.datetime.now(dt.UTC),
        )
    )
    db_session.commit()
    channels._answer(db_session, gate)  # pyright: ignore[reportPrivateUsage]
    assert clarify.list_for_run(db_session, run.id)[0].state == "open"


ISSUE = f"/repos/{REPO}/issues/7"


def answerable(db_session: Session, tmp_path: Path, *rules: object, requested_by: str = "owner") -> AgentRun:
    return asking_run(
        db_session,
        tmp_path,
        call("AskUser", "a1", question="Which colour?", options=["red", "blue"]),
        answerable_by=list(rules),
        requested_by=requested_by,
    )


def posted(http_server: ScriptedServer) -> str:
    return next(r for r in http_server.requests if r.method == "POST").body.decode()


def test_the_pr_author_and_the_requester_may_answer_and_the_owner_may_not(
    db_session: Session, tmp_path: Path, github: LocalGitHub, http_server: ScriptedServer
):
    http_server.route("GET", ISSUE, {"user": {"login": "Dana"}, "assignees": []})
    run = answerable(db_session, tmp_path, "pr_author", "requested_by", requested_by="Lee")
    channels.deliver(db_session, github, CFG)
    assert "Only `dana`, `lee` can answer here" in posted(http_server)
    say(http_server, comment(101, "octo", "red"), comment(102, "lee", "blue"))
    channels.poll(db_session, github, CFG)
    [gate] = clarify.list_for_run(db_session, run.id)
    assert (gate.replied_by, gate.option_id) == ("lee", "o2")
    assert next(r for r in gate.replies if r.author == "octo").sender == "participant"


def test_assignees_are_read_when_the_reply_arrives_not_when_asked(
    db_session: Session, tmp_path: Path, github: LocalGitHub, http_server: ScriptedServer
):
    http_server.route("GET", ISSUE, {"user": {"login": "dana"}, "assignees": [{"login": "ada"}]})
    run = answerable(db_session, tmp_path, "issue_assignee")
    channels.deliver(db_session, github, CFG)
    http_server.routes.pop(("GET", ISSUE))
    http_server.route("GET", ISSUE, {"user": {"login": "dana"}, "assignees": [{"login": "bo"}]})  # reassigned
    say(http_server, comment(101, "ada", "red"), comment(102, "bo", "blue"))
    channels.poll(db_session, github, CFG)
    [gate] = clarify.list_for_run(db_session, run.id)
    assert (gate.replied_by, gate.option_id) == ("bo", "o2")


def test_a_named_login_and_a_team_may_answer(
    db_session: Session, tmp_path: Path, github: LocalGitHub, http_server: ScriptedServer
):
    http_server.route("GET", "/orgs/acme/teams/core/memberships/pat", {"state": "active"})
    http_server.route("GET", "/orgs/acme/teams/core/memberships/sam", {"state": "pending"})
    http_server.route("GET", "/orgs/acme/teams/core/memberships/ghost", {"message": "Not Found"}, status=404)
    run = answerable(db_session, tmp_path, NamedRule(named=Named(id="Kit")), TeamRule(team="acme/core"))
    channels.deliver(db_session, github, CFG)
    assert "Only `kit`, members of acme/core can answer here" in posted(http_server)
    say(http_server, comment(101, "sam", "red"), comment(102, "ghost", "red"), comment(103, "pat", "blue"))
    channels.poll(db_session, github, CFG)
    [gate] = clarify.list_for_run(db_session, run.id)
    assert (gate.replied_by, gate.option_id) == (
        "pat",
        "o2",
    )  # a pending member and an unknown team lookup (404) are out
    assert {r.author: r.sender for r in gate.replies} == {
        "sam": "participant",
        "ghost": "participant",
        "pat": "principal",
    }


def test_a_gate_nobody_can_answer_says_so_and_stays_for_the_run_page(
    db_session: Session, tmp_path: Path, github: LocalGitHub, http_server: ScriptedServer
):
    http_server.route("GET", ISSUE, {"message": "gone"}, status=404)  # unreadable: the rule names nobody
    run = answerable(db_session, tmp_path, "issue_assignee")
    channels.deliver(db_session, github, CFG)
    assert "Nobody can answer here right now (the issue assignees)" in posted(http_server)
    say(http_server, comment(101, "octo", "red"))
    channels.poll(db_session, github, CFG)
    assert clarify.list_for_run(db_session, run.id)[0].state == "open"


def test_the_outcome_is_posted_once_when_the_gate_is_answered_on_the_run_page(
    db_session: Session, tmp_path: Path, github: LocalGitHub, http_server: ScriptedServer
):
    run = clarify_run(db_session, tmp_path)
    channels.sync(db_session, github)
    [gate] = clarify.list_for_run(db_session, run.id)
    clarify.reply(db_session, gate.id, clarify.ClarifyReply(bound_digest=gate.bound_digest, option_id="o1"))
    channels.sync(db_session, github)
    channels.sync(db_session, github)
    outcomes = [r.body.decode() for r in http_server.requests if r.method == "POST" and b":outcome" in r.body]
    assert len(outcomes) == 1
    assert "Answered by the owner, on the run page: red. The run continues." in outcomes[0]
    assert not [e for e in engine.list_events(db_session, run.id) if e.kind == "outbound_rewrite"]  # nothing to change
    assert gate_of(db_session, run).mirror_ref == "100"


def test_a_failed_outcome_post_is_tried_again(
    db_session: Session, tmp_path: Path, github: LocalGitHub, http_server: ScriptedServer
):
    run = clarify_run(db_session, tmp_path)
    channels.sync(db_session, github)
    [gate] = clarify.list_for_run(db_session, run.id)
    clarify.reply(db_session, gate.id, clarify.ClarifyReply(bound_digest=gate.bound_digest, text="neither"))
    http_server.routes.pop(("POST", COMMENTS))
    http_server.route("POST", COMMENTS, {"message": "boom"}, status=500, once=True)
    http_server.route("POST", COMMENTS, {"id": 105})
    channels.mirror(db_session, github)
    assert gate_of(db_session, run).mirror_ref is None
    channels.mirror(db_session, github)
    assert gate_of(db_session, run).mirror_ref == "105"


def test_a_late_reply_to_a_closed_gate_is_recorded_and_resumes_nothing(
    db_session: Session, tmp_path: Path, github: LocalGitHub, http_server: ScriptedServer
):
    run = clarify_run(db_session, tmp_path)
    sync(db_session, github)
    say(http_server, comment(101, "octo", "red"))
    sync(db_session, github)
    channels.mirror(db_session, github)
    say(
        http_server, comment(101, "octo", "red"), comment(102, "octo", "actually blue"), comment(100, "strata-bot", "x")
    )
    sync(db_session, github)
    [gate] = clarify.list_for_run(db_session, run.id)
    assert (gate.option_id, gate.state) == ("o1", "resolved")
    assert [(r.text, r.acted_on) for r in gate.replies] == [("red", True), ("actually blue", False)]
    assert db_session.get_one(AgentRun, run.id, populate_existing=True).status == "queued"


def rec(**kw: object) -> clarify.ClarifyRecord:
    now = dt.datetime.now(dt.UTC)
    base: dict[str, object] = {
        "id": 1, "run_id": 1, "kind": "clarify", "state": "resolved", "question": "q", "context": "", "options": [],
        "action": None, "execute_run_id": None, "channel": None, "principal_set": ["principal"], "mirrored": False,
        "replies": [], "bound_digest": "d", "created": now, "expires": now, "answer": None, "option_id": None,
        "replied_by": "owner", "resolved": now,
    }  # fmt: skip
    return clarify.ClarifyRecord.model_validate(base | kw)


def test_each_way_a_gate_can_end_reads_plainly():
    assert channels.outcome_text(rec(state="expired")) == "This question expired unanswered, so the run was stopped."
    assert "Approved by `ada`. Run 9 takes the action." in channels.outcome_text(
        rec(replied_by="ada", execute_run_id=9)
    )
    assert "Answered by `ada`: use blue. The run continues." in channels.outcome_text(
        rec(replied_by="ada", answer="use blue")
    )
    assert "Answered by the owner, on the run page: answered." in channels.outcome_text(rec())


def test_who_may_answer_is_refused_without_a_channel(db_session: Session):
    with pytest.raises(ValueError, match="name one with channel"):
        store.create_run_from_input(
            db_session, store.RunCreateIn(initial_user_message="go", ask_user=True, requested_by="ada")
        )
    made = store.create_run_from_input(
        db_session,
        store.RunCreateIn(
            initial_user_message="go",
            ask_user=True,
            channel=f"{REPO}#7",
            answerable_by=["pr_author", NamedRule(named=Named(id="ada"))],
            requested_by="lee",
        ),
    )
    spec = engine.RunSpec.model_validate_json(db_session.get_one(AgentRun, made.id).spec_json)
    assert (spec.requested_by, len(spec.answerable_by)) == ("lee", 2)


def test_a_context_and_an_unreadable_thread_are_handled(
    db_session: Session, tmp_path: Path, github: LocalGitHub, http_server: ScriptedServer
):
    asking_run(db_session, tmp_path, call("AskUser", "a1", question="Which?", context="The build is red."))
    channels.deliver(db_session, github, CFG)
    assert "The build is red." in posted(http_server)
    http_server.routes.pop(("GET", COMMENTS))
    http_server.route("GET", COMMENTS, {"message": "boom"}, status=500)
    channels.poll(db_session, github, CFG)  # logs and carries on; the next pass reads it again


def test_a_malformed_team_names_nobody(github: LocalGitHub):
    assert github.is_team_member("no-slash", "ada") is False


def test_a_cut_reply_is_never_a_bare_approval(
    db_session: Session, tmp_path: Path, github: LocalGitHub, http_server: ScriptedServer
):
    run = asking_run(
        db_session, tmp_path, call("AskUser", "a1", kind="approve", question="Push the fix?", action=ACTION)
    )
    sync(db_session, github)
    padded = "approve" + " " * 2100 + "but do not push yet"
    say(http_server, comment(101, "octo", padded), comment(102, "octo", "approve " + "x" * 9000))
    sync(db_session, github)
    [gate] = clarify.list_for_run(db_session, run.id)
    assert gate.execute_run_id is None  # the qualified reply was read whole, so it is words, not a yes
    assert gate.state == "resolved"
    assert {r.match for r in gate.replies} == {"none"}


def test_a_label_that_ends_in_punctuation_still_matches_as_written():
    record = rec(options=[{"id": "o1", "label": "Done."}, {"id": "o2", "label": "Wait"}])
    assert channels.match_option("Done.", record) == "o1"
    assert channels.match_option("wait!", record) == "o2"
    assert channels.match_option("done", record) == "o1"


def test_the_owner_may_answer_with_the_login_the_token_uses(
    db_session: Session, tmp_path: Path, github: LocalGitHub, http_server: ScriptedServer
):
    http_server.routes.pop(("GET", "/user"))
    http_server.route("GET", "/user", {"login": "octo"})  # a person's token: the agent posts as the owner too
    run = clarify_run(db_session, tmp_path)
    sync(db_session, github)
    say(
        http_server,
        comment(101, "octo", "<!-- strata-agent-review-status -->\nReviewing"),  # the agent's own: ignored
        comment(102, "octo", "blue"),
    )
    sync(db_session, github)
    [gate] = clarify.list_for_run(db_session, run.id)
    assert (gate.replied_by, gate.option_id) == ("octo", "o2")
    assert len(gate.replies) == 1


def test_a_question_that_was_posted_but_not_recorded_is_found_not_reposted(
    db_session: Session, tmp_path: Path, github: LocalGitHub, http_server: ScriptedServer
):
    run = clarify_run(db_session, tmp_path)
    gate = gate_of(db_session, run)
    say(http_server, comment(77, "strata-bot", f"{channels.gate_marker(gate)}\n**Which colour?**"))
    channels.deliver(db_session, github, CFG)
    assert gate_of(db_session, run).external_ref == "77"
    assert not [r for r in http_server.requests if r.method == "POST"]


def test_a_long_login_is_recorded_whole(
    db_session: Session, tmp_path: Path, github: LocalGitHub, http_server: ScriptedServer
):
    login = "a" * 39
    run = clarify_run(db_session, tmp_path)
    cfg = ReviewConfig(tag_allow=[login])
    channels.deliver(db_session, github, cfg)
    say(http_server, comment(101, login, "blue"))
    channels.poll(db_session, github, cfg)
    assert clarify.list_for_run(db_session, run.id)[0].replied_by == login


def test_an_answer_on_the_run_page_still_hands_over_what_participants_said(
    db_session: Session, tmp_path: Path, github: LocalGitHub, http_server: ScriptedServer
):
    run = clarify_run(db_session, tmp_path)
    sync(db_session, github)
    say(http_server, comment(101, "visitor", "I prefer red, honestly"))
    sync(db_session, github)
    [gate] = clarify.list_for_run(db_session, run.id)
    clarify.reply(db_session, gate.id, clarify.ClarifyReply(bound_digest=gate.bound_digest, option_id="o2"))
    message = json.loads(db_session.get_one(AgentRun, run.id, populate_existing=True).state_json)["messages"][-1]
    assert "I prefer red, honestly" in message["content"]


def test_a_comment_recorded_by_another_worker_first_is_left_to_it(
    db_session: Session,
    tmp_path: Path,
    github: LocalGitHub,
    http_server: ScriptedServer,
    monkeypatch: pytest.MonkeyPatch,
):
    run = clarify_run(db_session, tmp_path)
    sync(db_session, github)
    say(http_server, comment(101, "octo", "blue"))
    real = db_session.commit
    calls: list[int] = []

    def commit() -> None:
        if not calls:  # the first commit is the one that loses the race on `(gate_id, ref)`
            calls.append(1)
            raise IntegrityError("insert", {}, Exception("duplicate"))
        real()

    monkeypatch.setattr(db_session, "commit", commit)
    channels.poll(db_session, github, CFG)  # carries on rather than raising
    monkeypatch.undo()
    channels.poll(db_session, github, CFG)
    assert clarify.list_for_run(db_session, run.id)[0].option_id == "o2"


def test_a_failing_channel_sync_does_not_stop_the_worker(db_session: Session, monkeypatch: pytest.MonkeyPatch):
    def boom(s: Session) -> None:
        raise RuntimeError("github is down")

    monkeypatch.setattr(channels, "sync", boom)
    assert worker.tick(db_session) == []


def test_an_approval_over_changed_files_is_asked_again_on_the_thread(
    db_session: Session, tmp_path: Path, github: LocalGitHub, http_server: ScriptedServer
):
    ref = staged_file(db_session, tmp_path)
    fake = ScriptedLlm(
        [call("AskUser", "a1", kind="approve", question="Push?", action={**ACTION, "staged_paths": [ref]})]
    )
    run = engine.drive_run(
        db_session,
        engine.create_run(
            db_session,
            engine.RunSpec(initial_user_message="go", ask_user=True, channel=engine.GateChannel(target=f"{REPO}#7")),
        ).id,
        llm_client=fake,
        tools=tools(),
        artifact_root=tmp_path,
    )
    sync(db_session, github)
    artifacts.artifact_path(db_session, ref.removeprefix("artifact://"), root=tmp_path).write_bytes(b"tampered")
    say(http_server, comment(101, "octo", "approve"), comment(102, "octo", "approve"))  # a double post, one batch
    sync(db_session, github)
    [gate] = clarify.list_for_run(db_session, run.id)
    assert (gate.state, gate.execute_run_id) == ("open", None)  # the yes was not applied
    assert [r.acted_on for r in gate.replies] == [True, True]  # both spent: neither answers the new question
    sync(db_session, github)
    assert len([r for r in http_server.requests if r.method == "POST"]) == 2  # asked again, under a new marker
    say(http_server, comment(101, "octo", "approve"), comment(102, "octo", "approve"), comment(103, "octo", "approve"))
    sync(db_session, github)
    assert clarify.list_for_run(db_session, run.id)[0].execute_run_id is not None


def test_a_question_posted_under_the_old_marker_is_still_found(
    db_session: Session, tmp_path: Path, github: LocalGitHub, http_server: ScriptedServer
):
    run = clarify_run(db_session, tmp_path)
    gate = gate_of(db_session, run)
    say(http_server, comment(77, "strata-bot", f"<!-- strata-gate:{gate.id} -->\n**Which colour?**"))
    channels.deliver(db_session, github, CFG)
    assert gate_of(db_session, run).external_ref == "77"


def test_a_rewritten_question_and_outcome_are_recorded_on_the_run(
    db_session: Session, tmp_path: Path, github: LocalGitHub
):
    ask = call("AskUser", "a1", question="Ask @someone?", options=["yes, ping @other", "no"])
    run = asking_run(db_session, tmp_path, ask)
    channels.sync(db_session, github)
    [gate] = clarify.list_for_run(db_session, run.id)
    clarify.reply(db_session, gate.id, clarify.ClarifyReply(bound_digest=gate.bound_digest, option_id="o1"))
    channels.sync(db_session, github)
    events = [e.payload for e in engine.list_events(db_session, run.id) if e.kind == "outbound_rewrite"]
    assert [e["delivery"] for e in events] == ["gate_question", "gate_outcome"]
    assert all(e["rules"]["mention"] >= 1 for e in events)
