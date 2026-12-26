"""Choose the gallery: a stratified view, a greedy seed, and swaps to exhaustion.

One leg, one pool, one command. This project used to have two — a sequential
`curate seat` that walked a ranked list, and an exact `curate solve` that stated
the same intentions as a mixed-integer program and handed them to HiGHS. They
chose from **different pools** under two copies of most rules and two different
rules for one of them, which is a divergence nobody finds by reading either file.
Both are gone and this is what replaced them.

## Why the exact solve is retired

`PROBE_ilp_n1000` measured it against the thirty-minute bar production wants at
n=1000: killed at a hard 1800 s having reached stage 3 of round 1, with no
incumbent, no gap and no record. The bar was not missed narrowly — one
cutting-plane round did not finish, and the round count grows with `n`.

The headline was not branch-and-bound. **46% of the budget went to the greedy
seed** before the solver ran, and the seed still failed: 534 of 1000 seats. It
measured every pair of `[candidate, *seated]` once per candidate it considered,
so it was O(seats^2) per candidate and cubic overall. The model itself was free —
0.4 to 0.6 s to build, and *literally the same matrix* at n=150 and n=1000, only
the bounds moving — so shrinking the program buys nothing.

So the shipping method is **anytime**: it holds a valid gallery from its first
seat and improves it until it runs out of improvements or out of clock. Nothing
here claims optimality and nothing here needs a solver.

## The four steps

1. A **view** ([`curation.view`]): the pool above its per-mode bars, one row per
   place plus each place's best row per stratum, then per `(kind, mode, cell)`
   either the whole stratum or a band-blind slice of it. The pool is never
   mutated and the strata, their sizes and the draw seed are on the record.
2. The **rules** ([`curation.rules`]): one set-level predicate each, over
   incremental state. `admits` for the seed, `counted_removals` and then
   `narrowed` for the swap loop, and never a sequential copy beside a set copy.
3. A **greedy seed** in the seating order this project already had — the mandated
   constraints from their own subpools scarcest first, then the ranked walk.
4. **1-swap improvement**: one seat out, one candidate in, accepted only on
   strict lexicographic improvement, until a full pass finds none.

## The objective, and it is strict

Lexicographic, in this order, and a swap is taken only if it improves one tier
without making an earlier one worse:

1. **seats filled** — every one above its own mode's bar, because that is what
   the pool is;
2. the **shortfall** against every demand the pass was given — the mode floors
   and any colour target — minimized. Fewer short seats is better and nothing is
   ever padded;
3. the **worst seated score**, maximized;
4. the **sum**.

The rank quantity is [`DEFAULT_KEY`], and since 2026-09-07 that is [`CASCADE_KEY`]:
[`RANK_KEY`]'s fitted four-column form below [`Q4_BAR`] and the fine-tier head's
`P(>=4)` above it. [`RANK_KEY`] alone is what the ranking retention uses and what
every gallery between 2026-08-28 and the flip was seated in; `p_ge4` alone is
neither. **A new solve may name [`CASCADE_KEY`] or `p_ge4` and not [`RANK_KEY`]**,
which was deprecated on 2026-09-08 — see [`OFFERED_KEYS`] — and every key any
record names is still resolved.

The pool a solve seats over is narrowed by [`DEFAULT_FINE_BAR`] first, and since
2026-09-08 that is a bar rather than no bar at all. **The level is only readable
beside the head it is stated on**: `0.50` on `auc_ge4_more_seed2` until
2026-09-09, `0.184` on the corrected refit until 2026-09-10, and `0.030242` on
the `drop_high_asymmetric` k=3 ensemble since — three levels, one gate, 27.76% of
the pool at each of them.

**A filled floor outranks the worst seat, and that is the ruling.** Matt's, and
it is what "grab where possible" means: a mode this pool *can* represent is
represented, and the price is paid out of the weakest seat rather than out of the
roster. The retired program had these two the other way round — its stage 2
maximized the floor and the mode penalty lived in stage 3 beneath it — and that
order needed a guard, because the worst seat is by construction a scarce mode's,
trading it for a strong `smooth` lifts the floor value, and a tier beneath it
cannot buy the representation back. Under this order there is nothing to guard: a
met demand is kept by the order itself, since giving it back is a tier-2 loss no
tier below it can pay for. The guard that used to reconcile them is gone, and so
is the reading that made it necessary. `swaps.by_tier` is where to read what the
loop actually traded, and a swap that fills a short floor at the cost of the worst
seat is now the ordinary case rather than the refused one.

## A shortfall is not infeasibility

Every unseated candidate is recorded with the rule that refused it, aggregated by
cell, family, mode and partition, and that aggregate is the product — it is the
"what do we make next" answer. But a shortfall here means *this leg did not find
it* and never *the pool does not hold it*. The only infeasibility claims this
project makes are [`curation.headroom`]'s necessary conditions.
"""

from __future__ import annotations

import json
import math
import time
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from pathlib import Path

from fractal_wallpapers.curation import augment as augment_module
from fractal_wallpapers.curation import (
    backfill,
    candidate_ledger,
    ceiling,
    distinct,
    floors,
    mode_policy,
    recipes,
    rules,
    signatures,
    view,
)
from fractal_wallpapers.curation import pins as pins_module
from fractal_wallpapers.curation import stamps as stamps_module
from fractal_wallpapers.labeling import store as label_store
from fractal_wallpapers.palettes import dominance
from fractal_wallpapers.paths import rehome, tracked_name, under

#: The schema every record this module writes carries.
#:
#: **2**: the leg became the stratified view, the greedy seed and the 1-swap
#: loop, and the exact solve was retired. A schema 1 record is an ILP's — it
#: carries `relaxation`, `rounds` and `cuts`, and it was taken over a pool the
#: per-mode bars had never been applied to. The two are not comparable galleries
#: and no reader should try.
#:
#: The themed leg did **not** bump it. Its whole footprint on the record is the
#: `theme` block, which is `None` on every unthemed pass, and the rule that
#: actually ran was always named in `rules.diversity` — so two unthemed schema-2
#: galleries mean the same thing before and after it, which is what a schema
#: number is for. What is not comparable is a themed record against an unthemed
#: one, and that is a different diversity rule rather than a different schema.
SCHEMA = 2

#: The prose this module's records carry on their `*_is` / `*_are` fields, in
#: one place. The builder reads it at write time and the row still carries the
#: sentence WHOLE — nothing here is a pointer, and a record read years later off
#: the archive tier needs no checkout to resolve. Not versioned either. The
#: argument for both, and the reason not to re-propose the pointer, is at
#: `fractal_wallpapers/README.md`'s *A record's prose has one copy in the source
#: and a whole copy on every row*.
SCHEMA_NOTES: dict[str, str] = {
    "cell_at_bar_is": "how many rows dominant in this cell clear the effective bar. "
    "This is the population the seats are chosen from, and a number under `n` is a "
    "record that could not fill",
    "lift_is": "added to p_fine, so the forced set keeps its OWN order among itself. "
    "A flat constant would make the tie-break inside one colour cell arbitrary, which "
    "is the comparison a forced pass exists to observe",
    "unread_are": "not lifted. The head has no reading to raise and unknown never "
    "outranks measured, so the row is as unforced as it was and the fine bar drops it",
    "unscored_are": "excluded. The head has read exactly the clearing set, so an "
    "unread row is one the render judge's per-mode bar refuses anyway",
    "forced_over_the_bar_is": "rows this bar admitted that were FORCED over it — their "
    "column reading carries solve.FORCED_LIFT and is not a probability. Zero on every "
    "pass that forced nothing, which is every shipped pass",
    "drops_are": "the weakest seated by the leg's own key, inside the set of seats "
    "whose departure would admit the candidate. Every one of them is offered: what a "
    "swap may give back is the objective's business. The one heuristic here, and it is "
    "about which removals are OFFERED and never about which are accepted",
    "met_demands_are": "kept by the tier ORDER and by no guard. A removal that takes a "
    "met demand short loses tier 2, and tiers 3 and 4 cannot pay for one. This carried "
    "a `protected` set and a `demands_kept` flag while the worst seat outranked the "
    "shortfall; the tiers were swapped on 2026-08-31 and both went with them",
    "fold_is": "what the neutral pre-selection did with a place it folded into another. "
    "`pool` relabels — the rows stay and the seat constraint reads one seat per CLUSTER "
    "— and `delete` destroys them, which is what shipped until 2026-09-09. `null` is a "
    "pass with no pre-selection. A record whose config is silent either predates "
    "2026-09-09 and folded `delete`, or carries the answer on `preselection.fold`, "
    "which the walk writes itself. See distinct.POOL",
    "theme_bar_is": "the themed path takes the lower of the shipped fine bar and the "
    "p_fine of its cell's `multiple * n`-th best candidate, floored at `floor` — see "
    "solve.themed_fine_bar. `null` is a pass that was not themed or ran unbarred. A "
    "record that does not name the field at all was taken before 2026-09-11, when a "
    "themed pass inherited the general bar and drew from 3.7% of the pool; one that "
    "spells it `themed_bar` was taken before 2026-09-12, when it was renamed to sort "
    "beside `theme` here",
    "forced_is": "how many rows --forced lifted to the top of the fine column BEFORE "
    "the bar, the neutral pre-selection and the cascade — solve.FORCED_LIFT, an "
    "order-preserving `1 + p_fine` so the forced set keeps its own order. STAGED and "
    "off by default: `0` is a pass that forced nothing, and a record that does not "
    "name the field at all was taken before 2026-09-09. It forces an OFFER and never "
    "a seat: every rule still applies",
    "fine_bar_is": "a bar on the gallery-grade head's p_fine(>=4), applied to the pool "
    "BEFORE anything else runs — the per-mode bars, the neutral pre-selection and the "
    "view are all taken over what it leaves. `null` is NO bar; the flag is `--fine-bar` "
    "and `solve.at_fine_bar` is the door. A record that does not name the field at all "
    "was taken before 2026-09-07 and ran unbarred. THE DEFAULT HAS MOVED THREE TIMES: "
    "null until 2026-09-08, 0.50 until 2026-09-09, 0.184 until 2026-09-10, 0.030242 "
    "since — and every move since the first was a MATCHED level under a new head "
    "rather than a change of strictness, so `fine_bar` is only readable beside "
    "`fine_head` below",
    "fine_weights_is": "the sha256 of the FP32 checkpoint(s) behind `fine_head`'s column "
    "— for the shipped k=3 recipe a digest of the three member hashes in seed order, "
    "gallery_grade_train.weights_digest. A run NAME survives a retrain and the scores under "
    "it do not, which is what this closes. `null` is a record taken before 2026-09-14, when "
    "p_fine carried no hash at all, or on a box that has never scored the pool. NOT the fp16 "
    "release artifact: a clone scoring with the published head stamps its own rows "
    "differently and that is correct",
    "fine_head_is": "the gallery-grade run whose `p_ge4` this pass could read — the "
    "run named on every row of `gallery-grade score-pool`'s output. `null` is a "
    "machine that has never scored the pool, and a record that does not name the "
    "field was taken before 2026-09-09, under `auc_ge4_more_seed2`",
    "mode_ceilings_is": "at most ceil(share * seats filled) seats of the named mode — "
    "ceiling.share_of, the spiral cap's own arithmetic and the one spelling a colour "
    "target is stated in. A GUARD against a runaway and not a target: it is set above "
    "what the gallery does unaided, so the reading it gives is the `mode_ceiling` "
    "refusal column, and a zero there is the expected answer. On since 2026-09-05, so "
    "a record that does not name it ran with NO per-mode ceiling",
    "augment_is": "augmenting chains — one seat ejected and two inserted in its room. "
    "THE ONLY STAGE THAT RAISES THE SEAT COUNT: a 1-swap conserves it. On since "
    "2026-09-04, so a record that does not name the flag ran WITH it and is not "
    "comparable to one taken before that",
    "deadlocked_is": "a row dominant in a starving cell that the ALLOWANCE refused for "
    "a DIFFERENT cell it is also dominant in — a seat charges about 2.1 cells, so the "
    "companion being full is a way to starve a cell that neither its own allowance nor "
    "its own supply can show. `deadlocked_on` names the cells that were full",
    "q4_bar_is": "a statistic on this record and not the pool rule. What the pool "
    "is is headroom.bars, which puts a mode without enough places above P(>=4) on "
    "P(>=3) instead — so a fallback mode's seats sit below this legitimately",
    "truncation_is": "the --locations cut. It runs AFTER the neutral "
    "pre-selection and cuts CLUSTERS since 2026-09-09; before that it ran one "
    "line after the fine bar and cut places, so a record carrying "
    "`reachable_locations` instead of `reachable_clusters` was taken under the "
    "old placement",
    "unranked_are": "sorted last and never refused: no rule acted on them",
    "floor_is": "SOFT, and one demand per chromatic cell on the objective's "
    "shortfall tier — it never refuses a candidate and never makes a solve "
    "infeasible. A cell the pool cannot fill is a row in `shortfalls.cell_floors`. "
    "`null` is a pass that carried no colour floor: every record before 2026-09-09, "
    "and every themed pass since, a theme being one cell by construction",
    "short_fill_is": "this pass seated fewer than solve.SHORT_FILL_SHARE of the seats "
    "it was asked for, `bar` being that share of `asked`. A RESULT and never an error: "
    "no stage was skipped, the exit status did not move, and the gallery, the record and "
    "the contact sheet are all real. `null` is a pass that came in at or above the bar, "
    "which is where every ORDINARY short seating here lands — a threads-heavy pass seats "
    "484 of 1000 by design and a family on a `reachable` bar ships small on purpose, so "
    "the bar sits well under both. What it catches is the pass that seated 4 of 100 "
    "against a pool that had nothing in it. A record that does not name the field at "
    "all was taken before 2026-09-14",
    "starved_are": "a floor above zero that went unfilled. Read `per_mode` for "
    "which: a mode with `clearing` above `seated` lost its seats to a rule named "
    "in `refused_by`, and one with `clearing` at `seated` had nothing left to seat",
    "floor_never_needed_are": "asked for nothing, so they cannot have gone short",
    "forced_are": "lifted whatever the bar says, their reading already carrying "
    "solve.FORCED_LIFT. Zero on every shipped pass",
    # The rest name a number the pass only knows at write time, or say one of two
    # things depending on which branch ran. A template is formatted at the site
    # and a branch is chosen there: either way the row carries the finished
    # sentence, which is the whole property, and the prose still has one copy.
    "bar_from_is": "which of the three inputs settled `effective_bar`, so nothing "
    "has to be recomputed to know. `shipped` is a cell rich enough that `min` "
    "returned the shipped bar; `reachable` is its `multiple * n`-th best coming in "
    "under that bar and above the floor; `floor_unreachable` is a cell that cannot "
    "field `multiple * n` scored rows at all, which is `reachable: null`; "
    "`floor_below` is a cell that can and whose `multiple * n`-th best is itself "
    "under the floor. THE LAST TWO ARE THE SAME NUMBER in `effective_bar`, "
    "`relaxed` and `floor`, and that is the whole reason this field exists — see "
    "solve.themed_fine_bar. A record that does not name it at all was taken before "
    "2026-09-12",
    "reachable_is": "the p_fine of the {wanted}th best candidate dominant in this "
    "cell, over the pool BEFORE any bar. `null` is a cell that holds fewer than that "
    "many scored rows at all, in which case the bar is the floor and the gallery "
    "ships small — unfilled beats padded and there is no padding branch",
    "key_is": "which key this cut ranked clusters on. {fine} is the "
    "fine-tier head's reading, {coarse} the raw judge column, 'both' a "
    "cut where some clusters had a reading and some did not. **A record carrying no "
    "`key` here cut on {coarse}**, and on places rather than clusters",
    "explained_is": "one entry per key ASKED about: `{seated}` is in this gallery, "
    "`{gone}` is not in this pool at all any more, and anything else is the rule "
    "that refused it — the same vocabulary `reasons` counts",
    "bars_are": "the pool definition. curation.headroom.bars: P(>=4) for a mode with "
    "enough places above it, P(>=3) for one without",
    "bars_are.relaxed": ". RELAXED for this themed pass: every accepted mode on the "
    "P(>=3) crossing",
    "group_cap_is.shipped": "max(1, floor({rate} x n)), three "
    "times the main gallery's rate and a share of n alone. It was ceil(2n/P) until "
    "2026-09-05, so a themed record taken before that ran under a cap its own "
    "pool set; and the share was 0.05 until 2026-09-12, so a record taken before "
    "THAT ran at two thirds of this cap",
    "group_cap_is.named": "named by the caller, overriding ceiling.themed_group_cap",
    "floors_are.uniform": "one floor for every mode",
    "floors_are.per_mode": "per mode",
}


#: The subtree this leg's record and its sheet land in.
UNIT = "solve"

#: The bar the record counts seats against, on **raw** `P(>=4)`.
#:
#: [`floors.RELEASE_ADVISORY`], which is the natural rank cutpoint of a CORN
#: probability and answers "would this head call the picture a fourth-class
#: wallpaper". It is deliberately NOT a measured crossover: no isotonic fit of a
#: human `q4` verdict against this head's fourth cutpoint exists, and the two
#: heights this project has fitted ([`floors.MEASURED_RELEASE_FLOORS`]) are both
#: `P(>=3)` and neither transfers to a different cutpoint.
#:
#: It is a **statistic on the record and not the pool rule**. What the pool is
#: is [`headroom.bars`] — the same height on `P(>=4)` for a mode with enough
#: places above it, and `P(>=3)` for one without — so a fallback mode's seats
#: are legitimately below this and the count says so rather than refusing them.
Q4_BAR = floors.RELEASE_ADVISORY

#: What the bar is a bar **on**. Spelled out because one head emits three
#: cutpoints and a count says nothing without naming which one it counted.
Q4_BASIS = (
    "raw P(>=4) from the render judge, against the natural rank cutpoint of a CORN "
    "probability. NOT a measured crossover: both release heights this project has fitted "
    "are P(>=3) and neither transfers to the fourth cutpoint. A human-derived q4 crossover "
    "replaces this, and a count taken across the change names its own bar"
)

#: How many seats of a gallery one production mode's floor is worth under the
#: **flat** rule: a hundredth, so the floor is `floor(n / 100)` — 0 at n=20, 1 at
#: 150, 10 at 1000. It is not the default any more; [`mode_policy.seat_floors`]
#: is, and `--flat-floor` is the way back to this one.
SEATS_PER_MODE_FLOOR = 100

#: The render judge's fourth cutpoint alone, which is what every gallery this
#: project shipped before 2026-08-28 was ordered by. Still reachable by name.
JUDGE_KEY = "p_ge4"

#: [`curation.rank_key`]'s fitted four-column form — the location head, both
#: judge cutpoints and the flatness column. **This is the rank quantity the
#: objective is stated in**: `p_ge4` alone is not it. Four since 2026-09-06; the
#: fifth was a calibration stratum and [`curation.rank_key`] carries what it was.
RANK_KEY = "rank-key"

#: **The cascade, and it is the default since 2026-09-07.** Above [`Q4_BAR`] the
#: order is the fine-tier head's — `models/gallery_grade/`, fitted on human
#: verdicts about pictures that had already cleared the gate — and below it
#: nothing changes: those rows keep [`RANK_KEY`]'s value exactly.
#:
#: Two things make this a cascade rather than a fourth column. The head's output
#: is **undefined below the bar**, because every row it was fitted on had cleared
#: one, so a pool-wide ranking off it would rank rows it has never seen the like
#: of. And the two stages are not on one scale, so the values are separated by a
#: constant: an above-bar row is `1 + <fine score>` and a below-bar row is its
#: rank-key value, which keeps every above-bar row ahead of every below-bar one
#: and leaves the order *within* each stage the one its own quantity gives.
#:
#: **Seating only.** [`RANK_KEY`] is still what retention ranks on — see
#: `candidate_ledger.sweep._prune_ranks` — and adopting this changed nothing
#: there. What a prune keeps is a separate question from what a gallery seats,
#: and the whole argument for leaving it that way is `curation/README.md`'s *The
#: prune ranks on `rank_key` and a gallery seats on the cascade, and below the bar
#: those are one order*: the two keys agree everywhere the prune mostly works, the
#: ruling went to the reversible decision, and [`RANK_KEY`] cannot be retired
#: while this key exists because [`cascade_order`] is built on its mapping.
CASCADE_KEY = "cascade"

#: The keys this module can **resolve** — every key a record on this machine
#: names. [`ranking_for`] takes all three and always will: the 62 records taken
#: before 2026-09-08 were seated on [`RANK_KEY`] and have to stay re-runnable and
#: interpretable, and [`cascade_order`] is built on [`RANK_KEY`]'s mapping besides.
KEYS = (RANK_KEY, JUDGE_KEY, CASCADE_KEY)

#: The keys a **new** solve may name, which is not the same list.
#:
#: [`RANK_KEY`] was deprecated as a seating key on 2026-09-08, Matt's ruling —
#: *the `p_fine` seating is the way* — so `curate solve` no longer offers it and a
#: fresh gallery cannot be seated on it by name. **Nothing was deleted.**
#: [`curation.rank_key`] is untouched, it is still what `_prune_ranks` ranks
#: retention on, it is still the below-bar half of [`cascade_order`], and
#: [`ranking_for`] still resolves it for anything replaying an old record — which
#: is the whole of what "readable" has to mean here.
OFFERED_KEYS = (CASCADE_KEY, JUDGE_KEY)

#: **One key with two spellings, and this is the one a record uses.**
#: [`RANK_KEY`] is typed with a hyphen and has written itself with an underscore
#: everywhere it lands on a record — [`rank_key.order_for`]'s coverage block, and
#: the 121 solve records that name it. [`CASCADE_KEY`] and [`JUDGE_KEY`] have one
#: spelling each and are absent here. [`ordered_by`] reads it, so a record says
#: the same thing whether or not a coverage block came with the order.
RECORD_SPELLING = {RANK_KEY: "rank_key"}

#: **The sort key this leg walks unasked**, since 2026-09-07: [`CASCADE_KEY`].
#:
#: It was [`RANK_KEY`] from 2026-08-28, on Matt's acceptance by eye off the
#: four-arm contact sheets at `n = 150`, and [`RANK_KEY`] is still what the
#: cascade's below-bar half hands back — so this flip changes the **top** of a
#: gallery and leaves the rest of the order where it was. Matt's ruling,
#: 2026-09-07, on the fine-tier head's pre-registered bar.
#:
#: `--key p_ge4` stays typeable and is the render judge alone, which is what
#: everything before 2026-08-28 ran. **`--key rank-key` does not** — it was
#: deprecated on 2026-09-08 and is off [`OFFERED_KEYS`]; it is still resolved for
#: a record that names it, and it is still the order every gallery between
#: 2026-08-28 and the cascade flip was seated in.
#:
#: It moves the **order and the objective** and nothing else. Every bar, the
#: clearing rule and the neutral pre-selection still read the judge's own columns,
#: and retention is untouched — see [`CASCADE_KEY`].
#:
#: ⚠ **It costs a store.** The cascade refuses without
#: `gallery_grade_train.pool_scores_path()`, so an unflagged seating on a machine
#: that has never run `gallery-grade score-pool` now stops rather than seats. That
#: is the intended direction: a silent fall back to [`RANK_KEY`] would be a record
#: naming a key it did not run.
DEFAULT_KEY = CASCADE_KEY

#: **The palette-group cap rule this leg runs under unasked**, since 2026-08-28:
#: the proportional one, `max(1, floor(GROUP_CAP_RATE * n))`. The ckpt-88 ruling.
#: [`ceiling.IDENTITY`] — one seat a map — is still what a caller gets by naming
#: it. Below `1 / ceiling.GROUP_CAP_RATE` seats the two produce the same cap.
DEFAULT_GROUP_CAP = ceiling.PROPORTIONAL

#: **What share of the seats may sit at a spiral location, unasked**: a tenth.
#: Matt's ruling, 2026-09-04. It was `None` until then, so every record on this
#: machine that does not name the flag ran **uncapped** and is not comparable with
#: one that ran under this — a record's own `config.spiral_cap` is the reader, and
#: `20260904T080248Z` and `20260904T134242Z` are the uncapped tracked galleries.
#:
#: The evidence, off `20260904T023748Z`, the first capped gallery: the cap cost
#: **27 seats** of 1000 at `n = 1000` (914 against 941), met every demand, and
#: bound to the last seat — `ceil(0.10 x 914) = 92` allowed and exactly 92 taken.
#: What it acted on is a pool that was **27.75%** spiral on its clearing rows and
#: a gallery that was already **26.4%** before any cap existed, so the diversity
#: rule and the colour allowance were suppressing spirals by a point and a half
#: and no more. A tenth is under half of what the gallery was doing on its own,
#: which is why this is a ruling rather than a tuning.
#:
#: `None` is still typeable and still means **no cap at all**, which is a
#: different record from `1.0`: at 1.0 the cap runs and does not bind, and the
#: `spiral` refusal column says so. Unasked, this is what runs.
DEFAULT_SPIRAL_CAP = 0.10

#: **The per-mode ceilings this leg runs under unasked**: `threads` at a fifth of
#: the seats. Matt's ruling, 2026-09-05, and it is a **guard against a runaway
#: rather than a setting expected to bind**.
#:
#: What it is set against, off the post-8h n=1000 census in
#: `MINE_overnight_8h_0905`: `threads` took **187 of 1,000 seats** on a pool it is
#: 2.5% of — 7.5x a pool-mirror and 6x its own mode floor of 31 — which is the
#: largest such gap on the roster, `smooth` being 0.26x its mirror at 62.7% of the
#: pool. A fifth is above the 187 and under the next round number, so nothing on
#: today's pool is refused by it and a pool that drifted another 7% in the same
#: direction would be.
#:
#: `{}` is the spelling for **no ceiling at all**, which is what every record
#: before this ran under, and it is what `--mode-ceiling none` produces. A mode
#: absent from the mapping is not capped by this rule. The shape is the spiral
#: cap's, deliberately: a share of the **realized** seat count through
#: [`ceiling.share_of`], counted last among the counted rules, and on `config` so
#: a tracked manifest can say which it ran.
DEFAULT_MODE_CEILINGS: dict = {"threads": 0.20}

#: How many of the refused the contact sheet shows beside the seated, per rule.
#: Enough that a rule's refusals are a sample rather than an anecdote, few enough
#: that the page is one page.
SHOWN = 6

#: How many of the seats the bottom-quartile attribution block is cut at. A
#: quarter, of the seats and never of the pool: the question it answers is "which
#: legs are placing the weakest wallpapers this gallery ships".
BOTTOM_QUARTILE = 0.25

