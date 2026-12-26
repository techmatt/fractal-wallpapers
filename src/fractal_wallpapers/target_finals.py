"""Full-size masters of the target-palette picks (`style finals`).

A pick in a `target_palette_*` picker is a plan id in a `style fit` folder (its
`recipe.json`, `plan.jsonl` and `maps/`). Its master is that id drawn again from the
folder's own recipe, never re-fitted, at the accepted wallpapers' size (2560x1440) into
one flat folder,

    fractal-drive-sync/target-palette-finals/<mode>__<target>__<key>.png

(`picture_name`; a target's spaces read `_`), so the folder sorts by mode, beside its
render log (`renders.jsonl`), one row per master in the accepted wallpapers' row form
(`style_picker.log_row`) plus what the pick was and how it was drawn:

    {..., "target": "<TARGETS name>", "picker": "<picker>", "key": "<picker key>",
     "draft": "<plan id>", "plan": "<fit folder>/plan.jsonl", "knobs": {...},
     "sets": {...}, "colormap_file": "maps/<picture stem>/<map>.json", "match": {...},
     "spp": 9, "probe_seconds": 12.3, "estimate_seconds": 640}

**Samples per pixel** (Matt, 2026-12-11, item 157): ss3 (9 spp) is the ideal, and no
master takes more than about `BUDGET` of wall clock. Each pick is first drawn as a probe
(`PROBE`, 1280x720 at one sample), its seconds scaled by the samples a master draws and
by `PROBE_RATIO` into an estimate per supersample (`estimate`); the master is drawn at
the highest supersample whose estimate fits the budget, `SLACK` over it allowed (Matt,
item 159: the 20 minutes is approximate, ~10% over is fine) (`choose`). A master that still
runs past `OVERRUN` slack budgets is killed and drawn one supersample lower (the row's
`overran` and `overran_seconds`; its `wall_seconds` is the drawing kept); one at a single
sample draws to the fit's own bound, however long. A manifest row may fix its own
`supersample`, never stepped down.

The map is copied beside the master (`maps/<picture stem>/`), so a master redraws
without the fit folder. `target_ledger.drawn` reads these logs: a slot with a master is
drawn. (146 drew into `final-wallpapers/target-palettes/<mode>/`, one log per mode
folder; `logged` still reads that layout.)

The batch is a **manifest** (JSONL), one row per pick, `{"picker", "key", "mode",
"target", "folder", "id"}` (optional `estimate_seconds`, `supersample`); which fit folder
a picker's key lives in is the item's to say, never this module's; an optional `log` dict
is merged into the pick's log row (`final_selection.py`'s tier). A pick (picker, key and
target) already logged is skipped, so a re-run finishes what a killed one left. `until`
(a time.time() stamp) bounds the run: a pick whose estimate would end past it is not
started, and one running is killed at it (`engine.deadline`). `stop_file` ends a run by
hand and kills nothing: once that file exists no master starts (a pick still in its probe
stops there), those drawing finish and are logged, and a re-run draws the rest.
"""

from __future__ import annotations

import concurrent.futures
import json
import os
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any

from fractal_wallpapers import jsonl

#: The masters' folder in `fractal-drive-sync/`, flat.
ROOT_NAME = "target-palette-finals"
#: The render log, in the masters' folder.
LOG_NAME = "renders.jsonl"
#: A master's size.
SIZE = (2560, 1440)
#: The supersamples a master may take, best first (ss3 is 9 spp, Matt's ideal).
SUPERSAMPLES = (3, 2, 1)
#: The most wall clock a master should take (Matt, 2026-12-11: about 20 minutes).
BUDGET = 1200.0
#: How far over the budget an estimate may run and still choose its supersample (Matt,
#: 2026-12-11, item 159: "a small overrun is fine", ~10%); ss3 at a 32 s probe (21 min) fits.
SLACK = 1.1
#: A master still drawing at this many slack budgets (`BUDGET` x `SLACK`) is killed and
#: drawn one supersample lower, so the margin past an estimate that chose stays 25%.
OVERRUN = 1.25
#: The probe each estimate scales from: size and supersample.
PROBE = ((1280, 720), 1)
#: A master's seconds over its probe's, per sample drawn: 0.95 to 1.17 (median 1.02) over
#: item 157's eleven masters, each probed in the same run (`data/styles/CHECKS.md`'s
#: **Target-palette finals**); near the top of that range, so an estimate errs long.
PROBE_RATIO = 1.1
#: A pick with no estimate is assumed to take this long (seconds) when checking `until`.
DEFAULT_ESTIMATE = 900.0
#: The keys a manifest row must carry.
FIELDS = ("picker", "key", "mode", "target", "folder", "id")


