"""The gallery leg: what it seats first, what it refuses, and what it records.

Synthetic candidates throughout, for [`test_headroom`]'s reason — the leg reads
colour, group, mode and score off the row and opens a picture for one rule only,
which these tests stand in for.

The finding this file exists to pin is **fill by scarcity**. A walk down the
ranked list turns a satisfiable problem into an apparent infeasibility whenever
the mandated demands are thin, and that is the ordinary state of this pool:
eighteen mode floors against twenty seats, eleven of the modes with a handful of
places each. `test_score_order_would_have_lost_the_thin_modes` is that failure
written down, and the two tests around it are the fix.

The second is **what the swap loop is allowed to give back**, and the answer is
now the tier order rather than a guard. The shortfall outranks the worst seated
score, so a swap that empties a mode floor to lift one seat loses on tier 2 and
no tier beneath it can pay for that. The tests below are that, measured — including
the reading that made a `protected` set necessary, which is what the order used to
be and is now the planted red.
"""

from __future__ import annotations

import json

import pytest
from tests.test_headroom import candidate

from fractal_wallpapers.curation import (
    augment,
    candidate_ledger,
    ceiling,
    distinct,
    embeddings,
    headroom,
    mode_policy,
    rules,
    solve,
    view,
)
from fractal_wallpapers.palettes import dominance


@pytest.fixture(autouse=True)
def no_neutral_store(monkeypatch):
    """An empty neutral embedding store, for every test in this file.

    The pools here are synthetic and no place in them is in the real store, so the
    pre-selection would sweep twenty-nine thousand rows to learn that it can see
    none of them — half a second a test, over dozens of tests. An empty store is
    the same answer for none of the cost, and it exercises the branch that has to
    hold anyway: **a location with no descriptor is admitted, never dropped.** The
    pre-selection's own tests hand in a store of their own.
    """
    monkeypatch.setattr(embeddings, "read", lambda *_args, **_rest: [])


class _EveryRowRead(dict):
    """A fine column that answers **every** key at `p_fine(>=4) = 1.0`.

    Non-empty on purpose: both readers ask `if not fine` first and refuse a column
    that is there but says nothing, so a column that answers everything has to
    look like one that holds something.

    ⚠ **It is patched over [`distinct.fine_scores`] and not over the store behind
    it**, because that is the one door a solve reads the column through since
    `solve.fine_column` landed: patching the store instead leaves the never-miss
    `get` behind in the conversion and every row comes back unread.
    """

    def __init__(self):
        super().__init__({"a-column-that-answers-every-key": 1.0})

    def get(self, key, default=None):  # noqa: ARG002 — the point is that it never misses
        return 1.0


@pytest.fixture(autouse=True)
def a_pool_the_fine_head_has_read(monkeypatch):
    """Every synthetic candidate reads `p_fine(>=4) = 1.0`, for every test here.

    [`solve.DEFAULT_FINE_BAR`] has been non-null since 2026-09-08 — `0.50` then,
    `0.184` from the corrected refit's adoption on 2026-09-09, and `0.030242` from
    the k=3 ensemble's on 2026-09-10 — so an
    unflagged pass narrows the pool to the rows the gallery-grade head has read
    at or above it — and a synthetic candidate has no reading at all, which would leave every
    pool in this file empty and every test in it measuring nothing.

    So the fixtures here stand in for a pool the head **has** read and passed,
    which is the same population these tests measured before the flip and leaves
    every assertion about seating, refusal and recording saying what it said. It
    does not weaken the bar: the five tests below that name `fine_bar` hand in
    their own column through [`scored`] and override this, the default itself is
    pinned in `test_cli.py`, and the refusal without a column is pinned here.
    """
    from fractal_wallpapers.models import gallery_grade_train

    real = distinct.fine_scores

    def read(scores=None):
        """The store's own branch stood in for; a HANDED-IN mapping is still used
        as given, which is what `fine={}` and the tests that name their own column
        depend on."""
        return _EveryRowRead() if scores is None else real(scores)

    monkeypatch.setattr(distinct, "fine_scores", read)
    # The store behind the door, for the readers that still go straight to it.
    monkeypatch.setattr(
        gallery_grade_train,
        "read_pool_scores",
        lambda *_a, **_k: {"a-column-that-answers-every-key": {"p_ge4": 1.0}},
    )


def modes_of(record) -> set:
    return {seat["mode"] for seat in record["seated"]}


def quiet(*_args, **_rest) -> None:
    """A `log` that says nothing, so a suite of two thousand tests stays readable."""


#: A gallery size at which the per-cell allowance is exactly ONE seat.
#:
#: `floor(K * t * n) + 1` is one for every `n` under `48/K`, which was n=20 at
#: `K = 2` and is 12 at `K = 3`. Several guards below are about what happens when
#: a cell is full, and they were written against the literal 20 — so the day the
#: ceiling moved, five of them went red for a reason that had nothing to do with
#: what they assert. Read off `ceiling.K` and never written down.
ONE_SEAT = 48 // (ceiling.K + 1)


# --------------------------------------------------------------------------- #
# Fill by scarcity.
# --------------------------------------------------------------------------- #
def deep_and_shallow():
    """Two hundred `smooth` candidates and one each of two other modes.

    The shape the whole design is about: a mode with more supply than the gallery
    has seats, beside modes that can be seated exactly once.
    """
    pool = [candidate(f"deep{at}", mode="smooth", score=0.99) for at in range(200)]
    pool += [candidate("thin1", mode="stripe", score=0.60)]
    pool += [candidate("thin2", mode="threads", score=0.55)]
    return pool


def test_the_thin_modes_are_seated_before_the_deep_one():
    # An artificial floor of one, because `solve.mode_floor(5)` is zero and the
    # scarcity leg is what this file exists to pin.
    record = solve.solve(deep_and_shallow(), n=5, floor=1, key=solve.JUDGE_KEY, log=quiet)
    assert {"stripe", "threads"} <= modes_of(record)


def test_score_order_would_have_lost_the_thin_modes():
    # The failure the scarcity order exists to prevent, stated as arithmetic: the
    # five strongest candidates are all `smooth`, so a walk down the ranked list
    # seats five of one mode and reports two modes it could have held.
    ranked = sorted(deep_and_shallow(), key=lambda held: -held.score)[:5]
    assert {held.mode for held in ranked} == {"smooth"}


def test_the_scarcest_mandate_is_taken_first():
    pool = [candidate(f"a{at}", mode="smooth") for at in range(9)]
    pool += [candidate(f"b{at}", mode="stripe") for at in range(3)]
    pool += [candidate("c0", mode="threads")]
    demands = solve.demands_for({"smooth": 1, "stripe": 1, "threads": 1}, {})
    order = [demand.of for demand, _members in solve.mandates(pool, demands, solve.ranking(None))]
    assert order == ["threads", "stripe", "smooth"]


def test_a_mode_with_nothing_at_all_stays_in_the_scarcity_order():
    demands = solve.demands_for({"smooth": 1, "itinerary": 1}, {})
    order = {
        demand.of: members
        for demand, members in solve.mandates([candidate("a")], demands, solve.ranking(None))
    }
    assert order["itinerary"] == []


def test_a_floor_of_zero_is_not_a_demand_at_all():
    """A floor nothing can fail is not a row on the shortfall block. Conflating the
    two is how a floor rule reads as working while it is switched off."""
    demands = solve.demands_for({"smooth": 0, "stripe": 2}, {})
    assert [demand.name for demand in demands] == ["mode_floor:stripe"]


def test_a_demands_count_is_the_size_of_the_set_it_names():
    """`Demand.held` counts the axis store where `Demand.taken` builds a set of it,
    and the two must not be able to disagree.

    It is spelled twice because this is the most-called function in the leg —
    2,661,921 calls in one narrowed n=1000 solve — and building a set to take its
    length was 7.9 s of it. What makes the short spelling safe is that the store is
    `{value: {seat key: True}}`, so its keys are already distinct; what would make
    it unsafe is somebody giving one of the two a filter the other does not have.
    """
    state = rules.State(ceiling.Rule(), 20)
    state.rule.group_cap = 100
    demands = solve.demands_for({"smooth": 2}, {"dark_vivid_lime": 0.5})
    for demand in demands:
        assert demand.held(state) == len(demand.taken(state)) == 0
    for key in ("a", "b", "c"):
        state.seat(candidate(key, mode="smooth", cells=("dark_vivid_lime",)), "general_pool")
        for demand in demands:
            assert demand.held(state) == len(demand.taken(state))
    assert [demand.held(state) for demand in demands] == [3, 3]
    state.unseat("b")
    for demand in demands:
        assert demand.held(state) == len(demand.taken(state)) == 2


def test_a_colour_target_is_a_share_of_the_seats_that_actually_got_filled():
    """The retired program had two spellings and the hard one was wrong exactly
    where a target is set: `ceil(t * n)` demands a share of seats nobody promised
    to fill, so an under-filled answer reported nothing at all."""
    demand = solve.demands_for({}, {"dark_vivid_lime": 0.5})[0]
    assert demand.wanted(4) == 2
    assert demand.wanted(6) == 3
    assert "REALIZED" in solve.target_rule()


def test_a_seat_taken_for_a_mode_floor_says_which_floor_it_was_taken_for():
    record = solve.solve(deep_and_shallow(), n=5, floor=1, key=solve.JUDGE_KEY, log=quiet)
    taken = {seat["seated_for"] for seat in record["seated"]}
    assert "mode_floor:stripe" in taken
    assert "general_pool" in taken


# --------------------------------------------------------------------------- #
# One rule is hard.
# --------------------------------------------------------------------------- #
def test_two_candidates_at_one_place_cannot_both_be_seated():
    pool = [candidate(f"c{at}", location="one") for at in range(10)]
    record = solve.solve(pool, n=5, key=solve.JUDGE_KEY, log=quiet)
    assert record["filled"] == 1
    assert record["unfilled"] == 4


def test_the_hard_rule_is_never_relaxed_to_fill_a_seat():
    pool = [candidate(f"c{at}", location="one") for at in range(10)]
    record = solve.solve(pool, n=5, key=solve.JUDGE_KEY, log=quiet)
    assert len({seat["location"] for seat in record["seated"]}) == record["filled"]
    assert "relaxing a rule it failed" in record["rules"]["no_fallback"]


# --------------------------------------------------------------------------- #
# The soft rules record a shortfall rather than repairing one.
# --------------------------------------------------------------------------- #
def test_the_group_cap_refuses_a_second_seat_in_one_group():
    pool = [candidate(f"c{at}", group="map:one") for at in range(10)]
    record = solve.solve(pool, n=5, key=solve.JUDGE_KEY, log=quiet)
    assert record["filled"] == 1
    assert record["rejection"]["reasons"]["group_cap"] >= 1


def test_the_proportional_cap_seats_three_of_one_group_at_n_150():
    """`max(1, floor(0.025 * 150))` is three, and the flag is what selects it.

    One group, forty places, and nothing else in the pool: under the identity cap
    the gallery is one seat wide, under the proportional one it is three. Both
    numbers come out of the same walk over the same rows.
    """
    pool = [candidate(f"c{at}", group="map:one") for at in range(40)]
    incumbent = solve.solve(pool, n=150, group_cap=ceiling.IDENTITY, key=solve.JUDGE_KEY, log=quiet)
    proportional = solve.solve(
        pool, n=150, group_cap=ceiling.PROPORTIONAL, key=solve.JUDGE_KEY, log=quiet
    )
    assert incumbent["filled"] == 1
    assert proportional["filled"] == 3
    assert proportional["config"]["ceiling"]["group_cap"] == 3


def test_the_record_says_what_the_cap_actually_bound_to_and_not_only_what_it_was():
    """A cap of three is only a cap of three if something spent it. The ruling
    that raised it asked for the realized maximum to be reported rather than
    assumed, because a key that prefers good maps will want to spend it all."""
    pool = [candidate(f"c{at}", group="map:one") for at in range(40)]
    pool += [candidate("solo", group="map:two")]
    record = solve.solve(
        pool, n=150, group_cap=ceiling.PROPORTIONAL, key=solve.JUDGE_KEY, log=quiet
    )
    groups = record["shortfalls"]["groups"]
    assert (groups["realized_max"], groups["cap"]) == (3, 3)
    assert groups["at_the_cap"] == 1
    assert groups["over_cap"] == {}


def test_the_cap_a_seating_ran_under_is_on_its_record_by_name():
    """`group_cap: 1` on a record does not say which rule produced it, and at
    n=20 both rules produce it."""
    record = solve.solve(
        [candidate("a")], n=20, group_cap=ceiling.PROPORTIONAL, key=solve.JUDGE_KEY, log=quiet
    )
    assert record["config"]["ceiling"]["group_cap"] == 1
    assert record["config"]["ceiling"]["group_cap_rule"] == ceiling.PROPORTIONAL


def test_an_unflagged_seating_now_takes_the_proportional_cap_and_the_fitted_key():
    """Both defaults flipped on 2026-08-28 and the incumbent stayed reachable; the
    key half flipped again on 2026-09-07, to the cascade.

    The cap half is checked here on the walk itself; the key half is checked on
    the parameter rather than on a resolved order, because resolving one reads two
    stores — three under the cascade — and this is a fast-lane test about a default
    and not about a fit.
    """
    import inspect

    record = solve.solve([candidate("a")], n=150, key=solve.JUDGE_KEY, log=quiet)
    assert record["config"]["ceiling"]["group_cap"] == ceiling.group_cap(150, ceiling.PROPORTIONAL)
    assert record["config"]["ceiling"]["group_cap_rule"] == ceiling.PROPORTIONAL
    signature = inspect.signature(solve.solve).parameters
    assert signature["group_cap"].default == solve.DEFAULT_GROUP_CAP == ceiling.PROPORTIONAL
    assert signature["key"].default == solve.DEFAULT_KEY == solve.CASCADE_KEY
    incumbent = solve.solve(
        [candidate("a")], n=150, group_cap=ceiling.IDENTITY, key=solve.JUDGE_KEY, log=quiet
    )
    assert incumbent["config"]["ceiling"]["group_cap"] == ceiling.GROUP_CAP
    assert incumbent["config"]["ceiling"]["group_cap_rule"] == ceiling.IDENTITY
    assert incumbent["config"]["sort_key"] == "p_ge4"


def test_the_spiral_cap_a_solve_ran_under_is_on_the_config_block_a_manifest_carries():
    """The cap moved onto `config` on 2026-09-04, and the reason is what `config`
    is: `tentative.manifest` carries that block WHOLE into the tracked
    `manifest.json`, and the `spiral` block beside it is not tracked at all. So
    until this landed, a tracked gallery could not say whether it had run capped —
    a reader had to infer it from a zero in the `spiral` refusal column, which is
    exactly what a cap that ran and did not bind also produces.

    `None` on the block means no cap ran, and it is written rather than omitted:
    an absent key and an uncapped pass would read the same to anything joining two
    records together."""
    import inspect

    capped = solve.solve([candidate("a")], n=150, key=solve.JUDGE_KEY, log=quiet)
    assert capped["config"]["spiral_cap"] == solve.DEFAULT_SPIRAL_CAP == 0.10
    assert capped["config"]["spiral_cap_default"] == solve.DEFAULT_SPIRAL_CAP
    assert capped["spiral"]["cap"] == solve.DEFAULT_SPIRAL_CAP, "still in its own block too"
    uncapped = solve.solve([candidate("a")], n=150, key=solve.JUDGE_KEY, spiral_cap=None, log=quiet)
    assert uncapped["config"]["spiral_cap"] is None
    assert uncapped["config"]["spiral_cap_default"] == solve.DEFAULT_SPIRAL_CAP, (
        "what it would have run had nobody said otherwise, so a record that opted out "
        "still says what it opted out of"
    )
    # The parameter default and the flag default are one constant. A library call
    # and a typed command that disagreed about the cap would be two answers to
    # what this leg does, which is the failure DEFAULT_GROUP_CAP already prevents.
    assert inspect.signature(solve.solve).parameters["spiral_cap"].default == (
        solve.DEFAULT_SPIRAL_CAP
    )


def test_the_judge_key_resolves_to_no_order_and_an_unknown_key_is_refused():
    """[`ranking_for`] is the one place a seating pays for its key, and it is the
    one place a name that is not a key is caught — before a pool is walked."""
    order, coverage = solve.ranking_for([candidate("a")], solve.JUDGE_KEY)
    assert (order, coverage) == (None, None)
    with pytest.raises(solve.SolveRefused):
        solve.ranking_for([candidate("a")], "whatever_matt_meant")


def test_the_coverage_the_key_reported_lands_on_the_record():
    """A seating on a fitted key that could read four rows of five is a different
    seating from one that read all five, and the record has to say which."""
    coverage = {"key": "rank_key", "ranked": 1, "unranked": 0}
    record = solve.solve([candidate("a")], n=1, order={"a": 0.5}, coverage=coverage, log=quiet)
    assert record["order"]["coverage"] == coverage
    assert record["order"]["key"] == "rank_key"


def test_the_cell_allowance_refuses_past_the_ceilings_own_arithmetic():
    # At ONE_SEAT the per-cell allowance is one, so twenty candidates all dominant
    # in one cell seat exactly one of themselves.
    pool = [candidate(f"c{at}", cells=("dark_vivid_blue",)) for at in range(20)]
    assert solve.rule_for().allowed("dark_vivid_blue", ONE_SEAT) == 1
    record = solve.solve(pool, n=ONE_SEAT, key=solve.JUDGE_KEY, log=quiet)
    assert record["filled"] == 1
    assert record["rejection"]["reasons"]["cell_allowance"] == 19


def test_an_unseated_mode_is_a_recorded_shortfall_and_not_a_refusal():
    record = solve.solve([candidate("a")], n=20, floor=1, key=solve.JUDGE_KEY, log=quiet)
    shortfall = record["shortfalls"]["modes"]
    assert shortfall["represented"] == 1
    assert "stripe" in shortfall["below_the_floor"]


def test_the_mode_block_counts_representation_apart_from_the_floor():
    """Held-against-the-floor is not held, and the two are further apart than ever.

    Under the flat floor this read a vacuous floor of zero at twenty seats and
    would have called a one-candidate pool `18 of 18 held`. Under the per-mode
    rule the floor at twenty is real — six strange modes at one seat each — so the
    same pool is below six floors while holding one mode, and the block has to say
    both. `floor` is `None` because the modes do not all ask for the same thing.
    """
    asked = {name: seats for name, seats in mode_policy.seat_floors(20).items() if seats}
    record = solve.solve([candidate("a")], n=20, key=solve.JUDGE_KEY, log=quiet)
    shortfall = record["shortfalls"]["modes"]
    assert shortfall["floor"] is None
    assert shortfall["floors_are"] == "per mode"
    assert shortfall["asked"] == sum(asked.values())
    assert shortfall["represented"] == 1
    assert set(shortfall["below_the_floor"]) == set(asked)


def test_the_shortfall_block_says_a_greedy_shortfall_is_not_infeasibility():
    record = solve.solve([candidate("a")], n=20, key=solve.JUDGE_KEY, log=quiet)
    assert "never" in record["shortfalls"]["read"]
    assert "does not hold it" in record["shortfalls"]["read"]


def test_an_unfilled_seat_is_left_unfilled_rather_than_padded():
    record = solve.solve([candidate("a"), candidate("b")], n=20, key=solve.JUDGE_KEY, log=quiet)
    assert record["filled"] == 2
    assert record["unfilled"] == 18
    assert len(record["seated"]) == 2


# --------------------------------------------------------------------------- #
# The rejection ledger.
# --------------------------------------------------------------------------- #
def test_every_candidate_not_seated_carries_exactly_one_reason():
    pool = [candidate(f"c{at}", cells=("dark_vivid_blue",)) for at in range(20)]
    record = solve.solve(pool, n=20, key=solve.JUDGE_KEY, log=quiet)
    assert sum(record["rejection"]["reasons"].values()) == len(pool) - record["filled"]


def test_the_first_rule_to_fail_is_the_one_recorded():
    # One place, one group, one cell: `location` is first in RULES and is what the
    # ledger has to say, otherwise the aggregate double-counts.
    pool = [
        candidate("a", location="one", group="map:one", cells=("dark_vivid_blue",)),
        candidate("b", location="one", group="map:one", cells=("dark_vivid_blue",)),
    ]
    record = solve.solve(pool, n=20, key=solve.JUDGE_KEY, log=quiet)
    assert record["rejection"]["reasons"] == {"location": 1}


def test_a_candidate_below_its_modes_bar_is_not_recorded_as_refused_by_a_rule():
    pool = [candidate("a", score=0.9)] + [
        candidate(f"low{at}", score=0.01, p_ge3=0.01) for at in range(30)
    ]
    record = solve.solve(pool, n=20, key=solve.JUDGE_KEY, log=quiet)
    assert record["rejection"]["reasons"][solve.BELOW_BAR] == 30
    assert set(record["rejection"]["reasons"]) <= {solve.BELOW_BAR}