#: How far under `n` a seating has to land before the leg says so loudly: **a
#: quarter**. Below `SHORT_FILL_SHARE * n` filled seats, [`solve`] closes with a
#: banner and puts a `short_fill` block on the record.
#:
#: ⚠ **It is a bar on NOTICING and never on accepting.** A short seating is a
#: legitimate result here and this project runs them as a matter of course: the
#: exit status does not move, no stage is skipped, and the gallery, the record and
#: the contact sheet are written exactly as they would be at a full fill. The
#: project's own automation branches on exit status, so a short pass that started
#: failing would break every caller that treats "the pool could not fill this" as
#: an answer.
#:
#: **Why it sits this far down.** Roughly half is the documented normal: a
#: `threads`-heavy pass seats **484 of 1000** — 48% — and a family solving against
#: a `reachable` bar comes in short by construction, because [`THEMED_BAR_FLOOR`]
#: takes what the cell has and there is no padding branch. A bar anywhere near
#: those fires on nearly every production pass, and a warning that fires on nearly
#: every pass is a warning nobody reads. A quarter sits well clear of the 484 and
#: still catches what this exists for: the `--n 100` run that seated **4** against
#: a pool with nothing in it, wrote a full contact sheet, exited 0, and said so in
#: one line in the middle of a long log.
#:
#: ⚠ **Do not repoint it at whatever the last pass measured.** It is not fitted to
#: a pool and it moves with no pool; it is the gap between "this pool is thin",
#: which is the ordinary reading, and "this pool is not there", which is the one a
#: reader has to be stopped for. A pass that came in at 30% is a thin pool and the
#: record's own `shortfalls` block is where that is read.
SHORT_FILL_SHARE = 0.25

#: How many seats the swap loop tries removing for one candidate. **Eight.**
#:
#: A candidate nothing is in the way of could in principle replace any of `n`
#: seats, and evaluating all of them would make one pass `n` times the size of
#: the view. The eight it does try are the eight **weakest by the rank key**
#: inside the set of seats that could leave, which is where every tier's
#: improvement lives: the sum improves by removing the weakest, and so does the
#: worst seated score.
#:
#: This is the one heuristic in the loop and it is about *which* removals are
#: offered, never about which are accepted — acceptance is strict lexicographic
#: improvement and nothing weakens it. A pass that finds no swap has found none
#: in this neighbourhood, which is what the record says.
SWAP_DROPS = 8

#: How large a removal set is still worth **scoring** before a picture is opened.
#:
#: The swap loop's last cheap question, and it is exact rather than a bound: every
#: seat that could leave for a candidate is in its COUNTED removal set, because the
#: diversity rule can only narrow that set. So a candidate for which *no* member of
#: the counted set improves the objective cannot be improved by any member of the
#: narrowed one either, and the picture the narrowing would have opened buys
#: nothing. See [`improve`] for the whole argument.
#:
#: The size bound is about cost and never about soundness. A candidate the
#: counted rules all admit has an EMPTY requirement list, and an empty list
#: intersects to every seated key — so the scan would be one `after_swap` a seat
#: against the single picture it is trying to save. Those candidates are exactly
#: the ones the diversity rule alone refuses, 5,341 of them at n=2000, and they are
#: left to the old path. 256 is over the per-cell allowance at both shipping sizes
#: (42 at n=1000, 84 at n=2000), which is what the counted set actually holds when
#: a rule is the reason.
PRECHECK_REMOVALS = 256

#: **The fine head's quality bar on the seatable pool, unasked: 0.030242**,
#: Matt's ruling of 2026-09-08 that there be one, at the level the last ⚠ below
#: moved it to on 2026-09-10 when the head under it changed again.
#:
#: A bar on `p_fine(>=4)` — the gallery-grade head's own `P(>=4)`, the column its
#: acceptance is stated on and the column [`cascade_order`] orders the top of the
#: pool by. At `X` it narrows the pool to the rows reading at or above `X` before
#: anything else runs, so the leg seats over a smaller and better population
#: rather than ranking a large one and hoping the order holds.
#:
#: It was `None` from the day it landed until 2026-09-08, while the ruling was
#: that it stayed a parameter until the rest of them settled and that the default
#: would flip in the same act that made the first cascade record. That act is
#: `20260908T144844Z`. **So a record that does not name the flag ran WITH the bar
#: from that stamp onward and WITHOUT it before**, and `config.fine_bar` on the
#: record is the only reader that can tell them apart — the 62 records taken
#: before it all carry `null` there.
#:
#: ⚠ **It costs the same store the cascade costs.** A row the head has no reading
#: for is excluded, so an unflagged seating on a machine that has never run
#: `gallery-grade score-pool` now seats nothing rather than seating the whole
#: pool. `--fine-bar` takes no `none` spelling; a pass that wants the unbarred
#: population passes `fine_bar=None` in process, which is what the 62 records'
#: own re-runs do.
#:
#: What the ratified bar does, measured 2026-09-07 at n=1000 over the
#: 277,542-candidate pool — `curation/MEASUREMENTS_decisions.md`'s *What a `p_fine` bar on
#: the view buys at n=1000, measured 2026-09-07*: it keeps a **quarter** of the
#: seatable pool (10,974 of 40,127 clearing rows), fills the same thousand seats,
#: raises the sum **1786.5 -> 1876.6**, and costs a demand shortfall of **0 -> 18**.
#: The median barely moves (0.9343 -> 0.9314), so what it buys is the deletion of
#: the gallery's worst fifth rather than a better gallery.
#:
#: ⚠ **A narrowed pool is a different cost regime**, and
#: [`augment.DEFAULT_SECONDS`] — five minutes, documented as never binding at the
#: shipping rungs — **does** bind there. See `curation/GALLERY.md`'s *A narrowed
#: view is a different cost regime, and the budget DOES bind there*.
#: ⚠ **0.50 -> 0.184 on 2026-09-09**, in the act that adopted the corrected
#: refit. **The column did not move and the gate did not move.** 0.184 is a
#: MATCHED constant, not a discovered one: it is the level at which
#: `corrected_auc_ge4_more_seed1` admits the same fraction of the pool that the
#: shipped `auc_ge4_more_seed2` admitted at 0.50 — 27.76%, measured on the
#: seed-`20260909` 8,000-row sample of that day's above-bar pool. The refit reads
#: the pool much more strictly on this column (9.6% of that sample clears 0.50
#: against 27.8%), so holding the flag still would have been a large, unruled
#: tightening of the gate dressed as continuity.
#:
#: **So the refit's benefit is in the ORDER inside the admitted pool, not in a
#: narrower admission.** Nothing here raises the bar. A reader comparing a
#: pre-adoption record with a post-adoption one is comparing two galleries drawn
#: from the same-sized population through different orderings, and any claim that
#: the gallery got choosier is a claim this constant does not support.
#:
#: ⚠ **It is not principled to three digits and the match will not hold.** It was
#: fitted to one sample of one pool on one day; mining into the thin cells moves
#: the pool's composition and the matched fraction drifts with it. Re-derive it
#: against a fresh sample rather than trusting the digits, and treat a drift as
#: information about the pool rather than as a reason to nudge the number.
#: `models/gallery_grade/README.md`'s *Adopted 2026-09-09* carries the derivation
#: and the alternatives that were measured and rejected.
#:
#: ⚠ **0.184 -> 0.030242 on 2026-09-10**, in the act that adopted the
#: `drop_high_asymmetric` k=3 ensemble. **The same matched fraction, re-derived,
#: and the column moved under it.** 27.76% of the day's whole above-bar pool —
#: 11,743 of 42,300 rows, not a sample — read through the ensemble's own column,
#: which is what a k=3 average does to a scale: averaging pulls the tails in, so
#: the mass sits an order lower than a single head's and the span runs [0,
#: 0.998005]. Nothing here raised or lowered the gate; the admitted count is the
#: same 27.76% it has been since 2026-09-09.
#:
#: **A level is not transferable between two runs of ONE recipe**, which is the
#: fact this constant now exists to carry. `adopt_and_record_20260910` refitted
#: the adopted recipe at its own seeds and derived **0.083975** for the same
#: fraction of the same pool where the approved column derives 0.030242 — a
#: factor of 3.7 between two runs of eleven identical lines. Derive it, always,
#: and `models/gallery_grade/README.md`'s *A fit here does not reproduce* says
#: what closed that.
DEFAULT_FINE_BAR = 0.030242

#: **Whether the augmenting-chain stage runs, unasked. ON**, Matt's ruling of
#: 2026-09-04 off the chains sheet.
#:
#: It is the only stage that can raise the seat count — a 1-swap conserves it, so
#: tier 1 was frozen at the seed until this landed. On the pool of that day it
#: took the gallery from **716 to 750 at n=750** and **911 to 1000 at n=1000**,
#: both to exhaustion, and 1,621 to 1,930 at n=2000 on its budget.
#:
#: A record that does not name the flag ran WITH it, and is not comparable to one
#: taken before this default existed. `--augment off` is the way back and is what
#: the identity pin runs under. See [`curation.augment`].
DEFAULT_AUGMENT = True

#: **Whether the colour floor runs, unasked. ON**, Matt's ruling of 2026-09-09,
#: shipped in the same act that took [`ceiling.K`] from 2 to 3.
#:
#: The floor is [`ceiling.Rule.required`] — `floor(Kf * t * n)`, 20 seats a cell
#: at n=1000 against an allowance of 63 — carried as one soft [`Demand`] per
#: chromatic cell. It cannot refuse anything and it cannot make a solve
#: infeasible: an unfillable cell is a **shortfall** on tier 2 of the objective,
#: recorded per cell in `shortfalls.cell_floors` and never an exception.
#:
#: **Off on the themed path**, and that is not a flag a themed caller sets: a
#: themed pass is deliberately one cell, so 48 floors would be 47 demands the
#: pass exists to fail. [`solve`] switches it off there the way it already swaps
#: the twin test out, and the record says so.
#:
#: `False` is the pass that ran with no colour floor at all, which is every
#: record before this and what `--cell-floor off` asks for. `config.ceiling.kf`
#: is `null` on such a record, so a reader is never left inferring it from a date.
DEFAULT_CELL_FLOOR = True

#: How many improvement passes before the loop stops and says so. A backstop and
#: not an operating parameter: the loop's own stopping rule is a pass that takes
#: no swap, and every pass takes at least one swap or is the last.
SWAP_PASSES = 200

#: How long one release row gets before the worker kills it. **A backstop and
#: never a budget.** The release leg has no clock: every row it plans is rendered
#: to completion. What this bounds is the row that has stopped making progress at
#: all — a quarter of an hour against a leg whose median row at 1280x720 ss2 is
#: single-digit seconds and whose worst recorded row was 799 s.
ROW_BACKSTOP = 900.0

#: What a candidate that broke no rule and simply lost is recorded as. It is a
#: far weaker statement than any of [`rules.RULES`] and is kept apart for that
#: reason: a mine aimed at this population would be aimed at nothing.
UNSEATED = "the_leg_had_no_seat_left"

#: What a candidate below its own mode's bar is recorded as. Not a refusal by any
#: selection rule — it never entered the population the leg chooses from.
BELOW_BAR = "below_its_mode_bar"

#: [`explained`]'s two answers that are not refusals: the key is in this gallery,
#: and the key is not in this pool at all (retired, pruned, or never here).
SEATED = "seated"
GONE = "not in the pool"

#: What a candidate whose **place** the neutral pre-selection refused is recorded
#: as. Kept apart from [`rules.RULES`] for the same reason [`BELOW_BAR`] is: it
#: is pool construction and not a seat this leg declined to give.
SAME_PLACE = "another_place_is_the_same_place"

#: What a candidate outside a THEMED pass's cell is recorded as. Pool
#: construction like [`BELOW_BAR`] and never a rule: the row was not refused a
#: seat, it was never eligible for one, and a themed leg's whole reading is which
#: of its own eligible rows it could not seat.
OFF_THEME = "not_dominant_in_the_theme"

#: What a candidate the view never reached is recorded as. The view is a
#: deliberate restriction and a row outside it was refused by no rule at all, so
#: reporting it as one would put the leg's own budget on the rejection ledger
#: dressed as a fact about the wallpaper.
OUTSIDE_THE_VIEW = "the_view_did_not_reach_it"

#: The legs a seat can be placed by, spelled as the leg itself spells them.
LEGS = {
    "mandate": "the scarcity leg: each mandated constraint from its own subpool, scarcest "
    "first, taking that mandate's best candidate nothing refuses",
    "general_pool": "the ranked walk down whatever the scarcity leg left, in the leg's own "
    "sort key, with every counted ceiling applied as it goes",
    "swap": "the 1-swap improvement loop: this seat replaced another one on a strict "
    "lexicographic improvement",
    "augment": "the augmenting chain: one seat was ejected and TWO were inserted in its "
    "room, which is how the seat count moves at all — a 1-swap conserves it. See "
    "curation.augment",
    "pinned": "the pinned list: a row data/curation/pins.json names, seated before the seed "
    "without asking any bar or rule and never taken out again. See curation.pins",
}

#: What a pinned seat's `seated_for` says, and the leg [`leg_of`] files it under.
PINNED = "pinned"


class SolveRefused(RuntimeError):
    """The gallery cannot be chosen."""


# --------------------------------------------------------------------------- #
# The pool.
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Candidate:
    """One ledger row, thinned to what a rule or the objective reads.

    Everything here is off the row. This leg renders nothing and opens no picture
    until the diversity rule asks one candidate for its pixel cloud.
    """

    key: str
    location: str
    partition: str
    mode: str
    group: str
    kind: str
    cells: tuple
    families: tuple
    score: float
    p_ge3: float
    picture: str
    #: Whether the spiral probe calls this candidate's **place** a spiral, joined
    #: at pool construction off [`curation.spiral_scores`]. `False` covers both
    #: "the probe says no" and "nobody has scored it", which is deliberate and is
    #: only safe because the cap is the sole reader: an unscored location counts
    #: toward nothing, and no rule anywhere may read this as `not_spiral`. The
    #: probability itself is on [`p_spiral`] for the record and never for a rule.
    spiral: bool = False
    #: `P(spiral)`, or `None` where the place has no score. For the record and the
    #: tentative gallery's columns; a rule reads [`spiral`].
    p_spiral: float | None = None
    #: The mode's own settings, off `recipe.mode_params` on the ledger row —
    #: [`hunt.Try.mode_params`]'s member, same name and same meaning. Carried so a
    #: recorded gallery row can spell the seat's `(mode, settings)` pair; **no rule
    #: reads it**, and the objective cannot see it.
    #:
    #: It is off the recipe while [`mode`] is the ROUTED mode, so the two are not
    #: guaranteed to be a pair the roster ever named — see the routed-mode section
    #: of `curation/GALLERY.md`. That is the right way round: the settings are a
    #: fact about how the picture was made, and routing is a fact about what it
    #: counts as.
    mode_params: dict = dataclass_field(default_factory=dict)
    #: The place [`distinct.preselect`] folded this row's location into, or `None`
    #: where nothing did. Set by the pre-selection under `distinct.POOL` and by
    #: nothing else; a row at a place that stands on its own carries `None`, which
    #: is why the seat constraint reads [`cluster`] and never this.
    #:
    #: ⚠ **It is not a location and no join may read it as one.** It exists so
    #: that a near-duplicate cluster holds one seat without the rows at its
    #: absorbed places being destroyed to make that true — see [`distinct.POOL`].
    folded_into: str | None = None

    @property
    def above_bar(self) -> bool:
        return self.score >= Q4_BAR

    @property
    def cluster(self) -> str:
        """What the one-seat rule groups this row under: its own place, or the
        place [`folded_into`] names.

        The **only** thing the cluster id is for. [`location`] stays this row's
        true location everywhere a fact about a place is joined on — the spiral
        scores, the rank key's `loc_p_ge4`, the retention key, the ledger, the
        view's per-place layer, and every place count on a record — because a
        relabeled row tested for spiral-ness under another place's score is the
        failure the whole arrangement is built to avoid.
        """
        return self.location if self.folded_into is None else self.folded_into


#: The two commands that put pictures on this machine, spelled once because two
#: places here have to say them: the refusal for an **empty ledger** and the
#: notice for a pool that came back **empty with every row pictureless**. They
#: are one answer to one question — *nothing in front of me can be seated and no
#: re-read of a store will change that* — and a second spelling is a second
#: answer to keep in step with `cli/curate_mine_commands.py`'s parser.
RENDER_LEG = (
    "`fractal-wallpapers curate hunt run --name <leg> --unconditional N` then "
    "`fractal-wallpapers curate hunt merge --name <leg>`"
)

#: The order [`pool`]'s loop refuses in, which is what breaks a tie in
#: [`empty_pool_notice`]: two refusals level on count read as the earlier one,
#: because a row that would have been stopped by both was stopped by that one.
_REFUSAL_ORDER = (
    "niche_mode",
    "rejected",
    "vetoed",
    "off_regime",
    "no_picture",
    "picture_absent",
    "no_score",
)

#: What each of [`pool`]'s refusals is *fixed* by, for the one line it prints
#: when the pool comes back empty. A refusal with no entry here is one nobody can
#: act on — a person said no, or the roster does not buy the mode — and the
#: notice names it and stops rather than inventing advice.
#:
#: ⚠ **`no_picture` and `picture_absent` have different answers and that is the
#: point of counting them apart.** A row that was never drawn has no picture name
#: to put back, so `re-render` cannot reach it and only a hunt can; a row that
#: was drawn and swept still names its JPEG, so `re-render` is exactly the repair
#: and a hunt would be a redundant leg of hours.
_WHAT_UNSTICKS = {
    "no_picture": (
        "a row with no picture is a recipe and not a candidate — the diversity rule is read "
        "off pixels — and re-running the backfill cannot change that, because a backfill "
        "reads the two decision stores and DRIVES NO ENGINE. Pictures come from a render "
        "leg: " + RENDER_LEG
    ),
    "picture_absent": (
        "these rows still name their JPEG and the file is gone, which is `curate retention` "
        "doing its job rather than anything broken. `fractal-wallpapers curate "
        "candidate-ledger re-render` puts back the pictures the rows name; a hunt would be "
        "hours spent finding places this ledger already stands on"
    ),
    "off_regime": (
        "these rows were drawn under settings that are not the candidate regime, and a "
        "score read at one geometry does not transfer to another. Nothing re-reads its way "
        "out of that: the places have to be rendered again at the regime in force"
    ),
    "no_score": (
        "the pictures are here and nothing has judged them, so the objective has no column "
        "to read. `fractal-wallpapers curate candidate-ledger score` reads every picture "
        "through the judge shipped now"
    ),
}


def empty_pool_notice(refused: dict) -> str | None:
    """The line [`pool`] adds when it hands back **no candidates at all**, or `None`.

    ⚠ **This is the branch the false-summit message belongs on, and the
    empty-ledger refusal above is NOT it.** The reported machine ran a backfill
    that wrote 1,500 rows, every one of them pictureless; `seen` was 1,500, so the
    empty-ledger refusal never fired, and `curate headroom` printed
    `0 candidates; refused {...}` with the operator left to read a seven-key tally
    and work out which key was the one that mattered. An empty ledger and a ledger
    that refused itself whole are two different states and a caller has to be told
    which it is in — so both say so, in their own words.

    **A string and never an exception.** [`headroom`] is a census and reports
    refusals as data; a solve over an empty pool seats nothing and says so on its
    record. Turning this into a raise would make *the pool is thin* and *the pool
    is not there* two different exit statuses in callers that have always had one.

    The **dominant** refusal is named rather than all seven, because every one of
    them is already in the tally on the line above and what the reader is missing
    is which of them to act on. Ties break on [`_REFUSAL_ORDER`], which is the
    order the loop refuses in, so a tie reads as the first rule that would have
    stopped the row anyway. Not [`_WHAT_UNSTICKS`]: that one holds the four
    refusals a command can answer, in no particular order, and reading the
    tie-break off it would pick a different winner than the code does.
    """
    taken = {name: int(count) for name, count in (refused or {}).items() if int(count) > 0}
    if not taken:
        return None

    def _ranked(name: str) -> tuple[int, int]:
        at = _REFUSAL_ORDER.index(name) if name in _REFUSAL_ORDER else len(_REFUSAL_ORDER)
        return taken[name], -at

    worst = max(taken, key=_ranked)
    line = (
        f"[solve] ⚠ the pool is EMPTY: every one of the {sum(taken.values()):,} row(s) read was "
        f"refused, `{worst}` taking {taken[worst]:,} of them. "
    )
    return line + _WHAT_UNSTICKS.get(
        worst,
        "that refusal is a standing decision about those rows rather than a state to repair — "
        "a person said no, or the roster does not buy the mode — so a pool that is nothing but "
        "those rows is a pool with nothing left in it to seat",
    )


def pool(
    rows=None,
    scores=None,
    artifact=None,
    spirals=None,
    vetoed=None,
    require_pictures=True,
    log=print,
) -> tuple[list[Candidate], dict]:
    """`(candidates, what was refused)` — everything this leg may seat.

    Six exclusions, each a fact about the candidate rather than a quality bar. A
    row in a mode [`curation.mode_policy`] weights **0** is refused: the standing
    is that this project has stopped buying that mode, and a gallery is the last
    place it would be spent. A row a **person rejected** is refused: the ledger
    keeps it and carries the rejection precisely so that this honours it. A row a
    person **vetoed** is refused, which is the same principle one store further
    on — see [`curation.veto`], and `vetoed` below. A row at a regime other than
    the one the pool was made at is refused, because a score read at one geometry
    does not transfer to another. A row with **no picture on disk** is refused —
    its recipe is complete and it could be drawn again, but the diversity rule is
    read off pixels, and a candidate it cannot evaluate is one that would be
    seated untested. A row with no score is refused because the objective *is* the
    score.

    ## `vetoed` is this leg's whole knowledge of the veto

    A human `1` at the fine level takes a picture out of every future seating, and
    this is where that happens: one door into a solve, so no caller has to
    remember. [`curation.veto.render_keys`] is the set and
    [`curation.veto.refuses`] the test, both keyed on the render key rather than
    on the recipe key, because the label store and the ledger are two spellings of
    one picture. ⚠ It costs about **10.6 s** over today's 417,585 rows — the
    derivation is a `Decimal` normalization apiece — and the measurement and what
    was not done about it are at [`curation.veto`]'s docstring.

    Unsaid, the store is read — but **only when this call is reading the LEDGER
    too**, which is [`spirals`]' rule for [`spiral_scores`] and is here for the
    same reason: a caller that handed in its own `rows` is building its own pool,
    a pool of synthetic locations has no rows in the real label store to find, and
    a store reached unconditionally from production code is a store a test's
    isolation fixture cannot redirect. A caller that hands its own `rows` **and**
    wants the veto says so by handing the set — [`curation.headroom.population`]
    is the one that does, because its population is this one by definition.

    **Naming a picture and having one are two questions, and this asks both.**
    Until 2026-08-28 it asked only the first, and the gap is not small: `curate
    retention` drops the picture of everything outside the top five per (location,
    mode), which at this store is 30,040 of 128,368 rows (23.4%). All of them were
    admitted, and the diversity rule — the one rule that opens a picture — could
    not read them and so *admitted* them too. Rows it could not evaluate were
    exactly the rows it stopped applying to.

    The two are counted apart, `no_picture` against `picture_absent`, because they
    are different facts about a row: one was never drawn, the other was drawn and
    swept. Only the second is expected to grow.

    **`require_pictures=False` answers what a seating COULD seat once the pictures
    are back**, and it has exactly one caller: `candidate-ledger re-render
    --seatable`, which on a fresh box after `storage import` has none of them and
    has to know which to draw first. Every other rule still refuses; only
    `picture_absent` is not asked, and no seating may pass it.
    """
    from fractal_wallpapers.curation import veto as veto_module

    stored = candidate_ledger.stream() if rows is None else rows
    read = candidate_ledger.read_scores() if scores is None else list(scores)
    # On the LIVE judge only, for [`candidate_ledger.scores_by_recipe`]'s reason:
    # the sidecar is keyed on the artifact and a flattened join would put two
    # judges' scales into one objective.
    by_key = candidate_ledger.scores_by_recipe(read, artifact=artifact)
    if vetoed is not None:
        veto = set(vetoed)
    elif rows is None:
        veto = set(veto_module.render_keys())
    else:
        veto = set()
    if veto:
        log(f"[solve] {len(veto):,} picture(s) carry a human fine-level 1 and cannot be seated")
    refused = {
        "niche_mode": 0,
        "rejected": 0,
        "vetoed": 0,
        "off_regime": 0,
        "no_picture": 0,
        "picture_absent": 0,
        "no_score": 0,
    }
    seen = 0
    projected: list[dict] = []
    for row in stored:
        seen += 1
        recipe = row.get("recipe") or {}
        # The mode this candidate COUNTS as — see [`mode_policy.routed_mode`]. It
        # is taken before the roster is asked, because a row whose picture is the
        # smooth field spent by rank is a smooth picture on both questions.
        mode = mode_policy.routed_mode_of(row)
        if not mode_policy.is_accepted(mode):
            refused["niche_mode"] += 1
            continue
        if row.get("rejected"):
            refused["rejected"] += 1
            continue
        # Beside the rejection and after it: both are a person saying no, and the
        # order between them decides only which counter a row doubly refused
        # lands in. `veto` empty short-circuits inside `refuses`, so a synthetic
        # pool pays nothing at all.
        if veto_module.refuses(row, veto):
            refused["vetoed"] += 1
            continue
        if not row.get("at_candidate_regime"):
            refused["off_regime"] += 1
            continue
        if not row.get("picture"):
            refused["no_picture"] += 1
            continue
        colour = row.get("colour") or {}
        projected.append(
            {
                "key": str(row["key"]),
                "picture": str(row["picture"]),
                "location": str((row.get("location") or {}).get("key")),
                "partition": str(row.get("partition")),
                "mode": mode,
                # Off the recipe and NOT off the routed mode above: these are the
                # settings the picture was rendered under, whatever the row now
                # counts as.
                "mode_params": dict(recipe.get("mode_params") or {}),
                "group": str(recipe.get("palette_group")),
                "cells": tuple(colour.get("cells") or ()),
                "families": tuple(colour.get("families") or ()),
            }
        )
    # NO ROWS AT ALL, which is a different state from a ledger that refused itself
    # whole — see [`empty_pool_notice`], which is where the second one is said. A
    # reader here has nothing to look at, so this one raises.
    if not seen:
        raise SolveRefused(
            "the candidate ledger is empty, so there is nothing to choose over. Run "
            "`fractal-wallpapers curate candidate-ledger backfill` first — and read what "
            "it says about `recipe_only`, because a backfill on its own is not enough to "
            "get a seatable pool. It rebuilds rows out of the two decision stores and "
            "DRIVES NO ENGINE, so on a machine that has never run a render leg every row "
            "it writes carries a null picture and comes straight back here refused "
            "`no_picture`. The pictures come from a hunt: " + RENDER_LEG + "."
        )
    present = candidate_ledger.present_pictures(projected) if require_pictures else None
    # The spiral verdict is a fact about a PLACE, so it is joined here, once, off
    # the location-keyed store — the shape `tentative`'s `centered` column already
    # uses, and for the same reason: nothing under the candidate ledger carries it,
    # and a rule that asked per candidate would ask the same question thirty-two
    # times a location. A missing store is no cap and not an error: `spiral` is
    # then False everywhere and `spiral_scores` is what the operator runs.
    from fractal_wallpapers.curation import spiral_scores

    # A PARAMETER and not an unconditional read, for `tests/README.md`'s rule: a
    # store reached from inside production code is a store a test's isolation
    # fixture cannot redirect, and every guard that builds a three-row pool in
    # `tmp_path` would sweep this machine's real one instead. That is the
    # `candidate_ledger.prune` -> `intake.read_scores` failure, and it cost 4.5-10 s
    # a test before somebody found it. 0.184 s over 40,734 rows today, and it grows
    # with the store.
    # Unsaid, the store is read — but only when this call is reading the LEDGER
    # too. A caller that handed in its own `rows` is building its own pool, and a
    # pool of synthetic locations has no rows in the real store to find; reading it
    # would be 0.184 s of nothing, once per guard, growing with the store.
    if spirals is not None:
        scored = dict(spirals)
    elif rows is None:
        scored = spiral_scores.by_key()
    else:
        scored = {}
    line = spiral_scores.cut_at()
    if scored:
        log(f"[solve] {len(scored):,} location(s) carry a spiral score; the cut is {line:g}")
    else:
        log(
            "[solve] no spiral score store: every location reads as UNKNOWN and the share "
            "cap can refuse nothing. `fractal-wallpapers curate spiral-scores build`"
        )
    out: list[Candidate] = []
    for held in projected:
        if present is not None and held["key"] not in present:
            refused["picture_absent"] += 1
            continue
        reading = by_key.get(held["key"])
        if reading is None or reading.get("p_ge4") is None:
            refused["no_score"] += 1
            continue
        out.append(
            Candidate(
                key=held["key"],
                location=held["location"],
                partition=held["partition"],
                mode=held["mode"],
                mode_params=held["mode_params"],
                group=held["group"],
                kind=str(reading.get("head")),
                cells=held["cells"],
                families=held["families"],
                score=float(reading["p_ge4"]),
                p_ge3=float(reading.get("p_ge3") or 0.0),
                picture=held["picture"],
                spiral=scored.get(held["location"], -1.0) >= line,
                p_spiral=scored.get(held["location"]),
            )
        )
    out.sort(key=lambda candidate: (-candidate.score, candidate.key))
    log(f"[solve] {len(out):,} candidates; refused {refused}")
    if not out:
        # AFTER the tally and not instead of it: the tally is the evidence and
        # this says which key in it to act on. `0 candidates; refused {...}` was
        # the whole of what a machine whose every row was pictureless got told.
        notice = empty_pool_notice(refused)
        if notice is not None:
            log(notice)
    return out, refused


