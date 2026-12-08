"""The target-palette driver's plan and recipe (`palette_fit.py`, `style fit`); its drawing
is the engine's and is read by eye, so only the parts that decide are tested here."""

from __future__ import annotations

import json

import numpy as np
from PIL import Image

from fractal_wallpapers import palette_fit


def place(family, re, im, width):
    return {
        "family": family,
        "viewport": {"center_re": str(re), "center_im": str(im), "width": str(width)},
        "maxiter": 1000,
    }


MANDEL = {"kind": "mandelbrot"}


def test_same_place_is_one_family_within_a_frame():
    a = place(MANDEL, -0.75, 0.1, 0.01)
    assert palette_fit.same_place(a, place(MANDEL, -0.755, 0.1, 0.001))
    assert not palette_fit.same_place(a, place(MANDEL, -0.70, 0.1, 0.01))
    assert not palette_fit.same_place(
        a, place({"kind": "multibrot", "degree": 3}, -0.75, 0.1, 0.01)
    )


def test_a_location_is_read_from_a_row_or_its_location():
    loc = place(MANDEL, 0, 0, 1)
    assert palette_fit.location_of(loc) is loc
    assert palette_fit.location_of({"id": "x", "location": loc}) is loc
    assert palette_fit.location_of({"picture": "p.png"}) is None


def test_a_plan_never_repeats_an_avoided_place_or_itself(tmp_path, monkeypatch):
    seats = [
        {**place(MANDEL, -1.0 + 0.1 * i, 0.0, 0.01), "source": f"record s k{i}"} for i in range(12)
    ]
    monkeypatch.setattr(palette_fit, "published_seats", lambda: seats)
    monkeypatch.setattr(palette_fit, "keep_seats", lambda mode: [])
    avoid = tmp_path / "renders.jsonl"
    avoid.write_text(
        "\n".join(json.dumps({"location": seats[i] | {"schema": 1}}) for i in (0, 1, 2)) + "\n",
        encoding="utf-8",
    )
    (tmp_path / "run").mkdir()
    rows = palette_fit.plan(tmp_path / "run", "m", 9, 7, [avoid], prefix="run")
    used = {r["location"]["viewport"]["center_re"] for r in rows}
    assert len(rows) == 9 and len(used) == 9
    assert not used & {s["viewport"]["center_re"] for s in seats[:3]}
    assert all(r["seed"] and r["id"].startswith("run__") for r in rows)
    # A plan already there is filled, not replaced, so a copied plan pairs two runs.
    again = palette_fit.plan(tmp_path / "run", "m", 9, 7, [avoid], prefix="run")
    assert again == rows


def test_a_recipe_takes_the_targets_tone_and_recolours_fixed_paints(tmp_path):
    picture = tmp_path / "target.png"
    image = np.zeros((90, 160, 3), np.uint8)
    image[:30], image[30:60], image[60:] = (4, 81, 34), (53, 127, 81), (168, 219, 203)
    Image.fromarray(image).save(picture)
    recipe = palette_fit.make_recipe(
        tmp_path / "run", "dew_bloom", picture, map_kind="recolour", accents=True, tint=0.45
    )
    assert (tmp_path / "run" / "maps" / f"{recipe['colormap']}.json").is_file()
    assert {"/tone/median", "/tone/p10", "/tone/tint", "/interior"} <= set(recipe["sets"])
    plain = palette_fit.make_recipe(
        tmp_path / "plain", "dew_bloom", picture, map_kind="auto", accents=False, tint=0.0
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
    two = palette_fit.make_recipe(
        tmp_path / "two", "grain_fans", picture, map_kind="auto", accents=True, tint=0.7
    )
    assert two["map"] == "recolour" and two["sets"]["/tone/tint_hues"] is True
    # dew_bloom's is one hue: 134's ramp, and no hue-keeping tint.
    one = palette_fit.make_recipe(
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
    two = palette_fit.make_recipe(
        tmp_path / "two", "grain_fans", picture, map_kind="auto", accents=True, tint=None
    )
    assert two["sets"]["/tone/tint"] == palette_fit.TINT_HUES
    assert two["sets"]["/tone/chroma"] == palette_fit.CHROMA
    assert len(two["sets"]["/tone/ramps"]) == 2
    # A one-hue target's recipe is 135's: no ramps, no chroma pass, the plain tint.
    single = tmp_path / "ember.png"
    image[:] = (188, 80, 3)
    image[:45] = (106, 25, 6)
    Image.fromarray(image).save(single)
    one = palette_fit.make_recipe(
        tmp_path / "one", "dew_bloom", single, map_kind="auto", accents=True, tint=None
    )
    assert one["sets"]["/tone/tint"] == palette_fit.TINT
    assert "/tone/chroma" not in one["sets"] and "/tone/ramps" not in one["sets"]
