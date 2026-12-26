"""The ghost variants experiment's arithmetic: candidate offsets, specs, picker."""

from __future__ import annotations

import cmath
import json

import pytest

from fractal_wallpapers import cli
from fractal_wallpapers import ghost_variants as gv


def test_an_offset_sits_r_frame_widths_from_the_base_c():
    base = gv.SEED
    for r, turn in ((0.2, 0.0), (1.0, 0.25), (0.5, 0.6)):
        o = gv.offset(base, r, turn)
        moved = complex(*map(float, o["c"])) - gv.c_of(base)
        assert abs(moved) == pytest.approx(r * gv.width_of(base), rel=1e-9)
        assert cmath.phase(moved) % (2 * cmath.pi) == pytest.approx(
            (turn % 1.0) * 2 * cmath.pi, abs=1e-9
        )


def test_the_ring_and_its_refinement():
    coarse = gv.ring(gv.SEED)
    assert len(coarse) == len(gv.RADII) * gv.ANGLES
    finer = gv.refine(gv.SEED, coarse[:2])
    per = len(gv.REFINE_RADII) * len(gv.REFINE_TURNS) - 1
    assert len(finer) == 2 * per
    # The centre of each refinement is the candidate itself, never drawn twice.
    assert coarse[0]["c"] not in [f["c"] for f in finer[:per]]
    assert all(0.0 <= f["turn"] < 1.0 for f in finer)


def test_epsilon_is_about_a_feature_not_small():
    # Matt's ruling (177): the ghosts' offsets are about a feature's size.
    assert min(gv.RADII) >= 0.03 and max(gv.RADII) >= 1.0


def test_the_base_spec_is_smooth_through_its_own_palette(tmp_path):
    spec = gv.base_spec(gv.SEED, (64, 40), 2, tmp_path / "b.png")
    assert spec["mode"] == "smooth" and spec["colormap"] == "visionary-spires-25"
    assert spec["palette"] == {"phase": 0.46006}
    assert spec["resolution"] == [64, 40] and spec["supersample"] == 2
    assert "maxiter" not in spec
    assert gv.base_spec({**gv.SEED, "maxiter": 900}, (8, 5), 1, tmp_path)["maxiter"] == 900


def test_an_unknown_base_or_style_is_refused(tmp_path):
    with pytest.raises(gv.GhostsError):
        gv.bases(["seed", "g_nothing_here"])
    with pytest.raises(gv.GhostsError):
        gv.draw(gv.SEED, [], tmp_path, (8, 5), 1, styles=["blur"])


def test_the_command_prints_a_refusal_as_one_line(tmp_path, monkeypatch, capsys):
    """A misspelt base refuses before `screen` makes its folder; an empty folder has no
    record to pick from."""
    monkeypatch.setattr(gv, "gallery_julias", dict)
    out = tmp_path / "out"
    for step in ("screen", "run"):
        assert cli.main(["ghosts", step, "--base", "typo", "--out", str(out)]) == 1
        assert capsys.readouterr().out.startswith("not a base: typo")
    assert not out.exists()
    assert cli.main(["ghosts", "picker", str(tmp_path), "--name", "p"]) == 1
    assert capsys.readouterr().out.startswith("no ")


def test_the_offsets_read_in_widths_and_degrees():
    picks = [{"r": 0.2, "turn": 0.9375}, {"r": 1.25, "turn": 0.0}]
    assert gv.offsets_label(picks) == "0.20w@338°, 1.25w@0°"


def test_the_picker_is_one_unchosen_row_per_picture_labelled_in_full(tmp_path):
    row = {
        "key": "seed__edges__2",
        "picture": "seed__edges__2.png",
        "base": {"name": "seed"},
        "style": "edges",
        "count": 2,
        "offsets": "0.20w@338°, 0.20w@0°",
    }
    gv.append([row, {**row, "key": "seed__dim__1", "style": "dim", "count": 1}], tmp_path)
    document = gv.manifest(tmp_path, "ghosts_test", "t", "", keys=["seed__edges__2"])
    assert [r["id"] for r in document["rows"]] == ["seed__edges__2"]
    only = document["rows"][0]
    assert only["kind"] == "many" and "default" not in only
    assert all(part in only["label"] for part in ("seed", "2 ghosts", "edges", "0.20w@338°"))
    with pytest.raises(gv.GhostsError):
        gv.manifest(tmp_path, "ghosts_test", "t", "", keys=["seed__glow__3"])
    json.dumps(document)
