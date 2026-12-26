"""The level picker (`style_levels.py`): its cards, its save and the read back."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from fractal_wallpapers import style_levels, styles


def catalog() -> dict:
    return json.loads((styles.styles_dir() / styles.CATALOG_FILE).read_text(encoding="utf-8"))


def test_every_published_mode_has_a_card_of_only_its_showcase_picks() -> None:
    """One card per published mode; each picture a keep Matt picked in a showcase picker
    and one of the mode's Examples (`show`), never a keep from another round."""
    from fractal_wallpapers import style_keeps

    rows = catalog()["modes"]
    published = [row for row in rows if row.get("status") == "publish"]
    cards = style_levels.cards({"modes": rows})
    assert [card["id"] for card in cards] == [row["style"] for row in published]
    for card, row in zip(cards, published, strict=True):
        assert card["label"].startswith(card["id"])
        shown = {entry.get("keep") for entry in row.get("show", [])}
        kept = style_keeps.read_record(card["id"])["keeps"]
        accepted = [keep["id"] for keep in kept if "showcase" in keep["picker"]]
        assert [picture["keep"] for picture in card["pictures"]] == accepted
        assert set(accepted) <= shown, card["id"]
        assert accepted, f"{card['id']} has no accepted picture"


def document(ids: list[str]) -> dict:
    return {"schema": 1, "name": "levels_test", "title": "t", "cards": [{"id": i} for i in ids]}


def test_a_save_reads_back_as_a_level_and_a_rank_per_mode(tmp_path: Path) -> None:
    ids = ["a", "b", "c", "d"]
    body = {
        "rows": [
            {"id": "a", "level": "good", "rank": 1},
            {"id": "b", "level": "great", "rank": 2},
            {"id": "c", "level": "great", "rank": 1, "note": " fine "},
            {"id": "d", "level": None, "rank": None},
        ]
    }
    written = style_levels.choices(document(ids), body)
    assert [row["changed"] for row in written["rows"]] == [True, True, True, False]
    assert written["changed"] == 3  # differs from the default of nothing selected
    assert [row["id"] for row in written["rows"]] == ids
    assert written["rows"][2]["key"] == "great" and written["rows"][2]["note"] == "fine"
    (tmp_path / style_levels.CARDS_FILE).write_text(json.dumps(document(ids)), encoding="utf-8")
    path = tmp_path / "levels_test.choices.json"
    path.write_text(json.dumps(written), encoding="utf-8")
    levels = style_levels.read(path, tmp_path)
    assert levels == {"a": ("good", 1), "b": ("great", 2), "c": ("great", 1), "d": (None, None)}
    assert style_levels.ordered(levels) == [("great", 1, "c"), ("great", 2, "b"), ("good", 1, "a")]
    # A row without a level reads as unlabelled, never a KeyError; a broken file refuses.
    bare = {"name": "levels_test", "rows": [{"id": i} for i in ids]}
    path.write_text(json.dumps(bare), encoding="utf-8")
    assert style_levels.read(path, tmp_path) == dict.fromkeys(ids, (None, None))
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(style_levels.LevelsError, match="not JSON"):
        style_levels.read(path, tmp_path)


def test_landing_a_round_writes_level_and_rank_and_closes_up_a_merged_mode() -> None:
    """`style levels land`: each published row takes its level and rank; a placed mode
    merged away since closes up its level; an unplaced one refuses."""
    rows = [
        {"style": "a", "status": "publish", "item": "1"},
        {"style": "b", "status": "publish", "item": "2"},
        {"style": "c", "status": "publish", "item": "3"},
        {"style": "x", "status": "drop"},
    ]
    levels = {"a": ("good", 1), "gone": ("good", 2), "b": ("good", 3), "c": ("okay", 1)}
    catalog = {"modes": rows}
    landed = style_levels.land(catalog, levels)
    assert landed == {"landed": 3, "gone": ["gone"]}
    assert list(rows[0]) == ["style", "status", "item", "level", "rank"]
    assert [(row.get("level"), row.get("rank")) for row in rows] == [
        ("good", 1),
        ("good", 2),
        ("okay", 1),
        (None, None),
    ]
    # Landed again, a row keeps its key order: a re-land rewrites nothing that held.
    before = [list(row) for row in rows]
    style_levels.land(catalog, levels)
    assert [list(row) for row in rows] == before
    with pytest.raises(style_levels.LevelsError, match="places no level for c"):
        style_levels.land({"modes": rows}, {"a": ("good", 1), "b": ("good", 2)})


@pytest.mark.parametrize(
    "rows, problem",
    [
        ([{"id": "a", "level": "great", "rank": 2}, {"id": "b"}], "do not run"),
        ([{"id": "a", "level": "best", "rank": 1}, {"id": "b"}], "is not one of"),
        ([{"id": "a", "level": "great", "rank": "1"}, {"id": "b"}], "not an integer"),
        ([{"id": "a", "rank": 1}, {"id": "b"}], "a rank with no level"),
        ([{"id": "b"}, {"id": "a"}], "in card order"),
    ],
)
def test_a_choices_file_that_does_not_read_back_is_refused(rows, problem) -> None:
    problems = style_levels.check_rows(rows, ["a", "b"])
    assert any(problem in line for line in problems), problems


def test_the_server_serves_by_index_and_saves_to_its_picks_folder(tmp_path: Path) -> None:
    folder = tmp_path / "levels_test"
    (folder / "thumbs").mkdir(parents=True)
    (folder / "thumbs" / "a.jpg").write_bytes(b"thumb")
    full = tmp_path / "full.jpg"
    full.write_bytes(b"full")
    cards = document(["a", "b"])
    cards["cards"][0]["pictures"] = [{"key": "k", "full": full.as_posix(), "thumb": "thumbs/a.jpg"}]
    cards["cards"][1]["pictures"] = []
    (folder / style_levels.CARDS_FILE).write_text(json.dumps(cards), encoding="utf-8")
    picks = tmp_path / "picks"
    picks.mkdir()
    server = style_levels.Server(folder, 0, picks)
    # `shutdown` waits for the loop to look; the default is half a second.
    threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
    ).start()
    try:

        def get(path: str) -> bytes:
            with urllib.request.urlopen(server.url + path, timeout=10) as response:
                return response.read()

        assert b"<html" in get("")
        assert get("thumb/0/0") == b"thumb" and get("full/0/0") == b"full"
        for bad in ("thumb/0/1", "full/1/0", "thumb/../a", "cards.json/x"):
            with pytest.raises(urllib.error.HTTPError):
                get(bad)
        assert json.loads(get("cards.json"))["saved"] is None
        body = {"rows": [{"id": "a", "level": "okay", "rank": 1}, {"id": "b", "level": None}]}
        request = urllib.request.Request(
            server.url + "save",
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
        )
        urllib.request.urlopen(request, timeout=10).close()
        saved = picks / "levels_test.choices.json"
        assert style_levels.read(saved, folder) == {"a": ("okay", 1), "b": (None, None)}
        assert json.loads(get("cards.json"))["saved"]["rows"][0]["level"] == "okay"
        # A saved file of another shape is ignored, so the page still opens and Save still works.
        saved.write_text('{"rows": 3}', encoding="utf-8")
        assert json.loads(get("cards.json"))["saved"] is None
        urllib.request.urlopen(request, timeout=10).close()
        assert style_levels.read(saved, folder)["a"] == ("okay", 1)
    finally:
        server.shutdown()
        server.server_close()