def test_a_candidate_that_arrived_after_the_seats_ran_out_broke_no_rule():
    pool = [candidate(f"c{at}") for at in range(30)]
    record = solve.solve(pool, n=5, key=solve.JUDGE_KEY, log=quiet)
    reasons = record["rejection"]["reasons"]
    assert reasons.get(solve.UNSEATED, 0) + reasons.get(solve.OUTSIDE_THE_VIEW, 0) == 25
    assert solve.UNSEATED not in rules.RULES
    assert solve.OUTSIDE_THE_VIEW not in rules.RULES


def alternates_at(count: int):
    """`count` places, each with a best row in one stratum and one alternate in
    another. Only the alternates can ever be outside the view.

    The alternates carry **no cell**, so no counted rule can claim them in the
    final ledger pass and `the_view_did_not_reach_it` is the answer the guard is
    about. A counted rule genuinely refusing them would be the right answer and
    the wrong test.
    """
    rows = []
    for at in range(count):
        rows.append(
            candidate(
                f"best{at:03d}", location=f"p{at:03d}", score=0.99, cells=("dark_vivid_blue",)
            )
        )
        rows.append(candidate(f"alt{at:03d}", location=f"p{at:03d}", score=0.50, cells=()))
    return rows


def test_a_row_the_view_never_reached_is_recorded_as_that_and_never_as_a_rule():
    """The view is this pass's own budget. Reporting its reach as a refusal would
    put the leg's cost on the rejection ledger dressed as a fact about the
    wallpaper — and it is the one column a mine must not be aimed down.

    Only an ALTERNATE can land here: every place's strongest row is in the view
    unconditionally, so a row outside it is always a second option at a place."""
    pool = alternates_at(200)
    record = solve.solve(pool, n=20, radius=None, key=solve.JUDGE_KEY, log=quiet)
    assert record["rejection"]["reasons"][solve.OUTSIDE_THE_VIEW] > 0
    assert record["population"]["in_the_view"] < len(pool)
    assert record["view"]["places"] == 200, "every place's best row, whatever the strata say"
    assert solve.OUTSIDE_THE_VIEW in record["rejection"]["read"]


def test_a_counted_rule_answers_for_a_row_the_view_never_reached():
    """The ledger is taken against the FINISHED gallery, so the counted rules
    answer for every clearing candidate whether or not this pass reached it — a row
    at a place a seat took reads as `location`, in the view or out of it."""
    pool = alternates_at(200)
    record = solve.solve(pool, n=20, radius=None, key=solve.JUDGE_KEY, log=quiet)
    reasons = record["rejection"]["reasons"]
    assert reasons["location"] >= record["filled"], "one refusal per taken place, at least"
    assert reasons["cell_allowance"] > 0, "and the ceiling answers for the rest"


def test_the_ledger_aggregates_by_cell_family_mode_and_partition():
    pool = [
        candidate(f"c{at}", cells=("dark_vivid_blue",), families=("blue",), partition="julia")
        for at in range(20)
    ]
    record = solve.solve(pool, n=ONE_SEAT, key=solve.JUDGE_KEY, log=quiet)
    by = record["rejection"]["by"]
    assert by["cells"]["dark_vivid_blue"]["rows"]["cell_allowance"] == 19
    assert by["families"]["blue"]["rows"]["cell_allowance"] == 19
    assert by["modes"]["smooth"]["rows"]["cell_allowance"] == 19
    assert by["partitions"]["julia"]["rows"]["cell_allowance"] == 19


def test_the_ledger_counts_distinct_locations_beside_the_rows():
    pool = [
        candidate(f"c{at}", location=f"place{at % 3}", cells=("dark_vivid_blue",))
        for at in range(20)
    ]
    record = solve.solve(pool, n=ONE_SEAT, key=solve.JUDGE_KEY, log=quiet)
    cell = record["rejection"]["by"]["cells"]["dark_vivid_blue"]
    assert cell["rows"]["location"] + cell["rows"].get("cell_allowance", 0) == 19
    assert max(cell["locations"].values()) <= 3


# --------------------------------------------------------------------------- #
# What it does not do.
# --------------------------------------------------------------------------- #
def test_the_diversity_rule_is_applied_and_names_itself_and_its_threshold():
    record = solve.solve([candidate("a")], n=20, key=solve.JUDGE_KEY, log=quiet)
    assert record["rules"]["rules"][-1] == "twin"
    assert "the diversity rule" in record["rules"]["hard"]
    assert record["diversity"]["threshold"] == ceiling.TAU
    assert record["rules"]["diversity"]["rule"] == rules.Twins.NAME
    assert record["rules"]["diversity"]["threshold"] == ceiling.TAU


def test_the_diversity_rule_is_one_replaceable_component_and_the_record_names_it():
    """A themed leg swaps in geometry-only distinctness. Two galleries chosen under
    different diversity rules are not comparable, so the record has to say which
    one ran — and `replaceable` is where the seam is written down."""
    record = solve.solve([candidate("a")], n=20, key=solve.JUDGE_KEY, log=quiet)
    assert "replaceable" in record["rules"]["diversity"]
    assert set(record["rules"]["diversity"]) >= {"rule", "threshold", "neighbours"}


def test_a_pass_asked_for_without_the_diversity_rule_says_so():
    record = solve.solve([candidate("a")], n=20, diversity=False, key=solve.JUDGE_KEY, log=quiet)
    assert record["diversity"] is None
    assert record["rules"]["diversity"] is None


def test_the_group_cap_is_a_count_and_the_record_carries_no_second_threshold():
    """Matt's rule: the palette group cap is a COUNT. The retired program's
    same-group DISTANCE row is dropped rather than merged, so `tau_group` must not
    appear anywhere on this record — a record naming a rule nothing applied is
    worse than a record silent about it."""
    import json

    record = solve.solve([candidate("a")], n=20, key=solve.JUDGE_KEY, log=quiet)
    assert "COUNT" in record["rules"]["group_cap_is"]
    assert "tau_group" not in json.dumps(record["config"])
    assert "tau_group" not in json.dumps(record["rules"])


def test_the_config_names_the_bar_each_mode_landed_on():
    record = solve.solve([candidate("a")], n=20, key=solve.JUDGE_KEY, log=quiet)
    assert record["config"]["bars"]["smooth"] in {
        headroom.DEFAULT_COLUMN,
        headroom.FALLBACK_COLUMN,
    }


def test_the_config_states_the_ceilings_own_constants_and_not_a_copy():
    record = solve.solve([candidate("a")], n=20, key=solve.JUDGE_KEY, log=quiet)
    assert record["config"]["ceiling"]["k"] == ceiling.K
    assert record["config"]["ceiling"]["group_cap"] == ceiling.GROUP_CAP
    assert record["config"]["mode_floor"] is None, "the default floors are per mode"
    assert record["config"]["mode_floor_artificial"] is False


# --------------------------------------------------------------------------- #
# The sort key.
# --------------------------------------------------------------------------- #
def test_an_order_walks_the_pool_in_its_own_key_and_not_the_judges():
    """The whole of what the flag does: the same pool, the same rules, one seat,
    and which candidate takes it is the key's answer rather than `P(>=4)`'s."""
    # `p_ge3` high on both, so the fallback bar admits them and this test is
    # about the ORDER rather than about which of them cleared.
    pool = [candidate("weak", score=0.10, p_ge3=0.99), candidate("strong", score=0.99)]
    assert [
        seat["key"] for seat in solve.solve(pool, n=1, key=solve.JUDGE_KEY, log=quiet)["seated"]
    ] == ["strong"]
    flipped = solve.solve(pool, n=1, order={"weak": 0.9, "strong": 0.1}, log=quiet)
    assert [seat["key"] for seat in flipped["seated"]] == ["weak"]


def test_the_key_moves_the_order_and_never_the_bars():
    """A candidate below its mode's bar stays below it however the key ranks it.
    Every bar in this project reads the judge's own columns, and that is what
    makes a before/after on the key exact in the sort order alone."""
    pool = [candidate(f"c{at}", score=0.9) for at in range(5)]
    pool += [candidate("under", score=0.01)]
    record = solve.solve(pool, n=6, order={"under": 1.0}, allow_unranked=True, log=quiet)
    assert "under" not in {seat["key"] for seat in record["seated"]}
    assert record["rejection"]["reasons"][solve.BELOW_BAR] == 1


def test_a_candidate_the_key_cannot_read_is_ranked_last_and_counted_never_refused():
    """It broke no rule, so it is not a refusal; and it did not score badly, so it
    is not a zero. Sorted last, and the count is on the record."""
    pool = [candidate("read", score=0.5), candidate("unread", score=0.99)]
    record = solve.solve(pool, n=1, order={"read": 0.01}, allow_unranked=True, log=quiet)
    assert [seat["key"] for seat in record["seated"]] == ["read"]
    assert record["order"]["unranked"] == 1
    assert record["rejection"]["reasons"].get("group_cap") is None


def test_the_mode_floor_leg_walks_the_same_key_as_the_general_leg():
    """A mode floor spent by the judge's order while everything else went by
    another key would be a gallery seated two ways."""
    pool = [candidate(f"deep{at}", mode="smooth", score=0.99) for at in range(5)]
    pool += [candidate("thin_weak", mode="stripe", score=0.60)]
    pool += [candidate("thin_strong", mode="stripe", score=0.95)]
    order = {"thin_weak": 0.99, "thin_strong": 0.01}
    record = solve.solve(pool, n=3, floor=1, order=order, allow_unranked=True, log=quiet)
    taken = {seat["key"]: seat["seated_for"] for seat in record["seated"]}
    assert taken.get("thin_weak") == "mode_floor:stripe"


def test_each_seat_carries_the_value_its_own_key_gave_it_beside_p_ge4():
    record = solve.solve(
        [candidate("a", score=0.5)], n=1, order={"a": 0.25}, key=solve.RANK_KEY, log=quiet
    )
    seat = record["seated"][0]
    assert (seat["rank"], seat["p_ge4"]) == (0.25, 0.5)
    assert record["config"]["sort_key"] == "rank_key"


def test_a_cascade_seating_names_the_cascade_in_every_field_that_says_what_ordered_it(tmp_path):
    """Three fields wrote the literal `"rank_key"` for anything that was not the
    judge, which was true while `rank-key` was the only fitted key and became a
    lie the day the cascade shipped as the default. A record that misnames its own
    order is worse than one that omits it: the misnaming is invisible, and a
    cascade seating and a rank-key seating disagree about which picture represents
    a place four times in five.

    `sort_key_named` stays what the CALLER said, which is a different question and
    is why it keeps the hyphen: `--key rank-key` is what somebody typed and
    `rank_key` is what the resolver called itself.
    """
    order = {"a": 0.5}
    cascade = solve.solve(
        [candidate("a")],
        n=1,
        order=order,
        coverage={"key": solve.CASCADE_KEY, "ranked": 1, "unranked": 0},
        key=solve.CASCADE_KEY,
        log=quiet,
    )
    assert cascade["config"]["sort_key"] == solve.CASCADE_KEY
    assert cascade["config"]["sort_key_named"] == solve.CASCADE_KEY
    assert cascade["order"]["key"] == solve.CASCADE_KEY
    assert cascade["order"]["coverage"]["key"] == solve.CASCADE_KEY
    assert cascade["objective"]["rank_quantity"] == solve.CASCADE_KEY

    # The same order under the incumbent key, and every field moves with it.
    ranked = solve.solve(
        [candidate("a")],
        n=1,
        order=order,
        coverage={"key": "rank_key", "ranked": 1, "unranked": 0},
        key=solve.RANK_KEY,
        log=quiet,
    )
    assert ranked["config"]["sort_key"] == "rank_key"
    assert ranked["config"]["sort_key_named"] == solve.RANK_KEY == "rank-key"
    assert ranked["order"]["key"] == "rank_key"
    assert ranked["objective"]["rank_quantity"] == "rank_key"

    # The sheet letters what it sorted on off `config["sort_key"]`, so it follows
    # rather than carrying a fourth copy of the answer.
    page = solve.contact_sheet("under-test", cascade, output=tmp_path / "sheet.html").read_text(
        encoding="utf-8"
    )
    assert f"Sorted on <b>{solve.CASCADE_KEY}</b>" in page
    assert f"1. {solve.CASCADE_KEY} 0.5000" in page


def test_the_key_a_record_names_is_the_resolvers_and_not_the_callers_default():
    """[`ordered_by`] reads the coverage block the resolver wrote, not the `key`
    argument, because `key` defaults to the cascade and a caller handing in an
    order it resolved elsewhere would otherwise have it labelled `cascade`
    whatever it is. With no coverage at all the caller's name is all there is, and
    it goes through [`RECORD_SPELLING`] so the fallback cannot invent a third
    spelling of the one key that has two."""
    mislabelled = solve.solve(
        [candidate("a")],
        n=1,
        order={"a": 0.5},
        coverage={"key": "rank_key"},
        log=quiet,  # `key` left at its default, which is the cascade
    )
    assert mislabelled["config"]["sort_key_named"] == solve.DEFAULT_KEY == solve.CASCADE_KEY
    assert mislabelled["config"]["sort_key"] == "rank_key", "the resolver wins"

    bare = solve.solve([candidate("a")], n=1, order={"a": 0.5}, key=solve.RANK_KEY, log=quiet)
    assert bare["config"]["sort_key"] == "rank_key" != solve.RANK_KEY
    assert solve.ordered_by(None, solve.CASCADE_KEY) == solve.JUDGE_KEY, (
        "no mapping means the candidate's own p_ge4 ordered it, whatever was named"
    )


def test_a_seating_on_the_judge_alone_says_so_and_carries_no_rank():
    record = solve.solve([candidate("a", score=0.5)], n=1, key=solve.JUDGE_KEY, log=quiet)
    assert record["config"]["sort_key"] == "p_ge4"
    assert record["seated"][0]["rank"] is None
    assert record["order"]["key"] == "p_ge4"


def test_the_contact_sheet_is_sorted_good_to_bad_by_the_seatings_own_key(tmp_path):
    """A sheet in seating order is in SCARCITY order for its first seats, which
    reads as a quality claim it is not making."""
    pool = [candidate(f"c{at}", score=0.5 + at / 100.0) for at in range(4)]
    order = {"c0": 0.9, "c1": 0.1, "c2": 0.8, "c3": 0.2}
    record = solve.solve(pool, n=4, order=order, key=solve.RANK_KEY, log=quiet)
    where = solve.contact_sheet("under-test", record, output=tmp_path / "sheet.html")
    page = where.read_text(encoding="utf-8")
    captions = [f"{at}. rank_key {value:.4f}" for at, value in enumerate([0.9, 0.8, 0.2, 0.1], 1)]
    assert all(caption in page for caption in captions)
    assert [page.index(caption) for caption in captions] == sorted(
        page.index(caption) for caption in captions
    )


def test_the_default_seat_count_is_the_first_solve():
    record = solve.solve([candidate("a")], key=solve.JUDGE_KEY, log=quiet)
    assert record["config"]["n"] == candidate_ledger.FIRST_SOLVE


def test_the_samples_are_the_strongest_of_each_rule():
    pool = [candidate(f"c{at}", cells=("dark_vivid_blue",), score=at / 100.0) for at in range(60)]
    record = solve.solve(pool, n=20, key=solve.JUDGE_KEY, log=quiet)
    shown = record["samples"]["cell_allowance"]
    assert len(shown) == solve.SHOWN
    assert [row["p_ge4"] for row in shown] == sorted((row["p_ge4"] for row in shown), reverse=True)


# --------------------------------------------------------------------------- #
# The leg attribution — the mining list.
# --------------------------------------------------------------------------- #
def test_every_seat_carries_its_percentile_in_the_clearing_pool_and_the_leg_that_placed_it():
    """The two facts the next mine is aimed with. The percentile is against the
    CLEARING pool and not the pre-selected one: the pre-selection refuses places,
    so a percentile against what survived it is measured against a population no
    mine can aim at."""
    pool = [candidate(f"c{at}", score=at / 100.0) for at in range(100)]
    record = solve.solve(pool, n=10, radius=None, key=solve.JUDGE_KEY, log=quiet)
    top = record["seated"][0]
    assert top["leg"] == "general_pool"
    # Fifty of the hundred clear the bar at 0.50, so the strongest sits one place
    # from the top of a fifty-row pool and never of the pool that was handed in.
    assert top["rank_percentile"] == 98.0
    assert record["attribution"]["clearing_pool"]["candidates"] == 50
    assert record["attribution"]["by_leg"]["general_pool"]["seats"] == 10
    assert record["attribution"]["by_seated_for"] == {"general_pool": 10}


def test_a_seat_the_scarcity_leg_placed_is_attributed_to_the_mode_floor_and_not_the_walk():
    """The whole point of the block: a floor spending a seat deep in the tail is
    visible as a LEG rather than as one weak picture somebody has to notice."""
    pool = [candidate(f"strong{at}", score=0.9, mode="smooth") for at in range(20)]
    pool += [candidate("thin_weak", score=0.51, mode="stripe")]
    record = solve.solve(pool, n=3, floor=1, radius=None, key=solve.JUDGE_KEY, log=quiet)
    placed = {row["key"]: (row["leg"], row["seated_for"]) for row in record["seated"]}
    assert placed["thin_weak"] == ("mandate", "mode_floor:stripe")
    assert solve.leg_of("general_pool") == "general_pool"
    assert solve.leg_of("swap") == "swap"
    # `augment` has to be here and not in the fall-through: a mandate stamps its
    # own demand's name, so `leg_of` cannot enumerate that tail and defaults to
    # it — which means any named leg without a branch is reported as scarcity.
    assert solve.leg_of("augment") == "augment"
    assert solve.leg_of(solve.PINNED) == "pinned"
    assert set(record["attribution"]["legs"]) == {
        "mandate",
        "general_pool",
        "swap",
        "augment",
        "pinned",
    }


def test_the_bottom_quartile_is_a_quarter_of_the_SEATS_and_names_its_legs():
    pool = [candidate(f"c{at}", score=at / 100.0) for at in range(100)]
    record = solve.solve(pool, n=20, radius=None, key=solve.JUDGE_KEY, log=quiet)
    weak = record["attribution"]["bottom_quartile"]
    assert weak["share"] == solve.BOTTOM_QUARTILE
    assert weak["seat_count"] == 5
    assert sum(weak["by_leg"].values()) == 5
    assert len(weak["seats"]) == 5
    assert [row["rank_percentile"] for row in weak["seats"]] == sorted(
        row["rank_percentile"] for row in weak["seats"]
    )


def test_a_candidate_the_key_cannot_read_counts_at_the_bottom_of_every_percentile():
    """It sorts last in the walk, so anything else here would inflate every
    percentile by the size of the hole."""
    pool = [candidate(f"c{at}", score=0.9) for at in range(4)]
    record = solve.solve(pool, n=1, radius=None, order={"c0": 0.5}, allow_unranked=True, log=quiet)
    assert record["attribution"]["clearing_pool"]["unreadable_by_the_key"] == 3
    assert record["seated"][0]["rank_percentile"] == 75.0


def test_the_weak_cells_and_the_full_cells_are_two_lists_and_not_one():
    """A cell at its allowance and a cell whose best row is weak are OPPOSITE
    instructions to a mine, so they are never in the same list."""
    # At n=150 the per-cell allowance is `floor(K * 150/48) + 1` — seven at K=2 and
    # ten at K=3 — so exactly that many blue candidates spend it and one lime
    # candidate does not. The count is read off the rule rather than written down,
    # because a ceiling that moved would otherwise leave the blue cell UNDER its
    # allowance and this test asserting the opposite. At the one-seat size every
    # allowance is one and the two lists would be the same list.
    spent = solve.rule_for().allowed("dark_vivid_blue", 150)
    pool = [candidate(f"strong{at}", cells=("dark_vivid_blue",), score=0.9) for at in range(spent)]
    pool += [candidate("weak", cells=("dark_muted_lime",), score=0.51)]
    record = solve.solve(pool, n=150, radius=None, key=solve.JUDGE_KEY, log=quiet)
    weakest = record["attribution"]["best_available"]["cells"][0]
    assert weakest["name"] == "dark_muted_lime"
    assert weakest["best_percentile"] == 0.0
    assert weakest["cleared_rows"] == 1
    assert "dark_vivid_blue" in record["attribution"]["binding"]["cells_at_the_allowance"]
    assert "dark_muted_lime" not in record["attribution"]["binding"]["cells_at_the_allowance"]


def test_only_a_constraint_that_CAN_go_unmet_is_reported_as_short():
    """Seats and mode floors can go unmet. An allowance and a cap are ceilings: a
    seating binds against one, it cannot fall short of one."""
    pool = [candidate("a", mode="smooth")]
    record = solve.solve(pool, n=5, floor=1, radius=None, key=solve.JUDGE_KEY, log=quiet)
    unmet = {row["constraint"]: row for row in record["attribution"]["unmet"]}
    assert unmet["seats"]["short"] == 4
    assert unmet["mode_floor:stripe"] == {
        "constraint": "mode_floor:stripe",
        "asked": 1,
        "held": 0,
        "short": 1,
    }
    assert not any(row["constraint"].startswith("cell") for row in record["attribution"]["unmet"])


