"""The target-palette driver's plan and recipe (`palette_places.py`, `palette_recipe.py`,
`palette_spirals.py`, and `palette_fit.py`, `style fit`); its drawing
is the engine's and is read by eye, so only the parts that decide are tested here."""

from __future__ import annotations

import json
import math

import numpy as np
import pytest
from PIL import Image

from fractal_wallpapers import (
    jsonl,
    palette_fit,
    palette_places,
    palette_recipe,
    palette_spirals,
)


def place(family, re, im, width):
    return {
        "family": family,
        "viewport": {"center_re": str(re), "center_im": str(im), "width": str(width)},
        "maxiter": 1000,
    }


MANDEL = {"kind": "mandelbrot"}


def test_same_place_is_one_family_within_a_frame():
    a = place(MANDEL, -0.75, 0.1, 0.01)
    assert palette_places.same_place(a, place(MANDEL, -0.755, 0.1, 0.001))
    assert not palette_places.same_place(a, place(MANDEL, -0.70, 0.1, 0.01))
    assert not palette_places.same_place(
        a, place({"kind": "multibrot", "degree": 3}, -0.75, 0.1, 0.01)
    )


def test_near_twins_are_one_place():
    # Item 139's four frost_stipple tiles: multibrot4 minibrots of one period, 20 to 113
    # widths apart, all one place now.
    quartic = {"kind": "multibrot", "degree": 4}
    twins = [
        place(quartic, 0.4463659972179729, 0.6582002806328754, 6.786e-06),
        place(quartic, 0.4461608078506139, 0.6587871325658653, 9.249e-06),
        place(quartic, 0.44578694269220986, 0.6589166267351557, 7.738e-06),
        place(quartic, 0.44641149819675713, 0.6589731783022654, 1.684e-06),
    ]
    for i, a in enumerate(twins):
        for b in twins[i + 1 :]:
            assert palette_places.same_place(a, b)
    # A frame much wider or narrower is another scale, and shallow frames apart differ.
    assert not palette_places.same_place(twins[0], place(quartic, 0.4465, 0.6585, 1e-4))
    assert not palette_places.same_place(
        place(MANDEL, -0.75, 0.1, 0.01), place(MANDEL, -0.75, 0.15, 0.01)
    )
    # Julia seats a hair apart in c are one family.
    julia = {"kind": "julia", "degree": 2, "c": ["-0.8", "0.156"]}
    near = {"kind": "julia", "degree": 2, "c": ["-0.80001", "0.156"]}
    assert palette_places.same_place(place(julia, 0, 0, 1), place(near, 0.1, 0, 1))
    far = {"kind": "julia", "degree": 2, "c": ["-0.7", "0.156"]}
    assert not palette_places.same_place(place(julia, 0, 0, 1), place(far, 0, 0, 1))
    # A whole Julia set drifts slowly in c: item 142's two frost_stipple frames at width
    # 0.75, c 1.3e-3 apart, are one place; the same c gap at a deep frame is not.
    drifted = {"kind": "julia", "degree": 2, "c": ["-0.8005", "0.1573"]}
    assert palette_places.same_place(place(julia, 0, 0, 0.75), place(drifted, 0, 0, 0.75))
    assert not palette_places.same_place(place(julia, 0, 0, 1e-4), place(drifted, 0, 0, 1e-4))
    # The drift is capped: whole sets at width 3, c 0.06 apart, stay two places.
    apart = {"kind": "julia", "degree": 2, "c": ["-0.74", "0.156"]}
    assert not palette_places.same_place(place(julia, 0, 0, 3), place(apart, 0, 0, 3))


def test_a_location_is_read_from_a_row_or_its_location():
    loc = place(MANDEL, 0, 0, 1)
    assert palette_places.location_of(loc) is loc
    assert palette_places.location_of({"id": "x", "location": loc}) is loc
    assert palette_places.location_of({"picture": "p.png"}) is None


