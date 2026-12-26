"""Reading every candidate the pool holds through today's finished-render judge.

A release row carries the scores the run that made it read, on the artifact that
was shipped that night. That is the right thing for a record to hold — it is what
the decision was actually taken on — and it is the wrong thing to *compare*
across runs, because two of this project's six runs were judged by a strange head
that has since been replaced. 125 rows sit on the retired three-class artifact:
they have no `P(≥4)` at all, and their `P(≥3)` is a point on a scale that no
longer exists.

So this pass reads every candidate picture again, through the head that is
shipped now, and writes what it finds into a **second** block on the row.

## The original scores are never touched

`scores` stays exactly as the run wrote it. It is that run's provenance, and a
pass that overwrote it would delete the only evidence of what the release path
decided on the night it decided. `scores_current` is the readable-today number,
it carries the sha of the artifact that produced it, and a reader that wants to
compare rows across runs reads that one.

## One judge reads every row, whatever its kind

The smooth and strange render heads became one judge on 2026-08-23, and
[`floors.SCORING_HEAD`] names it. The pass loads that one head once and reads the
whole pool through it. A row's kind still matters, because the floors and the
selection accounting are per kind, so `scores_current.head` stays the kind while
`judge` and `head_sha256` record the one scale every row was read on.

## The picture is the candidate render, at candidate geometry

`pictures/NNNN.jpg`, 640x360, the render the gate decision was taken on. Not the
release PNG: only 153 rows have one, and a floor read at one geometry and applied
at another is two different measurements wearing one number.

## The pool is ONE store now, and it was two until 2026-09-06

A run's candidates are release rows in the tracked store, and that is the whole
pool. It used to be two: the retired gallery passes' *attempts* lived in their own
untracked gate store with a tracked manifest, and one pass made more of them than
every run has made in total, so a re-score that read only the tracked store would
have left the larger half of the pool carrying a retired head's numbers. That
mattered because everything reading the pool as one population — the `below_floor`
sheet, [`curation.colors`], the palette coverage, [`below_bar`] — would then be
comparing a re-scored run row against a stale pass row on two different scales.
That is the failure this project has already made once, and it is the reason this
pass exists at all.

The gate store went with the passes on 2026-09-06 and the hazard went with it:
there is one store, so there is one scale. What survives of those passes is their
**winners**, which are release rows like any other and are re-scored here like any
other.

A row with **no score** is skipped rather than read: a failed render is a decision
with a reason and no number, and it has no picture to read either.
"""

from __future__ import annotations

import functools
import json
import time
from pathlib import Path

from fractal_wallpapers import paths
from fractal_wallpapers.curation import records
from fractal_wallpapers.labeling import store as label_store

#: The prose this module's records carry on their `*_is` / `*_are` fields, in
#: one place. The builder reads it at write time and the row still carries the
#: sentence WHOLE — nothing here is a pointer, and a record read years later off
#: the archive tier needs no checkout to resolve. Not versioned either. The
#: argument for both, and the reason not to re-propose the pointer, is at
#: `fractal_wallpapers/README.md`'s *A record's prose has one copy in the source
#: and a whole copy on every row*.
SCHEMA_NOTES: dict[str, str] = {
    "seconds_per_picture_is": "per ENGINE. Wall a picture is this over the concurrency",
}


#: The block a re-read writes. Named for what it is rather than for when it was
#: written: `scores` is the run's own reading and this is the live head's, and a
#: name like `scores_v2` would need a paragraph of history to place.
BLOCK = "scores_current"

#: Where a candidate's own render lives inside its run's directory.
PICTURES = "pictures"


class RescoreError(RuntimeError):
    """The pool cannot be read, or cannot be scored."""


def origin_of(row: dict, pool: dict | None = None) -> tuple[str, str]:
    """`(run, candidate)` of the ONE picture a pool row is about. THE identity.

    A pool row is not the same thing as a picture. A gallery pass records its own
    decision about a candidate an earlier run — or an earlier pass — made, under
    its own pass id and its own candidate id, and `source` names the row it
    decided over. Two rows, two decisions, one render; this says which render.

    **The chain is followed all the way down**, which is why `pool` is threaded
    in. A pass over a pass makes it two links long — a gallery2 seat of a
    gallery1 seat of a run9 candidate is on record — and stopping at the first
    link resolves to `gallery1_run9_0008`, an id nothing ever made a picture of.
    Without `pool` the walk is one hop, which is what every caller before
    passes-over-passes needed. A row with no `source` at all is every row written
    before passes existed, and its candidate is its own.
    """
    seen: set[str] = set()
    while True:
        source = row.get("source") or {}
        key = str(source.get("key") or "")
        nxt = (pool or {}).get(key)
        if nxt is None or key in seen:
            break
        seen.add(key)
        row = nxt
    source = row.get("source") or {}
    return (
        str(source.get("run") or row["run"]),
        str(source.get("candidate") or row["candidate"]),
    )


