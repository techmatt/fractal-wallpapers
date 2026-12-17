"""The epsilon variant composites experiment's arithmetic: axes, steps, pairings, picker."""

from __future__ import annotations

import json

import pytest

from fractal_wallpapers import variant_composites as vc

JULIA = {
    "name": "j",
    "plane": "dynamical",
    "degree": 2.0,
    "c": [-0.8, 0.15],
    "center": [0.0, 0.0],
    "width": 3.0,
    "maxiter": 500,
    "colormap": "m",
}
MANDEL = {**JULIA, "name": "m", "plane": "parameter", "c": [0.0, 0.0]}


def test_a_centred_axis_holds_the_location_in_the_middle():
    drawn = vc.variants(JULIA, "c_along", 0.01, [0.0, 1.0])
    assert len(drawn) == vc.COUNT
    assert drawn[vc.COUNT // 2]["c"] == JULIA["c"]
    assert drawn[0]["c"] == pytest.approx([-0.8, 0.13])


def test_z0_runs_one_way_because_an_even_degree_mirrors_it():
    drawn = vc.variants(MANDEL, "z0", 0.1, [1.0, 0.0])
    assert [r["z0"][0] for r in drawn] == pytest.approx([0.0, 0.1, 0.2, 0.3, 0.4])


def test_degree_moves_the_exponent_and_nothing_else():
    drawn = vc.variants(MANDEL, "degree", 0.001, None)
    assert [r["degree"] for r in drawn] == pytest.approx([1.998, 1.999, 2.0, 2.001, 2.002])
    assert all(set(r) == {"plane", "c", "degree"} for r in drawn)


def test_along_is_across_turned_a_quarter():
    assert vc.direction(JULIA, "c_along", [0.6, 0.8]) == [-0.8, 0.6]
    assert vc.direction(JULIA, "c_across", [0.6, 0.8]) == [0.6, 0.8]
    assert vc.direction(MANDEL, "degree") is None


def test_the_skips_are_never_drawn_and_interior_goes_when_asked():
    drawn = vc.pairings()
    assert not set(vc.SKIPS) & set(drawn)
    assert len(drawn) == len(vc.MODES) * len(vc.OPERATORS) - len(vc.SKIPS)
    assert all(op != "interior" for _, op in vc.pairings(interior=False))
    for mode, operator in drawn:
        assert mode in vc.PARAMETERS[operator]


def test_an_unknown_axis_is_refused():
    with pytest.raises(vc.VariantsError):
        vc.variants(JULIA, "warp", 0.1, [1.0, 0.0])


def test_the_picker_is_one_unchosen_row_per_picture(tmp_path):
    rows = [
        {
            "key": key,
            "picture": f"{key}.png",
            "location": {"name": "j"},
            "axis": "memory",
            "operator": "winner",
            "mode": "smooth",
            "epsilon": 0.0123,
            "setting": "loose",
        }
        for key in ("b", "a")
    ]
    vc.append(rows, tmp_path)
    document = vc.manifest(tmp_path, "epsilon_test", "t", "")
    assert [row["id"] for row in document["rows"]] == ["a", "b"]
    for row in document["rows"]:
        assert row["kind"] == "many" and "default" not in row
        assert "memory" in row["label"] and "winner" in row["label"] and "0.0123" in row["label"]
    json.dumps(document)
