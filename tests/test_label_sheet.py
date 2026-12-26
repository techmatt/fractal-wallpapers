"""The generator: two row sources, one cut, and what may become a label.

The invariant that does not bend in either mode or either source: **a suggestion
is not a label**. A sheet row carries no verdict, and the only thing that becomes
one is what a person exported from the page.
"""

from __future__ import annotations

import json

import pytest

from fractal_wallpapers.labeling import intake, sheets, store

MANDELBROT = {"kind": "mandelbrot"}


def unit(index: int) -> dict:
    return {
        "family": MANDELBROT,
        "viewport": {"center_re": f"0.{index}", "center_im": "0.0", "width": "1.0"},
        "maxiter": 500,
    }


def stub(row, canonical, vivid, resolution, supersample):
    """A renderer that writes the two files and nothing else.

    Injected rather than mocked at the engine boundary: the sheet's job here is
    ordering, naming and recording, and holding the whole suite to a built
    release engine to test that would be a poor trade.
    """
    del row, resolution, supersample
    for path in (canonical, vivid):
        path.write_bytes(b"")
    return {"maxiter": 500}


class Head:
    """A scorer with an opinion, standing in for the head that will arrive."""

    name = "a_head"

    def __init__(self, scores):
        self.scores = scores

    def score(self, unit):
        return self.scores[unit["viewport"]["center_re"]]

    def admits(self, unit, score):
        return True


class Judge:
    """A head with cutpoints, standing in for the shipped location one."""

    name = "location:abcdef012345"

    def __init__(self, vectors):
        self.vectors = vectors

    def read(self, units):
        from fractal_wallpapers.discovery.scoring import Reading

        return [
            Reading(vector[1], vector[2] if len(vector) > 2 else None, None, tuple(vector))
            for vector in (self.vectors[u["viewport"]["center_re"]] for u in units)
        ]


def build(tmp_path, units, scorer=None, seed=0, **kwargs):
    source = sheets.location_source(scorer=scorer, renderer=stub)
    return sheets.build(
        source,
        units,
        directory=tmp_path / "sheet",
        batch="a_batch",
        seed=seed,
        log=lambda _: None,
        **kwargs,
    )


# --------------------------------------------------------------------------- #
# The location source.
# --------------------------------------------------------------------------- #
def test_without_a_head_the_page_is_a_seeded_shuffle(tmp_path) -> None:
    """Not draw order: it arrives in blocks, and a block of one source's material
    drags the bar for as long as it lasts."""
    units = [unit(i) for i in range(20)]
    first = build(tmp_path, units, seed=3)
    second = sheets.build(
        sheets.location_source(renderer=stub),
        units,
        directory=tmp_path / "again",
        batch="a_batch",
        seed=3,
        log=lambda _: None,
    )
    assert first.manifest["order"] == "shuffle"
    places = [row["join"]["viewport"] for row in first.rows]
    assert places == [row["join"]["viewport"] for row in second.rows]
    assert places != [u["viewport"] for u in units]


def test_with_a_head_the_page_is_ordered_good_to_bad(tmp_path) -> None:
    units = [unit(i) for i in range(4)]
    head = Head({"0.0": 0.1, "0.1": 0.9, "0.2": 0.5, "0.3": 0.7})
    sheet = build(tmp_path, units, scorer=head)
    assert sheet.manifest["order"] == "score"
    assert sheet.manifest["scorer"] == "a_head"
    assert [r["suggestion_score"] for r in sheet.rows] == [0.9, 0.7, 0.5, 0.1]


def test_a_head_with_cutpoints_prefills_a_tier_and_surfaces_every_column(tmp_path) -> None:
    """The decode reaches as far as the checkpoint can: one cutpoint cleared is a
    2, all three are a 4, and the columns are the head's own numbers."""
    judge = Judge(
        {
            "0.0": [0.9, 0.8, 0.7],
            "0.1": [0.9, 0.8, 0.2],
            "0.2": [0.9, 0.1, 0.0],
            "0.3": [0.1, 0.0, 0.0],
        }
    )
    sheet = build(tmp_path, [unit(i) for i in range(4)], scorer=judge)
    assert [row["suggestion"] for row in sheet.rows] == [4, 3, 2, 1]
    assert sheet.manifest["suggested_tiers"] == {"1": 1, "2": 1, "3": 1, "4": 1}
    assert sheet.manifest["scorer"] == judge.name
    assert sheet.manifest["suggested_by"] == judge.name
    assert sheet.rows[0]["columns"] == {"p_ge2": 0.9, "p_ge3": 0.8, "p_ge4": 0.7}


def test_a_scorer_that_only_ranks_orders_the_page_and_suggests_nothing(tmp_path) -> None:
    """A rank is not a tier. The old location page was this, and it is what a
    judge without cutpoints still gets."""
    head = Head({"0.0": 0.1, "0.1": 0.9})
    sheet = build(tmp_path, [unit(0), unit(1)], scorer=head)
    assert [row["suggestion"] for row in sheet.rows] == [None, None]
    assert [row["columns"] for row in sheet.rows] == [{}, {}]
    assert sheet.manifest["order"] == "score"