class FinalsError(ValueError):
    """A manifest the batch cannot draw."""


class Stopped(Exception):
    """The stop file appeared before a pick's master started."""


def root() -> Path:
    """`fractal-drive-sync/target-palette-finals/` beside this checkout."""
    from fractal_wallpapers.paths import drive_sync

    return drive_sync() / ROOT_NAME


def mode_name(mode: str) -> str:
    """A mode's name: a draft style file's path (`<dir>/<name>.json`) reads its stem."""
    return Path(mode).stem if mode.endswith(".json") else mode


def picture_name(row: dict[str, Any]) -> str:
    """A pick's master's file name: `<mode>__<target>__<key>.png`, the target's spaces
    read `_`, the mode by `mode_name`."""
    target = row["target"].replace(" ", "_")
    return f"{mode_name(row['mode'])}__{target}__{row['key']}.png"


def estimate(probe_seconds: float, supersample: int) -> float:
    """A master's seconds at `supersample`, from its probe's (`PROBE`, `PROBE_RATIO`)."""
    (pw, ph), pss = PROBE
    samples = SIZE[0] * SIZE[1] * supersample**2 / (pw * ph * pss**2)
    return probe_seconds * samples * PROBE_RATIO


def choose(probe_seconds: float, budget: float) -> int:
    """The highest of `SUPERSAMPLES` whose estimate fits `budget` (`SLACK` over allowed),
    else the lowest."""
    for ss in SUPERSAMPLES:
        if estimate(probe_seconds, ss) <= budget * SLACK:
            return ss
    return SUPERSAMPLES[-1]


def logged(folder: Path) -> list[dict[str, Any]]:
    """Every master row in `folder` (a `root()`): its own log, then any mode folders' (146's
    layout) in name order."""
    rows = []
    for log in [folder / LOG_NAME, *sorted(folder.glob(f"*/{LOG_NAME}"))]:
        rows.extend(jsonl.read(log))
    return rows


def read_manifest(path: Path) -> list[dict[str, Any]]:
    """The manifest's rows, refused when one lacks a field or two share a picture."""
    if not path.is_file():
        raise FinalsError(f"no {path}")
    rows = jsonl.read(path)
    seen: set[str] = set()
    for n, row in enumerate(rows, 1):
        missing = [k for k in FIELDS if not row.get(k)]
        if missing:
            raise FinalsError(f"{path}:{n}: no {', '.join(missing)}")
        if row.get("supersample") not in (None, *SUPERSAMPLES):
            raise FinalsError(f"{path}:{n}: supersample {row['supersample']} not in {SUPERSAMPLES}")
        name = picture_name(row)
        if name in seen:
            raise FinalsError(f"{path}:{n}: {name} twice")
        seen.add(name)
    return rows


def draw_one(job: tuple) -> dict[str, Any]:
    """One pick drawn into the masters' folder: its log row, or a row with `status`
    `skipped` (its estimate ends past `until`, or the stop file exists) or `failed`. `job`
    is `(pick, out_root, until, budget, stop_file)`, `budget` None for ss3 with no probe,
    `stop_file` None for none."""
    pick, out_root, until, budget, stop_file = job
    base = {"picker": pick["picker"], "key": pick["key"], "mode": pick["mode"]}
    if stop_file is not None and stop_file.exists():
        return {**base, "status": "skipped", "why": "stop file"}
    unknown = DEFAULT_ESTIMATE if budget is None else budget * SLACK * OVERRUN
    guess = float(pick.get("estimate_seconds") or unknown)
    left = None if until is None else until - time.time()
    if left is not None and guess > left:
        return {**base, "status": "skipped", "why": f"estimate {guess:.0f}s, {left:.0f}s left"}
    output = out_root / picture_name(pick)
    maps = out_root / "maps" / output.stem
    try:
        return {**base, "status": "ok", "row": _drawn(pick, out_root, until, budget, stop_file)}
    except Exception as refusal:  # one pick's failure never costs the batch its log
        output.unlink(missing_ok=True)
        shutil.rmtree(maps, ignore_errors=True)
        if isinstance(refusal, Stopped):
            return {**base, "status": "skipped", "why": "stop file, after its probe"}
        return {**base, "status": "failed", "why": f"{type(refusal).__name__}: {refusal}"[-300:]}