def picture_of(row: dict, pool: dict | None = None):
    """The candidate render one release row was decided on.

    Off the run and the candidate id rather than off `row["picture"]`, which is
    the release PNG on a released row, the candidate JPEG on a passed-over one
    and `None` on a killed one. One geometry for every row or the readings are
    not comparable.

    Which run and which candidate is [`origin_of`], because the question "whose
    picture is this" is asked in two places now — here, and by the gallery pass
    deduping its pool — and two answers to it is the bug that put ninety pictures
    in one pass's pool twice.
    """
    run, candidate = origin_of(row, pool)
    # The whole name through the tiers, not a resolved run directory plus a file:
    # a pool picture is answered per file, from its archive mirror once its hot
    # copy is gone (`paths`' *The one name finer than a top-level name*).
    return paths.under("curation", "runs", str(run), PICTURES, f"{candidate}.jpg")


@functools.cache
def _heads_at(root: str, run: str) -> tuple[tuple[str, str], ...]:
    """The cached read. Keyed on the record ROOT as well as the run.

    [`records.use`] repoints the root — the isolated-pool fixtures do it on every
    test — and a cache keyed on the run name alone would answer a temporary
    directory's question with the checkout's record, or the other way round, for
    the rest of the process.
    """
    import json

    for path in (
        Path(root) / "runs" / f"{run}.json",
        Path(root) / "gallery" / run / "pass.json",
    ):
        if not path.is_file():
            continue
        heads = json.loads(path.read_text(encoding="utf-8")).get("config", {}).get("heads") or {}
        return tuple(sorted((str(head), str(stamp)) for head, stamp in heads.items()))
    return ()


def scoring_artifact(run: str) -> dict:
    """Which artifact each head actually was on the night this run was made.

    Off the run's own summary and not off the row. A row carries
    `advisory.head_sha256` or `bar.head_sha256`, and on a gated head the second
    of those is the artifact the *bar* was measured against rather than the one
    that scored the row — `floors.release_cut` says so deliberately. Reading bar
    provenance as score provenance is how a scale shift goes unnoticed.

    **A gallery pass is asked for the same way a run is.** Its summary is not in
    `runs/` — a pass books no clock and is filed under its own name — so both
    places are tried. Without that, every pass row's provenance read as absent,
    which is a different wrong answer from the one this function was written to
    prevent and just as quiet.

    Cached, because [`artifact_of`] asks it once per pool row and the pool is
    sixteen thousand of them: a file read per row is the difference between a
    census that runs and one nobody waits for.
    """
    return dict(_heads_at(str(records.root()), str(run)))


def _same_artifact(one, other) -> bool:
    """Whether two stamps name the same shipped artifact, one possibly abbreviated.

    A run record abbreviates to sixteen hex characters (`run.head_stamps`) and a
    floor carries all sixty-four, so the two spellings of one artifact are never
    equal as strings. Sixteen hex is sixty-four bits, which names one of the four
    render artifacts this project has ever shipped with room to spare; what it
    must not do is silently match a *prefix of nothing*, so an empty stamp on
    either side is not a match rather than being a match with everything.
    """
    if not one or not other:
        return False
    shorter, longer = sorted((str(one), str(other)), key=len)
    return longer.startswith(shorter)


def artifact_of(row: dict) -> str | None:
    """Which artifact the reading [`records.live_reading`] returns was read on.

    THE question a reader has to ask before it compares a row against a cut, and
    the reason it is a function: the answer is in two different places depending
    on the row, and neither place is `scores`.

    * A row carrying [`BLOCK`] was re-read, and that block **says** which artifact
      it was re-read on. Nothing else needs consulting.
    * A row without one has never been re-read, and its `scores` block is what the
      run or pass that made it read on the night it ran. So the answer is that
      run's own record of which artifact its judge was.

    `None` where neither says — a row whose run left no summary, or whose summary
    records the head as unshipped. That is not the same as *stale*, and a caller
    must not treat it as either qualifying or refusing: it is a row nothing can
    place, and the census counts those apart.
    """
    from fractal_wallpapers.curation import floors

    current = row.get(BLOCK) or {}
    stamp = current.get("head_sha256")
    if stamp:
        return str(stamp)
    heads = scoring_artifact(str(row.get("run")))
    # The kind first, then the one judge. Both spellings are in the history: the
    # runs recorded a stamp per KIND, and since the two judges became one on
    # 2026-08-23 a pass records `render` alone.
    named = heads.get(records.kind_of(row)) or heads.get(floors.SCORING_HEAD)
    if not named or str(named).startswith("unshipped:"):
        return None
    return str(named)