def test_sections_lead_in_plan_order_and_each_reads_good_to_bad(tmp_path) -> None:
    """Anchor rows first, and the head's order inside every section — so a sweep
    from a chosen row cannot reach back over the rows that set the scale."""
    judge = Judge({"0.0": [0.2, 0.1, 0.0], "0.1": [0.9, 0.9, 0.9], "0.2": [0.9, 0.5, 0.1]})
    units = [
        {**unit(0), "section": "the 4 bar"},
        {**unit(1), "section": "the draw"},
        {**unit(2), "section": "the draw"},
    ]
    sheet = build(tmp_path, units, scorer=judge)
    assert sheet.manifest["order"] == "sections"
    assert [row["section"] for row in sheet.rows] == ["the 4 bar", "the draw", "the draw"]
    assert [row["join"]["viewport"]["center_re"] for row in sheet.rows] == ["0.0", "0.1", "0.2"]
    assert sheet.manifest["sections"] == {"the 4 bar": 1, "the draw": 2}


def test_a_location_plan_may_prefill_the_incumbent_verdict(tmp_path) -> None:
    """One rule, both sources: a stated suggestion is the verdict a row already
    carries, and a page states all of them or none."""
    judge = Judge({"0.0": [0.2, 0.1, 0.0], "0.1": [0.9, 0.9, 0.2]})
    units = [{**unit(0), "suggestion": 4}, {**unit(1), "suggestion": 1}]
    sheet = build(tmp_path, units, scorer=judge)
    assert [row["suggestion"] for row in sheet.rows] == [1, 4]
    assert sheet.manifest["suggested_by"] == "plan"
    with pytest.raises(sheets.SheetError, match="all of them or none"):
        build(tmp_path / "mixed", [{**unit(0), "suggestion": 4}, unit(1)], scorer=judge)
    with pytest.raises(sheets.SheetError, match="not one of"):
        build(tmp_path / "off", [{**unit(0), "suggestion": 7}], scorer=judge)


def test_a_location_plan_row_keeps_the_batch_it_was_drawn_from(tmp_path) -> None:
    units = [{**unit(0), "batch": "top_tier_anchor"}, unit(1)]
    sheet = build(tmp_path, units)
    assert {row["batch"] for row in sheet.rows} == {"top_tier_anchor", "a_batch"}
    assert sheet.manifest["batches"] == {"a_batch": 1, "top_tier_anchor": 1}


def test_the_unit_id_is_assigned_after_the_order_is_fixed(tmp_path) -> None:
    """So the id encodes the page position and nothing else — not the draw, not
    the score, not the fate."""
    sheet = build(tmp_path, [unit(i) for i in range(5)])
    assert [r["unit"] for r in sheet.rows] == ["u0001", "u0002", "u0003", "u0004", "u0005"]


def test_a_picture_is_named_for_the_build_so_re_ordering_costs_no_render(tmp_path) -> None:
    """The id moves when the order does; the file does not. That is what makes a
    long cut resumable."""
    head = Head({"0.0": 0.1, "0.1": 0.9})
    sheet = build(tmp_path, [unit(0), unit(1)], scorer=head)
    assert sheet.rows[0]["unit"] == "u0001"
    assert sheet.rows[0]["pictures"][0]["path"] == "vivid/cut0001.png"
    assert (sheet.directory / "vivid" / "cut0000.png").exists()
    assert (sheet.directory / "vivid" / "cut0001.png").exists()
    # The id and the render number are different numbers for the same unit, so no
    # picture answers to the id: `u0001` cannot reach a file by having its `u` cut off.
    assert not (sheet.directory / "vivid" / "0001.png").exists()


def test_a_second_batch_is_refused_the_first_ones_directory(tmp_path) -> None:
    """Pictures are named by position and kept where they exist, so the second sheet
    would show the first one's pictures. The same batch re-cut is a resume."""
    build(tmp_path, [unit(0)])
    build(tmp_path, [unit(0), unit(1)])
    source = sheets.location_source(renderer=stub)
    with pytest.raises(sheets.SheetError, match="'a_batch'.*'another_batch'"):
        sheets.build(source, [unit(2)], tmp_path / "sheet", "another_batch", log=lambda _: None)
    assert sheets.read(tmp_path / "sheet").manifest["units"] == 2


def test_a_sheet_row_carries_no_verdict(tmp_path) -> None:
    sheet = build(tmp_path, [unit(0)])
    assert "score" not in sheet.rows[0]
    assert sheet.rows[0]["suggestion"] is None


def test_both_companions_are_rendered_from_the_committed_library(tmp_path) -> None:
    sheet = build(tmp_path, [unit(0)])
    assert (sheet.directory / "canonical" / "cut0000.png").exists()
    assert (sheet.directory / "vivid" / "cut0000.png").exists()
    assert sheet.rows[0]["join"]["render"]["colormap"] == sheets.CANONICAL_COLORMAP
    assert sheet.rows[0]["join"]["judged_from"] == sheets.VIVID_COLORMAP
    captions = [picture["caption"] for picture in sheet.rows[0]["pictures"]]
    assert captions == [
        f"judge from · {sheets.VIVID_COLORMAP}",
        f"stored against · {sheets.CANONICAL_COLORMAP}",
    ]


