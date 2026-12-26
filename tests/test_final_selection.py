"""`style final-selection`: each accepted scene's options and the one chosen for palette
spread (no engine here)."""

import json

import pytest

from fractal_wallpapers import final_selection as fs


def _master(key, target, mode="m", ss=3, wall=600.0):
    return {
        "style": mode,
        "key": key,
        "target": target,
        "picture": f"{mode}__{target}__{key}.png",
        "picker": "target_palette_x",
        "supersample": ss,
        "spp": ss * ss,
        "wall_seconds": wall,
        "plan": f"fit/{key}/plan.jsonl",
        "draft": f"{key}__000",
    }


def _option(m):
    return {"map": m, "key": m.lower(), "folder": f"fit/{m}", "plan_id": f"{m}__000"}


def _pick(picker, original, better=(), okay=()):
    return {
        "picker": picker,
        "original": "better" if original else None,
        "better": [_option(m) for m in better],
        "okay": [_option(m) for m in okay],
    }


def _cells(all_scenes):
    return {
        s["key"]: [(o["kind"], o["target"], o["tier"], o["selected_by"]) for o in s["options"]]
        for s in all_scenes
    }


def test_each_scene_offers_what_the_parked_rule_keeps():
    masters = [_master(k, "T") for k in ("keep", "unkept", "redone", "orig", "both", "none")]
    kept = {"m": {"keep", "redone", "orig", "both", "none"}}
    redone = {
        # (a kept master redone with a new palette alone has just that palette)
        "m__redone": [_pick("repalette_r1", False, better=["A"])],
        "m__orig": [_pick("repalette_r1", True)],
        "m__both": [_pick("repalette_r2", True, okay=["B", "C"])],
        # (a kept master redone with nothing kept is no longer accepted)
        "m__none": [_pick("repalette_r2", False)],
    }
    all_scenes = fs.scenes(masters, kept, redone, "fav", {"A": "Map A"})
    assert _cells(all_scenes) == {
        "keep": [("original", "T", "better", "fav")],
        "redone": [("repalette", "Map A", "better", "repalette_r1")],
        "orig": [("original", "T", "better", "repalette_r1")],
        "both": [
            ("original", "T", "better", "repalette_r2"),
            ("repalette", "B", "okay", "repalette_r2"),
            ("repalette", "C", "okay", "repalette_r2"),
        ],
    }
    assert fs.file_name(all_scenes[1]["options"][0]) == "m__Map_A__redone.png"


def test_an_okay_second_whose_original_a_later_pick_dropped_is_a_better():
    redone = {"m__k": [_pick("r1", True, okay=["B"]), _pick("r2", False, better=["C"])]}
    (scene,) = fs.scenes([_master("k", "T")], {}, redone, "f", {})
    assert [(o["target"], o["tier"]) for o in scene["options"]] == [
        ("B", "better"),
        ("C", "better"),
    ]


def test_a_redo_pick_for_a_scene_no_master_logs_refuses():
    with pytest.raises(fs.SelectionError, match="no master logs"):
        fs.scenes([], {}, {"m__ghost": [_pick("r1", True)]}, "f", {})


def _scene(key, *targets):
    options = [
        {"kind": "original" if n == 0 else "repalette", "tier": "better" if n == 0 else "okay"}
        | {"target": t, "key": key, "scene": key}
        for n, t in enumerate(targets)
    ]
    return {"scene": key, "key": key, "options": options}


def test_the_choice_lowers_the_most_used_palette_then_spreads_the_rest():
    # (three scenes fixed in T; two could stay in T or move: each moves, to a palette of
    # its own, so T holds three and U and V one each)
    all_scenes = [_scene(f"t{i}", "T") for i in range(3)]
    all_scenes += [_scene("a", "T", "U"), _scene("b", "T", "U", "V")]
    near = fs.neighbours(list("TUV"), {})
    chosen = fs.assign(all_scenes, near)
    assert chosen == [0, 0, 0, 1, 2]
    why = fs.explain(all_scenes, chosen, near)
    assert why[0] == "its only acceptable option"
    assert "T would lift T to 4 (most-used palette)" in why[3]


def test_alike_palettes_crowd_each_other_but_never_by_a_chain():
    # (T~U and U~V are alike, T and V are not: no chain makes T~V)
    dist = {("T", "U"): 0.2, ("T", "V"): 0.9, ("U", "V"): 0.3, ("T", "W"): 0.9}
    dist |= {("U", "W"): 0.9, ("V", "W"): 0.9}
    near = fs.neighbours(list("TUVW"), dist, close=0.35)
    assert near["T"] == {"T", "U"} and near["U"] == {"T", "U", "V"} and near["W"] == {"W"}
    # (U alone is unused, but it reads as T: the open scene goes to W)
    all_scenes = [_scene("t", "T"), _scene("x", "U", "W")]
    assert fs.assign(all_scenes, near) == [0, 1]


def test_the_original_wins_where_the_spread_is_no_worse():
    all_scenes = [_scene("a", "T", "U"), _scene("b", "V")]
    assert fs.assign(all_scenes, fs.neighbours(list("TUV"), {})) == [0, 0]