def reading_on(row: dict, stamp: str) -> dict | None:
    """The row's comparable reading **if** it stands on `stamp`, else `None`.

    The qualification every floor-referenced population wants, in one place. It
    asks about the artifact and never about which *block* the number is in: the
    two are independent, and a reader that qualified on the block instead was
    blind to two thirds of the pool — gallery3's and gallery4's attempt rows carry
    no [`BLOCK`] on disk, because the gallery pass copies it onto release rows
    only, and were nonetheless judged by the artifact that is shipped now.
    """
    if not _same_artifact(artifact_of(row), stamp):
        return None
    return records.live_reading(row)


#: The subtree one pool re-render leg owns: its dumped fields and its record.
#: Its **own**, beside the ledger leg's rather than inside it — the two legs can
#: be asked for on the same day, and one field directory shared between them is
#: two legs racing to write one dump.
RE_RENDER_UNIT = "pool_re_render"


def pool_rows() -> list[dict]:
    """Every scored row of the pool, out of the one store it lives in.

    The population this module is about, in one place: the tracked release store,
    which is all of it since the gate store was retired. A row with **no score** is
    not in it — a failed render is a decision with a reason and no number, and it
    has no picture to read either.
    """
    return [
        row
        for row in records.read_decisions(records.RELEASE)
        if (row.get("scores") or {}).get("p_ge3") is not None
    ]


def absent_pictures(rows: list[dict] | None = None) -> list[tuple[Path, dict]]:
    """Every candidate render the pool names and the disk does not have, **once each**.

    `(picture, the row that says how to make it)`. Once each because a pool row
    is not a picture: a pass's attempt at an earlier run's candidate is a second
    row about one render, and 3,546 such rows named 3,484 renders the first time
    this was asked. Rendering per row would pay for sixty-two pictures twice and
    would put two workers on one path.

    The row handed back is the picture's **own** row where the pool holds it —
    the one whose `(run, candidate)` is the origin [`origin_of`] resolves to —
    and the naming row otherwise. The same recipe either way, because a pass
    copies the join it decided over; asserted rather than assumed by
    [`re_render`], which refuses any row not reproducing the key it would
    render under.
    """
    stored = pool_rows() if rows is None else list(rows)
    pool = {row["key"]: row for row in stored}
    owners = {origin_of(row, pool): row for row in stored}
    wanted: dict[str, dict] = {}
    for row in stored:
        picture = picture_of(row, pool)
        if picture.is_file() or str(picture) in wanted:
            continue
        wanted[str(picture)] = owners.get(origin_of(row, pool), row)
    return [(Path(where), row) for where, row in wanted.items()]


def _palette_knobs(mirror: bool) -> dict:
    """The six palette knobs the candidate path spends, through their one owner."""
    from fractal_wallpapers.labeling import finished

    return finished.recipe(mirror=mirror)