def test_a_colormap_outside_the_library_is_refused() -> None:
    with pytest.raises(sheets.SheetError, match="committed library"):
        sheets.colormap("a_map_that_was_never_committed")


def test_an_empty_sheet_is_refused(tmp_path) -> None:
    with pytest.raises(sheets.SheetError, match="nothing to judge"):
        build(tmp_path, [])


def test_a_sheet_reads_back_as_it_was_written(tmp_path) -> None:
    sheet = build(tmp_path, [unit(i) for i in range(3)])
    again = sheets.read(sheet.directory)
    assert again.manifest == sheet.manifest
    assert again.rows == sheet.rows


# --------------------------------------------------------------------------- #
# The rule that answers a unit instead of serving it.
# --------------------------------------------------------------------------- #
def interior(index: int, value) -> dict:
    return {**unit(index), sheets.INTERIOR_STATISTIC: value}


def test_the_interior_threshold_is_the_one_the_labels_ratified() -> None:
    """0.12, and below the walk's own gate rather than equal to it. Every one of
    306 human verdicts at interior >= 0.10 was a 1 and the highest-scoring keeper
    sat at 0.0960; the walk's 0.30 answers a different question."""
    from fractal_wallpapers.discovery import walk

    assert sheets.INTERIOR_THRESHOLD == 0.12
    assert sheets.INTERIOR_SCREEN.threshold == sheets.INTERIOR_THRESHOLD
    assert sheets.INTERIOR_SCREEN.verdict == 1
    assert walk.Gates().interior_cap > sheets.INTERIOR_THRESHOLD


def test_a_location_the_rule_has_answered_is_never_put_on_the_page(tmp_path) -> None:
    sheet = build(tmp_path, [interior(0, 0.0), interior(1, 0.5), interior(2, 0.02)])
    assert [row["join"]["viewport"]["center_re"] for row in sheet.rows] == ["0.0", "0.2"]
    assert len(sheet.excluded) == 1
    assert sheet.excluded[0]["value"] == 0.5


def test_the_rule_fires_at_the_threshold_and_not_below_it(tmp_path) -> None:
    sheet = build(tmp_path, [interior(0, 0.12), interior(1, 0.1199)])
    assert [record["value"] for record in sheet.excluded] == [0.12]


def test_a_location_the_statistic_was_never_read_on_serves(tmp_path) -> None:
    """No fresh computation to manufacture one: a sheet that rendered a field to
    decide whether to render a page would have spent the render it was saving."""
    sheet = build(tmp_path, [unit(0), interior(1, 0.9)])
    assert len(sheet.rows) == 1
    assert sheet.manifest["screen"]["measured"] == 1
    assert sheet.manifest["screen"]["excluded"] == 1