def test_a_palettes_look_is_its_renders_hues(tmp_path):
    from PIL import Image

    Image.new("RGB", (64, 36), (220, 30, 30)).save(tmp_path / "red.png")
    Image.new("RGB", (64, 36), (128, 128, 128)).save(tmp_path / "grey.png")
    red, grey = fs.hues(tmp_path / "red.png"), fs.hues(tmp_path / "grey.png")
    assert sum(red) == pytest.approx(1) and red[fs.HUE_BINS] == 0
    assert grey[fs.HUE_BINS] == pytest.approx(1)


def test_an_original_is_copied_only_at_the_spp_the_budget_gives_it():
    assert fs.copies(_master("a", "T", ss=3))
    # (ss2 that drew in 600 s would take 1350 s at ss3, past 1200 x 1.1: it stays ss2)
    assert fs.copies(_master("a", "T", ss=2, wall=600.0))
    # (one that drew in 400 s would fit ss3 at 900 s: it is redrawn from its fit folder)
    low = _master("a", "T", ss=2, wall=400.0)
    assert not fs.copies(low)
    # (with a probe logged, the probe decides, as it did when the master was drawn: 34 s
    # chose ss2, however fast the drawing then ran; an overrun's step-down stands)
    assert fs.copies(low | {"probe_seconds": 34.1})
    assert not fs.copies(low | {"probe_seconds": 20.0})
    assert fs.copies(low | {"probe_seconds": 20.0, "overran": [3]})
    row = fs.draw_row(
        {"kind": "original", "tier": "better", "selected_by": "f", "scene": "m__a"}
        | {"master": low}
    )
    assert (row["folder"], row["id"], row["log"]["tier"]) == ("fit/a", "a__000", "better")


def test_redo_picks_read_saved_pickers_only(tmp_path):
    pickers, picks = tmp_path / "pickers", tmp_path / "picks"
    picks.mkdir()
    for name, keys in (("repalette_r1", ["original", "map_a"]), ("repalette_r2", None)):
        folder = pickers / name
        folder.mkdir(parents=True)
        options = [{"key": "map_a", "map": "Map A", "folder": "fit/a", "plan_id": "a__000"}]
        row = {"id": f"m__{name}", "mode": "m", "key": name, "options": options}
        (folder / "scenes.json").write_text(json.dumps({"rows": [row]}), encoding="utf-8")
        if keys is not None:
            saved = {"rows": [{"id": f"m__{name}", "keys": keys}]}
            (picks / f"{name}.choices.json").write_text(json.dumps(saved), encoding="utf-8")
    read = fs.redo_picks(pickers, picks)
    assert list(read) == ["m__repalette_r1"]
    (pick,) = read["m__repalette_r1"]
    assert pick["original"] == "better" and pick["better"] == []
    assert [o["map"] for o in pick["okay"]] == ["Map A"]


