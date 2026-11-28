"""Styles: every file reads, a spec carries the stack, and the engine draws one."""

from __future__ import annotations

import json

import pytest

from conftest import needs_engine
from fractal_wallpapers import cli, engine, styles

#: A location every style draws something of: a Julia set with a round interior.
LOCATION = {
    "family": {"kind": "julia", "degree": 2, "c": ["-0.123", "0.745"]},
    "viewport": {"center_re": "0", "center_im": "0", "width": "3.2"},
    "maxiter": 400,
    "render": {"resolution": [48, 30], "supersample": 1, "mode": "smooth", "colormap": "x"},
}


#: Knob ends whose tone the engine refuses, each a `docs/qa-findings.md` line: a ratchet,
#: so a fixed one must leave this list. `(style, knob, end)`.
#: soft_veils' Brightness, the last, writes p10 at value - 0.162 held at a `min` of 0 (116).
REFUSED_TONE_ENDS: set[tuple[str, str, str]] = set()


def tone_refusal(tone: dict | None) -> str | None:
    """The engine's tone refusal (`engine/src/style.rs`'s `validate`), or None."""
    if not tone:
        return None
    median, p10 = tone.get("median"), tone.get("p10")
    if not 0.0 < median < 1.0:
        return f"median {median} outside (0, 1)"
    if p10 is not None and not 0.0 <= p10 < median:
        return f"p10 {p10} outside [0, {median})"
    return None


def test_every_knob_end_writes_a_tone_the_engine_draws():
    """113's hunt: soft_veils' Brightness at its range's low end drew nothing (the engine
    refuses p10 < 0). Each style, its stack and every palette entry, each public knob at
    both ends: the tone the engine reads must pass its check."""
    refused = set()
    rows = {row.get("style"): row for row in styles.catalog_rows()}
    for name in styles.names():
        document = styles.load(name)
        knobs = (document.get("public") or {}).get("knobs") or []
        maps = [None, *(entry["colormap"] for entry in rows.get(name, {}).get("palettes", []))]
        for colormap in maps if knobs else []:
            base = styles.at_palette(document, colormap)
            for knob in knobs:
                for end, value in zip(("low", "high"), knob["range"], strict=True):
                    turned = styles.with_knobs(base, {knob["name"]: value})
                    if tone_refusal(turned["style"].get("tone")):
                        refused.add((name, knob["name"], end))
    assert refused == REFUSED_TONE_ENDS


def tunnel() -> dict:
    """A log-polar style with a whole-number `turns` knob: `yas` wrapped round a tunnel.

    No published mode draws log-polar since 107 deleted `teal_tunnel`, whose projection and
    knob these are; the engine and the module still carry the projection.
    """
    document = json.loads(json.dumps(styles.load("yas")))
    document["style"]["projection"] = {"log_polar": {"turns": 5, "center": [0.36, 0.45]}}
    turns = {
        "name": "turns",
        "label": "Arm count",
        "what": "how many times the plane wraps round the tunnel",
        "default": 5.0,
        "range": [3.0, 6.0],
        "set": ["/projection/log_polar/turns"],
    }
    document["public"] = {**(document.get("public") or {}), "knobs": [turns]}
    return document


@pytest.mark.parametrize("name", styles.names())
def test_every_style_file_reads_and_names_a_map_that_exists(name):
    document = styles.load(name)
    assert document["style"]["layers"], name
    assert (styles.colormap_dir() / f"{document['suggested_colormap']}.json").is_file()


def test_there_is_a_style():
    assert {"floating_on_dreams", "yas", "bronze_packing"} <= set(styles.names())


def test_the_tonal_check_holds_a_band_and_two_ceilings():
    reference = {"median": 0.36, "p10": 0.2, "p90": 0.6, "white": 0.01, "black": 0.01}
    assert styles.tone_misses(dict(reference), reference) == []
    paler = {**reference, "median": 0.40}
    assert [miss.split()[0] for miss in styles.tone_misses(paler, reference)] == ["median"]
    flooded = {**reference, "white": 0.07, "black": 0.0}
    assert [miss.split()[0] for miss in styles.tone_misses(flooded, reference)] == ["white"]
    hot = {**reference, "p90": 0.71}
    assert [miss.split()[0] for miss in styles.tone_misses(hot, reference)] == ["p90"]