def test_an_excluded_unit_is_recorded_with_the_rule_that_answered_it(tmp_path) -> None:
    """A rule is a statement, not a silent truncation: what it removed is on
    disk with the threshold and the value, so an analysis can count it as a 1 in
    the denominator it came out of."""
    sheet = build(tmp_path, [interior(0, 0.4), interior(1, 0.01)])
    written = [
        json.loads(line)
        for line in (sheet.directory / sheets.EXCLUDED_NAME)
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    assert written == sheet.excluded
    record = written[0]
    assert record["rule"] == sheets.INTERIOR_RULE
    assert record["origin"] == f"{store.RULE_PREFIX}{sheets.INTERIOR_RULE}"
    assert record["score"] == 1
    assert record["threshold"] == sheets.INTERIOR_THRESHOLD
    assert record["statistic"] == sheets.INTERIOR_STATISTIC
    assert record["value"] == 0.4
    assert record["batch"] == "a_batch"
    assert record["family"] and record["viewport"]


def test_a_derived_verdict_is_not_a_row_of_the_sheet(tmp_path) -> None:
    """The rule's verdicts stay out of everything a label is read from: they are
    not sheet rows, so intake cannot resolve one into the store."""
    sheet = build(tmp_path, [interior(0, 0.4), interior(1, 0.01)])
    assert len(intake.read_sheet(sheet.directory).rows) == 1
    assert all("suggestion" not in record for record in sheet.excluded)


def test_the_manifest_says_the_rule_ran_even_when_it_answered_nothing(tmp_path) -> None:
    sheet = build(tmp_path, [interior(0, 0.01)])
    assert sheet.manifest["screen"]["rule"] == sheets.INTERIOR_RULE
    assert sheet.manifest["screen"]["excluded"] == 0
    assert sheet.manifest["screen"]["rows"] is None
    assert sheet.manifest["screen"]["basis"]
    assert not (sheet.directory / sheets.EXCLUDED_NAME).exists()


def test_a_page_the_rule_answers_entirely_is_refused(tmp_path) -> None:
    with pytest.raises(sheets.SheetError, match="answered every unit"):
        build(tmp_path, [interior(0, 0.4), interior(1, 0.9)])


def test_a_sheet_reads_back_the_verdicts_its_rule_derived(tmp_path) -> None:
    sheet = build(tmp_path, [interior(0, 0.4), interior(1, 0.01)])
    assert sheets.read(sheet.directory).excluded == sheet.excluded


def test_a_finished_sheet_states_no_rule(tmp_path) -> None:
    """The rule is about a place, and a finished-render unit is a picture
    somebody already made — the screen is the location source's alone."""
    assert sheets.finished_source("smooth_render", scores=([], 4)).screen is None


# --------------------------------------------------------------------------- #
# One shape, both sources.
# --------------------------------------------------------------------------- #
def test_a_sheet_hands_over_the_whole_join_its_store_keys_on(tmp_path) -> None:
    """The generator writes what the one ingest path reads, so the two cannot
    drift into two answers about what a sheet row is."""
    sheet = build(tmp_path, [unit(0)])
    read = intake.read_sheet(sheet.directory)
    assert read.head == sheets.LOCATION_HEAD
    assert set(intake.LOCATION_JOIN_KEYS) <= set(read.rows[0]["join"])


def test_the_manifest_says_which_source_cut_it_and_on_what_scale(tmp_path) -> None:
    sheet = build(tmp_path, [unit(0)])
    assert sheet.manifest["kind"] == "location"
    assert sheet.manifest["head"] == sheets.LOCATION_HEAD
    assert sheet.manifest["tiers"] == list(store.SCORES)
    assert sheet.manifest["rubric"]


def test_a_finished_sheet_is_cast_on_the_same_scale_as_every_other(tmp_path) -> None:
    """Matt's decision: one scale, every head. The shipped strange judge still
    decodes to at most a 3, and that is the model's number, not the page's."""
    source = sheets.finished_source("strange_render", scores=([], 3))
    assert list(source.tiers) == [1, 2, 3, 4]
    assert source.head == "strange_render"


# --------------------------------------------------------------------------- #
# The populations.
# --------------------------------------------------------------------------- #
def test_units_come_off_a_walk_ledger_through_the_supply_reader(tmp_path) -> None:
    ledger = tmp_path / "walk.jsonl"
    rows = [
        {
            "schema": 1,
            "kind": "candidate",
            "fate": "survived",
            "score": 0.9,
            "family": MANDELBROT,
            "viewport": {"center_re": "0.1", "center_im": "0.0", "width": "1.0"},
            "maxiter": 800,
            "interior_fraction": 0.04,
        },
        {
            "schema": 1,
            "kind": "candidate",
            "fate": "interior_cap",
            "score": None,
            "family": MANDELBROT,
            "viewport": {"center_re": "0.2", "center_im": "0.0", "width": "1.0"},
        },
    ]
    ledger.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    units = sheets.units_from_ledger(ledger)
    assert len(units) == 1
    assert units[0]["maxiter"] == 800
    # Carried off the walk's own row, so the rule that reads it costs no render.
    assert units[0][sheets.INTERIOR_STATISTIC] == 0.04


def test_units_come_off_a_stored_batch_at_its_current_verdict(store_dir, registered) -> None:
    known = registered("a_batch")
    store.append(
        [
            store.label_row(
                batch="a_batch",
                score=2,
                family=MANDELBROT,
                viewport={"center_re": "0.1", "center_im": "0.0", "width": "1.0"},
                render={"maxiter": 900},
            )
        ],
        known=known,
    )
    units = sheets.units_from_batch("a_batch")
    assert len(units) == 1
    assert units[0]["maxiter"] == 900


def test_a_location_plan_unit_short_of_its_cap_is_refused(tmp_path) -> None:
    """The head's view is addressed by a digest the cap is inside, so a unit
    without one is a fresh render of a picture the walk already scored."""
    plan = tmp_path / "plan.jsonl"
    plan.write_text(json.dumps({"family": MANDELBROT}) + "\n", encoding="utf-8")
    with pytest.raises(sheets.SheetError, match="viewport, maxiter"):
        sheets.units_from_location_plan(plan)


def test_a_location_plan_reads_back_the_units_it_holds(tmp_path) -> None:
    plan = tmp_path / "plan.jsonl"
    written = {**unit(3), "section": "the draw", "batch": "a_batch", "facts": ["rung 7"]}
    plan.write_text(json.dumps(written) + "\n", encoding="utf-8")
    assert sheets.units_from_location_plan(plan) == [written]


def test_a_plan_unit_short_of_the_recipe_is_refused_before_a_pixel_is_rendered(tmp_path) -> None:
    """A finished render is a place AND how it was colored. Finding that out at
    the writer, one row at a time, is finding it out after the render bill."""
    plan = tmp_path / "plan.jsonl"
    plan.write_text(json.dumps({"family": MANDELBROT, "maxiter": 500}) + "\n", encoding="utf-8")
    with pytest.raises(sheets.SheetError, match="viewport, mode"):
        sheets.units_from_plan(plan)


def test_a_plan_reads_back_the_units_it_holds(tmp_path) -> None:
    plan = tmp_path / "plan.jsonl"
    written = {
        "family": MANDELBROT,
        "viewport": {"center_re": "0.1", "center_im": "0.0", "width": "1.0"},
        "mode": "threads",
        "maxiter": 800,
        "section": "promotion draw",
    }
    plan.write_text(json.dumps(written) + "\n", encoding="utf-8")
    assert sheets.units_from_plan(plan) == [written]


# --------------------------------------------------------------------------- #
# The revision sheet: a plan that re-serves rows the store already holds.
# --------------------------------------------------------------------------- #
RECIPE = {
    "gamma": 1.25,
    "cycles": 2.0,
    "phase": 0.5,
    "reverse": True,
    "mirror": True,
    "transfer": {"kind": "edge", "weight": 2.0},
    "rolloff": {"kind": "soft_knee", "knee": 0.35},
}


def picture_stub(join, output, leveled=None):
    """A renderer that writes a real (tiny) picture, because thumbnails open it."""
    from PIL import Image

    del join, leveled
    output.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (8, 5), (10, 20, 30)).save(output, "JPEG")


