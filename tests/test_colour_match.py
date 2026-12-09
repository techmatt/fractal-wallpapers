"""The target-colour score and the maps drawn toward a target (`colour_match.py`)."""

from __future__ import annotations

import json
import math

import numpy as np
from PIL import Image

from fractal_wallpapers import colour_match
from fractal_wallpapers.cli import main


def ramp_picture(path, colours, size=(240, 135)):
    """A picture of horizontal bands, one per colour, each an equal share of the frame."""
    rows = np.array_split(np.arange(size[1]), len(colours))
    image = np.zeros((size[1], size[0], 3), np.uint8)
    for band, colour in zip(rows, colours, strict=True):
        image[band] = colour
    Image.fromarray(image).save(path)
    return path


EMBER = [(126, 24, 25), (225, 79, 44), (250, 169, 78), (253, 221, 176)]


def test_a_picture_matches_itself_and_a_foreign_one_does_not(tmp_path):
    target = ramp_picture(tmp_path / "target.png", EMBER)
    same = colour_match.match(target, target)
    assert same["score"] < 0.5 and same["foreign_share"] == 0.0
    blue = ramp_picture(tmp_path / "blue.png", [(20, 40, 160), (60, 110, 230)])
    away = colour_match.match(blue, target)
    assert away["foreign_share"] == 1.0
    assert away["score"] > 20 * max(same["score"], 0.1)


def test_a_map_from_a_picture_climbs_in_lightness_through_its_colours(tmp_path):
    target = ramp_picture(tmp_path / "target.png", EMBER)
    document = colour_match.map_from_picture(target, "ember", stops=8)
    assert document["name"] == "ember" and document["kind"] == "sequential"
    lab = colour_match.lab_of(np.array([s[1] for s in document["stops"]]))
    assert np.all(np.diff(lab[:, 0]) >= -0.5)
    assert {tuple(s[1]) for s in document["stops"]} <= {*EMBER}
    assert colour_match.write_map(document, tmp_path / "maps").name == "ember.json"


def test_a_correction_moves_a_greyed_render_back_toward_the_target(tmp_path):
    target = ramp_picture(tmp_path / "target.png", EMBER)
    source = colour_match.map_from_picture(target, "ember", stops=8)
    # A render of that map whose lights greyed every colour by half its chroma.
    lab = colour_match.lab_of(np.array(EMBER, dtype=float))
    grey = colour_match.srgb8_of(np.c_[lab[:, 0], lab[:, 1:] * 0.5])
    render = ramp_picture(tmp_path / "render.png", [tuple(c) for c in grey])
    moved = colour_match.corrected_map(source, [render], target, "ember_fit", gain=1.0)
    chroma = [
        np.hypot(*colour_match.lab_of(np.array(d["stops"][3][1], float))[1:])
        for d in (source, moved)
    ]
    assert chroma[1] > chroma[0] * 1.2
    assert moved["name"] == "ember_fit" and len(moved["stops"]) == len(source["stops"])


def test_out_of_gamut_colours_keep_their_lightness():
    rgb = colour_match.srgb8_of(np.array([[55.0, 120.0, 70.0]]))
    assert np.all((rgb >= 0) & (rgb <= 255))
    assert abs(colour_match.lab_of(rgb)[0, 0] - 55.0) < 1.5


BLUE_ORANGE = [(2, 35, 87), (37, 104, 187), (106, 25, 6), (188, 80, 3), (222, 149, 85)]


def test_a_two_hue_target_has_two_groups_and_a_one_hue_render_loses_one(tmp_path):
    target = ramp_picture(tmp_path / "target.png", BLUE_ORANGE)
    groups = colour_match.hue_groups(colour_match.picture_lab(target))
    assert len(groups) == 2 and groups[0]["share"] >= groups[1]["share"]
    assert (
        len(
            colour_match.hue_groups(
                colour_match.picture_lab(ramp_picture(tmp_path / "ember.png", EMBER))
            )
        )
        == 1
    )
    assert colour_match.group_presence(target, target) == [1.0, 1.0]
    orange = ramp_picture(tmp_path / "orange.png", BLUE_ORANGE[2:])
    assert min(colour_match.group_presence(orange, target)) < 0.05


def test_a_dulled_hue_fails_the_group_score_and_the_target_passes(tmp_path):
    target = ramp_picture(tmp_path / "target.png", BLUE_ORANGE)
    same = colour_match.group_scores(target, target)
    assert [g["chroma"] for g in same] == [1.0, 1.0] and colour_match.vivid(same)
    # The same picture with every orange's chroma halved, lightness and hue kept.
    lab = colour_match.lab_of(np.array(BLUE_ORANGE, float))
    dull = [
        colour_match.srgb8_of(np.array([c[0], c[1] / 2, c[2] / 2]) if c[2] > 0 else c) for c in lab
    ]
    dulled = ramp_picture(tmp_path / "dull.png", [tuple(int(v) for v in c) for c in dull])
    scores = colour_match.group_scores(dulled, target)
    orange = 0 if colour_match.hue_groups(colour_match.picture_lab(target))[0]["hue"] > 0 else 1
    assert scores[orange]["chroma"] < 0.6 and not colour_match.vivid(scores)
    assert scores[1 - orange]["chroma"] > 0.95