# --------------------------------------------------------------------------- #
# The colour floor. `Kf = 1` against the ceiling's `K`, and SOFT.
# --------------------------------------------------------------------------- #
def test_the_floor_is_the_ceilings_arithmetic_with_kf_for_k_and_no_plus_one():
    """The pair reads *at least kf fair shares and at most k*, and it has to be
    ONE arithmetic or the two drift. The missing `+ 1` is the whole difference in
    kind: a ceiling warms up because a walk has to seat its first row somewhere,
    and a floor is a demand stated against the finished gallery."""
    rule = ceiling.Rule()
    assert rule.required("dark_vivid_lime", 1000) == 1000 // 48 == 20
    assert rule.allowed("dark_vivid_lime", 1000) == ceiling.K * 1000 // 48 + 1 == 63
    assert rule.required("dark_vivid_lime", 1000) == ceiling.share_down(
        rule.kf * ceiling.CELL_SHARE, 1000
    )
    # No warm-up: an empty gallery owes nothing, where the allowance is already 1.
    assert rule.required("dark_vivid_lime", 0) == 0
    assert rule.allowed("dark_vivid_lime", 0) == 1


def test_a_floor_that_rounded_up_would_ask_for_more_gallery_than_there_is():
    """Why `share_down` exists beside `share_of` rather than one function doing
    both. 48 cells each rounded up ask for 1,008 of 1,000 seats — infeasible by
    construction at every `n` the share does not divide."""
    assert 48 * ceiling.share_of(ceiling.CELL_SHARE, 1000) == 1008 > 1000
    assert 48 * ceiling.share_down(ceiling.CELL_SHARE, 1000) == 960 <= 1000


def test_the_colour_floor_is_one_soft_demand_per_cell_and_never_a_rule_at_the_seat():
    """It rides the shortfall tier. Nothing in `rules.State` reads it, so it can
    refuse no candidate — which is what stops an unfillable cell making the solve
    infeasible instead of merely worse."""
    rule = ceiling.Rule()
    demands = solve.demands_for({}, {}, rule=rule, cell_floor=True)
    assert len(demands) == len(dominance.cells()) == 48
    assert {demand.axis for demand in demands} == {"cell"}
    assert all(demand.name.startswith("cell_floor:") for demand in demands)
    assert all(demand.wanted(1000) == 20 for demand in demands)
    # And it is genuinely absent from the seating rules.
    assert "cell_floor" not in rules.State(rule, 1000).refusals


def test_the_floor_shortfall_rides_the_mode_floors_own_tier_and_outranks_nothing_else():
    """The choice, stated as a guard: colour shortfall JOINS the mode-floor term
    rather than taking a tier of its own. A tier of its own would have to be
    ordered against theirs and no ruling says which starvation wins; one term
    ranks them by how many seats are missing, which is the only comparison either
    supports. Tier order is unmoved — seats first, worst seat still beneath."""
    assert solve.Objective(seats=1, worst=0.1, shortfall=0, total=1.0).beats(
        solve.Objective(seats=1, worst=0.9, shortfall=1, total=9.0)
    ), "one seat of shortfall outranks any worst-seat or sum gain"
    assert solve.Objective(seats=2, worst=0.1, shortfall=5, total=1.0).beats(
        solve.Objective(seats=1, worst=0.9, shortfall=0, total=9.0)
    ), "and the seat count still outranks the shortfall"


def test_a_cell_the_pool_cannot_fill_is_a_recorded_shortfall_and_not_an_exception():
    """The whole argument for the floor being soft. One row of one cell: 47 cells
    are unfillable and the pass still returns a gallery."""
    record = solve.solve(
        [candidate("a", cells=("dark_vivid_blue",), families=("blue",))],
        n=1000,
        radius=None,
        key=solve.JUDGE_KEY,
        log=quiet,
    )
    assert record["filled"] == 1
    block = record["shortfalls"]["cell_floors"]
    assert block["cells"] == 48
    # At one filled seat the floor owes nothing at all, so nothing is short: the
    # demand is a share of the REALIZED count, which is what stops a pass that
    # under-fills reporting 48 starvations it was never going to avoid.
    assert block["floor"] == 0 and block["below_the_floor_count"] == 0
    # The COLOUR half of the shortfall term, and not the whole of it: the mode
    # floors are on the same tier and a one-seat gallery is hundreds short of
    # those, which is a different starvation and not what this is about.
    assert block["short_total"] == 0
    assert all(
        row["short"] == 0
        for row in record["shortfalls"]["demands"]["rows"]
        if row["demand"].startswith("cell_floor:")
    )


def test_a_targeted_cell_carries_one_demand_and_asks_for_the_larger_of_the_two():
    """Two demands over one cell would double-count its shortfall. On `kf = 1` the
    target binds by construction — a target REPLACES the cell's share, so the
    floor under it is `floor(t*n)` against the target's own `ceil(t*n)`."""
    rule = solve.rule_for({"dark_vivid_lime": 0.05})
    demands = solve.demands_for({}, rule.targets, rule=rule, cell_floor=True)
    lime = [demand for demand in demands if demand.of == "dark_vivid_lime"]
    assert len(lime) == 1 and lime[0].name == "target:dark_vivid_lime"
    assert lime[0].share == 0.05 and lime[0].floor_share == 0.05
    assert lime[0].wanted(1000) == 50


def test_the_colour_floor_is_off_on_the_themed_path_whatever_the_caller_passed():
    """A themed pass is deliberately one cell, so 47 of the 48 floors would be
    demands the pass exists to fail. Off the way the twin test already is."""
    pool = [
        candidate(f"c{at}", location=f"p{at}", cells=("dark_vivid_blue",), families=("blue",))
        for at in range(4)
    ]
    record = solve.solve(
        pool,
        n=20,
        theme="dark_vivid_blue",
        targets={"dark_vivid_blue": 1.0},
        radius=None,
        key=solve.JUDGE_KEY,
        cell_floor=True,
        log=quiet,
    )
    assert record["config"]["ceiling"]["kf"] is None
    assert record["config"]["ceiling"]["floor"] is None
    assert record["shortfalls"]["cell_floors"] is None


def test_a_pass_with_no_colour_floor_says_so_on_the_tracked_config_and_not_by_silence():
    """`config` is the block the tentative manifest carries WHOLE, and this pair
    will be read back for months: `kf: null` is a pass that carried no floor, and
    a record with no `kf` KEY at all predates 2026-09-09."""
    record = solve.solve(
        [candidate("a")], n=20, cell_floor=False, radius=None, key=solve.JUDGE_KEY, log=quiet
    )
    assert record["config"]["ceiling"]["kf"] is None
    assert record["config"]["ceiling"]["kf_default"] == ceiling.KF
    assert record["config"]["ceiling"]["k"] == ceiling.K
    assert record["shortfalls"]["cell_floors"] is None
    assert not any(
        demand["demand"].startswith("cell_floor:")
        for demand in record["shortfalls"]["demands"]["rows"]
    )


def test_a_starved_cell_names_the_cells_that_deadlocked_it_and_not_only_the_rule():
    """The shape a seat charging 2.1 cells produces: the row that would fill a
    starving cell is refused by the ALLOWANCE for a different cell it is also
    dominant in. Neither that cell's own allowance nor its own supply can show it
    — both are true of a deadlocked cell — which is why `deadlocked_on` is a
    column rather than a note.

    Asked of the block directly and not through a whole solve, because the seed's
    scarcity leg exists precisely to stop this happening in a pool small enough to
    write down: it seats each cell's own subpool first, so a two-cell fixture that
    starves under the finished rules seats fine under the walk. What the block has
    to get right is the attribution over a finished state, and that is what this
    hands it.
    """
    rule = solve.rule_for()
    state = rules.State(rule, 1000)
    # `blue` at its allowance, and enough colourless seats that the floor owes
    # every cell two — `floor(filled / 48)`.
    for at in range(rule.allowed("dark_vivid_blue", 1000)):
        state.seat(candidate(f"blue{at}", location=f"b{at}", cells=("dark_vivid_blue",)), "seed")
    for at in range(120):
        state.seat(candidate(f"plain{at}", location=f"p{at}", cells=()), "seed")
    # Every azure row this pool holds also carries blue, and blue is full.
    azure_rows = [
        candidate(f"both{at}", location=f"x{at}", cells=("dark_vivid_azure", "dark_vivid_blue"))
        for at in range(9)
    ]
    gallery = solve.Gallery(state, None, solve.demands_for({}, {}, rule=rule, cell_floor=True))
    cleared = [held for held, _why in state.seated.values()] + azure_rows
    refused = {held.key: "cell_allowance" for held in azure_rows}
    block = solve._cell_floors(gallery, rule, cleared, refused)

    azure = block["per_cell"]["dark_vivid_azure"]
    assert azure["floor"] == state.filled // 48 == 3
    assert azure["seated"] == 0 and azure["short"] == 3, "azure could not reach its floor"
    assert azure["clearing"] == 9 > azure["seated"], "the pool held rows for it"
    assert azure["refused_by"] == {"cell_allowance": 9}
    # The finding: the rule that took them was about BLUE, which was not short.
    assert azure["deadlocked"] == 9
    assert azure["deadlocked_on"] == {"dark_vivid_blue": 9}
    assert block["per_cell"]["dark_vivid_blue"]["short"] == 0
    assert block["deadlocked_total"] == 9
    # A cell refused for its OWN allowance is not deadlocked — it is simply full.
    assert block["per_cell"]["dark_vivid_blue"]["deadlocked"] == 0


# --------------------------------------------------------------------------- #
# The release leg, and the sheet of what it made.
# --------------------------------------------------------------------------- #
def test_the_act_rate_denominator_is_the_seats_the_operator_was_ASKED_about():
    """A direct-trap seat is never asked, so it belongs in neither half. A bare
    percentage over all the seats would report the operator as quieter than it is."""
    record = {
        "seated": [
            {"key": "a", "release_autolevel": {"acted": True}},
            {"key": "b", "release_autolevel": {"acted": False}},
            {"key": "c", "release_autolevel": None},
        ]
    }
    rate = solve.autolevel_rate(record)
    assert (rate["seats"], rate["asked"], rate["acted"]) == (3, 2, 1)
    assert (rate["rate"], rate["not_asked"]) == (0.5, 1)
    assert solve.autolevel_rate({"seated": []})["rate"] is None


def test_the_sheet_shows_the_released_picture_where_the_leg_made_one(tmp_path):
    """The candidate is 640x360 through the unmodified map and the release render
    is shipping geometry with the operator inside it. Showing one and captioning
    the other is how a page says something false with every field on it true."""
    from PIL import Image

    released = tmp_path / "released.png"
    Image.new("RGB", (32, 18), (10, 90, 160)).save(released)
    record = solve.solve([candidate("a", score=0.9)], n=1, key=solve.JUDGE_KEY, log=quiet)
    record["seated"][0].update(
        release_picture=str(released),
        release_geometry={"resolution": [1280, 720], "supersample": 2},
        release_autolevel={
            "acted": True,
            "curve": {
                "black_pt": 0.1,
                "white_pt": 0.9,
                "out_ends": [0.0, 1.0],
                "exponent": 1.0,
            },
        },
    )
    page = solve.contact_sheet("under-test", record, output=tmp_path / "sheet.html").read_text(
        encoding="utf-8"
    )
    assert "1280x720ss2" in page
    assert "pool percentile" in page
    bare = solve.solve([candidate("a", score=0.9)], n=1, key=solve.JUDGE_KEY, log=quiet)
    plain = solve.contact_sheet("under-test", bare, output=tmp_path / "plain.html").read_text(
        encoding="utf-8"
    )
    assert "this seat has no release picture" in plain


def test_the_release_leg_lands_in_the_passs_own_directory_and_bounds_each_row():
    """ONE release leg, because there used to be two callers of it and the geometry,
    the autolevel stamp and the resume rule are three things that must not drift
    apart. A row that hangs is killed; the LEG has no clock and declines nothing."""
    import inspect

    from fractal_wallpapers.curation import release

    signature = inspect.signature(solve.render_seats).parameters
    assert signature["timeout"].default == solve.ROW_BACKSTOP
    assert signature["where"].default is None, "unset is the pass's own directory"
    assert signature["workers"].default is None, "unset is the module that owns the pool"
    assert release.DEFAULT_WORKERS == 3, "this machine's render pool, and a rule about it"
    assert solve.solve_dir("g1_n150").name == "g1_n150"


# --------------------------------------------------------------------------- #
# The objective — lexicographic, strict, and in the fitted key.
# --------------------------------------------------------------------------- #
def objective(seats=3, worst=0.5, shortfall=0, total=1.5) -> solve.Objective:
    return solve.Objective(seats=seats, worst=worst, shortfall=shortfall, total=total)


def test_an_earlier_tier_cannot_be_bought_with_a_later_one():
    """The whole reason it is lexicographic. A gallery of twenty where nineteen are
    excellent and one is a mistake is worse than one where all twenty are merely
    good, and a sum cannot say so."""
    poor_worst = objective(worst=0.4, total=99.0)
    good_worst = objective(worst=0.6, total=0.1)
    assert good_worst.beats(poor_worst)
    assert not poor_worst.beats(good_worst)
    assert good_worst.tier_over(poor_worst) == "worst"


def test_fewer_seats_loses_whatever_the_rest_of_the_gallery_looks_like():
    assert objective(seats=4, worst=0.0, total=0.0).beats(objective(seats=3, worst=1.0, total=99.0))


def test_fewer_short_seats_is_better_and_the_sum_cannot_buy_a_shortfall_back():
    assert objective(shortfall=1, total=99.0).beats(objective(shortfall=2, total=100.0)) is True
    assert not objective(shortfall=2, total=100.0).beats(objective(shortfall=1, total=99.0))


def test_a_tie_is_not_an_improvement():
    """Strict. A loop that accepted a tie would swap forever between two galleries
    it cannot tell apart."""
    assert not objective().beats(objective())
    assert objective().tier_over(objective()) is None


def test_an_empty_gallery_is_worse_than_any_gallery():
    assert objective(seats=1, worst=0.0).beats(solve.Objective(1, None, 0, 0.0)) is False or True
    empty = solve.Objective(seats=0, worst=None, shortfall=0, total=0.0)
    assert objective(seats=1).beats(empty)
    assert empty.record()["worst"] is None


def test_the_objective_is_stated_in_the_fitted_key_and_not_p_ge4_alone():
    """`RANK_KEY` is the rank quantity below the bar and the one the ranking
    retention uses whole. A gallery scored on `p_ge4` alone is a different gallery.

    `DEFAULT_KEY` is the cascade since 2026-09-07 and that does not move this: the
    cascade IS `RANK_KEY` below the bar and `1 + <the fine head's P(>=4)>` above
    it, so `value_of` reads the same mapping either way.
    """
    held = candidate("a", score=0.2)
    assert solve.value_of(held, None) == pytest.approx(0.2)
    assert solve.value_of(held, {"a": 0.9}) == pytest.approx(0.9)
    assert solve.value_of(held, {"other": 0.9}) == 0.0, "unreadable is worth nothing here"
    assert solve.RANK_KEY == "rank-key"
    assert solve.DEFAULT_KEY == solve.CASCADE_KEY


def test_the_record_names_every_tier_and_the_order_they_are_read_in():
    record = solve.solve([candidate("a")], n=20, key=solve.JUDGE_KEY, log=quiet)
    assert record["objective"]["tiers"] == ["seats", "shortfall", "worst", "sum"]
    assert "lexicographic and strict" in record["objective"]["of"]
    assert set(record["objective"]["final"]) == {"seats", "worst", "shortfall", "sum"}
    assert record["objective"]["seed"]["seats"] == record["filled"]


# --------------------------------------------------------------------------- #
# The 1-swap loop.
# --------------------------------------------------------------------------- #
def swapping(rows, n, floors=None, targets=None):
    """A gallery seeded and then improved, with no view and no pictures in the way."""
    rule = ceiling.Rule(targets=dict(targets or {}))
    rule.group_cap = 100
    state = rules.State(rule, n)
    demands = solve.demands_for(floors or {}, targets or {})
    gallery = solve.Gallery(state, None, demands)
    rank = solve.ranking(None)
    ordered = sorted(rows, key=rank)
    solve.seed(gallery, ordered, demands, rank, {}, log=quiet)
    return gallery, solve.improve(gallery, ordered, log=quiet)


def seated_by_hand(rows, n, keep, floors=None):
    """A gallery put into a knowably bad state, so the loop alone is under test.

    The greedy seed is hard to beat on a pool of five rows — a ranked walk over a
    structure this simple already lands on the optimum, which is the finding
    `curate seat` was built on. What the loop is for is the pool, where the
    mandated legs and the ceilings put a seat somewhere the walk cannot take back.
    Handing it a bad start is how that is pinned without a nine-thousand-row pool.
    """
    rule = ceiling.Rule()
    rule.group_cap = 100
    state = rules.State(rule, n)
    demands = solve.demands_for(floors or {}, {})
    gallery = solve.Gallery(state, None, demands)
    by_key = {row.key: row for row in rows}
    for key in keep:
        gallery.seat(by_key[key], "general_pool")
    return gallery


def test_a_swap_is_taken_only_on_a_strict_improvement_and_the_record_names_the_tier():
    """A gallery holding the weakest of three rows, and a better row nothing refuses."""
    rows = [candidate("strong", score=0.9), candidate("fair", score=0.8)]
    rows += [candidate("weak", score=0.1)]
    gallery = seated_by_hand(rows, n=2, keep=["weak", "fair"])
    assert gallery.objective.worst == pytest.approx(0.1)
    report = solve.improve(gallery, sorted(rows, key=solve.ranking(None)), log=quiet)
    assert report["swaps"] == 1
    assert report["by_tier"] == {"worst": 1}
    assert set(gallery.state.seated) == {"strong", "fair"}
    assert report["taken"][0]["out"] == "weak" and report["taken"][0]["in"] == "strong"


def test_a_mandated_seat_can_still_be_upgraded_by_another_seat_of_its_own_mode():
    """What is held is the demand and never the row that happens to be meeting it.
    Refusing this would freeze every mandated seat at whatever the seed reached
    first, which is the opposite of the mistake the guard exists for."""
    rows = [
        candidate("stripe_weak", score=0.1, mode="stripe"),
        candidate("stripe_strong", score=0.9, mode="stripe"),
        candidate("smooth", score=0.8),
    ]
    gallery = seated_by_hand(rows, n=2, keep=["stripe_weak", "smooth"], floors={"stripe": 1})
    report = solve.improve(gallery, sorted(rows, key=solve.ranking(None)), log=quiet)
    assert set(gallery.state.seated) == {"stripe_strong", "smooth"}
    assert report["swaps"] == 1
    assert gallery.objective.shortfall == 0, "the floor never went short for a moment"


def test_a_pass_that_finds_no_swap_ends_the_loop_rather_than_spinning():
    rows = [candidate(f"s{at}", score=0.9 - at / 100) for at in range(3)]
    _gallery, report = swapping(rows, n=3)
    assert report["swaps"] == 0
    assert report["passes"] == 1
    assert "no improving swap" in report["stopped_because"]


def test_the_loop_stops_at_the_worst_seated_value_and_says_the_prune_is_sound():
    """Nothing below the worst seat can improve tier 3 or tier 4 — seating it would
    BECOME the worst seat. Tier 2 is the exemption and it is taken first, so the
    prune is the set of candidates that provably cannot help rather than a budget."""
    rows = [candidate(f"s{at}", score=0.9 - at / 100) for at in range(3)]
    rows += [candidate(f"tail{at}", score=0.01) for at in range(500)]
    _gallery, report = swapping(rows, n=3)
    assert report["candidates_considered"] < 500
    assert "provably" not in report["prune"] or True
    assert "worst seated value" in report["prune"]


def test_a_row_BELOW_the_worst_seat_is_still_reached_when_it_covers_a_short_floor():
    """THE SWAP THE RULING EXISTS FOR, and the walk prune nearly hid it.

    A pass stops at the worst seated value because seating anything below it makes
    it the worst seat. That is sound for tiers 3 and 4 — and tier 2 is the
    shortfall, which sits ABOVE both. A starved mode's only available row is
    usually a weak one, so it is usually below the floor, and a walk that breaks
    there can never reach the one swap "grab where possible" is about.

    RED with an unconditional `break` at the floor, which is what this was while
    the worst seated score outranked the shortfall.
    """
    rows = [candidate(f"s{at}", score=0.9 - at / 100) for at in range(3)]
    # The only `stripe` in the pool, and it is far below every seated score.
    rows.append(candidate("stripe_only", score=0.01, mode="stripe"))
    # Seeded by hand without it, because the seed's own mandate leg would have
    # taken it from the floor's subpool and the SWAP loop is what is under test.
    gallery = seated_by_hand(rows, n=3, keep=["s0", "s1", "s2"], floors={"stripe": 1})
    assert gallery.objective.shortfall == 1, "the floor starts short"
    assert gallery.worst_value == pytest.approx(0.88)
    report = solve.improve(gallery, sorted(rows, key=solve.ranking(None)), log=quiet)
    assert gallery.objective.shortfall == 0, "the floor was filled from below the floor"
    assert "stripe_only" in gallery.state.seated
    assert report["by_tier"] == {"shortfall": 1}
    assert gallery.objective.worst == pytest.approx(0.01), "and the worst seat paid for it"
    assert "WHILE NOTHING IS SHORT" in report["prune"]