def test_a_plan_never_repeats_an_avoided_place_or_itself(tmp_path, monkeypatch):
    seats = [
        {**place(MANDEL, -1.0 + 0.1 * i, 0.0, 0.01), "source": f"record s k{i}"} for i in range(12)
    ]
    monkeypatch.setattr(palette_places, "published_seats", lambda: seats)
    monkeypatch.setattr(palette_places, "keep_seats", lambda mode: [])
    monkeypatch.setattr(palette_places, "probe_spirals", lambda locations, folder: None)
    avoid = tmp_path / "renders.jsonl"
    avoid.write_text(
        "\n".join(json.dumps({"location": seats[i] | {"schema": 1}}) for i in (0, 1, 2)) + "\n",
        encoding="utf-8",
    )
    (tmp_path / "run").mkdir()
    rows = palette_places.plan(tmp_path / "run", "m", 9, 7, [avoid], prefix="run")
    used = {r["location"]["viewport"]["center_re"] for r in rows}
    assert len(rows) == 9 and len(used) == 9
    assert not used & {s["viewport"]["center_re"] for s in seats[:3]}
    assert all(r["seed"] and r["id"].startswith("run__") for r in rows)
    # A plan already there is filled, not replaced, so a copied plan pairs two runs.
    again = palette_places.plan(tmp_path / "run", "m", 9, 7, [avoid], prefix="run")
    assert again == rows


def test_a_recipe_takes_the_targets_tone_and_recolours_fixed_paints(tmp_path):
    picture = tmp_path / "target.png"
    image = np.zeros((90, 160, 3), np.uint8)
    image[:30], image[30:60], image[60:] = (4, 81, 34), (53, 127, 81), (168, 219, 203)
    Image.fromarray(image).save(picture)
    recipe = palette_recipe.make_recipe(
        tmp_path / "run", "dew_bloom", picture, map_kind="recolour", accents=True, tint=0.45
    )
    assert (tmp_path / "run" / "maps" / f"{recipe['colormap']}.json").is_file()
    assert {"/tone/median", "/tone/p10", "/tone/tint", "/interior"} <= set(recipe["sets"])
    assert recipe["sets"]["/tone/p90"] > recipe["sets"]["/tone/median"]
    plain = palette_recipe.make_recipe(
        tmp_path / "plain",
        "dew_bloom",
        picture,
        map_kind="auto",
        accents=False,
        tint=0.0,
        highlights=False,
    )
    assert set(plain["sets"]) == {"/tone/median", "/tone/p10"}


def test_auto_recolours_only_a_two_hue_map_in_a_two_hue_target(tmp_path):
    picture = tmp_path / "blue_orange.png"
    image = np.zeros((90, 160, 3), np.uint8)
    bands = [(2, 35, 87), (37, 104, 187), (106, 25, 6), (188, 80, 3), (222, 149, 85)]
    for i, colour in enumerate(bands):
        image[18 * i : 18 * (i + 1)] = colour
    Image.fromarray(image).save(picture)
    # grain_fans' own map alternates teal and orange: recoloured, its two hues kept apart.
    two = palette_recipe.make_recipe(
        tmp_path / "two", "grain_fans", picture, map_kind="auto", accents=True, tint=0.7
    )
    assert two["map"] == "recolour" and two["sets"]["/tone/tint_hues"] is True
    # dew_bloom's is one hue: 134's ramp, and no hue-keeping tint.
    one = palette_recipe.make_recipe(
        tmp_path / "one", "dew_bloom", picture, map_kind="auto", accents=True, tint=0.7
    )
    assert one["map"] == "picture" and "/tone/tint_hues" not in one["sets"]