def test_a_picture_short_of_the_targets_light_end_reads_no_light(tmp_path):
    shades = [(10, 10, 10), (60, 50, 40), (120, 100, 80), (180, 150, 120), (240, 225, 210)]
    target = ramp_picture(tmp_path / "target.png", shades)
    assert colour_match.ends(target, target) == {"light": 1.0, "dark": 1.0, "ranged": True}
    # The same frame with its lightest band dimmed to the next: no cream, the darks kept.
    dim = ramp_picture(tmp_path / "dim.png", shades[:4] + [(180, 150, 120)])
    short = colour_match.ends(dim, target)
    assert short["light"] < colour_match.ENDS and short["dark"] >= 0.99
    assert short["ranged"] is False


def test_tone_ramps_hold_each_hues_own_chroma_by_lightness(tmp_path):
    target = ramp_picture(tmp_path / "target.png", BLUE_ORANGE)
    ramps = colour_match.tone_ramps(target)
    assert len(ramps) == 2
    for ramp in ramps:
        lightness = [p[0] for p in ramp]
        assert lightness == sorted(lightness) and lightness[0] > 0 and lightness[-1] < 1
    # The orange's ramp carries the pure orange's own OKLab chroma, not a blend's.
    orange = colour_match.oklab_of(np.array([188, 80, 3], float))
    chroma = max(np.hypot(p[1], p[2]) for ramp in ramps for p in ramp)
    assert abs(chroma - np.hypot(orange[1], orange[2])) < 0.01


def test_a_recoloured_map_keeps_each_stops_lightness_and_matches_hues(tmp_path):
    target = ramp_picture(tmp_path / "target.png", BLUE_ORANGE)
    # Teal and orange, as grain_fans' own map alternates them.
    own = {
        "name": "teal_orange",
        "stops": [
            [0.0, [30, 110, 120]],
            [0.3, [150, 220, 225]],
            [0.6, [240, 150, 50]],
            [1.0, [110, 45, 10]],
        ],
    }
    moved = colour_match.recoloured_map(own, target, "fit")
    before = colour_match.lab_of(np.array([s[1] for s in own["stops"]], float))
    after = colour_match.lab_of(np.array([s[1] for s in moved["stops"]], float))
    assert np.all(np.abs(before[:, 0] - after[:, 0]) < 3)
    hue = np.degrees(np.arctan2(after[:, 2], after[:, 1]))
    assert np.all(hue[:2] < -40) and np.all((hue[2:] > 20) & (hue[2:] < 90))
    assert moved["name"] == "fit" and [s[0] for s in moved["stops"]] == [0.0, 0.3, 0.6, 1.0]


def test_a_two_hue_correction_moves_each_stop_within_its_own_hue(tmp_path):
    target = ramp_picture(tmp_path / "target.png", BLUE_ORANGE)
    lab = colour_match.lab_of(np.array(BLUE_ORANGE, dtype=float))
    grey = colour_match.srgb8_of(np.c_[lab[:, 0], lab[:, 1:] * 0.5])
    render = ramp_picture(tmp_path / "render.png", [tuple(c) for c in grey])
    source = {"name": "m", "stops": [[i / 4, [int(v) for v in c]] for i, c in enumerate(grey)]}
    moved = colour_match.corrected_map(source, [render], target, "m_fit", gain=1.0)
    before = colour_match.lab_of(np.array([s[1] for s in source["stops"]], float))
    after = colour_match.lab_of(np.array([s[1] for s in moved["stops"]], float))
    chroma = np.hypot(after[:, 1], after[:, 2]) / np.hypot(before[:, 1], before[:, 2])
    assert np.all(chroma > 1.2), chroma
    hue = np.degrees(np.arctan2(after[:, 2], after[:, 1]))
    assert np.all(hue[:2] < -40) and np.all((hue[2:] > 20) & (hue[2:] < 90)), hue


def test_fixed_paints_take_the_targets_colour_at_their_own_lightness(tmp_path):
    target = ramp_picture(tmp_path / "target.png", [(4, 81, 34), (53, 127, 81), (168, 219, 203)])
    stack = {
        "interior": {"rgb": "#0a0610"},
        "layers": [{"color": {"palette": 0.5}}, {"light": {"highlight": {"rgb": "#ffe6f6"}}}],
    }
    sets = dict(colour_match.recoloured_paints(stack, target))
    assert set(sets) == {"/interior", "/layers/1/light/highlight"}
    for pointer, old in (("/interior", "#0a0610"), ("/layers/1/light/highlight", "#ffe6f6")):
        new = sets[pointer]["rgb"]
        rgb = [[int(h[i : i + 2], 16) for i in (1, 3, 5)] for h in (old, new)]
        lab = colour_match.lab_of(np.array(rgb, float))
        assert abs(lab[0, 0] - lab[1, 0]) < 4, pointer
        assert lab[1, 1] <= 0.5, f"{pointer} turned green: {new}"
    assert colour_match.recoloured_paints({"layers": [{"color": {"palette": 0.1}}]}, target) == []


