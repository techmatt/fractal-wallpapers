"""Full-size masters of the target-palette picks (`style finals`).

A pick in a `target_palette_*` picker is a plan id in a `style fit` folder (its
`recipe.json`, `plan.jsonl` and `maps/`). Its master is that id drawn again from the
folder's own recipe, never re-fitted, at the accepted wallpapers' size and supersample
(`palette_fit.STAGES["final"]`, 2560x1440 ss3), into

    fractal-drive-sync/final-wallpapers/target-palettes/<mode>/<mode>__<key>.png

(`picture_name`), beside that mode's render log (`renders.jsonl`), one row per master
in the accepted wallpapers' row form (`style_picker.log_row`) plus what the pick was:

    {..., "target": "<TARGETS name>", "picker": "<picker>", "key": "<picker key>",
     "draft": "<plan id>", "plan": "<fit folder>/plan.jsonl", "knobs": {...},
     "sets": {...}, "colormap_file": "maps/<picture stem>/<map>.json", "match": {...}}

The map is copied beside the master (`maps/<picture stem>/`), so a master redraws
without the fit folder. `target_ledger.drawn` reads these logs: a slot with a master
is drawn.

The batch is a **manifest** (JSONL), one row per pick, `{"picker", "key", "mode",
"target", "folder", "id"}` (an optional `estimate_seconds`); which fit folder a picker's
key lives in is the item's to say, never this module's. A pick already logged is
skipped, so a re-run finishes what a killed one left. `until` (a time.time() stamp)
bounds the run: a pick whose estimate would end past it is not started, and one running
is killed at it (`engine.deadline`).
"""

from __future__ import annotations

import concurrent.futures
import json
import os
import shutil
import time
from pathlib import Path
from typing import Any

#: The masters' folder in `fractal-drive-sync/final-wallpapers/`, one subfolder per mode.
ROOT_NAME = "target-palettes"
#: Each mode folder's render log.
LOG_NAME = "renders.jsonl"
#: A pick with no estimate is assumed to take this long (seconds) when checking `until`.
DEFAULT_ESTIMATE = 900.0
#: The keys a manifest row must carry.
FIELDS = ("picker", "key", "mode", "target", "folder", "id")


class FinalsError(ValueError):
    """A manifest the batch cannot draw."""


def root() -> Path:
    """`fractal-drive-sync/final-wallpapers/target-palettes/` beside this checkout."""
    from fractal_wallpapers.paths import drive_sync
    from fractal_wallpapers.style_wallpapers import KEPT_NAME

    return drive_sync() / KEPT_NAME / ROOT_NAME


def picture_name(row: dict[str, Any]) -> str:
    """A pick's master's file name: `<mode>__<key>.png`, or `<key>.png` for a key that
    already leads with its mode (138's `<mode>__NNN`)."""
    key = row["key"]
    return f"{key}.png" if key.startswith(f"{row['mode']}__") else f"{row['mode']}__{key}.png"


def logged(folder: Path) -> list[dict[str, Any]]:
    """Every master row under `folder` (a `root()`), mode folders in name order."""
    rows = []
    for log in sorted(folder.glob(f"*/{LOG_NAME}")):
        with log.open(encoding="utf-8") as lines:
            rows.extend(json.loads(line) for line in lines if line.strip())
    return rows


def read_manifest(path: Path) -> list[dict[str, Any]]:
    """The manifest's rows, refused when one lacks a field or two share a picture."""
    rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
    seen: set[str] = set()
    for n, row in enumerate(rows, 1):
        missing = [k for k in FIELDS if not row.get(k)]
        if missing:
            raise FinalsError(f"{path}:{n}: no {', '.join(missing)}")
        name = picture_name(row)
        if name in seen:
            raise FinalsError(f"{path}:{n}: {name} twice")
        seen.add(name)
    return rows


def draw_one(job: tuple) -> dict[str, Any]:
    """One pick drawn at the final stage into its mode folder: its log row, or a row with
    `status` `skipped` (its estimate ends past `until`) or `failed`."""
    pick, out_root, until = job
    base = {"picker": pick["picker"], "key": pick["key"], "mode": pick["mode"]}
    estimate = float(pick.get("estimate_seconds") or DEFAULT_ESTIMATE)
    left = None if until is None else until - time.time()
    if left is not None and estimate > left:
        return {**base, "status": "skipped", "why": f"estimate {estimate:.0f}s, {left:.0f}s left"}
    output = out_root / pick["mode"] / picture_name(pick)
    maps = out_root / pick["mode"] / "maps" / output.stem
    try:
        return {**base, "status": "ok", "row": _drawn(pick, out_root, left)}
    except Exception as refusal:  # one pick's failure never costs the batch its log
        output.unlink(missing_ok=True)
        shutil.rmtree(maps, ignore_errors=True)
        return {**base, "status": "failed", "why": f"{type(refusal).__name__}: {refusal}"[-300:]}