def test_a_two_hue_target_brings_its_own_ramps_and_the_chroma_pass(tmp_path):
    picture = tmp_path / "blue_orange.png"
    image = np.zeros((90, 160, 3), np.uint8)
    bands = [(2, 35, 87), (37, 104, 187), (106, 25, 6), (188, 80, 3), (222, 149, 85)]
    for i, colour in enumerate(bands):
        image[18 * i : 18 * (i + 1)] = colour
    Image.fromarray(image).save(picture)
    # Nothing hand-set: two hues take TINT_HUES, CHROMA and the target's two ramps.
    two = palette_recipe.make_recipe(
        tmp_path / "two", "grain_fans", picture, map_kind="auto", accents=True, tint=None
    )
    assert two["sets"]["/tone/tint"] == palette_recipe.TINT_HUES
    assert two["sets"]["/tone/chroma"] == palette_recipe.CHROMA
    assert len(two["sets"]["/tone/ramps"]) == 2
    # A one-hue target's recipe is 135's: no ramps, no chroma pass, the plain tint.
    single = tmp_path / "ember.png"
    image[:] = (188, 80, 3)
    image[:45] = (106, 25, 6)
    Image.fromarray(image).save(single)
    one = palette_recipe.make_recipe(
        tmp_path / "one", "dew_bloom", single, map_kind="auto", accents=True, tint=None
    )
    assert one["sets"]["/tone/tint"] == palette_recipe.TINT
    assert "/tone/chroma" not in one["sets"] and "/tone/ramps" not in one["sets"]


def test_a_one_hue_mode_in_a_two_hue_target_is_split_by_itself(tmp_path):
    picture = tmp_path / "blue_orange.png"
    image = np.zeros((90, 160, 3), np.uint8)
    bands = [(2, 35, 87), (37, 104, 187), (106, 25, 6), (188, 80, 3), (222, 149, 85)]
    for i, colour in enumerate(bands):
        image[18 * i : 18 * (i + 1)] = colour
    Image.fromarray(image).save(picture)
    # Nothing hand-set: the far ground (de's top share by rank) in the smaller hue, at
    # its share of the target's chromatic pixels, and the split's tint.
    one = palette_recipe.make_recipe(
        tmp_path / "one", "dew_bloom", picture, map_kind="auto", accents=True, tint=None
    )
    split = one["sets"]["/tone/split"]
    assert one["split"] == palette_recipe.SPLIT_AUTO == "de"
    assert split["channel"] == {"field": {"kind": "de"}} and not split.get("invert")
    assert 0.15 <= split["share"] < 0.5 and split["soft"] == palette_recipe.SPLIT_SOFT
    assert one["sets"]["/tone/tint"] == palette_recipe.TINT_SPLIT
    assert len(one["sets"]["/tone/ramps"]) == 2
    near = palette_recipe.make_recipe(
        tmp_path / "near",
        "dew_bloom",
        picture,
        map_kind="auto",
        accents=True,
        tint=None,
        split="near",
    )
    assert near["sets"]["/tone/split"]["invert"] is True
    lit = palette_recipe.make_recipe(
        tmp_path / "lit",
        "dew_bloom",
        picture,
        map_kind="auto",
        accents=True,
        tint=None,
        split="lightness",
    )
    assert "channel" not in lit["sets"]["/tone/split"]
    # A two-hue mode keeps 135's recolour, and `none` leaves a one-hue mode unsplit.
    two = palette_recipe.make_recipe(
        tmp_path / "two", "grain_fans", picture, map_kind="auto", accents=True, tint=None
    )
    assert "/tone/split" not in two["sets"] and two["split"] is None
    none = palette_recipe.make_recipe(
        tmp_path / "none",
        "dew_bloom",
        picture,
        map_kind="auto",
        accents=True,
        tint=None,
        split="none",
    )
    assert "/tone/split" not in none["sets"]


def test_a_records_spiral_scores_read_the_verdict_as_one(monkeypatch):
    from fractal_wallpapers.curation import tentative

    rows = [
        {"key": "a", "spiral": False, "p_spiral": 0.01},
        {"key": "b", "spiral": True, "p_spiral": 0.9},
        {"key": "c", "spiral": False, "p_spiral": palette_spirals.MAX_P_SPIRAL + 0.05},
        {"key": "d", "spiral": False},
    ]
    monkeypatch.setattr(tentative, "read_rows", lambda stamp=None: rows)
    # The verdict reads 1; a seat with no reading stays None (planned as drawn).
    assert palette_spirals.spiral_scores("s") == {
        "a": 0.01,
        "b": 1.0,
        "c": palette_spirals.MAX_P_SPIRAL + 0.05,
        "d": None,
    }