def test_a_draft_too_small_to_check_is_marked_not_passed(tmp_path, capsys):
    from PIL import Image

    from fractal_wallpapers.cli import style_commands

    reference, small = tmp_path / "ref.png", tmp_path / "small.png"
    Image.new("RGB", (1600, 1000), (119, 119, 119)).save(reference)
    Image.new("RGB", (640, 400), (119, 119, 119)).save(small)
    args = cli.build_parser().parse_args(
        ["style", "tones", "yas", str(small), "--reference", str(reference)]
    )
    assert style_commands.check_tones(args) == 1
    out = capsys.readouterr().out
    assert "DRAFT" in out and "1280x800 ss2" in out


def test_the_tonal_check_reads_a_picture(tmp_path):
    from PIL import Image

    path = tmp_path / "grey.png"
    Image.new("RGB", (64, 40), (119, 119, 119)).save(path)
    stats = styles.tones(path, width=32)
    # sRGB 119 is CIE L* 50 to within a hair.
    assert abs(stats["median"] - 0.5) < 0.01 and stats["white"] == stats["black"] == 0.0


def test_the_cli_parses_a_tonal_check():
    args = cli.build_parser().parse_args(["style", "tones", "yas", "a.jpg", "b.jpg"])
    assert args.handler is cli.style
    assert args.what == "tones" and args.pictures == ["a.jpg", "b.jpg"]


def test_a_spec_carries_the_stack_and_drops_the_mode(tmp_path):
    document = styles.load("floating_on_dreams")
    spec = styles.spec_of(dict(LOCATION), document, tmp_path / "x.png", colormap="hsv")
    assert spec["style"] == document["style"]
    assert "mode" not in spec and "coloring" not in spec and "params" not in spec
    assert spec["colormap"] == "hsv"
    assert (
        styles.spec_of(dict(LOCATION), document, tmp_path / "x.png")["colormap"]
        == (document["suggested_colormap"])
    )


def test_a_sequential_map_is_folded_only_when_a_layer_repeats_it(tmp_path):
    document = styles.load("floating_on_dreams")
    assert not styles.is_cyclic("floating_on_dreams")
    once = styles.spec_of(dict(LOCATION), document, tmp_path / "x.png")
    assert "palette" not in once
    repeated = json.loads(json.dumps(document))
    repeated["style"]["layers"][0]["palette"] = {"cycles": 3.0}
    assert styles.spec_of(dict(LOCATION), repeated, tmp_path / "x.png")["palette"] == {
        "mirror": True
    }
    assert "palette" not in styles.spec_of(
        dict(LOCATION), repeated, tmp_path / "x.png", colormap="hsv"
    )


def test_a_location_lays_its_own_twist_and_ring_over_the_style_projection(tmp_path):
    document = tunnel()
    own = document["style"]["projection"]["log_polar"]
    row = {**LOCATION, "projection": {"log_polar": {"twist": 0.25, "ring": 4.0}}}
    spec = styles.spec_of(row, document, tmp_path / "x.png")
    merged = spec["style"]["projection"]["log_polar"]
    assert merged == {**own, "twist": 0.25, "ring": 4.0}
    assert document["style"]["projection"]["log_polar"] == own, "the style file is untouched"
    # A straight style draws straight wherever it is drawn.
    straight = styles.load("yas")
    assert "projection" not in styles.spec_of(row, straight, tmp_path / "x.png")["style"]


def test_a_location_record_keeps_its_projection():
    from fractal_wallpapers import locations

    row = {"schema": 1, **LOCATION, "projection": {"log_polar": {"twist": 0.1}}}
    assert locations.record(row)["projection"] == {"log_polar": {"twist": 0.1}}
    assert "projection" not in locations.record({"schema": 1, **LOCATION})


def test_an_unknown_style_is_refused():
    with pytest.raises(styles.StyleError, match="no style"):
        styles.load("not_a_style")