def re_render(
    limit: int | None = None,
    workers: int | None = None,
    share_fields: bool = True,
    log=print,
) -> dict:
    """Put back every pool candidate render that is not on disk. Writes no row.

    The pool's half of the ledger's second invariant: **the picture stays
    re-renderable from the row alone**. [`recipes.of_decision`] is the adapter —
    a release row and a gate row both come through it — and `Recipe.row` is the
    engine spec, so a decision this project has on record can always have its
    pixels put back.

    **The same pixels, not similar ones.** Every row is checked before it is
    rendered: the recipe the *render path* would derive — the palette knobs from
    the live cyclic set, the autolevel stamp from the shipped band, the geometry
    from [`recipes.CANDIDATE_REGIME`] — is digested, and the row is rendered only
    if that digest is the digest of the row's own stored join. A row whose stored
    recipe and the live checkout disagree would otherwise get *different* pixels
    under a name every reading in the pool was taken on. Those are recorded and
    skipped, never worked around.

    Nothing here writes a row, a reading or a manifest. The pictures are the only
    thing that moves, which is what makes this safe to run beside anything except
    another leg driving the same three engines.
    """
    import shutil
    from concurrent.futures import ProcessPoolExecutor

    from fractal_wallpapers.curation import candidate_ledger, colorize, recipes
    from fractal_wallpapers.palettes import groups as groups_module

    started = time.time()
    if workers is None:
        workers = candidate_ledger.RE_RENDER_WORKERS
    wanted = absent_pictures()
    log(f"[pool re-render] {len(wanted):,} candidate render(s) the pool names are not on disk")

    # ---- the guard, before any engine runs ---------------------------------- #
    cyclic = colorize.cyclic()
    band = colorize.band()
    table = groups_module.member_groups()
    jobs = []
    refused = []
    for picture, row in wanted:
        recipe = row.get("recipe") or {}
        mode, colormap = str(recipe.get("mode") or ""), str(recipe.get("colormap") or "")
        try:
            stored = recipes.of_decision(row, table)
            again = recipes.key_of(
                recipes.Recipe(
                    family=stored.family,
                    viewport=stored.viewport,
                    maxiter=stored.maxiter,
                    regime=recipes.CANDIDATE_REGIME,
                    mode=mode,
                    mode_params={},
                    curve=colorize.CURVE,
                    colormap=colormap,
                    palette=_palette_knobs(colormap not in cyclic),
                    autolevel=recipes.live_stamp(mode, band),
                    palette_group=groups_module.group_of(colormap, table),
                )
            )
        except Exception as failure:  # noqa: BLE001 — a row that will not reproduce is a fact
            refused.append({"key": str(row["key"]), "why": repr(failure)[:160]})
            continue
        mine = recipes.key_of(stored)
        if again != mine:
            refused.append(
                {"key": str(row["key"]), "names": mine, "the_render_path_would_make": again}
            )
            continue
        jobs.append(
            {
                "key": str(row["key"]),
                "picture": str(picture),
                "recipe": {
                    "family": stored.family,
                    "viewport": stored.viewport,
                    "maxiter": stored.maxiter,
                    "mode": mode,
                    "mode_params": stored.mode_params,
                    "curve": stored.curve,
                    "colormap": colormap,
                    "palette": stored.palette,
                },
                "pair": (str((row.get("location") or {}).get("key")), mode),
            }
        )
    log(f"[pool re-render] {len(jobs):,} reproduce their own recipe; {len(refused):,} refused")

    # ---- one task per (location, mode) -------------------------------------- #
    fields = paths.under("curation", RE_RENDER_UNIT) / "fields"
    if share_fields:
        fields.mkdir(parents=True, exist_ok=True)
    grouped: dict = {}
    for job in jobs:
        grouped.setdefault(job["pair"], []).append(job)
    if limit is not None:
        # **Whole pairs**, for the ledger leg's reason: a dumped field pays for
        # itself only across the maps that follow it, so a pilot sliced in row
        # order pays every dump, amortises none, and prices a leg nobody runs.
        held: dict = {}
        taken = 0
        for pair, rows_of in grouped.items():
            if taken >= int(limit):
                break
            held[pair] = rows_of
            taken += len(rows_of)
        grouped = held
        jobs = [job for rows_of in grouped.values() for job in rows_of]
        log(f"[pool re-render] limited to {len(jobs):,} over {len(grouped):,} whole pair(s)")
    payloads = [
        {"fields": str(fields) if share_fields else None, "rows": held} for held in grouped.values()
    ]
    log(
        f"[pool re-render] {len(payloads):,} (location, mode) pair(s) over {int(workers)} "
        f"worker(s); {len(jobs) / max(1, len(payloads)):.2f} picture(s) a pair"
    )

    made = 0
    failed = 0
    why: list = []
    engine_seconds = 0.0
    with ProcessPoolExecutor(max_workers=int(workers)) as pool:
        for done, out in enumerate(pool.map(candidate_ledger.render_pair, payloads), start=1):
            made += out["made"]
            failed += out["failed"]
            engine_seconds += out["seconds"]
            why += out["why"][: max(0, 20 - len(why))]
            if done % 100 == 0 or done == len(payloads):
                wall = time.time() - started
                rate = made / max(1e-9, wall)
                left = (len(jobs) - made) / max(1e-9, rate)
                log(
                    f"[pool re-render] {made:,} of {len(jobs):,} made in {wall / 60:.1f} min "
                    f"({rate:.1f}/s, ~{left / 60:.0f} min left), {failed:,} failed"
                )

    if share_fields:
        shutil.rmtree(fields, ignore_errors=True)
    wall = time.time() - started
    record = {
        "schema": records.SCHEMA,
        "taken_at": label_store.now(),
        "share_fields": bool(share_fields),
        "named_but_absent": len(wanted),
        "reproduce_their_own_recipe": len(jobs) if limit is None else None,
        "refused": refused[:20],
        "refused_count": len(refused),
        "asked": len(jobs),
        "made": made,
        "failed": failed,
        "why": why,
        "pairs": len(payloads),
        "workers": int(workers),
        "wall_seconds": round(wall, 1),
        "engine_seconds": round(engine_seconds, 1),
        "seconds_per_picture": round(engine_seconds / max(1, made), 4),
        "seconds_per_picture_is": SCHEMA_NOTES["seconds_per_picture_is"],
        "concurrency": round(engine_seconds / max(1e-9, wall), 2),
    }
    path = paths.under("curation", RE_RENDER_UNIT) / "re_render.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8", newline="\n")
    log(f"[pool re-render] {made:,} made, {failed:,} failed in {wall / 60:.1f} min")
    return record