def test_spiral_weight_falls_from_free_to_a_floor_never_to_none():
    w = palette_spirals.spiral_weight
    assert w(None) == w(0.0) == w(palette_spirals.SPIRAL_FREE) == 1.0
    assert w(palette_spirals.MAX_P_SPIRAL) == w(0.9) == palette_spirals.SPIRAL_FLOOR > 0
    middle = (palette_spirals.SPIRAL_FREE + palette_spirals.MAX_P_SPIRAL) / 2
    assert w(middle) == pytest.approx((1 + palette_spirals.SPIRAL_FLOOR) / 2)


def test_a_plan_limits_spirals_without_purging_them(tmp_path, monkeypatch):
    # Every seat is spiral-dominated: a plan of 8 holds the cap's 2, then runs short.
    seats = [
        {**place(MANDEL, -1.0 + 0.1 * i, 0.0, 0.01), "source": f"record s k{i}", "p_spiral": 0.9}
        for i in range(40)
    ]
    seats += [
        {**place(MANDEL, -1.0 + 0.1 * i, 0.5, 0.01), "source": f"record s f{i}", "p_spiral": 0.01}
        for i in range(40)
    ]
    monkeypatch.setattr(palette_places, "published_seats", lambda: seats)
    monkeypatch.setattr(palette_places, "keep_seats", lambda mode: [])
    monkeypatch.setattr(palette_places, "probe_spirals", lambda locations, folder: None)
    (tmp_path / "run").mkdir()
    rows = palette_places.plan(tmp_path / "run", "m", 8, 5, [], prefix="run")
    dominated = sum(palette_spirals.spiral_dominated(r["p_spiral"]) for r in rows)
    assert len(rows) == 8 and dominated == math.ceil(palette_spirals.SPIRAL_CAP * 8) == 2
    # A plan of three still has room for one: the cap rounds up, never to a purge.
    (tmp_path / "small").mkdir()
    rows = palette_places.plan(tmp_path / "small", "m", 3, 5, [], prefix="small")
    assert sum(palette_spirals.spiral_dominated(r["p_spiral"]) for r in rows) == 1


def test_a_plan_weighs_seats_away_from_spirals_probing_the_unscored(tmp_path, monkeypatch):
    # Even seats carry a record's p_spiral at the cut, odd ones none: the probe reads
    # those, calling every third a spiral.
    seats = [
        {
            **place(MANDEL, -1.0 + 0.1 * i, 0.0, 0.01),
            "source": f"record s k{i}",
            "p_spiral": palette_spirals.MAX_P_SPIRAL if i % 2 == 0 else None,
        }
        for i in range(30)
    ]
    probed = []

    def probe(locations, folder):
        probed.extend(locations)
        return [
            0.9 if round(float(x["viewport"]["center_re"]) * 10) % 3 == 0 else 0.01
            for x in locations
        ]

    monkeypatch.setattr(palette_places, "published_seats", lambda: seats)
    monkeypatch.setattr(palette_places, "keep_seats", lambda mode: [])
    monkeypatch.setattr(palette_places, "probe_spirals", probe)
    (tmp_path / "run").mkdir()
    rows = palette_places.plan(tmp_path / "run", "m", 6, 3, [], prefix="run")
    assert len(rows) == 6 and probed
    assert sum(palette_spirals.spiral_dominated(r["p_spiral"]) for r in rows) <= 1
    assert sum(r["p_spiral"] == 0.01 for r in rows) >= 4
    (tmp_path / "old").mkdir()
    old = palette_places.plan(tmp_path / "old", "m", 12, 3, [], prefix="old", spirals=False)
    assert len(old) == 12 and any(r["p_spiral"] == palette_spirals.MAX_P_SPIRAL for r in old)