def test_a_sixteen_bit_grey_picture_reads_its_own_lightness(tmp_path):
    """Pillow's own conversion clipped a 16-bit grey picture to white."""
    from PIL import Image

    deep, shallow = tmp_path / "deep.png", tmp_path / "shallow.png"
    Image.new("I;16", (64, 40), 20000).save(deep)
    Image.new("L", (64, 40), round(20000 / 256)).save(shallow)
    assert styles.tones(deep)["median"] == pytest.approx(styles.tones(shallow)["median"])


def test_an_unreadable_reference_is_refused_not_raised(tmp_path, capsys):
    from fractal_wallpapers.cli import style_commands

    broken = tmp_path / "ref.png"
    broken.write_text("not a picture", encoding="utf-8")
    args = cli.build_parser().parse_args(["style", "tones", "yas", "--reference", str(broken)])
    assert style_commands.check_tones(args) == 1
    assert "cannot read the reference" in capsys.readouterr().out


def test_a_draft_knob_of_the_wrong_shape_is_refused_not_raised():
    """A hand-written knob lacking `set`, or with a three-number range, once raised a
    traceback from `--knob` and `style knobs`."""
    document = json.loads(json.dumps(styles.load("lit_petals")))
    knob = document["public"]["knobs"][0]
    for broken in ({k: v for k, v in knob.items() if k != "set"}, {**knob, "range": [0, 1, 2]}):
        document["public"]["knobs"][0] = broken
        with pytest.raises(styles.StyleError):
            styles.with_knobs(document, {knob["name"]: knob["default"]})
        assert styles.check_public(document)


def test_a_merged_style_s_knobs_are_listed_in_step_under_its_old_name(capsys):
    # An alias reads as its mode at the entry that was it; an entry whose values move a
    # knob's member is a palette, not a mode out of step with its own knobs.
    # glossy_spirals' golden_petals entry moves its `shadow` and `relief` knobs' members.
    assert styles.alias_of("golden_petals") == ("glossy_spirals", "golden_petals")
    assert cli.main(["style", "knobs", "golden_petals"]) == 0
    assert "OUT OF STEP" not in capsys.readouterr().out


def test_a_missing_manifest_is_a_refusal(tmp_path):
    from fractal_wallpapers import locations

    with pytest.raises(locations.LocationError, match="cannot read the manifest"):
        locations.read(tmp_path / "typo.jsonl")


def test_a_manifest_rows_name_is_one_file_name():
    from fractal_wallpapers.cli.style_commands import file_name

    assert file_name("00_a b/c:d_Lilac Vellum.png") == "00_a b_c_d_Lilac Vellum.png"


def test_a_draft_that_does_not_read_is_refused_not_raised(tmp_path):
    """A broken draft once came back as a JSON traceback from `style show` and `render`."""
    garbled = tmp_path / "garbled.json"
    garbled.write_text("{not json", encoding="utf-8")
    with pytest.raises(styles.StyleError, match="does not read"):
        styles.load(str(garbled))
    listed = tmp_path / "listed.json"
    listed.write_text("[]", encoding="utf-8")
    with pytest.raises(styles.StyleError, match="not a style file"):
        styles.load(str(listed))
    with pytest.raises(styles.StyleError, match="no draft style file"):
        styles.load(str(tmp_path / "missing.json"))


def test_a_knob_asked_for_wins_over_the_records_own_projection(tmp_path):
    """A keep's record carrying `turns` once silenced the mode's `turns` knob."""
    document = tunnel()
    row = {**LOCATION, "projection": {"log_polar": {"turns": 8, "twist": 0.1}}}
    plain = styles.spec_of(row, document, tmp_path / "x.png")
    assert plain["style"]["projection"]["log_polar"]["turns"] == 8
    turned = styles.spec_of(row, document, tmp_path / "x.png", knobs={"turns": 3})
    assert turned["style"]["projection"]["log_polar"]["turns"] == 3
    assert turned["style"]["projection"]["log_polar"]["twist"] == 0.1


