"""`style redo-list`: the retired re-palette pass's redo list and its cap, and the saved
palettes its recipes redraw by."""

import json

import pytest

from fractal_wallpapers import repalette


def _keep(sid, palette, mode="m"):
    return {"id": sid, "palette": palette, "mode": mode, "row": mode, "key": sid}


def test_over_cap_sends_the_nearer_of_the_nearest_pair_first():
    keeps = [_keep(s, "P") for s in "abcd"] + [_keep("e", "Q")]
    near = {("a", "b"): 0.1, ("a", "c"): 5.0, ("a", "d"): 6.0}
    near |= {("b", "c"): 1.0, ("b", "d"): 7.0, ("c", "d"): 8.0}
    dist = {**near, **{(b, a): d for (a, b), d in near.items()}}
    gone = repalette.over_cap(keeps, dist, cap=2)
    # a-b is nearest; b sits nearer the rest (c at 1.0), so b leaves first; then a-c
    # (5.0) is nearest of a, c, d: a's nearest other is d at 6.0, c's d at 8.0, so a.
    assert [g["id"] for g in gone] == ["b", "a"]
    assert gone[0]["repeat"] == 0.1


def test_a_palette_at_the_cap_loses_nothing():
    keeps = [_keep(s, "P") for s in "ab"]
    assert repalette.over_cap(keeps, {("a", "b"): 1.0, ("b", "a"): 1.0}, cap=2) == []


def test_state_reads_drawn_and_kept_palettes_from_the_redo_pickers(tmp_path):
    folder = tmp_path / "repalette_r1"
    folder.mkdir()
    scenes = {
        "name": "repalette_r1",
        "rows": [{"id": "s", "options": [{"key": "a", "map": "A"}, {"key": "b", "map": "B"}]}],
    }
    (folder / "scenes.json").write_text(json.dumps(scenes), encoding="utf-8")
    picks = tmp_path / "picks"
    picks.mkdir()
    shown = repalette.redo_state(tmp_path, picks)
    assert shown["s"]["state"] == "shown" and shown["s"]["palettes"] == ["A", "B"]
    choices = {"name": "repalette_r1", "rows": [{"id": "s", "keys": ["original", "b"]}]}
    (picks / "repalette_r1.choices.json").write_text(json.dumps(choices), encoding="utf-8")
    done = repalette.redo_state(tmp_path, picks)
    assert done["s"]["state"] == "done" and done["s"]["kept"] == ["B"]
    b = repalette.palette_draws(tmp_path, picks)["B"]
    assert b == {"drawn": 1, "picked": 1, "better": 0, "second": 1}
    assert done["s"]["verdict"] == "original+second" and done["s"]["better"] == ["original"]


def test_a_saved_pick_reads_by_whether_it_keeps_the_original():
    maps = {"a": "A", "b": "B"}
    alone = repalette.read_pick(["original"], maps)
    assert alone["verdict"] == "original" and alone["past_cap"] and alone["better"] == ["original"]
    both = repalette.read_pick(["original", "a"], maps)
    assert both["better"] == ["original"] and both["second"] == ["A"] and both["past_cap"]
    new = repalette.read_pick(["b", "a"], maps)
    assert new["verdict"] == "new" and new["better"] == ["A", "B"] and not new["past_cap"]
    assert repalette.read_pick([], maps)["verdict"] == "none"
    with pytest.raises(repalette.RedoError):
        repalette.read_pick(["original", "stale"], maps)


def test_original_alone_adds_no_better_pick_to_a_palette(tmp_path):
    folder = tmp_path / "repalette_r1"
    folder.mkdir()
    rows = [{"id": "s", "options": [{"key": "a", "map": "A"}]}]
    (folder / "scenes.json").write_text(json.dumps({"rows": rows}), encoding="utf-8")
    choices = {"rows": [{"id": "s", "keys": ["original"]}]}
    (tmp_path / "repalette_r1.choices.json").write_text(json.dumps(choices), encoding="utf-8")
    assert repalette.palette_draws(tmp_path, tmp_path)["A"]["better"] == 0
    assert repalette.redo_state(tmp_path, tmp_path)["s"]["verdict"] == "original"


def test_a_recipe_target_resolves_to_its_saved_palette(tmp_path):
    entry = {"target": "Chalcedony", "key": "Chalcedony", "picture": "chalcedony.jpg"}
    entry |= {"hex": ["#ff0000", "#0000ff"], "share": [0.6, 0.4]}
    path = tmp_path / repalette.TARGETS_FILE
    path.write_text(json.dumps({"schema": 1, "targets": [entry]}), encoding="utf-8")
    ref = repalette.target_ref(entry)
    assert ref == "repalette-targets.json#Chalcedony"
    assert repalette.target_palette(ref, path) is not None
    # (a pass-era fit folder's recipe names the deleted picture: its file name still finds it)
    assert repalette.target_palette("C:\\gone\\chalcedony.jpg", path)["target"] == "Chalcedony"
    assert repalette.target_palette("Amber Signal", path) is None
    red, blue = repalette.target_colours(entry)
    assert red["share"] == 0.6 and red["lab"][1] > 50 and blue["lab"][2] < -50


def test_an_alternate_redraw_takes_a_saved_map_and_a_location(tmp_path):
    from fractal_wallpapers import final_selection as fs

    row = {"file": "f.png", "kind": "repalette", "id": "x", "location": {}}
    recipe = {"colormap_file": "maps/f/m.json"}
    with pytest.raises(fs.SelectionError, match="names no colormap"):
        fs.redraw_alternate({**row, "recipe": {}}, tmp_path, tmp_path / "into")
    with pytest.raises(fs.SelectionError, match="no colormap .*m.json"):
        fs.redraw_alternate({**row, "recipe": recipe}, tmp_path, tmp_path / "into")
    del row["location"]
    with pytest.raises(fs.SelectionError, match="no location"):
        fs.redraw_alternate({**row, "recipe": recipe}, tmp_path, tmp_path / "into")