def test_a_draft_passes_only_with_both_ends_and_every_hue():
    vivid = {"vivid": True, "ends": {"light": 1.0, "dark": 1.0, "ranged": True}}
    assert palette_fit.passing(vivid)
    assert not palette_fit.passing({**vivid, "ends": {"light": 0.2, "ranged": False}})
    assert not palette_fit.passing({**vivid, "vivid": False})
    assert not palette_fit.passing({**vivid, "missing": ["#375b77"]})
    assert palette_fit.passing({**vivid, "missing": []})
    assert palette_fit.passing({})  # a row scored before either gate existed
    # Since item 143 a draft fails on the share of the target it misses, not on any miss:
    # one small colour (142's olive in netted_leaves, kept) passes, two (commons) fail.
    assert palette_fit.passing({**vivid, "missing": ["#9d974a"], "lacking": 0.054})
    assert not palette_fit.passing({**vivid, "missing": ["#848290", "#e4cc7c"], "lacking": 0.155})


def test_a_redraw_that_fails_exits_one(tmp_path, monkeypatch):
    from fractal_wallpapers import cli

    command = ["style", "fit", "--out", str(tmp_path), "--redraw", "a__001,a__002"]
    for second, code in (("ok", 0), ("failed", 1)):
        rows = [{"status": "ok"}, {"status": second}]
        monkeypatch.setattr(palette_fit, "redraw", lambda *args, rows=rows: rows)
        assert cli.main(command) == code


def test_drafts_are_read_at_the_redraws_supersample():
    assert palette_fit.STAGES["draft"][1] == palette_fit.STAGES["redraw"][1]
    assert palette_fit.STAGES["reaim"] == palette_fit.STAGES["draft"]


def many_colours(path):
    """A target of four colours: a cream ground, a deep red, an olive and a 4% blue."""
    image = np.zeros((100, 160, 3), np.uint8)
    image[:50], image[50:75], image[75:96], image[96:] = (
        (226, 219, 200),
        (110, 18, 18),
        (120, 110, 40),
        (40, 80, 140),
    )
    Image.fromarray(image).save(path)
    return path


def test_a_target_of_many_colours_is_banded_by_its_groups(tmp_path):
    picture = many_colours(tmp_path / "many.png")
    recipe = palette_recipe.make_recipe(
        tmp_path / "run", "dew_bloom", picture, map_kind="auto", accents=True, tint=None
    )
    groups = recipe["colour_groups"]
    assert recipe["many"] and len(groups) == 4 and sum(g["neutral"] for g in groups) == 1
    assert len(recipe["colours"]) == 8
    for kind in palette_recipe.BAND_KINDS:
        trial = palette_recipe.banded(recipe, kind)
        split = trial["sets"]["/tone/split"]
        assert len(trial["sets"]["/tone/ramps"]) == len(split["bands"]) == 4
        assert sorted(b["ramp"] for b in split["bands"]) == [0, 1, 2, 3]
        assert ("channel" in split) == (kind != "lightness")
        assert trial["sets"]["/tone/tint"] == palette_recipe.TINT_SPLIT
    # de_share lays the largest group (the cream ground) last, on the far ground.
    share = palette_recipe.banded(recipe, "de_share")["sets"]["/tone/split"]["bands"]
    assert groups[share[-1]["ramp"]]["neutral"] and share[0]["share"] < 0.05
    # The lightness bands go darkest first.
    lit = palette_recipe.banded(recipe, "lightness")["sets"]["/tone/split"]["bands"]
    assert [groups[b["ramp"]]["L"] for b in lit] == sorted(g["L"] for g in groups)


