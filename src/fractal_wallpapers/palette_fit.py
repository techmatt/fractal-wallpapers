"""Draw a mode in a target picture's colours, through to scored drafts (`style fit`).

The driver of `data/styles/PALETTES.md`'s **A mode in a target picture's colours** recipe,
one command per mode and target, every step `colour_match.py`'s:

1. **Plan** `count` locations (seeded, the seed recorded per row): a published record's
   seats and, at `KEEP_SHARE`, a seat beside one of the mode's own keeps (`nudged`: off
   its frame, never on it). A location is never one already used: `same_place` against
   every row of the `--avoid` files (any JSONL whose rows are locations or carry one),
   the mode's keeps and the plan itself, a near twin counting as the same place. Each
   row's seed is drawn from `--seed` by hash, so neighbouring seeds give unrelated plans.
   Seats are weighed away from classic spirals (`spiral_weight`), a seat no record
   scores read by the spiral probe, and spiral-dominated ones capped (`SPIRAL_CAP`).
2. **The recipe**: a map; the target's tone (`/tone/median`, `/tone/p10`);
   `/tone/tint`; with `accents` every fixed `rgb` paint moved to the target's colour at
   its own lightness (`colour_match.recoloured_paints`). A target of two hues also gets
   its own colour by lightness per hue (`/tone/ramps`, `colour_match.tone_ramps`) and
   `/tone/chroma` at `CHROMA`: the tint then reads the target's ramps, not the map's (whose
   blends between stops are duller), and each sample's chroma is restored toward its
   hue's at its lightness after the layers combine, where 135's tint alone left the
   orange brown (item 136). The map is `MAPS`' choice: by
   default (`auto`) a target of two hues (`colour_match.hue_groups`: blue and orange)
   drawn by a mode whose own map has two (teal and orange) gets that map recoloured hue
   for hue (`colour_match.recoloured_map`) with `/tone/tint_hues` on, since one ramp by
   lightness would average the two hues to grey; every other pair gets `map_from_picture`
   (134's ramp, which scores closest). A one-hue mode in a two-hue target is split
   between the target's hues by the frame's own structure (`split_spec`, item 137).
   A target of many colours (`colour_match.colour_groups`: a neutral group, or more hues
   than two) is drawn in bands instead, each group's own ramp in a band of the frame's
   structure at the group's share (`banded`, `band_spec`; item 142). `cycle` (off by
   default; item 158) lays the target's colours along the escape bands instead, turn
   after turn through them (`cycled`): no patch per colour.
3. **Calibrate**: draft the first `calibrate` locations, correct the map once from them
   (`colour_match.corrected_map`), and draft every location in the corrected map. A
   target of many colours first tries each way of banding on the first `BAND_PROBE`
   places beside the recipe without bands and keeps the closest (`band_trials`). A mode
   whose calibration drafts mostly miss the target's dark end is re-aimed between its
   own tone and the target's first (`reaimed`).
4. **Score** each draft (`colour_match.match`, plus `group_presence` and, per hue group,
   `group_scores`: share, lightness and chroma at each lightness, and each of the
   target's eight colours' cover, `colour_match.colour_reads`) into `drafts.jsonl`; a
   draft (640x360 at the redraw's supersample, `STAGES`) passes when every group is
   `colour_match.vivid` and the colours it misses are under `colour_match.MISSING_SHARE`, and
   the sheets lay passing drafts best-first, then the rest. The spiral probe also reads
   each draft itself (`spiral_drafts`): one it calls a spiral is captioned and laid
   after its kind.

Everything lands in one folder: `plan.jsonl`, `maps/`, `recipe.json`, `drafts.jsonl`,
`draft/` and `sheets/`. `redraw` draws chosen ids at a larger stage from `recipe.json`,
so a pick can be redrawn at 2560x1440 from the folder alone. Nothing joins a palette
set: choosing by eye, and keeping, are a person's.

Three modules hold the parts that draw nothing in a target's colours: step 1 is
`palette_places.py` (its spiral readings `palette_spirals.py`), step 2 and the recipe's
later moves are `palette_recipe.py`.
"""