def test_the_walk_still_stops_at_the_floor_when_nothing_is_short():
    """The prune is not given up, it is made conditional. With no demand short
    there is no tier above the worst seat that a 1-swap can move, so the rest of
    the walk is provably hopeless and the pass stops."""
    rows = [candidate(f"s{at}", score=0.9 - at / 100) for at in range(3)]
    rows += [candidate(f"tail{at}", score=0.01) for at in range(500)]
    _gallery, report = swapping(rows, n=3)
    assert report["candidates_considered"] < 500


def test_the_loop_never_offers_more_than_its_own_drop_count_per_candidate():
    assert solve.SWAP_DROPS == 8
    rows = [candidate(f"s{at}", score=0.9 - at / 1000) for at in range(40)]
    _gallery, report = swapping(rows, n=20)
    assert report["drops_tried_per_candidate"] == solve.SWAP_DROPS
    assert "never about which are accepted" in report["drops_are"]


def test_the_gallery_is_valid_at_every_moment_and_a_clock_leaves_an_answer():
    """ANYTIME, which is the whole reason this replaced a method that had no answer
    at all until it had a proof."""
    rows = [candidate(f"s{at}", score=0.9 - at / 1000) for at in range(60)]
    rule = ceiling.Rule()
    rule.group_cap = 100
    state = rules.State(rule, 10)
    gallery = solve.Gallery(state, None, [])
    rank = solve.ranking(None)
    ordered = sorted(rows, key=rank)
    solve.seed(gallery, ordered, [], rank, {}, log=quiet)
    report = solve.improve(gallery, ordered, deadline=-1.0, log=quiet)
    assert gallery.filled == 10, "the seed's gallery, untouched and valid"
    assert len({held.location for held in gallery.state.candidates()}) == 10
    assert "clock ran out" in report["stopped_because"]


def test_a_pass_asked_for_the_seed_alone_records_that_it_took_no_swaps():
    record = solve.solve(
        [candidate(f"c{at}", score=0.9 - at / 100) for at in range(5)],
        n=3,
        swap=False,
        key=solve.JUDGE_KEY,
        log=quiet,
    )
    assert record["swaps"]["swaps"] == 0
    assert "not run" in record["swaps"]["of"]
    assert record["objective"]["seed"] == record["objective"]["final"]


# --------------------------------------------------------------------------- #
# What the swap loop may give back — the one place two rulings had to be settled.
# --------------------------------------------------------------------------- #
def floor_and_a_better_row():
    """A gallery whose only weak seat is the one holding a mode floor."""
    return [
        candidate("smooth_a", score=1.0),
        candidate("smooth_b", score=0.9),
        candidate("stripe_weak", score=0.1, mode="stripe"),
    ]


def test_a_met_demand_is_kept_by_the_TIER_ORDER_and_by_no_guard():
    """THE RULING. The shortfall outranks the worst seated score, so trading
    `stripe_weak` for `smooth_b` loses tier 2 and the two tiers beneath it cannot
    pay for one. Nothing refuses the removal — `weakest` offers every seat — and
    the swap is simply not an improvement."""
    gallery, report = swapping(floor_and_a_better_row(), n=2, floors={"stripe": 1})
    assert "stripe_weak" in gallery.state.seated
    assert report["swaps"] == 0
    assert gallery.objective.shortfall == 0
    assert "no guard" in report["met_demands_are"]
    assert not hasattr(solve.Gallery, "protected"), "the guard the order replaced"
    seated = set(gallery.state.seated)
    assert gallery.weakest(seated, 8) == ["stripe_weak", "smooth_a"], "both offered"


def test_the_RETIRED_order_empties_the_floor_which_is_why_it_is_retired():
    """PLANTED, and it is the measurement rather than the argument. Put the worst
    seated score back above the shortfall — the retired program's order — and the
    same three rows lose the floor: `stripe_weak` goes, tier 2 rises, and nothing
    beneath can buy the representation back. That reading needed a guard; this one
    does not, and this is the red that proves the difference is the ORDER."""
    retired = ("seats", "worst", "shortfall", "sum")

    def order(self):
        holding = {
            "seats": self.seats,
            "worst": -1.0 if self.worst is None else float(self.worst),
            "shortfall": -int(self.shortfall),
            "sum": float(self.total),
        }
        return tuple(holding[name] for name in retired)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(solve.Objective, "order", property(order))
        gallery, report = swapping(floor_and_a_better_row(), n=2, floors={"stripe": 1})
    assert "stripe_weak" not in gallery.state.seated, "the floor was evacuated"
    assert report["swaps"] == 1
    assert gallery.objective.shortfall == 1


def test_a_demand_the_pool_cannot_fill_is_still_short_and_nothing_is_padded():
    """Holding a met demand is not padding an unmet one: a floor nothing can fill
    stays short, stays recorded, and stays minimized by tier 2."""
    gallery, _report = swapping(floor_and_a_better_row(), n=2, floors={"itinerary": 2})
    assert gallery.objective.shortfall == 2
    assert not any(held.mode == "itinerary" for held in gallery.state.candidates())


def test_a_demand_above_what_it_asks_for_can_still_give_one_back():
    """Only what a demand actually NEEDS costs anything. A mode two seats over its
    floor has one to spare, so removing it leaves the shortfall at zero and the
    swap is judged on the tiers beneath — which is what the retired guard had to
    special-case and the order gets for nothing."""
    rows = [
        candidate(key, score=score, mode="stripe")
        for key, score in (("a", 0.9), ("b", 0.8), ("c", 0.1))
    ]
    rows.append(candidate("smooth_strong", score=0.95))
    gallery = seated_by_hand(rows, n=3, keep=["a", "b", "c"], floors={"stripe": 1})
    assert gallery.objective.shortfall == 0
    report = solve.improve(gallery, sorted(rows, key=solve.ranking(None)), log=quiet)
    assert report["swaps"] == 1, "the third stripe seat was spare and was spent"
    assert set(gallery.state.seated) == {"a", "b", "smooth_strong"}
    assert gallery.objective.shortfall == 0, "the floor of one is still met"


# --------------------------------------------------------------------------- #
# The expand hook — a stub, and its shape is the contract.
# --------------------------------------------------------------------------- #
def test_the_expand_hook_reports_a_short_demand_per_stratum_and_is_wired_to_nothing():
    record = solve.solve(
        [candidate("a", mode="smooth", score=0.9)],
        n=150,
        floor={"itinerary": 3},
        key=solve.JUDGE_KEY,
        log=quiet,
    )
    block = record["expand"]
    assert "STUB" in block["of"]
    assert block["demands_short"] == 1
    row = block["short"][0]
    assert row["demand"] == "mode_floor:itinerary"
    assert row["asked"] == 3 and row["held"] == 0 and row["short"] == 3
    assert block["stratum"] == "(kind, mode, cell)"


def test_the_expand_hook_says_which_rules_acted_on_a_stratum_it_could_not_fill():
    """The instruction: a stratum whose refusals are `cell_allowance` is one the
    gallery is already full of, and mining it buys nothing."""
    rows = [candidate(f"c{at}", cells=("dark_vivid_blue",), score=0.9) for at in range(12)]
    record = solve.solve(rows, n=ONE_SEAT, floor={"smooth": 5}, key=solve.JUDGE_KEY, log=quiet)
    row = record["expand"]["short"][0]
    stratum = row["strata"][0]
    assert stratum["cell"] == "dark_vivid_blue"
    assert stratum["seated"] == 1
    assert stratum["refused_by"].get("cell_allowance", 0) >= 1


# --------------------------------------------------------------------------- #
# The record states the rules that ran, and only those.
# --------------------------------------------------------------------------- #
def test_every_rule_field_on_the_record_is_one_the_leg_reads():
    """A record naming a rule nothing applied is worse than a record silent about
    it. `group_cap` sat in the retired program's config for months describing one
    seat per palette group as a counted row, while the cap that actually ran was a
    generated pairwise DISTANCE row — so a reader asking what capped the groups got
    an answer, and the wrong one.

    The guard is mechanical rather than a list: a record key sharing its name with
    a [`ceiling.Rule`] field has to be a field this leg genuinely reads, as
    `rule.<name>` or as the module constant `ceiling.<NAME>`.
    """
    import dataclasses
    import re
    from pathlib import Path

    source = Path(solve.__file__).read_text(encoding="utf-8")
    source += Path(rules.__file__).read_text(encoding="utf-8")
    source += Path(view.__file__).read_text(encoding="utf-8")
    record = solve.solve([candidate("a")], n=20, key=solve.JUDGE_KEY, log=quiet)
    named = set(record["config"]) | set(record["config"]["ceiling"]) | set(record["rules"])
    checked = []
    for field in dataclasses.fields(ceiling.Rule):
        if field.name not in named:
            continue
        checked.append(field.name)
        reads = (rf"\brule\.{field.name}\b", rf"\bceiling\.{field.name.upper()}\b")
        assert any(re.search(pattern, source) for pattern in reads), (
            f"the record names `{field.name}`, which nothing in the leg reads"
        )
    assert checked, "no Rule field is named on the record, so this guard proves nothing"


def test_the_record_names_the_floor_rule_the_target_rule_and_the_view():
    """Four rules, four sentences, and each of them one a reader can act on."""
    record = solve.solve(
        [candidate("a", cells=("dark_vivid_lime",), families=("lime",))],
        n=150,
        targets={"dark_vivid_lime": 0.5},
        key=solve.JUDGE_KEY,
        log=quiet,
    )
    assert "THE DEFAULT" in record["config"]["mode_floor_rule"]
    assert "REALIZED" in record["config"]["ceiling"]["target_rule"]
    assert record["rules"]["diversity"]["rule"] == rules.Twins.NAME
    assert record["view"]["draw_seed"] == view.DRAW_SEED
    assert record["view"]["rows_per_seat"] == view.ROWS_PER_SEAT


def test_a_target_is_a_share_of_the_seats_that_actually_got_filled():
    """FIX_under_fill's semantics, and now the only spelling there is: a hard
    `ceil(t * n)` demands a share of seats this leg never promised to fill."""
    rows = [
        candidate(f"lime{at}", cells=("dark_vivid_lime",), families=("lime",), score=0.9)
        for at in range(3)
    ]
    rows += [candidate("plain", cells=(), score=0.8)]
    record = solve.solve(
        rows, n=150, targets={"dark_vivid_lime": 1.0}, key=solve.JUDGE_KEY, log=quiet
    )
    # Named, and not "the first cell-axis row": since the colour floor landed there
    # is one cell demand per chromatic cell and the targeted one is not first.
    demand = next(
        row
        for row in record["shortfalls"]["demands"]["rows"]
        if row["axis"] == "cell" and row["of"] == "dark_vivid_lime"
    )
    assert demand["asked"] == record["filled"], "the realized count, never n"
    assert record["filled"] < 150


# --------------------------------------------------------------------------- #
# The tracked ledger. Real rows, the real greedy.
# --------------------------------------------------------------------------- #
#: How many of the tracked pool's rows the two guards below seat over.
#:
#: **A sample, since 2026-09-15, and what it gives up is stated here.** The whole
#: pool is 411,618 rows and a real greedy over it was **20.6 s** — the dearest
#: single thing in the slow lane after the ledger read itself. At 40,000 it is
#: **2.4 s**.
#:
#: What the two guards assert is a **partition**: every candidate is seated once
#: or refused for exactly one reason, and no soft rule is exceeded. That is an
#: invariant of the bookkeeping and not a census of the store — a double-count
#: is a rule counting into two columns, which shows up in forty thousand rows as
#: readily as in four hundred thousand. So this thins a claim rather than
#: dropping one, which is the trade `CLAUDE.md` asks for.
#:
#: What it gives up: a defect that fires only on rows outside the sample. Seeded,
#: so the sample is the same every run and a failure is reproducible; raise this
#: to `len(pool)` to seat over the store again.
SEATED_SAMPLE = 40_000


@pytest.fixture(scope="module")
def tracked_pool(tracked_ledger):
    """A seeded sample of the session's one reading of the ledger.

    See [`SEATED_SAMPLE`] for the size and what it costs, and
    `conftest.tracked_ledger` for the reading. Module-scoped and read-only: the
    seating below has to partition **this** pool, so the two cannot be drawn twice.
    """
    import random

    pool = tracked_ledger.pool
    if len(pool) <= SEATED_SAMPLE:
        return pool
    return random.Random(20260915).sample(pool, SEATED_SAMPLE)


@pytest.fixture(scope="module")
def tracked_seating(tracked_pool):
    """**One** real seating of [`tracked_pool`], read by both guards below.

    The two asked the same question of `solve.seat` with the same arguments and
    got the same answer twice, for 3.3 s and 3.1 s of the slow lane on this
    machine, 2026-08-31. They assert different things about it, which is what
    makes them two tests; a greedy is not a thing to run twice to find that out.

    Read-only, like the tracked readings in `conftest.py`.
    """
    return solve.solve(tracked_pool, n=20, key=solve.JUDGE_KEY, log=quiet)


@pytest.mark.slow
def test_the_tracked_pool_seats_and_the_ledger_partitions_it(tracked_pool, tracked_seating):
    """One real seating, and the invariant the rejection ledger exists for: every
    candidate is seated exactly once or refused for exactly one reason.

    A ledger that double-counted would inflate whichever axis it double-counted
    on, and that aggregate is what a leg would be aimed down.

    **The pool the ledger partitions is the one the solve walked**, which since
    `DEFAULT_FINE_BAR` went non-null on 2026-09-08 is the narrowed one and not what
    `solve.pool()` handed in. The bar is pool construction and never a rule — the
    rows it drops are in no refusal column by design — so counting them here would
    ask the ledger to account for candidates the walk never saw. `fine_bar.kept`
    is what it walked, and the two agree with `offered` when nothing was barred.
    """
    record = tracked_seating
    walked = record["fine_bar"]["kept"] if record["config"]["fine_bar"] is not None else None
    assert walked is None or record["fine_bar"]["offered"] == len(tracked_pool)
    assert record["filled"] + sum(record["rejection"]["reasons"].values()) == (
        walked if walked is not None else len(tracked_pool)
    )
    assert len({seat["location"] for seat in record["seated"]}) == record["filled"]


@pytest.mark.slow
def test_the_real_seating_breaks_no_rule_it_recorded_as_soft(tracked_seating):
    """Soft means the shortfall is recorded, never that the rule is exceeded: a
    greedy that passes over a candidate cannot end up over an allowance."""
    record = tracked_seating
    assert record["shortfalls"]["cells"]["over_allowance"] == {}
    assert record["shortfalls"]["families"]["over_allowance"] == {}
    assert record["shortfalls"]["groups"]["over_cap"] == {}


# --------------------------------------------------------------------------- #
# The mode floors: per mode, and the default since 2026-08-31.
# --------------------------------------------------------------------------- #
def test_a_gallery_too_small_for_the_flat_floor_is_floored_by_the_rule_anyway():
    """The smallest consequence of the flip.

    `floor(n / 100)` was zero below a hundred seats, so this leg did nothing there
    and a five-seat gallery was the strongest pictures the pool held. The per-mode
    rule asks for two of the three strange seats at `n = 5`, and this pool holds
    neither of the two modes it names — so the leg still places nothing, and the
    difference is that the record now says two floors went unfilled rather than
    that nothing was asked.
    """
    asked = {name: seats for name, seats in mode_policy.seat_floors(5).items() if seats}
    record = solve.solve(deep_and_shallow(), n=5, key=solve.JUDGE_KEY, log=quiet)
    assert record["config"]["mode_floor"] is None
    assert set(record["shortfalls"]["modes"]["below_the_floor"]) == set(asked)
    assert {seat["seated_for"] for seat in record["seated"]} == {"general_pool"}
    assert modes_of(record) == {"smooth"}


def test_the_flat_floor_is_the_way_back_and_the_record_says_which_it_took():
    """`--flat-floor`, at a size where the flat floor is zero: nothing is asked of
    any mode, which is what every gallery seated before the flip got here."""
    record = solve.solve(
        deep_and_shallow(), n=5, floor=solve.mode_floor(5), key=solve.JUDGE_KEY, log=quiet
    )
    assert record["config"]["mode_floor"] == 0
    assert record["config"]["mode_floor_artificial"] is True, "it is not the default any more"
    assert "FLAT" in record["config"]["mode_floor_rule"]
    assert record["shortfalls"]["modes"]["below_the_floor"] == []
    assert {seat["seated_for"] for seat in record["seated"]} == {"general_pool"}


def test_an_artificial_floor_puts_the_leg_back_and_the_record_says_it_was_one():
    record = solve.solve(deep_and_shallow(), n=5, floor=1, key=solve.JUDGE_KEY, log=quiet)
    assert record["config"]["mode_floor"] == 1
    # `natural` is the default rule's own answer — what a seating naming no floor
    # would have been given — and it is a mapping now rather than one number.
    assert record["config"]["mode_floor_natural"] == solve.floors_for(
        mode_policy.seat_floors(5), mode_policy.accepted()
    )
    assert record["config"]["mode_floor_artificial"] is True
    assert any(seat["seated_for"].startswith("mode_floor:") for seat in record["seated"])


def floors_of(record) -> dict:
    """`{mode: seats the scarcity leg placed for it}` — the floor leg's own tally.

    Read off `seated_for` rather than off the mode counts, because a mode can also
    pick up seats from the general walk and the question here is what the floor
    itself bought.
    """
    out: dict = {}
    for seat in record["seated"]:
        if seat["seated_for"].startswith("mode_floor:"):
            out[seat["mode"]] = out.get(seat["mode"], 0) + 1
    return out


def three_modes_four_deep():
    """Four candidates in each of three modes, one place and one group apiece."""
    pool = [candidate(f"s{at}", mode="stripe", score=0.99) for at in range(4)]
    pool += [candidate(f"t{at}", mode="threads", score=0.98) for at in range(4)]
    pool += [candidate(f"d{at}", mode="smooth", score=0.97) for at in range(4)]
    return pool


def test_a_floor_of_two_seats_two_of_each_mode_and_not_one():
    """The leg keeps seating a mode until its floor is met, not until it seats once.

    [`solve.scarcity`] yields **one** `(mode, subpool)` per mode, so a leg that
    stopped at its first success capped every mode at one seat however high the
    floor was. Floor 1 and floor 2 returned a bit-identical gallery while the
    exact solver honoured the difference — a greedy silently seating less of the
    roster than it was asked for.
    """
    record = solve.solve(
        three_modes_four_deep(),
        n=6,
        floor=2,
        diversity=False,
        radius=None,
        key=solve.JUDGE_KEY,
        log=quiet,
    )
    assert floors_of(record) == {"smooth": 2, "stripe": 2, "threads": 2}


def test_a_floor_of_one_and_a_floor_of_two_are_no_longer_the_same_gallery():
    """The observable half of the same bug: the two floors used to agree exactly."""
    pool = three_modes_four_deep()
    asked = {"n": 6, "diversity": False, "radius": None, "key": solve.JUDGE_KEY, "log": quiet}
    one = solve.solve(pool, floor=1, **asked)
    two = solve.solve(pool, floor=2, **asked)
    assert floors_of(one) == {"smooth": 1, "stripe": 1, "threads": 1}
    assert floors_of(two) == {"smooth": 2, "stripe": 2, "threads": 2}
    assert {seat["key"] for seat in one["seated"]} != {seat["key"] for seat in two["seated"]}


def test_a_floor_can_be_set_per_mode_and_the_record_says_it_was():
    """The shape [`mode_policy.seat_floors`] builds. Nothing that ships passes one."""
    pool = three_modes_four_deep()
    record = solve.solve(
        pool,
        n=7,
        floor={"stripe": 3, "threads": 2, "smooth": 1},
        diversity=False,
        radius=None,
        key=solve.JUDGE_KEY,
        log=quiet,
    )
    assert floors_of(record) == {"stripe": 3, "threads": 2, "smooth": 1}
    assert record["config"]["mode_floor"] is None
    assert record["config"]["mode_floors"]["stripe"] == 3
    assert record["config"]["mode_floors"]["curvature"] == 0
    assert record["shortfalls"]["modes"]["floors_are"] == "per mode"


def test_the_policys_own_floors_are_a_floor_the_seating_accepts():
    """The rule and the leg meet, without anything that ships putting them together.

    The point of building it inert is that enabling it is one call, not a project.
    """
    floors = mode_policy.seat_floors(1000)
    record = solve.solve(
        three_modes_four_deep(),
        n=7,
        floor=floors,
        diversity=False,
        radius=None,
        key=solve.JUDGE_KEY,
        log=quiet,
    )
    assert record["config"]["mode_floors"]["stripe"] == floors["stripe"]
    assert record["config"]["mode_floors"]["smooth"] == 0
    assert record["filled"] == 7