def test_a_copied_original_keeps_its_recipe_and_a_pruned_one_leaves(tmp_path):
    finals, out = tmp_path / "finals", tmp_path / "out"
    master = _master("k", "T") | {"colormap_file": "maps/m__T__k/cm.json"}
    (finals / "maps" / "m__T__k").mkdir(parents=True)
    (finals / "maps" / "m__T__k" / "cm.json").write_text("{}", encoding="utf-8")
    (finals / master["picture"]).write_bytes(b"png")
    ((scene,),) = [fs.scenes([master], {"m": {"k"}}, {}, "fav", {})]
    entry = scene["options"][0]
    assert fs.plan([entry], out) == ([entry], [])
    fs.copy_original(entry, finals, out)
    (row,) = [
        json.loads(x) for x in (out / "renders.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert (row["tier"], row["selected_by"], row["plan"]) == ("better", "fav", "fit/k/plan.jsonl")
    assert (out / row["colormap_file"]).is_file()
    assert fs.plan([entry], out) == ([], [])
    assert fs.summary([entry], out)[0] == "selection: 1 files, 1 logged, 0 missing"
    assert fs.refresh([entry | {"why": "now"}], out) == 1
    assert json.loads((out / "renders.jsonl").read_text(encoding="utf-8"))["why"] == "now"
    alternate = fs.alternate_row(entry, finals, out)
    assert alternate["recipe"]["plan"] == "fit/k/plan.jsonl"
    # (now an alternate: its png and row go, the map it redraws from stays)
    assert fs.prune([], out, [entry]) == [row["picture"]]
    assert not (out / row["picture"]).exists()
    assert (out / alternate["recipe"]["colormap_file"]).is_file()
    fs.copy_original(entry, finals, out)
    assert fs.prune([], out, []) == [row["picture"]]
    assert not (out / row["picture"]).exists() and not (out / "maps" / "m__T__k").exists()
    assert (out / "renders.jsonl").read_text(encoding="utf-8") == ""


def _fit(folder, plan_id):
    """A fit folder as the re-palette pass left one: recipe, plan and map."""
    (folder / "maps").mkdir(parents=True)
    recipe = {"mode": "m", "target": "gone.png", "colormap": "cm", "sets": {}, "scores": {}}
    (folder / "recipe.json").write_text(json.dumps(recipe), encoding="utf-8")
    (folder / "maps" / "cm.json").write_text('{"stops": []}', encoding="utf-8")
    planned = {"id": plan_id, "location": {"family": {"kind": "mandelbrot"}}}
    (folder / "plan.jsonl").write_text(json.dumps(planned) + "\n", encoding="utf-8")


def _redrawn(monkeypatch):
    """`palette_fit.redraw` stubbed: what each call found in its folder."""
    from fractal_wallpapers import palette_fit, repalette

    seen = []

    def redraw(folder, ids, stage, log=print):
        recipe = json.loads((folder / "recipe.json").read_text(encoding="utf-8"))
        assert (folder / "maps" / f"{recipe['colormap']}.json").is_file()
        plan = json.loads((folder / "plan.jsonl").read_text(encoding="utf-8"))
        assert plan["id"] == ids[0] and plan["location"]
        seen.append(recipe)
        return [{"status": "ok"}]

    monkeypatch.setattr(palette_fit, "redraw", redraw)
    monkeypatch.setattr(repalette, "target_palette", lambda ref, path=None: None)
    return seen


def test_an_alternate_redraws_once_its_fit_folder_is_gone(tmp_path, monkeypatch):
    import shutil

    seen = _redrawn(monkeypatch)
    out, fit = tmp_path / "out", tmp_path / "fit"
    _fit(fit, "a__000")
    entry = {"kind": "repalette", "tier": "okay", "selected_by": "r1", "scene": "m__a"}
    entry |= {"mode": "m", "key": "a", "target": "Map A", "map": "Map A"}
    entry |= {"folder": fit.as_posix(), "id": "a__000"}
    row = fs.alternate_row(entry, tmp_path / "finals", out)
    assert row["recipe"]["colormap_file"] == "maps/m__Map_A__a/cm.json"
    shutil.rmtree(fit)
    fs.redraw_alternate(row, out, tmp_path / "into")
    assert seen[0]["mode"] == "m" and "colormap_file" not in seen[0]
    # (a run made after the fit folder went keeps the recipe the row already had)
    assert fs.alternate_row(entry, tmp_path / "finals", out, earlier=row) == row
    with pytest.raises(fs.SelectionError, match="earlier row"):
        fs.alternate_row(entry, tmp_path / "finals", out)
    with pytest.raises(fs.SelectionError, match="fresh folder"):
        fs.redraw_alternate(row, out, tmp_path / "into")


def test_an_original_alternate_redraws_from_its_masters_log_row(tmp_path, monkeypatch):
    seen = _redrawn(monkeypatch)
    finals, out = tmp_path / "finals", tmp_path / "out"
    (finals / "maps" / "m__T__k").mkdir(parents=True)
    (finals / "maps" / "m__T__k" / "cm.json").write_text("{}", encoding="utf-8")
    master = _master("k", "T") | {"colormap_file": "maps/m__T__k/cm.json", "colormap": "cm"}
    master |= {"location": {"family": {"kind": "mandelbrot"}}, "sets": {"/tone/median": 0.4}}
    entry = {"kind": "original", "tier": "better", "selected_by": "f", "scene": "m__k"}
    entry |= {"mode": "m", "key": "k", "target": "T", "master": master}
    fs.redraw_alternate(fs.alternate_row(entry, finals, out), out, tmp_path / "into")
    assert seen[0]["mode"] == "m" and seen[0]["sets"] == {"/tone/median": 0.4}
    assert seen[0]["target"] is None  # (no saved palette: drawn, unscored)


def test_a_chosen_file_that_becomes_an_alternate_keeps_its_recipe_from_the_log(tmp_path):
    out = tmp_path / "out"
    entry = {"kind": "repalette", "tier": "okay", "selected_by": "r1", "scene": "m__a"}
    entry |= {"mode": "m", "key": "a", "target": "Map A", "map": "Map A"}
    entry |= {"folder": (tmp_path / "gone").as_posix(), "id": "a__000"}
    (out / "maps" / "m__Map_A__a").mkdir(parents=True)
    (out / "maps" / "m__Map_A__a" / "cm.json").write_text("{}", encoding="utf-8")
    place = {"family": {"kind": "mandelbrot"}}
    logged = {"picture": "m__Map_A__a.png", "palette_map": "Map A", "target": "Map A"}
    logged |= {"style": "m", "colormap": "cm", "knobs": {}, "sets": {"/tone/tint": 0.4}}
    logged |= {"draft": "a__000", "location": place}
    (out / "renders.jsonl").write_text(json.dumps(logged) + "\n", encoding="utf-8")
    earlier = fs.earlier_rows(out)["m__Map_A__a.png"]
    row = fs.alternate_row(entry, tmp_path / "finals", out, earlier)
    assert row["location"] == place and row["recipe"]["sets"] == {"/tone/tint": 0.4}
    assert row["recipe"]["colormap_file"] == "maps/m__Map_A__a/cm.json"
    # (and one chosen again with its fit folder gone is refused before anything is written)
    with pytest.raises(fs.SelectionError, match="fit folder .* is gone"):
        fs.check_drawable([entry])
