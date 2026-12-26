"""The wallpaper picker (`style_wallpapers.py`): its cards, its save and the read back."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from fractal_wallpapers import style_wallpapers

FIRST, NEWEST = style_wallpapers.ROUNDS[0].name, style_wallpapers.ROUNDS[-1].name


def logged(folder: Path, style: str, pictures: list[str], round_name: str | None = None) -> None:
    """A mode folder of finals (tiny real PNGs) and their log; rows name no round unless
    given (as 131's)."""
    from PIL import Image

    (folder / style).mkdir(parents=True, exist_ok=True)
    with (folder / style / style_wallpapers.LOG_NAME).open("a", encoding="utf-8") as handle:
        for name in pictures:
            Image.new("RGB", (16, 9), (200, 100, 50)).save(folder / style / name)
            row = {
                "picture": name,
                "style": style,
                "colormap": "magma",
                "location": {"family": {"kind": "julia", "degree": 3}},
                "knobs": {"glow": 0.5},
            }
            if round_name:
                row["round"] = round_name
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
    cards = style_wallpapers.cards(catalog, tmp_path, FIRST, tmp_path / "kept")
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
    kept = tmp_path / "kept"
    built = style_wallpapers.build(folder, root, catalog, FIRST, kept)
    assert (built["cards"], built["pictures"]) == (1, 2)
    written = json.loads((folder / style_wallpapers.CARDS_FILE).read_text(encoding="utf-8"))
    assert all((folder / p["thumb"]).is_file() for p in written["cards"][0]["pictures"])
    assert written["name"] == FIRST
    (root / "a" / "a_2.png").unlink()
    with pytest.raises(style_wallpapers.WallpapersError, match="missing"):
        style_wallpapers.build(folder, root, catalog, FIRST, kept)


def test_a_log_with_a_blank_line_reads_and_a_broken_one_is_named(tmp_path: Path) -> None:
    catalog = {"modes": [{"style": "a", "status": "publish", "level": "great", "rank": 1}]}
    logged(tmp_path, "a", ["a_1.png"])
    log = tmp_path / "a" / style_wallpapers.LOG_NAME
    log.write_text(log.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    kept = tmp_path / "kept"
    assert len(style_wallpapers.cards(catalog, tmp_path, FIRST, kept)[0]["pictures"]) == 1
    log.write_text("{not json\n", encoding="utf-8")
    with pytest.raises(style_wallpapers.WallpapersError, match="does not read"):
        style_wallpapers.cards(catalog, tmp_path, FIRST, kept)


def test_rounds_share_a_folder_and_a_bare_round_is_the_newest(tmp_path: Path) -> None:
    catalog = {"modes": [{"style": "a", "status": "publish", "level": "great", "rank": 1}]}
    logged(tmp_path, "a", ["a_1.png"])
    logged(tmp_path, "a", ["a_2.png"], NEWEST)
    kept = tmp_path / "kept"
    for name, keys in ((FIRST, ["a_1"]), (NEWEST, ["a_2"])):
        pictures = style_wallpapers.cards(catalog, tmp_path, name, kept)[0]["pictures"]
        assert [picture["key"] for picture in pictures] == keys
    assert style_wallpapers.round_named() == style_wallpapers.ROUNDS[-1]
    assert style_wallpapers.NAME == NEWEST != FIRST
    with pytest.raises(style_wallpapers.WallpapersError, match="no round"):
        style_wallpapers.round_named("nope")


def test_keep_moves_finals_with_their_rows_and_the_round_still_shows_them(tmp_path: Path) -> None:
    catalog = {"modes": [{"style": "a", "status": "publish", "level": "great", "rank": 1}]}
    root, kept = tmp_path / "finals", tmp_path / "kept"
    logged(root, "a", ["a_1.png", "a_2.png", "a_3.png"])
    done = style_wallpapers.keep({"a": ["a_1", "a_3"]}, FIRST, root, kept)
    assert done == {"moved": 2, "already": 0, "jpg": 2}
    top = sorted(p.name for p in kept.iterdir())
    assert top == ["a_1.jpg", "a_3.jpg", "png", "renders.jsonl"]
    assert sorted(p.name for p in (kept / "png").iterdir()) == ["a_1.png", "a_3.png"]
    assert list(style_wallpapers.logged_rows(root / "a")) == ["a_2.png"]
    rows = style_wallpapers.logged_rows(kept)
    assert {row["round"] for row in rows.values()} == {FIRST}
    pictures = style_wallpapers.cards(catalog, root, FIRST, kept)[0]["pictures"]
    assert [p["key"] for p in pictures] == ["a_1", "a_2", "a_3"]
    assert pictures[0]["full"] == (kept / "png" / "a_1.png").as_posix()
    again = style_wallpapers.keep({"a": ["a_1"]}, FIRST, root, kept)
    assert again == {"moved": 0, "already": 1, "jpg": 0}
    with pytest.raises(style_wallpapers.WallpapersError, match="in no log"):
        style_wallpapers.keep({"a": ["a_9"]}, FIRST, root, kept)


def test_keep_finishes_a_move_a_killed_run_left_in_both_logs(tmp_path: Path) -> None:
    root, kept = tmp_path / "finals", tmp_path / "kept"
    logged(root, "a", ["a_1.png", "a_2.png"])
    style_wallpapers.keep({"a": ["a_1"]}, FIRST, root, kept)
    # Killed after the picture moved, before the mode's log was rewritten.
    style_wallpapers.write_log(
        root / "a",
        {
            **style_wallpapers.logged_rows(kept),
            **{p: r for p, r in style_wallpapers.logged_rows(root / "a").items()},
        },
    )
    done = style_wallpapers.keep({"a": ["a_1"]}, FIRST, root, kept)
    assert done == {"moved": 1, "already": 0, "jpg": 0}
    assert list(style_wallpapers.logged_rows(root / "a")) == ["a_2.png"]
    assert list(style_wallpapers.logged_rows(kept)) == ["a_1.png"]


def test_keep_moves_masters_left_at_the_top_into_png_and_writes_full_jpgs(tmp_path: Path) -> None:
    from PIL import Image

    root, kept = tmp_path / "finals", tmp_path / "kept"
    logged(root, "a", ["a_1.png"])
    kept.mkdir()  # the layout before JPGs: a logged master at the top
    Image.new("RGB", (32, 18), (10, 200, 30)).save(kept / "b_1.png")
    style_wallpapers.write_log(kept, {"b_1.png": {"picture": "b_1.png", "style": "b"}})
    done = style_wallpapers.keep({"a": ["a_1"]}, FIRST, root, kept)
    assert done == {"moved": 1, "already": 0, "jpg": 2}
    assert not (kept / "b_1.png").exists() and (kept / "png" / "b_1.png").is_file()
    with Image.open(kept / "b_1.jpg") as jpg:
        assert (jpg.format, jpg.size) == ("JPEG", (32, 18))
        assert jpg.layer[0][1:3] == jpg.layer[1][1:3] == (1, 1)  # 4:4:4, no subsampling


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