def finished_unit(index: int, **extra) -> dict:
    return {
        "family": MANDELBROT,
        "viewport": {"center_re": f"0.{index}", "center_im": "0.0", "width": "1.0"},
        "mode": "stripe",
        "maxiter": 500,
        "colormap": sheets.CANONICAL_COLORMAP,
        "recipe": dict(RECIPE),
        **extra,
    }


def finished_sheet(tmp_path, units, probabilities=None, **kwargs):
    scores = probabilities or [[0.9, 0.1]] * len(units)
    source = sheets.finished_source(
        "strange_render", renderer=picture_stub, scores=(scores, 3), **kwargs
    )
    return sheets.build(
        source,
        units,
        directory=tmp_path / "sheet",
        batch="a_sheet_name",
        log=lambda _: None,
    )


def attribute_sheet(tmp_path, units, **kwargs):
    source = sheets.attribute_source("spiral", renderer=picture_stub, **kwargs)
    return sheets.build(
        source,
        units,
        directory=tmp_path / "attribute_sheet",
        batch="a_sitting",
        seed=7,
        log=lambda _: None,
    )


def test_an_attribute_sheet_says_what_its_ordinals_mean(tmp_path) -> None:
    """A drop is numbers, so a sheet on disk has to carry the classes they stand for."""
    sheet = attribute_sheet(tmp_path, [finished_unit(index) for index in range(4)])
    assert sheet.manifest["kind"] == "attribute"
    assert sheet.manifest["head"] == "spiral"
    assert sheet.manifest["tiers"] == [1, 2]
    assert sheet.manifest["classes"] == ["spiral", "not_spiral"]
    assert sheet.manifest["words"] == {"1": "spiral", "2": "not a spiral"}
    assert sheet.manifest["scorer"] == "none"
    assert "not a tier" in sheet.manifest["prefill_note"]


def test_an_attribute_sheet_is_shuffled_and_carries_no_head_reading(tmp_path) -> None:
    """No judge reads this page, so there is no expected tier and no score order."""
    sheet = attribute_sheet(tmp_path, [finished_unit(index) for index in range(12)])
    assert sheet.manifest["order"] == "shuffle"
    assert all(row["suggestion_score"] is None for row in sheet.rows)
    assert all(row["columns"] == {} for row in sheet.rows)
    assert all(row["suggestion"] is None for row in sheet.rows)
    # The shuffle is the seed's, so the same plan under the same seed is the
    # same page — and it is not the plan's own order.
    again = sheets.build(
        sheets.attribute_source("spiral", renderer=picture_stub),
        [finished_unit(index) for index in range(12)],
        directory=tmp_path / "again",
        batch="a_sitting",
        seed=7,
        log=lambda _: None,
    )
    frames = [row["join"]["viewport"]["center_re"] for row in sheet.rows]
    assert [row["join"]["viewport"]["center_re"] for row in again.rows] == frames
    assert frames != [f"0.{index}" for index in range(12)]


def test_an_attribute_unit_carries_the_plan_prefill_and_the_number_behind_it(tmp_path) -> None:
    units = [
        finished_unit(index, suggestion=1 + index % 2, columns={"cos_to_seeds": 0.5 + index / 100})
        for index in range(6)
    ]
    sheet = attribute_sheet(tmp_path, units)
    assert sorted(row["suggestion"] for row in sheet.rows) == [1, 1, 1, 2, 2, 2]
    assert all("cos_to_seeds" in row["columns"] for row in sheet.rows)
    assert sheet.manifest["suggested_by"] == "plan"


def test_an_attribute_unit_that_states_no_map_is_refused(tmp_path) -> None:
    """The plan named the row a seating pass would reach; deriving half of it is a
    different picture."""
    unit = finished_unit(0)
    unit.pop("colormap")
    with pytest.raises(sheets.SheetError, match="states its whole picture"):
        attribute_sheet(tmp_path, [unit])