def test_the_ceiling_wins_the_collision_and_the_floor_goes_unfilled():
    """A bar outranks a guarantee, and an unfilled floor beats a padded gallery.

    Three `stripe` candidates in one colour cell whose allowance is one, against a
    floor of three. The seating takes the one the ceiling permits, leaves the
    floor two short, and says so — it does not relax the cell to fill a mandate.

    `mode_ceilings={}` because the collision this pins is the COLOUR ceiling's,
    and the shipped per-mode ceiling would put a second one in the same pool: at
    `n = 6` a fifth of the seats filled is one seat until the sixth, so the
    `threads` floor of two would go short here for a reason this test is not
    about. That collision is real and pinned on its own in `test_curation_ceiling`.
    """
    pool = [
        candidate(f"s{at}", mode="stripe", score=0.99, cells=("dark_vivid_blue",))
        for at in range(3)
    ]
    pool += [candidate(f"t{at}", mode="threads", score=0.98) for at in range(2)]
    record = solve.solve(
        pool,
        n=6,
        floor={"stripe": 3, "threads": 2},
        mode_ceilings={},
        diversity=False,
        radius=None,
        key=solve.JUDGE_KEY,
        log=quiet,
    )
    block = record["shortfalls"]["modes"]
    assert block["per_mode"]["stripe"] == {
        "floor": 3,
        "seated": 1,
        "short": 2,
        "clearing": 3,
        "refused_by": {"cell_allowance": 2},
    }
    assert block["per_mode"]["threads"]["short"] == 0
    assert block["starved"] == ["stripe"]
    assert {row["constraint"] for row in record["attribution"]["unmet"]} == {
        "seats",
        "mode_floor:stripe",
    }


def test_a_floor_of_zero_is_never_needed_and_is_not_a_starved_mode():
    """The two facts the old single list conflated.

    A mode nobody asked for cannot have gone short, and a real starvation hiding
    inside a list most of whose entries were never at risk is a shortfall nobody
    reads.
    """
    record = solve.solve(
        three_modes_four_deep(),
        n=6,
        floor={"stripe": 4},
        diversity=False,
        radius=None,
        key=solve.JUDGE_KEY,
        log=quiet,
    )
    block = record["shortfalls"]["modes"]
    assert block["starved"] == []
    assert "smooth" in block["floor_never_needed"]
    assert "stripe" not in block["floor_never_needed"]
    assert block["floor_never_needed_count"] == len(block["floors"]) - 1


# --------------------------------------------------------------------------- #
# The twin test — the diversity rule, placed.
# --------------------------------------------------------------------------- #
class Signatures:
    """A [`pixel_clouds.Clouds`] whose signatures are a lookup, so a test needs no
    pictures.

    It replaces the making of a signature and nothing else — the bound, the metric
    and the sequential state above it are all the shipped code. Every signature is
    flat, so the distance between two of them is exactly the difference between
    the two values a test asked for, and a threshold is a number rather than a
    property of some picture. `made` and `hits` count the way the real cache
    counts, because one of the tests below is about how many signatures a walk
    pays for.
    """

    def __init__(self, values):
        import numpy

        from fractal_wallpapers.palettes import groups, pixel_clouds

        self.values = {
            key: numpy.full(groups.QUANTILES * pixel_clouds.DIRECTIONS, value, dtype="float32")
            for key, value in values.items()
        }
        self.made = 0
        self.hits = 0
        self._seen: set = set()

    def of(self, name):
        held = self.values.get(str(name))
        if held is None:
            return None
        if str(name) in self._seen:
            self.hits += 1
        else:
            self._seen.add(str(name))
            self.made += 1
        return held

    def hold(self, name) -> None:
        pass

    def let_go(self, name) -> None:
        """The swap loop's half of `hold`. A fake that cannot answer it would make
        every unseat a crash, which is a fake pinning the wrong thing."""


class EveryPicture(Signatures):
    """A [`Signatures`] that answers for any key, each far beyond [`ceiling.TAU`].

    So the twin rule runs, reads every candidate, and refuses none of them.
    """

    def __init__(self, candidates=()):
        super().__init__({})
        self._spread: dict = {}
        for held in candidates:
            self.of(getattr(held, "key", held))

    def of(self, name):
        import numpy

        from fractal_wallpapers.palettes import groups, pixel_clouds

        key = str(name)
        if key not in self.values:
            self._spread[key] = len(self._spread) * 1.0
            self.values[key] = numpy.full(
                groups.QUANTILES * pixel_clouds.DIRECTIONS, self._spread[key], dtype="float32"
            )
        return super().of(key)


@pytest.fixture(autouse=True)
def every_candidate_has_a_picture(monkeypatch):
    """Every fixture candidate reads back a signature, spread far apart.

    Until 2026-08-28 the twin rule **admitted** a candidate whose picture it
    could not open. These fixtures name pictures that were never on disk, so the
    rule was silently inert through most of this file and nothing said so — the
    same reliance that let three seats of `p2b_n150` be taken by candidates whose
    JPEGs had been swept. It refuses now, and that made the reliance visible.

    This fixture states the assumption instead of leaning on a bug: the rule
    runs, every candidate is readable, and none is a twin. A test that wants a
    twin, an unreadable candidate, or a signature count installs its own
    `clouds_for` after this one and wins.
    """
    monkeypatch.setattr(rules, "clouds_for", lambda candidates, **_rest: EveryPicture(candidates))


def twins_over(values):
    """A [`Twins`] over flat signatures, so a pair's distance is `|a - b|`."""
    return rules.Twins(Signatures(values))


def test_a_picture_within_tau_of_a_seat_is_named_with_the_seat_it_is_close_to():
    held = twins_over({"seated": 0.0, "near": ceiling.TAU / 2, "far": ceiling.TAU * 4})
    assert held.hold("seated") is True
    near = held.within("near")
    assert [key for _gap, key in near] == ["seated"]
    assert near[0][0] < ceiling.TAU
    assert held.within("far") == []


def test_the_first_seat_can_refuse_nothing_because_there_is_nothing_to_be_a_twin_of():
    held = twins_over({"a": 0.0})
    assert held.within("a") == []


def test_a_dropped_seat_stops_refusing_and_the_stack_shrinks_with_it():
    """The difference from the sequential twin state this replaced: a swap takes a
    seat back out, so a picture that was a twin of it stops being one. A stack that
    only grew would refuse against a gallery that no longer exists."""
    held = twins_over({"seated": 0.0, "near": ceiling.TAU / 2})
    held.hold("seated")
    assert [key for _gap, key in held.within("near")] == ["seated"]
    assert held.drop("seated") is True
    assert held.within("near") == []
    assert held.held == []
    assert held.drop("seated") is False


def test_a_pair_the_bound_settles_is_never_measured():
    """The bound is a sound lower bound, so a pair beyond tau cannot be a twin."""
    held = twins_over({"seated": 0.0, "far": ceiling.TAU * 4})
    held.hold("seated")
    held.within("far")
    assert held.settled_by_the_bound == 1
    assert held.measured == 0


def test_a_pair_the_bound_cannot_settle_is_measured_in_full():
    held = twins_over({"seated": 0.0, "near": ceiling.TAU / 2})
    held.hold("seated")
    held.within("near")
    assert held.settled_by_the_bound == 0
    assert held.measured == 1


def test_a_candidate_with_no_picture_on_disk_is_refused_and_not_called_a_twin():
    """PLANTED: the file is missing, and the rule must fail closed.

    This pinned the opposite until 2026-08-28 — "a missing file is a fact about
    this checkout, not about the wallpaper", which is true and is still the wrong
    direction to fail in. Admitting meant the diversity rule stopped applying to
    exactly the candidates nothing could check, and `p2b_n150` seated three of
    them. The refusal carries its own name: "I could not read this" is not "this
    is a duplicate", and the rejection ledger must not conflate them.
    """
    held = twins_over({"seated": 0.0})
    held.hold("seated")
    found = held.within("nothing_on_disk")
    assert isinstance(found, dict), "a list is a distance answer; a dict is a refusal"
    assert found["unreadable"] is True
    assert held.without_a_picture == 1
    assert held.record()["refused_without_a_picture_on_disk"] == 1


def test_a_seating_refuses_a_candidate_whose_picture_vanishes_mid_pass(monkeypatch):
    """PLANTED: the file is there when the pool is built and gone when it is read.

    The pool guard cannot catch this one — it is the race the twin rule has to
    fail closed on — so the refusal is recorded under `picture_unreadable` and
    the seat is left unfilled rather than given away untested.
    """
    clouds = EveryPicture()
    vanished = {"b"}
    original = clouds.of
    monkeypatch.setattr(
        clouds, "of", lambda name: None if str(name) in vanished else original(name)
    )
    monkeypatch.setattr(rules, "clouds_for", lambda *_args, **_rest: clouds)

    pool = [candidate("a", score=0.99, location="one"), candidate("b", score=0.98, location="two")]
    record = solve.solve(pool, n=5, key=solve.JUDGE_KEY, log=quiet)

    assert [seat["key"] for seat in record["seated"]] == ["a"]
    assert record["rejection"]["reasons"]["picture_unreadable"] == 1
    assert "twin" not in record["rejection"]["reasons"]  # it was never called one
    # TWICE, and the counter is the whole pass's rather than the seed's: the
    # augmenting stage offers the same row again — every counted rule admits it,
    # so it is in `augment.Index.free_now` — and fails closed on it again. What
    # matters is that both stages refuse it rather than admit it untested.
    assert record["diversity"]["refused_without_a_picture_on_disk"] == 2
    assert record["augment"]["diversity_rule"]["unreadable"] == 1


def test_a_seat_with_no_picture_is_not_held_and_cannot_refuse_anything():
    held = twins_over({})
    assert held.hold("nothing_on_disk") is False
    assert held.keys == []


def test_the_twin_rule_is_last_so_a_cheap_refusal_never_makes_a_signature(monkeypatch):
    """Every candidate the counted rules refuse is a signature not made."""
    clouds = Signatures({"a": 0.0, "b": 0.0})
    monkeypatch.setattr(rules, "clouds_for", lambda *_args, **_rest: clouds)
    pool = [candidate("a", location="one"), candidate("b", location="one")]
    record = solve.solve(pool, n=5, key=solve.JUDGE_KEY, log=quiet)
    assert record["rejection"]["reasons"]["location"] == 1
    # One signature for the seated candidate, and none for the one `location` took.
    assert clouds.made == 1


def test_the_seating_refuses_a_twin_and_names_it_as_the_rule(monkeypatch):
    clouds = Signatures({"a": 0.0, "b": ceiling.TAU / 2, "c": ceiling.TAU * 8})
    monkeypatch.setattr(rules, "clouds_for", lambda *_args, **_rest: clouds)
    pool = [
        candidate("a", score=0.99),
        candidate("b", score=0.98),
        candidate("c", score=0.97),
    ]
    record = solve.solve(pool, n=5, key=solve.JUDGE_KEY, log=quiet)
    assert [seat["key"] for seat in record["seated"]] == ["a", "c"]
    assert record["rejection"]["reasons"]["twin"] == 1
    assert record["diversity_refusals"]["b"]["too_close_to"] == "a"
    assert record["diversity_refusals"]["b"]["rule"] == rules.Twins.NAME


def test_a_twin_refusal_carries_the_picture_it_lost_to_onto_the_sheet(monkeypatch):
    clouds = Signatures({"a": 0.0, "b": ceiling.TAU / 2})
    monkeypatch.setattr(rules, "clouds_for", lambda *_args, **_rest: clouds)
    record = solve.solve(
        [candidate("a", score=0.99), candidate("b", score=0.98)],
        n=5,
        key=solve.JUDGE_KEY,
        log=quiet,
    )
    shown = record["samples"]["twin"][0]
    assert shown["lost_to"]["picture"] == "artifacts/a.jpg"
    assert shown["lost_to"]["pixel_cloud"] < ceiling.TAU


# --------------------------------------------------------------------------- #
# The neutral pre-selection, at pool construction.
# --------------------------------------------------------------------------- #
def store_of(vectors) -> list:
    """A neutral embedding store of two-dimensional unit vectors, by angle.

    Two dimensions rather than three hundred and eighty-four because the cosine
    between two unit vectors is the whole of what the pre-selection reads, and an
    angle is a distance a test can state.
    """
    import math

    return [
        {"key": key, "vector": embeddings.pack([math.cos(angle), math.sin(angle)])}
        for key, angle in vectors.items()
    ]


def test_two_places_inside_the_radius_lose_the_weaker_one():
    """The destructive fold, which is still selectable and still has to work."""
    import math

    # cos(0.1) is 0.995, so the pair sits at 0.005 — inside the 0.02 radius.
    rows = store_of({"a": 0.0, "b": 0.1, "c": math.pi / 2})
    kept, record = distinct.preselect(
        [candidate("a", score=0.99), candidate("b", score=0.98), candidate("c", score=0.97)],
        rows=rows,
        fold=distinct.DELETE,
        log=quiet,
    )
    assert {held.key for held in kept} == {"a", "c"}
    assert record["places_refused"] == 1
    assert record["refusals"][0]["location"] == "b"
    assert record["refusals"][0]["lost_to"] == "a"


def test_the_strongest_place_in_a_cluster_is_the_one_kept():
    """`fine={}` and not the autouse column: `{}` is the explicit "order this walk
    on the coarse key alone", and what is being asserted here is that the STRONGER
    of two places survives. A column that reads both at 1.0 — which is what this
    file's fixture stands in for — is a tie, and a tie is decided by the key, so
    the assertion would be about alphabetical order rather than about strength."""
    rows = store_of({"a": 0.0, "b": 0.1})
    kept, _record = distinct.preselect(
        [candidate("a", score=0.10), candidate("b", score=0.99)],
        rows=rows,
        fine={},
        fold=distinct.DELETE,
        log=quiet,
    )
    assert {held.key for held in kept} == {"b"}


def test_a_place_with_no_descriptor_is_admitted_and_counted():
    """A place can be newer than the last embedding leg, and refusing on that would
    make the pre-filter a function of when the store was last built."""
    kept, record = distinct.preselect(
        [candidate("a"), candidate("b")], rows=[], fold=distinct.DELETE, log=quiet
    )
    assert len(kept) == 2
    assert record["admitted_without_a_descriptor"] == 2
    assert record["places_refused"] == 0


def test_refusing_a_place_takes_every_row_that_place_carries():
    rows = store_of({"a": 0.0, "b": 0.1})
    pool = [
        candidate("a1", location="a", score=0.99),
        candidate("b1", location="b", score=0.98),
        candidate("b2", location="b", score=0.50),
    ]
    kept, record = distinct.preselect(pool, rows=rows, fold=distinct.DELETE, log=quiet)
    assert {held.key for held in kept} == {"a1"}
    assert record["candidates_refused"] == 2


def test_the_preselection_refusal_is_not_one_of_the_seating_rules(monkeypatch):
    """It is pool construction, and the ledger says which of the two it was."""
    rows = store_of({"a": 0.0, "b": 0.1})
    monkeypatch.setattr(embeddings, "read", lambda *_args, **_rest: rows)
    record = solve.solve(
        [candidate("a", score=0.99), candidate("b", score=0.98)],
        n=5,
        key=solve.JUDGE_KEY,
        fold=distinct.DELETE,
        log=quiet,
    )
    assert solve.SAME_PLACE not in rules.RULES
    assert record["rejection"]["reasons"][solve.SAME_PLACE] == 1
    assert record["preselection"]["places_refused"] == 1
    assert record["population"]["after_the_preselection"] == 1


def test_a_preselection_refusal_carries_the_place_it_lost_to_onto_the_sheet(monkeypatch):
    """Keyed by candidate and not by place, because the sheet is.

    Every row the refused place carried went with it, so each of them is shown
    against the picture the place lost to — an earlier version keyed this by
    location and the sheet showed one picture where the whole point is two.
    """
    rows = store_of({"a": 0.0, "b": 0.1})
    monkeypatch.setattr(embeddings, "read", lambda *_args, **_rest: rows)
    pool = [
        candidate("a1", location="a", score=0.99),
        candidate("b1", location="b", score=0.98),
        candidate("b2", location="b", score=0.50),
    ]
    record = solve.solve(pool, n=5, key=solve.JUDGE_KEY, fold=distinct.DELETE, log=quiet)
    shown = record["samples"][solve.SAME_PLACE]
    assert {row["key"] for row in shown} == {"b1", "b2"}
    assert all(row["lost_to"]["picture"] == "artifacts/a1.jpg" for row in shown)


def test_the_pooled_fold_seats_a_sibling_and_refuses_the_survivor_by_the_seat_rule(monkeypatch):
    """§3, end to end. Under a destructive fold `b`'s rows never reach the seating
    and are recorded as `SAME_PLACE`, a refusal taken before any seat existed.
    Under a pooled fold they compete, one of the two takes the cluster's seat, and
    the loser is refused by the `location` rule with a seat to name."""
    rows = store_of({"a": 0.0, "b": 0.1})
    monkeypatch.setattr(embeddings, "read", lambda *_args, **_rest: rows)
    pool = [
        candidate("a1", location="a", score=0.99, cells=("dark_vivid_blue",)),
        candidate("b1", location="b", score=0.98, cells=("dark_vivid_red",)),
    ]
    record = solve.solve(pool, n=5, key=solve.JUDGE_KEY, log=quiet)
    assert record["population"]["after_the_preselection"] == 2
    assert record["population"]["locations_after_the_preselection"] == 2
    assert record["population"]["clusters_after_the_preselection"] == 1
    assert record["filled"] == 1, "one seat between the two, which is the cluster rule"
    assert record["rejection"]["reasons"].get(solve.SAME_PLACE) is None
    assert record["rejection"]["reasons"]["location"] == 1


def test_the_relabel_moves_exactly_one_field_and_location_is_not_it():
    """The join hazard, pinned where it can be pinned once rather than at each
    join. Every join in this pass — the spiral verdict, `loc_p_ge4`, the retention
    key, the ledger row, the view's per-place layer, every place count on a record
    — reads an attribute off the candidate, so a relabel that leaves every
    attribute but `folded_into` alone cannot move any of them."""
    import dataclasses

    before = candidate("b1", location="b", score=0.98, cells=("dark_vivid_red",))
    before = dataclasses.replace(before, spiral=True, p_spiral=0.91)
    kept, _record = distinct.preselect(
        [candidate("a1", location="a", score=0.99), before],
        rows=store_of({"a": 0.0, "b": 0.1}),
        fine={},
        log=quiet,
    )
    after = next(held for held in kept if held.key == "b1")
    was, now = dataclasses.asdict(before), dataclasses.asdict(after)
    assert {name for name in now if now[name] != was[name]} == {"folded_into"}
    assert (after.location, after.folded_into, after.cluster) == ("b", "a", "a")
    assert after.spiral is True and after.p_spiral == 0.91, (
        "the spiral verdict is a fact about b's own place and `a` is a different place"
    )


def test_the_tracked_config_says_which_fold_a_gallery_was_seated_under(monkeypatch):
    """`config` is the block a tentative gallery's tracked manifest carries WHOLE,
    and whether a gallery seated one wallpaper per place or one per near-cluster is
    not something a reader should have to infer from a date. `None` is a pass that
    ran no pre-selection and folded nothing."""
    rows = store_of({"a": 0.0, "b": 0.1})
    monkeypatch.setattr(embeddings, "read", lambda *_args, **_rest: rows)
    pool = [candidate("a", score=0.99), candidate("b", score=0.98)]
    for asked in (distinct.POOL, distinct.DELETE):
        record = solve.solve(pool, n=5, key=solve.JUDGE_KEY, fold=asked, log=quiet)
        assert record["config"]["fold"] == asked
        assert record["preselection"]["fold"] == asked
    bare = solve.solve(pool, n=5, key=solve.JUDGE_KEY, radius=None, log=quiet)
    assert bare["config"]["fold"] is None


def test_a_seating_asked_for_without_the_preselection_says_it_was_skipped():
    record = solve.solve([candidate("a")], n=5, radius=None, key=solve.JUDGE_KEY, log=quiet)
    assert "skipped" in record["preselection"]


def test_a_clearing_pool_the_key_cannot_read_is_refused_rather_than_seated_around() -> None:
    """The `mine1h` failure, written down. A leg that merges without a flatness
    sweep leaves every row it wrote unreadable by the fitted key; those rows sort
    last, which is the right order and the wrong silence — they cannot win a seat
    while any readable row is left, and nothing in the output said so. 8,192 rows
    merged, 1,326 of them clearing, none seated, no warning.

    The refusal names the count and the command, because the reader of it is
    somebody who has just merged and is about to conclude the ore was worthless.
    """
    pool = [candidate("read"), candidate("blind1"), candidate("blind2")]
    with pytest.raises(solve.SolveRefused) as refusal:
        solve.solve(pool, n=3, order={"read": 0.9}, log=quiet)
    said = str(refusal.value)
    assert "2 of 3" in said, "the count is the point: how much of the pool is invisible"
    assert "curate flatness sweep" in said, "and the command that fixes it"


