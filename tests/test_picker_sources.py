"""`style keep-rates`: a blind picker's keep rates by source, row and spiral band."""

import json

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
