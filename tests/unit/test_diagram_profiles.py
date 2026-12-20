"""Unit tests for the ladder of what the svg-arm author is given (`profiles.py`)."""

import json
from pathlib import Path

import pytest
from diagram_support import FONT, AuthorAndJudge, call, make_brief, results, run
from sqlalchemy.orm import Session

from strataagent import sandbox
from strataagent.diagrams import arms, profiles, svg_harness
from strataagent.models import AgentRun


def _tools(name: str) -> set[str]:
    vs = svg_harness.new_session(make_brief(), font_files=[FONT], judge_model="j", client=None, profile=name)
    return {t["function"]["name"] for t in svg_harness.build_tool_group(vs).advertised_schemas()}


def test_each_step_adds_to_the_one_before_and_the_baseline_has_no_code_or_inspection():
    sets = {n: _tools(n) for n in profiles.LADDER}
    base = sets["direct_xml"]
    assert {"write_svg", "set_part", "patch_svg", "check", "judge", "render", "Complete"} <= base
    assert not base & {
        "run_python",
        "get_python_docs",
        "lint",
        "measure",
        "compare",
        "InspectImage",
        "InspectXml",
        "draw_section",
    }
    assert sets["monty_strings"] - base == {"run_python", "get_python_docs"}
    assert sets["monty_xml"] == sets["monty_strings"]
    assert sets["monty_domain"] == sets["monty_xml"]
    assert sets["monty_inspect"] - sets["monty_domain"] == {"lint", "measure", "compare", "InspectImage", "InspectXml"}
    assert _tools("full") == sets["monty_inspect"] | {"draw_section"}


def test_the_prompt_names_only_what_the_profile_offers():
    base = svg_harness.system_prompt(profiles.get("direct_xml"))
    assert "run_python" not in base
    assert "compare" not in base
    assert "draw_section" not in base
    assert "lint" not in base
    assert "run_python" in svg_harness.system_prompt(profiles.get("monty_strings"))
    assert "compare" not in svg_harness.system_prompt(profiles.get("monty_domain"))
    assert "compare" in svg_harness.system_prompt(profiles.get("monty_inspect"))
    assert "draw_section" in svg_harness.system_prompt(profiles.get("full"))
    assert svg_harness.system_prompt() == svg_harness.SYSTEM_PROMPT
    with pytest.raises(ValueError, match="no profile 'nope'"):
        profiles.get("nope")


def test_the_python_session_has_only_the_library_and_host_calls_of_its_profile(db_session: Session, tmp_path: Path):
    if not sandbox.RUNNERS["monty"].available():
        pytest.skip("host functions need the Monty sandbox")

    def probe(profile: str) -> dict[str, bool]:
        names = ["rect", "esc", "find", "get_svg", "check", "lint"]
        code = (
            "out = {}\n"
            + "".join(
                f"try:\n    {n}\n    out['{n}'] = True\nexcept NameError:\n    out['{n}'] = False\n" for n in names
            )
            + "out"
        )
        vs = svg_harness.new_session(make_brief(), font_files=[FONT], judge_model="j", client=None, profile=profile)
        group = svg_harness.build_tool_group(vs)
        from strataagent import engine
        from strataagent.tools import ToolContext

        spec = engine.RunSpec(
            template_name="t",
            system_prompt="s",
            model="m",
            initial_user_message="u",
            budgets=engine.RunBudgets(max_turns=2),
        )
        ctx = ToolContext(session=db_session, run_id=engine.create_run(db_session, spec).id, artifact_root=tmp_path)
        got = group.execute(ctx, "run_python", {"code": code}, endings_only=False)
        assert not got.is_error, got.text
        value = json.loads(got.text)["value"]
        return {n: f"'{n}': True" in value for n in names}

    # Host functions are names the code can call only when the profile gives them; here a name that is present is defined.
    strings = probe("monty_strings")
    assert strings == {"rect": False, "esc": True, "find": False, "get_svg": False, "check": False, "lint": False}
    xml = probe("monty_xml")
    assert xml["find"] is True
    assert xml["get_svg"] is True
    assert xml["rect"] is False
    assert xml["check"] is False
    domain = probe("monty_domain")
    assert domain["rect"] is True
    assert domain["check"] is False
    inspect = probe("monty_inspect")
    assert inspect["check"] is True
    assert inspect["lint"] is True