def test_an_attribute_sheet_ingests_as_classes(tmp_path, monkeypatch) -> None:
    """The whole seam, end to end: a page of numbers becomes a store of classes."""
    import json

    from fractal_wallpapers.labeling import attributes, intake
    from fractal_wallpapers.labeling import registry as registry_module

    monkeypatch.setattr(attributes, "repo_root", lambda: tmp_path / "store")
    attributes.register(
        "spiral",
        registry_module.Registration(batch="a_sitting", method="a draw, for a test"),
    )
    sheet = attribute_sheet(tmp_path, [finished_unit(index) for index in range(3)])
    export = tmp_path / "drop.json"
    export.write_text(
        json.dumps({"u0001": {"score": 1}, "u0002": {"score": 2}, "u0003": {"score": 1}}),
        encoding="utf-8",
    )
    report = intake.run(sheet=sheet.directory, labels=export, labeler="matt", write=True)
    assert report["written"] == 3
    assert report["verdicts"] == {"spiral": 2, "not_spiral": 1}
    stored = attributes.resolved("spiral").cast()
    assert [row["class"] for row in stored].count("spiral") == 2
    assert all("score" not in row for row in stored), "an ordinal reached the store"
    # The picture the labeler saw travels whole, keyed on the place.
    assert stored[0]["render"]["colormap"] == sheets.CANONICAL_COLORMAP
    assert stored[0]["render"]["resolution"] == list(sheets.LABEL_RESOLUTION)


def test_an_export_outside_the_page_s_own_buttons_is_refused(tmp_path, monkeypatch) -> None:
    """A three on a two-button page is not a verdict anybody could have meant."""
    import json

    from fractal_wallpapers.labeling import attributes, intake
    from fractal_wallpapers.labeling import registry as registry_module

    monkeypatch.setattr(attributes, "repo_root", lambda: tmp_path / "store")
    attributes.register(
        "spiral",
        registry_module.Registration(batch="a_sitting", method="a draw, for a test"),
    )
    sheet = attribute_sheet(tmp_path, [finished_unit(0)])
    export = tmp_path / "drop.json"
    export.write_text(json.dumps({"u0001": {"score": 3}}), encoding="utf-8")
    with pytest.raises(intake.IntakeError, match=r"casts \[3\]"):
        intake.run(sheet=sheet.directory, labels=export, labeler="matt", write=True)


def test_a_plan_unit_carries_its_own_recipe_into_the_join(tmp_path) -> None:
    """A revision sheet re-serves a picture the store already holds, and a knob
    re-derived from defaults is a different picture and a different identity."""
    sheet = finished_sheet(tmp_path, [finished_unit(0)])
    assert sheet.rows[0]["join"]["recipe"] == RECIPE


def test_a_partial_recipe_is_refused_rather_than_topped_up(tmp_path) -> None:
    with pytest.raises(sheets.SheetError, match="names no phase"):
        sheets.stated_recipe({key: value for key, value in RECIPE.items() if key != "phase"})


def test_a_stated_recipe_without_a_map_is_refused(tmp_path) -> None:
    unit = finished_unit(0)
    unit.pop("colormap")
    with pytest.raises(sheets.SheetError, match="states a recipe and no colormap"):
        finished_sheet(tmp_path, [unit])


def test_a_plan_may_prefill_the_incumbent_verdict_the_head_cannot_reach(tmp_path) -> None:
    """A head with two cutpoints can never suggest a 4. On a re-judging pass the
    incumbent is the stored label, not the decode."""
    sheet = finished_sheet(tmp_path, [finished_unit(0, suggestion=4)])
    assert sheet.rows[0]["suggestion"] == 4
    assert sheet.manifest["suggested_by"] == "plan"
    assert sheet.manifest["scorer"] == "strange_render"


def test_a_head_prefilled_sheet_still_says_so(tmp_path) -> None:
    sheet = finished_sheet(tmp_path, [finished_unit(0)])
    assert sheet.rows[0]["suggestion"] == 2
    assert sheet.manifest["suggested_by"] == "strange_render"


def test_a_sheet_states_every_suggestion_or_none_of_them(tmp_path) -> None:
    """A page whose prefills mean two different things cannot be read back."""
    units = [finished_unit(0, suggestion=3), finished_unit(1)]
    with pytest.raises(sheets.SheetError, match="all of them or none"):
        finished_sheet(tmp_path, units, probabilities=[[0.9, 0.1], [0.2, 0.1]])


def test_a_suggestion_outside_the_scale_is_refused(tmp_path) -> None:
    with pytest.raises(sheets.SheetError, match="not one of"):
        finished_sheet(tmp_path, [finished_unit(0, suggestion=7)])


def test_a_revision_row_keeps_the_batch_it_was_drawn_from(tmp_path) -> None:
    """The sheet's own name is not a registration, and a row revised under it
    would silently change side, anchoring and draw method."""
    units = [finished_unit(0, batch="mode_sweep"), finished_unit(1, batch="rare_palette")]
    sheet = finished_sheet(tmp_path, units, probabilities=[[0.9, 0.1], [0.2, 0.1]])
    assert {row["batch"] for row in sheet.rows} == {"mode_sweep", "rare_palette"}
    assert sheet.manifest["batch"] == "a_sheet_name"
    assert sheet.manifest["batches"] == {"mode_sweep": 1, "rare_palette": 1}


def test_a_unit_that_names_no_batch_falls_back_to_the_sheet(tmp_path) -> None:
    sheet = finished_sheet(tmp_path, [finished_unit(0)])
    assert sheet.rows[0]["batch"] == "a_sheet_name"