def test_the_first_targets_two_hues_bring_no_bands(tmp_path):
    picture = tmp_path / "blue_orange.png"
    image = np.zeros((90, 160, 3), np.uint8)
    bands = [(2, 35, 87), (37, 104, 187), (106, 25, 6), (188, 80, 3), (222, 149, 85)]
    for i, colour in enumerate(bands):
        image[18 * i : 18 * (i + 1)] = colour
    Image.fromarray(image).save(picture)
    recipe = palette_recipe.make_recipe(
        tmp_path / "two", "grain_fans", picture, map_kind="auto", accents=True, tint=None
    )
    assert not recipe["many"]
    assert palette_fit.band_trials(tmp_path, [], recipe, ["first"]) == (recipe, ["first"])
    # Cycled, the two hues take turns along the smooth count: four turns, eight bands.
    split = palette_recipe.cycled(recipe)["sets"]["/tone/split"]
    assert [b["ramp"] for b in split["bands"]] == [0, 1] * 4
    assert split["channel"] == {"field": {"kind": "smooth"}}
    assert abs(sum(b["share"] for b in split["bands"]) - 1) < 0.01
    # The tint is the split's unless one is given, as `banded`'s is.
    assert palette_recipe.cycled(recipe)["sets"]["/tone/tint"] == palette_recipe.TINT_SPLIT
    assert palette_recipe.cycled(recipe, 0.5)["sets"]["/tone/tint"] == 0.5
    # A grey target is one neutral group: nothing to band between.
    grey = tmp_path / "grey.png"
    ramp = np.linspace(10, 240, 160).astype(np.uint8)
    Image.fromarray(np.repeat(np.tile(ramp, (90, 1))[..., None], 3, axis=2)).save(grey)
    recipe = palette_recipe.make_recipe(
        tmp_path / "grey", "grain_fans", grey, map_kind="auto", accents=True, tint=None
    )
    assert len(recipe["colour_groups"]) == 1 and not recipe["many"]


def test_a_cycled_target_of_many_colours_turns_through_every_group(tmp_path):
    picture = many_colours(tmp_path / "many.png")
    recipe = palette_recipe.make_recipe(
        tmp_path / "run", "dew_bloom", picture, map_kind="auto", accents=True, tint=None
    )
    trial = palette_recipe.cycled(recipe)
    bands = trial["sets"]["/tone/split"]["bands"]
    assert [b["ramp"] for b in bands] == [0, 1, 2, 3] * 2
    assert len(trial["sets"]["/tone/ramps"]) == 4 and trial["split"] == "cycle"
    # Each group keeps its share of the target, spread over the turns.
    groups = recipe["colour_groups"]
    total = sum(g["share"] for g in groups)
    for i, group in enumerate(groups):
        drawn = sum(b["share"] for b in bands if b["ramp"] == i)
        assert abs(drawn - group["share"] / total) < 0.01


def test_a_target_of_one_hue_has_nothing_to_cycle(tmp_path):
    picture = tmp_path / "blue.png"
    image = np.zeros((90, 160, 3), np.uint8)
    for i, colour in enumerate([(2, 35, 87), (37, 104, 187), (120, 160, 220)]):
        image[30 * i : 30 * (i + 1)] = colour
    Image.fromarray(image).save(picture)
    recipe = palette_recipe.make_recipe(
        tmp_path / "one", "dew_bloom", picture, map_kind="auto", accents=True, tint=None
    )
    with pytest.raises(RuntimeError, match="one hue"):
        palette_recipe.cycled(recipe)


def test_banding_takes_the_closest_way_missing_colours_costing(tmp_path, monkeypatch):
    picture = many_colours(tmp_path / "many.png")
    recipe = palette_recipe.make_recipe(
        tmp_path / "run", "dew_bloom", picture, map_kind="auto", accents=True, tint=None
    )
    rows = [{"id": f"r{i}"} for i in range(3)]

    def drafts(score, missing):
        return [
            {"id": r["id"], "status": "ok", "match": {"score": score, "missing": missing}}
            for r in rows
        ]

    reads = {
        "bands_de_dark": drafts(5.0, ["#2a5090"]),  # 5 + 2: worse than unbanded 6.5
        "bands_de_light": drafts(6.0, []),
        "bands_de_share": drafts(6.2, []),
        "bands_lightness": drafts(4.0, ["#2a5090", "#787028"]),
    }
    monkeypatch.setattr(palette_fit, "draw", lambda f, r, rec, stage, log: reads[stage])
    chosen, read = palette_fit.band_trials(
        tmp_path, rows, recipe, drafts(6.5, []), log=lambda *_: None
    )
    assert chosen["split"] == "bands:de_light" and read == reads["bands_de_light"]
    assert chosen["bands_tried"] == {
        "none": 6.5,
        "de_dark": 7.0,
        "de_light": 6.0,
        "de_share": 6.2,
        "lightness": 8.0,
    }


