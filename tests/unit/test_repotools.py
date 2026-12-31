from pathlib import Path

import pytest
from sqlalchemy.orm import Session
from strata_python.gitrepo import checkout

from strataagent import repotools
from strataagent.tools import ToolContext, ToolResult, ToolSpec
from tests.utils.gitfixtures import make_remote


@pytest.fixture
def view(tmp_path: Path) -> repotools.RepoView:
    r = make_remote(tmp_path)
    return repotools.RepoView(co=checkout(r.url, r.head, r.main_tip, tmp_path / "work"))


def call(spec: ToolSpec, db_session: Session, **args: object) -> ToolResult:
    return spec.handler(ToolContext(session=db_session, run_id=1), dict(args))


def test_the_tool_set_is_not_tied_to_reviews(view: repotools.RepoView) -> None:
    assert [t.name for t in repotools.repo_tools(view)] == [
        "ReadFile",
        "Grep",
        "Definition",
        "Outline",
        "ListFiles",
        "History",
    ]


def test_read_file_takes_several_paths_in_one_call(view: repotools.RepoView, db_session: Session) -> None:
    out = call(repotools.make_read_file(view), db_session, paths=["README.md", "docs/new.md", "nope.py"])
    assert "=== README.md" in out.text
    assert "=== docs/new.md" in out.text
    assert "And one more sentence" in out.text
    assert "=== nope.py" in out.text
    assert "is not a file" in out.text  # a bad item is reported in place, the others are still read


def test_a_missing_file_names_the_closest_paths(view: repotools.RepoView, db_session: Session) -> None:
    out = call(repotools.make_read_file(view), db_session, path="app.py")
    assert not out.is_error  # one file has that name, so it is read
    assert "this is src/app.py" in out.text
    out = call(repotools.make_read_file(view), db_session, path="lib/app.py")
    assert out.is_error
    assert "Did you mean: src/app.py" in out.text


def test_read_file_on_a_folder_lists_it(view: repotools.RepoView, db_session: Session) -> None:
    out = call(repotools.make_read_file(view), db_session, path="src")
    assert not out.is_error
    assert "is a folder, not a file" in out.text
    assert "app.py" in out.text


def test_outline_gives_signatures_and_ranges_for_python_and_other_languages(
    view: repotools.RepoView, db_session: Session
) -> None:
    py = call(repotools.make_outline(view), db_session, path="src/app.py").text
    assert "def " in py
    assert "@" in py.splitlines()[0]
    assert "no definitions" in call(repotools.make_outline(view), db_session, path="README.md").text

    outline = repotools._generic_outline(  # pyright: ignore[reportPrivateUsage]
        "export class A {\n  async load(id: string): Promise<void> {\n    if (id) { return }\n  }\n}\nfunc (s *S) Do(a int) error {\n\treturn nil\n}\n"
    )
    assert [sig for _a, _b, _d, sig in outline] == [
        "export class A {",
        "async load(id: string): Promise<void> {",
        "func (s *S) Do(a int) error {",
    ]
    assert outline[0][:2] == (1, 5)


def test_definition_finds_where_a_name_is_defined_and_accepts_a_list(
    view: repotools.RepoView, db_session: Session
) -> None:
    names = [
        line.split("def ")[1].split("(")[0]
        for line in view.co.git("show", "HEAD:src/app.py").splitlines()
        if "def " in line
    ]
    assert names
    one = call(repotools.make_definition(view), db_session, name=names[0])
    assert f"def {names[0]}" in one.text
    assert "src/app.py:" in one.text
    both = call(repotools.make_definition(view), db_session, names=[names[0], "NoSuchThing"])
    assert "=== NoSuchThing" in both.text
    assert "No definition" in both.text
    assert call(repotools.make_definition(view), db_session, name="a b;").is_error


def test_grep_can_show_context_or_the_whole_function(view: repotools.RepoView, db_session: Session) -> None:
    plain = call(repotools.make_grep(view), db_session, pattern="item.price").text
    around = call(repotools.make_grep(view), db_session, pattern="item.price", context=2).text
    whole = call(repotools.make_grep(view), db_session, pattern="item.price", function=True).text
    assert len(around.splitlines()) > len(plain.splitlines())
    assert "def total(items):" in whole
    assert "return out" in whole  # the whole enclosing function, first to last line
    assert "--" not in whole.splitlines()[:5]
    # The limit counts matches, never rows: one match with its function is whole, and the footer counts what is left.
    two = call(repotools.make_grep(view), db_session, pattern="items", function=True, max_matches=1)
    assert "more matches" in two.text
    assert "def total(items):" in two.text


def test_list_files_answers_a_missing_folder_with_the_nearest_one(
    view: repotools.RepoView, db_session: Session
) -> None:
    out = call(repotools.make_list_files(view), db_session, path="src/nope/deeper")
    assert not out.is_error
    assert "nearest folder that exists is src" in out.text
    assert "app.py" in out.text


def test_several_items_report_what_they_skipped_and_fail_only_when_all_fail(
    view: repotools.RepoView, db_session: Session
) -> None:
    read = repotools.make_read_file(view)
    many = [f"missing{i}.py" for i in range(15)]
    out = call(read, db_session, paths=many)
    assert out.is_error  # every item failed: the engine must see a failed call
    assert "not read in this call (3)" in out.text
    mixed = call(read, db_session, paths=["README.md", "missing.py"])
    assert not mixed.is_error
    windowed = call(read, db_session, paths=["src/app.py", "docs/new.md"], start_line=3, end_line=3)
    assert "def total" in windowed.text  # a window beside a list is not applied to every file


def test_the_python_outline_reaches_definitions_under_a_condition_and_deeper_nesting() -> None:
    src = "if True:\n    def a():\n        pass\nclass C:\n    class D:\n        def m(self):\n            def inner():\n                pass\n"
    sigs = [sig for _a, _b, _d, sig in repotools._py_outline(src) or []]  # pyright: ignore[reportPrivateUsage]
    assert sigs == ["def a():", "class C:", "class D:", "def m(self):", "def inner():"]


def test_list_files_with_a_pattern_finds_files_in_every_folder(view: repotools.RepoView, db_session: Session) -> None:
    spec = repotools.make_list_files(view)
    everywhere = call(spec, db_session, pattern="**/*.py").text
    assert "src/app.py  (" in everywhere
    assert "README.md" not in everywhere
    assert "README.md" in call(spec, db_session, pattern="**/*.md").text  # `**/` also matches no folder at all
    assert "src/app.py" in call(spec, db_session, pattern="src/*.py").text
    assert "app.py" in call(spec, db_session, pattern="*.py", path="src").text  # relative to path
    assert "app.py" in call(spec, db_session, pattern="*.py", path="./src/").text  # any spelling of the folder
    assert "src/app.py" not in call(spec, db_session, pattern="*.py").text  # `*` stays in one folder
    assert "src/app.py" in call(spec, db_session, pattern="  **/*.py  ").text  # padding is ignored
    folder = call(spec, db_session, pattern="**/*sr*").text  # no file is named so: the folder's files
    assert "src/app.py" in folder
    assert "in folders that match" in folder
    none = call(spec, db_session, pattern="**/*.nope")
    assert not none.is_error
    assert "No file matches" in none.text
    assert call(spec, db_session, pattern="*", path="../x").is_error  # still confined


def test_a_pattern_that_matches_too_many_files_says_so(
    view: repotools.RepoView, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(repotools, "MAX_FOUND", 1)
    out = call(repotools.make_list_files(view), db_session, pattern="**/*")
    assert out.truncated
    assert "more files match" in out.text
    assert len(out.text.splitlines()) == 2