def test_arm_labels_and_the_ladder():
    assert arms.parse_arm("shapes") == ("shapes", None)
    assert arms.parse_arm("svg") == ("svg", None)
    assert arms.parse_arm("svg:monty_xml") == ("svg", "monty_xml")
    assert tuple(f"svg:{n}" for n in profiles.LADDER) == arms.LADDER
    with pytest.raises(ValueError, match="no profile"):
        arms.parse_arm("svg:nope")
    with pytest.raises(ValueError, match="no arm"):
        arms.parse_arm("tools")


def test_a_run_under_a_profile_records_it_and_is_rebuilt_with_it(db_session: Session, tmp_path: Path):
    from strataagent import engine
    from strataagent.diagrams import harness

    client = AuthorAndJudge([], [[call(1, "run_python", code="1")], [call(2, "lint")]])
    res = run(db_session, tmp_path, client, arm="svg", profile="direct_xml", max_turns=3)
    texts = [str(r.get("text")) for r in results(db_session, res.run.id)]
    assert all("is not granted" in t for t in texts[:2])  # the baseline was never given those tools
    row = db_session.get_one(AgentRun, res.run.id)
    spec = engine.RunSpec.model_validate_json(row.spec_json)
    assert spec.context["profile"] == "direct_xml"
    assert "run_python" not in spec.system_prompt
    rebuilt = harness.rebuild_session(db_session, row, spec, root=tmp_path, client=None)
    assert isinstance(rebuilt, svg_harness.SvgSession)
    assert rebuilt.profile.name == "direct_xml"


def test_the_corpus_is_valid_and_has_six_briefs_in_each_of_five_tiers():
    from collections import Counter

    from strataagent.diagrams.brief import DiagramBrief

    root = Path(__file__).resolve().parents[2] / "docs" / "diagram-briefs" / "corpus"
    index = json.loads((root / "index.json").read_text())
    assert Counter(e["tier"] for e in index) == {1: 6, 2: 6, 3: 6, 4: 6, 5: 6}
    for entry in index:
        brief = DiagramBrief.model_validate_json((root / entry["file"]).read_text())
        ids = {e.id for e in brief.elements}
        assert all(r.a in ids and r.b in ids for r in brief.relations), entry["file"]
        assert brief.requirements, entry["file"]


def test_every_corpus_brief_has_a_judge_spec_the_author_never_sees():
    from strataagent.diagrams.brief import DiagramBrief

    root = Path(__file__).resolve().parents[2] / "docs" / "diagram-briefs" / "corpus"
    for f in sorted(root.glob("t*.json")):
        brief = DiagramBrief.model_validate_json(f.read_text())
        assert brief.spec is not None, f.name
        assert len(brief.spec.checks) >= 3, f.name
        assert brief.spec.facts, f.name
        assert brief.spec.intent, f.name
        assert any(c.weight == 3 for c in brief.spec.checks), f.name
        rubric = "\n".join(brief.rubric())
        assert "Purpose:" in rubric, f.name
        assert "Check " in rubric, f.name
        assert "Purpose:" not in brief.to_text(), f.name
        assert brief.section([brief.elements[0].id]).spec is None


def test_a_section_may_print_the_labels_its_own_elements_name():
    from strataagent.diagrams.brief import DiagramBrief

    brief = DiagramBrief.model_validate(
        {
            "title": "t",
            "width": 100,
            "height": 100,
            "elements": [
                {"id": "h", "what": "box 1 H in the top left"},
                {"id": "ne", "what": "box 10 Ne"},
                {"id": "key", "what": "a key with Alkali metal and Noble gas"},
            ],
            "labels": ["1", "10", "H", "Ne", "Alkali metal", "Noble gas", "Title"],
            "requirements": ["r"],
        }
    )
    assert brief.section(["h"]).labels == ["1", "H"]  # `1` is not found inside `10`
    assert brief.section(["ne"]).labels == ["10", "Ne"]
    assert brief.section(["key"]).labels == ["Alkali metal", "Noble gas"]
    assert brief.section(["h"], labels=["Title"]).labels == ["1", "H", "Title"]  # given labels are added to them
    assert brief.section(["key"], labels=["Noble gas"]).labels == ["Alkali metal", "Noble gas"]
    plain = DiagramBrief.model_validate(
        {
            "title": "t",
            "width": 100,
            "height": 100,
            "elements": [{"id": "a", "what": "a box"}],
            "labels": ["A", "box"],
            "requirements": ["r"],
        }
    )
    assert plain.section(["a"]).labels == ["box"]  # a short label matches in case: `A` is not the article `a`
