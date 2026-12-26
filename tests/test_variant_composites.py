"""The epsilon variant composites experiment's arithmetic: axes, steps, tuning, picker."""

from __future__ import annotations

import json

import pytest

from fractal_wallpapers import cli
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


def test_a_centred_axis_holds_the_base_in_the_middle():
    drawn = vc.variants(JULIA, "c_along", 0.01, [0.0, 1.0])
    assert len(drawn) == vc.COUNT
    assert drawn[vc.base_index("c_along")]["c"] == JULIA["c"]
    assert drawn[0]["c"] == pytest.approx([-0.8, 0.13])


def test_z0_runs_one_way_from_the_base_because_an_even_degree_mirrors_it():
    drawn = vc.variants(MANDEL, "z0", 0.1, [1.0, 0.0])
    assert drawn[0]["z0"] == [0.0, 0.0]
    assert vc.base_index("z0") == 0


def test_z0_steps_so_its_first_iterate_moves_evenly():
    """`z0` enters as `z0^d`: its steps go as `k^(1/d)` so `z0^d` moves `k·eps^d`."""
    for degree in (2.0, 3.0, 5.0):
        drawn = vc.variants({**MANDEL, "degree": degree}, "z0", 0.1, [1.0, 0.0])
        first = [r["z0"][0] ** degree for r in drawn]
        assert first == pytest.approx([k * 0.1**degree for k in range(vc.COUNT)])
    assert vc.reach("c_across", 3, 2.0) == 3


def test_degree_moves_the_exponent_and_nothing_else():
    drawn = vc.variants(MANDEL, "degree", 0.001, None)
    assert [r["degree"] for r in drawn] == pytest.approx([1.998, 1.999, 2.0, 2.001, 2.002])
    assert all(set(r) == {"plane", "c", "degree"} for r in drawn)


def test_along_is_across_turned_a_quarter():
    assert vc.direction(JULIA, "c_along", [0.6, 0.8]) == [-0.8, 0.6]
    assert vc.direction(JULIA, "c_across", [0.6, 0.8]) == [0.6, 0.8]
    assert vc.direction(MANDEL, "degree") is None


def test_each_plane_draws_only_the_axes_it_can_move():
    # `c` is the parameter plane's pixel and `z0` the dynamical plane's.
    assert "z0" not in vc.PLANE_AXES["dynamical"]
    assert not {"c_across", "c_along"} & set(vc.PLANE_AXES["parameter"])
    for plane, axes in vc.AXES.items():
        assert set(axes) <= set(vc.PLANE_AXES[plane])


def test_an_unknown_axis_is_refused():
    with pytest.raises(vc.VariantsError):
        vc.variants(JULIA, "warp", 0.1, [1.0, 0.0])


def test_a_misspelt_operator_ink_or_axis_is_refused_not_dropped(tmp_path):
    for operators, inks in ((["interferance"], None), (None, ["darkn"])):
        with pytest.raises(vc.VariantsError):
            vc.every_pair(operators, inks)
    with pytest.raises(vc.VariantsError):
        vc.matrix([], tmp_path, axes=["z00"])


def test_the_command_prints_a_refusal_as_one_line(tmp_path, capsys):
    out = str(tmp_path / "out")
    assert cli.main(["variants", "matrix", "--axis", "z00", "--out", out]) == 1
    assert "z00" in capsys.readouterr().out
    assert cli.main(["variants", "picker", str(tmp_path), "--name", "p"]) == 1
    assert capsys.readouterr().out.startswith("no ")


def test_the_settings_stay_small():
    # Matt's round-two ruling: roughly 2-5% of samples change between neighbours, and
    # one step past the range at most.
    assert all(0.02 <= target <= 0.05 for target in vc.SETTINGS.values())
    assert all(0.05 < target <= 0.1 for target in vc.ABOVE.values())


def test_the_crossing_is_the_first_bracket():
    assert vc.crossing([1, 2, 3, 4], [0.01, 0.03, 0.02, 0.06], 0.025) == (0, 1)
    assert vc.crossing([1, 2, 3], [0.01, 0.015, 0.018], 0.05) is None


def test_tune_reads_between_the_rungs(monkeypatch):
    # A change that grows as log eps: the tuned eps lands where it crosses the target.
    def ladder(loc, axis, way, epsilons):
        return [max(0.0, 0.01 * (13 + __import__("math").log10(e))) for e in epsilons]

    monkeypatch.setattr(vc, "ladder", ladder)
    eps, reading, reached = vc.tune(MANDEL, "memory", [1.0, 0.0], 0.05)
    assert reached
    assert reading == pytest.approx(0.05)
    assert eps == pytest.approx(10.0**-8, rel=1e-6)


def test_every_output_names_its_base_palette_and_detail_its_ink():
    loc = {**JULIA, "colormap_dir": "maps/x"}
    plain = vc.output(loc, None, "", "p.jpg")
    assert plain["operator"] == "base" and plain["colormap"] == "m"
    for operator, ink in vc.every_pair():
        out = vc.output(loc, operator, ink, "o.jpg")
        assert out["ink"] == vc.INKS[ink]["ink"]
        assert out["operator"] == vc.OPERATORS[operator][0]
        assert out["base_cycles"] == plain["base_cycles"]


def test_the_picker_is_one_unchosen_row_per_picture_bases_first(tmp_path):
    composite = {
        "location": {"name": "j"},
        "axis": "memory",
        "operator": "stack",
        "ink": "lighten",
        "output": {"mode": "smooth"},
        "epsilon": 0.0123,
        "setting": "fine",
    }
    rows = [
        {**composite, "key": "j__memory__fine__stack__lighten", "picture": "b.png"},
        {"key": "j__base", "picture": "j__base.png", "location": {"name": "j"}},
        {"key": "k__base", "picture": "k__base.png", "location": {"name": "k"}},
    ]
    vc.append(rows, tmp_path)
    document = vc.manifest(tmp_path, "epsilon_test", "t", "")
    assert [row["id"] for row in document["rows"]] == ["j__base", rows[0]["key"]]
    for row in document["rows"]:
        assert row["kind"] == "many" and "default" not in row
    label = document["rows"][1]["label"]
    assert all(part in label for part in ("memory", "stack", "lighten", "0.0123"))
    assert "plain base" in document["rows"][0]["label"]
    assert "softer" not in label
    assert "softer than its base" in vc.label({**rows[0], "crisp": False})
    json.dumps(document)