def test_two_cuts_that_both_need_a_map_wait_for_one_setup(tmp_path, monkeypatch) -> None:
    """A plan naming no map sets its palette pick up on the first cut to need one. A
    second thread arriving part way through waits for the whole of it."""
    import threading
    from types import SimpleNamespace

    from fractal_wallpapers.curation import colorize
    from fractal_wallpapers.models import palette_sets

    midway, second_done, made = threading.Event(), threading.Event(), []

    def colorizer(*_, **__):
        made.append(1)
        name = sheets.CANONICAL_COLORMAP
        return SimpleNamespace(pool=[], pick_palette=lambda *_: (name, None))

    def anchors(_pool, count, _seed):
        midway.set()
        second_done.wait(0.2)
        return ["an_anchor"] * count

    monkeypatch.setattr(palette_sets, "cyclic", lambda: {sheets.CANONICAL_COLORMAP})
    monkeypatch.setattr(colorize, "pool", lambda seed: [])
    monkeypatch.setattr(colorize, "Colorizer", colorizer)
    monkeypatch.setattr(colorize, "anchors", anchors)
    monkeypatch.setattr(colorize, "candidate_set", lambda *_: [])
    source = sheets.finished_source("smooth_render", renderer=picture_stub)
    failed = []

    def cut(index: int) -> None:
        one = {**finished_unit(index), "_index": index, "_of": 2, "recipe": None, "colormap": None}
        try:
            source.cut(one, tmp_path, sheets.cut_name(index))
        except TypeError as broken:
            failed.append(broken)

    first = threading.Thread(target=cut, args=(0,))
    first.start()
    assert midway.wait(10)
    second = threading.Thread(target=lambda: (cut(1), second_done.set()))
    second.start()
    first.join()
    second.join()
    assert not failed
    assert len(made) == 1


def test_the_render_cache_is_reused_only_on_an_exact_spec(tmp_path, monkeypatch) -> None:
    """The cache names a picture by a digest of everything the engine is told, so
    a hit is the same picture and anything different at all is a miss."""
    from fractal_wallpapers.models import renders

    crops = tmp_path / "crops"
    crops.mkdir()
    monkeypatch.setattr(renders, "crop_dir", lambda head: crops)
    unit = finished_unit(0)
    plain = finished_sheet(tmp_path / "first", [unit], reuse_cache=True)
    assert plain.manifest["cut"] == {"reused_from_cache": 0, "rendered": 1}

    join = plain.rows[0]["join"]
    picture_stub(join, crops / f"{renders.job_name({**join, '_head': 'strange_render'})}.jpg")
    hit = finished_sheet(tmp_path / "second", [unit], reuse_cache=True)
    assert hit.manifest["cut"] == {"reused_from_cache": 1, "rendered": 0}
    missed = finished_sheet(tmp_path / "third", [finished_unit(1)], reuse_cache=True)
    assert missed.manifest["cut"] == {"reused_from_cache": 0, "rendered": 1}


# --------------------------------------------------------------------------- #
# How a finished page is read, and by which judge.
# --------------------------------------------------------------------------- #
def test_a_finished_page_reads_by_the_expected_tier_unless_told_otherwise(tmp_path) -> None:
    """The default order is the head's expected tier over the whole scale: the
    sum of its unconditional cutpoints, not any one of them."""
    units = [finished_unit(0), finished_unit(1), finished_unit(2)]
    sheet = finished_sheet(
        tmp_path,
        units,
        probabilities=[[0.9, 0.10], [0.4, 0.35], [0.6, 0.20]],
    )
    assert [row["suggestion_score"] for row in sheet.rows] == [1.0, 0.8, 0.75]
    assert sheet.manifest["order"] == "score"


def test_the_top_cutpoint_orders_a_page_where_the_one_below_it_saturates(tmp_path) -> None:
    """At the good end of a correction sheet `P(>=3)` is pinned near one and
    cannot separate two rows. `--order-by top` reads the last cutpoint instead,
    and it is a different order over the same three rows."""
    units = [finished_unit(0), finished_unit(1), finished_unit(2)]
    sheet = finished_sheet(
        tmp_path,
        units,
        probabilities=[[0.9, 0.10], [0.4, 0.35], [0.6, 0.20]],
        order_by="top",
    )
    assert [row["columns"]["p_ge3"] for row in sheet.rows] == [0.35, 0.20, 0.10]
    assert sheet.manifest["order"] == "p_ge4"
    # The reported score is unchanged: what moved is the reading order, not what
    # a row says about itself.
    assert [row["suggestion_score"] for row in sheet.rows] == [0.75, 0.8, 1.0]


def test_an_unknown_ordering_is_refused_rather_than_defaulted() -> None:
    with pytest.raises(sheets.SheetError, match="unknown ordering"):
        sheets.finished_source("smooth_render", scores=([], 3), order_by="by_hue")