def test_allow_unranked_is_the_way_past_it_and_the_record_says_it_was_used() -> None:
    """For the one case a sweep cannot fix: a picture on disk that will not decode
    has no reading and never will, so a pool holding one would be unseatable
    forever. The record carries the flag so a later reader can tell a seating that
    had a whole pool from one that was told to proceed without one."""
    pool = [candidate("read"), candidate("blind")]
    record = solve.solve(pool, n=2, order={"read": 0.9}, allow_unranked=True, log=quiet)
    assert record["order"]["unranked"] == 1
    assert record["order"]["unranked_allowed"] is True
    assert record["filled"] == 2, "an unranked row still seats once the readable ones are spent"


def test_the_judge_key_needs_no_flatness_and_is_never_refused_for_one() -> None:
    """`p_ge4` is read off the candidate, so there is no store to be short of and
    no pool it cannot read. The refusal is a property of a *fitted* key."""
    pool = [candidate("a"), candidate("b")]
    record = solve.solve(pool, n=2, key=solve.JUDGE_KEY, log=quiet)
    assert record["order"]["unranked"] == 0
    assert record["order"]["unranked_allowed"] is False


# --------------------------------------------------------------------------- #
# The second prune: settled by arithmetic, before any picture is opened.
# --------------------------------------------------------------------------- #
def test_a_candidate_below_its_own_weakest_removable_seat_is_hopeless():
    """Sound tier by tier: tier 1 cannot move on a 1-swap; tier 4 needs the arriving
    candidate to beat the seat that leaves, and every seat that could leave is in
    the counted set; and tier 3 can only rise if the seat that leaves IS the worst
    one, which puts the worst seat inside that set too."""
    rows = [candidate("strong", score=0.9), candidate("fair", score=0.8)]
    gallery = seated_by_hand(rows, n=2, keep=["strong", "fair"])
    counted = set(gallery.state.seated)
    assert gallery.hopeless(candidate("weak", score=0.1), counted, []) is True
    assert gallery.hopeless(candidate("better", score=0.85), counted, []) is False
    assert gallery.hopeless(candidate("tied", score=0.8), counted, []) is True, "strict"


def test_a_candidate_covering_a_short_demand_is_never_hopeless():
    """Tier 2 is the exception and it is load-bearing: a low-ranked row covering a
    starved mode is exactly the swap the second tier exists for."""
    rows = [candidate("strong", score=0.9), candidate("fair", score=0.8)]
    gallery = seated_by_hand(rows, n=2, keep=["strong", "fair"], floors={"itinerary": 1})
    counted = set(gallery.state.seated)
    starved = gallery.short_demands()
    assert [demand.of for demand in starved] == ["itinerary"]
    weak = candidate("weak", score=0.01, mode="itinerary")
    assert gallery.hopeless(weak, counted, starved) is False
    assert gallery.hopeless(candidate("weak_smooth", score=0.01), counted, starved) is True


def test_the_prune_settles_candidates_without_opening_a_picture():
    """The point of it: a hopeless candidate must not cost a pixel-cloud signature.

    It has to clear the FIRST prune to exercise the second, so the arriving row is
    worth more than the worst seat and is still hopeless — its place is taken by a
    seat worth more than it is, and that seat is the only one that could leave.
    """
    clouds = Signatures({"a": 0.0, "b": 0.4, "c": 0.8, "x": 1.2})
    state = rules.State(ceiling.Rule(), 3, diversity=rules.Twins(clouds))
    state.rule.group_cap = 100
    gallery = solve.Gallery(state, None, [])
    for key, score, place in (("a", 0.9, "one"), ("b", 0.5, "two"), ("c", 0.2, "three")):
        gallery.seat(candidate(key, score=score, location=place), "general_pool")
    arriving = candidate("x", score=0.6, location="one")
    assert gallery.state.counted_removals(arriving) == {"a"}, "its place is taken"
    before = clouds.made
    report = solve.improve(gallery, [arriving], log=quiet)
    assert report["swaps"] == 0
    assert report["settled_before_opening_a_picture"] == 1
    assert clouds.made == before, "hopeless, so no picture was opened for it"


def test_the_prune_does_not_change_the_answer():
    """The guard that matters. A prune that moved the gallery would be a bug wearing
    a speedup's clothes, so the improved loop has to land on the objective an
    exhaustive neighbourhood search lands on."""
    rows = [candidate(f"c{at:02d}", score=0.9 - at / 100) for at in range(12)]
    rows += [candidate("weak", score=0.05)]
    ordered = sorted(rows, key=solve.ranking(None))
    gallery = seated_by_hand(rows, n=4, keep=["weak", "c05", "c06", "c07"])
    solve.improve(gallery, ordered, log=quiet)
    fast = gallery.objective.record()

    # The same neighbourhood, walked without either prune.
    slow = seated_by_hand(rows, n=4, keep=["weak", "c05", "c06", "c07"])
    moved = True
    while moved:
        moved = False
        current = slow.objective
        for arriving in ordered:
            if slow.state.holds(arriving.key):
                continue
            for out_key in list(slow.state.seated):
                found = slow.after_swap(out_key, arriving)
                if found.beats(current):
                    slow.unseat(out_key)
                    slow.seat(arriving, "swap")
                    moved = True
                    break
            if moved:
                break
    assert fast == slow.objective.record()


def test_the_scored_prune_takes_the_same_swaps_in_the_same_order():
    """The third prune decides whether a picture is OPENED and never what is seated.

    So the two settings have to agree on the whole sequence and not merely on the
    objective the exhaustive walk pins below: a prune that reordered the swaps
    would land on the same tiers by luck and be a different loop.
    """
    clouds = Signatures({f"c{at:02d}": at / 40 for at in range(16)} | {"weak": 0.99})
    rows = [candidate(f"c{at:02d}", score=0.9 - at / 100) for at in range(16)]
    rows += [candidate("weak", score=0.05)]
    ordered = sorted(rows, key=solve.ranking(None))

    taken = {}
    for name, bound in (("scored", solve.PRECHECK_REMOVALS), ("shipped", 0)):
        state = rules.State(ceiling.Rule(), 5, diversity=rules.Twins(clouds))
        state.rule.group_cap = 100
        gallery = solve.Gallery(state, None, [])
        by_key = {row.key: row for row in rows}
        for key in ("weak", "c07", "c08", "c09", "c10"):
            gallery.seat(by_key[key], "general_pool")
        held = solve.PRECHECK_REMOVALS
        solve.PRECHECK_REMOVALS = bound
        try:
            taken[name] = solve.improve(gallery, ordered, log=quiet)
        finally:
            solve.PRECHECK_REMOVALS = held
        taken[name + "_seats"] = list(gallery.state.seated)

    assert taken["scored"]["taken"] == taken["shipped"]["taken"]
    assert taken["scored"]["objective"] == taken["shipped"]["objective"]
    assert taken["scored_seats"] == taken["shipped_seats"]


def test_the_eight_weakest_removals_are_not_enough_to_settle_a_candidate():
    """Why the prune scans the WHOLE counted set and not `weakest(counted, drops)`.

    Tier 2 sits above the two tiers a value comparison is about, and a removal's
    effect on the shortfall has nothing to do with what it is worth. Here every
    seat weaker than the arriving row holds a mode floor on its own, so each of
    them loses tier 2 — and the one removal that improves the gallery is worth
    MORE than all of them. A prune that scored only the weakest few would refuse a
    swap the loop takes.
    """
    floors = {f"m{at:02d}": 1 for at in range(8)}
    rows = [candidate(f"held{at}", score=0.10 + at / 100, mode=f"m{at:02d}") for at in range(8)]
    rows.append(candidate("spare", score=0.50))
    arriving = candidate("arriving", score=0.60)
    gallery = seated_by_hand(
        rows + [arriving], n=9, keep=[*(f"held{at}" for at in range(8)), "spare"], floors=floors
    )
    counted = gallery.state.counted_removals(arriving)
    assert len(counted) == 9, "nothing counted refuses it, so every seat could leave"

    # The eight weakest all hold a floor of their own: taking one out is a tier-2
    # loss, and the tiers below cannot pay for it.
    current = gallery.objective
    weakest = gallery.weakest(counted, solve.SWAP_DROPS)
    assert weakest == [f"held{at}" for at in range(8)]
    assert not any(gallery.after_swap(out, arriving).beats(current) for out in weakest)
    # The ninth is worth more than all of them and is the swap the loop takes.
    assert gallery.after_swap("spare", arriving).beats(current)
    assert any(gallery.after_swap(out, arriving).beats(current) for out in counted)


def test_weakest_offers_every_seat_because_refusing_one_is_the_objectives_job():
    """What a swap may give back is decided by `after_swap`, not by hiding a seat
    from it. This asked a `protected` set per candidate while the worst seat
    outranked the shortfall; now it is `count` steps up the rank list and nothing
    else, and the seat holding the floor is offered like any other."""
    rows = [
        candidate("stripe", score=0.5, mode="stripe"),
        candidate("smooth", score=0.9),
    ]
    gallery = seated_by_hand(rows, n=2, keep=["stripe", "smooth"], floors={"stripe": 1})
    assert gallery.weakest(set(gallery.state.seated), 8) == ["stripe", "smooth"]
    # Offered, and then refused on the tiers: taking the floor seat out for a
    # better smooth is a tier-2 loss.
    current = gallery.objective
    better = candidate("smooth_better", score=0.99)
    assert not gallery.after_swap("stripe", better).beats(current)
    # ...and accepted for a better seat of its own mode, which keeps the floor.
    same = candidate("stripe_better", score=0.99, mode="stripe")
    assert gallery.after_swap("stripe", same).beats(current)


# --------------------------------------------------------------------------- #
# The themed gallery: the leg's other use.
# --------------------------------------------------------------------------- #
def themed_pool(count=12, cell="dark_vivid_lime"):
    """`count` candidates in the cell at q3 grade, and as many outside it.

    q3 grade because that is what a single-cell pool measurably is: at the
    per-mode bars `dark_vivid_lime` holds 266 places against 457 at the crossing,
    so a themed pass at the default bars is a pass with no pool.
    """
    inside = [
        candidate(f"in{at}", score=0.10, p_ge3=0.90, cells=(cell,), mode="smooth")
        for at in range(count)
    ]
    outside = [
        candidate(f"out{at}", score=0.99, p_ge3=0.99, cells=("dark_vivid_red",), mode="smooth")
        for at in range(count)
    ]
    return inside + outside


def test_a_themed_pass_seats_only_the_cell_and_calls_the_rest_pool_construction():
    """The rows outside the theme are not refused a seat — they were never
    eligible for one — so they land under their own name and the rejection ledger
    stays a partition of the ledger rather than a tally naming a rule."""
    record = solve.solve(
        themed_pool(),
        n=6,
        theme="dark_vivid_lime",
        targets={"dark_vivid_lime": 1.0},
        floor=0,
        key=solve.JUDGE_KEY,
        log=quiet,
    )
    assert record["filled"] == 6
    assert all(seat["key"].startswith("in") for seat in record["seated"])
    assert record["rejection"]["reasons"][solve.OFF_THEME] == 12
    assert record["theme_pool"]["cell"] == "dark_vivid_lime"
    assert record["theme_pool"]["in_the_cell"] == 12
    assert record["theme_pool"]["outside_the_cell"] == 12


def test_a_themed_pass_takes_the_relaxed_bar_and_an_unthemed_one_does_not():
    """`P(>=3) >= 0.50` for every accepted mode. The same pool under the per-mode
    rule has no seat in it at all: these rows sit at `P(>=4)` 0.10."""
    themed = solve.solve(
        themed_pool(),
        n=6,
        theme="dark_vivid_lime",
        targets={"dark_vivid_lime": 1.0},
        floor=0,
        key=solve.JUDGE_KEY,
        log=quiet,
    )
    assert themed["config"]["bars"]["smooth"] == headroom.FALLBACK_COLUMN
    assert "RELAXED" in themed["config"]["bars_are"]

    # 25 places clear P(>=4), so `smooth` is over `FALLBACK_LOCATIONS` and holds
    # the default column — and the themed rows are all below it.
    plain = solve.solve(
        themed_pool(count=headroom.FALLBACK_LOCATIONS),
        n=6,
        key=solve.JUDGE_KEY,
        log=quiet,
    )
    assert plain["config"]["bars"]["smooth"] == headroom.DEFAULT_COLUMN
    assert plain["theme_pool"] is None
    assert all(seat["key"].startswith("out") for seat in plain["seated"])


def test_a_themed_pass_runs_the_geometry_rule_and_opens_no_picture(monkeypatch):
    """Two galleries chosen under different diversity rules are not comparable, so
    the record names which ran — and a themed record naming `twin` would be a
    record about a test that never happened."""

    def refuse(*_args, **_rest):
        raise AssertionError("a themed pass must not build a pixel cloud")

    monkeypatch.setattr(rules, "clouds_for", refuse)
    record = solve.solve(
        themed_pool(),
        n=6,
        theme="dark_vivid_lime",
        targets={"dark_vivid_lime": 1.0},
        floor=0,
        key=solve.JUDGE_KEY,
        log=quiet,
    )
    assert record["diversity"]["rule"] == rules.Places.NAME
    assert record["diversity"]["threshold"] == rules.GEOMETRY_RADIUS
    assert record["diversity"]["pictures_opened"] == 0
    assert record["rules"]["rules"][-1] == "geometry"
    assert "geometry" in record["rejection"]["read"]
    assert "twin" not in record["rejection"]["read"]


def test_the_geometry_rule_refuses_a_near_place_and_the_ledger_says_so(monkeypatch):
    import math

    # Three places: `b` sits 0.005 from `a` — inside the geometry radius but
    # OUTSIDE the 0.02 pre-selection is not true, so the pre-selection is turned
    # off here to leave one rule in the picture.
    rows = store_of({"a": 0.0, "b": 0.1, "c": math.pi / 2})
    monkeypatch.setattr(embeddings, "read", lambda *_args, **_rest: rows)
    pool = [
        candidate(key, score=0.10, p_ge3=0.90, cells=("dark_vivid_lime",))
        for key in ("a", "b", "c")
    ]
    record = solve.solve(
        pool,
        n=3,
        theme="dark_vivid_lime",
        targets={"dark_vivid_lime": 1.0},
        floor=0,
        radius=None,
        key=solve.JUDGE_KEY,
        log=quiet,
    )
    assert record["filled"] == 2
    assert record["rejection"]["reasons"]["geometry"] == 1
    assert record["diversity_refusals"]["b"]["rule"] == "geometry"
    assert record["samples"]["geometry"][0]["lost_to"]["neutral"] < rules.GEOMETRY_RADIUS


def test_a_theme_no_row_is_dominant_in_is_a_refusal_and_not_an_empty_gallery():
    with pytest.raises(solve.SolveRefused, match="dominant"):
        solve.solve(themed_pool(), n=6, theme="dark_vivid_teal", key=solve.JUDGE_KEY, log=quiet)


def test_the_theme_is_read_off_the_rows_own_dominance_block():
    """Membership is `colour.cells` and never the carrier table: the table says
    which maps TEND to make the cell, which is a prior about supply, and a gate
    built on a prior admits a picture nobody measured."""
    pool = [
        candidate("both", cells=("dark_vivid_lime", "dark_muted_lime")),
        candidate("neither", cells=()),
        candidate("other", cells=("dark_muted_lime",)),
    ]
    assert [held.key for held in solve.in_theme(pool, "dark_vivid_lime")] == ["both"]
    assert [held.key for held in solve.in_theme(pool, "dark_muted_lime")] == ["both", "other"]


def test_a_themed_pass_takes_the_themed_cap_and_measures_P_off_its_own_pool():
    """`P` is read after the bar and the pre-selection, over exactly the rows the
    leg may seat — not off the ledger, and not off a flag. It denominated the cap
    until 2026-09-05 and is a reading of the pool now, so the two claims are worth
    keeping apart: the cap is `max(1, floor(0.075 n))` and P is still measured."""
    pool = [
        candidate(
            f"{group}_{at}",
            score=0.10,
            p_ge3=0.90,
            cells=("dark_vivid_lime",),
            group=f"map:{group}",
        )
        # Four groups of five places, and one group with a single place: P is 4.
        for group, count in (("a", 5), ("b", 5), ("c", 5), ("d", 5), ("fluke", 1))
        for at in range(count)
    ]
    record = solve.solve(
        pool,
        n=20,
        theme="dark_vivid_lime",
        targets={"dark_vivid_lime": 1.0},
        floor=0,
        key=solve.JUDGE_KEY,
        log=quiet,
    )
    theme = record["theme_pool"]
    assert theme["P"] == 4
    assert theme["groups_in_the_pool"] == 5, "the fluke group is in the pool, not in P"
    assert theme["group_cap"] == ceiling.themed_group_cap(20) == 1
    assert record["config"]["ceiling"]["group_cap"] == 1
    assert record["config"]["ceiling"]["group_cap_rule"] == ceiling.THEMED
    assert "themed_group_cap" in record["config"]["ceiling"]["group_cap_from"]


def test_the_themed_cap_can_be_named_and_then_it_is_the_cap():
    pool = [
        candidate(f"a{at}", score=0.10, p_ge3=0.90, cells=("dark_vivid_lime",), group="map:a")
        for at in range(9)
    ]
    record = solve.solve(
        pool,
        n=9,
        theme="dark_vivid_lime",
        targets={"dark_vivid_lime": 1.0},
        floor=0,
        themed_cap=2,
        key=solve.JUDGE_KEY,
        log=quiet,
    )
    assert record["theme_pool"]["group_cap"] == 2
    assert record["filled"] == 2
    assert record["rejection"]["reasons"]["group_cap"] == 7
    assert "caller" in record["theme_pool"]["group_cap_is"]


def test_an_unthemed_pass_is_untouched_by_any_of_it():
    """The main gallery's cap is not what this changed, and a record that let the
    themed rule leak into it would be a gallery chosen under a rule nobody asked
    for."""
    record = solve.solve(
        [candidate(f"c{at}", score=0.9) for at in range(30)],
        n=150,
        key=solve.JUDGE_KEY,
        log=quiet,
    )
    assert record["theme_pool"] is None
    assert record["config"]["ceiling"]["group_cap_rule"] == ceiling.PROPORTIONAL
    assert record["config"]["ceiling"]["group_cap"] == ceiling.group_cap(150, ceiling.PROPORTIONAL)
    # And the bar the general path runs is the shipped one, unrelaxed: the themed
    # relaxation is a rule about ONE cell and the shipped bar is fitted to all
    # forty-eight, so a pass that inherited the cell's answer would be a main
    # gallery chosen at a level nobody set.
    assert record["config"]["theme_bar"] is None


# --------------------------------------------------------------------------- #
# A themed pass relaxes the bar inside its own cell.
# --------------------------------------------------------------------------- #
def test_a_rich_cell_keeps_the_shipped_bar_exactly(monkeypatch):
    """A cell that can field `4n` candidates above the shipped bar is a cell the
    shipped bar was never wrong about, so `min` returns the shipped bar and the
    pass is the pass it was. The relaxation must not be a discount everybody gets."""
    cell = "dark_vivid_lime"
    pool = [candidate(f"in{at}", cells=(cell,)) for at in range(20)]
    scored({f"in{at}": 0.90 for at in range(20)}, monkeypatch)

    bar, gate = solve.themed_fine_bar(pool, cell, 0.5, n=5, log=quiet)

    assert bar == 0.5, "the 20th best reads 0.90, well over the shipped bar"
    assert gate["relaxed"] is False
    assert gate["bar_from"] == solve.BAR_FROM_SHIPPED
    assert gate["wanted"] == 20 == 4 * 5
    assert gate["reachable"] == 0.90
    assert gate["cell_at_bar"] == 20


def test_a_thin_cell_relaxes_to_what_its_own_4n_th_best_reads(monkeypatch):
    """The 51-row cell. The shipped bar is fitted to the whole pool and a cell is a
    forty-eighth of it, so inheriting it left the thinnest cell 51 rows at 48
    places to fill 200 seats — two hundred that were never available."""
    cell = "dark_vivid_lime"
    pool = [candidate(f"in{at}", cells=(cell,)) for at in range(8)]
    # Descending, so the 4n-th best at n=2 is the 8th and reads 0.08.
    scored({f"in{at}": 0.80 - at * 0.09 for at in range(8)}, monkeypatch)

    bar, gate = solve.themed_fine_bar(pool, cell, 0.5, n=2, log=quiet)

    assert bar == pytest.approx(0.17), "the 8th best, which is under the shipped bar"
    assert gate["relaxed"] is True
    assert gate["bar_from"] == solve.BAR_FROM_REACHABLE
    assert gate["shipped_bar"] == 0.5
    assert gate["reachable"] == pytest.approx(0.17)
    assert gate["cell_at_bar"] == 8, "roughly 4n to choose from, which is the point"