def in_theme(candidates, cell: str) -> list:
    """Every candidate **dominant** in one colour cell. A themed pass's whole pool.

    Membership is the row's own dominance block and never the carrier table: the
    table says which palette maps tend to produce the cell, which is a prior about
    supply, and a gate built on a prior admits a picture nobody measured and
    refuses one somebody did. [`palettes.dominance`] is what wrote `colour.cells`,
    a row may carry several dominant cells or none, and this asks the one question
    it can answer.
    """
    wanted = str(cell)
    return [candidate for candidate in candidates if wanted in candidate.cells]


#: How many candidates a themed pass wants to choose its `n` seats from, as a
#: multiple of `n`. **Four**, Matt's ruling of 2026-09-11.
#:
#: A shipped bar that admits 3.7% of the pool is a bar fitted to the pool as a
#: whole, and a themed pass is not solving over the pool as a whole — it is
#: solving over one of forty-eight cells. On 2026-09-11 the general bar left
#: 11,985 rows of the 326,556 the pool holds, and the thinnest cell had **51 of
#: them at 48 places**: two hundred seats that were never available, refused by a
#: level nobody had asked whether the cell could reach.
#:
#: Four rather than one because a bar that admits exactly `n` is not a choice, it
#: is the cell's whole stock in seat order, and every rule below — the modes, the
#: colour cells, the diversity radius — needs something to refuse.
THEMED_BAR_MULTIPLE = 4

#: How far a themed pass may relax the bar and no further. **0.01**, Matt's
#: ruling of 2026-09-11, on the same column [`DEFAULT_FINE_BAR`] is stated on.
#:
#: It is the honest floor and not a tuned one: below it the column is not saying
#: much about a picture, and a gallery seated out of what is left would be a
#: gallery the head never endorsed. **A cell that cannot reach `4n` even here
#: ships small — unfilled beats padded, and there is no padding branch.**
THEMED_BAR_FLOOR = 0.01

#: Which of the three inputs settled a themed pass's effective bar. The gate
#: carries it as `bar_from`, and it exists because the two ways of landing on
#: [`THEMED_BAR_FLOOR`] are a different fact about the cell and read identically
#: without it: `floor_unreachable` is a cell that cannot field `multiple * n`
#: scored rows at any bar, `floor_below` a cell that can and whose
#: `multiple * n`-th best is itself under the floor. Over the 48 themed cells
#: that is 7 the first way and 22 the second.
BAR_FROM_SHIPPED = "shipped"
BAR_FROM_REACHABLE = "reachable"
BAR_FROM_FLOOR_UNREACHABLE = "floor_unreachable"
BAR_FROM_FLOOR_BELOW = "floor_below"

#: Every value [`themed_fine_bar`] can write, in the order the branch is taken.
BAR_FROM = (
    BAR_FROM_FLOOR_UNREACHABLE,
    BAR_FROM_FLOOR_BELOW,
    BAR_FROM_SHIPPED,
    BAR_FROM_REACHABLE,
)


def themed_fine_bar(
    candidates, theme: str, bar: float, n: int, fine: FineColumn | None = None, log=print
) -> tuple[float, dict]:
    """`(the bar this themed pass actually runs, the gate that says so)`.

    **The lower of the shipped bar and what the cell can reach, floored.** The
    `4n`-th best `p_fine` among the rows dominant in the cell — see
    [`THEMED_BAR_MULTIPLE`] — taken over the pool *before* any bar, and then
    `max(`[`THEMED_BAR_FLOOR`]`, min(shipped, that))`. A rich cell's `4n`-th
    reads well above the shipped bar, `min` returns the shipped bar, and the pass
    is unchanged; a thin cell's reads below it and the bar comes down to meet the
    stock.

    **Themed path only.** The general path never calls this and its bar is
    [`DEFAULT_FINE_BAR`] as it has been.

    A cell holding fewer than `4n` scored rows has no `4n`-th best, so the bar
    goes to the floor and takes what is there. That is the small gallery the
    ruling asks for and not an error: **there is no padding branch anywhere below
    this.**

    The gate it returns goes on `config` and therefore onto the tracked manifest.
    A record that cannot say which gate it ran under is the defect this was found
    by, so the effective bar, the floor, the multiple and what the cell actually
    held at that bar are all on it.

    ## The two ways onto the floor are different facts, and `bar_from` names them

    A pass lands on [`THEMED_BAR_FLOOR`] either because the cell cannot field
    `4n` scored rows at all — `reachable` is `null` — or because it can and its
    `4n`-th best is itself under the floor. The first is a cell with no stock to
    read a bar off; the second is a cell with stock the head scores near zero.
    `effective_bar`, `relaxed` and `floor` are the same number in both, so a
    reader had to recompute the branch out of `reachable` and `shipped_bar` to
    tell them apart. [`BAR_FROM`] states it instead, and over the 48 themed cells
    the split is 7 the first way and 22 the second.
    """
    column = _column(fine, log=log)
    read_at = column.read
    wanted = max(1, int(n) * THEMED_BAR_MULTIPLE)
    in_cell = in_theme(candidates, theme)
    readings = sorted(
        (float(read_at[str(held.key)]) for held in in_cell if str(held.key) in read_at),
        reverse=True,
    )
    # `None` where the cell cannot field `4n` rows at all. The floor is then the
    # whole of the answer, and the cell ships what it has.
    reachable = readings[wanted - 1] if len(readings) >= wanted else None
    # `reachable is None` relaxes all the way to the floor rather than holding the
    # shipped bar: a cell that cannot field `4n` at ANY level is precisely the one
    # the ruling is about, and leaving it at the shipped bar would be the 51-row
    # cell again.
    lowered = THEMED_BAR_FLOOR if reachable is None else min(float(bar), reachable)
    effective = max(THEMED_BAR_FLOOR, lowered)
    # Taken from the inputs rather than from `effective`, which is where the two
    # floor branches have already become one number.
    if reachable is None:
        bar_from = BAR_FROM_FLOOR_UNREACHABLE
    elif lowered < THEMED_BAR_FLOOR:
        bar_from = BAR_FROM_FLOOR_BELOW
    elif reachable >= float(bar):
        bar_from = BAR_FROM_SHIPPED
    else:
        bar_from = BAR_FROM_REACHABLE
    held_at_bar = sum(1 for reading in readings if reading >= effective)
    gate = {
        "of": "a themed pass takes the LOWER of the shipped fine bar and what its own cell "
        "can reach, floored. The shipped bar is fitted to the whole pool and a cell is a "
        "forty-eighth of it, so inheriting it left the thinnest cell 51 rows at 48 places "
        "to fill 200 seats",
        "shipped_bar": float(bar),
        "effective_bar": float(effective),
        "relaxed": bool(effective < float(bar)),
        "bar_from": bar_from,
        "bar_from_is": SCHEMA_NOTES["bar_from_is"],
        "floor": THEMED_BAR_FLOOR,
        "multiple": THEMED_BAR_MULTIPLE,
        "wanted": wanted,
        "reachable": None if reachable is None else float(reachable),
        "reachable_is": SCHEMA_NOTES["reachable_is"].format(wanted=wanted),
        "cell_scored": len(readings),
        "cell_at_bar": held_at_bar,
        "cell_at_bar_is": SCHEMA_NOTES["cell_at_bar_is"],
    }
    log(
        f"[themed-bar] {theme}: {len(readings):,} scored row(s) in the cell, wanting "
        f"{wanted:,}; bar {float(bar):g} -> {effective:g} from {bar_from} leaves "
        f"{held_at_bar:,}"
    )
    return effective, gate


def picture_of(candidate: Candidate) -> Path:
    """Where one candidate's 640x360 render is on this machine."""
    return Path(rehome(candidate.picture))


def strongest_clusters(
    candidates: list[Candidate], keep: int | None, fine: FineColumn | None = None
) -> tuple[list[str], dict]:
    """`(the `keep` strongest clusters by their best candidate, the record)`. `None` keeps all.

    Hard optimization against a learned score selects that score's upper tail,
    which is where a judge's false positives live; restricting what the leg may
    reach is the one lever on that which costs nothing to try. It acts on a
    **group of places** and not on candidates because a gallery is a set of
    places.

    ⚠ **The group is the cluster and never the place**, which is why this runs
    after [`distinct.preselect`] rather than before it. Under [`distinct.POOL`] an
    absorbed place's rows stay in the pass carrying their survivor's key, and they
    contend for that cluster's one seat; a cut on places would drop a place whose
    cluster sibling survives, which is exactly the discard `pool` removed, taken
    one stage later instead. Where no fold ran, [`Candidate.cluster`] is the row's
    own location and the two readings are the same reading.

    `fine` is [`fine_column`]'s answer, so this cut sees a **forced** row at the
    top of its cluster and the cluster at the top of the order — the same column
    the fold and the seating read, which is the whole of that arrangement.

    ⚠ **Ordered on the same stacked key [`distinct.preselect`] picks its survivors
    on** — [`distinct.offered_at`], which is `p_fine` where the fine-tier head has
    read the row and raw `P(>=4)` where it has not, the two scales stacked and
    never mixed. Ordering the cut on the coarse column alone while the seating
    orders its top on the fine one is the same defect the fold carried until
    2026-09-09: a cluster the fine head thinks little of outranking one it has
    never read. **How many took the fallback is on the record**, for the reason
    the fold states it — a cut where *every* cluster fell back must not read as a
    cut that used the new key.

    **`keep=None` is free.** No cut is taken, so there is no order to resolve and
    no key to name, and reading the pool scores to answer a question nobody asked
    would put a whole-file read on every solve in the project for a record field.
    The record says a cut was not taken instead, which is the honest answer and
    the one a reader needs.
    """
    if keep is None:
        clusters = {candidate.cluster for candidate in candidates}
        return sorted(clusters), {
            "of": "no --locations cut was asked for: this pass reaches every cluster the "
            "pre-selection left standing, and no order over them was resolved",
            "truncated_to": None,
            "clusters_offered": len(clusters),
            "clusters_reached": len(clusters),
        }
    read = _column(fine, log=lambda *_a: None).read
    best: dict = {}
    for candidate in candidates:
        held = best.get(candidate.cluster)
        if held is None or distinct.offered_at(candidate, read) < distinct.offered_at(held, read):
            best[candidate.cluster] = candidate
    order = sorted(best, key=lambda name: distinct.offered_at(best[name], read))
    on_fine = {name for name in order if str(best[name].key) in read}
    fell_back = len(order) - len(on_fine)
    reached = list(order) if int(keep) >= len(order) else list(order[: max(1, int(keep))])
    record = {
        "of": "the --locations cut, taken AFTER the neutral pre-selection and on the "
        "CLUSTER. Pool construction and never a rule: the rows it drops are in no "
        "refusal column",
        "truncated_to": int(keep),
        "clusters_offered": len(order),
        "clusters_reached": len(reached),
        "on": "the cluster, which is a kept place plus every place folded into it. A cut "
        "on places would drop a place whose cluster sibling survives, which is the "
        "discard distinct.POOL removed",
        "key": distinct.FINE_KEY
        if fell_back == 0
        else (distinct.COARSE_KEY if not on_fine else "both"),
        "key_is": SCHEMA_NOTES["key_is"].format(fine=distinct.FINE_KEY, coarse=distinct.COARSE_KEY),
        "ordered_on": {distinct.FINE_KEY: len(on_fine), distinct.COARSE_KEY: fell_back},
        "clusters_on_the_fallback": fell_back,
        "order": "each cluster's strongest clearing candidate, on the fine-tier head's "
        "p_fine(>=4) where it has read that row and raw P(>=4) where it has not, "
        "descending, ties by key — distinct.offered_at, the key the fold picks its "
        "survivors on. The two scales are stacked and never mixed: unknown never "
        "outranks measured",
    }
    return reached, record


def within(candidates: list[Candidate], clusters) -> list[Candidate]:
    """`candidates` restricted to a set of **clusters**, order preserved.

    The cluster and not the location, so a relabeled row travels with the place
    that absorbed it. Where no fold ran the two are the same string on every row.
    """
    keep = set(clusters)
    return [candidate for candidate in candidates if candidate.cluster in keep]


#: How much a **forced** row's fine reading is lifted by. **1.0**, and the number
#: is the whole of the design: `p_fine` is a probability on `0..1`, so adding one
#: puts every forced row above every unforced one with no rescaling to get wrong
#: and **without flattening the forced set** — a forced row keeps its own
#: `p_fine` order against its fellows, which is exactly the comparison a forced
#: pass exists to observe. A flat constant would make the tie-break inside one
#: colour cell arbitrary, and several forced rows competing inside one cell is
#: the case worth watching.
#:
#: It is [`cascade_order`]'s own `1 + p` and [`distinct.offered_at`]'s stacking,
#: taken one storey higher: unforced-unread < unforced-read < forced, each band a
#: clean 1.0 wide. A forced row therefore reads `1 + p_fine` in the column and
#: `2 + p_fine` after the cascade lays its own stage over the top.
FORCED_LIFT = 1.0


@dataclass(frozen=True)
class FineColumn:
    """The fine-tier head's column as ONE pass reads it, plus what forcing did.

    `read` is `{candidate key: p_fine(>=4)}` and `record` is the block the solve
    carries. Handed about as a pair because three separate readers want the same
    mapping — [`at_fine_bar`], [`cascade_order`] and [`distinct.preselect`] — and
    a pass that resolved it three times could resolve it three *different* ways
    the moment anything moves it. It is [`preselection_for`]'s arrangement
    exactly: resolve once, hand the result down.
    """

    read: dict
    record: dict
    #: The keys the lift actually reached. A **name** and never a threshold on the
    #: value: [`cascade_order`] has to know which rows are forced to lay its own
    #: stage over them, and asking "is the reading over one" would be a second
    #: definition of forced that a change to [`FORCED_LIFT`] could silently break.
    forced: frozenset = frozenset()
    #: Every key the caller NAMED, lifted or not. Apart from [`forced`] because
    #: they answer two different questions: a caller checking that the column it
    #: was handed is the column it asked for compares what it *asked*, and a key
    #: the head has never read is not evidence of a mismatched column.
    asked: frozenset = frozenset()


def fine_column(forced=None, scores: dict | None = None, log=print) -> FineColumn:
    """The fine column one pass reads, with every **forced** key lifted.

    `forced` is a set of candidate keys the caller wants seated ahead of
    everything else — [`FORCED_LIFT`] for what the lift is and why it is not
    flat. `None` and the empty set are the same thing and are what ships: no key
    is lifted and the column is the store's own, so a pass that names no forced
    set is byte-for-byte the pass it was before this existed.

    **The lift is applied here and nowhere else**, which is the point. Every
    reader of `p_fine` in a solve — the bar, the pre-selection's walk order, the
    cascade — takes this mapping, so a forced row is above the bar, is its
    cluster's survivor and is at the top of the seating order by one edit rather
    than three. A boost applied after the bar would arrive too late to matter and
    a boost applied after the fold would arrive too late to win a cluster.

    ⚠ **The lifted value leaves the unit interval, deliberately.** Nothing in this
    project asserts `p_fine <= 1`, and the alternative — a second column carrying
    a forced flag that each of the three readers learns to consult — is three
    places to get out of step for a value the existing arithmetic already
    handles. The record says how many keys were lifted and by how much, so no
    reader of a forced record has to infer it from a number over one.

    A forced key the head has **no reading for is not lifted** and is counted
    `unread`. There is nothing to lift, and inventing one would be the one thing
    [`cascade_order`] and [`distinct.offered_at`] both refuse to do: unknown never
    outranks measured. Such a row stays exactly as unforced as it was, which
    [`at_fine_bar`] then drops from the pool as it always has.
    """
    read = distinct.fine_scores(scores)
    asked = sorted({str(key) for key in (forced or ())})
    lifted = [key for key in asked if key in read]
    # HANDED BACK UNCOPIED where nothing is forced, which is every shipped pass:
    # a copy of a 42,300-row mapping per solve buys nothing, and a caller that
    # handed in a mapping of its own gets the object it handed in.
    out = read
    if lifted:
        out = dict(read)
        for key in lifted:
            out[key] = float(read[key]) + FORCED_LIFT
    record = {
        "of": "the fine-tier head's p_fine(>=4) as this pass read it. `keys` are the rows "
        "--forced lifted by `lift` BEFORE the fine bar, the neutral pre-selection and the "
        "cascade, so a forced row clears the bar, survives its cluster and sorts above "
        "every unforced row. STAGED and off by default: a record carrying `asked: 0` "
        "forced nothing and is the shipped pass",
        "lift": FORCED_LIFT,
        "lift_is": SCHEMA_NOTES["lift_is"],
        "asked": len(asked),
        "lifted": len(lifted),
        "unread": len(asked) - len(lifted),
        "unread_are": SCHEMA_NOTES["unread_are"],
        "scores_read": len(read),
        "keys": lifted,
    }
    if asked:
        log(
            f"[forced] {len(lifted):,} of {len(asked):,} named key(s) lifted by "
            f"{FORCED_LIFT:g} in the fine column; {len(asked) - len(lifted):,} have no "
            f"reading and are left alone"
        )
    return FineColumn(read=out, record=record, forced=frozenset(lifted), asked=frozenset(asked))


def _column(fine: FineColumn | None, log=print) -> FineColumn:
    """One reader's fine column: the one it was handed, or an unforced one.

    `None` resolves the store with nothing forced, which is what every caller
    that predates [`fine_column`] means and what keeps their signatures working.
    """
    return fine_column(log=log) if fine is None else fine


def at_fine_bar(
    candidates: list[Candidate], bar: float, fine: FineColumn | None = None, log=print
) -> tuple[list[Candidate], dict]:
    """`(candidates reading `p_fine(>=4) >= bar`, what that cost)`. Order preserved.

    `p_fine` is the **gallery-grade head's** own `P(>=4)`, off the pool scores
    `gallery-grade score-pool` writes — the same column and the same file
    [`cascade_order`] lays over the top of the rank key, so the bar and the order
    are stated in one quantity and a record cannot be ambiguous about which.

    **A row with no reading is excluded**, and on this pool that costs nothing:
    the head has read *exactly* the clearing set — `clearing == above_bar` holds
    set for set over the 40,127 rows of 2026-09-07 — so every row it has not read
    is one the render judge's own per-mode bar refuses before any rule runs. It is
    also the conservative direction, and it is the same direction
    [`cascade_order`] takes an above-bar row it cannot read: unknown never
    outranks measured.

    This is a filter on the **seatable pool** and not a rule. Nothing here is a
    refusal a mine could be aimed down, so the rows it drops leave the record
    rather than appearing in a refusal column — the returned reading is what says
    how many, and the leg's `fine_bar` block carries it.

    `fine` is [`fine_column`]'s answer, so a **forced** row clears this bar by
    construction — the lift is in the column before this reads it, which is the
    only placement that matters: a boost applied afterwards would arrive at a row
    already dropped from the pool.
    """
    from fractal_wallpapers.models import gallery_grade_train

    column = _column(fine, log=log)
    read_at = column.read
    if not read_at:
        raise SolveRefused(
            f"a fine-head bar of {float(bar):g} needs this pool read through the "
            f"gallery-grade head and {gallery_grade_train.pool_scores_path()} is not there. "
            "Run `fractal-wallpapers gallery-grade score-pool` first, or solve with no bar."
        )
    kept: list[Candidate] = []
    unscored = 0
    for candidate in candidates:
        read = read_at.get(str(candidate.key))
        if read is None:
            unscored += 1
        elif float(read) >= float(bar):
            kept.append(candidate)
    reading = {
        "of": "a bar on the gallery-grade head's p_fine(>=4), applied to the pool BEFORE "
        "anything else runs. Pool construction and never a rule: the rows it drops are in "
        "no refusal column, and every count on this record below is a count about the "
        "narrowed pool",
        "bar": float(bar),
        "on": "p_ge4 off models/gallery_grade's pool scores — the column the head's "
        "acceptance is stated on and the column the cascade orders the top of the pool by",
        "offered": len(candidates),
        "kept": len(kept),
        "dropped": len(candidates) - len(kept),
        "unscored": unscored,
        "unscored_are": SCHEMA_NOTES["unscored_are"],
        "scores_read": len(read_at),
        "forced_over_the_bar": sum(1 for candidate in kept if str(candidate.key) in column.forced),
        "forced_over_the_bar_is": SCHEMA_NOTES["forced_over_the_bar_is"],
        "locations": len({candidate.location for candidate in kept}),
    }
    log(
        f"[fine-bar] {len(kept):,} of {len(candidates):,} candidate(s) read "
        f"p_fine(>=4) >= {float(bar):g}, over {reading['locations']:,} place(s); "
        f"{unscored:,} have no reading and are excluded"
    )
    if not kept:
        raise SolveRefused(
            f"no candidate in the pool reads p_fine(>=4) >= {float(bar):g}, so there is no "
            f"pool to solve over. {len(read_at):,} row(s) carry a reading."
        )
    return kept, reading


# --------------------------------------------------------------------------- #
# The rank key.
# --------------------------------------------------------------------------- #
def preselection_for(
    cleared,
    radius: float | None = distinct.PRESELECT_RADIUS,
    fold: str = distinct.FOLD,
    fine: FineColumn | None = None,
    log=print,
):
    """The neutral pre-selection over one clearing pool, for a caller solving it at
    several `n`. Hand the result back as `solve(preselected=...)`.

    **It does not read `n` and never has.** The pre-selection asks whether two
    places are the same place, over descriptors taken off a neutral render — so
    every rung of a ladder over one pool computes the identical answer, and
    PROFILE_solve_large_n measured that answer at **13.7 s** over 5,818 places, flat
    in `n` and the largest single stage at n=250. A six-rung themed ladder was
    paying eighty seconds for one result.

    `None` for `radius` is "no pre-selection", and then there is nothing to share.

    `fine` is [`fine_column`]'s answer, so a ladder that forces a set forces it in
    the shared fold as well as in each rung's own seating.
    """
    if radius is None:
        return None
    return distinct.preselect(
        cleared, radius=float(radius), fine=_column(fine, log=log).read, fold=fold, log=log
    )


def _shared_preselection(preselected: tuple, cleared: list, radius: float | None) -> tuple:
    """One handed-in pre-selection, checked against the pool it is being reused over.

    A shared derivation is only sound while the thing it was derived from has not
    moved, and the failure is silent otherwise: a pre-selection taken over a
    different clearing pool would refuse places this pass never asked about and
    admit places it did. So the two counts the record already carries are compared
    against the pool in hand, the same way [`curation.growth`] checks its own
    reading of "what cleared" against the solve's.
    """
    kept, record = preselected
    asked = int(record.get("candidates_asked", -1))
    places = int(record.get("places_asked", -1))
    mine = len(cleared)
    my_places = len({candidate.location for candidate in cleared})
    if asked != mine or places != my_places:
        raise SolveRefused(
            f"the pre-selection handed in was taken over {asked:,} candidate(s) at "
            f"{places:,} place(s) and this pass clears {mine:,} at {my_places:,}. A shared "
            "pre-selection is only sound over the pool it was computed on — see "
            "solve.preselection_for"
        )
    if radius is not None and float(record.get("radius", -1.0)) != float(radius):
        raise SolveRefused(
            f"the pre-selection handed in was taken at radius {record.get('radius')} and "
            f"this pass asked for {radius}"
        )
    return list(kept), record


def rule_for(targets: dict | None = None) -> ceiling.Rule:
    """The ceiling's constants and targets.

    [`ceiling.Rule`] holds the allowance arithmetic and the target-to-family
    summation, and both are wanted here — a target raises the allowance of the
    cell it names and of that cell's family, and a second derivation of that would
    be a second answer.
    """
    return ceiling.Rule(targets=dict(targets or {}))


def ranking_for(
    candidates, key: str = DEFAULT_KEY, fine: FineColumn | None = None, log=print
) -> tuple[dict | None, dict | None]:
    """`(the order this leg walks, what the key could read)` for one pool.

    `(None, None)` on [`JUDGE_KEY`], where the order is the candidate's own
    `P(>=4)` and there is nothing to resolve. On [`RANK_KEY`] it is
    [`rank_key.order_for`]'s mapping and its coverage record, and resolving it
    reads two stores — the flatness sidecar and the location readings — so this is
    the one place a pass pays for its key and it is paid once per pool.

    Named apart from [`solve`] because [`solve`] is arithmetic over candidates it
    is handed and this is I/O. A caller with an order already in hand passes it
    straight to `solve(order=...)` and never reaches here.
    """
    named = str(key)
    if named == JUDGE_KEY:
        return None, None
    if named not in (RANK_KEY, CASCADE_KEY):
        raise SolveRefused(f"the sort key is one of {KEYS}, not {key!r}")
    from fractal_wallpapers.curation import rank_key

    order, record = rank_key.order_for(candidates, log=log)
    if named == RANK_KEY:
        return order, record
    return cascade_order(candidates, order, record, fine=fine, log=log)