def test_a_merged_name_holds_its_tones_to_its_own_reference():
    """A palette entry was fitted to its own picture: `style tones crisis_smooth` once read
    `smooth_bands`' reference instead."""
    rows = styles.catalog_rows()
    merged = [
        (row, entry)
        for row in rows
        for entry in row.get("palettes", [])
        if entry.get("was") and entry.get("reference")
    ]
    assert merged, "the catalog holds a merged entry with its own reference"
    for _row, entry in merged:
        document = styles.load(entry["was"])
        assert document["reference"]["image"] == entry["reference"], entry["was"]
    mode = styles.load(merged[0][0]["style"])
    assert mode["reference"]["image"] == merged[0][0]["reference"]


@pytest.mark.parametrize("name", styles.names())
def test_no_public_knob_turns_only_what_a_flat_light_ignores(name):
    """A knob writing only a light's `period` or `bands` where its `rings` is 0 moves no
    pixel: there the normal is the slope alone (`lit_petals`' `petal_depth`, dropped)."""
    document = styles.load(name)
    lights = [layer.get("light") for layer in document["style"]["layers"]]
    for knob in (document.get("public") or {}).get("knobs") or []:
        pointers = [pointer for pointer, _, _ in styles.knob_targets(knob)]
        places = [place for p in pointers for place in styles.targets(document["style"], p)]
        dead = bool(places) and all(
            key in ("period", "bands")
            and any(node is light for light in lights)
            and node.get("rings", 0.7) == 0
            for node, key in places
        )
        assert not dead, (name, knob["name"])


def test_the_cli_parses_a_style_render():
    args = cli.build_parser().parse_args(
        ["style", "render", "floating_on_dreams", "--location", "x.json", "--colormap", "hsv"]
    )
    assert args.handler is cli.style
    # No size given reads as none: the draw fills the default, or a --from-key cell's own.
    assert args.what == "render" and args.resolution is None and args.supersample is None


@needs_engine
@pytest.mark.parametrize("name", styles.names())
def test_the_engine_draws_a_style_and_reports_it(tmp_path, name):
    document = styles.load(name)
    output = tmp_path / "style.png"
    report = engine.render_report(styles.spec_of(dict(LOCATION), document, output))
    assert output.is_file()
    assert report["style"]["name"] == name
    assert "coloring" not in report
    assert 0.0 < report["interior_fraction"] < 1.0


@needs_engine
def test_the_engine_refuses_a_style_beside_a_mode(tmp_path):
    document = styles.load("floating_on_dreams")
    spec = styles.spec_of(dict(LOCATION), document, tmp_path / "x.png")
    spec["mode"] = "smooth"
    with pytest.raises(RuntimeError, match="give it alone"):
        engine.render_report(spec)
    del spec["mode"]
    spec["palette"] = {"cycles": 2.0}
    with pytest.raises(RuntimeError, match="each palette"):
        engine.render_report(spec)


def test_set_writes_members_and_adds_a_missing_last_one():
    """108's try-again driver edited stacks by hand; `style render --set` does it."""
    stack = {"tone": {"median": 0.3}, "layers": [{"channel": {}}, {"channel": {"x": 1}}]}
    changes = styles.parse_sets(["/tone/median=0.4", "/layers/*/channel/transform=log"])
    assert changes == [("/tone/median", 0.4), ("/layers/*/channel/transform", "log")]
    out = styles.with_sets(stack, changes)
    assert out["tone"]["median"] == 0.4
    assert [layer["channel"]["transform"] for layer in out["layers"]] == ["log", "log"]
    assert stack["tone"]["median"] == 0.3, "the stack given is left whole"
    for bad in (["median=1"], ["/tone"]):
        with pytest.raises(styles.StyleError, match="--set"):
            styles.parse_sets(bad)
    with pytest.raises(styles.StyleError, match="names nothing"):
        styles.with_sets(stack, [("/nowhere/at/all", 1)])