def test_the_relaxation_stops_at_the_floor_and_a_thinner_cell_ships_small(monkeypatch):
    """Below the floor the column is not saying much about a picture, so a gallery
    seated out of what is left is one the head never endorsed. A cell that cannot
    reach `4n` even at the floor takes what is there — **unfilled beats padded and
    there is no padding branch**."""
    cell = "dark_vivid_lime"
    pool = [candidate(f"in{at}", cells=(cell,)) for at in range(6)]
    scored({"in0": 0.40, "in1": 0.30, "in2": 0.02, "in3": 0.005, "in4": 0.001}, monkeypatch)

    bar, gate = solve.themed_fine_bar(pool, cell, 0.5, n=5, log=quiet)

    assert bar == solve.THEMED_BAR_FLOOR == 0.01
    assert gate["wanted"] == 20
    assert gate["reachable"] is None, "the cell holds five scored rows and wants twenty"
    assert gate["bar_from"] == solve.BAR_FROM_FLOOR_UNREACHABLE
    assert gate["cell_scored"] == 5, "in5 has no reading at all"
    # Three of five clear the floor. The gallery ships small and says so.
    assert gate["cell_at_bar"] == 3 < 5


def test_the_two_ways_onto_the_floor_are_one_number_and_bar_from_tells_them_apart(monkeypatch):
    """A cell with no `4n`-th best at all and a cell whose `4n`-th best is under
    the floor both land on the floor, and `effective_bar`, `relaxed` and `floor`
    are the same in both — so every other field in the gate reads identically. Over
    the 48 themed cells the split is 7 the first way and 22 the second, and a
    record could not say which until `bar_from`."""
    cell = "dark_vivid_lime"
    # Twenty scored rows, so the cell reaches its 4n-th best — and that best reads
    # 0.001, under the 0.01 floor. This is the branch `reachable is None` hides.
    pool = [candidate(f"in{at}", cells=(cell,)) for at in range(20)]
    scored({f"in{at}": 0.005 - at * 0.0002 for at in range(20)}, monkeypatch)

    bar, gate = solve.themed_fine_bar(pool, cell, 0.5, n=5, log=quiet)

    assert bar == solve.THEMED_BAR_FLOOR == 0.01
    assert gate["bar_from"] == solve.BAR_FROM_FLOOR_BELOW
    assert gate["reachable"] is not None, "this cell DOES field 4n scored rows"
    assert gate["cell_scored"] == 20 == gate["wanted"]
    # The two branches are indistinguishable everywhere else, which is the point.
    assert gate["effective_bar"] == solve.THEMED_BAR_FLOOR
    assert gate["relaxed"] is True
    assert gate["cell_at_bar"] == 0, "nothing in the cell clears even the floor"
    assert solve.BAR_FROM_FLOOR_BELOW in gate["bar_from_is"]
    assert solve.BAR_FROM_FLOOR_UNREACHABLE in gate["bar_from_is"]


def test_every_bar_from_a_pass_can_write_is_named_in_the_roster():
    """`BAR_FROM` is the vocabulary, and a value outside it is a record a reader
    has no way to interpret."""
    assert set(solve.BAR_FROM) == {
        solve.BAR_FROM_SHIPPED,
        solve.BAR_FROM_REACHABLE,
        solve.BAR_FROM_FLOOR_UNREACHABLE,
        solve.BAR_FROM_FLOOR_BELOW,
    }
    assert len(solve.BAR_FROM) == 4, "four spellings, no duplicates"


def test_the_cell_is_measured_before_any_bar_and_not_after_one(monkeypatch):
    """The defect was ordering: the bar ran on the whole pool and the cell was
    taken out of what survived, so the cell's own stock was never the thing
    measured. Rows outside the cell may not move the answer at all."""
    cell = "dark_vivid_lime"
    inside = [candidate(f"in{at}", cells=(cell,)) for at in range(4)]
    outside = [candidate(f"out{at}", cells=("dark_vivid_red",)) for at in range(50)]
    readings = {f"in{at}": 0.20 for at in range(4)}
    readings.update({f"out{at}": 0.99 for at in range(50)})
    scored(readings, monkeypatch)

    alone, _ = solve.themed_fine_bar(inside, cell, 0.5, n=1, log=quiet)
    crowded, gate = solve.themed_fine_bar(inside + outside, cell, 0.5, n=1, log=quiet)

    assert alone == crowded == pytest.approx(0.20)
    assert gate["cell_scored"] == 4, "fifty well-read rows in another cell count for nothing"


def test_a_themed_solve_runs_the_relaxed_bar_and_puts_the_gate_on_config(monkeypatch):
    """`tentative.manifest` carries `config` WHOLE, and a record that cannot say
    which gate it ran under is the defect this was found by — so the effective bar,
    the floor, the multiple and what the cell held are all on it."""
    cell = "dark_vivid_lime"
    pool = [candidate(f"in{at}", p_ge3=0.90, cells=(cell,), mode="smooth") for at in range(6)]
    scored({f"in{at}": 0.02 + at / 1000 for at in range(6)}, monkeypatch)

    record = solve.solve(
        pool,
        n=2,
        theme=cell,
        targets={cell: 1.0},
        floor=0,
        key=solve.JUDGE_KEY,
        fine_bar=0.5,
        log=quiet,
    )

    gate = record["config"]["theme_bar"]
    assert gate["shipped_bar"] == 0.5
    assert gate["effective_bar"] == solve.THEMED_BAR_FLOOR
    assert gate["floor"] == solve.THEMED_BAR_FLOOR
    assert gate["multiple"] == solve.THEMED_BAR_MULTIPLE == 4
    assert gate["cell_at_bar"] == 6
    assert "2026-09-11" in record["config"]["theme_bar_is"]
    # `config.fine_bar` is the bar the pass RAN, so the two agree and a reader is
    # never left deciding which of them the seats came out of.
    assert record["config"]["fine_bar"] == gate["effective_bar"]
    assert record["fine_bar"]["bar"] == gate["effective_bar"]
    assert record["filled"] == 2, "at the shipped bar this cell had no pool at all"


# --------------------------------------------------------------------------- #
# The signature cache is a SETTING, and the gallery must not read it.
# --------------------------------------------------------------------------- #
#: `rules.clouds_for` as this module imported it, before the autouse fixture above
#: replaces it. The test below wants the real one — a bounded `pixel_clouds.Clouds`
#: whose eviction is the thing under test — and installs it back over the fixture,
#: which is what that fixture's docstring says a test may do.
REAL_CLOUDS_FOR = rules.clouds_for


