"""The wallpaper picker (`style_wallpapers.py`): its cards, its save and the read back."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from fractal_wallpapers import style_wallpapers


def logged(folder: Path, style: str, pictures: list[str]) -> None:
    (folder / style).mkdir(parents=True)
    with (folder / style / style_wallpapers.LOG_NAME).open("w", encoding="utf-8") as handle:
        for name in pictures:
            (folder / style / name).write_bytes(b"png")
            row = {
                "picture": name,
                "colormap": "magma",
                "location": {"family": {"kind": "julia", "degree": 3}},
                "knobs": {"glow": 0.5},
            }
            handle.write(json.dumps(row) + "\n")


def test_cards_follow_level_then_rank_and_skip_modes_with_no_finals(tmp_path: Path) -> None:
    catalog = {
        "modes": [
            {"style": "b", "status": "publish", "level": "good", "rank": 1},
            {"style": "a", "status": "publish", "level": "great", "rank": 2},
            {"style": "c", "status": "publish", "level": "great", "rank": 1},
            {"style": "d", "status": "drop"},
        ]
    }
    logged(tmp_path, "a", ["a_1.png", "a_2.png"])
    logged(tmp_path, "b", ["b_1.png"])
    logged(tmp_path, "d", ["d_1.png"])
    cards = style_wallpapers.cards(catalog, tmp_path)
    assert [card["id"] for card in cards] == ["a", "b"]
    assert [picture["key"] for picture in cards[0]["pictures"]] == ["a_1", "a_2"]
    assert cards[0]["pictures"][0]["caption"] == "magma · julia3 · glow 0.5"


def test_build_draws_a_thumbnail_per_final_and_refuses_a_missing_one(tmp_path: Path) -> None:
    from PIL import Image

    catalog = {"modes": [{"style": "a", "status": "publish", "level": "great", "rank": 1}]}
    root, folder = tmp_path / "finals", tmp_path / "picker"
    logged(root, "a", ["a_1.png", "a_2.png"])
    for name in ("a_1.png", "a_2.png"):
        Image.new("RGB", (64, 36), (200, 100, 50)).save(root / "a" / name)
    built = style_wallpapers.build(folder, root, catalog)
    assert (built["cards"], built["pictures"]) == (1, 2)
    written = json.loads((folder / style_wallpapers.CARDS_FILE).read_text(encoding="utf-8"))
    assert all((folder / p["thumb"]).is_file() for p in written["cards"][0]["pictures"])
    (root / "a" / "a_2.png").unlink()
    with pytest.raises(style_wallpapers.WallpapersError, match="missing"):
        style_wallpapers.build(folder, root, catalog)


def test_a_log_with_a_blank_line_reads_and_a_broken_one_is_named(tmp_path: Path) -> None:
    catalog = {"modes": [{"style": "a", "status": "publish", "level": "great", "rank": 1}]}
    logged(tmp_path, "a", ["a_1.png"])
    log = tmp_path / "a" / style_wallpapers.LOG_NAME
    log.write_text(log.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    assert len(style_wallpapers.cards(catalog, tmp_path)[0]["pictures"]) == 1
    log.write_text("{not json\n", encoding="utf-8")
    with pytest.raises(style_wallpapers.WallpapersError, match="does not read"):
        style_wallpapers.cards(catalog, tmp_path)


def document(pictures: dict[str, list[str]]) -> dict:
    cards = [
        {"id": card, "pictures": [{"key": key} for key in keys]} for card, keys in pictures.items()
    ]
    return {"schema": 1, "name": "wallpapers_test", "title": "t", "cards": cards}


def test_a_save_reads_back_as_the_kept_keys_in_card_order(tmp_path: Path) -> None:
    cards = document({"a": ["a1", "a2", "a3"], "b": ["b1"]})
    body = {"rows": [{"id": "a", "keys": ["a3", "a1"], "note": " warm "}, {"id": "b"}]}
    written = style_wallpapers.choices(cards, body)
    assert written["rows"][0] == {"id": "a", "keys": ["a1", "a3"], "changed": True, "note": "warm"}
    assert written["rows"][1]["keys"] == [] and written["changed"] == 1
    (tmp_path / style_wallpapers.CARDS_FILE).write_text(json.dumps(cards), encoding="utf-8")
    path = tmp_path / "wallpapers_test.choices.json"
    path.write_text(json.dumps(written), encoding="utf-8")
    assert style_wallpapers.read(path, tmp_path) == {"a": ["a1", "a3"], "b": []}
    with pytest.raises(style_wallpapers.WallpapersError, match="not its pictures"):
        style_wallpapers.choices(cards, {"rows": [{"id": "a", "keys": ["b1"]}]})


@pytest.mark.parametrize(
    "rows, problem",
    [
        ([{"id": "b", "keys": []}, {"id": "a", "keys": []}], "in card order"),
        ([{"id": "a", "keys": ["zz"]}, {"id": "b", "keys": []}], "not the card's own"),
        ([{"id": "a", "keys": ["a2", "a1"]}, {"id": "b", "keys": []}], "once each"),
        ([{"id": "a"}, {"id": "b", "keys": []}], "not the card's own"),
    ],
)
def test_a_choices_file_that_does_not_read_back_is_refused(rows, problem) -> None:
    problems = style_wallpapers.check_rows(rows, document({"a": ["a1", "a2"], "b": []}))
    assert any(problem in line for line in problems), problems


def test_the_server_serves_by_index_and_saves_to_its_picks_folder(tmp_path: Path) -> None:
    folder = tmp_path / "wallpapers_test"
    (folder / "thumbs").mkdir(parents=True)
    (folder / "thumbs" / "a.jpg").write_bytes(b"thumb")
    full = tmp_path / "full.png"
    full.write_bytes(b"full")
    cards = document({"a": [], "b": []})
    cards["cards"][0]["pictures"] = [{"key": "k", "full": full.as_posix(), "thumb": "thumbs/a.jpg"}]
    (folder / style_wallpapers.CARDS_FILE).write_text(json.dumps(cards), encoding="utf-8")
    picks = tmp_path / "picks"
    picks.mkdir()
    server = style_wallpapers.Server(folder, 0, picks)
    threading.Thread(target=server.serve_forever, daemon=True).start()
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
        body = {"rows": [{"id": "a", "keys": ["k"]}, {"id": "b", "keys": []}]}
        request = urllib.request.Request(
            server.url + "save",
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
        )
        urllib.request.urlopen(request, timeout=10).close()
        saved = picks / "wallpapers_test.choices.json"
        assert style_wallpapers.read(saved, folder) == {"a": ["k"], "b": []}
        assert json.loads(get("cards.json"))["saved"]["rows"][0]["keys"] == ["k"]
    finally:
        server.shutdown()
        server.server_close()
