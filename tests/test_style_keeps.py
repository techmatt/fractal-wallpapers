"""`style keep`: a picker's keeps recorded, copied, merged and redrawn when gone."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from fractal_wallpapers import engine, style_keeps, styles

LOCATION = {
    "schema": 1,
    "name": "m2_somewhere",
    "family": {"kind": "mandelbrot", "degree": 2},
    "viewport": {"center_re": "-0.5", "center_im": "0", "width": "3"},
    "maxiter": 500,
}


def picker(tmp_path: Path, name: str, keys: dict[str, list[str]], note: str = "") -> Path:
    """A picker on disk: manifest, images, renders sidecar and a saved choices file."""
    folder = tmp_path / name
    (folder / "shortlist").mkdir(parents=True)
    options = []
    renders = []
    for key in ("00_m2_somewhere", "01_m2_somewhere__hsv"):
        image = f"shortlist/{key}.jpg"
        (folder / image).write_bytes(key.encode())
        options.append({"key": key, "image": image, "label": key})
        renders.append(
            {
                "key": key,
                "location": LOCATION,
                "style": "yas",
                "colormap": "hsv" if key.endswith("hsv") else "yas",
                "resolution": [64, 40],
                "supersample": 1,
            }
        )
    # A baseline row reusing the shortlist's first picture under another key.
    options_base = [{"key": "style_00", "image": "shortlist/00_m2_somewhere.jpg"}]
    renders.append({**renders[0], "key": "style_00"})
    manifest = {
        "name": name,
        "rows": [
            {"id": "shortlist", "kind": "many", "options": options},
            {"id": "baseline", "kind": "many", "options": options_base},
        ],
    }
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with (folder / "renders.jsonl").open("w", encoding="utf-8", newline="\n") as handle:
        for row in renders:
            handle.write(json.dumps(row) + "\n")
    choices = {
        "name": name,
        "rows": [{"id": rid, "keys": kept, "note": note} for rid, kept in keys.items()],
    }
    path = tmp_path / f"{name}.choices.json"
    path.write_text(json.dumps(choices), encoding="utf-8")
    return path


@pytest.fixture
def places(tmp_path, monkeypatch):
    reference = tmp_path / "ref.jpg"
    reference.write_bytes(b"ref")
    monkeypatch.setattr(styles, "reference_path", lambda document: reference)
    return {"folder": tmp_path / "keeps", "record": tmp_path / "yas.keeps.json"}


def run(choices: Path, places: dict) -> dict:
    return style_keeps.keep(
        "yas",
        choices,
        manifest_path=choices.parent / choices.name.replace(".choices.json", "") / "manifest.json",
        folder=places["folder"],
        record=places["record"],
    )


def test_a_round_records_and_copies_each_kept_picture_once(tmp_path, places):
    choices = picker(
        tmp_path,
        "style_x_r1",
        {"shortlist": ["00_m2_somewhere"], "baseline": ["style_00"]},
        note="the good one",
    )
    done = run(choices, places)
    record = json.loads(places["record"].read_text(encoding="utf-8"))
    assert done["kept"] == 1 and done["copied"] == 1
    (entry,) = record["keeps"]
    assert entry["picked"] == [
        {"row": "shortlist", "key": "00_m2_somewhere"},
        {"row": "baseline", "key": "style_00"},
    ]
    assert entry["note"] == "the good one"
    assert entry["render"]["location"] == LOCATION
    assert entry["render"]["stack"] in record["stacks"]
    assert (places["folder"] / entry["image"]).read_bytes() == b"00_m2_somewhere"
    assert (places["folder"] / "ref.jpg").read_bytes() == b"ref"
    assert "source" not in entry


def test_a_later_round_adds_and_never_drops(tmp_path, places):
    run(picker(tmp_path, "style_x_r1", {"shortlist": ["00_m2_somewhere"]}), places)
    run(picker(tmp_path, "style_x_r2", {"shortlist": ["01_m2_somewhere__hsv"]}), places)
    record = json.loads(places["record"].read_text(encoding="utf-8"))
    assert [entry["id"] for entry in record["keeps"]] == [
        "style_x_r1/shortlist/00_m2_somewhere",
        "style_x_r2/shortlist/01_m2_somewhere__hsv",
    ]


def test_a_gone_picture_is_drawn_again_from_its_record(tmp_path, places, monkeypatch):
    choices = picker(tmp_path, "style_x_r1", {"shortlist": ["01_m2_somewhere__hsv"]})
    (tmp_path / "style_x_r1" / "shortlist" / "01_m2_somewhere__hsv.jpg").unlink()
    specs = []

    def fake(spec):
        specs.append(spec)
        Path(spec["output"]).write_bytes(b"drawn")
        return {}

    monkeypatch.setattr(engine, "render_report", fake)
    done = run(choices, places)
    assert done["drawn"] == 1
    (spec,) = specs
    assert spec["colormap"] == "hsv" and spec["resolution"] == [64, 40]
    assert spec["style"]["name"] == "yas"


def test_a_kept_key_without_a_render_row_refuses(tmp_path, places):
    choices = picker(tmp_path, "style_x_r1", {"shortlist": ["00_m2_somewhere"]})
    (tmp_path / "style_x_r1" / "renders.jsonl").write_text("", encoding="utf-8")
    with pytest.raises(style_keeps.KeepError, match="no render row"):
        run(choices, places)


def test_a_group_pickers_keeps_go_to_the_style_each_row_names():
    choices = {
        "name": "style_group_r1",
        "rows": [
            {"id": "yas/locations", "keys": ["a"]},
            {"id": "ember_rose/locations", "keys": ["b"]},
            {"id": "formulations", "keys": ["c"]},
        ],
    }
    rows = style_keeps.rows_of(choices, "yas")["rows"]
    assert [row["id"] for row in rows] == ["yas/locations", "formulations"]
    assert len(choices["rows"]) == 3, "the caller's choices are left whole"


def test_a_kept_tile_goes_to_the_mode_that_drew_it_whatever_row_it_sits_in():
    """060 split a choices file by hand to save a molten_flow baseline tile kept in a
    stirred_ink row as a molten_flow keep; the render row now decides."""
    choices = {
        "name": "style_ink_r1",
        "rows": [
            {"id": "ink/formulations", "keys": ["own", "draft", "molten", "smooth"]},
            {"id": "pools/formulations", "keys": ["pool", "molten_2"]},
            {"id": "locations", "keys": ["loc", "lobes"]},
        ],
    }
    renders = {
        "own": {"style": "ink"},
        "draft": {"style": "ink__no_core"},
        "molten": {"style": "molten_flow"},
        "smooth": {"mode": "smooth"},
        "pool": {"style": "pools"},
        "molten_2": {"style": "old_molten"},
        "loc": {"style": "ink"},
        "lobes": {"style": "glossy_lobes"},
    }
    modes = {
        "ink": "ink",
        "pools": "pools",
        "molten_flow": "molten_flow",
        "old_molten": "molten_flow",
        "glossy_lobes": "glossy_lobes",
    }

    def keys(name):
        rows = style_keeps.rows_of(choices, name, renders, modes)["rows"]
        return {row["id"]: row["keys"] for row in rows}

    assert keys("ink") == {"ink/formulations": ["own", "draft", "smooth"], "locations": ["loc"]}
    assert keys("molten_flow") == {
        "ink/formulations": ["molten"],
        "pools/formulations": ["molten_2"],
    }
    assert keys("pools") == {"pools/formulations": ["pool"]}
    assert keys("glossy_lobes") == {"locations": ["lobes"]}
    # what `ink`'s run leaves out is named, so no keep is lost between the two runs
    assert style_keeps.left_to(choices, "ink", renders, modes) == {
        "molten_flow": ["molten"],
        "glossy_lobes": ["lobes"],
    }
    assert style_keeps.left_to(choices, "pools", renders, modes) == {
        "molten_flow": ["molten_2"],
        "ink": ["loc"],
        "glossy_lobes": ["lobes"],
    }


def test_style_keep_leaves_another_modes_tile_to_that_mode(tmp_path, places):
    choices = picker(
        tmp_path, "style_x_r1", {"shortlist": ["00_m2_somewhere"], "baseline": ["style_00"]}
    )
    renders = tmp_path / "style_x_r1" / "renders.jsonl"
    rows = [json.loads(line) for line in renders.read_text(encoding="utf-8").splitlines()]
    rows[-1]["style"] = "molten_flow"
    renders.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    run(choices, places)
    (entry,) = json.loads(places["record"].read_text(encoding="utf-8"))["keeps"]
    assert entry["picked"] == [{"row": "shortlist", "key": "00_m2_somewhere"}]


def test_a_keeps_file_is_not_a_style():
    assert not any(name.endswith(".keeps") for name in styles.names())


def test_a_new_rows_default_palette_is_the_stacks_own(tmp_path):
    """Step 10's `--sync` read the default entry's values off its first keep, often a
    round-one formulation, and wrote a catalog `style_catalog.load` then refused."""
    import copy

    document = styles.load("lit_petals")
    formulation = copy.deepcopy(document["style"])
    formulation["layers"][2]["opacity"] = 0.5
    catalog = tmp_path / "catalog.json"
    catalog.write_text(
        json.dumps({"schema": 1, "modes": [{"style": "lit_petals", "palettes": []}]}),
        encoding="utf-8",
    )
    keeps = [
        {
            "id": "r1/formulations/half_jewels",
            "render": {"style": "lit_petals", "colormap": "lit_petals", "stack": "s1"},
        }
    ]
    added = style_keeps.palettes_from("lit_petals", keeps, {"s1": formulation}, path=catalog)
    assert added == ["lit_petals"]
    row = json.loads(catalog.read_text(encoding="utf-8"))["modes"][0]
    assert row["palettes"][0]["colormap"] == "lit_petals"
    assert row["palettes"][0]["values"] == {}
    assert row["palettes"][0]["keeps"] == ["r1/formulations/half_jewels"]

    # No tile kept in the suggested map: it still heads the set, unkept, and the kept
    # map keeps its tuned values behind it.
    catalog.write_text(
        json.dumps({"schema": 1, "modes": [{"style": "lit_petals", "palettes": []}]}),
        encoding="utf-8",
    )
    elsewhere = [{**keeps[0], "render": {**keeps[0]["render"], "colormap": "magma"}}]
    style_keeps.palettes_from("lit_petals", elsewhere, {"s1": formulation}, path=catalog)
    row = json.loads(catalog.read_text(encoding="utf-8"))["modes"][0]
    assert [entry["colormap"] for entry in row["palettes"]] == ["lit_petals", "magma"]
    assert row["palettes"][0] == {"colormap": "lit_petals", "values": {}, "keeps": []}
    assert row["palettes"][1]["values"]


def test_as_files_one_reading_in_one_map_under_the_copy():
    """`style keep --as <map>` takes one reading drawn in one map, and renames its map."""
    keeps = [
        {"id": "p/a", "render": {"style": "s", "stack": "s@1", "colormap": "teal"}},
        {"id": "p/b", "render": {"style": "s", "stack": "s@2", "colormap": "teal"}},
    ]
    assert style_keeps.filed_as(keeps, "teal_lifted") == "teal"
    assert {entry["render"]["colormap"] for entry in keeps} == {"teal_lifted"}
    mixed = [*keeps, {"id": "p/c", "render": {"style": "s", "stack": "s@1", "colormap": "x"}}]
    with pytest.raises(style_keeps.KeepError, match="one reading in one map"):
        style_keeps.filed_as(mixed, "teal_more")
    baseline = [{"id": "p/d", "render": {"mode": "smooth", "colormap": "teal"}}]
    with pytest.raises(style_keeps.KeepError, match="baseline"):
        style_keeps.filed_as(baseline, "teal_more")
    with pytest.raises(style_keeps.KeepError, match="already"):
        style_keeps.filed_as([dict(keeps[0])], "teal_lifted")
    with pytest.raises(style_keeps.KeepError, match="nothing"):
        style_keeps.filed_as([], "teal_more")


def test_a_rerun_without_as_keeps_an_earlier_filing(tmp_path):
    """111's review: keeping the same picker again without `--as` leaves a keep filed
    under its map copy, never back in the map it was drawn in."""
    record = tmp_path / "s.keeps.json"
    filed = {"id": "p/a", "render": {"style": "s", "stack": "s@1", "colormap": "teal_lifted"}}
    record.write_text(json.dumps({"keeps": [filed], "stacks": {}}), encoding="utf-8")
    again = [
        {"id": "p/a", "render": {"style": "s", "stack": "s@1", "colormap": "teal"}},
        {"id": "p/b", "render": {"style": "s", "stack": "s@1", "colormap": "teal"}},
    ]
    style_keeps.stay_filed(again, record)
    assert [entry["render"]["colormap"] for entry in again] == ["teal_lifted", "teal"]


def test_mode_as_files_a_reading_under_another_mode(tmp_path, places):
    """111 rewrote a renders sidecar by hand to keep a reading as a new mode."""
    choices = picker(tmp_path, "style_x_r1", {"shortlist": ["00_m2_somewhere"]})
    done = style_keeps.keep(
        "yas",
        choices,
        manifest_path=tmp_path / "style_x_r1" / "manifest.json",
        folder=places["folder"],
        record=places["record"],
        mode_as="lit_petals",
    )
    assert done["mode"] == "lit_petals" and done["kept"] == 1
    record = json.loads(places["record"].read_text(encoding="utf-8"))
    assert record["name"] == "lit_petals"
    (entry,) = record["keeps"]
    assert entry["render"]["style"] == "lit_petals"
    (name, stack), *_ = record["stacks"].items()
    assert entry["render"]["stack"] == name and name.startswith("lit_petals@")
    # yas's own stack, renamed: the reading is what was drawn
    assert stack == {**styles.load("yas")["style"], "name": "lit_petals"}
    with pytest.raises(style_keeps.KeepError, match="own mode"):
        style_keeps.keep("yas", choices, record=places["record"], mode_as="yas")
    with pytest.raises(style_keeps.KeepError, match="write its style file first"):
        style_keeps.keep("yas", choices, record=places["record"], mode_as="not_yet_a_mode")


def test_keys_keeps_only_the_named_reading(tmp_path, places):
    both = ["00_m2_somewhere", "01_m2_somewhere__hsv"]
    choices = picker(tmp_path, "style_x_r1", {"shortlist": both})
    common = {
        "manifest_path": tmp_path / "style_x_r1" / "manifest.json",
        "folder": places["folder"],
        "record": places["record"],
    }
    done = style_keeps.keep("yas", choices, keys=["01_m2_somewhere__hsv"], **common)
    assert done["kept"] == 1
    (entry,) = json.loads(places["record"].read_text(encoding="utf-8"))["keeps"]
    assert entry["render"]["colormap"] == "hsv"
    with pytest.raises(style_keeps.KeepError, match="keep no"):
        style_keeps.keep("yas", choices, keys=["nope"], **common)


def test_a_drawn_from_file_map_is_refused_as_a_keep(tmp_path, places):
    choices = picker(tmp_path, "style_x_r1", {"shortlist": ["00_m2_somewhere"]})
    renders = tmp_path / "style_x_r1" / "renders.jsonl"
    rows = [json.loads(line) for line in renders.read_text(encoding="utf-8").splitlines()]
    rows[0]["colormap_file"] = "scratch/maps/yas.json"
    renders.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    with pytest.raises(style_keeps.KeepError, match="map from a file"):
        run(choices, places)


def test_refiling_under_a_second_copy_drops_the_first_entry():
    """113's deferred 2: a keep filed `--as a` then re-filed `--as b` left entry a empty
    in the set (and its copy admitted)."""
    from fractal_wallpapers import style_palettes

    document = styles.load("lit_petals")
    row = {
        "style": "lit_petals",
        "palettes": [
            {"colormap": "lit_petals", "values": {}, "keeps": []},
            {"colormap": "lit_petals_a", "values": {}, "keeps": ["p/k"]},
        ],
    }
    keeps = [{"id": "p/k", "render": {"style": "lit_petals", "stack": "s", "colormap": "b"}}]
    left = []
    added = style_palettes.add_keeps(row, document["style"], keeps, {"s": document["style"]}, left)
    assert added == ["b"] and left == ["lit_petals_a"]
    assert [entry["colormap"] for entry in row["palettes"]] == ["lit_petals", "b"]
    # the default entry, the stack's own, stays even when no keep is left in it
    keeps[0]["render"]["colormap"] = "c"
    row["palettes"][0]["keeps"] = ["p/k"]
    row["palettes"].remove(row["palettes"][1])
    style_palettes.add_keeps(row, document["style"], keeps, {"s": document["style"]}, left)
    assert row["palettes"][0]["colormap"] == "lit_petals"
    # a scored entry stays emptied: the score is Matt's, and the row's is its best entry's
    row["palettes"][1:] = [{"colormap": "b", "values": {}, "keeps": ["p/k"], "score": 4}]
    left.clear()
    style_palettes.add_keeps(row, document["style"], keeps, {"s": document["style"]}, left)
    assert left == [] and "b" in [entry["colormap"] for entry in row["palettes"]]


def test_a_copy_is_told_from_a_library_map(tmp_path):
    copy_text = style_keeps.copy_source("teal_b").format(map="teal", mode="m")
    (tmp_path / "teal_b.json").write_text(json.dumps({"source": copy_text}), encoding="utf-8")
    (tmp_path / "teal.json").write_text(json.dumps({"source": "a scrape"}), encoding="utf-8")
    assert style_keeps.is_copy("teal_b", tmp_path)
    assert not style_keeps.is_copy("teal", tmp_path)
    assert not style_keeps.is_copy("gone", tmp_path)


def test_a_batch_shares_one_ledger_tally(tmp_path, places, monkeypatch):
    """111: six `--as` copies paid six ~20 s tallies; a batch reads the ledger once."""
    from fractal_wallpapers import cli

    reads, runs = [], []
    monkeypatch.setattr(style_keeps, "ledger_counts", lambda: reads.append(1) or {})

    def keep(name, choices, **options):
        runs.append((name, options["as_map"], options["mode_as"], options["keys"]))
        options["counts_of"]()  # each row's copy reads the tally
        return {
            **{k: 0 for k in ("kept", "copied", "drawn", "total")},
            **{"record": places["record"], "folder": places["folder"], "mode": name},
            "palettes": [],
        }

    monkeypatch.setattr(style_keeps, "keep", keep)
    batch = tmp_path / "batch.jsonl"
    rows = [
        {"name": "yas", "choices": "a.choices.json", "as": "hsv_a", "keys": ["k1"]},
        {"name": "yas", "choices": "a.choices.json", "as": "hsv_b", "mode_as": "ember_rose"},
    ]
    batch.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    args = cli.build_parser().parse_args(["style", "keep", "--batch", str(batch)])
    assert args.handler(args) == 0
    assert runs == [("yas", "hsv_a", None, ["k1"]), ("yas", "hsv_b", "ember_rose", None)]
    assert reads == [1]
    batch.write_text(json.dumps({"name": "yas", "choices": "c", "colour": "x"}), encoding="utf-8")
    assert args.handler(args) == 1, "an unknown member is refused before any keep"
    beside = cli.build_parser().parse_args(
        ["style", "keep", "--batch", str(batch), "--renders", "r.jsonl"]
    )
    assert beside.handler(beside) == 1, "a flag the rows would ignore is refused"