def cascade_order(
    candidates, order: dict, record: dict, fine: FineColumn | None = None, log=print
) -> tuple[dict, dict]:
    """[`RANK_KEY`]'s order with the fine-tier head laid over it above [`Q4_BAR`].

    The below-bar half is handed back **untouched** — same value, same order, same
    unranked rows — because the head has nothing to say about it. Above the bar a
    row's value becomes `1 + <the head's own P(>=4)>`, which puts every above-bar
    row ahead of every below-bar one and orders the top by the quantity that was
    fitted to order it.

    ⚠ **`p_ge4` and not the head's `rank_score`, and the difference is not
    cosmetic.** The two order this pool at Spearman **0.92** — a genuinely
    different order — and the bar this head cleared is stated on `AUC(>=4)`, which
    is read on `p_ge4`. Ranking on the summed score would seat on a quantity
    nothing gated. It is also what [`models.head.rank_score`] says of itself: a
    convenience for a queue, and deliberately not the interface.

    An above-bar row the head has **no reading for** keeps its rank-key value and
    is counted. That is the conservative direction: it falls behind every row the
    head could read rather than jumping ahead of them, and a pool this head has
    not been run over therefore degrades to [`RANK_KEY`] rather than to noise.

    A **forced** row is lifted whatever [`Q4_BAR`] says about it — [`fine_column`]
    put the lift in the column and this is where it has to survive. On a real
    store the clause cannot fire, `score_pool` reading only the above-bar rows, so
    a forced row has a reading exactly when it is above the bar; it is written
    anyway because "forced" must not mean "forced unless".
    """
    from fractal_wallpapers.models import gallery_grade_train

    column = _column(fine, log=log)
    read_at = column.read
    if not read_at:
        raise SolveRefused(
            f"the {CASCADE_KEY!r} order needs this pool read through the fine-tier head and "
            f"{gallery_grade_train.pool_scores_path()} is not there. Run "
            f"`fractal-wallpapers gallery-grade score-pool` first; it reads the pool's "
            f"above-bar rows in seconds, and it is needed again after every merge."
        )
    out = dict(order)
    counted = {"above_bar": 0, "lifted": 0, "above_bar_unread": 0, "below_bar": 0, "forced": 0}
    for candidate in candidates:
        if str(candidate.key) in column.forced:
            counted["forced"] += 1
        elif not candidate.above_bar:
            counted["below_bar"] += 1
            continue
        else:
            counted["above_bar"] += 1
        read = read_at.get(str(candidate.key))
        if read is None:
            counted["above_bar_unread"] += 1
            continue
        # A probability, so already on 0..1: adding one puts the two stages a
        # clean 1.0 apart with no rescaling to get wrong. A forced reading is
        # that same probability plus FORCED_LIFT, so the third band lands a clean
        # 1.0 above the second and keeps its own internal order.
        out[candidate.key] = 1.0 + float(read)
        counted["lifted"] += 1
    # `above_bar + forced` and not `above_bar` alone: a forced row is counted on
    # its own line, so the denominator of "took the fine order" has to hold both
    # or the fraction reads over one.
    offered = counted["above_bar"] + counted["forced"]
    log(
        f"[cascade] {counted['lifted']:,} of {offered:,} row(s) take the fine head's order; "
        f"{counted['above_bar_unread']:,} above the bar have no reading and keep the rank "
        f"key's; {counted['below_bar']:,} below the bar are untouched"
        + (
            f"; {counted['forced']:,} of the {offered:,} are FORCED and sort above all of them"
            if counted["forced"]
            else ""
        )
    )
    return out, {
        **record,
        "key": CASCADE_KEY,
        "cascade": {
            "bar": Q4_BAR,
            "on": "the candidate's own p_ge4, which is what `above_bar` reads",
            "ordered_by": (
                "the fine head's p_ge4 — the column its bar is stated on. Its rank_score "
                "orders the same rows at Spearman 0.92, which is a different order and one "
                "nothing gated"
            ),
            "second_stage": (
                "models/gallery_grade — fitted on verdicts about rows already past the gate"
            ),
            "forced_are": SCHEMA_NOTES["forced_are"],
            **counted,
        },
    }


def ordered_by(order: dict | None, key: str = DEFAULT_KEY, coverage: dict | None = None) -> str:
    """The name of the quantity that actually ordered a seating.

    **What every record field claiming to say what ordered a walk is written
    from**, so the three of them cannot drift apart or from the walk. Until
    2026-09-07 they wrote the literal `"rank_key"` for anything that was not
    [`JUDGE_KEY`], which was true while [`RANK_KEY`] was the only fitted key and
    became a lie the day [`CASCADE_KEY`] shipped.

    `None` order is [`JUDGE_KEY`] whatever a caller named — there is no mapping,
    so the value is the candidate's own `P(>=4)` and nothing else could have
    ordered it. Otherwise the **coverage record's own spelling**, which is what
    the resolver that built the mapping called itself: [`cascade_order`] writes
    [`CASCADE_KEY`] and [`rank_key.order_for`] writes `"rank_key"`. Reading it off
    the coverage rather than off `key` is what keeps a caller who hands `solve` an
    order it resolved elsewhere from labelling it with this function's default.
    Only a caller passing an order with **no** coverage falls back to `key`, and
    through [`RECORD_SPELLING`] so that fallback cannot invent a third spelling.
    """
    if order is None:
        return JUDGE_KEY
    named = None if coverage is None else coverage.get("key")
    return str(named) if named else RECORD_SPELLING.get(str(key), str(key))


def value_of(candidate, order: dict | None) -> float:
    """One candidate's value under the leg's own key. **The objective's quantity.**

    `order` is [`RANK_KEY`]'s mapping; `None` is [`JUDGE_KEY`], where the value is
    the candidate's own `P(>=4)`. A candidate the mapping cannot read is worth
    **zero** here and sorts last in [`ranking`] — it has not earned a place ahead
    of the rows the key could read, and a seating that reaches one is a seating
    the record counts under `order.unranked`.
    """
    if order is None:
        return float(candidate.score)
    held = order.get(candidate.key)
    return 0.0 if held is None else float(held)


def ranking(order: dict | None):
    """The sort key one pass walks its view in. Strongest first, ties by key.

    `None` is the incumbent: the render judge's `P(>=4)` off the candidate. A
    mapping is [`curation.rank_key`]'s, and a candidate it has no value for sorts
    **last** rather than at zero — zero is a real rank value under a fitted key,
    and a row nobody could read is not a row that scored badly.
    """
    if order is None:
        return lambda candidate: (0, -candidate.score, candidate.key)
    return lambda candidate: (
        (0, -float(order[candidate.key]), candidate.key)
        if candidate.key in order
        else (1, 0.0, candidate.key)
    )