def test_style_match_scores_and_writes_maps(tmp_path, capsys):
    target = ramp_picture(tmp_path / "target.png", EMBER)
    assert main(["style", "match", str(target), str(target)]) == 0
    assert "tone median" in capsys.readouterr().out
    folder = tmp_path / "maps"
    assert main(["style", "match", str(target), "--write-map", str(folder), "--name", "m"]) == 0
    written = json.loads((folder / "m.json").read_text(encoding="utf-8"))
    assert written["schema"] == 1 and len(written["stops"]) == 32
    # A correction writes a map, so asking for one without a folder refuses.
    assert main(["style", "match", str(target), str(target), "--correct", "m.json"]) == 1


# A cream ground (neutral), tans and a saturated gold of one hue, and a 4% slate accent.
MANY = [(236, 232, 230)] * 9 + [(197, 172, 138)] * 5 + [(216, 170, 25)] * 4 + [(112, 112, 150)]


def test_colour_groups_hold_neutrals_accents_and_a_vivid_hue_apart(tmp_path):
    target = ramp_picture(tmp_path / "many.png", MANY, size=(240, 190))
    lab = colour_match.picture_lab(target)
    groups = colour_match.colour_groups(lab)
    assert [g["neutral"] for g in groups].count(True) == 1
    gold = [g for g in groups if not g["neutral"] and 60 < g["hue"] < 100]
    # The tan and the gold share a hue and split by chroma, each taking its own range.
    assert len(gold) == 2 and {bool(g["chroma_range"][1]) for g in gold} == {True, False}
    assert any(not g["neutral"] and g["share"] < 0.1 for g in groups)  # the slate accent
    index = colour_match.colour_index(colour_match.lab_of(np.array([(216, 170, 25)])), groups)
    assert groups[int(index[0])]["chroma"] > 40
    # A ramp per group, the vivid gold's at its own full chroma (never capped).
    ramps = colour_match.group_ramps(target, groups)
    assert len(ramps) == len(groups) and all(len(r) >= 1 for r in ramps)
    vivid = next(i for i, g in enumerate(groups) if g.get("chroma_range", [0, 0])[1] is None)
    gold_ok = colour_match.oklab_of(np.array([(216, 170, 25)]))[0]
    top = max(math.hypot(p[1], p[2]) for p in ramps[vivid])
    assert abs(top - math.hypot(gold_ok[1], gold_ok[2])) < 0.01
    # A vivid group's points sit at `VIVID_QUANTILE` of their chroma, above the median.
    spread = np.array([[0.6, 0.0, c] for c in np.linspace(0.05, 0.15, 101)])
    assert colour_match._ramp_point(spread)[2] == 0.1
    assert colour_match._ramp_point(spread, colour_match.VIVID_QUANTILE)[2] == 0.125
    # A picture's colours cover their own eight; a grey one misses the gold.
    colours = colour_match.palette_colours(target)
    assert not colour_match.missing_colours(colour_match.colour_cover(target, colours), colours)
    grey = ramp_picture(tmp_path / "grey.png", [(128, 128, 128), (236, 232, 230)])
    assert colour_match.missing_colours(colour_match.colour_cover(grey, colours), colours)
    cover, near = colour_match.colour_reads(grey, colours)
    missing = colour_match.missing_colours(cover, colours, near)
    assert missing and colour_match.lacking(missing, colours) >= colour_match.MISSING_SHARE
    # A colour drawn thin but close (a few pixels within `NEAR_DE`) is not missing.
    thin = [1.0 if c["hex"] != missing[0] else 0.1 for c in colours]
    close = [
        max(colour_match.NEAR_SHARE, colour_match.NEAR_FRACTION * c["share"])
        if c["hex"] == missing[0]
        else 0.0
        for c in colours
    ]
    assert missing[0] not in colour_match.missing_colours(thin, colours, close)
    assert missing[0] in colour_match.missing_colours(thin, colours, [0.0] * len(colours))
    # ...though a large colour needs its own share's `NEAR_FRACTION` close to be kept.
    big = [{"hex": "#000000", "share": 0.4, "lab": [0.0, 0.0, 0.0]}]
    assert colour_match.missing_colours([0.12], big, [0.015]) == ["#000000"]
    assert colour_match.lacking(["#000000"], big) >= colour_match.MISSING_SHARE
    assert not colour_match.missing_colours([0.12], big, [0.05])
    # A one-hue target is one group, as `hue_groups` reads it.
    ember = colour_match.colour_groups(
        colour_match.picture_lab(ramp_picture(tmp_path / "ember.png", EMBER))
    )
    assert len(ember) == len(
        colour_match.hue_groups(colour_match.picture_lab(tmp_path / "ember.png"))
    )
