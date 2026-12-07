"""The target-colour score and the maps drawn toward a target (`colour_match.py`)."""

from __future__ import annotations

import json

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