def run(device: str = "auto", log=print) -> dict:
    """Read the whole pool through the live heads and write `scores_current`.

    Idempotent: a second pass over an unchanged pool through unchanged heads
    writes the same bytes.
    """
    from fractal_wallpapers.curation import floors
    from fractal_wallpapers.models import render_train, scoring, ship, train

    rows = pool_rows()
    if not rows:
        raise RescoreError("the pool holds no scored row, so there is nothing to read.")

    # A row's own `scores.head` is the name the run that made it wrote down, and
    # since the two per-kind judges became one that value names the KIND rather
    # than the judge. It is still required — the floors are per kind and the
    # selection accounting is per kind — but it no longer chooses a model.
    by_kind: dict[str, list[dict]] = {}
    for row in rows:
        kind = (row.get("scores") or {}).get("head")
        if not kind:
            raise RescoreError(
                f"release row {row['key']!r} names no kind, so nothing can say which floor "
                f"its reading would be measured against."
            )
        by_kind.setdefault(kind, []).append(row)

    pool = {row["key"]: row for row in rows}
    absent = [row["key"] for row in rows if not picture_of(row, pool).is_file()]
    if absent:
        raise RescoreError(
            f"{len(absent)} of the pool's {len(rows)} candidate renders are not on disk "
            f"(e.g. {absent[:3]}). The pool's pictures live under the regenerable tree — "
            f"check `storage status` before deciding they are gone."
        )

    # ONE judge, loaded once, reading everything. It used to be one model per
    # kind and the loop is kept only so the report can still say how much of the
    # pool is of each kind.
    judge = floors.SCORING_HEAD
    stamp = floors.live_stamp(judge)
    model, config, where = render_train.load_checkpoint(ship.shipped_path(judge), device)
    classes = int(config["classes"])

    read: dict[str, dict] = {}
    per_kind = {}
    for kind in sorted(by_kind):
        mine = by_kind[kind]
        log(f"[rescore] {len(mine)} {kind} candidate(s) through {judge} {stamp[:12]}")
        probabilities = train.score(
            model,
            [picture_of(row, pool) for row in mine],
            scoring.transform_of(config),
            where,
            classes,
            {"batch_size": 64},
        )
        for row, probability in zip(mine, probabilities, strict=True):
            # `head` stays the KIND, because every consumer of this block reads it
            # to pick a floor and a slot, and both of those are still per kind.
            # `judge` and `head_sha256` are the scale it was read on.
            readings = {
                f"p_ge{index + 2}": float(probability[index]) for index in range(classes - 1)
            }
            readings["rank_score"] = float(sum(probability))
            read[row["key"]] = block(kind, readings)
        per_kind[kind] = {"rows": len(mine), "judge": judge, "head_sha256": stamp}

    shift = _shift(rows, read)
    wrote = _write(rows, read, log)
    return {
        "schema": records.SCHEMA,
        "block": BLOCK,
        "pool_rows": len(rows),
        "judge": floors_scoring_head(),
        "kinds": per_kind,
        "shift": shift,
        "wrote": wrote,
    }