from __future__ import annotations

import concurrent.futures
import json
import math
import time
from pathlib import Path
from typing import Any

from fractal_wallpapers import jsonl
from fractal_wallpapers.palette_places import plan
from fractal_wallpapers.palette_recipe import (
    BAND_KINDS,
    REAIM_PROBE,
    REAIM_ROUNDS,
    SPLIT_AUTO,
    banded,
    cycled,
    dark_end,
    make_recipe,
    reaim_step,
    reaimed,
    resplit,
)
from fractal_wallpapers.palette_spirals import spiral_cut, spiral_drafts

#: Draw stages: resolution and supersample. Drafts and re-aims are read by the gates, so
#: they supersample as the picker's redraw does (item 143): at ss1 a thin vivid line or a
#: light end read whole that 1280 ss2 averages away (142's shadalu gold, 138's light ends).
STAGES = {
    "draft": ((640, 360), 2),
    "reaim": ((640, 360), 2),
    "redraw": ((1280, 720), 2),
    "final": ((2560, 1440), 3),
}
#: How many drafts the map correction reads.
CALIBRATE = 24
BAND_PROBE = 12
#: What one missing target colour (`colour_match.missing_colours`) costs a way of
#: banding, in colour-distance units (`band_value`).
MISSING_COST = 2.0
#: Threads per engine: the pool's three engines at two each hold six cores.
ENGINE_THREADS = 2
#: Per-render deadlines (seconds) by stage.
DEADLINES = {"draft": 240, "reaim": 240, "redraw": 1200, "final": 3600}


def band_value(drafts: list[dict[str, Any]]) -> float:
    """How well drafts read as their target, for choosing a way of banding: the mean of
    each draft's colour distance plus `MISSING_COST` for each target colour it misses."""
    ok = [r["match"] for r in drafts if r["status"] == "ok"]
    if not ok:
        return math.inf
    return sum(m["score"] + MISSING_COST * len(m.get("missing", [])) for m in ok) / len(ok)