def _bound(seconds: float, until: float | None) -> float:
    """`seconds`, shortened to what `until` leaves."""
    return seconds if until is None else min(seconds, until - time.time())


def probe(pick: dict[str, Any], out_root: Path, until: float | None = None) -> float:
    """A pick's probe (`PROBE`) drawn in a scratch folder under `out_root`: its seconds."""
    from fractal_wallpapers import engine, palette_fit

    spec_at, _ = _prepared(pick, out_root)
    with tempfile.TemporaryDirectory(dir=out_root, prefix=".probe-") as scratch:
        started = time.perf_counter()
        with engine.deadline(_bound(palette_fit.DEADLINES["redraw"], until)):
            engine.render_report(spec_at(Path(scratch) / picture_name(pick), *PROBE))
        return round(time.perf_counter() - started, 1)


def _prepared(pick: dict[str, Any], out_root: Path) -> tuple[Any, dict[str, Any]]:
    """A pick's fit folder read and its map copied beside its master: a function drawing a
    spec at `(path, size, supersample)`, and what the log row needs (`folder`, `recipe`,
    `planned`, `maps`, `source_map`)."""
    from fractal_wallpapers import palette_fit

    folder = Path(pick["folder"])
    recipe = json.loads((folder / "recipe.json").read_text(encoding="utf-8"))
    if not (folder / "plan.jsonl").is_file():
        raise FinalsError(f"no plan {folder / 'plan.jsonl'}")
    plan = {row["id"]: row for row in jsonl.read(folder / "plan.jsonl")}
    if recipe["mode"] != pick["mode"] or pick["id"] not in plan:
        raise FinalsError("mode or plan id does not match the folder")
    planned = plan[pick["id"]]
    output = out_root / picture_name(pick)
    maps = out_root / "maps" / output.stem
    source_map = folder / "maps" / f"{recipe['colormap']}.json"
    if not source_map.is_file():  # (a library map of the same name would draw otherwise)
        raise FinalsError(f"no map {source_map}")
    maps.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source_map, maps / source_map.name)

    def spec_at(path: Path, size: tuple[int, int], supersample: int) -> dict[str, Any]:
        return palette_fit.spec_at(recipe, planned, path, size, supersample, maps)

    facts = {
        "folder": folder,
        "recipe": recipe,
        "planned": planned,
        "maps": maps,
        "source_map": source_map,
    }
    return spec_at, facts


def _drawn(
    pick: dict[str, Any],
    out_root: Path,
    until: float | None,
    budget: float | None,
    stop_file: Path | None = None,
) -> dict[str, Any]:
    """Draw one pick (`draw_one`): probe, choose a supersample, draw; its log row. Any
    failure raises, as does a stop file that appeared during the probe (`Stopped`)."""
    from fractal_wallpapers import colour_match, engine, palette_fit
    from fractal_wallpapers.style_picker import log_row

    drawn: dict[str, Any] = {}
    fixed = pick.get("supersample")
    supersample = fixed
    if supersample is None and budget is not None:
        drawn["probe_seconds"] = probe(pick, out_root, until)
        supersample = choose(drawn["probe_seconds"], budget)
        drawn["estimate_seconds"] = round(estimate(drawn["probe_seconds"], supersample))
        if stop_file is not None and stop_file.exists():
            raise Stopped
    supersample = supersample or SUPERSAMPLES[0]
    spec_at, facts = _prepared(pick, out_root)
    folder, recipe, planned = facts["folder"], facts["recipe"], facts["planned"]
    maps, source_map = facts["maps"], facts["source_map"]
    output = out_root / picture_name(pick)
    final = palette_fit.DEADLINES["final"]
    while True:
        spec = spec_at(output, SIZE, supersample)
        started = time.perf_counter()
        # Only a step-down has an overrun: a fixed supersample, or the lowest, draws to the
        # fit's own bound (a pick slow even at one sample is drawn, never failed each run).
        steps = budget is not None and fixed is None and supersample != SUPERSAMPLES[-1]
        limit = min(final, budget * SLACK * OVERRUN) if steps else final
        try:
            with engine.deadline(_bound(limit, until)):
                report = engine.render_report(spec)
            break
        except engine.EngineTimeout:
            # (a bound `until` set is the run's end, not this master's overrun)
            ran_out = until is not None and until - time.time() < 1
            if not steps or ran_out:
                raise
            drawn.setdefault("overran", []).append(supersample)
            drawn["overran_seconds"] = round(
                drawn.get("overran_seconds", 0) + time.perf_counter() - started, 1
            )
            supersample -= 1
    row = log_row(
        output,
        planned["location"],
        recipe["mode"],
        recipe["colormap"],
        list(SIZE),
        supersample,
        spec["style"],
        name=pick["id"],
        report=report,
        colormap_file=(maps / source_map.name).relative_to(out_root).as_posix(),
    )
    row.update(
        {
            "target": pick["target"],
            "picker": pick["picker"],
            "key": pick["key"],
            "draft": pick["id"],
            "plan": (folder / "plan.jsonl").as_posix(),
            "knobs": recipe.get("knobs") or {},
            "sets": recipe.get("sets") or {},
            "spp": supersample**2,
            **drawn,
            "wall_seconds": round(time.perf_counter() - started, 1),
            **(pick.get("log") or {}),
        }
    )
    if "seed" in planned:
        row["seed"] = planned["seed"]
    target = Path(recipe["target"])
    if target.is_file():
        row["match"] = colour_match.match(output, target)
    return row