def block(head: str | None, readings: dict) -> dict:
    """One `scores_current` block, in the one shape every reader expects.

    Two places write this block. The re-score pass writes it for the whole pool,
    and the gallery pass writes it for its own attempts as it makes them —
    those were judged by the head that is shipped right now, so the two blocks
    are the same reading and re-deriving it would be a pass over the pool to
    discover something already known.

    Two writers of one record is how a field goes missing from half of it, and
    that is exactly what happened: the gallery pass's blocks carried no `judge`,
    so a reader that asked for it got a `KeyError` on the rows one pass had made
    and an answer on every other. The shape is declared here now, once, and both
    writers come through it.

    `head` is the KIND — every consumer reads it to pick a floor and a slot, and
    both are still per kind. `judge` and `head_sha256` are the SCALE it was read
    on, which is one judge for the whole pool.
    """
    out = {
        "head": head,
        "judge": floors_scoring_head(),
        "head_sha256": _live_stamp() if head else None,
    }
    for name in ("p_ge2", "p_ge3", "p_ge4", "rank_score"):
        out[name] = readings.get(name)
    return out


def _live_stamp() -> str:
    from fractal_wallpapers.curation import floors

    return floors.live_stamp(floors.SCORING_HEAD)


def floors_scoring_head() -> str:
    """The one judge the whole pool is read through. Named through `floors` so
    there is a single owner of which head a curation number lives on."""
    from fractal_wallpapers.curation import floors

    return floors.SCORING_HEAD


def _shift(rows: list[dict], read: dict) -> dict:
    """What the re-read did to rows the live head had already scored.

    On a row whose run was judged by the artifact that is shipped now, this pass
    is the same head over the same picture and the answer should be the number
    already on the row. Reported rather than asserted, because "should be
    identity" is a claim about the whole scoring path — the transform, the
    batching, the half-precision artifact — and the cheapest way to find out that
    something in it moved is to look.
    """
    stamps: dict[str, dict] = {}
    same: list[float] = []
    moved: dict[str, dict] = {}
    for row in rows:
        kind = row["scores"]["head"]
        stamps.setdefault(row["run"], scoring_artifact(row["run"]))
        was = str(stamps[row["run"]].get(kind) or "")
        now = read[row["key"]]["head_sha256"]
        before, after = row["scores"].get("p_ge3"), read[row["key"]]["p_ge3"]
        if was and now.startswith(was) and before is not None:
            same.append(abs(float(after) - float(before)))
        else:
            cell = moved.setdefault(f"{kind} {was or 'unrecorded'}", {"rows": 0, "gained_p_ge4": 0})
            cell["rows"] += 1
            cell["gained_p_ge4"] += int(
                row["scores"].get("p_ge4") is None and read[row["key"]].get("p_ge4") is not None
            )
    return {
        "already_current": {
            "rows": len(same),
            "identical": sum(1 for delta in same if delta == 0.0),
            "max_abs_delta": max(same) if same else None,
            "mean_abs_delta": (sum(same) / len(same)) if same else None,
        },
        "re_scaled": dict(sorted(moved.items())),
    }


def _write(rows: list[dict], read: dict, log) -> dict:
    """Put the block on every row and write it back to the store it came from.

    Through the store's own upsert, so the key order and the file layout stay the
    store's — and so a rejection block a person added survives, which `_carry`
    guarantees and a hand-rolled rewrite would not.

    **Still grouped by run**, because the upsert is per run file. It used to route
    by *stage* as well: a `gate` row was a retired gallery pass's attempt and went
    to that pass's own store, which had to have its manifest saved again in the
    same call. That store was retired on 2026-09-06, [`pool_rows`] no longer reads
    a gate row, and the branch went with it.
    """
    by_run: dict[str, list[dict]] = {}
    for row in rows:
        by_run.setdefault(str(row["run"]), []).append({**row, BLOCK: read[row["key"]]})
    out = {}
    for name in sorted(by_run):
        _, total, new = records.write_decisions(records.RELEASE, name, by_run[name])
        out[f"{name}/{records.RELEASE}"] = total
        log(f"[rescore] {name} {records.RELEASE}: {total} row(s) written, {new} new")
    return out


__all__ = [
    "BLOCK",
    "PICTURES",
    "RE_RENDER_UNIT",
    "RescoreError",
    "absent_pictures",
    "block",
    "origin_of",
    "picture_of",
    "pool_rows",
    "re_render",
    "run",
    "artifact_of",
    "reading_on",
    "scoring_artifact",
]