def band_trials(
    folder: Path,
    rows: list[dict[str, Any]],
    recipe: dict[str, Any],
    first: list[dict[str, Any]],
    kinds: tuple[str, ...] = BAND_KINDS,
    tint: float | None = None,
    log=print,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """The recipe a target of many colours (`recipe["many"]`) is drawn in, and its drafts:
    each way of banding (`kinds`) drawn at the first `BAND_PROBE` places into its own
    `bands_<kind>/` stage and read by `band_value` beside the recipe without bands (its
    calibration drafts at the same places); the lowest wins, every reading recorded in
    `bands_tried`. The recipe and `first` as given for any other target."""
    if not recipe.get("many") or not kinds:
        return recipe, first
    ids = {r["id"] for r in rows[:BAND_PROBE]}
    tried = {"none": round(band_value([d for d in first if d["id"] in ids]), 2)}
    best, best_drafts = recipe, first
    for kind in kinds:
        trial = banded(recipe, kind, tint)
        drafts = draw(folder, rows[:BAND_PROBE], trial, f"bands_{kind}", log)
        tried[kind] = round(band_value(drafts), 2)
        if tried[kind] < min(v for k, v in tried.items() if k != kind):
            best, best_drafts = trial, drafts
    log(f"bands tried: {tried}")
    return {**best, "bands_tried": tried}, best_drafts


def _by_palette(output: Path, recipe: dict[str, Any], started: float, report) -> dict:
    """A drawing whose target picture is gone, scored by the saved palette its recipe names
    (`repalette.target_palette`: the re-palette pass's maps, 172) through
    `colour_match.colour_reads`; a target naming no saved palette fails the draw."""
    from fractal_wallpapers import colour_match, repalette

    entry = repalette.target_palette(recipe["target"])
    if entry is None:
        return {
            "status": "failed",
            "why": f"no target picture or saved palette: {recipe['target']}",
        }
    colours = repalette.target_colours(entry)
    cover, near = colour_match.colour_reads(output, colours)
    missing = colour_match.missing_colours(cover, colours, near)
    scored = {"palette": entry["target"], "cover_colours": cover, "near_colours": near}
    scored |= {"missing": missing, "lacking": colour_match.lacking(missing, colours)}
    return {
        "status": "ok",
        "passing": passing(scored),
        "picture": output.name,
        "seconds": round(time.perf_counter() - started, 1),
        "interior": report.get("interior_fraction"),
        "match": scored,
    }


def spec_at(
    recipe: dict[str, Any],
    row: dict[str, Any],
    output: Path,
    size: tuple[int, int],
    supersample: int,
    maps: Path,
) -> dict[str, Any]:
    """The engine spec of a plan row in `recipe` at a size, its map read from `maps`: the
    one place a recipe becomes a picture, so a draft, its redraw and a master
    (`target_finals.py`) differ in size alone."""
    from fractal_wallpapers import locations, styles

    record = locations.one_location(row["location"], row["id"], drawing=True)
    record["render"] = {
        **record["render"],
        "resolution": list(size),
        "supersample": supersample,
    }
    return styles.spec_of(
        record,
        styles.load(recipe["mode"]),
        output,
        colormap=recipe["colormap"],
        knobs=recipe.get("knobs") or None,
        folder=maps,
        sets=list(recipe["sets"].items()) or None,
    )


def draw_one(job: tuple) -> dict[str, Any]:
    """One location drawn at a stage in a recipe, scored against its target."""
    from fractal_wallpapers import colour_match, engine, locations, styles

    row, recipe, folder, stage = job
    # (a `bands_<kind>` trial is a draft, in a folder of its own)
    sized = "draft" if stage.startswith("bands_") else stage
    out_dir = folder / stage
    out_dir.mkdir(parents=True, exist_ok=True)
    output = out_dir / f"{row['id']}.png"
    started = time.perf_counter()
    base = {"id": row["id"], "stage": stage, "colormap": recipe["colormap"]}
    try:
        spec = spec_at(recipe, row, output, *STAGES[sized], folder / "maps")
        with engine.deadline(DEADLINES[sized]):
            report = engine.render_report(spec)
    except (RuntimeError, styles.StyleError, locations.LocationError) as refusal:
        return {**base, "status": "failed", "why": str(refusal)[-300:]}
    if recipe["target"] is None:  # (an alternate with no saved palette: drawn, unscored)
        seconds = round(time.perf_counter() - started, 1)
        drawn = {"status": "ok", "picture": output.name, "seconds": seconds}
        return {**base, **drawn, "interior": report.get("interior_fraction")}
    target = Path(recipe["target"])
    if not target.is_file():
        return {**base, **_by_palette(output, recipe, started, report)}
    scored = colour_match.match(output, target)
    scored["presence"] = colour_match.group_presence(output, target)
    scored["groups"] = colour_match.group_scores(output, target)
    scored["vivid"] = colour_match.vivid(scored["groups"])
    scored["ends"] = colour_match.ends(output, target)
    if recipe.get("colours"):
        cover, near = colour_match.colour_reads(output, recipe["colours"])
        scored["cover_colours"] = cover
        scored["near_colours"] = near
        scored["missing"] = colour_match.missing_colours(cover, recipe["colours"], near)
        scored["lacking"] = colour_match.lacking(scored["missing"], recipe["colours"])
    return {
        **base,
        "status": "ok",
        "passing": passing(scored),
        "picture": output.name,
        "seconds": round(time.perf_counter() - started, 1),
        "interior": report.get("interior_fraction"),
        "match": scored,
    }


def draw(
    folder: Path, rows: list[dict[str, Any]], recipe: dict[str, Any], stage: str, log=print
) -> list[dict[str, Any]]:
    """Draw `rows` at `stage` on the engine's pool, appending to `folder/<stage>s.jsonl`.
    Each engine gets `ENGINE_THREADS` threads (the pool's workers inherit the setting)
    unless the caller's environment caps them already."""
    import os

    from fractal_wallpapers import engine

    os.environ.setdefault(engine.THREADS_ENV, str(ENGINE_THREADS))
    jobs = [(row, recipe, folder, stage) for row in rows]
    results = []
    with concurrent.futures.ProcessPoolExecutor(engine.POOL_WORKERS) as pool:
        for n, result in enumerate(pool.map(draw_one, jobs), 1):
            jsonl.append(folder / f"{stage}s.jsonl", [result])
            results.append(result)
            m = result.get("match") or {}
            log(
                f"[{time.strftime('%I:%M:%S%p').lower()}] {n}/{len(jobs)} {result['id']} "
                f"{result['status']} score={m.get('score')} fs={m.get('foreign_share')} "
                f"presence={m.get('presence')} vivid={m.get('vivid')}"
            )
    return results


def reaim_search(
    folder: Path,
    rows: list[dict[str, Any]],
    recipe: dict[str, Any],
    document: dict[str, Any],
    first: list[dict[str, Any]],
    log=print,
) -> dict[str, Any]:
    """The recipe re-aimed (`reaimed`) at the step where the dark end reads 1: bisected
    over `REAIM_ROUNDS` small calibrations (`REAIM_PROBE` drafts each, the `reaim`
    stage), the geometric mean first; the recipe as given when no re-aim is due."""
    if reaimed(recipe, document, first) is None or dark_end(first) >= 1.0:
        return recipe  # (a median that already reaches the dark end needs no step)
    reads, lo, hi, step = {0.0: dark_end(first)}, 0.0, None, 1.0
    for _ in range(REAIM_ROUNDS):
        trial = reaimed(recipe, document, first, step)
        reads[step] = dark_end(draw(folder, rows[:REAIM_PROBE], trial, "reaim", log))
        if reads[step] < 1.0:
            lo = step
            if hi is None:
                break  # (even the geometric mean stays short of the target's dark)
        else:
            hi = step
        step = (lo + hi) / 2
    again = reaimed(recipe, document, first, reaim_step(reads))
    again["reaimed"]["reads"] = {str(s): round(d, 2) for s, d in sorted(reads.items())}
    return again


def corrected(folder: Path, recipe: dict[str, Any], drafts: list[dict[str, Any]], gain: float):
    """The recipe with its map corrected once from `drafts` (step 3)."""
    from fractal_wallpapers import colour_match

    maps = folder / "maps"
    source = json.loads((maps / f"{recipe['colormap']}.json").read_text(encoding="utf-8"))
    pictures = [folder / d["stage"] / d["picture"] for d in drafts if d["status"] == "ok"]
    name = f"{folder.name}_m1"
    document = colour_match.corrected_map(source, pictures, Path(recipe["target"]), name, gain)
    colour_match.write_map(document, maps)
    return {**recipe, "colormap": name, "corrected_from": len(pictures), "gain": gain}


def mean_scores(results: list[dict[str, Any]]) -> dict[str, float]:
    """`recipe.json`'s `scores`: means over the drafts drawn (`light` and `dark` are the
    mean ends, not `dark_end`'s median, and `vivid`, `ranged`, `passing` and `spiral` the
    share of drafts that read so)."""
    ok = [r["match"] for r in results if r["status"] == "ok"]
    if not ok:
        return {}
    out = {k: round(sum(m[k] for m in ok) / len(ok), 3) for k in ("score", "foreign_share")}
    out["presence_min"] = round(sum(min(m["presence"]) for m in ok) / len(ok), 2)
    out["chroma_min"] = round(sum(min(g["chroma"] for g in m["groups"]) for m in ok) / len(ok), 2)
    out["vivid"] = round(sum(m["vivid"] for m in ok) / len(ok), 2)
    ranged = [m["ends"] for m in ok if "ends" in m]
    if ranged:
        for end in ("light", "dark"):
            out[end] = round(sum(e[end] for e in ranged) / len(ranged), 2)
        out["ranged"] = round(sum(e["ranged"] for e in ranged) / len(ranged), 2)
    read = [m["spiral"] for m in ok if "spiral" in m]
    if read:
        cut = spiral_cut(results)
        out["spiral"] = round(sum(p >= cut for p in read) / len(read), 2)
    if all("missing" in m for m in ok):
        out["missing"] = round(sum(len(m["missing"]) for m in ok) / len(ok), 2)
    out["passing"] = round(sum(map(passing, ok)) / len(ok), 2)
    out["drafts"] = len(ok)
    return out


def passing(match: dict[str, Any]) -> bool:
    """A draft every gate passes: each hue vivid and present, both ends reached, and the
    target colours it misses under `colour_match.MISSING_SHARE` of the target (a draft
    scored before item 143, with no `lacking`, misses none)."""
    from fractal_wallpapers import colour_match

    if "lacking" in match:
        whole = match["lacking"] < colour_match.MISSING_SHARE
    else:
        whole = not match.get("missing")
    return bool(match.get("vivid", True) and match.get("ends", {}).get("ranged", True) and whole)


def sheets(folder: Path, results: list[dict[str, Any]], per_sheet: int = 24) -> list[Path]:
    """The drafts passing every gate (`passing`: `colour_match.vivid`, `ends` and the
    colours missed) best-first (by score), then the rest, `per_sheet` to a sheet, each
    captioned (`c` the least vivid group's chroma ratio, `DULL` a draft that fails it,
    `NO LIGHT` or `NO DARK` one missing an end, `-<hex>` a colour missed, `MISSING` their
    share at `colour_match.MISSING_SHARE` or more), a draft the spiral probe calls a spiral
    (`spiral_cut`) captioned `SPIRAL` and laid after the others of its kind."""
    from fractal_wallpapers import colour_match, style_sheet

    cut = spiral_cut(results)

    def spiral(r: dict[str, Any]) -> bool:
        return r["match"].get("spiral", 0.0) >= cut

    ok = sorted(
        (r for r in results if r["status"] == "ok"),
        key=lambda r: (not passing(r["match"]), spiral(r), r["match"]["score"]),
    )
    out = []
    for start in range(0, len(ok), per_sheet):
        chunk = ok[start : start + per_sheet]
        path = folder / "sheets" / f"sheet_{start // per_sheet:02d}.jpg"
        path.parent.mkdir(parents=True, exist_ok=True)
        names = [
            f"{r['id']} s{r['match']['score']:.0f} f{r['match']['foreign_share']:.2f}"
            + (f" p{min(r['match']['presence']):.2f}" if len(r["match"]["presence"]) > 1 else "")
            + (
                f" c{min(g['chroma'] for g in r['match']['groups']):.2f}"
                if "groups" in r["match"]
                else ""
            )
            + ("" if r["match"].get("vivid", True) else " DULL")
            + "".join(
                f" NO {end.upper()}"
                for end in ("light", "dark")
                if r["match"].get("ends", {}).get(end, 1.0) < colour_match.ENDS
            )
            + (" SPIRAL" if spiral(r) else "")
            + "".join(f" -{h}" for h in r["match"].get("missing", []))
            + (" MISSING" if r["match"].get("lacking", 0.0) >= colour_match.MISSING_SHARE else "")
            for r in chunk
        ]
        pictures = [folder / r["stage"] / r["picture"] for r in chunk]
        style_sheet.contact_sheet(pictures, path, columns=4, width=400, names=names)
        out.append(path)
    return out


def run(
    folder: Path,
    mode: str,
    target: Path,
    *,
    count: int,
    seed: int,
    avoid: list[Path],
    map_kind: str = "auto",
    accents: bool = True,
    tint: float | None = None,
    chroma: float | None = None,
    calibrate: int = CALIBRATE,
    gain: float = 0.6,
    extra_sets: dict[str, Any] | None = None,
    knobs: dict[str, float] | None = None,
    highlights: bool = True,
    split: str = "auto",
    spirals: bool = True,
    reaim: bool = True,
    bands: tuple[str, ...] = BAND_KINDS,
    cycle: bool = False,
    log=print,
) -> dict[str, Any]:
    """Steps 1 to 4 into `folder`; the finished recipe and the drafts' mean scores. A
    target of many colours tries each way of banding in `bands` (`band_trials`; none:
    the recipe without bands); `split` "none" turns bands off with the split. With
    `cycle` the target's colours ride the escape bands instead (`cycled`): no way of
    banding is tried and no split is added."""
    from fractal_wallpapers import styles

    folder.mkdir(parents=True, exist_ok=True)
    # A run's records are its own: an earlier run's in this folder are cleared (the plan,
    # kept, is how two runs share locations).
    for stale in ("drafts.jsonl", "calibration.jsonl", "reaims.jsonl"):
        (folder / stale).unlink(missing_ok=True)
    for stale in folder.glob("bands_*s.jsonl"):
        stale.unlink()
    for sheet in (folder / "sheets").glob("sheet_*.jpg"):
        sheet.unlink()
    rows = plan(folder, mode, count, seed, avoid, prefix=folder.name, spirals=spirals)
    recipe = make_recipe(
        folder,
        mode,
        target,
        map_kind=map_kind,
        accents=accents,
        tint=tint,
        chroma=chroma,
        extra_sets=extra_sets,
        knobs=knobs,
        highlights=highlights,
        split=split,
    )
    recipe["seed"] = seed
    for index, group in enumerate(recipe["colour_groups"]):
        name = "neutral" if group["neutral"] else f"hue {group['hue']:.0f}"
        log(
            f"colour group {index}: {name}, L {group['L']:.0f}, chroma "
            f"{group['chroma']:.0f}, {group['share']:.0%} of the target"
        )
    if cycle:
        recipe = cycled(recipe, tint)
    # A set or knob that names nothing refuses here, before any draft is drawn.
    spec_at(recipe, rows[0], folder / "check.png", *STAGES["draft"], folder / "maps")
    first = draw(folder, rows[:calibrate], {**recipe}, "draft", log) if calibrate else []
    uncorrected = mean_scores(first)
    if calibrate and not uncorrected:
        log("no calibration draft was drawn: the map stays uncorrected")
    elif calibrate:
        reading = first
        if split != "none" and not cycle:
            recipe, reading = band_trials(folder, rows, recipe, first, bands, tint, log)
        if reaim:
            recipe = reaim_search(folder, rows, recipe, styles.load(mode), reading, log)
        if split != "none" and not cycle:
            kind = SPLIT_AUTO if split == "auto" else split
            recipe = resplit(recipe, reading, kind) or recipe
        recipe = corrected(folder, recipe, reading, gain)
        # The calibration drafts are redrawn in the corrected map: move them aside.
        for result in first:
            if result["status"] == "ok":
                picture = folder / "draft" / result["picture"]
                picture.replace(picture.with_name(f"{picture.stem}_m0.png"))
    if calibrate:
        (folder / "drafts.jsonl").replace(folder / "calibration.jsonl")
    recipe["uncorrected"] = uncorrected
    (folder / "recipe.json").write_text(
        json.dumps(recipe, indent=1) + "\n", encoding="utf-8", newline="\n"
    )
    results = draw(folder, rows, recipe, "draft", log)
    spiral_drafts(folder, results)
    recipe["scores"] = mean_scores(results)
    (folder / "recipe.json").write_text(
        json.dumps(recipe, indent=1) + "\n", encoding="utf-8", newline="\n"
    )
    sheets(folder, results)
    return recipe


def redraw(folder: Path, ids: list[str], stage: str, log=print) -> list[dict[str, Any]]:
    """Draw chosen plan ids at `stage` from `folder/recipe.json`."""
    recipe = json.loads((folder / "recipe.json").read_text(encoding="utf-8"))
    plan_rows = {r["id"]: r for r in jsonl.read(folder / "plan.jsonl")}
    missing = [i for i in ids if i not in plan_rows]
    if missing:
        raise KeyError(f"not in the plan: {', '.join(missing)}")
    return draw(folder, [plan_rows[i] for i in ids], recipe, stage, log)