def run(
    picks: list[dict[str, Any]],
    out_root: Path,
    until: float | None = None,
    log=print,
    workers: int | None = None,
    budget: float | None = BUDGET,
    stop_file: Path | None = None,
) -> list[dict[str, Any]]:
    """Draw every pick not yet logged in `out_root`, in manifest order, on the engine's
    pool (`workers` engines, at most and by default `engine.POOL_WORKERS`, of
    `palette_fit.ENGINE_THREADS` threads), each row appended to the log as it lands.
    `budget` seconds bounds each master (module docstring; None draws ss3 unprobed), and
    `stop_file`, once it exists, lets no further master start.
    Returns every pick's outcome. The pool's size is fixed for the run: a box short of
    threads is met by a smaller `workers` at launch (146 could only mask a live one)."""
    from fractal_wallpapers import engine, palette_fit

    workers = min(workers or engine.POOL_WORKERS, engine.POOL_WORKERS)

    # (a pick is its picker, key and target: one re-palette scene kept in two palettes is
    # two picks of one picker and key)
    done = {(r.get("picker"), r.get("key"), r.get("target")) for r in logged(out_root)}
    todo = [p for p in picks if (p["picker"], p["key"], p["target"]) not in done]
    log(f"{len(picks) - len(todo)} of {len(picks)} picks already drawn; {len(todo)} to draw")
    if not todo:
        return []
    out_root.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault(engine.THREADS_ENV, str(palette_fit.ENGINE_THREADS))
    outcomes = []
    with concurrent.futures.ProcessPoolExecutor(workers) as pool:
        futures = {pool.submit(draw_one, (p, out_root, until, budget, stop_file)): p for p in todo}
        for n, future in enumerate(concurrent.futures.as_completed(futures), 1):
            try:
                outcome = future.result()
            except Exception as lost:  # a dead worker: the pick stays unlogged, the run goes on
                p = futures[future]
                outcome = {"picker": p["picker"], "key": p["key"], "mode": p["mode"]}
                outcome.update(status="failed", why=f"{type(lost).__name__}: {lost}")
            outcomes.append(outcome)
            if outcome["status"] == "ok":
                row = outcome["row"]
                jsonl.append(out_root / LOG_NAME, [row])
                what = (
                    f"{row['spp']} spp {row['wall_seconds']:.0f}s (probe "
                    f"{row.get('probe_seconds')}s, est {row.get('estimate_seconds')}s) "
                    f"score={(row.get('match') or {}).get('score')}"
                )
            else:
                what = outcome.get("why", "")
            log(
                f"[{time.strftime('%I:%M:%S%p').lower()}] {n}/{len(todo)} {outcome['mode']} "
                f"{outcome['key']} {outcome['status']} {what}"
            )
    stopped = sum(o.get("why", "").startswith("stop file") for o in outcomes)
    if stopped:
        log(f"stopped by {stop_file}: {stopped} left; delete it and re-run to draw them")
    return outcomes