def test_a_spiral_draft_stands_out_from_its_modes_texture():
    def runs(*reads):
        return [{"status": "ok", "match": {"spiral": p}} for p in reads]

    assert palette_spirals.spiral_cut([]) > 1.0  # nothing read: nothing called a spiral
    assert palette_spirals.spiral_cut(runs(0.05, 0.06, 0.07, 0.5)) == palette_spirals.DRAFT_SPIRAL
    # A curling mode reads high everywhere: the cut rises with its median.
    assert palette_spirals.spiral_cut(runs(0.4, 0.5, 0.6)) == pytest.approx(
        palette_spirals.SPIRAL_LIFT * 0.5
    )


def test_a_mode_missing_the_dark_end_is_reaimed_between_its_tone_and_the_targets():
    recipe = {"sets": {"/tone/median": 0.48, "/tone/p10": 0.28, "/tone/p90": 0.7}}
    document = {"style": {"tone": {"median": 0.12, "p10": 0.03}}}
    dark = [{"status": "ok", "match": {"ends": {"dark": 0.0}}}] * 3
    lit = [{"status": "ok", "match": {"ends": {"dark": 1.0}}}] * 3
    again = palette_recipe.reaimed(recipe, document, dark)
    assert again["sets"]["/tone/median"] == 0.24 and again["sets"]["/tone/p10"] == 0.092
    assert again["sets"]["/tone/p90"] == 0.7 and again["reaimed"]["median"] == 0.48
    assert recipe["sets"]["/tone/median"] == 0.48  # (the recipe given is left alone)
    assert palette_recipe.reaimed(recipe, document, lit) is None
    assert palette_recipe.reaimed(recipe, document, dark[:1] + lit) is None  # a third, not over
    # A step part way: a quarter of the log distance to the mode's own median.
    part = palette_recipe.reaimed(recipe, document, dark, step=0.5)
    assert part["sets"]["/tone/median"] == pytest.approx(0.48 * 0.25**0.25, abs=1e-3)
    assert palette_recipe.reaim_step({0.0: 0.0, 1.0: 5.0}) == pytest.approx(0.2)
    assert palette_recipe.reaim_step({0.0: 0.0, 1.0: 0.6}) == 1.0  # (even the mean stays short)
    # Bisected: between the nearest steps either side of a dark end of 1.
    assert palette_recipe.reaim_step({0.0: 0.0, 0.5: 0.5, 1.0: 5.0}) == pytest.approx(
        0.556, abs=1e-3
    )
    assert palette_recipe.reaim_step({0.0: 0.0, 0.5: 3.0, 1.0: 5.0}) == pytest.approx(
        1 / 6, abs=1e-3
    )
    brighter = {"style": {"tone": {"median": 0.6, "p10": 0.3}}}
    assert palette_recipe.reaimed(recipe, brighter, dark) is None
    assert palette_recipe.reaimed(recipe, {"style": {}}, dark) is None


def test_a_hue_left_short_in_most_drafts_brings_the_split(tmp_path):
    picture = tmp_path / "target.png"
    image = np.zeros((90, 160, 3), np.uint8)
    image[:60], image[60:] = (230, 120, 40), (30, 80, 220)  # orange over a third of blue
    Image.fromarray(image).save(picture)
    recipe = {
        "target": str(picture),
        "target_hues": 2,
        "split": None,
        "map": "recolour",
        "sets": {"/tone/tint": 0.7},
    }

    def drafts(*shares):
        return [
            {"status": "ok", "match": {"groups": [{"share": 1.0}, {"share": s}]}} for s in shares
        ]

    again = palette_recipe.resplit(recipe, drafts(0.2, 0.3, 1.0))
    assert again["split"] == palette_recipe.SPLIT_AUTO and again["resplit"]["short"] == 0.67
    assert again["sets"]["/tone/split"]["share"] < 0.5
    assert again["sets"]["/tone/tint"] == palette_recipe.TINT_SPLIT
    assert palette_recipe.resplit(recipe, drafts(0.2, 1.0, 1.0)) is None  # a third, not over
    assert palette_recipe.resplit({**recipe, "split": "de"}, drafts(0.2, 0.2)) is None
    assert palette_recipe.resplit({**recipe, "target_hues": 1}, drafts(0.2, 0.2)) is None
    assert palette_recipe.resplit({**recipe, "map": "picture"}, drafts(0.2, 0.2)) is None
    assert palette_recipe.resplit(recipe, drafts(0.2, 0.2), "near")["split"] == "near"


