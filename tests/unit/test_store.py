import pytest
from sqlalchemy.orm import Session

from strataagent import artifacts, engine, store
from strataagent.models import AgentRun


def test_template_versioning_validation_and_delete(db_session: Session):
    t1 = store.create_template(
        db_session,
        store.TemplateIn(
            name="vectorise",
            description="Plate vectoriser",
            system_prompt="Pick clean curves.",
            criteria=["SVG renders cleanly", "   "],
        ),
    )
    assert (t1.name, t1.version) == ("vectorise", 1)
    assert t1.spec.criteria == ["SVG renders cleanly"]

    t2 = store.create_template(db_session, store.TemplateIn(name="vectorise", model="claude-opus", priority="low"))
    assert t2.version == 2
    assert [t.id for t in store.list_templates(db_session)] == [t2.id, t1.id]

    deleted = store.delete_template(db_session, t1.id)
    assert deleted.id == t1.id
    with pytest.raises(KeyError, match="no template"):
        store.delete_template(db_session, t1.id)

    with pytest.raises(ValueError, match="Enter a template name"):
        store.create_template(db_session, store.TemplateIn(name="   "))
    with pytest.raises(ValueError, match="at most 120"):
        store.create_template(db_session, store.TemplateIn(name="x" * 121))
    with pytest.raises(ValueError, match="at most 500"):
        store.create_template(db_session, store.TemplateIn(name="ok", description="d" * 501))
    with pytest.raises(ValueError, match="max_turns"):
        store.create_template(db_session, store.TemplateIn(name="ok", max_turns=0))
    with pytest.raises(ValueError, match="max_cost_usd"):
        store.create_template(db_session, store.TemplateIn(name="ok", max_cost_usd=-1.0))


def test_run_crud_paging_and_counts(db_session: Session):
    tpl = store.create_template(db_session, store.TemplateIn(name="vectorise", model="claude-haiku", priority="low"))
    r1 = store.create_run_from_input(
        db_session, store.RunCreateIn(initial_user_message="plate 1", template_name="vectorise")
    )
    r2 = store.create_run_from_input(
        db_session,
        store.RunCreateIn(initial_user_message="plate 2", template_name="vectorise", template_version=tpl.version),
    )
    r3 = store.create_run_from_input(db_session, store.RunCreateIn(initial_user_message="adhoc task", priority="high"))
    assert (r1.template_name, r1.priority) == ("vectorise", "low")
    assert r2.template_version == 1
    assert r3.template_name == "adhoc"

    p1 = store.page_runs(db_session, limit=2)
    assert [r.id for r in p1.items] == [r3.id, r2.id]
    assert p1.next == str(r2.id)
    p2 = store.page_runs(db_session, after=int(p1.next), limit=2)
    assert [r.id for r in p2.items] == [r1.id]
    assert p2.next is None

    assert store.get_run(db_session, r1.id).id == r1.id
    art = artifacts.store_text(db_session, "hello", produced_by_run_id=r2.id)
    child = store.engine.spawn_subagent(db_session, r2.id, "subtask")
    assert store.counts(db_session) == (4, 1, 1)

    removed = store.delete_run(db_session, r2.id)
    assert removed.id == r2.id
    # Artifact and child run survive with their FKs detached.
    assert artifacts.get_meta(db_session, art.sha256).produced_by_run_id is None
    assert store.get_run(db_session, child.id).parent_run_id is None
    with pytest.raises(KeyError, match="no run"):
        store.get_run(db_session, r2.id)
    with pytest.raises(KeyError, match="no run"):
        store.delete_run(db_session, r2.id)

    with pytest.raises(ValueError, match="Enter a task prompt"):
        store.create_run_from_input(db_session, store.RunCreateIn(initial_user_message="  "))
    with pytest.raises(KeyError, match="no template"):
        store.create_run_from_input(db_session, store.RunCreateIn(initial_user_message="go", template_name="missing"))
    with pytest.raises(ValueError, match="max_turns"):
        store.create_run_from_input(db_session, store.RunCreateIn(initial_user_message="go", max_turns=0))
    with pytest.raises(ValueError, match="max_cost_usd"):
        store.create_run_from_input(db_session, store.RunCreateIn(initial_user_message="go", max_cost_usd=-0.5))


def test_a_run_can_be_asked_for_with_another_apps_mcp_servers(db_session: Session):
    run = store.create_run_from_input(
        db_session, store.RunCreateIn(initial_user_message="read", mcp_servers=["http://127.0.0.1:9/mcp"])
    )
    spec = engine.RunSpec.model_validate_json(db_session.get_one(AgentRun, run.id).spec_json)
    assert spec.mcp_servers == ["http://127.0.0.1:9/mcp"]


@pytest.mark.parametrize("url", ["file:///etc/hosts", "models", "http://", "http://ada:pw@127.0.0.1/mcp"])
def test_a_bad_mcp_server_url_is_refused_when_the_run_is_asked_for(db_session: Session, url: str):
    with pytest.raises(ValueError, match="MCP server"):
        store.create_run_from_input(db_session, store.RunCreateIn(initial_user_message="read", mcp_servers=[url]))
    assert store.list_runs(db_session) == []
