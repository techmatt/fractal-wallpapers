"""`style sweep`: the checker's picture checks, its plan, and one small engine run."""

from __future__ import annotations

import pytest

from fractal_wallpapers import cli, engine, style_sweep, styles


def picture(path, colour, size=(40, 25), half=None):
    """A flat picture, its right half another colour when `half` is given."""
    from PIL import Image

    image = Image.new("RGB", size, colour)
    if half is not None:
        image.paste(Image.new("RGB", (size[0] // 2, size[1]), half), (size[0] // 2, 0))
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path)
    return path


def test_a_flat_frame_a_wash_and_a_void_are_flagged(tmp_path):
    assert style_sweep.flags_of(style_sweep.look(picture(tmp_path / "g.png", (90, 90, 90)))) == [
        "flat"
    ]
    assert "washed" in style_sweep.flags_of(
        style_sweep.look(picture(tmp_path / "w.png", (255,) * 3))
    )
    assert "drowned" in style_sweep.flags_of(
        style_sweep.look(picture(tmp_path / "b.png", (0,) * 3))
    )
    split = picture(tmp_path / "s.png", (20, 40, 90), half=(230, 200, 120))
    assert style_sweep.flags_of(style_sweep.look(split)) == []


def test_two_pictures_compare_by_their_pixels(tmp_path):
    a = picture(tmp_path / "a.png", (10, 20, 30))
    assert style_sweep.difference(a, picture(tmp_path / "b.png", (10, 20, 30))) == 0.0
    assert style_sweep.difference(a, picture(tmp_path / "c.png", (10, 20, 31))) > 0.0
    assert style_sweep.difference(a, picture(tmp_path / "d.png", (10, 20, 30), (8, 8))) == 1.0


def test_a_knob_whose_ends_match_is_dead_and_a_slow_end_is_named(tmp_path):
    low = picture(tmp_path / "low.png", (10, 20, 30), half=(200, 100, 50))
    high = picture(tmp_path / "high.png", (10, 20, 30), half=(200, 100, 50))
    other = picture(tmp_path / "other.png", (10, 20, 30), half=(200, 100, 51))
    todo = [
        {"style": "s", "variant": "seat0", "knobs": {}, "against": None},
        {"style": "s", "variant": "k_low", "knobs": {"k": 0}, "against": None},
        {"style": "s", "variant": "k_high", "knobs": {"k": 1}, "against": "k_low"},
        {"style": "s", "variant": "palette1_x", "knobs": {}, "against": "seat0"},
    ]
    rows = [
        {"style": "s", "variant": "seat0", "picture": str(other), "flags": [], "per_msample": 1},
        {"style": "s", "variant": "k_low", "picture": str(low), "flags": [], "per_msample": 1},
        {"style": "s", "variant": "k_high", "picture": str(high), "flags": [], "per_msample": 1},
        {
            "style": "s",
            "variant": "palette1_x",
            "picture": str(other),
            "flags": [],
            "per_msample": 20,
        },
    ]
    # A second seat costs what its location costs: judged only against its own seat-mates.
    todo.append({"style": "s", "variant": "seat1", "knobs": {}, "against": None})
    rows.append(
        {"style": "s", "variant": "seat1", "picture": str(other), "flags": [], "per_msample": 90}
    )
    rows[-1]["location"] = "deep_phoenix"
    style_sweep.compare(rows, todo)
    assert rows[2]["flags"] == ["dead_knob"]
    assert rows[3]["flags"] == ["same_palette", "slow"]
    assert rows[0]["flags"] == [] and rows[1]["flags"] == []
    assert rows[4]["flags"] == []


def test_a_knob_dead_at_the_first_seat_is_tried_at_the_others(tmp_path, monkeypatch):
    """113's hunt: a hole's knobs read dead at a showcase seat with no interior. The flag
    goes when the ends part at another seat, and stays when they match at every one."""
    same = picture(tmp_path / "same.png", (10, 20, 30))

    def drawn(item, out, resolution, supersample, tones=False):
        moves = (item["location"] == "holes" and item["knobs"].get("rim") == 1) or (
            item["location"] == "glowing" and item["knobs"].get("glow") == 1
        )
        path = picture(tmp_path / f"{item['variant']}.png", (10, 20, 31)) if moves else same
        return {
            "style": item["style"],
            "variant": item["variant"],
            "picture": str(path),
            "flags": [],
        }

    monkeypatch.setattr(style_sweep, "draw", drawn)
    todo = [
        {"style": "s", "variant": "seat0", "location": "bare", "colormap": None, "knobs": {}},
        {"style": "s", "variant": "seat1", "location": "holes", "colormap": None, "knobs": {}},
    ]
    for knob in ("rim", "glow", "dead"):
        todo += [
            {
                "style": "s",
                "variant": f"knob_{knob}_low",
                "location": "bare",
                "colormap": None,
                "knobs": {knob: 0},
                "against": None,
            },
            {
                "style": "s",
                "variant": f"knob_{knob}_high",
                "location": "bare",
                "colormap": None,
                "knobs": {knob: 1},
                "against": f"knob_{knob}_low",
            },
        ]
    for item in todo:
        item.setdefault("against", None)
    rows = [{**drawn(item, tmp_path, None, 1), "per_msample": 1} for item in todo]
    style_sweep.compare(rows, todo)
    assert all(rows[index]["flags"] == ["dead_knob"] for index in (3, 5, 7))
    # The kept places beyond the sweep's seats, those already drawn skipped.
    places = [{"location": where, "colormap": None} for where in ("bare", "holes", "glowing")]
    style_sweep.retry_dead(rows, todo, tmp_path, None, 1, log=None, kept=lambda style: places)
    assert rows[3]["flags"] == [] and rows[3]["moved_at"] == "seat1"
    assert rows[5]["flags"] == [] and rows[5]["moved_at"] == "kept2"
    assert rows[7]["flags"] == ["dead_knob"], "dead at every seat stays dead"
    assert [row["variant"] for row in rows[len(todo) :]] == [
        "knob_rim_low_seat1",
        "knob_rim_high_seat1",
        "knob_glow_low_seat1",
        "knob_glow_high_seat1",
        "knob_glow_low_kept2",
        "knob_glow_high_kept2",
        "knob_dead_low_seat1",
        "knob_dead_high_seat1",
        "knob_dead_low_kept2",
        "knob_dead_high_kept2",
    ]


def test_a_tone_miss_is_flagged_only_at_a_checked_width(tmp_path):
    reference = picture(tmp_path / "ref.png", (120, 120, 120))
    document = {"reference": {"folder": str(tmp_path), "image": reference.name}}
    same = picture(tmp_path / "same.png", (120, 120, 120), size=(1280, 800))
    pale = picture(tmp_path / "pale.png", (220, 220, 220), size=(1280, 800))
    small = picture(tmp_path / "small.png", (220, 220, 220), size=(320, 200))
    assert style_sweep.tone_flags(same, document)[1] == []
    numbers, flags = style_sweep.tone_flags(pale, document)
    assert flags == ["tone_miss"] and numbers["tone_misses"]
    numbers, flags = style_sweep.tone_flags(small, document)
    assert flags == [] and numbers["tone_misses"] and not numbers["tone_checked"]
    gone = {"reference": {"folder": str(tmp_path), "image": "gone.png"}}
    assert style_sweep.tone_flags(pale, gone) == ({}, [])


def test_the_plan_draws_seats_both_knob_ends_and_every_palette_entry():
    name = "lit_petals"
    document = styles.load(name)
    todo = style_sweep.plan([name], 2, [])
    variants = [item["variant"] for item in todo]
    knobs = (document.get("public") or {}).get("knobs") or []
    assert knobs, "a published mode with knobs"
    for knob in knobs:
        assert f"knob_{knob['name']}_low" in variants and f"knob_{knob['name']}_high" in variants
    row = next(r for r in styles.catalog_rows() if r["style"] == name)
    assert sum(v.startswith("palette") for v in variants) == len(row["palettes"])
    assert all(item["location"] for item in todo)


def test_a_style_s_seats_are_distinct_places_though_its_first_keeps_share_one():
    # A round-two lever is often kept where round one was: light_shafts' two keeps after its
    # two showcase cells (whose ids sort first) share a seat, so four keeps are three seats,
    # not one place drawn twice.
    for name, asked, count in (("starburst_veils", 2, 2), ("light_shafts", 4, 3)):
        seats = style_sweep.seats_of(name, [], asked)
        places = {(s["location"]["name"], s["location"]["viewport"]["width"]) for s in seats}
        assert len(places) == len(seats) == count, (name, places)


def test_a_style_with_no_keeps_draws_gallery_seats():
    seats = style_sweep.seats_of("no_such_style_keeps", [{"name": "g0"}, {"name": "g1"}], 1)
    assert seats == [{"location": {"name": "g0"}, "colormap": None}]


def test_a_gallery_sweep_draws_every_seat_and_a_seatless_style_is_skipped():
    gallery = [{"name": "g0"}, {"name": "g1"}, {"name": "g2"}]
    todo = style_sweep.plan(["yas"], 3, gallery, from_gallery=True)
    seats = [item for item in todo if item["variant"].startswith("seat")]
    assert [item["location"]["name"] for item in seats] == ["g0", "g1", "g2"]
    # A style with no keeps on a box with no published gallery has nowhere to be drawn.
    assert style_sweep.plan(["ember_plume"], 2, []) == []


def test_the_cli_parses_a_sweep_and_scout_refuses_a_count_below_one(capsys):
    from fractal_wallpapers.cli import style_commands

    args = cli.build_parser().parse_args(["style", "sweep", "yas", "--out", "x"])
    assert args.what == "sweep" and args.names == ["yas"] and args.resolution == [320, 200]
    scout = cli.build_parser().parse_args(["style", "scout", "--out", "x.jsonl", "--n", "-3"])
    assert style_commands.scout_style(scout) == 1
    assert "at least 1" in capsys.readouterr().out


@pytest.mark.slow
@pytest.mark.skipif(not engine.is_built(), reason="the engine is not built")
def test_a_sweep_draws_checks_and_lays_out_one_style(tmp_path):
    rows = style_sweep.sweep(
        tmp_path, ["yas"], seats=1, resolution=(48, 30), supersample=1, log=None
    )
    assert rows and all("failed" not in row["flags"] for row in rows)
    assert (tmp_path / "sweep.jsonl").is_file()
    assert (tmp_path / "sheets" / "yas.jpg").is_file()
