import json

import pytest

from strataagent.authoring import library

PICTURE = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10" fill="none"><linearGradient id="a"><stop offset="0" '
    'stop-color="#123456"/></linearGradient><rect width="10" height="10" fill="url(#a)"/></svg>'
)
CANVAS = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><g id="hen"/><rect width="1" height="1"/></svg>'
BOX = {"x": 1, "y": 2, "width": 30, "height": 40}


@pytest.fixture(autouse=True)
def etch(monkeypatch: pytest.MonkeyPatch) -> None:
    def get(path: str) -> bytes:
        if path.endswith("/svg"):
            return PICTURE.encode()
        if path.startswith("/api/pictures?"):
            found = [
                {"id": 1, "name": "hen house", "look": "noto", "picture_tags": ""},
                {"id": 2, "name": "hen", "look": "lucide", "picture_tags": ""},
                {"id": 3, "name": "hen", "look": "noto", "picture_tags": ""},
            ]
            return json.dumps({"items": found}).encode()
        return json.dumps({"status": "candidate" if path.endswith("/9") else "approved", "name": "hen"}).encode()

    monkeypatch.setattr(library, "_get", get)


def test_insert_fills_the_group_and_keeps_ids_apart() -> None:
    once = library.insert(CANVAS, "#3", "hen", BOX)
    assert 'data-picture="#3"' in once
    assert 'width="30"' in once
    assert 'viewBox="0 0 10 10"' in once
    assert 'id="pic3_1_0"' in once
    assert "url(#pic3_1_0)" in once
    twice = library.insert(once, "3", "chick", BOX)
    assert 'id="pic3_2_0"' in twice
    moved = library.insert(twice, "3", "hen", {**BOX, "x": 50})
    assert moved.count("data-picture") == 2
    assert 'x="50"' in moved


def test_insert_refuses_what_it_cannot_place() -> None:
    for picture, into, box, why in [
        ("hen", "hen", BOX, "handle"),
        ("3", "1 x", BOX, "into"),
        ("3", "hen", {**BOX, "x": "1"}, "`x`"),
        ("9", "hen", BOX, "not approved"),
    ]:
        with pytest.raises(ValueError, match=why):
            library.insert(CANVAS, picture, into, box)
    drawn = CANVAS.replace('<g id="hen"/>', '<g id="hen"><rect/></g>')
    with pytest.raises(ValueError, match="already holds"):
        library.insert(drawn, "3", "hen", BOX)


def test_search_offers_the_thing_itself_first_and_no_outline_icons() -> None:
    assert [p["picture"] for p in library._search("hen")] == ["#3", "#1"]  # pyright: ignore[reportPrivateUsage]


def test_a_rewrite_keeps_the_pictures_whose_element_it_leaves_empty() -> None:
    old = {"svg": library.insert(CANVAS, "3", "hen", BOX)}
    assert "data-picture" in library.carry(old, {"svg": CANVAS})["svg"]
    drawn = {"svg": CANVAS.replace('<g id="hen"/>', '<g id="hen"><rect/></g>')}
    assert library.carry(old, drawn) == drawn
    assert library.carry(old, {"svg": "not svg"}) == {"svg": "not svg"}