def test_the_reaim_search_bisects_toward_a_dark_end_of_one(tmp_path, monkeypatch):
    recipe = {"sets": {"/tone/median": 0.48, "/tone/p10": 0.28}}
    document = {"style": {"tone": {"median": 0.12, "p10": 0.03}}}
    first = [{"status": "ok", "match": {"ends": {"dark": 0.0}}}] * 3
    tried = []

    def draw(folder, rows, trial, stage, log):  # the dark end rises steeply toward the mean
        tried.append(trial["reaimed"]["step"])
        dark = {1.0: 5.0, 0.5: 0.5}[trial["reaimed"]["step"]]
        return [{"status": "ok", "match": {"ends": {"dark": dark}}}]

    monkeypatch.setattr(palette_fit, "draw", draw)
    again = palette_fit.reaim_search(tmp_path, [{}] * 12, recipe, document, first)
    assert tried == [1.0, 0.5] and again["reaimed"]["step"] == pytest.approx(0.556, abs=1e-3)
    assert again["reaimed"]["reads"] == {"0.0": 0.0, "0.5": 0.5, "1.0": 5.0}
    lit = [{"status": "ok", "match": {"ends": {"dark": 1.0}}}] * 3
    assert palette_fit.reaim_search(tmp_path, [], recipe, document, lit) is recipe
    # Two in five short (a re-aim is due) but a median already at the dark end: no probes.
    some = [{"status": "ok", "match": {"ends": {"dark": d}}} for d in (0, 0, 1, 1, 1)]
    assert palette_fit.reaim_search(tmp_path, [], recipe, document, some) is recipe


def test_a_draft_row_carries_the_runs_own_spiral_call(tmp_path, monkeypatch):
    """A reader of `drafts.jsonl` takes `spiral` off the row, never re-deriving the cut."""
    reads = [0.05, 0.06, 0.07, 0.5]
    monkeypatch.setattr(palette_spirals, "probe_pictures", lambda pictures, folder: reads)
    rows = [{"stage": "draft", "picture": f"{i}.png", "status": "ok", "match": {}} for i in "abcd"]
    rows.append({"stage": "draft", "status": "failed", "why": "x"})
    assert palette_spirals.spiral_drafts(tmp_path, rows)
    held = jsonl.read(tmp_path / "drafts.jsonl")
    assert [r.get("spiral") for r in held] == [False, False, False, True, None]
    assert [r["match"]["spiral"] for r in held[:4]] == reads


def test_sheets_lay_spirals_after_their_kind(tmp_path, monkeypatch):
    laid = {}
    monkeypatch.setattr(
        "fractal_wallpapers.style_sheet.contact_sheet",
        lambda pictures, path, **kw: laid.setdefault("names", kw["names"]),
    )
    ok = {"vivid": True, "ends": {"light": 1, "dark": 1, "ranged": True}, "presence": [1.0]}
    results = [
        {"id": i, "status": "ok", "stage": "draft", "picture": f"{i}.png", "match": m}
        for i, m in (
            ("a", {**ok, "score": 1.0, "foreign_share": 0.0, "spiral": 0.9}),
            ("b", {**ok, "score": 2.0, "foreign_share": 0.0, "spiral": 0.01}),
            ("c", {**ok, "score": 3.0, "foreign_share": 0.0, "spiral": 0.02}),
        )
    ]
    palette_fit.sheets(tmp_path, results)
    assert [n.split()[0] for n in laid["names"]] == ["b", "c", "a"]
    assert laid["names"][2].endswith("SPIRAL")
