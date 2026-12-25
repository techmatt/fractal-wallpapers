"""`style keep-rates`: a blind picker's keep rates by source, row and spiral band."""

import json

import pytest

from fractal_wallpapers import picker_sources
from fractal_wallpapers.cli import main

SOURCES = {
    "name": "sources_test",
    "tiles": [
        {"row": "a", "key": "k1", "sources": ["eye", "learned"], "spiral": 0.02},
        {"row": "a", "key": "k2", "sources": ["random"], "spiral": 0.5},
        {"row": "a", "key": "k3", "sources": ["eye"], "spiral": 0.15},
        {"row": "b", "key": "k4", "sources": ["random"], "spiral": 0.05},
    ],
}
CHOICES = {
    "name": "sources_test",
    "rows": [{"id": "a", "keys": ["k1", "k2", "target"]}, {"id": "b", "keys": []}],
}


def test_a_tile_two_sources_chose_counts_for_both():
    counts = picker_sources.tally(CHOICES, SOURCES)
    assert counts["source"][("eye", "a")] == [1, 2]
    assert counts["source"][("learned", "a")] == [1, 1]
    assert counts["source"][("random", "a")] == [1, 1]
    assert counts["source"][("random", "b")] == [0, 1]
    assert counts["band"][("spiral", "a")] == [1, 1]
    assert counts["band"][("mixed", "a")] == [0, 1]
    assert counts["source_band"][("random", "low")] == [0, 1]


def test_the_command_prints_rates_from_a_choices_file(tmp_path, capsys):
    choices, sources = tmp_path / "c.json", tmp_path / "s.json"
    choices.write_text(json.dumps(CHOICES), encoding="utf-8")
    sources.write_text(json.dumps(SOURCES), encoding="utf-8")
    assert main(["style", "keep-rates", str(choices), str(sources)]) == 0
    out = capsys.readouterr().out
    assert "source by row" in out and "1/2  50%" in out
    assert "spiral band by row" in out and "source by spiral band" in out
    assert "'a/target'" in out  # (a kept key no tile names is listed, never counted)
    assert "do not list" not in out


def test_the_exact_test_sums_each_rows_own_law():
    """One row is Fisher's exact test (4 of 4 against 0 of 4: 2/70); two rows multiply."""
    row = [("a", True, False, True)] * 4 + [("a", False, True, False)] * 4
    assert picker_sources.stratified_exact(row) == ([4, 4], [0, 4], pytest.approx(2 / 70))
    both = row + [("b", *tile[1:]) for tile in row]
    assert picker_sources.stratified_exact(both)[2] == pytest.approx(2 / 70**2)
    # a tile both chose, or a row only one side drew in, moves nothing
    idle = [*row, ("a", True, True, True), ("c", True, False, True)]
    assert picker_sources.stratified_exact(idle)[2] == pytest.approx(2 / 70)


def test_the_command_prints_the_exact_test_when_asked(tmp_path, capsys):
    choices, sources = tmp_path / "c.json", tmp_path / "s.json"
    choices.write_text(json.dumps(CHOICES), encoding="utf-8")
    sources.write_text(json.dumps(SOURCES), encoding="utf-8")
    assert main(["style", "keep-rates", str(choices), str(sources), "--exact"]) == 0
    out = capsys.readouterr().out
    assert "eye, the rest" in out and "learned, random" in out and "p = " in out


def test_rows_listed_twice_keep_both_keys():
    rows = [{"id": "a", "keys": ["k1"]}, {"id": "a", "keys": ["k2"]}]
    assert picker_sources.kept_keys({"rows": rows}) == {"a": {"k1", "k2"}}


def test_the_command_names_a_missing_row(tmp_path, capsys):
    choices, sources = tmp_path / "c.json", tmp_path / "s.json"
    choices.write_text(json.dumps({"rows": [{"id": "a", "keys": ["k1"]}]}), encoding="utf-8")
    sources.write_text(json.dumps(SOURCES), encoding="utf-8")
    assert main(["style", "keep-rates", str(choices), str(sources)]) == 0
    assert "do not list, read as nothing kept: ['b']" in capsys.readouterr().out


def test_a_named_band_wins_over_the_probe():
    tiles = [{"row": "a", "key": "k1", "sources": ["eye"], "spiral": 0.9, "spiral_band": "none"}]
    counts = picker_sources.tally(CHOICES, {"tiles": tiles})
    assert counts["band"] == {("none", "a"): [1, 1]}


def test_bands_follow_the_probe_reading():
    assert [picker_sources.spiral_band(p) for p in (None, 0.0, 0.1, 0.29, 0.3)] == [
        "unread",
        "low",
        "mixed",
        "mixed",
        "spiral",
    ]


GROUPS = {
    "name": "groups_test",
    "tiles": [
        {"row": "a", "key": "k1", "group": "gold"},
        {"row": "a", "key": "k2", "group": "gold"},
        {"row": "a", "key": "k3", "group": "teal"},
        {"row": "b", "key": "k4", "group": "gold"},
        {"row": "c", "key": "k5", "group": "gold"},
    ],
}


def test_keep_clashes_names_only_a_group_kept_twice_in_one_row(tmp_path, capsys):
    choices = {
        "name": "groups_test",
        "rows": [
            {"id": "a", "keys": ["k1", "k2", "k3"]},
            {"id": "b", "keys": ["k4"]},
            {"id": "c", "keys": ["k5"]},
        ],
    }
    assert picker_sources.clashes(choices, GROUPS) == {"a": {"gold": ["k1", "k2"]}}
    paths = tmp_path / "c.json", tmp_path / "g.json"
    for path, body in zip(paths, (choices, GROUPS), strict=True):
        path.write_text(json.dumps(body), encoding="utf-8")
    assert main(["style", "keep-clashes", *map(str, paths)]) == 0
    assert "  a: gold: k1, k2" in capsys.readouterr().out
    choices["rows"][0]["keys"] = ["k1", "k3"]
    paths[0].write_text(json.dumps(choices), encoding="utf-8")
    assert main(["style", "keep-clashes", *map(str, paths)]) == 0
    assert "4 kept: no row keeps two of one group" in capsys.readouterr().out
    choices["rows"][1]["keys"] = ["k4", "other"]
    paths[0].write_text(json.dumps(choices), encoding="utf-8")
    assert main(["style", "keep-clashes", *map(str, paths)]) == 0
    assert "with no group (unchecked): ['b/other']" in capsys.readouterr().out
