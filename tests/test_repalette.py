"""`style redo-list`: the re-palette pass's redo list, its cap and its rounds."""

import json

import pytest

from fractal_wallpapers import repalette


def test_a_picker_puts_the_original_first_and_names_each_candidate_map(tmp_path):
    from PIL import Image

    finals = tmp_path / "finals"
    finals.mkdir()
    Image.new("RGB", (64, 36), "red").save(finals / "orig.png")
    Image.new("RGB", (64, 36), "blue").save(tmp_path / "cand.png")
    scene = {"id": "m__k", "mode": "m", "row": "m", "key": "k", "palette": "T"}
    scene |= {"picture": "orig.png", "reason": "unkept", "new": ["Map A", "Map B"]}
    drawn = [{"id": "m__k", "map": "Map A", "status": "ok", "picture": str(tmp_path / "cand.png")}]
    drawn[0] |= {"folder": "f", "plan_id": "f__000"}
    drawn.append({"id": "m__k", "map": "Map B", "status": "failed"})
    folder = tmp_path / "repalette_r1"
    path = repalette.build_picker("repalette_r1", [scene], drawn, folder, finals, {})
    row = json.loads(path.read_text(encoding="utf-8"))["rows"][0]
    assert [o["key"] for o in row["options"]] == ["original", "map_a"]
    assert row["kind"] == "many" and "default" not in row
    assert repalette.redo_state(tmp_path, tmp_path)["m__k"]["palettes"] == ["Map A"]
    with pytest.raises(repalette.RedoError):
        repalette.build_picker("repalette_r2", [scene], drawn[1:], tmp_path / "r2", finals, {})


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


def test_a_round_spreads_palettes_and_never_repeats_one_a_scene_tried():
    rows = [
        {
            "id": f"s{i}",
            "mode": "m" if i < 2 else "n",
            "palette": "T",
            "state": "pending",
            "palettes": ["p0"] if i == 0 else [],
        }
        for i in range(4)
    ] + [{"id": "done", "mode": "m", "palette": "T", "state": "done", "palettes": []}]
    planned = repalette.plan_round(rows, {}, ("p0", "p1", "p2", "p3"), n=10, per=2)
    assert [r["id"] for r in planned] == ["s0", "s1", "s2", "s3"]
    assert "p0" not in planned[0]["new"]
    use = {}
    for r in planned:
        for p in r["new"]:
            use[p] = use.get(p, 0) + 1
    assert max(use.values()) - min(use.values()) <= 1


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
    # (a saved pick counts toward use beside the draw)
    assert repalette.palette_use(tmp_path, picks) == {"A": 1, "B": 2}
    assert repalette.palette_draws(tmp_path, picks)["B"] == {"drawn": 1, "picked": 1}


def test_a_round_favours_the_less_picked_of_equally_used_palettes():
    rows = [{"id": "s", "mode": "m", "palette": "T", "state": "pending", "palettes": []}]
    names = ("p0", "p1", "p2")
    planned = repalette.plan_round(rows, {"p0": 3, "p1": 3, "p2": 3}, names, per=1)
    assert planned[0]["new"] == ["p0"]
    picked = {"p0": 2, "p1": 1}
    planned = repalette.plan_round(rows, {"p0": 3, "p1": 3, "p2": 3}, names, per=1, picked=picked)
    assert planned[0]["new"] == ["p2"]