# --------------------------------------------------------------------------- #
# The floors, and the demands they are one of.
# --------------------------------------------------------------------------- #
def mode_floor(n: int) -> int:
    """The **flat** floor: `floor(n / SEATS_PER_MODE_FLOOR)` seats for every mode.

    Not the default. [`mode_policy.seat_floors`] is, and this is what
    `--flat-floor` asks for — the rule every gallery seated before 2026-08-31 was
    seated under, kept reachable so a before/after can be taken.
    """
    return max(0, int(n) // SEATS_PER_MODE_FLOOR)


def floors_for(floor, modes) -> dict:
    """`{mode: its floor}` over `modes`, from either a number or a mapping.

    A number is the same floor for every accepted mode, which is the shape
    [`mode_floor`] returns. A mapping is per mode — what
    [`mode_policy.seat_floors`] builds — and a mode it does not name asks for
    nothing rather than inheriting a default, because a floor rule that silently
    floors a mode it never mentioned is not a rule anybody can read off its table.
    """
    if isinstance(floor, dict):
        return {name: max(0, int(floor.get(name, 0))) for name in modes}
    return dict.fromkeys(modes, max(0, int(floor)))


def floor_rule(n: int, floor: int | None, held: dict, natural: dict, modes: list) -> str:
    """One sentence naming the rule the floors in this record came from.

    Three answers and they are not interchangeable: the **default**, the **flat**
    floor the default replaced — which is what `--flat-floor` asks for and what
    every gallery before this flip was seated under — and a floor some caller made
    up. A record that said `floor(n / 100)` for all three, which this said while
    the flat floor was the default, is a record that cannot tell a measurement
    apart from its own baseline.

    Public because [`curation.headroom`] writes the same sentence into its census
    block, and the census naming the floors one way while the gallery leg names
    them another is the confusion this sentence exists to end.
    """
    if dict(held) == floors_for(natural, modes):
        return (
            "the per-mode floor rule, curation.mode_policy.seat_floors(n): half each "
            "accepted strange mode's share of the strange seat budget, summing to half "
            "of it. THE DEFAULT — a pass that named no floor was seated under this"
        )
    if floor is None:
        return "set per mode by the caller"
    if floor == mode_floor(n):
        return (
            f"the FLAT floor, floor(n / {SEATS_PER_MODE_FLOOR}) = {floor} for every "
            "accepted mode. It was the default until the per-mode rule replaced it, and "
            "it is what `--flat-floor` asks for"
        )
    return f"an artificial flat {floor} for every accepted mode"


def target_rule() -> str:
    """One sentence naming what a `--target t` asks of this leg.

    **A share of the realized seat count**, always. The retired program had two
    spellings — a hard `ceil(t * n)` while cardinality was `== n`, and a share of
    what got filled once it was `<= n` — and the hard one was wrong in exactly the
    case a target is set for: it demands a share of seats nobody is promising to
    fill, so an under-filled answer reported nothing at all. This leg never
    promises `n`, so there is one spelling and it is the second one.
    """
    return (
        "t * the REALIZED seat count: at least ceil(t * seats filled) of the seats "
        "dominant in the named cell. A share of the gallery that gets filled, because "
        "this leg does not promise n of them. It is a demand and it is soft: a target "
        "the pool cannot meet is a recorded shortfall and never a padded seat"
    )


@dataclass(frozen=True)
class Demand:
    """One thing the pass was told to seat some of, and how to count it.

    Three kinds today and they are one shape: a **mode floor** wants a fixed
    number of seats in one mode, a **colour target** wants a share of the
    realized seats dominant in one cell, and the **colour floor** wants
    [`ceiling.Rule.required`]'s share of them — one fair share, rounded down.
    All three are soft, all three are counted in tier 2 of the objective, and all
    three are seated from their own subpool by the scarcity leg, so none of them
    is a special case anywhere below this line.

    **The colour floor joins the mode floors' shortfall term rather than taking
    one of its own**, and that is a choice with a reason: a tier of its own would
    have to be ordered against theirs, and there is no ruling saying a starved
    mode outranks a starved colour or the other way about. One term ranks them by
    *how many seats* are missing, which is the only comparison either quantity
    supports. It sits where the tier already sat — under the seat count, over the
    worst seated score — so a colour shortfall can never outrank tier order and
    can never make the solve fail.
    """

    name: str
    axis: str
    of: str
    #: A fixed count, for a mode floor. `None` for a share.
    seats: int | None = None
    #: A share of the realized seat count, for a colour target. `None` for a count.
    share: float | None = None
    #: `kf * t`, for a colour floor — [`ceiling.Rule.floor_share`]. `None` for a
    #: demand that carries no floor. A cell carrying **both** a target and the
    #: floor holds both fields and asks for the larger; see [`wanted`].
    floor_share: float | None = None

    def wanted(self, filled: int) -> int:
        """How many seats this demand asks for, given how many got filled.

        Through [`ceiling.share_of`] and [`ceiling.share_down`] rather than a
        `math.ceil` or a `math.floor` here, so that a colour target and the
        spiral share cap cannot drift apart about what "a share of the realized
        seats" means, and neither can a colour floor and the allowance it sits
        under. They point opposite ways — a target and a floor are floors under
        the quantity and a cap is a ceiling over it — which is exactly why they
        have to be the same quantity.

        **A cell carrying a target and the floor asks for the larger of the
        two**, in one demand rather than two — two demands over one cell would
        double-count its shortfall. On today's `kf = 1` the max never has to
        choose: a target REPLACES the cell's share ([`ceiling.Rule.share`]), so
        the floor under a targeted cell is `floor(t * n)` against the target's
        own `ceil(t * n)` and the target is what binds. That is the pair staying
        denominated in one vector rather than a coincidence to rely on, and the
        max is what keeps it true at a `kf` above one without a special case.
        """
        asked = 0 if self.seats is None else int(self.seats)
        if self.share is not None:
            asked = max(asked, ceiling.share_of(float(self.share), filled))
        if self.floor_share is not None:
            asked = max(asked, ceiling.share_down(float(self.floor_share), filled))
        return asked

    def _store(self, state) -> dict:
        """The axis store this demand counts in. One spelling for both questions
        below, so a demand cannot answer *which* seats off one store and *how
        many* off another."""
        return state.modes if self.axis == "mode" else state.cells

    def taken(self, state) -> set:
        """Which seated keys count towards this demand. The axis store, by name."""
        return set(self._store(state).get(self.of, ()))

    def held(self, state) -> int:
        """How many seats count towards it. `len(taken)` by definition, and it is
        spelled without building the set for the same reason the counted rules are
        dictionary lookups: this is the single most-called function in the leg.

        The axis stores are `{value: {seat key: True}}`, so the keys are already
        distinct and the count is a `len` on a dict the state maintains. Building a
        set to take its length is the same number every time — asserted by
        `test_a_demands_count_is_the_size_of_the_set_it_names` — and it was
        **2,661,921 calls and 7.9 s of a 133 s narrowed n=1000 solve**, because
        `Gallery.after_swap` asks every demand this on every trial the swap loop
        and the chain stage price. Measured under `cProfile`,
        `PROFILE_solve_stages_0907`.
        """
        return len(self._store(state).get(self.of, ()))

    def counts(self, candidate) -> bool:
        """Whether seating this candidate would count towards the demand."""
        return candidate.mode == self.of if self.axis == "mode" else self.of in candidate.cells


def demands_for(held: dict, targets: dict, rule=None, cell_floor: bool = False) -> list:
    """Every demand one pass carries: mode floors, then one row per colour cell.

    A floor of zero is not a demand: it cannot go short, and carrying it would put
    a row on the shortfall block that no gallery can fail — which is how a floor
    rule reads as working when it is switched off.

    `cell_floor` asks for [`ceiling.Rule.required`] under **every** chromatic
    cell of the codebook, targeted or not, and `rule` is where the arithmetic
    comes from. One demand per cell whatever it carries: a targeted cell holds
    its target's share and the floor's in the same row and asks for the larger —
    see [`Demand.wanted`]. `cell_floor=False` is the pass that carried colour
    targets alone, which is every record before 2026-09-09 and every themed pass
    since.

    **The cells come from the codebook and never from the pool.** A cell nothing
    in the pool is dominant in is exactly the cell whose shortfall a reader needs
    to see, and a demand list built off the seated rows could not name it.
    """
    out = [
        Demand(name=f"mode_floor:{mode}", axis="mode", of=mode, seats=int(seats))
        for mode, seats in sorted(held.items())
        if int(seats) > 0
    ]
    asked = {cell: float(share) for cell, share in (targets or {}).items() if float(share) > 0}
    cells = sorted(set(asked) | (set(dominance.cells()) if cell_floor else set()))
    for cell in cells:
        floor_share = rule.floor_share(cell) if cell_floor and rule is not None else None
        out.append(
            Demand(
                name=f"target:{cell}" if cell in asked else f"cell_floor:{cell}",
                axis="cell",
                of=cell,
                share=asked.get(cell),
                floor_share=floor_share,
            )
        )
    return out


# --------------------------------------------------------------------------- #
# The objective.
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Objective:
    """The four tiers, and the only comparison anything in this module makes.

    Held as a value rather than as a number so that "better" is one function with
    one definition. `worst` is `None` on an empty gallery, which compares below
    every real value — an empty gallery is worse than any gallery.
    """

    seats: int
    worst: float | None
    shortfall: int
    total: float

    @property
    def order(self) -> tuple:
        """The tuple `>` compares. Shortfall negated so that every tier maximizes.

        The shortfall sits **above** the worst seated score, which is the ruling
        and the whole reason nothing here needs a guard: a swap that takes a met
        demand back below what it asks for loses on this tier, and no gain in the
        two beneath it can pay for that.
        """
        return (
            self.seats,
            -int(self.shortfall),
            -1.0 if self.worst is None else float(self.worst),
            float(self.total),
        )

    def beats(self, other: Objective) -> bool:
        """**Strict** lexicographic improvement. No tolerance and no tie accepted."""
        return self.order > other.order

    def tier_over(self, other: Objective) -> str | None:
        """Which tier this one first improves on. `None` where it does not beat it."""
        names = ("seats", "shortfall", "worst", "sum")
        for name, mine, theirs in zip(names, self.order, other.order, strict=True):
            if mine != theirs:
                return name if mine > theirs else None
        return None

    def record(self) -> dict:
        return {
            "seats": self.seats,
            "worst": None if self.worst is None else round(float(self.worst), 6),
            "shortfall": int(self.shortfall),
            "sum": round(float(self.total), 6),
        }


#: The objective, spelled once, for every record that carries one.
OBJECTIVE = (
    "lexicographic and strict, in this order: (1) seats filled, every one above its own "
    "mode's bar; (2) the shortfall against every demand — the mode floors and any colour "
    "target — minimized, and nothing padded; (3) the worst seated score, maximized; "
    "(4) the sum. The rank quantity is the pass's own key, named on `config.sort_key`. A filled "
    "floor outranks the worst seat by ruling: a demand this pool can meet is met, and the "
    "price comes out of the weakest seat rather than out of the roster. Nothing guards a "
    "met demand because the order itself keeps it"
)


class Gallery:
    """The seated set with its objective kept alongside, and the swap arithmetic.

    [`curation.rules.State`] answers what may be seated; this answers what seating
    it would be **worth**. They are apart because the rules are the same for every
    caller and the objective is this leg's, and because a themed leg that swaps the
    diversity rule out should not have to know how a swap is scored.

    The seated ranks are held sorted, so the worst seat and the second-worst — the
    two numbers tier 3 needs for every candidate swap — are the first two entries
    rather than a scan.

    **Nothing here guards a met demand.** It used to: under the retired order the
    worst seated score outranked the shortfall, so the loop would evacuate a mode
    floor to lift one seat and a `protected` set had to stop it. The tiers were
    swapped on 2026-08-31 and the guard went with them — a demand the gallery meets
    is kept by the order, because giving it back is a tier-2 loss and the two tiers
    beneath cannot pay for one.
    """

    def __init__(self, state, order: dict | None, demands: list):
        self.state = state
        self.order = order
        self.demands = list(demands)
        self._ranks: list = []
        #: `{seat key: its value}`. The sorted list answers "the worst seat"; this
        #: answers "the worst seat **inside this set**", which is what the swap
        #: loop's per-candidate prune asks once per row of the view.
        self._value_at: dict = {}
        self._total = 0.0

    # -- what is seated ------------------------------------------------- #
    @property
    def n(self) -> int:
        return self.state.n

    @property
    def filled(self) -> int:
        return self.state.filled

    @property
    def full(self) -> bool:
        return self.state.full

    def value(self, candidate) -> float:
        return value_of(candidate, self.order)

    def seat(self, candidate, why: str) -> None:
        import bisect

        self.state.seat(candidate, why)
        if str(candidate.key) in getattr(self.state, "pinned", ()):
            # A pin holds a seat and counts toward tier 1, and is otherwise outside
            # the objective: it was not chosen, it can never leave, so as the worst
            # seat it would be a floor no swap could raise and a prune bound that
            # stopped meaning anything. See [`curation.pins`].
            return
        value = self.value(candidate)
        bisect.insort(self._ranks, (value, str(candidate.key)))
        self._value_at[str(candidate.key)] = value
        self._total += value

    def unseat(self, key):
        if str(key) in getattr(self.state, "pinned", ()):
            raise SolveRefused(f"{key} is a pinned seat and nothing may take it out")
        candidate = self.state.unseat(key)
        value = self.value(candidate)
        self._ranks.remove((value, str(candidate.key)))
        self._value_at.pop(str(candidate.key), None)
        self._total -= value
        return candidate

    # -- what it is worth ----------------------------------------------- #
    def shortfall(self, filled: int | None = None, count=None) -> int:
        """Total seats short across every demand, at a given fill.

        `count` lets a caller ask the question about a set it has not built: the
        swap loop hands it a function that adjusts one demand's tally for the seat
        going out and the one coming in, which is two comparisons rather than a
        copy of the state.
        """
        filled = self.filled if filled is None else int(filled)
        short = 0
        for demand in self.demands:
            got = demand.held(self.state) if count is None else count(demand)
            short += max(0, demand.wanted(filled) - got)
        return short

    def short_demands(self) -> list:
        """Every demand this gallery is currently short of. One pass's worth."""
        return [
            demand
            for demand in self.demands
            if demand.held(self.state) < demand.wanted(self.filled)
        ]

    def hopeless(self, candidate, counted: set, short: list) -> bool:
        """Whether **no** 1-swap seating `candidate` could improve any tier.

        Asked before the diversity rule is, and that is the point: a candidate
        this refuses never costs a pixel-cloud signature. It reads only
        [`rules.State.counted_removals`], which is dictionary lookups.

        The argument, tier by tier. Tier 1 cannot move — a 1-swap keeps the seat
        count. **Tier 2 is the exception and it is load-bearing**: the shortfall
        falls only if the arriving candidate covers a demand that is currently
        short, so a low-ranked row covering a starved mode is exactly the swap this
        prune must never refuse, and it is exempted first. For tier 4 the sum
        improves only if the arriving candidate is worth more than the seat that
        leaves, and every seat that could leave is in `counted` (the diversity rule
        only ever narrows it), so a candidate worth no more than the weakest member
        of `counted` cannot improve it. Tier 3 is the same bound from the other
        side: for the worst seat to rise, the seat that leaves must **be** the
        worst one, and then the weakest member of `counted` is the worst seat
        itself — so a candidate at or below it cannot improve that either.

        The tier swap of 2026-08-31 left this sound and made it slightly weaker:
        the exemption used to sit under two tiers this bound covers and now sits
        over them, so a candidate the value bound settles is refused only when it
        also covers nothing short. That is the same set it always was — the
        exemption was tested first before the swap too — and the prune is
        unchanged in code for that reason.
        """
        if any(demand.counts(candidate) for demand in short):
            return False
        if len(counted) >= self.filled:
            weakest = self.worst_value
        else:
            weakest = min(self._value_at[key] for key in counted)
        return weakest is not None and self.value(candidate) <= weakest

    @property
    def worst_value(self) -> float | None:
        """The weakest seated value, or `None` where nothing but pins is seated. Tier 3."""
        return self._ranks[0][0] if self._ranks else None

    @property
    def objective(self) -> Objective:
        return Objective(
            seats=self.filled,
            worst=self.worst_value,
            shortfall=self.shortfall(),
            total=self._total,
        )

    def after_swap(self, out_key: str, arriving) -> Objective:
        """What the objective would be with `out_key` gone and `arriving` seated.

        Nothing is mutated. Every tier is arithmetic on the two candidates and the
        counts already held, which is what makes one pass of the loop linear in the
        view rather than quadratic in the seats.
        """
        leaving, _why = self.state.seated[str(out_key)]
        gone = (self.value(leaving), str(out_key))
        arrived = self.value(arriving)
        # `inf` where the leaving seat is the only one: the arriving candidate
        # then IS the worst seat, and reading a second entry that does not exist
        # is how a one-seat gallery used to crash the loop.
        if len(self._ranks) == 1:
            rest = math.inf
        else:
            rest = self._ranks[1][0] if self._ranks[0] == gone else self._ranks[0][0]
        return Objective(
            seats=self.filled,
            worst=min(arrived, rest),
            shortfall=self.shortfall(
                count=lambda demand: (
                    demand.held(self.state)
                    - (1 if demand.counts(leaving) else 0)
                    + (1 if demand.counts(arriving) else 0)
                )
            ),
            total=self._total - gone[0] + arrived,
        )

    def weakest(self, among, count: int) -> list:
        """The `count` weakest seated keys inside `among`, by the leg's key.

        The sorted rank list is walked from the bottom, so this is `count` steps
        and not a sort of the whole gallery — which matters because the swap loop
        asks it once per candidate in the view.

        **Every seat in `among` is offered.** There is no second filter here: what
        a swap may give back is the objective's business, and under the current
        tier order a removal that takes a met demand short loses on tier 2 and is
        refused by [`after_swap`] rather than hidden from it. This took a
        `protected` set and an `arriving` argument while the worst seat outranked
        the shortfall.
        """
        out = []
        for _value, key in self._ranks:
            if key not in among:
                continue
            out.append(key)
            if len(out) >= int(count):
                break
        return out


# --------------------------------------------------------------------------- #
# The greedy seed.
# --------------------------------------------------------------------------- #
def mandates(rows, demands: list, rank) -> list:
    """`[(demand, its subpool)]`, scarcest first. The seed's first leg.

    Ordering by score alone converts satisfiable problems into apparent
    infeasibility. Where the mode floors ask for most of the gallery — as the flat
    one-per-mode did at `n = 20`, eighteen of twenty seats over eleven modes that
    can field a handful of places between them — a walk down the ranked list
    spent its first seats on `smooth` and `exp_smoothing`, the two modes the pool
    then held thousands of candidates in, and then reported that fifteen modes
    could not be seated. Every one of them could have been. (`exp_smoothing` is
    weight 0 since 2026-09-04 and has no row in the pool at all now; the shape of
    the pathology is the point and it does not depend on which two modes are the
    plentiful ones.)

    So the demands are seated from their **own subpools first, scarcest first**,
    and only what is left over is drawn from the general pool by rank. The order
    is by how many distinct locations each demand can field, ascending: a mode
    with three eligible places is spent before a mode with eight hundred, because
    the three can only be spent one way.

    A demand with nothing at all is kept in the list rather than dropped, so the
    record says it was asked for and could not be met. Each subpool is in the
    **same** rank the general leg walks — a floor spent by one key while
    everything else went by another would be a gallery chosen two ways.
    """
    held: dict = {demand.name: [] for demand in demands}
    for candidate in rows:
        for demand in demands:
            if demand.counts(candidate):
                held[demand.name].append(candidate)
    ordered = sorted(
        demands,
        key=lambda demand: (len({c.location for c in held[demand.name]}), demand.name),
    )
    return [(demand, sorted(held[demand.name], key=rank)) for demand in ordered]


def seed(gallery: Gallery, rows, demands: list, rank, refused: dict, log=print) -> dict:
    """Fill the gallery greedily: the mandates from their own subpools, then the walk.

    This is the seating order this project already had, moved onto the set-level
    state. It is judged reasonable and its behaviour is deliberately unchanged: a
    candidate refused in the first leg is offered again in the second, because the
    state it was refused against has moved on, and nothing is ever seated by
    relaxing a rule it failed.

    What **is** different is the cost. The retired seed asked its pairwise rule for
    every pair of `[candidate, *seated]` at every candidate it considered, which is
    cubic in the gallery; this asks [`curation.rules.State.admits`], which reads
    the seated set once.
    """
    started = time.monotonic()
    taken: dict = {"mandate": 0, "general_pool": 0}
    for demand, members in mandates(rows, demands, rank):
        if gallery.full:
            break
        # Keep taking from this demand's subpool until it is met or the subpool is
        # spent. A leg that stopped at its first success would cap every mode at
        # one seat and quietly turn a floor of two into a floor of one.
        for candidate in members:
            if gallery.full or demand.held(gallery.state) >= demand.wanted(gallery.n):
                break
            why = gallery.state.refuses(candidate)
            if why is None:
                gallery.seat(candidate, demand.name)
                taken["mandate"] += 1
                refused.pop(candidate.key, None)
            else:
                refused[candidate.key] = why
                gallery.state.refusals[why] += 1

    for candidate in rows:
        if gallery.full:
            break
        if gallery.state.holds(candidate.key):
            continue
        why = gallery.state.refuses(candidate)
        if why is None:
            gallery.seat(candidate, "general_pool")
            taken["general_pool"] += 1
            refused.pop(candidate.key, None)
        else:
            refused[candidate.key] = why
            gallery.state.refusals[why] += 1

    seconds = time.monotonic() - started
    log(f"[solve] seed: {gallery.filled} of {gallery.n} seat(s) in {seconds:.1f}s")
    return {
        "of": "the mandated demands from their own subpools scarcest first, then the "
        "ranked walk. The seating order this project already had, on set-level state",
        "filled": gallery.filled,
        "asked": gallery.n,
        "by_leg": dict(taken),
        "objective": gallery.objective.record(),
        "seconds": round(seconds, 2),
    }


# --------------------------------------------------------------------------- #
# The 1-swap improvement.
# --------------------------------------------------------------------------- #
def improve(
    gallery: Gallery,
    rows,
    drops: int = SWAP_DROPS,
    passes: int = SWAP_PASSES,
    deadline: float | None = None,
    log=print,
) -> dict:
    """One seat out, one candidate in, to exhaustion. **Anytime and interruptible.**

    The gallery is valid at every moment: a swap is applied only after it has been
    scored, and the loop can stop at any point — a clock, a `Ctrl-C`, a pass cap —
    with a gallery nothing has to be undone from. That is the whole reason this
    method replaced an exact one that had no answer at all until it had a proof.

    ## The one prune, and it is sound

    A pass walks `rows` in rank order and, **while no demand is short, stops at the
    worst seated value**. Nothing below it can be in an improving swap: a 1-swap
    does not change the seat count, so tier 1 cannot move; with nothing short tier 2
    cannot improve; seating a candidate worth less than the current worst makes the
    worst that candidate, so tier 3 gets worse; and the tiers are lexicographic, so
    a tier 4 gain cannot buy that.

    With a demand short the walk goes on below the worst seat and considers only the
    rows that cover a short demand, because one of those can still improve tier 2.
    The prune is therefore not a budget — it is the set of candidates that provably
    cannot help — and it tightens on its own, because every swap that improves tier
    3 raises the value the next pass stops at.

    ## The third prune, which is exact rather than a bound

    [`Gallery.hopeless`] settles a candidate by comparing it to the *weakest* seat
    its counted rules would release. What is left after it is a candidate that has
    some releasable seat worth less than itself — which is necessary for an
    improving swap and nowhere near sufficient, because tier 2 sits above the two
    tiers that comparison is about and a removal's effect on the shortfall has
    nothing to do with its value.

    So the counted removals are **scored**, with the same [`Gallery.after_swap`]
    the loop below uses. The argument is one line: `narrowed` returns a **subset**
    of the counted set, so if no member of the counted set beats the current
    objective, no member of the narrowed set does either, and the picture the
    narrowing would open cannot change the answer. Nothing about which swaps are
    accepted moves — this decides only whether the diversity rule is *asked*.

    **The 8-weakest shortcut is not sound and was measured before it was rejected.**
    Scoring only [`Gallery.weakest`]`(counted, drops)` looks equivalent and is not:
    a removal that takes a met demand short loses tier 2 whatever it is worth, so
    the eight weakest can all lose there while a ninth wins on tier 4 — and the
    narrowing can drop those eight out of `leaving`, putting the ninth inside the
    shipped loop's offered set. The whole counted set is scanned for that reason,
    and [`PRECHECK_REMOVALS`] bounds the cost rather than the argument.

    ## What it costs

    Per candidate: an intersection of the **counted** rules' requirement sets,
    which is dictionary lookups; then [`Gallery.hopeless`], which is one more
    lookup; then the scored removals above, which are arithmetic over counts; and
    only for what survives all three, the diversity rule's one vectorized pass. The
    candidate's own reduced signature is made once and kept for the life of the
    pass, so a second pass over the same row costs no pixels at all.

    Those four together are what makes a pass that finds nothing cheap. Before them
    a pass cost the same whether it took forty-seven swaps or none, because every
    row in the view was decoded again on every pass.

    No 2-swaps. A 2-swap neighbourhood is the square of this one and this project
    has not measured that it buys anything; when it does, it is a separate ruling.
    """
    started = time.monotonic()
    taken: list = []
    by_tier: dict = {}
    walked = 0
    skipped = 0
    priced = 0
    stopped = "a full pass found no improving swap"
    at_pass = 0
    try:
        for at_pass in range(1, int(passes) + 1):
            if gallery.worst_value is None:
                # Empty, or every seat is a pin, and a pin never leaves.
                stopped = "nothing was seated that may be swapped out, so there is nothing to swap"
                break
            improved = 0
            floor_value = gallery.worst_value
            short = gallery.short_demands()
            for candidate in rows:
                if deadline is not None and time.monotonic() > deadline:
                    stopped = "the clock ran out; the gallery it stopped on is valid"
                    raise TimeoutError
                if gallery.value(candidate) < floor_value:
                    # Below the worst seat. Seating one of these makes IT the worst
                    # seat, so tier 3 gets worse and tier 4 cannot buy that back —
                    # but tier 2 sits above both, and a low-ranked row covering a
                    # demand the gallery is currently short of still improves it.
                    # That is the whole of "grab where possible" and it is usually a
                    # scarce mode's only row, so it is usually down here.
                    if not short:
                        # Nothing is short, so no tier above the worst seat can
                        # move: the rest of the walk is provably hopeless.
                        break
                    if not any(demand.counts(candidate) for demand in short):
                        continue
                if gallery.state.holds(candidate.key):
                    continue
                walked += 1
                counted = gallery.state.counted_removals(candidate)
                if not counted:
                    continue
                if gallery.hopeless(candidate, counted, short):
                    # Settled by arithmetic alone, so no picture is opened for it.
                    skipped += 1
                    continue
                current = gallery.objective
                if len(counted) <= PRECHECK_REMOVALS and not any(
                    gallery.after_swap(out_key, candidate).beats(current) for out_key in counted
                ):
                    # Nothing the COUNTED rules would let leave improves the
                    # objective, and the narrowed set is a subset of it — so no
                    # picture can change this answer. See the third prune below.
                    priced += 1
                    continue
                leaving = gallery.state.narrowed(candidate, counted)
                if not leaving:
                    continue
                best, best_out = None, None
                for out_key in gallery.weakest(leaving, drops):
                    found = gallery.after_swap(out_key, candidate)
                    if found.beats(current) and (best is None or found.beats(best)):
                        best, best_out = found, out_key
                if best is None:
                    continue
                tier = best.tier_over(current)
                gone = gallery.unseat(best_out)
                gallery.seat(candidate, "swap")
                improved += 1
                short = gallery.short_demands()
                by_tier[tier] = by_tier.get(tier, 0) + 1
                taken.append(
                    {
                        "pass": at_pass,
                        "out": gone.key,
                        "in": candidate.key,
                        "tier": tier,
                        "objective": best.record(),
                    }
                )
                floor_value = gallery.worst_value
            log(f"[solve] swap pass {at_pass}: {improved} swap(s), {gallery.objective.record()}")
            if not improved:
                break
        else:
            stopped = f"the pass cap of {int(passes)} was reached, which is a backstop"
    except (TimeoutError, KeyboardInterrupt):
        if stopped.startswith("a full pass"):
            stopped = "interrupted; the gallery it stopped on is valid"
    seconds = time.monotonic() - started
    log(f"[solve] {len(taken)} swap(s) over {at_pass} pass(es) in {seconds:.1f}s — {stopped}")
    return {
        "of": "one seat out, one candidate in, accepted only on strict lexicographic "
        "improvement. No 2-swaps",
        "prune": "a pass stops at the worst seated value WHILE NOTHING IS SHORT: seating "
        "a candidate below it makes it the worst seat, so tier 3 gets worse and tier 4 "
        "cannot buy that back. With a demand short the walk runs on, because tier 2 sits "
        "above both and a low-ranked row covering a starved demand still improves it — "
        "only rows covering one are considered down there, which is a dictionary lookup "
        "and opens no picture. Sound rather than a budget",
        "second_prune": "and per candidate, against the weakest seat its own COUNTED rules "
        "would let leave — see solve.Gallery.hopeless. Sound by the same argument, and it "
        "is what keeps a hopeless candidate from ever costing a pixel-cloud signature",
        "third_prune": "and then the counted removals are SCORED, which settles the rest of "
        "them exactly rather than by a bound: the narrowed set is a subset of the counted "
        "one, so a candidate no counted removal improves cannot be improved by a narrowed "
        "removal either, and the picture buys nothing. Asked only where the counted set is "
        f"at most solve.PRECHECK_REMOVALS ({PRECHECK_REMOVALS}) seats — see the constant",
        "settled_before_opening_a_picture": skipped + priced,
        "settled_by_the_value_bound": skipped,
        "settled_by_scoring_the_counted_removals": priced,
        "drops_tried_per_candidate": int(drops),
        "drops_are": SCHEMA_NOTES["drops_are"],
        "met_demands_are": SCHEMA_NOTES["met_demands_are"],
        "passes": at_pass,
        "pass_cap": int(passes),
        "candidates_considered": walked,
        "swaps": len(taken),
        "by_tier": dict(sorted(by_tier.items(), key=lambda item: -item[1])),
        "stopped_because": stopped,
        "objective": gallery.objective.record(),
        "seconds": round(seconds, 2),
        "taken": taken,
    }


# --------------------------------------------------------------------------- #
# The expand hook.
# --------------------------------------------------------------------------- #
def expand(viewed, gallery: Gallery, refused: dict) -> dict:
    """What the leg was short of, per stratum. **A stub: nothing is wired to mining.**

    The shape a mining leg could consume, and no more than that. For every demand
    that went short, the strata that could have fed it, what each held in the view
    and in the population behind it, and which rules acted on the rows it did not
    seat. That last column is the instruction: a stratum whose refusals are all
    `cell_allowance` is one the gallery is already full of and mining it buys
    nothing, while one whose refusals are all `location` is a stratum that exists
    only at places something else already took.

    It is emitted and written and read by nothing. When a mining leg reads it, the
    contract is this shape and this module is where it is stated.
    """
    per: dict = {}
    for candidate in viewed.rows:
        for stratum in view.strata_of(candidate):
            name = "|".join(stratum)
            held = per.setdefault(
                name,
                {
                    "stratum": name,
                    "kind": stratum[0],
                    "mode": stratum[1],
                    "cell": stratum[2],
                    "view_rows": 0,
                    "seated": 0,
                    "refused_by": {},
                },
            )
            held["view_rows"] += 1
            if gallery.state.holds(candidate.key):
                held["seated"] += 1
            why = refused.get(candidate.key)
            if why is not None:
                held["refused_by"][why] = held["refused_by"].get(why, 0) + 1
    short = []
    for demand in gallery.demands:
        wanted = demand.wanted(gallery.filled)
        got = demand.held(gallery.state)
        if got >= wanted:
            continue
        feeding = [
            held
            for held in per.values()
            if (held["mode"] == demand.of if demand.axis == "mode" else held["cell"] == demand.of)
        ]
        short.append(
            {
                "demand": demand.name,
                "axis": demand.axis,
                "of": demand.of,
                "asked": wanted,
                "held": got,
                "short": wanted - got,
                "strata": sorted(feeding, key=lambda held: -held["view_rows"]),
            }
        )
    return {
        "of": "per-stratum shortfall against the demands, in the shape a mining leg could "
        "consume. A STUB: nothing reads it and nothing is wired to mining",
        "stratum": "(kind, mode, cell)",
        "read": "a stratum whose refusals are cell_allowance is one the gallery is already "
        "full of and mining it buys nothing; one whose refusals are location exists only at "
        "places something else already took. Those are different instructions",
        "demands_short": len(short),
        "short": sorted(short, key=lambda row: -row["short"]),
    }


# --------------------------------------------------------------------------- #
# One pass, end to end.
# --------------------------------------------------------------------------- #
def solve(
    candidates=None,
    n: int = candidate_ledger.FIRST_SOLVE,
    rule: ceiling.Rule | None = None,
    targets: dict | None = None,
    floor: int | dict | None = None,
    locations: int | None = None,
    fine_bar: float | None = DEFAULT_FINE_BAR,
    fine: FineColumn | None = None,
    forced=None,
    radius: float | None = distinct.PRESELECT_RADIUS,
    diversity: bool = True,
    group_cap: str = DEFAULT_GROUP_CAP,
    key: str = DEFAULT_KEY,
    order: dict | None = None,
    coverage: dict | None = None,
    allow_unranked: bool = False,
    theme: str | None = None,
    geometry_radius: float | None = None,
    themed_cap: int | None = None,
    rows_per_seat: int = view.ROWS_PER_SEAT,
    draw_seed: int = view.DRAW_SEED,
    swap: bool = True,
    drops: int = SWAP_DROPS,
    seconds: float | None = None,
    preselected: tuple | None = None,
    fold: str = distinct.FOLD,
    explain: set | frozenset | list | None = None,
    spiral_cap: float | None = DEFAULT_SPIRAL_CAP,
    mode_ceilings: dict | None = DEFAULT_MODE_CEILINGS,
    cell_floor: bool = DEFAULT_CELL_FLOOR,
    augment_chains: bool = DEFAULT_AUGMENT,
    augment_depth: int = augment_module.DEFAULT_DEPTH,
    augment_seconds: float | None = augment_module.DEFAULT_SECONDS,
    pins=pins_module.SHIPPED,
    force_fill: bool = False,
    log=print,
) -> dict:
    """One gallery, chosen. The record is the return value; nothing is written.

    `force_fill` is **the first look at an early pool, and never a default**
    (`--force-fill`): the two quality gates stop refusing — no fine bar runs and
    every row of an accepted mode counts as clearing its mode's bar — so the best
    rows available seat, in the order the key gives them. Every distinctness rule
    still holds at the seat: one per place, the twin test, the allowances, the
    ceilings. `config.force_fill` says it ran, the tentative record and its page
    say so, and a collection publish path refuses a forced record
    ([`tentative.refuse_forced`]).

    `pins` is [`pins_module.SHIPPED`] unasked — the tracked list, which every pass
    honours without a flag — or the keys to pin, `()` being none (`--no-pins`). A pin
    in this pass's pool, and in its theme where there is one, is seated **first**,
    before the bars, the pre-selection and the seed have any say, counts toward `n`,
    and is never offered to the swap loop or the chains; every other row is judged
    against it as against any seat. The record's `pins` block says which were seated
    and why the rest were not. See [`curation.pins`].

    Pool construction first — the per-mode bars, then the neutral pre-selection at
    `radius` (`None` for none at all) — then the view, the seed and the swap loop.

    `floor` **replaces the default rule**, which is [`mode_policy.seat_floors`]:
    half each accepted strange mode's share of the strange seat budget, per mode.
    A **mapping** is one floor per mode; a **number** is the same floor for every
    accepted mode, which is both the flat [`mode_floor`] (`--flat-floor`) and the
    artificial floor a debug gallery uses. The record says which of the three.

    `targets` is `{cell: fraction}` and each one is a share of the **realized**
    seat count — see [`target_rule`]. `locations` truncates the reachable pool to
    that many strongest **clusters**, after the neutral pre-selection has run —
    [`strongest_clusters`]. `seconds` is a wall budget for the swap loop
    alone: the seed always runs, and what the clock stops is improvement rather
    than the answer.

    `fine_bar` narrows the pool to the rows the gallery-grade head reads at
    `p_fine(>=4) >= fine_bar`, **before anything else runs** — [`at_fine_bar`].
    [`DEFAULT_FINE_BAR`] is `0.030242` since 2026-09-10, was `0.184` for the day
    before it and `0.50` for the day before that, so a pass that names nothing is
    barred; `fine_bar=None` is the
    unbarred population. The value is on the
    record whether or not one was applied, so a record is never silent about it:
    `config.fine_bar` is `None` for a pass that ran unbarred, which is what every
    record before `20260908T144844Z` is and what they do not say.

    `forced` is a set of candidate keys lifted to the top of the fine column
    **before** the bar and the fold — [`fine_column`] and [`FORCED_LIFT`]. It is
    STAGED and off by default: `None` is the shipped pass and nothing about it
    changes. A forced row clears `fine_bar` by construction, is its cluster's
    survivor, and is offered ahead of every unforced row while keeping its own
    `p_fine` order against its fellows. **It forces an offer and never a seat**:
    every rule still applies at the seat, so a forced row can still be refused by
    the one-seat-per-cluster rule, the twin test, an allowance, a mode ceiling or
    the spiral cap. `fine` is [`fine_column`]'s answer already resolved, for the
    caller that had to resolve the order itself — [`preselection_for`]'s
    arrangement, and the two must name the same forced set or this raises.

    `preselected` is [`preselection_for`]'s result, for a **ladder** solving one
    pool at several `n`: the pre-selection does not read `n`, so every rung
    recomputes the same 13.7 s answer. It is checked against the pool in hand
    before it is used and a single pass is unchanged by it.

    `fold` is what the pre-selection does with a place it folds away —
    [`distinct.POOL`], which relabels, or [`distinct.DELETE`], which destroys. It
    is only read where this pass takes its own pre-selection: a handed-in
    `preselected` already folded, and the record says which way it did.

    `group_cap` names the palette-group cap rule and `key` the sort key. **Neither
    touches the pool**: the bars, the clearing rule and the neutral pre-selection
    all read the judge's own columns, so two passes differing in one of them
    differ in the order and in the cap and in nothing else.

    `spiral_cap` is [`DEFAULT_SPIRAL_CAP`] unasked, and that is a **change of
    2026-09-04**: it was `None`, so a pass that says nothing about it used to run
    uncapped and now runs at a tenth. `None` is still what a caller spells for no
    cap and it is not the same record as `1.0` — see the constant. The default
    lives here rather than only on the flag because a bare call and a typed
    command must not be two answers to what this leg does.

    `cell_floor` is [`DEFAULT_CELL_FLOOR`] unasked — **on** since 2026-09-09,
    which is a change of the same kind: a pass that says nothing about it used to
    carry no colour floor and now carries one per chromatic cell. It is `False`
    on the themed path whatever a caller passes, because a themed pass is one
    cell on purpose. See the constant.

    `mode_ceilings` is [`DEFAULT_MODE_CEILINGS`] unasked — a **change of
    2026-09-05** by the same argument, and `{}` is what a caller spells for no
    per-mode ceiling at all. It applies at every `n` and to a **themed** pass too:
    a theme narrows the colour and says nothing about the mode, so a runaway is a
    runaway there as well. There is no `None`-means-no-cap third answer here,
    because there is nothing for a mapping to say that `{}` does not.

    ## `theme` is the other gallery this leg builds

    Naming a cell makes this a **themed** pass, and it changes three things at
    once because the three are one decision:

    * the pool is the rows [`in_theme`] — dominant in that cell, read off each
      row's own dominance block — at the **relaxed** bar, `P(>=3) >= 0.50` for
      every accepted mode. A single-cell pool is q3-grade material and at the
      per-mode bars there is no pool to solve over;
    * the diversity rule is [`rules.Places`] at `geometry_radius` instead of the
      pixel-cloud twin test, because a single-cell pool is a near-duplicate pool
      under a metric over colour and the twin test would be refusing the theme;
    * the palette-group cap is [`ceiling.themed_group_cap`],
      `max(1, floor(0.075 n))` — three times the main gallery's rate, because over a pool
      holding a few dozen maps rather than hundreds the general cap was the
      **binding** rule at every shipping size: 90 of 150 lime seats, with the cap
      refusing 360 rows against the diversity rule's 12. It was `ceil(2n/P)` until
      2026-09-05, which moved with the pool and made two themes at one `n`
      incomparable; `P` is still measured and recorded and no longer denominates
      anything. `themed_cap` names a number instead;
    * nothing else. The caller still owns the target and the floor rule, and a
      themed pass without `--target <cell>=1.0` is a pass the cell allowance
      refuses at **thirteen** seats — `floor(K * t * n) + 1` at `K = 3`, the
      uniform `t = 1/48` and `n = 200`, see [`ceiling.Rule.allowed`]. It read
      *nine* here until 2026-09-12, which was the same formula at the `K = 2` that
      Matt's ruling of 2026-09-09 replaced; `20260906T133559Z` is the record taken
      under it and it filled 200 of 200 because it carried its target. The number
      moves with `K` and with `n`, so **ask `allowed` rather than read it here** —
      what does not move is that the ceiling binds long before the stock does, and
      a themed pass missing its target reports a shortfall that looks like supply.

    Rows outside the cell are recorded [`OFF_THEME`], which is pool construction
    and not a refusal, so the rejection ledger stays a partition of the ledger.

    ## An unreadable clearing pool is a refusal, not a gallery

    A candidate the active key cannot read sorts last and cannot win a seat while
    a readable row is left, so a pool holding any is a pass that ignores them
    silently. A leg that merged without a flatness sweep left every row it wrote
    unreadable by [`RANK_KEY`]: `mine1h` merged 8,192 rows, cleared 1,326 into the
    pool and seated **none**, with nothing in the output saying so. So this
    raises. `allow_unranked` is the way past it and exists for one case — a
    picture on disk that will not decode, which has no reading and never will.
    """
    # Deferred: [`curation.headroom`] imports this module at the top, and its bars
    # are what the pool IS, so the dependency is real and only the import is late.
    from fractal_wallpapers.curation import headroom

    started = time.monotonic()
    if candidates is None:
        candidates, pool_refused = pool(log=log)
    else:
        pool_refused = {}
    # The pins are taken off the pool as it was HANDED IN, before the fine bar
    # narrows it: a pin is exempt from every bar, so the only thing that decides
    # whether one is in this gallery is whether its row is in this pass's pool at all
    # — which is how a mode collection and a family pass decide membership.
    pinned_keys = pins_module.keys_for(pins, log=log)
    pin_rows, pins_block = _pins_in(candidates, pinned_keys, theme, int(n), log=log)
    pinned_set = frozenset(candidate.key for candidate in pin_rows)
    # BEFORE everything, which is what makes a barred pass a whole pass rather
    # than a filtered reading of an unbarred one: the per-mode bars, the neutral
    # pre-selection, the view's sizing and the strata are all taken over the rows
    # in hand, so a record's every count is a count about the pool it solved.
    narrowed = {
        "of": "no fine-head bar was applied: this pass solved over the whole pool",
        "bar": None,
    }
    # ONE read of the fine column for the whole pass. The bar, the fold's walk
    # order, the --locations cut and the cascade are four readers of one quantity,
    # and a pass that resolved it four times could resolve it four different ways
    # the moment a caller forces anything.
    if fine is None:
        fine = fine_column(forced, log=log)
    elif forced is not None and frozenset(str(named) for named in forced) != fine.asked:
        raise SolveRefused(
            f"the fine column handed in forced {len(fine.forced)} key(s) and this pass "
            f"asked for {len(set(forced))}. Resolve one column and hand it to both "
            "`ranking_for` and `solve`, or hand neither and let this pass resolve it."
        )
    # The themed path's own bar, and the general path is untouched: a themed pass
    # solves over one of forty-eight cells and the shipped bar is fitted to all of
    # them at once. [`themed_fine_bar`] carries the argument and the gate it
    # returns goes on `config`, so the record says which bar it ran under.
    themed_bar = None
    if force_fill and fine_bar is not None:
        log(
            f"[force-fill] the fine bar ({float(fine_bar):g}) and the per-mode bars are off: "
            "the best rows available seat, and every distinctness rule still holds"
        )
        fine_bar = None
    if theme is not None and fine_bar is not None:
        fine_bar, themed_bar = themed_fine_bar(
            candidates, theme, float(fine_bar), int(n), fine=fine, log=log
        )
    if fine_bar is not None:
        candidates, narrowed = at_fine_bar(candidates, float(fine_bar), fine=fine, log=log)
    if order is None and str(key) != JUDGE_KEY:
        order, coverage = ranking_for(candidates, key, fine=fine, log=log)

    #: `{key: the rule that refused it, the last time it was offered}`.
    refused: dict = {}
    #: The rows the bars are taken over. A themed pass narrows it to its cell
    #: **before** the bars, so every count on the record is a count about the
    #: theme; the whole ledger is still walked for the rejection block below.
    population = candidates
    if theme is not None:
        population = in_theme(candidates, theme)
        for candidate in candidates:
            if str(theme) not in candidate.cells:
                refused[candidate.key] = OFF_THEME
        log(
            f"[solve] themed on {theme}: {len(population):,} of {len(candidates):,} "
            f"candidate(s) dominant in the cell, over "
            f"{len({c.location for c in population}):,} place(s)"
        )
        if not population:
            raise SolveRefused(
                f"no candidate in the ledger is dominant in {theme!r}, so there is no "
                "themed pool to solve over. `fractal-wallpapers curate colors` says which "
                "cells the pool actually holds"
            )

    # The accepted roster, not the engine's production one: a mode
    # [`mode_policy`] weights 0 has no rows in [`pool`] at all, so a floor over it
    # would be a mandate nothing could meet and an `unmet` row that is a policy
    # decision wearing the shape of a shortfall.
    modes = mode_policy.accepted()
    if rule is None:
        rule = rule_for(targets)
    natural = mode_policy.seat_floors(n)
    asked = natural if floor is None else floor
    held_floors = floors_for(asked, modes)
    #: The uniform floor, where the caller passed one. `None` says it was per mode.
    flat = None if isinstance(asked, dict) else int(asked)
    # Off on the themed path whatever the caller passed, and said out loud rather
    # than assumed: a themed pass is deliberately one cell, so 47 of the 48 floors
    # would be demands the pass exists to fail. It is the same exclusion the twin
    # test already takes there.
    held_cell_floor = bool(cell_floor) and theme is None
    if cell_floor and theme is not None:
        log(
            f"[solve] the colour floor is OFF for this themed pass on {theme}: a themed "
            "gallery is one cell by construction and 48 cell floors would fight the point "
            "of it"
        )
    if held_cell_floor:
        log(
            f"[solve] the colour floor is floor(kf x t x n) = "
            f"{ceiling.share_down(rule.kf * ceiling.CELL_SHARE, n)} seat(s) for each of the "
            f"{len(dominance.cells())} chromatic cells at the uniform share, against an "
            f"allowance of {int(math.floor(rule.k * ceiling.CELL_SHARE * n)) + 1}. SOFT: it "
            "rides the shortfall tier and refuses nothing"
        )

    table = headroom.bars(population, relaxed=theme is not None)
    cleared = list(population) if force_fill else headroom.clearing(population, table)
    log(
        f"[solve] {len(cleared):,} of {len(population):,} candidates clear their mode's bar"
        + (" (relaxed: the P(>=3) crossing)" if theme is not None else "")
    )
    if radius is None:
        kept, preselection = list(cleared), {"skipped": "no neutral pre-selection was applied"}
    else:
        if preselected is None:
            kept, preselection = distinct.preselect(
                cleared, radius=float(radius), fine=fine.read, fold=fold, log=log
            )
        else:
            kept, preselection = _shared_preselection(preselected, cleared, radius)
        preselection = {**preselection, "shared_across_rungs": preselected is not None}
        # Under `distinct.POOL` this loop finds nothing and writes nothing: the
        # whole clearing pool comes back, relabeled where a place was absorbed,
        # and a row that ends up losing its cluster's seat is refused by the
        # `location` rule with a sibling to name. `SAME_PLACE` is written only by
        # a destructive fold, and is still read everywhere a record explains
        # itself.
        survived = {candidate.key for candidate in kept}
        for candidate in cleared:
            if candidate.key not in survived:
                refused[candidate.key] = SAME_PLACE
    # A pin that also came through the pre-selection takes the relabeled copy, so it
    # holds the CLUSTER its place was folded into and a sibling at an absorbed place
    # is refused by the one-seat rule rather than seated beside it.
    if pinned_set:
        folded = {candidate.key: candidate for candidate in kept if candidate.key in pinned_set}
        pin_rows = [folded.get(candidate.key, candidate) for candidate in pin_rows]

    # AFTER the fold, and on the cluster — see [`strongest_clusters`]. It sat one
    # line after the fine bar until 2026-09-09, which put it before the fold and
    # therefore on places: a cut there drops a place whose cluster sibling
    # survives, which is the discard `distinct.POOL` had just removed. Moving it
    # also takes the per-mode bars off the truncated tail and onto the whole
    # clearing pool, which is the pool [`headroom.bars`]' fallback rule was
    # written to read.
    reachable, truncation = strongest_clusters(kept, locations, fine=fine)
    if locations is not None:
        kept = within(kept, reachable)
        log(
            f"[solve] --locations {int(locations)}: the pass reaches "
            f"{len(reachable):,} of {truncation['clusters_offered']:,} cluster(s) and "
            f"{len(kept):,} row(s), ranked on {truncation['key']}"
        )

    if order is not None:
        blind = [c for c in cleared if c.key not in order]
        if blind and not (allow_unranked or force_fill):
            raise SolveRefused(
                f"{len(blind):,} of {len(cleared):,} clearing candidate(s) carry no "
                f"{key!r} value, so they sort last and cannot win a seat while a readable "
                "row is left — which is a pass that silently ignores them rather than one "
                "that refuses them. The usual cause is a leg merged before its pictures "
                "were swept: run `fractal-wallpapers curate flatness sweep`, then solve "
                "again. Pass allow_unranked=True (`--allow-unranked`) only for a picture "
                "that is on disk and will not decode, which has no reading to take. "
                f"First few: {[c.key for c in blind[:3]]}"
            )
        if blind:
            log(
                f"[solve] {len(blind):,} clearing candidate(s) are unreadable by {key!r} and "
                "were allowed through: they sort last and no rule acts on them"
            )
    rank = ranking(order)
    unranked = 0 if order is None else sum(1 for c in kept if c.key not in order)

    # The cap is set HERE and not with the other constants above, because a themed
    # pass's cap has a denominator it reads off the pool: `P` is measured after
    # the bar and the pre-selection, over exactly the rows the leg may seat.
    # Nothing between there and here asks the rule for a cap.
    cap_rule = str(group_cap)
    capable: dict = {}
    if theme is None:
        cap = ceiling.group_cap(n, group_cap)
    else:
        capable = ceiling.capable_groups(kept)
        cap_rule = ceiling.THEMED
        cap = ceiling.themed_group_cap(n) if themed_cap is None else max(1, int(themed_cap))
        log(
            f"[solve] themed group cap {cap}: "
            + (
                f"max(1, floor({ceiling.THEMED_GROUP_CAP_RATE} x {n})), over a pool "
                f"P={len(capable)} group(s) of which field {ceiling.THEMED_CAP_PLACES}+ places"
                if themed_cap is None
                else "named by the caller"
            )
        )
    rule.group_cap = cap

    viewed = view.stratify(
        # A pin is seated before the seed and never offered, so it is not in the
        # view: offered, it would only be refused by its own cluster and counted.
        [candidate for candidate in kept if candidate.key not in pinned_set]
        if pinned_set
        else kept,
        n=n,
        rule=rule,
        rank=rank,
        floors=held_floors,
        cell_floors=(
            {cell: rule.required(cell, n) for cell in dominance.cells()}
            if held_cell_floor
            else None
        ),
        rows_per_seat=rows_per_seat,
        seed=draw_seed,
        log=log,
    )
    inside = {candidate.key for candidate in viewed.rows}
    #: Every row the diversity rule may be asked about: the view, plus the pins it
    #: will HOLD — a seat the rule has no picture or descriptor for is a seat
    #: nothing is deduplicated against.
    known = [*viewed.rows, *pin_rows]

    # The reduced signatures the bound reads, from the sidecar where one has been
    # swept — see [`curation.signatures`]. Everything it answers for is a picture
    # this pass will not open; everything it misses is made on demand exactly as
    # before, so an unswept checkout is slower and never wrong.
    if not diversity:
        twins = None
    elif theme is not None:
        # Geometry-only distinctness, and the sidecar is not consulted: it holds
        # reduced pixel-cloud signatures, which this rule never reads.
        twins = rules.Places(
            rules.places_for(known),
            {candidate.key: candidate.location for candidate in known},
            tau=geometry_radius,
        )
        log(
            f"[solve] the diversity rule is {twins.NAME} at {twins.tau}: "
            f"{len(twins.places):,} place descriptor(s), no picture opened"
        )
    else:
        held_signatures = signatures.for_candidates(known)
        if held_signatures:
            log(
                f"[solve] {len(held_signatures):,} of {len(known):,} reduced "
                "signature(s) from the sidecar"
            )
        twins = rules.Twins(rules.clouds_for(known), reduced=held_signatures)
    held_ceilings = {str(mode): float(share) for mode, share in (mode_ceilings or {}).items()}
    state = rules.State(
        rule, n, diversity=twins, spiral_cap=spiral_cap, mode_ceilings=held_ceilings
    )
    if held_ceilings:
        log(
            "[solve] the per-mode ceiling is "
            + ", ".join(f"{mode} {share:g}" for mode, share in sorted(held_ceilings.items()))
            + ": at most ceil(share x seats filled) of the seats may be of that mode"
        )
    if spiral_cap is not None:
        held_spirals = sum(1 for candidate in viewed.rows if candidate.spiral)
        log(
            f"[solve] the spiral share cap is {spiral_cap:g}: at most "
            f"ceil({spiral_cap:g} x seats filled) of the seats may be spiral locations, "
            f"off {len(viewed.rows):,} view row(s) of which {held_spirals:,} are"
        )
    demands = demands_for(held_floors, rule.targets, rule=rule, cell_floor=held_cell_floor)
    gallery = Gallery(state, order, demands)
    # FIRST, and without asking: no bar, no counted rule and no diversity test, which
    # is what exempts a pin from the gate against the other pins. Held in the rule
    # like any seat, so every row the seed offers next is judged against them.
    state.pinned = pinned_set
    for candidate in pin_rows:
        gallery.seat(candidate, PINNED)
    if pin_rows:
        log(f"[pins] {len(pin_rows)} pinned seat(s) taken before the seed")

    seeded = seed(gallery, viewed.rows, demands, rank, refused, log=log)
    swapped = (
        improve(
            gallery,
            viewed.rows,
            drops=drops,
            deadline=None if seconds is None else time.monotonic() + float(seconds),
            log=log,
        )
        if swap
        else {"of": "not run: this pass was asked for the seed alone", "swaps": 0, "taken": []}
    )

    # The augmenting chain, then the swap loop AGAIN. The order is the whole
    # design: the chain is the only stage that can raise the seat count, and it
    # buys seats by the strict tier order, which means it is free to give back
    # shortfall, worst seat and sum to do it. A 1-swap cannot lose a seat and
    # accepts only strict improvement, so running it over the augmented gallery
    # can only recover part of that price — never spend more of it.
    augmented = {"of": "not run: this pass was asked for no augmenting chains", "gained": 0}
    reswapped = {"of": "not run: no augmenting chain was applied", "swaps": 0, "taken": []}
    if augment_chains:
        augmented = augment_module.run(
            gallery,
            viewed.rows,
            depth=augment_depth,
            seconds=augment_seconds,
            log=log,
        )
        if swap and augmented.get("gained"):
            reswapped = improve(
                gallery,
                viewed.rows,
                drops=drops,
                deadline=None if seconds is None else time.monotonic() + float(seconds),
                log=log,
            )
            reswapped["of"] = (
                "the 1-swap loop again, over the augmented gallery. It cannot lose a seat, "
                "so what it reports is how much of the chain stage's price on tiers 2 to 4 "
                "comes back"
            )

    # The ledger is taken against the **finished** gallery and not against the
    # moving state the seed happened to test each row under, which is what the
    # sequential leg this replaced could only do. The counted rules are
    # dictionary lookups, so every clearing candidate can be asked; the diversity
    # rule is a signature apiece, so the rows it acted on keep its answer and no
    # row is asked for the first time here.
    #
    # It matters most for the rows the **view** did not reach. The view is this
    # pass's own budget and never a rule, and a row at a place a seat took was
    # refused by the location rule whether or not the pass could reach it — a
    # ledger reporting that as `the view did not reach it` would hide the columns
    # a mine is aimed down.
    for candidate in kept:
        if gallery.state.holds(candidate.key):
            continue
        counted = gallery.state.counted_refusal(candidate)
        if counted is not None:
            refused[candidate.key] = counted
        elif refused.get(candidate.key) in (None, UNSEATED, OUTSIDE_THE_VIEW):
            refused[candidate.key] = UNSEATED if candidate.key in inside else OUTSIDE_THE_VIEW
    for candidate in candidates:
        if not gallery.state.holds(candidate.key) and candidate.key not in refused:
            refused[candidate.key] = BELOW_BAR
    for key_name in list(refused):
        if gallery.state.holds(key_name):
            refused.pop(key_name)

    seated_rows = [
        _seated(candidate, why, None if order is None else order.get(candidate.key))
        for candidate, why in gallery.state.seated.values()
    ]
    for row in seated_rows:
        row["pinned"] = str(row["key"]) in pinned_set
    seated_rows.sort(key=lambda row: (-_rank_of(row), str(row["key"])))
    placement = attribution(seated_rows, cleared, order, gallery, rule, n)
    pins_block["seated"] = [key for key in pins_block["eligible"] if gallery.state.holds(key)]
    record = {
        "schema": SCHEMA,
        "taken_at": label_store.now(),
        "config": _config(
            n,
            rule,
            modes,
            table,
            flat,
            held_floors,
            natural,
            cap_rule,
            order,
            key,
            coverage,
            theme,
            spiral_cap,
            held_ceilings,
            augment_chains,
            augment_depth,
            augment_seconds,
            fine_bar,
            None if radius is None else fold,
            len(fine.forced),
            held_cell_floor,
            _fine_head(),
            _fine_weights(),
            themed_bar,
            force_fill=force_fill,
        ),
        "objective": {
            "of": OBJECTIVE,
            "tiers": ["seats", "shortfall", "worst", "sum"],
            "rank_quantity": ordered_by(order, key, coverage),
            "seed": seeded.get("objective"),
            "after_the_swap_loop": swapped.get("objective"),
            "after_the_augment": augmented.get("objective_after"),
            "final": gallery.objective.record(),
            "read_as": "seed -> swap loop -> augmenting chains -> swap loop again. Only the "
            "chain stage can move tier 1, and it pays for seats in the three tiers beneath; "
            "the second swap loop is what recovers part of that without losing a seat",
            "above_q4_bar": sum(1 for row in seated_rows if row["p_ge4"] >= Q4_BAR),
            "q4_bar": Q4_BAR,
            "q4_basis": Q4_BASIS,
            "q4_bar_is": SCHEMA_NOTES["q4_bar_is"],
        },
        "pool": {
            "refused": pool_refused,
            "reachable_clusters": len(reachable),
            "truncated_to": locations,
            "truncation": truncation,
            "truncation_is": SCHEMA_NOTES["truncation_is"],
        },
        # What the bar cost, where one ran. The VALUE is on `config` — which is
        # the block a tentative gallery's tracked manifest carries whole — and the
        # counts are here, exactly as the spiral cap's value is on `config` and
        # its funnel is in the `spiral` block.
        "fine_bar": narrowed,
        # Beside `fine_bar` because they are two readings of one column: the bar
        # is what it cost and this is what was moved before it was applied. A
        # record that forced nothing carries `asked: 0`, which is every shipped
        # pass and is the answer a reader needs rather than a missing field.
        "forced": fine.record,
        "pins": pins_block,
        # `theme_pool` and not `theme`, since 2026-09-12. This is a description of
        # the POOL a themed pass drew from — how many rows were in the cell, what
        # made them members, what the cap was — and the theme itself is a string on
        # `config`, which is the block a tracked manifest carries whole. Two keys
        # named `theme` in one record, one a dict here and one a string there, made
        # `config.get("theme")` look exactly right: it returns the cell name, and
        # then every `.get()` on it raises. A record taken before that spells this
        # block `theme`.
        "theme_pool": None
        if theme is None
        else {
            "cell": str(theme),
            "membership": "the row's own colour.cells dominance block, never the carrier "
            "table: the table is a prior about which maps make the cell and a gate built "
            "on a prior admits a picture nobody measured",
            "bar": "relaxed: P(>=3) >= "
            f"{headroom.FALLBACK_BAR} for every accepted mode, not the per-mode rule",
            "in_the_cell": len(population),
            "in_the_cell_locations": len({c.location for c in population}),
            "outside_the_cell": len(candidates) - len(population),
            "diversity": "geometry-only distinctness over the neutral descriptors. The "
            "pixel-cloud twin test is over a picture's COLOUR cloud, so a single-cell pool "
            "is a near-duplicate pool under exactly it",
            "group_cap": cap,
            "group_cap_is": (
                SCHEMA_NOTES["group_cap_is.shipped"].format(rate=ceiling.THEMED_GROUP_CAP_RATE)
                if themed_cap is None
                else SCHEMA_NOTES["group_cap_is.named"]
            ),
            "P": len(capable),
            "P_is": f"palette groups fielding {ceiling.THEMED_CAP_PLACES} or more distinct "
            "PLACES in this pool. Places and not rows, because one wallpaper per location "
            "is absolute; and a floor, because a group holding one fluke place can never "
            "take more than one seat however high the cap goes, so counting it would report "
            "a capacity that does not exist. A READING of the pool since 2026-09-05 and no "
            "longer the cap's denominator",
            "P_places": ceiling.THEMED_CAP_PLACES,
            "groups_in_the_pool": len({candidate.group for candidate in kept}),
            "capable_groups": capable,
        },
        "order": {
            "key": ordered_by(order, key, coverage),
            "of": "the render judge's P(>=4) on the candidate"
            if order is None
            else "a fitted rank key, applied to the ORDER and the OBJECTIVE — every bar, "
            "the clearing rule and the neutral pre-selection still read the judge's own "
            "columns",
            "ranked": len(kept) - unranked,
            "unranked": unranked,
            "unranked_are": SCHEMA_NOTES["unranked_are"],
            "unranked_allowed": bool(allow_unranked),
            "coverage": coverage,
        },
        "preselection": preselection,
        "view": viewed.record(),
        "seed": seeded,
        "swaps": swapped,
        "augment": augmented,
        "swaps_after_the_augment": reswapped,
        "population": {
            "candidates": len(candidates),
            "clearing": len(cleared),
            "after_the_preselection": len(kept),
            "in_the_view": len(viewed),
            "locations": len({c.location for c in candidates}),
            "clearing_locations": len({c.location for c in cleared}),
            "locations_after_the_preselection": len({c.location for c in kept}),
            # Places AND clusters, because the seat constraint reads the second
            # and every other join reads the first. They differ only where a
            # pooled fold ran: a destructive fold deletes the absorbed places, so
            # the two counts meet again at the survivors.
            "clusters_after_the_preselection": len({c.cluster for c in kept}),
        },
        "filled": gallery.filled,
        "unfilled": n - gallery.filled,
        # On the record and not only in the closing log line, because a log line is
        # a thing a caller scrolls past: the one-line summary said "4 of 100" in
        # the middle of a long run and the operator read the contact sheet instead.
        # `null` on a pass that filled enough — see [`short_fill`].
        "short_fill": short_fill(gallery.filled, n),
        "seated": seated_rows,
        "attribution": placement,
        "shortfalls": _shortfalls(gallery, rule, modes, n, held_floors, cleared, refused),
        "rules": state.record(),
        "spiral": _spiral_block(gallery, cleared, kept, viewed.rows, spiral_cap),
        "diversity": None if twins is None else twins.record(),
        "diversity_refusals": dict(sorted(state.refused_for.items())),
        "expand": expand(viewed, gallery, refused),
        "rejection": {
            **rejection(candidates, refused, log=log, order=rules.rules_for(state.diversity)),
            **explained(explain, refused, gallery),
        },
        "samples": samples(
            candidates, refused, against=_lost_to(state, preselection, cleared), rank=rank
        ),
        "seconds": round(time.monotonic() - started, 2),
    }
    block = record["shortfalls"]["modes"]
    log(
        f"[solve] {record['filled']} of {n} seat(s) in {record['seconds']}s; "
        f"{block['represented']} of {block['of']} mode(s) represented, "
        f"{block['below_the_floor_count']} below a floor "
        f"{'of ' + str(flat) if flat is not None else 'set per mode'}"
    )
    # Last of the lines THIS function says, which is worth having and is not the
    # same as the last line of the run: `curate solve run` goes on to print the
    # record path, the render timings, the autolevel rate, the contact sheet path,
    # its own summary, `objective.final` and `rejection.reasons` — tens of lines of
    # indented JSON. **So the banner is not load-bearing on its own**, and that is
    # why `short_fill` is on the record as well: the record is the half that
    # survives being scrolled past. The count was already in the summary line above
    # and that was not enough — a seating of 4 of 100 wrote a full contact sheet and
    # exited 0, and the one line saying so was in the middle of a long log.
    short = record["short_fill"]
    if short is not None:
        log(
            f"[solve] ⚠ SHORT FILL: {short['filled']} of {short['asked']} seat(s), under "
            f"the {short['bar']:g} that solve.SHORT_FILL_SHARE puts the notice bar at. "
            "This is a RESULT and not an error — nothing was skipped, the record and the "
            "contact sheet below are real, and the exit status is unchanged — but a "
            "gallery this far short is a gallery about the POOL rather than about the "
            "rules. Read `shortfalls` and `rejection.reasons` on the record before "
            "shipping it."
        )
    return record


def _pins_in(candidates, keys, theme: str | None, n: int, log=print) -> tuple[list, dict]:
    """`(the pinned rows this pass seats, the record's pins block)`.

    Membership is the row's and never forced: a pin is in this gallery when its row
    is in the pool the pass was handed — which is how a mode collection admits only
    its own mode — and, on a themed pass, when the row is dominant in the theme,
    which is how a family pass admits only its own family. At most `n` of them, in
    the list's order.
    """
    by_key = {candidate.key: candidate for candidate in candidates} if keys else {}
    rows: list = []
    left_out: dict = {}
    for key in keys:
        held = by_key.get(key)
        if held is None:
            left_out[key] = "not in the pool this pass solved over"
        elif theme is not None and str(theme) not in held.cells:
            left_out[key] = f"not dominant in {theme}"
        elif len(rows) >= int(n):
            left_out[key] = f"the gallery is {n} seat(s) and the pins before it filled them"
        else:
            rows.append(held)
    if keys:
        log(
            f"[pins] {len(rows)} of {len(keys)} pinned row(s) belong to this gallery"
            + (f"; {len(left_out)} do not (the record's `pins` block says why)" if left_out else "")
        )
    block = {
        "of": "the pinned list (data/curation/pins.json): rows seated FIRST, exempt from "
        "every bar and from the near-duplicate gate against each other, never taken out by "
        "the swap loop or the chains. A pin is in a gallery when its row is in the pass's "
        "pool, and in the theme on a themed pass. See curation/pins.py",
        "listed": len(keys),
        "eligible": [candidate.key for candidate in rows],
        "not_in_this_gallery": left_out,
    }
    return rows, block


def short_fill(filled: int, n: int) -> dict | None:
    """The `short_fill` block, or `None` for a pass that filled enough.

    One pure arithmetic question — *did this leg seat fewer than*
    [`SHORT_FILL_SHARE`] *of what it was asked for* — kept apart from [`solve`] so
    that the bar can be tested without a pool, a store or a render. A solve is the
    pool-holding process on this box and a guard that had to run one to read this
    number would be a guard nobody could put in the fast lane, which is how a bar
    like this drifts.

    **It decides nothing.** Nothing downstream branches on the answer: the seats
    are already chosen when this is asked, the record is written either way, and
    the exit status is the same. What it produces is a block on the record and the
    banner [`solve`] closes with — see [`SHORT_FILL_SHARE`] for why the bar is
    where it is and why moving it to meet a measurement is the wrong repair.

    `n` at or below zero has no share to fall under, so nothing is claimed about
    it: a pass that asked for no seats did not come up short of them.
    """
    if int(n) <= 0:
        return None
    bar = SHORT_FILL_SHARE * float(n)
    if int(filled) >= bar:
        return None
    return {
        "of": "this pass seated a small fraction of the seats it asked for. It is a "
        "reading and not a refusal: nothing was skipped and the exit status did not move",
        "asked": int(n),
        "filled": int(filled),
        "share": SHORT_FILL_SHARE,
        "bar": bar,
        "short_fill_is": SCHEMA_NOTES["short_fill_is"],
    }


def _spiral_block(gallery, cleared, kept, viewed, cap: float | None) -> dict:
    """The share the cap acts on, at every stage of the funnel it narrows.

    Four populations and not one, because the interesting number is a *comparison*:
    the pool's spiral share is the supply rate, the gallery's is what the rules
    left, and the gap between them is what the diversity rule was already doing
    before any cap existed. A block reporting the seated share alone would make a
    cap look like it had done work the pre-selection had already done.

    `unknown` is counted apart at every stage rather than folded into `not_spiral`,
    because a share whose denominator quietly includes unscored places is a share
    that drifts as the store fills.
    """
    from fractal_wallpapers.curation import spiral_scores
    from fractal_wallpapers.models import spiral_probe

    def counted(rows) -> dict:
        rows = list(rows)
        known = [row for row in rows if row.p_spiral is not None]
        spiral = [row for row in known if row.spiral]
        return {
            "rows": len(rows),
            "scored": len(known),
            "unknown": len(rows) - len(known),
            "spiral": len(spiral),
            # Over the SCORED rows, which is the only denominator that means
            # anything: an unscored place is not a place the probe called flat.
            "share_of_scored": round(len(spiral) / len(known), 4) if known else None,
        }

    seated = gallery.state.candidates()
    return {
        "cap": cap,
        "cut": spiral_scores.cut_at(),
        "cut_from": tracked_name(spiral_probe.manifest_path()),
        "allowance": gallery.state.spiral_allowance(),
        "clearing_pool": counted(cleared),
        "after_the_preselection": counted(kept),
        "in_the_view": counted(viewed),
        "seated": counted(seated),
        "read": "a cap acts on the SEATED share; the other three are what it acted on. The "
        "gap between `clearing_pool` and `seated` under no cap at all is the diversity rule "
        "and the colour allowance already suppressing spirals below their supply rate, and "
        "it is the number a cap has to be argued against — not the pool's own share",
    }


def _fine_head() -> str | None:
    """The run whose column this pass could read, or `None` on an unscored box.

    Read here rather than threaded down from [`solve`] because every reader of
    `p_fine` in a pass already resolves the same store through
    [`distinct.fine_scores`], and a second parameter carrying the same fact is a
    second thing to get out of step. Failure is `None` and never an exception: a
    solve that ran must be able to write its record.
    """
    try:
        from fractal_wallpapers.models import gallery_grade_train

        return gallery_grade_train.pool_scores_run()
    except (OSError, ValueError, KeyError):
        return None


def _fine_weights() -> str | None:
    """Which WEIGHTS wrote the column this pass read, or `None` where nothing says.

    [`_fine_head`] names a run and a run name is what a retrain keeps, so a record
    naming only the run cannot tell one fit of it from the next — and `p_fine`
    decides the bar, the cascade order, the vetoes and growth. The stamp is on the
    score rows from 2026-09-14; `None` here is an unscored box, or a store whose
    rows predate the stamp and were never backfilled (`gallery-grade
    stamp-scores`).

    ⚠ **One line, not the file**, through
    [`gallery_grade_train.pool_scores_stamp`] and for [`_fine_head`]'s own reason:
    this is asked once per pass and the score file is fifteen megabytes. It swept
    the whole file on the day it was written and cost `tests/test_solve.py`
    **29 seconds** — 14.03 s to 43.40 s — parsing 46,090 rows to read one string
    off them, once per record built. The file is written whole in one pass, so its
    first row's stamp is its stamp.
    """
    try:
        from fractal_wallpapers.models import gallery_grade_train

        return gallery_grade_train.pool_scores_stamp()
    except (OSError, ValueError, KeyError):
        return None


def _config(
    n: int,
    rule: ceiling.Rule,
    modes: list,
    table: dict,
    flat: int | None,
    held: dict,
    natural: dict,
    group_cap: str,
    order: dict | None,
    key: str,
    coverage: dict | None = None,
    theme: str | None = None,
    spiral_cap: float | None = None,
    mode_ceilings: dict | None = None,
    augment_chains: bool = DEFAULT_AUGMENT,
    augment_depth: int = augment_module.DEFAULT_DEPTH,
    augment_seconds: float | None = augment_module.DEFAULT_SECONDS,
    fine_bar: float | None = DEFAULT_FINE_BAR,
    fold: str | None = None,
    forced: int = 0,
    cell_floor: bool = DEFAULT_CELL_FLOOR,
    fine_head: str | None = None,
    fine_weights: str | None = None,
    themed_bar: dict | None = None,
    force_fill: bool = False,
) -> dict:
    return {
        "n": n,
        # On `config` because this block travels whole into a recorded gallery's
        # manifest: a forced fill seated past both quality gates, and a reader — or
        # a publish path, `tentative.refuse_forced` — must see that on the record.
        "force_fill": bool(force_fill),
        # On `config` for the spiral cap's reason below: this block is what
        # [`tentative.manifest_of`] carries WHOLE into the tracked manifest, and
        # whether a gallery seated one wallpaper per PLACE or one per near-cluster
        # is not something a reader should have to infer from a date. `None` is a
        # pass that ran no pre-selection at all and folded nothing.
        "fold": None if fold is None else str(fold),
        "fold_default": distinct.FOLD,
        "fold_is": SCHEMA_NOTES["fold_is"],
        # On `config` for the spiral cap's reason below, and **written whether or
        # not a bar ran**: `None` is an explicit value saying this pass solved over
        # the whole pool, so a record can never be silent about the quality bar the
        # way the 121 records taken before 2026-09-07 are silent about the sort key
        # that made them. A missing field would put a reader back on the date.
        "fine_bar": None if fine_bar is None else float(fine_bar),
        "fine_bar_default": DEFAULT_FINE_BAR,
        # The gate a THEMED pass ran under, on `config` for the fine bar's own
        # reason: this block is what `tentative.manifest` carries whole into the
        # tracked manifest, and a record that cannot say which bar chose it is the
        # defect this was found by. `fine_bar` above is the EFFECTIVE bar — what
        # the pass actually ran — and this says how it got there. `null` on every
        # unthemed pass and on a themed pass with no bar at all.
        "theme_bar": themed_bar,
        "theme_bar_is": SCHEMA_NOTES["theme_bar_is"],
        # On `config` for the fine bar's own reason: this block is what
        # `tentative.manifest` carries WHOLE into a tracked manifest, and whether
        # a gallery was handed a set of rows to seat ahead of the pool is not
        # something a reader should have to find in an untracked solve record.
        # `0` is every shipped pass. The keys themselves are in the `forced`
        # block on the solve record, which is not tracked.
        "forced": int(forced),
        "forced_default": 0,
        "forced_is": SCHEMA_NOTES["forced_is"],
        "fine_bar_is": SCHEMA_NOTES["fine_bar_is"],
        # A `p_fine` level means nothing without the head that produced the
        # column. 0.50 under `auc_ge4_more_seed2`, 0.184 under
        # `corrected_auc_ge4_more_seed1` and 0.030242 under the k=3 ensemble admit
        # the same fraction of one pool; 0.50 under the second admits a third of
        # it, and under the third almost nothing — an average pulls the tails in.
        # A record naming only the
        # number would read as a tightening that never happened, so the run is
        # on `config` beside it and not left to the date.
        "fine_head": fine_head,
        "fine_head_is": SCHEMA_NOTES["fine_head_is"],
        # And which WEIGHTS wrote that run's column, because a run name survives a
        # retrain and the scores under it do not. On `config` beside the run for
        # the run's own reason: this is the block a tracked manifest carries
        # whole, and it is the only place a published record can say which fit of
        # a head chose its seats. `null` is a box whose rows predate the stamp
        # (2026-09-14) or have never been scored at all.
        "fine_weights": fine_weights,
        "fine_weights_is": SCHEMA_NOTES["fine_weights_is"],
        # **On `config` and not only in the `spiral` block**, because `config` is
        # the block a tentative gallery's tracked manifest carries whole
        # ([`tentative.manifest_of`]) and the `spiral` block is not. Until 2026-09-04
        # the cap lived only in the untracked solve record, so no tracked gallery
        # could say whether it had run capped: a reader had to infer it from a zero
        # in the `spiral` refusal column, which a cap that ran and did not bind
        # produces too. `None` here means no cap ran.
        "spiral_cap": None if spiral_cap is None else float(spiral_cap),
        "spiral_cap_default": DEFAULT_SPIRAL_CAP,
        # On `config` for the spiral cap's reason above, and not only in the
        # `rules` block: this is what [`tentative.manifest_of`] carries WHOLE into a
        # tracked manifest. `{}` means no per-mode ceiling ran, which is every
        # record before 2026-09-05.
        "mode_ceilings": {
            str(mode): float(share) for mode, share in sorted((mode_ceilings or {}).items())
        },
        "mode_ceilings_default": dict(sorted(DEFAULT_MODE_CEILINGS.items())),
        "mode_ceilings_is": SCHEMA_NOTES["mode_ceilings_is"],
        # On `config` for the spiral cap's reason: this block is what
        # [`tentative.manifest_of`] carries WHOLE into the tracked manifest, and the
        # `augment` block beside it is not tracked at all. A gallery that cannot
        # say whether the chain stage ran is a gallery whose seat count cannot be
        # compared with any other.
        "augment": bool(augment_chains),
        "augment_default": DEFAULT_AUGMENT,
        "augment_depth": int(augment_depth),
        "augment_seconds": None if augment_seconds is None else float(augment_seconds),
        "augment_is": SCHEMA_NOTES["augment_is"],
        # The CELL NAME and nothing else — a string, or `null` on an unthemed pass.
        # The pool that name described is `theme_pool` at the top level of the
        # record, which was called `theme` too until 2026-09-12; a reader that
        # `.get()`s into this one is reading a string a character at a time.
        "theme": None if theme is None else str(theme),
        "method": "a stratified view, a greedy seed, 1-swap improvement to exhaustion, "
        "augmenting chains, then the 1-swap loop again. ANYTIME at every stage: the gallery "
        "is valid from its first seat and nothing here claims optimality. The exact solve "
        "it replaced is retired",
        "objective": OBJECTIVE,
        "order": "the mandated demands from their own subpools, scarcest first; then the "
        "general pool by the rank key; then swaps; then augmenting chains; then swaps again",
        "bars": {name: block["rule"] for name, block in sorted(table["modes"].items())},
        "bars_are": SCHEMA_NOTES["bars_are"]
        + (SCHEMA_NOTES["bars_are.relaxed"] if theme is not None else ""),
        # `k` and `kf` are ONE PAIR and are written together, on `config` — which
        # is the block [`tentative.manifest_of`] carries whole into a tracked
        # manifest, the same reason `spiral_cap` and `fold` sit there. A record
        # predating either field cannot say whether it ran under it, and this pair
        # will be read back for months: `k: 2` is a record taken before
        # 2026-09-09, and `kf: null` is one that carried no colour floor, which is
        # every record before that date and every themed pass since.
        "ceiling": {
            "k": rule.k,
            "k_default": ceiling.K,
            "kf": rule.kf if cell_floor else None,
            "kf_default": ceiling.KF,
            "cell_share": ceiling.CELL_SHARE,
            "family_share": ceiling.FAMILY_SHARE,
            "allowance": "floor(k * t * n) + 1",
            "floor": None
            if not cell_floor
            else ceiling.share_down(rule.kf * ceiling.CELL_SHARE, n),
            "floor_rule": "floor(kf * t * n), and NO + 1 — the ceiling's warm-up is for a "
            "walk that has to seat its first row somewhere and a floor has nothing to warm "
            "up. At the uniform cell share the pair reads: every chromatic cell gets at "
            "least kf fair shares of the gallery and at most k",
            "floor_is": SCHEMA_NOTES["floor_is"],
            "group_cap": rule.group_cap,
            "group_cap_rule": str(group_cap),
            "group_cap_from": {
                ceiling.IDENTITY: "ceiling.GROUP_CAP",
                ceiling.THEMED: "ceiling.themed_group_cap: max(1, floor("
                f"{ceiling.THEMED_GROUP_CAP_RATE} * n)), three times the main gallery's "
                "rate — see the `theme_pool` block",
            }.get(str(group_cap), f"max(1, floor({ceiling.GROUP_CAP_RATE} * n))"),
            "targets": dict(sorted(rule.targets.items())),
            "target_rule": target_rule(),
        },
        # What actually ordered the walk, and `sort_key_named` beside it is what the
        # caller asked for. The two differ where a caller named nothing and took
        # the default, and they differ in spelling for `rank-key` — whose coverage
        # record has always called itself `rank_key` and whose 121 existing solve
        # records say that, so this is the spelling that keeps them readable.
        "sort_key": ordered_by(order, key, coverage),
        "sort_key_named": str(key),
        # The uniform floor, or `None` where the floors are per mode — which is
        # what the default rule builds. Both shapes are always in `mode_floors`.
        "mode_floor": flat,
        "mode_floors": dict(held),
        "mode_floor_rule": floor_rule(n, flat, held, natural, modes),
        # What nobody naming a floor would have got: the default rule's answer.
        "mode_floor_natural": floors_for(natural, modes),
        "mode_floor_artificial": dict(held) != floors_for(natural, modes),
        "modes": modes,
        "mode_policy": mode_policy.record(),
    }


# --------------------------------------------------------------------------- #
# What the answer looks like.
# --------------------------------------------------------------------------- #
def _seated(candidate, why: str, rank: float | None = None) -> dict:
    """One seat's row. `rank` is the value the leg's own key gave it, written
    beside `p_ge4` and never over it: a sheet sorted good-to-bad has to sort by
    the key the leg actually walked, and a reader comparing two galleries has to
    be able to see both numbers."""
    return {
        "key": candidate.key,
        "seated_for": why,
        "rank": None if rank is None else round(float(rank), 6),
        "location": candidate.location,
        "partition": candidate.partition,
        "mode": candidate.mode,
        "mode_params": dict(candidate.mode_params),
        "kind": candidate.kind,
        "palette_group": candidate.group,
        "cells": list(candidate.cells),
        "families": list(candidate.families),
        "p_ge4": round(candidate.score, 6),
        "p_ge3": round(candidate.p_ge3, 6),
        "above_bar": candidate.above_bar,
        # The place's spiral verdict and the probability behind it. `None` is a
        # place nobody has scored, and it is written as `None` rather than as
        # `false` so a reader of the record can tell the two apart — which is the
        # whole asymmetry the cap depends on.
        "spiral": candidate.spiral,
        "p_spiral": None if candidate.p_spiral is None else round(candidate.p_spiral, 6),
        "picture": candidate.picture,
    }


def leg_of(seated_for: str) -> str:
    """Which of [`LEGS`] placed a seat, off the `seated_for` the leg stamped.

    **The fall-through is `mandate` and every named leg has to be listed above it.**
    A mandate stamps its own demand's name (`mode_floor:<mode>`, `target:<cell>`),
    so the tail cannot be enumerated and the default has to be the scarcity leg —
    which means a leg added without a branch here is silently reported as one. The
    augment stage placed 89 of 1000 seats the day it landed and every one of them
    would have been attributed to scarcity; [`attribution`] is the mining list, so
    that is a wrong instruction to whatever makes candidates next, not a cosmetic
    slip.
    """
    held = str(seated_for)
    if held in ("swap", "augment", PINNED):
        return held
    return "general_pool" if held == "general_pool" else "mandate"


def _per_mode(gallery: Gallery, modes: list, held: dict, cleared: list, refused: dict) -> dict:
    """`{mode: what its floor asked for and what it got}` — the floor, seat by seat.

    Three facts per mode, because a mode short of its floor is short for one of two
    unrelated reasons and a single list conflates them. `clearing` is how many of
    that mode's candidates cleared their bar at all, and `refused_by` is which
    rules acted on the ones that were not seated — so a mode the **ceiling** beat
    reads apart from a mode the **pool** never held. The ceiling winning is the
    designed outcome, not a fault: a bar outranks a guarantee, and an unfilled
    floor beats a padded gallery.
    """
    supply: dict = {}
    acted: dict = {}
    for candidate in cleared:
        if candidate.mode in held:
            supply[candidate.mode] = supply.get(candidate.mode, 0) + 1
            why = refused.get(candidate.key)
            if why is not None:
                acted.setdefault(candidate.mode, {})
                acted[candidate.mode][why] = acted[candidate.mode].get(why, 0) + 1
    out: dict = {}
    for name in modes:
        asked = int(held.get(name, 0))
        seated = len(gallery.state.modes.get(name, ()))
        out[name] = {
            "floor": asked,
            "seated": seated,
            "short": max(0, asked - seated),
            "clearing": supply.get(name, 0),
            "refused_by": dict(sorted(acted.get(name, {}).items(), key=lambda item: -item[1])),
        }
    return out


def _cell_floors(gallery: Gallery, rule: ceiling.Rule, cleared: list, refused: dict) -> dict | None:
    """What the colour floor asked of each cell, what it got, and what stood in
    the way of the cells it missed. `None` where no colour floor ran.

    Three facts per short cell, on [`_per_mode`]'s argument: a cell short of its
    floor is short for unrelated reasons and one list conflates them. `clearing`
    is how many rows dominant in the cell cleared their mode's bar at all, and
    `refused_by` is which rules acted on the ones that did not sit.

    **`deadlocked` is the fourth and it is the interesting one.** A seat charges
    about 2.1 cells — 2.118 at `K = 3` on 2026-09-09, 1.802 at `K = 2` on the same
    pool, and it is a **reading** rather than a constant
    ([`k_sweep.cell_counts`]) — so a row that would fill a starving cell is very often
    dominant in a *second* cell that is already at its allowance — and then the
    ceiling refuses it for a colour nobody was short of. That is a shape neither
    the allowance column nor the supply column can show, because both are true of
    it: the cell is starved, the pool holds rows for it, and the rule that took
    them was about somewhere else entirely. It is counted here by asking which
    cell [`rules.State.counted_refusal`] actually returned on — its own loop,
    over the finished state — and comparing it with the cell that went short.
    """
    if not gallery.demands:
        return None
    wanted = {
        demand.of: demand
        for demand in gallery.demands
        if demand.axis == "cell" and demand.floor_share is not None
    }
    if not wanted:
        return None
    state = gallery.state
    filled = state.filled
    supply: dict = {}
    acted: dict = {}
    deadlocked: dict = {}
    binding: dict = {}
    for candidate in cleared:
        why = refused.get(candidate.key)
        for cell in candidate.cells:
            if cell not in wanted:
                continue
            supply[cell] = supply.get(cell, 0) + 1
            if why is None:
                continue
            acted.setdefault(cell, {})
            acted[cell][why] = acted[cell].get(why, 0) + 1
            if why != "cell_allowance":
                continue
            # The cell `counted_refusal` returned on: the FIRST of this
            # candidate's cells over its allowance, in the candidate's own order.
            over = next(
                (
                    name
                    for name in candidate.cells
                    if len(state.cells.get(name, ())) + 1 > rule.allowed(name, state.n)
                ),
                None,
            )
            if over is not None and over != cell:
                deadlocked[cell] = deadlocked.get(cell, 0) + 1
                binding.setdefault(cell, {})
                binding[cell][over] = binding[cell].get(over, 0) + 1
    rows = {}
    for cell, demand in sorted(wanted.items()):
        asks = demand.wanted(filled)
        got = demand.held(state)
        rows[cell] = {
            "floor": asks,
            "allowance": rule.allowed(cell, state.n),
            "seated": got,
            "short": max(0, asks - got),
            "clearing": supply.get(cell, 0),
            "refused_by": dict(sorted(acted.get(cell, {}).items(), key=lambda item: -item[1])),
            "deadlocked": deadlocked.get(cell, 0),
            "deadlocked_on": dict(
                sorted(binding.get(cell, {}).items(), key=lambda item: -item[1])[:5]
            ),
        }
    short = [cell for cell, row in rows.items() if row["short"] > 0]
    return {
        "of": "one soft demand per chromatic cell, floor(kf * t * seats filled). It rides "
        "the same shortfall tier the mode floors ride and can neither refuse a candidate "
        "nor make the solve infeasible",
        "floor": ceiling.share_down(rule.kf * ceiling.CELL_SHARE, filled),
        "floor_of": "the realized seat count and not n, for curation.solve.target_rule's "
        "reason: this leg does not promise n seats, so a demand denominated in seats "
        "nobody is promising to fill reports nothing when the answer comes back short",
        "cells": len(rows),
        "at_or_over_the_floor": len(rows) - len(short),
        "below_the_floor": short,
        "below_the_floor_count": len(short),
        "short_total": sum(row["short"] for row in rows.values()),
        "deadlocked_total": sum(rows[cell]["deadlocked"] for cell in short),
        "deadlocked_is": SCHEMA_NOTES["deadlocked_is"],
        "per_cell": rows,
    }


def _shortfalls(
    gallery: Gallery,
    rule: ceiling.Rule,
    modes: list,
    n: int,
    held: dict,
    cleared: list,
    refused: dict,
) -> dict:
    """Every demand's shortfall and every ceiling's realized fill, recorded rather
    than repaired.

    **A mode nobody asked for is not a mode that went short.** `starved` is a floor
    above zero that went unfilled; `floor_never_needed` is a floor of zero, which
    no gallery can fail. Conflating them is how a floor rule reads as working when
    it is switched off — and how a real starvation hides inside a list most of
    whose entries were never at risk.
    """
    state = gallery.state
    per_mode = _per_mode(gallery, modes, held, cleared, refused)
    starved = [name for name in modes if per_mode[name]["short"] > 0]
    never = [name for name in modes if per_mode[name]["floor"] == 0]
    asked = {per_mode[name]["floor"] for name in modes}
    uniform = next(iter(asked)) if len(asked) == 1 else None
    counts = state.counts(state.cells)
    kin = state.counts(state.families)
    groups = state.counts(state.groups)
    held_modes = state.counts(state.modes)
    return {
        "seats": {"asked": n, "filled": state.filled, "unfilled": n - state.filled},
        "demands": {
            "of": "every demand this pass carried, mode floors and colour targets alike. "
            "The second objective tier is the sum of the `short` column",
            "short_total": gallery.shortfall(),
            "rows": [
                {
                    "demand": demand.name,
                    "axis": demand.axis,
                    "of": demand.of,
                    "asked": demand.wanted(state.filled),
                    "held": demand.held(state),
                    "short": max(0, demand.wanted(state.filled) - demand.held(state)),
                }
                for demand in gallery.demands
            ],
        },
        "modes": {
            "floor": uniform,
            "floors": {name: per_mode[name]["floor"] for name in modes},
            "floors_are": SCHEMA_NOTES[
                "floors_are.uniform" if uniform is not None else "floors_are.per_mode"
            ],
            "asked": sum(per_mode[name]["floor"] for name in modes),
            "represented": sum(1 for name in modes if state.modes.get(name)),
            "of": len(modes),
            "per_mode": per_mode,
            "starved": starved,
            "starved_count": len(starved),
            "starved_are": SCHEMA_NOTES["starved_are"],
            "floor_never_needed": never,
            "floor_never_needed_count": len(never),
            "floor_never_needed_are": SCHEMA_NOTES["floor_never_needed_are"],
            "below_the_floor": starved,
            "below_the_floor_count": len(starved),
            "counts": dict(sorted(held_modes.items(), key=lambda item: -item[1])),
        },
        "cells": {
            "held": len(counts),
            "over_allowance": {
                cell: count
                for cell, count in sorted(counts.items())
                if count > rule.allowed(cell, n)
            },
            "counts": dict(sorted(counts.items(), key=lambda item: -item[1])),
        },
        # Beside `cells` because they are the two ends of one sentence: that block
        # is what the ceiling let through and this is what the floor asked for.
        # `null` is a pass that carried no colour floor.
        "cell_floors": _cell_floors(gallery, rule, cleared, refused),
        "families": {
            "held": len(kin),
            "over_allowance": {
                family: count
                for family, count in sorted(kin.items())
                if count > rule.allowed(family, n)
            },
            "counts": dict(sorted(kin.items(), key=lambda item: -item[1])),
        },
        "groups": {
            "held": len(groups),
            "cap": rule.group_cap,
            # What the cap ACTUALLY bound to, which is the number the ruling that
            # raised it asked to see rather than assume: a cap of three is only a
            # cap of three if something spent it.
            "realized_max": max(groups.values(), default=0),
            "at_the_cap": sum(1 for count in groups.values() if count >= rule.group_cap),
            # The busiest twenty and never all of them: this is a readout and not
            # a census, and it is the ONE truncated `counts` in this record —
            # `cells.counts` and `families.counts` are complete. So it does not
            # get to be called `counts`: on the name alone, `len()` of it looks
            # like the group count, reads 20 on every shipping pass, and the habit
            # picked up on the two complete siblings is what makes it wrong. `held`
            # above is the group count. Named `counts` until 2026-09-12.
            "counts_top20": dict(sorted(groups.items(), key=lambda item: (-item[1], item[0]))[:20]),
            "over_cap": {
                group: count for group, count in sorted(groups.items()) if count > rule.group_cap
            },
        },
        "refusals_while_choosing": dict(sorted(state.refusals.items(), key=lambda i: -i[1])),
        "read": "a shortfall here is `this leg did not find it`, never `the pool does not "
        "hold it`. The only infeasibility claims are the census's necessary conditions",
    }


# --------------------------------------------------------------------------- #
# The leg attribution — where each seat came from, and how strong it was.
# --------------------------------------------------------------------------- #
def _percentiles(cleared, order: dict | None):
    """`(value -> percentile, readable, unreadable)` over the clearing pool.

    A candidate the key could not read sorts **last** in the walk, so it counts as
    below every readable row here too — anything else would quietly inflate every
    percentile by the size of the hole.
    """
    import bisect

    values = sorted(
        float(order[c.key]) if order is not None else float(c.score)
        for c in cleared
        if order is None or c.key in order
    )
    unreadable = len(cleared) - len(values)
    total = max(1, len(cleared))

    def of(value) -> float:
        if value is None:
            return 0.0
        return round(100.0 * (unreadable + bisect.bisect_left(values, float(value))) / total, 2)

    return of, len(values), unreadable


def _spread(values) -> dict:
    held = sorted(values)
    if not held:
        return {"seats": 0, "min": None, "median": None, "max": None}
    return {"seats": len(held), "min": held[0], "median": held[len(held) // 2], "max": held[-1]}


def attribution(seated, cleared, order, gallery: Gallery, rule, n: int) -> dict:
    """Where every seat came from and how strong it was. **Mutates `seated`.**

    Three questions, and together they are the mining list rather than a summary
    of one:

    * for each seat, its **rank percentile inside the clearing pool** and which of
      [`LEGS`] placed it — so a leg spending seats on the tail is visible as a leg
      rather than as a handful of weak pictures;
    * which legs hold the bottom [`BOTTOM_QUARTILE`] of the seats by that
      percentile;
    * per mode and per cell, **how strong the best candidate the pool could offer
      was** — because a cell whose best available row sits at the fortieth
      percentile is a cell to go and make candidates for, and a cell merely at its
      allowance is a cell the gallery is already full of. Those are two different
      instructions and they are reported apart.

    The percentile is against the **clearing pool** and not the view: the view is
    this pass's own budget and the pre-selection refuses places, so a percentile
    against either would be measured against a population no mine can aim at.
    """
    percentile_of, readable, unreadable = _percentiles(cleared, order)
    for row in seated:
        row["leg"] = leg_of(row["seated_for"])
        row["rank_percentile"] = percentile_of(_rank_of(row))

    by_leg: dict = {}
    for row in seated:
        by_leg.setdefault(row["leg"], []).append(row["rank_percentile"])
    cut = max(1, int(round(BOTTOM_QUARTILE * len(seated)))) if seated else 0
    weakest = sorted(seated, key=lambda row: (row["rank_percentile"], row["key"]))[:cut]

    def tally(rows, values_of) -> dict:
        out: dict = {}
        for row in rows:
            for value in values_of(row):
                out[str(value)] = out.get(str(value), 0) + 1
        return dict(sorted(out.items(), key=lambda item: -item[1]))

    return {
        "percentile_of": "the seat's own rank value against every candidate that cleared "
        "its mode's bar, before the neutral pre-selection and before the view",
        "clearing_pool": {
            "candidates": len(cleared),
            "readable_by_the_key": readable,
            "unreadable_by_the_key": unreadable,
            "unreadable_sit_at": "the bottom, which is where the walk sorts them",
        },
        "legs": LEGS,
        "by_leg": {name: _spread(values) for name, values in sorted(by_leg.items())},
        "by_seated_for": tally(seated, lambda row: (row["seated_for"],)),
        "bottom_quartile": {
            "share": BOTTOM_QUARTILE,
            "seat_count": len(weakest),
            "percentile_at_or_below": weakest[-1]["rank_percentile"] if weakest else None,
            "by_leg": tally(weakest, lambda row: (row["leg"],)),
            "by_seated_for": tally(weakest, lambda row: (row["seated_for"],)),
            "by_mode": tally(weakest, lambda row: (row["mode"],)),
            "by_cell": tally(weakest, lambda row: row["cells"]),
            "seats": [
                {
                    "key": row["key"],
                    "rank_percentile": row["rank_percentile"],
                    "leg": row["leg"],
                    "seated_for": row["seated_for"],
                    "mode": row["mode"],
                    "cells": row["cells"],
                    "p_ge4": row["p_ge4"],
                }
                for row in weakest
            ],
        },
        "best_available": _best_available(cleared, order, percentile_of, gallery),
        "unmet": _unmet(gallery),
        "binding": _binding(gallery, rule, n),
    }


def _best_available(cleared, order, percentile_of, gallery: Gallery) -> dict:
    """Per mode and per cell, how strong the pool's **best** candidate was. Weakest first.

    The whole of the "go and make more of this" list. A mode or a cell whose best
    available candidate sits low in the clearing pool is one where the gallery had
    nothing good to seat, whatever it seated; ranked by how weak, so the list has
    an order somebody can work down.
    """
    axes = {"modes": lambda held: (held.mode,), "cells": lambda held: held.cells}
    out: dict = {}
    for axis, values_of in axes.items():
        best: dict = {}
        for candidate in cleared:
            value = (
                None
                if (order is not None and candidate.key not in order)
                else (float(candidate.score) if order is None else float(order[candidate.key]))
            )
            for name in values_of(candidate):
                held = best.setdefault(
                    str(name), {"rows": 0, "locations": set(), "best": None, "key": None}
                )
                held["rows"] += 1
                held["locations"].add(candidate.location)
                if value is not None and (held["best"] is None or value > held["best"]):
                    held["best"], held["key"] = value, candidate.key
        state = gallery.state
        seated = state.counts(state.modes if axis == "modes" else state.cells)
        rows = [
            {
                "name": name,
                "cleared_rows": held["rows"],
                "cleared_locations": len(held["locations"]),
                "best_rank": None if held["best"] is None else round(held["best"], 6),
                "best_percentile": percentile_of(held["best"]),
                "best_candidate": held["key"],
                "seated": seated.get(name, 0),
            }
            for name, held in best.items()
        ]
        out[axis] = sorted(rows, key=lambda row: (row["best_percentile"], row["name"]))
    return out


def _unmet(gallery: Gallery) -> list:
    """Every demand the pass asked for and did not get, and how far short.

    Only the things that **can** go unmet. The cell and family allowances and the
    palette-group cap are ceilings: a gallery cannot fall short of one, it can only
    bind against it, and that is [`_binding`] and a different instruction.
    """
    short = [
        {
            "constraint": "seats",
            "asked": int(gallery.n),
            "held": gallery.filled,
            "short": int(gallery.n) - gallery.filled,
        }
    ]
    for demand in gallery.demands:
        wanted = demand.wanted(gallery.filled)
        got = demand.held(gallery.state)
        if got < wanted:
            short.append(
                {
                    "constraint": demand.name,
                    "asked": wanted,
                    "held": got,
                    "short": wanted - got,
                }
            )
    return [row for row in short if row["short"] > 0]


def _binding(gallery: Gallery, rule: ceiling.Rule, n: int) -> dict:
    """Every ceiling that was actually spent to its last seat. Not a shortfall.

    A cell at its allowance means the gallery is already as full of that colour as
    the ceiling permits, so more candidates there buy nothing; a cell whose best
    available row is weak is the opposite instruction. Both lists exist so that a
    mine is not aimed at the first one.
    """
    state = gallery.state
    cells = state.counts(state.cells)
    families = state.counts(state.families)
    groups = state.counts(state.groups)
    return {
        "cells_at_the_allowance": {
            cell: count
            for cell, count in sorted(cells.items(), key=lambda item: -item[1])
            if count >= rule.allowed(cell, n)
        },
        "families_at_the_allowance": {
            family: count
            for family, count in sorted(families.items(), key=lambda item: -item[1])
            if count >= rule.allowed(family, n)
        },
        "groups_at_the_cap": {
            group: count
            for group, count in sorted(groups.items(), key=lambda item: (-item[1], item[0]))
            if count >= rule.group_cap
        },
        "read": "a ceiling spent to its last seat, which is the OPPOSITE instruction to a "
        "weak `best_available` row: more candidates here cannot be seated",
    }


# --------------------------------------------------------------------------- #
# The rejection ledger — the product.
# --------------------------------------------------------------------------- #
def rejection(candidates, refused: dict, log=print, order: tuple | None = None) -> dict:
    """For every candidate not seated, which rule killed it, aggregated four ways.

    By cell, by family, by mode and by partition, because those are the four axes a
    leg can be aimed down. A cell whose whole refusal column is `cell_allowance` is
    a cell the gallery is already full of; one whose column is `location` is a cell
    that exists only at places something else already took, and the answer to those
    two is not the same answer.

    Aggregated over **distinct locations** as well as rows, for the reason every
    count in this module is: a rule that refused four hundred rows at twelve places
    refused twelve wallpapers.
    """
    axes = {
        "cells": lambda candidate: candidate.cells,
        "families": lambda candidate: candidate.families,
        "modes": lambda candidate: (candidate.mode,),
        "partitions": lambda candidate: (candidate.partition,),
    }
    rows: dict = {name: {} for name in axes}
    places: dict = {name: {} for name in axes}
    overall: dict = {}
    for candidate in candidates:
        why = refused.get(candidate.key)
        if why is None:
            continue
        overall[why] = overall.get(why, 0) + 1
        for axis, values_of in axes.items():
            for value in values_of(candidate):
                rows[axis].setdefault(value, {}).setdefault(why, 0)
                rows[axis][value][why] += 1
                places[axis].setdefault(value, {}).setdefault(why, set()).add(candidate.location)
    log(f"[solve] {sum(overall.values()):,} candidates refused; {dict(sorted(overall.items()))}")
    return {
        "reasons": dict(sorted(overall.items(), key=lambda item: -item[1])),
        "by": {
            axis: {
                str(value): {
                    "rows": dict(sorted(reasons.items(), key=lambda item: -item[1])),
                    "locations": {
                        why: len(keys)
                        for why, keys in sorted(
                            places[axis][value].items(), key=lambda item: -len(item[1])
                        )
                    },
                }
                for value, reasons in sorted(rows[axis].items())
            }
            for axis in axes
        },
        "read": "the rule that refused each candidate the LAST time it was offered, in "
        f"{list(order or rules.RULES)} order. `{UNSEATED}` broke no rule and simply lost; "
        f"`{OUTSIDE_THE_VIEW}` was never reached, which is this pass's own budget and not "
        f"a fact about the wallpaper; `{BELOW_BAR}` never entered the population at all, "
        f"and `{SAME_PLACE}` was refused at pool construction because another place inside "
        f"the neutral pre-selection radius took it. `{OFF_THEME}` is pool construction too: "
        "a themed pass only ever chooses among rows dominant in its own cell",
    }


def explained(keys, refused: dict, gallery) -> dict:
    """`{"explained": {key: reason}}` for a named handful of candidate keys.

    The aggregate above answers *which rules cost this pass its seats*; this
    answers *what happened to THIS picture*, which is the question a before/after
    sheet asks and the only one the aggregate cannot. A re-solve names the
    previous record's seats and every one of them comes back either `seated` or
    with the rule that took it — per card, rather than as a column somebody has to
    guess their row's place in.

    Written for a named set and never for the whole population: the refusal map is
    one entry per candidate over a hundred and fifty thousand of them, and a record
    carrying all of it would be forty times the size of the one carrying the
    decisions.
    """
    if keys is None:
        return {}
    wanted = [str(one) for one in keys]
    out = {}
    for key_name in wanted:
        if gallery.state.holds(key_name):
            out[key_name] = SEATED
        else:
            out[key_name] = str(refused.get(key_name, GONE))
    return {
        "explained": out,
        "explained_is": SCHEMA_NOTES["explained_is"].format(seated=SEATED, gone=GONE),
    }


def samples(candidates, refused: dict, count: int = SHOWN, against: dict | None = None, rank=None):
    """`{rule: the strongest few it refused}` — the visual half of the ledger.

    Strongest first inside each rule, because a refusal of a weak candidate says
    nothing: the question a sheet answers is whether the rule is throwing away
    pictures a person would have kept.

    `against` is `{key: what it lost to}` for the two rules where the refusal is
    about a *pair* — the diversity rule and the pre-selection. A twin refusal shown
    on its own is unreadable: the whole question is whether the picture it was
    refused against is the same wallpaper, and that is a two-picture question.
    """
    rank = ranking(None) if rank is None else rank
    held: dict = {}
    for candidate in sorted(candidates, key=rank):
        why = refused.get(candidate.key)
        if why is None:
            continue
        mine = held.setdefault(why, [])
        if len(mine) < int(count):
            row = _seated(candidate, why)
            lost_to = (against or {}).get(candidate.key)
            if lost_to is not None:
                row["lost_to"] = lost_to
            mine.append(row)
    return held


def _lost_to(state, preselection: dict, cleared: list) -> dict:
    """`{candidate key: the picture it lost to}` for the two pairwise refusals.

    Both are keyed by **candidate**, because that is what the rejection ledger and
    the sheet are keyed by — but the two rules do not refuse the same kind of
    thing. The diversity rule names a seated candidate. The pre-selection names a
    *place*, and every row that place carries went with it, so each of them is
    given the picture the place lost to.

    **The pre-selection half is empty under a pooled fold**, and that is the right
    answer rather than a gap: it refuses nothing, so no row lost to it. A row that
    loses its cluster's seat is refused by the `location` rule, which is a seat and
    not a place, and `label_fate` is where that pairing is drawn. See
    [`distinct.POOL`].
    """
    pictures = {candidate.key: candidate.picture for candidate in cleared}
    at_place: dict = {}
    for candidate in cleared:
        at_place.setdefault(candidate.location, []).append(candidate.key)
    # The two diversity rules measure in different spaces, so the gap is written
    # under the column it was measured in and never under a shared name: the sheet
    # already knows both, and a caption saying `0.048` without saying in what is a
    # caption a reader can only misread.
    threshold = ceiling.TAU if state.diversity is None else state.diversity.tau
    column = "neutral" if getattr(state.diversity, "NAME", None) == "geometry" else "pixel_cloud"
    out = {
        key: {
            "picture": pictures.get(found["too_close_to"]),
            column: found["distance"],
            "rule": f"{found['rule']}: under {threshold} of a seated picture, "
            f"in the {column} metric",
        }
        for key, found in state.refused_for.items()
    }
    for row in preselection.get("refusals") or []:
        lost = {
            "picture": row["lost_to_picture"],
            "neutral": row["distance"],
            "rule": f"the same place: under {preselection['radius']} in the neutral descriptor",
        }
        for key in at_place.get(row["location"], ()):
            out[key] = lost
    return out


def _rank_of(row: dict) -> float:
    """The value the leg's own sort key gave one seat.

    `rank` where the pass carried one and `p_ge4` where it did not, which is the
    same number under the incumbent key and the right one under any other.
    """
    held = row.get("rank")
    return float(row.get("p_ge4") or 0.0) if held is None else float(held)


# --------------------------------------------------------------------------- #
# Where it lands.
# --------------------------------------------------------------------------- #
def solve_dir(name: str) -> Path:
    return under("curation", UNIT, str(name))


def write_record(name: str, record: dict, over: bool = False) -> Path:
    """One solve's own record, under `name`. **A name is not written over twice.**

    `over=True` is a caller saying it means to replace its own record, and there
    is one: `curate solve run` writes before the release leg and again after it,
    so the seats carry their rendered pictures. Every other caller is recording a
    decision, and a decision written over is a decision lost with nothing raised.

    The fault this refuses cost a real one. `20260902T161757Z` and
    `20260902T164622Z` both named `solve/tentative_n1000`, and the second run
    overwrote the first's `config`, `shortfalls` and `diversity_refusals` — the
    rows, the manifest and the page survived, being stamped, so nothing looked
    broken. The stamped default that `record` has taken since closes the common
    path; this closes the one a caller can still reach with `--solve-name`.

    Same rule and same words as [`tentative.write`], deliberately: the two halves
    of a record are written by two functions and a reader should not have to learn
    which of them protects what.
    """
    path = solve_dir(name) / "solve.json"
    if path.is_file() and not over:
        raise SolveRefused(
            f"{tracked_name(path)} is already a solve record. A name is written once and "
            f"never over: what a second pass under one name destroys is the first pass's "
            f"config, its shortfalls and its refusals, and the gallery that names it goes "
            f"on resolving. Give --solve-name a name of its own, or leave it unsaid and "
            f"take the stamped default."
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8", newline="\n")
    return path


def read_record(name: str) -> dict:
    path = solve_dir(name) / "solve.json"
    if not path.is_file():
        raise SolveRefused(f"no record at {path}")
    return json.loads(path.read_text(encoding="utf-8"))


# --------------------------------------------------------------------------- #
# What a gallery ships.
# --------------------------------------------------------------------------- #
def release_regime():
    """What the seats are rendered at. [`release.RELEASE_REGIME`] and not a second
    opinion about it: every leg that ships a wallpaper ships the same pixels, and
    the whole claim of this module is that only the *choosing* changed."""
    from fractal_wallpapers.curation import release

    return release.RELEASE_REGIME


def render_seats(
    name: str,
    record: dict,
    workers: int | None = None,
    regime=None,
    where: Path | None = None,
    timeout: float | None = ROW_BACKSTOP,
    log=print,
) -> dict:
    """Render every seat at release geometry. Mutates `record`.

    Two facts land on each seat and for the same reasons a pass's release leg
    records them: the **geometry**, because the default has moved once already and
    a sheet that captioned every picture with today's default would relabel every
    wallpaper an earlier gallery made; and the autolevel stamp is the *release
    render's own*, never the candidate's, because they are two renders and showing
    one under the other's caption is how a page says something false with every
    field on it true.

    No re-score. The release picture is the same recipe as the candidate the
    decision was taken on, at another size, and the judge's floors were fit on
    640x360 candidate renders. **Nothing here applies a bar of any kind**: every
    seat the leg chose is rendered and every render that succeeds is released.

    `workers` is [`release.DEFAULT_WORKERS`] unless a caller says otherwise — the
    machine's three-at-below-normal render pool, read from the module that owns it.

    `timeout` is [`ROW_BACKSTOP`], stamped onto every task so the **worker**
    imposes it. There is no gate: no row is ever declined, so the leg runs to
    completion.
    """
    from fractal_wallpapers.curation import release

    regime = release_regime() if regime is None else regime
    workers = release.DEFAULT_WORKERS if workers is None else int(workers)
    wanted = {str(seat["key"]) for seat in record["seated"]}
    # A keyed lookup and not a read: this needs the recipes behind a few hundred
    # seats, and reading the whole ledger for them held every other row in memory
    # for the length of a release render pass.
    rows = candidate_ledger.by_key(wanted)
    missing = wanted - set(rows)
    if missing:
        raise SolveRefused(
            f"{len(missing)} seat(s) name a recipe the ledger does not hold — "
            f"{sorted(missing)[:3]}. A seat cannot be rendered without its recipe."
        )
    where = (solve_dir(name) / "release") if where is None else Path(where)
    where.mkdir(parents=True, exist_ok=True)
    stamps = where / "autolevel_stamps.jsonl"
    # The levelling each seat inherits, read in one grouped pass over the legs
    # that made them rather than a file open per seat. A seat missing from this
    # is a seat whose leg wrote no curve down — `acted_unrecoverable`, and it
    # renders deciding for itself, which is what every seat did before this.
    borrowed = stamps_module.for_release(
        rows, backfill.read(), regime=recipes.CANDIDATE_REGIME.spelled, store="sequence"
    )
    log(f"[solve] {len(borrowed)}/{len(rows)} seat(s) inherit a levelling curve")
    tasks, done, reused = [], {}, []
    for seat in record["seated"]:
        row = rows[seat["key"]]
        recipe = row["recipe"]
        picture = where / f"{seat['key']}.png"
        if _already(picture, regime, log):
            done[seat["key"]] = picture
            reused.append(seat["key"])
            continue
        tasks.append(
            release.task_for(
                id=seat["key"],
                row=recipe,
                mode=recipe["mode"],
                colormap=recipe["colormap"],
                mode_params=recipe.get("mode_params"),
                # Both off the row and neither dropped. A seat whose recipe names
                # a `log` field or an authored palette — `label_migration merge`
                # put 3,015 such rows into the pool on 2026-09-08 — released as
                # the *plain* picture under its own name until this was passed.
                curve=recipe.get("curve"),
                palette=recipe.get("palette"),
                autolevel=borrowed.get(seat["key"]),
                output=picture,
                geometry={**regime.geometry(), "maxiter": int(recipe["maxiter"])},
                timeout=None if timeout is None else float(timeout),
            )
        )
    log(f"[solve] {len(tasks)} seat(s) to render at {regime.spelled}, {len(reused)} already there")
    outcomes = {"rendered": 0, "failed": 0}
    written: dict = {}
    timings: list = []

    def sink(task, result):
        outcomes["rendered" if result.ok else "failed"] += 1
        if result.ok:
            done[task.id] = Path(result.info["picture"])
        else:
            log(f"[solve] {task.id} failed at release size: {result.error}")
        timings.append(
            {
                "key": task.id,
                "seconds": round(result.seconds, 2),
                "ok": result.ok,
                "mode": task.mode,
                "maxiter": int(task.geometry["maxiter"]),
            }
        )
        if result.stamp is not None:
            written[task.id] = result.stamp
            with stamps.open("a", encoding="utf-8", newline="\n") as handle:
                handle.write(
                    json.dumps({"id": task.id, "autolevel": result.stamp}, ensure_ascii=False)
                    + "\n"
                )

    started = time.monotonic()
    leg = release.run_pass(tasks, workers, sink, log, leg=None)
    seconds = time.monotonic() - started
    stamped = _stamps(stamps)
    for seat in record["seated"]:
        key = seat["key"]
        seat["release_picture"] = tracked_name(done[key]) if key in done else None
        seat["release_autolevel"] = written.get(key, stamped.get(key))
        seat["release_geometry"] = regime.geometry() if key in done else None
    priced = [row["seconds"] for row in timings if row["ok"]]
    record["render"] = {
        "regime": regime.spelled,
        "geometry": regime.geometry(),
        "where": tracked_name(where),
        "workers": int(workers),
        "row_backstop_seconds": None if timeout is None else float(timeout),
        "killed": leg.get("killed", 0),
        "no_bar": "nothing in this leg re-scores and nothing in it refuses: every seat the "
        "leg chose is rendered, and a floor at shipping geometry does not exist",
        "planned": len(tasks) + len(reused),
        "reused": len(reused),
        "made": outcomes["rendered"],
        "failed": outcomes["failed"],
        "not_started": len(leg.get("not_started", [])),
        "seconds": round(seconds, 1),
        "seconds_per_render": round(seconds / max(1, outcomes["rendered"]), 1),
        "row_seconds": {
            "min": round(min(priced), 2) if priced else None,
            "median": round(sorted(priced)[len(priced) // 2], 2) if priced else None,
            "max": round(max(priced), 2) if priced else None,
        },
        "timings": sorted(timings, key=lambda row: -row["seconds"]),
    }
    return record["render"]


def _already(picture: Path, regime, log=print) -> bool:
    """Whether a picture on disk may be carried across as this regime's.

    Presence stopped being the whole test the day the regime became a parameter,
    so the frame is read off the file.
    """
    if not Path(picture).is_file():
        return False
    from PIL import Image

    try:
        with Image.open(picture) as opened:
            size = opened.size
    except Exception as failure:  # noqa: BLE001 - unreadable is a re-render, not a crash
        log(f"[solve] {Path(picture).name} will not open ({failure!r}); making it again")
        return False
    return tuple(size) == tuple(regime.resolution)


def _stamps(path: Path) -> dict:
    if not path.is_file():
        return {}
    out = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            out[str(row["id"])] = row.get("autolevel")
    return out


def autolevel_rate(record: dict) -> dict:
    """The release leg's autolevel act rate **with its denominator**.

    Three numbers and not one, because the operator has three outcomes and a bare
    percentage hides two of them. A seat gets a stamp when the operator was asked;
    `acted` is the subset where the curve was not the identity. A seat with no
    stamp at all was **never asked** — its mode is a direct-trap kind, which
    [`autolevel.applies_to`] answers no for at the one place that decides — and it
    belongs in neither the numerator nor the denominator.
    """
    seated = record.get("seated") or []
    stamped = [row for row in seated if row.get("release_autolevel")]
    acted = [row for row in stamped if (row.get("release_autolevel") or {}).get("acted")]
    return {
        "seats": len(seated),
        "asked": len(stamped),
        "acted": len(acted),
        "rate": None if not stamped else round(len(acted) / len(stamped), 4),
        "not_asked": len(seated) - len(stamped),
        "denominator": "the seats the operator was ASKED about — a stamp on the release "
        "render. A seat whose mode is a direct-trap kind is never asked and is in "
        "neither half",
    }


# --------------------------------------------------------------------------- #
# The contact sheet.
# --------------------------------------------------------------------------- #
def contact_sheet(name: str, record: dict, rejected=None, output=None) -> Path:
    """The seated, and a sample of the refused with the rule that refused each.

    Both halves, because a gallery on its own says only what the rules liked. A
    refusal captioned with the rule that made it is the thing a person can
    disagree with — and here the captions are the *product*, because a column of
    `cell_allowance` and a column of `location` are two different instructions to
    whatever makes candidates next.
    """
    import html

    from fractal_wallpapers.curation import sheet as sheet_module

    output = solve_dir(name) / "contact_sheet.html" if output is None else Path(output)
    config = record["config"]
    shortfalls = record["shortfalls"]
    # Sorted by the leg's OWN key, best first, and never shuffled. A sheet in
    # seating order is in scarcity order for its first seats, which reads as a
    # quality claim it is not making; and a sheet sorted by `p_ge4` under a leg
    # that ranked on something else is a picture of a different walk.
    key_name = str(config.get("sort_key") or JUDGE_KEY)
    ranked_seats = sorted(
        record.get("seated") or [], key=lambda row: (-_rank_of(row), str(row.get("key")))
    )

    def frame(picture) -> str:
        # `rehome` answers None for a name with no artifacts component, and a
        # release picture written outside the tree is exactly that. Keep the name
        # the record carried rather than crashing on it.
        source = None if not picture else (rehome(picture) or Path(picture))
        return (
            f'<img src="{sheet_module.thumbnail(source)}" alt="">'
            if source is not None and source.is_file()
            else '<div class="missing">no picture on disk</div>'
        )

    def shown(row: dict) -> str:
        """The release render where the leg made one, the candidate otherwise.

        A sheet of a *released* gallery has to show the pictures that were
        released: the candidate is 640x360 through the unmodified map and the
        release render is the shipping geometry with the autolevel operator inside
        it, so the two are different pictures of one recipe.
        """
        return frame(row.get("release_picture") or row.get("picture"))

    def card(row: dict, caption: str, seat: bool = False) -> str:
        lost_to = row.get("lost_to") or {}
        body = shown(row)
        if lost_to.get("picture"):
            body = (
                f"<div class='pair'><div class='frame'>{body}</div>"
                f"<div class='frame'>{frame(lost_to['picture'])}</div></div>"
            )
        released = row.get("release_picture")
        geometry = row.get("release_geometry") or {}
        facts = [
            f"mode <b>{html.escape(str(row.get('mode')))}</b>",
            f"P(&ge;4) {row.get('p_ge4')} &middot; P(&ge;3) {row.get('p_ge3')}",
            f"cells {html.escape(', '.join(row.get('cells') or []) or 'none')}",
            f"group {html.escape(str(row.get('palette_group')))}",
            f"partition {html.escape(str(row.get('partition')))}",
        ]
        if row.get("rank_percentile") is not None:
            facts.append(
                f"pool percentile <b>{row['rank_percentile']}</b> &middot; leg "
                f"{html.escape(str(row.get('leg')))}"
            )
        if released:
            frame_at = "x".join(str(at) for at in (geometry.get("resolution") or []))
            facts.append(
                f"shown at <b>{html.escape(frame_at)}ss{geometry.get('supersample')}</b> "
                f"&middot; {sheet_module.autolevel_line(row.get('release_autolevel'))}"
            )
        elif seat:
            # Only a SEAT can be missing a release picture; a refused candidate was
            # never going to have one, and saying so on every refusal card would be
            # noise that reads as a fault.
            facts.append("shown as the <b>candidate</b> render: this seat has no release picture")
        if lost_to:
            gap = lost_to.get("pixel_cloud", lost_to.get("neutral"))
            facts.append(f"lost to the picture beside it at <b>{gap}</b>")
        return (
            "<figure>"
            + (body if lost_to.get("picture") else f"<div class='frame'>{body}</div>")
            + "<figcaption>"
            f"<b>{html.escape(caption)}</b><ul>"
            + "".join(f"<li>{fact}</li>" for fact in facts)
            + "</ul></figcaption></figure>"
        )

    objective = record.get("objective") or {}
    final = objective.get("final") or {}
    swaps = record.get("swaps") or {}
    lines = [
        "<!doctype html><meta charset='utf-8'>",
        f"<title>solve {html.escape(name)}</title>",
        f"<style>{sheet_module.STYLE}"
        ".pair { display: grid; gap: .4rem; grid-template-columns: 1fr 1fr; }"
        "</style>",
        f"<h1>solve {html.escape(name)}</h1>",
        f"<p class='lede'>{record['filled']} of {config['n']} seat(s) filled from "
        f"{record['population'].get('in_the_view', 0):,} row(s) in the view over "
        f"{record['population'].get('locations_after_the_preselection', 0):,} locations that "
        f"clear their mode's bar and survive the neutral pre-selection. "
        f"{shortfalls['modes']['represented']} of {shortfalls['modes']['of']} modes "
        f"represented, against a floor of {shortfalls['modes']['floor']}"
        f"{'' if shortfalls['modes']['floor'] is not None else ' set per mode'}. "
        f"Sorted on <b>{html.escape(key_name)}</b>, palette-group cap "
        f"<b>{config['ceiling']['group_cap']}</b> "
        f"({html.escape(str(config['ceiling'].get('group_cap_rule', 'identity')))}). "
        f"Objective: worst <b>{final.get('worst')}</b>, shortfall "
        f"<b>{final.get('shortfall')}</b>, sum <b>{final.get('sum')}</b> after "
        f"<b>{swaps.get('swaps', 0)}</b> swap(s). Anytime: nothing here is optimal and a "
        "shortfall is not infeasibility.</p>",
        f"<h2>Seated ({record['filled']}), best first by <code>{html.escape(key_name)}</code></h2>",
        "<div class='grid'>"
        + "".join(
            card(row, f"{at}. {key_name} {_rank_of(row):.4f} — {row['seated_for']}", seat=True)
            for at, row in enumerate(ranked_seats, start=1)
        )
        + "</div>",
    ]
    for why, sample in sorted((rejected or {}).items()):
        if not sample:
            continue
        lines += [
            f"<h2>Refused by <code>{html.escape(why)}</code> ({len(sample)} shown)</h2>",
            "<div class='grid'>" + "".join(card(row, why) for row in sample) + "</div>",
        ]
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return output


__all__ = [
    "BELOW_BAR",
    "GONE",
    "SEATED",
    "BOTTOM_QUARTILE",
    "DEFAULT_FINE_BAR",
    "THEMED_BAR_FLOOR",
    "THEMED_BAR_MULTIPLE",
    "BAR_FROM",
    "RENDER_LEG",
    "SHORT_FILL_SHARE",
    "BAR_FROM_FLOOR_BELOW",
    "BAR_FROM_FLOOR_UNREACHABLE",
    "BAR_FROM_REACHABLE",
    "BAR_FROM_SHIPPED",
    "DEFAULT_GROUP_CAP",
    "DEFAULT_KEY",
    "JUDGE_KEY",
    "KEYS",
    "OFFERED_KEYS",
    "LEGS",
    "OBJECTIVE",
    "OUTSIDE_THE_VIEW",
    "CASCADE_KEY",
    "Q4_BAR",
    "cascade_order",
    "Q4_BASIS",
    "RANK_KEY",
    "RECORD_SPELLING",
    "ROW_BACKSTOP",
    "SAME_PLACE",
    "SCHEMA",
    "SCHEMA_NOTES",
    "SEATS_PER_MODE_FLOOR",
    "SHOWN",
    "SWAP_DROPS",
    "SWAP_PASSES",
    "UNIT",
    "UNSEATED",
    "Candidate",
    "Demand",
    "Gallery",
    "Objective",
    "SolveRefused",
    "FORCED_LIFT",
    "FineColumn",
    "at_fine_bar",
    "themed_fine_bar",
    "fine_column",
    "attribution",
    "autolevel_rate",
    "contact_sheet",
    "demands_for",
    "expand",
    "floor_rule",
    "floors_for",
    "improve",
    "leg_of",
    "mandates",
    "mode_floor",
    "picture_of",
    "pool",
    "ranking",
    "ordered_by",
    "ranking_for",
    "read_record",
    "empty_pool_notice",
    "explained",
    "rejection",
    "release_regime",
    "render_seats",
    "rule_for",
    "samples",
    "seed",
    "short_fill",
    "solve",
    "solve_dir",
    "strongest_clusters",
    "target_rule",
    "value_of",
    "within",
    "write_record",
]