def test_a_finished_sheet_is_scored_by_the_one_shipped_judge_and_not_by_its_kind(
    tmp_path, monkeypatch
) -> None:
    """One judge reads both kinds since 2026-08-23, and it is the only
    finished-render head the roster carries. A sheet that loaded
    `models/<kind>/<kind>.fp16.pt` read a retired checkpoint on a scale nothing
    else speaks — and on a fresh clone it read a file that is not there."""
    from fractal_wallpapers.curation import floors
    from fractal_wallpapers.labeling import finished
    from fractal_wallpapers.models import render_train, scoring, ship, train

    asked = []

    def load(path, device):
        asked.append(path)
        return object(), {"classes": 3}, "cpu"

    monkeypatch.setattr(render_train, "load_checkpoint", load)
    monkeypatch.setattr(scoring, "transform_of", lambda config: None)
    monkeypatch.setattr(train, "score", lambda *arguments, **keywords: [[0.9, 0.1]])

    probabilities, classes = sheets.score_pictures("smooth_render", [tmp_path / "a.jpg"])
    assert asked == [ship.shipped_path(floors.SCORING_HEAD)]
    assert classes == 3 and probabilities == [[0.9, 0.1]]
    # The kind is not the judge, and the check is that the two names differ.
    assert floors.SCORING_HEAD not in finished.HEADS


# --------------------------------------------------------------------------- #
# Both readings on the row.
# --------------------------------------------------------------------------- #
def test_a_plan_unit_carries_the_reading_its_population_was_selected_on(tmp_path) -> None:
    """A sheet cut over a selection made at another geometry has two numbers about
    one picture and they are not interchangeable. The `columns` are read off the
    picture the page serves; `selected_on` is what the row was drawn on, and a
    disagreement between them is a fact about the regime, not about the labeler."""
    drawn = {"regime": "640x360ss2", "p_ge3": 0.99, "p_ge4": 0.87}
    sheet = finished_sheet(tmp_path, [finished_unit(0, selected_on=drawn)])
    row = sheet.rows[0]
    assert row["selected_on"] == drawn
    assert row["columns"] and row["columns"] != drawn, "the served picture's own reading"


def test_a_sheet_that_states_no_second_reading_grows_no_column_for_one(tmp_path) -> None:
    """A key written as null on every sheet that never had one is a column a
    reader has to learn to ignore."""
    sheet = finished_sheet(tmp_path, [finished_unit(0)])
    assert "selected_on" not in sheet.rows[0]
    written = json.loads((sheet.directory / "sheet.jsonl").read_text(encoding="utf-8").strip())
    assert "selected_on" not in written


def test_the_second_reading_survives_the_reorder_onto_its_own_row(tmp_path) -> None:
    """The id is assigned after the order is fixed, so a reading that travelled by
    position would land on the neighbour it outscored."""
    units = [
        finished_unit(0, selected_on={"p_ge4": 0.1}),
        finished_unit(1, selected_on={"p_ge4": 0.9}),
    ]
    sheet = finished_sheet(tmp_path, units, probabilities=[[0.1, 0.1], [0.9, 0.9]])
    first, second = sheet.rows
    assert first["suggestion_score"] > second["suggestion_score"], "good to bad"
    assert first["selected_on"] == {"p_ge4": 0.9}
    assert second["selected_on"] == {"p_ge4": 0.1}


# --------------------------------------------------------------------------- #
# `plan` — a finished page read in a column this page never scored.
# --------------------------------------------------------------------------- #
def test_a_finished_page_can_be_read_in_the_plans_own_column(tmp_path) -> None:
    """The fine head reads the CANDIDATE at 640x360 and this page serves 1280x720,
    so a batch cut to ask about one axis of the recipe has to bring its order with
    it. What moves is the order and not the prefill."""
    units = [finished_unit(index, order_score=score) for index, score in enumerate([0.1, 0.9, 0.5])]
    sheet = finished_sheet(
        tmp_path,
        units,
        probabilities=[[0.9, 0.6], [0.2, 0.1], [0.5, 0.3]],
        order_by="plan",
    )
    assert sheet.manifest["order"] == "the plan's own column"
    # Good→bad by the PLAN's column, which is not the judge's order — the judge
    # would have put the first unit first and the plan puts it last.
    assert [row["join"]["viewport"]["center_re"] for row in sheet.rows] == ["0.1", "0.2", "0.0"]
    assert [row["columns"]["p_ge2"] for row in sheet.rows] == [0.2, 0.5, 0.9]
    # The prefill and the reported score stay the judge's own, on this store's scale.
    assert [row["suggestion_score"] for row in sheet.rows] == [0.30000000000000004, 0.8, 1.5]


def test_a_row_the_plans_column_cannot_read_sorts_after_every_row_it_can(tmp_path) -> None:
    """`solve.at_fine_bar`'s rule: an absent reading is no opinion, not a low one."""
    units = [
        finished_unit(0, order_score=0.2),
        finished_unit(1),
        finished_unit(2, order_score=0.8),
    ]
    sheet = finished_sheet(tmp_path, units, probabilities=[[0.1, 0.1]] * 3, order_by="plan")
    assert [row["join"]["viewport"]["center_re"] for row in sheet.rows] == ["0.2", "0.0", "0.1"]


def test_a_page_asked_for_the_plans_column_with_none_stated_is_refused(tmp_path) -> None:
    """Otherwise it serves the plan's own order under a manifest claiming a reading."""
    with pytest.raises(sheets.SheetError, match="order_score"):
        finished_sheet(
            tmp_path,
            [finished_unit(index) for index in range(3)],
            probabilities=[[0.1, 0.1]] * 3,
            order_by="plan",
        )