def test_a_set_wins_over_the_records_projection(tmp_path):
    """The review of 120: a set laid before the projection lost to the record's member."""
    document = {"style": {"name": "s", "projection": {"log_polar": {"twist": 0.0}}, "layers": []}}
    document["suggested_colormap"] = "magma"
    row = {**dict(LOCATION), "projection": {"log_polar": {"twist": 0.21}}}
    plain = styles.spec_of(row, document, tmp_path / "a.png")
    assert plain["style"]["projection"]["log_polar"]["twist"] == 0.21
    moved = styles.spec_of(
        row, document, tmp_path / "a.png", sets=[("/projection/log_polar/twist", 0.3)]
    )
    assert moved["style"]["projection"]["log_polar"]["twist"] == 0.3


def test_from_key_draws_the_cells_own_map_file_and_stack(tmp_path):
    import argparse

    from fractal_wallpapers import locations, style_picker
    from fractal_wallpapers.cli import style_commands

    (tmp_path / "scout.json").write_text(json.dumps({"kind": "cyclic"}), encoding="utf-8")
    stack = {**styles.load("yas")["style"], "projection": {"log_polar": {"turns": 7}}}
    location = {**{k: v for k, v in LOCATION.items() if k != "render"}, "maxiter": 300}
    cell = {
        "key": "k",
        "style": "yas",
        "location": {**location, "projection": {"log_polar": {"turns": 4}}},
        "colormap": "scout",
        "colormap_file": str(tmp_path / "scout.json"),
        "resolution": [32, 20],
        "supersample": 1,
        "stack": stack,
    }
    (tmp_path / "p").mkdir()
    (tmp_path / "p" / "renders.jsonl").write_text(json.dumps(cell) + "\n", encoding="utf-8")
    args = argparse.Namespace(
        from_key=f"{(tmp_path / 'p').as_posix()}/k",
        name=None,
        colormap=None,
        colormap_folder=None,
        resolution=None,
        supersample=None,
    )
    document, (row,), _ = style_commands.render_inputs(args, styles, style_picker, locations)
    assert (args.colormap, args.colormap_folder) == ("scout", tmp_path)
    assert args.resolution == [32, 20] and args.supersample == 1
    row["render"] = {**row["render"], "resolution": [32, 20], "supersample": 1}
    spec = styles.spec_of(row, document, tmp_path / "a.png", args.colormap, folder=tmp_path)
    # the drawn stack's turns (a knob's, say) stand: the record's projection is in it already
    assert spec["style"]["projection"]["log_polar"]["turns"] == 7
    assert spec["colormap_dir"] == str(tmp_path)


def test_a_stepped_knob_is_a_warning_not_a_problem():
    """108 dropped a `finest` knob on the mosaic's `smallest` that drew two pictures."""
    knob = {"label": "", "what": "", "default": 0.004, "set": ["/post/0/smallest"]}
    document = {
        "style": {"post": [{"kind": "mosaic", "smallest": 0.004}], "arms": 3},
        "public": {
            "knobs": [
                {**knob, "name": "finest", "range": [0.002, 0.004]},
                {**knob, "name": "wide", "range": [0.001, 0.008], "default": 0.004},
                {**knob, "name": "arms", "range": [3, 4], "default": 3, "set": ["/arms"]},
            ]
        },
    }
    warnings = []
    assert styles.check_public(document, warnings) == []
    assert [w.split("'")[1] for w in warnings] == ["finest", "arms"]
    assert "about 2 pictures" in warnings[0]


def test_a_colormap_path_reads_that_file(tmp_path):
    from fractal_wallpapers.cli import style_commands

    assert style_commands.colormap_from("magma") == ("magma", None)
    assert style_commands.colormap_from(None) == (None, None)
    path = tmp_path / "scout_teal.json"
    path.write_text(json.dumps({"kind": "cyclic"}), encoding="utf-8")
    assert style_commands.colormap_from(str(path)) == ("scout_teal", tmp_path)
    assert styles.is_cyclic("scout_teal", tmp_path)
    with pytest.raises(styles.StyleError, match="no colormap file"):
        style_commands.colormap_from(str(tmp_path / "gone.json"))
    # the engine refuses a file that calls itself another name: asked before any render
    (tmp_path / "copy.json").write_text(json.dumps({"name": "magma"}), encoding="utf-8")
    with pytest.raises(styles.StyleError, match="names itself 'magma'"):
        style_commands.colormap_from(str(tmp_path / "copy.json"))