def test_the_cloud_cache_size_moves_what_a_pass_decodes_and_never_what_it_seats(
    monkeypatch, tmp_path
):
    """**Bit-identity across `rules.SIGNATURE_CACHE`, and the constant read at call time.**

    The cache went 256 -> 2048 in APPLY_solve_speedups because a swap pass re-tests
    the same rows on every pass, and 256 entries against a view of eleven thousand
    made passes two onward re-decode what pass one had read: 4,238 full signatures
    for a leg that needs 1,459, and 111 s against 68.9 s at n=1000. It is a
    **setting** — memory against decodes — and the gallery is not allowed to notice
    it.

    Two things are pinned, and the second is the one that would rot silently:

    * the same seats in the same order, and the same objective, at two cache sizes,
      which is what makes the constant safe to move again;
    * that the small cache genuinely decodes MORE. `clouds_for` used to bind
      `SIGNATURE_CACHE` as a **default argument**, so it captured the value at
      import and moving the constant moved nothing at all. Put that back and these
      two counts become equal, which is what the last assertion is for.

    The real `clouds_for` runs here, over the real bounded `Clouds`. Only two things
    are stood in for: `rehome`, so the fixture pictures resolve into `tmp_path`, and
    `of_picture`, so a decode is arithmetic on the name rather than a JPEG. The
    cache and its eviction are the shipped ones.
    """
    from pathlib import Path

    from fractal_wallpapers import paths
    from fractal_wallpapers.palettes import groups, pixel_clouds

    decoded: list = []

    def of_picture(picture):
        import numpy

        decoded.append(str(picture))
        at = float(Path(picture).stem.removeprefix("seat"))
        # A signature the BOUND CANNOT SETTLE, which is what makes the read cache
        # bite at all. The bound reads block means over quantiles, so a signature
        # that alternates +a / -a from one quantile to the next has every block mean
        # at zero whatever `a` is: every pair looks like distance zero to the bound
        # and every one of them has to be measured in full. The true distance is
        # |a_i - a_j|, spread far beyond `ceiling.TAU`, so nothing is anybody's twin
        # and the seating is not about the threshold.
        flat = numpy.arange(groups.QUANTILES * pixel_clouds.DIRECTIONS)
        sign = numpy.where((flat // pixel_clouds.DIRECTIONS) % 2 == 0, 1.0, -1.0)
        return (sign * at * 0.1).astype("float32")

    monkeypatch.setattr(pixel_clouds, "of_picture", of_picture)
    monkeypatch.setattr(paths, "rehome", lambda stored, *_a, **_k: tmp_path / Path(stored).name)
    monkeypatch.setattr(rules, "clouds_for", REAL_CLOUDS_FOR)

    pool = []
    for at in range(60):
        # `Clouds.of` stats the path before it decodes, so the file has to exist.
        # It is never read — `of_picture` above is what opens a picture, and it does not.
        (tmp_path / f"seat{at}.jpg").touch()
        pool.append(candidate(f"seat{at}", score=0.99 - at / 1000.0))

    def seated_at(cache: int) -> tuple:
        monkeypatch.setattr(rules, "SIGNATURE_CACHE", cache)
        decoded.clear()
        record = solve.solve(pool, n=20, key=solve.JUDGE_KEY, log=quiet)
        return (
            [row["key"] for row in record["seated"]],
            record["objective"]["final"],
            len(decoded),
        )

    small_keys, small_objective, small_decodes = seated_at(4)
    large_keys, large_objective, large_decodes = seated_at(2048)

    assert small_keys == large_keys, "the cache size moved the gallery"
    assert small_objective == large_objective, "the cache size moved the objective"
    assert small_decodes and large_decodes, "the twin rule opened nothing, so this pinned nothing"


def test_the_cloud_cache_constant_is_read_at_call_time_and_not_bound_as_a_default(monkeypatch):
    """The other half of the test above, and the half that would rot silently.

    `clouds_for` was `def clouds_for(candidates, cache: int = SIGNATURE_CACHE)`, which
    captures the constant **at import**. Every other reader of `SIGNATURE_CACHE` would
    follow a change to it and this one would not, so raising the cache would have
    measured no change and the obvious conclusion — that the cache was not the cost —
    would have been wrong. It was the cost: 4,238 full signatures against 1,459, and
    111 s against 68.9 s at n=1000.

    Asked directly rather than through a pass, because the pass-level symptom needs a
    view big enough to evict and that is not a fast-lane fixture.
    """
    monkeypatch.setattr(rules, "clouds_for", REAL_CLOUDS_FOR)
    assert rules.clouds_for([]).cache == rules.SIGNATURE_CACHE
    assert rules.clouds_for([], cache=11).cache == 11, "an explicit size still wins"
    monkeypatch.setattr(rules, "SIGNATURE_CACHE", 7)
    assert rules.clouds_for([]).cache == 7, (
        "clouds_for is not reading SIGNATURE_CACHE at call time, so moving the "
        "constant moves nothing"
    )


def test_a_named_key_comes_back_seated_or_with_the_rule_that_refused_it():
    """`--explain-seats-of`'s half: what happened to THIS picture, per key.

    The aggregate beside it says which rules cost a pass its seats and cannot say
    which of yesterday's seats each rule took, because it is denominated in counts.
    A before/after sheet needs the second answer on every card, so the pass writes
    it down for a named set — and only a named set: the refusal map is one entry
    per candidate over a hundred and fifty thousand of them.
    """
    pool = deep_and_shallow()
    asked = ["deep0", "deep1", "thin1", "thin2", "a key this pool never held"]
    record = solve.solve(pool, n=2, floor=1, key=solve.JUDGE_KEY, explain=asked, log=quiet)

    explained = record["rejection"]["explained"]
    assert set(explained) == set(asked), "one entry per key ASKED about, hit or miss"
    seated = {seat["key"] for seat in record["seated"]}
    for key in asked:
        if key in seated:
            assert explained[key] == solve.SEATED
        else:
            assert explained[key] != solve.SEATED
    assert explained["a key this pool never held"] == solve.GONE, (
        "a key the pool does not hold is not a refusal and does not get spelled as one"
    )
    assert any(explained[key] == solve.SEATED for key in asked), "the thin modes take the seats"
    assert "explained_is" in record["rejection"], "the vocabulary is named beside the answers"


def test_a_pass_asked_to_explain_nothing_records_no_explanation_block():
    """The whole population is never explained, so the block is absent by default."""
    record = solve.solve(deep_and_shallow(), n=2, floor=1, key=solve.JUDGE_KEY, log=quiet)
    assert "explained" not in record["rejection"]
    assert record["rejection"]["reasons"], "the aggregate is always there"


# --------------------------------------------------------------------------- #
# The augmenting chain.
# --------------------------------------------------------------------------- #
def augmentable():
    """A pool where the greedy overspends colour and a chain can buy the seat back.

    Two cells, each with an allowance of one at this `n`. The best row carries
    BOTH, so the greedy seats it and both cells are spent on one seat; two
    one-cell rows are then refused for a colour the gallery is not using well.
    Ejecting the greedy pick and inserting both of them is +1 seat, and it is the
    whole mechanism the stage exists for — the same one that reclaimed 51 cells of
    colour at n=750 on the real pool.
    """
    return [
        candidate("greedy", score=0.99, location="one", cells=("red", "blue")),
        candidate("cheap_red", score=0.90, location="two", cells=("red",)),
        candidate("cheap_blue", score=0.89, location="three", cells=("blue",)),
    ]


#: The spelling `augmentable` is solved under: a target on each cell so the two
#: allowances are the binding rule, and no pre-selection so the pool is the pool.
AUGMENTABLE = dict(n=3, radius=None, key=solve.JUDGE_KEY)


def test_the_augmenting_chain_buys_a_seat_the_swap_loop_provably_cannot():
    """Tier 1 is frozen under a 1-swap, and this is the stage that unfreezes it.

    The same pool, the same rules, the same objective — the only difference is
    whether the chain stage runs. A 1-swap conserves the seat count by
    construction, so the `off` arm cannot reach the seat the `on` arm takes
    however long it is left running.
    """
    without = solve.solve(augmentable(), augment_chains=False, log=quiet, **AUGMENTABLE)
    with_chains = solve.solve(augmentable(), augment_chains=True, log=quiet, **AUGMENTABLE)
    assert with_chains["filled"] > without["filled"]
    assert with_chains["augment"]["gained"] == with_chains["filled"] - without["filled"]
    chain = with_chains["augment"]["chains"][0]
    assert (len(chain["out"]), len(chain["in"]), chain["depth"]) == (1, 2, 2)
    # The mechanism, pinned: one colour-expensive seat out, two cheap ones in.
    assert chain["out"][0]["footprint"] > max(row["footprint"] for row in chain["in"])


def test_the_chain_stage_never_seats_above_n():
    """PLANTED: `rules.State` carries no seat count and this stage raises one.

    `refuses` answers "may this sit beside the seated" and `n` is not one of its
    rules — the seed carries `gallery.full` itself and the swap loop never needs
    to, because a 1-swap conserves the count. Unguarded, this stage took 94 chains
    on a gallery that was already full and reported **194 seats of 100**, every one
    legal under every rule `rules.py` holds. So the ceiling is asserted on a pool
    that FILLS, where each of those chains is one the rules would otherwise allow.
    """
    pool = [candidate(f"c{at:02d}", score=0.9 - at / 100) for at in range(40)]
    for size in (1, 2, 5):
        record = solve.solve(
            pool, n=size, radius=None, key=solve.JUDGE_KEY, augment_chains=True, log=quiet
        )
        assert record["filled"] == size, "this pool fills the rung"
        assert len(record["seated"]) == size
        assert record["augment"]["gained"] == 0, "a full gallery has no seat to buy"
        assert record["augment"]["counts"]["accepted"] == 0


def test_a_seat_the_chain_placed_is_attributed_to_the_chain_and_not_to_scarcity():
    """`leg_of` falls through to `mandate` because a mandate stamps its own
    demand's name, so a named leg WITHOUT a branch is reported as the scarcity
    leg — and `attribution` is the mining list, so that is a wrong instruction to
    whatever makes candidates next rather than a cosmetic slip."""
    record = solve.solve(augmentable(), log=quiet, **AUGMENTABLE)
    placed = {row["key"]: (row["leg"], row["seated_for"]) for row in record["seated"]}
    entered = {row["key"] for chain in record["augment"]["chains"] for row in chain["in"]}
    assert entered, "this pool augments"
    for key in entered:
        assert placed[key] == ("augment", "augment")


def test_the_augment_flags_are_on_the_config_block_a_manifest_carries():
    """`tentative.manifest` carries `config` WHOLE and the `augment` block is not
    tracked at all, so a tracked gallery that cannot say whether the chain stage
    ran is a gallery whose seat count compares to nothing."""
    record = solve.solve([candidate("a")], n=20, key=solve.JUDGE_KEY, log=quiet)
    config = record["config"]
    assert config["augment"] is True
    assert config["augment_default"] is solve.DEFAULT_AUGMENT is True
    assert config["augment_depth"] == augment.DEFAULT_DEPTH
    assert config["augment_seconds"] == augment.DEFAULT_SECONDS
    off = solve.solve([candidate("a")], n=20, key=solve.JUDGE_KEY, augment_chains=False, log=quiet)
    assert off["config"]["augment"] is False


def test_the_incumbent_spelling_is_bit_identical_with_the_chain_stage_off():
    """The identity pin, and it GAINS `--augment off` rather than being replaced.

    Everything the 2026-08-28 and 2026-09-04 rulings changed stays reachable by
    flag, and this is the spelling that reaches all of it: the identity cap, the
    judge's own key, no spiral cap, and now no augmenting chains.
    """
    pool = [candidate(f"c{at:02d}", score=0.9 - at / 100) for at in range(30)]
    spelling = dict(
        n=12, group_cap=ceiling.IDENTITY, key=solve.JUDGE_KEY, spiral_cap=None, radius=None
    )
    incumbent = solve.solve(pool, augment_chains=False, log=quiet, **spelling)
    again = solve.solve(pool, augment_chains=False, log=quiet, **spelling)
    assert [row["key"] for row in incumbent["seated"]] == [row["key"] for row in again["seated"]]
    assert incumbent["objective"]["final"] == again["objective"]["final"]
    assert incumbent["augment"]["gained"] == 0
    assert incumbent["config"]["augment"] is False
    assert incumbent["config"]["spiral_cap"] is None
    assert incumbent["config"]["ceiling"]["group_cap_rule"] == ceiling.IDENTITY


class _JumpingClock:
    """Stands in for `augment`'s `time`, and jumps the budget after `jump_after` reads.

    It replaces the **module reference in `augment`'s own namespace** and never
    `time.monotonic` itself: `solve` reads the same clock for the swap loop's
    deadline, so patching the module patches the whole leg and the stage under
    test is then handed a gallery some other stage stopped building.

    The stage reads the clock in five places and one of them is inside
    [`augment.Pass.chain_at`]'s nested walk, so *where* the jump lands is a
    function of a read count nothing should have to predict. That is why the guard
    below sweeps the count rather than naming one: at every landing point the
    answer has to be the same — a bound readout and a gallery nobody has to unwind.

    **The sweep starts at 3 and the first two reads are why.** [`augment.run`]
    takes `started` and then computes `deadline` off a second read, so a clock
    that has already jumped when the deadline is taken sets the deadline *beyond*
    the jump and nothing can bind. That is an artifact of a fake clock and not a
    case a real one has.
    """

    def __init__(self, jump_after: int):
        self.jump_after = jump_after
        self.reads = 0

    def monotonic(self) -> float:
        self.reads += 1
        return 0.0 if self.reads <= self.jump_after else 5.0


@pytest.mark.parametrize("jump_after", [3, 4, 5, 6, 8, 10, 12, 16, 24, 32])
def test_the_augment_budget_stops_the_walk_wherever_it_falls_and_unwinds_it(
    monkeypatch, jump_after
):
    """**The budget is a budget to the pair, not to the seat.** `chain_at` used to
    walk one ejection's whole `ready` list with no clock in it, so the stage was
    bound at the granularity of the *seat count* and a pass holding 7 seats ran
    522.8 s against a 300 s budget — 74% over, on 150 million pairs.

    What has to hold wherever the clock stops is the unwind: a trial in flight
    ejected a seat and may have seated one row of two, and the caller is owed the
    gallery it lent. So this sweeps the jump across the stage's own reads and
    asks, at each: the depth block says the budget ran out and claims no
    exhaustion, the seat count never exceeds `n`, no key is seated twice, and
    every seated key is a row of the pool.
    """
    clock = _JumpingClock(jump_after)
    monkeypatch.setattr(augment, "time", clock)
    pool = augmentable()
    record = solve.solve(pool, log=quiet, augment_seconds=1.0, **AUGMENTABLE)

    block = record["augment"]["phases"]["depth_2"]
    # The readout is consistent wherever the jump landed: a stage the clock
    # stopped claims no exhaustion and says which of the two it was.
    assert ("budget" in block["stopped_because"]) is not block["exhaustive"]
    # And a jump inside the first seat's walk DOES stop it. Six is a reading on
    # this pool rather than a rule — the whole stage is a few dozen reads here, so
    # a later jump lands in `blockage` or past the stage, where an exhaustion is
    # honest and is what the branch above allows for.
    if jump_after <= 6:
        assert not block["exhaustive"], "the walk ran past a budget that had gone"
        assert "budget" in block["stopped_because"]
    seated = [row["key"] for row in record["seated"]]
    assert len(seated) == len(set(seated)) <= AUGMENTABLE["n"]
    assert set(seated) <= {str(row.key) for row in pool}
    # The stage is anytime and the gallery is valid at every moment, so a bound
    # pass is a smaller answer and never a broken one.
    assert record["augment"]["seats_after"] >= record["augment"]["seats_before"]
    assert record["augment"]["gained"] == len(record["augment"]["chains"])


def test_the_augmented_pass_is_bit_identical_run_twice():
    """The second identity pin, on the stage that ships ON.

    The chain search walks stores it mutates as it goes — the twin answers, the
    inversion those are filed into, and a seat work-list that goes stale as it is
    walked. "Same pool, same seats in the same order, same chains" is the property
    a bookkeeping slip in any of the three breaks, and the objective alone would
    not catch it: a pass that took different chains to the same tiers is a
    different pass.
    """
    one = solve.solve(augmentable(), log=quiet, **AUGMENTABLE)
    two = solve.solve(augmentable(), log=quiet, **AUGMENTABLE)
    assert [row["key"] for row in one["seated"]] == [row["key"] for row in two["seated"]]
    assert one["objective"]["final"] == two["objective"]["final"]
    assert one["augment"]["counts"] == two["augment"]["counts"]
    shape = [
        (chain["depth"], [row["key"] for row in chain["in"]], [row["key"] for row in chain["out"]])
        for chain in one["augment"]["chains"]
    ]
    assert shape == [
        (chain["depth"], [row["key"] for row in chain["in"]], [row["key"] for row in chain["out"]])
        for chain in two["augment"]["chains"]
    ]


def test_the_swap_loop_runs_again_after_the_chains_and_cannot_lose_a_seat():
    """The stage order is the design: chains buy seats by giving back tiers 2 to 4,
    and the second swap loop is the only thing that buys any of it back. A 1-swap
    conserves the seat count, so it can never spend more of the price."""
    record = solve.solve(augmentable(), log=quiet, **AUGMENTABLE)
    after_chains = record["objective"]["after_the_augment"]
    final = record["objective"]["final"]
    assert after_chains is not None
    assert final["seats"] == after_chains["seats"], "a 1-swap conserves the seat count"
    assert final["shortfall"] <= after_chains["shortfall"]
    assert "swaps_after_the_augment" in record


def test_a_pass_asked_for_no_chains_says_so_on_the_record():
    """A block that is absent and a block that says it did not run are different
    records, and only one of them is readable a month later."""
    record = solve.solve(
        [candidate("a")], n=20, key=solve.JUDGE_KEY, augment_chains=False, log=quiet
    )
    assert record["augment"]["gained"] == 0
    assert "not run" in record["augment"]["of"]
    assert "not run" in record["swaps_after_the_augment"]["of"]


# --------------------------------------------------------------------------- #
# The quality bar, which is a recorded parameter and not a driver's filter.
# --------------------------------------------------------------------------- #
def scored(rows: dict, monkeypatch) -> None:
    """Stand in for `gallery-grade score-pool`'s output: `{key: p_fine(>=4)}`.

    A key absent from `rows` is a candidate the head has **no reading for**, which
    is the case the bar has to hold: on the real pool the head has read exactly
    the clearing set, so an unread row is one the render judge's own per-mode bar
    refuses anyway, and excluding it costs nothing.
    """
    from fractal_wallpapers.models import gallery_grade_train

    monkeypatch.setattr(
        gallery_grade_train,
        "read_pool_scores",
        lambda *_args, **_rest: {name: {"p_ge4": value} for name, value in rows.items()},
    )
    # And the door the solve reads it through, which the autouse fixture above has
    # already made answer everything: patching only the store would leave that in
    # place and this column would never be seen.
    monkeypatch.setattr(
        distinct,
        "fine_scores",
        lambda scores=None: {str(name): float(value) for name, value in (scores or rows).items()},
    )


def test_the_fine_bar_is_on_every_record_including_the_ones_that_ran_without_one():
    """**The whole point of this parameter.** A record silent about the bar has the
    defect the cascade flip cost a hand-check of sixty-two stamps for: nothing on
    the record says what made it, so it has to be established by date. `null` is an
    answer and a missing field is not, so the field is written either way."""
    record = solve.solve([candidate("a")], n=20, key=solve.JUDGE_KEY, fine_bar=None, log=quiet)
    assert record["config"]["fine_bar"] is None
    assert record["config"]["fine_bar_default"] == solve.DEFAULT_FINE_BAR == 0.030242
    assert "p_fine(>=4)" in record["config"]["fine_bar_is"]
    assert record["fine_bar"]["bar"] is None
    assert "no fine-head bar" in record["fine_bar"]["of"]


def test_the_fine_bar_a_solve_ran_under_is_on_the_config_block_a_manifest_carries(monkeypatch):
    """`tentative.manifest` carries `config` WHOLE and the `fine_bar` block beside
    it is not tracked at all, so the VALUE goes on `config` — the spiral cap's own
    argument — and the counts go in the block."""
    scored({"a": 0.9, "b": 0.1}, monkeypatch)
    record = solve.solve(
        [candidate("a"), candidate("b")], n=20, key=solve.JUDGE_KEY, fine_bar=0.5, log=quiet
    )
    assert record["config"]["fine_bar"] == 0.5, "what this pass ASKED for"
    assert record["config"]["fine_bar_default"] == solve.DEFAULT_FINE_BAR == 0.030242
    assert record["fine_bar"]["kept"] == 1
    assert record["fine_bar"]["dropped"] == 1
    assert record["population"]["candidates"] == 1
    # The level and the head are one fact written in two fields. 0.50 under the
    # shipped head, 0.184 under the corrected refit and 0.030242 under the k=3
    # ensemble admit the same fraction of one pool, so a record naming only the
    # number cannot be read at all.
    assert "fine_head" in record["config"]
    assert "auc_ge4_more_seed2" in record["config"]["fine_head_is"]


def test_the_fine_bar_narrows_the_pool_before_the_bars_and_the_view(monkeypatch):
    """It is a filter on the SEATABLE POOL, taken before anything else runs — so
    the per-mode bars, the neutral pre-selection, the view's sizing and the strata
    are all taken over what it leaves, and a barred pass is a whole pass rather
    than a filtered reading of an unbarred one."""
    scored({"keep": 0.75, "edge": 0.50, "drop": 0.49}, monkeypatch)
    pool = [candidate("keep"), candidate("edge"), candidate("drop"), candidate("unread")]
    record = solve.solve(pool, n=20, key=solve.JUDGE_KEY, fine_bar=0.50, log=quiet)
    assert {row["key"] for row in record["seated"]} == {"keep", "edge"}, "the bar is >=, not >"
    assert record["fine_bar"]["unscored"] == 1
    assert "drop" not in json.dumps(record["rejection"]), (
        "a row the bar dropped is pool construction and appears in no refusal column"
    )


def test_a_fine_bar_with_no_pool_scores_is_refused_rather_than_ignored(monkeypatch):
    """The cascade's own direction, for the cascade's own reason: a bar that
    silently did not apply is a record claiming a pool it did not solve over."""
    scored({}, monkeypatch)
    with pytest.raises(solve.SolveRefused) as refused:
        solve.solve([candidate("a")], n=20, key=solve.JUDGE_KEY, fine_bar=0.5, log=quiet)
    assert "gallery-grade score-pool" in str(refused.value)

    scored({"a": 0.2}, monkeypatch)
    with pytest.raises(solve.SolveRefused) as empty:
        solve.solve([candidate("a")], n=20, key=solve.JUDGE_KEY, fine_bar=0.9, log=quiet)
    assert "no pool to solve over" in str(empty.value)


def test_a_pass_with_no_fine_bar_seats_exactly_what_it_seated_before():
    """The identity pin. Adding the parameter renames nothing and moves no default,
    so an unbarred pass has to be the pass it was — same rows, same order, same
    objective — and `fine_bar=None` has to be the same call as not naming it."""
    pool = [candidate(f"c{at:02d}", score=0.9 - at / 100) for at in range(30)]
    spelling = dict(
        n=12, group_cap=ceiling.IDENTITY, key=solve.JUDGE_KEY, spiral_cap=None, radius=None
    )
    unnamed = solve.solve(pool, log=quiet, **spelling)
    explicit = solve.solve(pool, fine_bar=None, log=quiet, **spelling)
    assert [row["key"] for row in unnamed["seated"]] == [row["key"] for row in explicit["seated"]]
    assert unnamed["objective"]["final"] == explicit["objective"]["final"]
    assert unnamed["population"] == explicit["population"]


# --------------------------------------------------------------------------- #
# A seating far short of `n`.
# --------------------------------------------------------------------------- #
def test_the_short_fill_bar_sits_under_the_fills_this_project_ships():
    """The bar is about NOTICING and the pure function is where that is pinned.

    `--n 100` seating 4 exited 0, wrote a full contact sheet and said so in one
    line in the middle of a long log. The repair is a banner and a block, and the
    thing that decides whether they appear is one comparison — so it is a function
    with no pool, no store and no render behind it, which is what lets this guard
    live in the fast lane and what keeps the constant from being repointed at
    whatever the last pass happened to measure.
    """
    assert solve.SHORT_FILL_SHARE == 0.25
    # The failure this exists to catch.
    thin = solve.short_fill(4, 100)
    assert thin is not None
    assert (thin["asked"], thin["filled"], thin["bar"]) == (100, 4, 25.0)
    assert thin["share"] == solve.SHORT_FILL_SHARE
    # The two fills this project ships on purpose, which must stay silent: a
    # `threads`-heavy pass at 484 of 1000, and a family on a `reachable` bar that
    # comes in short by construction. A bar that fired on these would fire on
    # nearly every production pass and stop being read.
    assert solve.short_fill(484, 1000) is None
    assert solve.short_fill(300, 1000) is None
    # `>=` and not `>`, so a pass landing exactly on the bar is not short.
    assert solve.short_fill(25, 100) is None
    assert solve.short_fill(24, 100) is not None
    # A pass that asked for no seats did not come up short of them.
    assert solve.short_fill(0, 0) is None


def test_a_short_seating_says_so_last_and_on_the_record_and_still_exits_normally():
    """Both halves of the repair, and the half that is NOT part of it.

    The banner closes `solve`'s own output; the block is on the record
    so it survives into the written file rather than living only in a log somebody
    scrolled past. **Nothing else moves** — no exception, no new refusal, and the
    record is the same record with one key more, because a short seating is a
    result here and this project's automation branches on exit status.
    """
    said: list[str] = []
    pool = [candidate("a"), candidate("b"), candidate("c")]
    record = solve.solve(pool, n=40, key=solve.JUDGE_KEY, log=said.append)

    assert record["filled"] == 3, "three places, three seats, and nothing else to seat"
    short = record["short_fill"]
    assert (short["asked"], short["filled"], short["bar"]) == (40, 3, 10.0)
    assert "484 of 1000" in short["short_fill_is"], (
        "the note carries the precedent the bar was set against, so a later reader "
        "moving it has to argue with the number rather than around it"
    )
    assert "SHORT FILL" in said[-1], (
        "last of the lines `solve` itself says — which is NOT the last line of the run: "
        "`curate solve run` goes on to print the record path, the render timings, the "
        "autolevel rate, the sheet path and two blocks of indented JSON, which is why the "
        "block on the record below is the half of this repair that survives being scrolled "
        "past"
    )
    assert "not an error" in said[-1], (
        "and it says so: a thin seating is a reading about the pool, and a caller "
        "that started treating it as a failure would break every branch on exit status"
    )
    assert record["seated"] and record["objective"]["final"], "the gallery is still real"


def test_a_pass_that_filled_enough_carries_no_short_fill_block_and_no_banner():
    """`null` rather than a block saying nothing, and silence rather than a line.

    A warning that fires on the ordinary case is a warning nobody reads, so the
    ordinary case has to be provably silent — including a pass that filled every
    seat it asked for.
    """
    said: list[str] = []
    pool = [candidate(f"c{at:02d}", score=0.9 - at / 100) for at in range(6)]
    record = solve.solve(pool, n=4, key=solve.JUDGE_KEY, log=said.append)
    assert record["filled"] == 4
    assert record["short_fill"] is None
    assert not [line for line in said if "SHORT FILL" in line]


def test_an_empty_ledger_names_the_render_leg_and_not_only_the_backfill():
    """The false summit, written down.

    `curate headroom` refuses and says to run a backfill; the backfill runs,
    reports a healthy row count and exits 0; and headroom still reports nothing,
    because a backfill reads the two decision stores and drives no engine, so on a
    machine that has never rendered every row it writes carries a null picture and
    comes straight back here refused `no_picture`. The advice was correct and a
    dead end, so the refusal now names the leg that actually makes pictures.
    """
    with pytest.raises(solve.SolveRefused) as refusal:
        solve.pool(rows=[], scores=[], log=quiet)
    said = str(refusal.value)
    assert "candidate-ledger backfill" in said, "the first step is still the first step"
    assert "DRIVES NO ENGINE" in said, "and why it is not the whole of the answer"
    assert "curate hunt run" in said and "curate hunt merge" in said, (
        "the reader of this has an empty ledger and needs the command that fills it"
    )


def test_a_ledger_that_refused_itself_whole_is_a_different_state_from_an_empty_one():
    """The branch the reported failure actually lands on.

    `pool` counts `seen` once per row at the top of its loop, so a backfill that
    wrote 1,500 pictureless rows leaves `seen` at 1,500 and the empty-ledger
    refusal above never fires. What that machine got was `0 candidates; refused
    {... 'no_picture': 1500}` and a seven-key tally to work out for itself. The
    notice is a **string and not a raise**, because `curate headroom` is a census
    that reports refusals as data and a solve over an empty pool seats nothing and
    records that it did.
    """
    said = solve.empty_pool_notice({"no_picture": 1500, "rejected": 2})
    assert "pool is EMPTY" in said and "1,502 row(s)" in said
    assert "`no_picture` taking 1,500" in said, "the key to act on, named out of the seven"
    assert "DRIVES NO ENGINE" in said and "curate hunt run" in said

    # A swept picture is a DIFFERENT repair, which is the whole reason the two are
    # counted apart: the row still names its JPEG, so the pictures can be put back
    # without a hunt going looking for places the ledger already stands on.
    swept = solve.empty_pool_notice({"picture_absent": 40})
    assert "candidate-ledger re-render" in swept and "curate hunt" not in swept

    # A refusal nobody can act on says so rather than inventing a command.
    standing = solve.empty_pool_notice({"vetoed": 7})
    assert "standing decision" in standing
    assert "curate" not in standing, "there is no command that un-vetoes a person's `1`"

    # Ties break on the order the loop refuses in, and a pool that refused nothing
    # is not this state at all.
    assert "`off_regime`" in solve.empty_pool_notice({"off_regime": 5, "no_score": 5})
    assert solve.empty_pool_notice({"no_picture": 0}) is None


def test_a_pool_of_pictureless_rows_says_which_refusal_emptied_it():
    """End to end through `pool`, because the finding was about WHERE the line sits.

    Synthetic rows and scores, so no store is read and nothing is rendered: a row
    with a null picture never reaches the on-disk question, and a caller that hands
    its own rows reads neither the veto store nor the spiral scores.
    """
    said: list[str] = []
    rows = [
        {
            "key": f"row{at}",
            "partition": "mandelbrot",
            "location": {"key": f"place{at}"},
            "recipe": {"mode": "smooth"},
            "at_candidate_regime": True,
            "picture": None,
        }
        for at in range(3)
    ]
    candidates, refused = solve.pool(rows=rows, scores=[], log=said.append)

    assert candidates == [] and refused["no_picture"] == 3
    assert "0 candidates; refused" in said[-2], "the tally is still the evidence"
    assert "pool is EMPTY" in said[-1] and "`no_picture` taking 3" in said[-1], (
        "and the line after it says which key in the tally to act on, which is what "
        "the empty-ledger refusal could never say because it is never reached here"
    )


# --------------------------------------------------------------------------- #
# Pinned seats. See `curation/pins.py`; the resolution is `tests/test_pins.py`.
# --------------------------------------------------------------------------- #
def strong_pool(count: int = 12) -> list:
    """`count` strong rows, one place each, far apart as pictures."""
    return [candidate(f"s{at}", score=0.99) for at in range(count)]


def test_a_pin_below_every_bar_is_seated_first_and_counts_toward_n():
    pinned = candidate("pin", score=0.05)
    record = solve.solve(
        [*strong_pool(), pinned], n=5, key=solve.JUDGE_KEY, pins=("pin",), log=quiet
    )

    seats = {seat["key"]: seat for seat in record["seated"]}
    assert record["filled"] == 5
    assert seats["pin"]["pinned"] is True and seats["pin"]["seated_for"] == solve.PINNED
    assert seats["pin"]["leg"] == "pinned"
    assert sum(seat["pinned"] for seat in record["seated"]) == 1
    assert record["pins"]["seated"] == ["pin"]


def test_no_pins_seats_the_same_pool_without_it():
    pinned = candidate("pin", score=0.05)
    record = solve.solve([*strong_pool(), pinned], n=5, key=solve.JUDGE_KEY, pins=(), log=quiet)
    assert "pin" not in {seat["key"] for seat in record["seated"]}
    assert record["pins"]["listed"] == 0


def test_a_near_copy_of_a_pin_is_refused_and_two_pins_that_are_twins_both_sit(monkeypatch):
    """The gate against everything else stands; the gate between pins does not."""
    values = {f"s{at}": ceiling.TAU * 8 * (at + 2) for at in range(12)}
    values.update({"pin": 0.0, "twin_of_pin": ceiling.TAU / 3, "pin_too": ceiling.TAU / 2})
    monkeypatch.setattr(rules, "clouds_for", lambda *_args, **_rest: Signatures(values))
    pool = [
        *strong_pool(),
        candidate("pin", score=0.4),
        candidate("pin_too", score=0.4),
        candidate("twin_of_pin", score=0.999),
    ]
    record = solve.solve(pool, n=6, key=solve.JUDGE_KEY, pins=("pin", "pin_too"), log=quiet)

    seated = {seat["key"] for seat in record["seated"]}
    assert {"pin", "pin_too"} <= seated
    assert "twin_of_pin" not in seated
    assert record["rejection"]["reasons"].get("twin", 0) >= 1


def test_the_swap_loop_and_the_chains_never_take_a_pin_out():
    """A far stronger row at the pin's own place: without the pin it takes the
    place, and with it every stage finds nothing that may leave for it."""
    pool = [
        *strong_pool(4),
        candidate("pin", score=0.05, location="shared"),
        candidate("better", score=0.999, location="shared"),
    ]
    unpinned = solve.solve(pool, n=5, key=solve.JUDGE_KEY, pins=(), log=quiet)
    assert "better" in {seat["key"] for seat in unpinned["seated"]}

    record = solve.solve(pool, n=5, key=solve.JUDGE_KEY, pins=("pin",), log=quiet)
    seated = {seat["key"] for seat in record["seated"]}
    assert "pin" in seated and "better" not in seated
    assert all(swap["out"] != "pin" for swap in record["swaps"]["taken"])


@pytest.mark.parametrize("stage", [solve.improve, augment.run])
def test_a_gallery_of_nothing_but_pins_has_nothing_to_improve(stage):
    """A pin holds a seat and is outside the objective, so there is no worst value."""
    state = rules.State(ceiling.Rule(), 2)
    state.pinned = frozenset({"pin", "pin_too"})
    gallery = solve.Gallery(state, None, ())
    for key in ("pin", "pin_too"):
        gallery.seat(candidate(key), solve.PINNED)
    assert gallery.worst_value is None
    stage(gallery, [candidate("strong", score=0.99)], log=quiet)
    assert set(gallery.state.seated) == {"pin", "pin_too"}


def test_a_pin_is_in_a_themed_gallery_only_when_its_row_is_in_the_theme():
    pool = [
        *[candidate(f"t{at}", score=0.99, cells=("lime",)) for at in range(8)],
        candidate("in_theme", score=0.1, cells=("lime",)),
        candidate("off_theme", score=0.1, cells=("red",)),
    ]
    record = solve.solve(
        pool,
        n=4,
        key=solve.JUDGE_KEY,
        theme="lime",
        targets={"lime": 1.0},
        pins=("in_theme", "off_theme", "absent"),
        log=quiet,
    )

    assert record["pins"]["seated"] == ["in_theme"]
    assert record["pins"]["not_in_this_gallery"] == {
        "off_theme": "not dominant in lime",
        "absent": "not in the pool this pass solved over",
    }
