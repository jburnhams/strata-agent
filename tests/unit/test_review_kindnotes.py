from strataagent.review import kindnotes, shares

MESSAGE = """<changed_files>
M src/app.py (+1 -0)
A tests/test_app.py (+9 -0)
R old.yml -> .github/workflows/ci.yml (+2 -1)
</changed_files>
<diff>
<changed_files>
M deploy/x.service (+1 -0)
</changed_files>
</diff>"""


def test_only_the_file_list_is_read() -> None:
    assert kindnotes.changed_paths(MESSAGE) == ["src/app.py", "tests/test_app.py", ".github/workflows/ci.yml"]


def test_a_note_needs_its_share_and_a_file_of_its_kind() -> None:
    data = {"repo": "octo/app", "number": 7}
    off = shares.effective({})  # no share: no note
    on = shares.effective({"TestsNote": 100, "CiNote": 100})
    assert kindnotes.text(off, data, MESSAGE) == ""
    assert "would it fail" in kindnotes.text(on, data, MESSAGE)
    assert "rollback" in kindnotes.text(on, data, MESSAGE)
    assert "would it fail" in kindnotes.text(shares.effective({"tests_note": 100}), data, MESSAGE)
    assert kindnotes.text(on, data, "<changed_files>\nM src/app.py (+1 -0)\n</changed_files>") == ""