def _drawn(pick: dict[str, Any], out_root: Path, left: float | None) -> dict[str, Any]:
    """Draw one pick (`draw_one`), returning its log row; any failure raises."""
    from fractal_wallpapers import colour_match, engine, locations, palette_fit, styles
    from fractal_wallpapers.style_picker import log_row

    folder = Path(pick["folder"])
    recipe = json.loads((folder / "recipe.json").read_text(encoding="utf-8"))
    plan = {}
    with (folder / "plan.jsonl").open(encoding="utf-8") as lines:
        for line in lines:
            if line.strip():
                row = json.loads(line)
                plan[row["id"]] = row
    if recipe["mode"] != pick["mode"] or pick["id"] not in plan:
        raise FinalsError("mode or plan id does not match the folder")
    planned = plan[pick["id"]]
    (width, height), supersample = palette_fit.STAGES["final"]
    mode_dir = out_root / pick["mode"]
    output = mode_dir / picture_name(pick)
    maps = mode_dir / "maps" / output.stem
    source_map = folder / "maps" / f"{recipe['colormap']}.json"
    if not source_map.is_file():  # (a library map of the same name would draw otherwise)
        raise FinalsError(f"no map {source_map}")
    maps.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source_map, maps / source_map.name)
    started = time.perf_counter()
    # (the fit's own bound on a final, shortened to what `until` leaves)
    bound = palette_fit.DEADLINES["final"]
    document = styles.load(recipe["mode"])
    record = locations.one_location(planned["location"], pick["id"], drawing=True)
    record["render"] = {
        **record["render"],
        "resolution": [width, height],
        "supersample": supersample,
    }
    spec = styles.spec_of(
        record,
        document,
        output,
        colormap=recipe["colormap"],
        knobs=recipe.get("knobs") or None,
        folder=maps,
        sets=list(recipe["sets"].items()) or None,
    )
    with engine.deadline(bound if left is None else min(bound, left)):
        report = engine.render_report(spec)
    row = log_row(
        output,
        planned["location"],
        recipe["mode"],
        recipe["colormap"],
        [width, height],
        supersample,
        spec["style"],
        name=pick["id"],
        report=report,
        colormap_file=(maps / source_map.name).relative_to(mode_dir).as_posix(),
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
            "wall_seconds": round(time.perf_counter() - started, 1),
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
) -> list[dict[str, Any]]:
    """Draw every pick not yet logged under `out_root`, in manifest order, on the engine's
    pool (`workers` engines, at most and by default `engine.POOL_WORKERS`, of
    `palette_fit.ENGINE_THREADS` threads), each row appended to its mode's log as it lands.
    Returns every pick's outcome. The pool's size is fixed for the run: a box short of
    threads is met by a smaller `workers` at launch (146 could only mask a live one)."""
    from fractal_wallpapers import engine, palette_fit

    workers = min(workers or engine.POOL_WORKERS, engine.POOL_WORKERS)

    done = {(r.get("picker"), r.get("key")) for r in logged(out_root)}
    todo = [p for p in picks if (p["picker"], p["key"]) not in done]
    log(f"{len(picks) - len(todo)} of {len(picks)} picks already drawn; {len(todo)} to draw")
    os.environ.setdefault(engine.THREADS_ENV, str(palette_fit.ENGINE_THREADS))
    outcomes = []
    with concurrent.futures.ProcessPoolExecutor(workers) as pool:
        futures = {pool.submit(draw_one, (p, out_root, until)): p for p in todo}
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
                with (out_root / outcome["mode"] / LOG_NAME).open(
                    "a", encoding="utf-8", newline="\n"
                ) as out:
                    out.write(json.dumps(row) + "\n")
                what = f"{row['wall_seconds']:.0f}s score={(row.get('match') or {}).get('score')}"
            else:
                what = outcome.get("why", "")
            log(
                f"[{time.strftime('%I:%M:%S%p').lower()}] {n}/{len(todo)} {outcome['mode']} "
                f"{outcome['key']} {outcome['status']} {what}"
            )
    return outcomes
