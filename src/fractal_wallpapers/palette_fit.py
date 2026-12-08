"""Draw a mode in a target picture's colours, through to scored drafts (`style fit`).

The driver of `data/styles/PALETTES.md`'s **A mode in a target picture's colours** recipe,
one command per mode and target, every step `colour_match.py`'s:

1. **Plan** `count` locations (seeded, the seed recorded per row): a published record's
   seats and, at `KEEP_SHARE`, a seat beside one of the mode's own keeps (`nudged`: off
   its frame, never on it). A location is never one already used: `same_place` against
   every row of the `--avoid` files (any JSONL whose rows are locations or carry one),
   the mode's keeps and the plan itself. Each row's seed is drawn from `--seed` by hash,
   so neighbouring seeds give unrelated plans.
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
   (134's ramp, which scores closest). A one-hue mode in a two-hue target keeps only the
   hue its ramp's lightness gives each stop: a lever not yet built (a map split between
   the target's hues), so its `presence` reads low.
3. **Calibrate**: draft the first `calibrate` locations, correct the map once from them
   (`colour_match.corrected_map`), and draft every location in the corrected map.
4. **Score** each draft (`colour_match.match`, plus `group_presence` and, per hue group,
   `group_scores`: share, lightness and chroma at each lightness) into `drafts.jsonl`; a
   draft passes when every group is `colour_match.vivid`, and the sheets lay passing
   drafts best-first, then the rest.

Everything lands in one folder: `plan.jsonl`, `maps/`, `recipe.json`, `drafts.jsonl`,
`draft/` and `sheets/`. `redraw` draws chosen ids at a larger stage from `recipe.json`,
so a pick can be redrawn at 2560x1440 from the folder alone. Nothing joins a palette
set: choosing by eye, and keeping, are a person's.
"""

from __future__ import annotations

import concurrent.futures
import hashlib
import json
import math
import random
import time
from pathlib import Path
from typing import Any

#: Draw stages: resolution and supersample.
STAGES = {"draft": ((640, 360), 1), "redraw": ((1280, 720), 2), "final": ((2560, 1440), 3)}
#: The share of planned locations taken from the mode's own keeps (nudged), the rest
#: from the published records' seats.
KEEP_SHARE = 0.3
#: A published seat whose spiral probability is above this is not planned from (0.2
#: passes over about 16% of the published seats; the probe's verdict alone, 10%).
MAX_P_SPIRAL = 0.2
#: Seats narrower than this are skipped (deep zoom is not a custom mode's).
MIN_WIDTH = 1e-6
#: How many drafts the map correction reads.
CALIBRATE = 24
#: The tint the recipe sets (134's trial: 0.35 to 0.45)...
TINT = 0.45
#: ...and for a target of two hues, where a sample must also leave the wrong hue's
#: side (135's Cobalt: 0.7).
TINT_HUES = 0.7
#: `/tone/chroma` for a target of two hues (item 136: 1.0 restores the target's chroma at
#: each lightness; the lighting stays in the lightness, which the pass keeps).
CHROMA = 1.0
#: How a mode of one hue is split between a target's two (`split_spec`): `none`, or by
#: `de` (the ground far from the set in the smaller hue), `near` (the set's near field in
#: it), `smooth` (the smooth count's top share in it) or `lightness` (the lighter hue on
#: the lit side)...
SPLITS = ("none", "de", "near", "smooth", "lightness")
#: ...`auto` taking this one (item 137's trial)...
SPLIT_AUTO = "de"
#: ...over a band this wide either side in rank...
SPLIT_SOFT = 0.05
#: ...and with this tint: a sample on the other hue's side starts in the mode's own.
TINT_SPLIT = 0.9
#: The highest light end a recipe asks for: the engine's `p90` lies inside (median, 1).
P90_CEILING = 0.995
#: How the recipe's map is drawn: `auto` (by the target's hue groups), `picture` or
#: `recolour` (the module docstring's step 2).
MAPS = ("auto", "picture", "recolour")
#: Threads per engine: the pool's three engines at two each hold six cores.
ENGINE_THREADS = 2
#: Per-render deadlines (seconds) by stage.
DEADLINES = {"draft": 240, "redraw": 1200, "final": 3600}


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def append_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row) + "\n")


def location_of(row: dict[str, Any]) -> dict[str, Any] | None:
    """A row's location: the row itself when it is one, else its `location`."""
    if "viewport" in row and "family" in row:
        return row
    inner = row.get("location")
    return inner if isinstance(inner, dict) and "viewport" in inner else None


def same_place(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """One family, and centres closer than the wider of the two frames."""
    va, vb = a["viewport"], b["viewport"]
    width = max(float(va["width"]), float(vb["width"]))
    return (
        a["family"] == b["family"]
        and abs(float(va["center_re"]) - float(vb["center_re"])) < width
        and abs(float(va["center_im"]) - float(vb["center_im"])) < width
    )


def spiral_keys(stamp: str) -> set[str]:
    """A published record's seats a classic spiral dominates: the spiral probe's verdict,
    or `p_spiral` above `MAX_P_SPIRAL` (Matt, item 137: spirals are less interesting)."""
    from fractal_wallpapers.curation import tentative

    try:
        rows = tentative.read_rows(stamp)
    except tentative.TentativeRefused:
        return set()
    return {
        str(row["key"])
        for row in rows
        if row.get("spiral") is True or float(row.get("p_spiral") or 0.0) > MAX_P_SPIRAL
    }


def published_seats() -> list[dict[str, Any]]:
    """Every published record's seats as locations, de-duplicated, sorted by key; a seat
    a spiral dominates (`spiral_keys`) is passed over."""
    from fractal_wallpapers.curation import tentative

    seen, out = set(), []
    for stamp in tentative.PUBLISHED:
        recipes = tentative.gallery_dir(stamp) / "recipes.jsonl"
        if not recipes.is_file():
            continue
        spirals = spiral_keys(stamp)
        for row in read_jsonl(recipes):
            if row["key"] in seen or str(row["key"]) in spirals:
                continue
            seen.add(row["key"])
            recipe = row["recipe"]
            if float(recipe["viewport"]["width"]) < MIN_WIDTH:
                continue
            out.append(
                {
                    "family": recipe["family"],
                    "viewport": recipe["viewport"],
                    "maxiter": recipe["maxiter"],
                    "source": f"record {stamp} {row['key'][:8]}",
                }
            )
    return sorted(out, key=lambda r: r["source"].split()[-1])


def keep_seats(mode: str) -> list[dict[str, Any]]:
    from fractal_wallpapers import style_keeps

    out = []
    for keep in style_keeps.read_record(mode)["keeps"]:
        location = (keep.get("render") or {}).get("location")
        if location:
            place = {k: v for k, v in location.items() if k not in ("name", "schema")}
            out.append({**place, "source": f"keep {keep['id']}"})
    return out


def nudged(location: dict[str, Any], rng: random.Random) -> dict[str, Any]:
    """A seat beside a keep's: moved 1.1 to 1.6 of its width in a random direction (off
    its frame, so never the keep itself) and zoomed by up to e^±0.35."""
    view = location["viewport"]
    width = float(view["width"])
    turn, reach = rng.uniform(0, 2 * math.pi), rng.uniform(1.1, 1.6) * width
    return {
        **location,
        "viewport": {
            "center_re": repr(float(view["center_re"]) + reach * math.cos(turn)),
            "center_im": repr(float(view["center_im"]) + reach * math.sin(turn)),
            "width": repr(width * math.exp(rng.uniform(-0.35, 0.35))),
        },
    }


def draw_seed(seed: int, index: int, tries: int) -> int:
    """One plan draw's seed: a hash of the run's seed and the draw, so runs seeded one
    apart share no draws."""
    digest = hashlib.sha256(f"{seed}:{index}:{tries}".encode()).digest()
    return int.from_bytes(digest[:6], "big")


def plan(
    folder: Path, mode: str, count: int, seed: int, avoid: list[Path], prefix: str
) -> list[dict[str, Any]]:
    """Fill `folder/plan.jsonl` to `count` locations (step 1, a plan already there kept,
    so a copied plan pairs two runs' locations); the whole plan."""
    path = folder / "plan.jsonl"
    rows = read_jsonl(path)
    used = [location_of(r) for p in avoid for r in read_jsonl(p)]
    seats, keeps = published_seats(), keep_seats(mode)
    used = [u for u in used if u] + [r["location"] for r in rows]
    used += [{k: v for k, v in keep.items() if k != "source"} for keep in keeps]
    if not seats and not keeps:
        raise RuntimeError("no published record's seats and no keeps to plan from")
    index, added = len(rows), []
    tries = 0
    while len(rows) + len(added) < count:
        tries += 1
        if tries > 50 * count + 1000:
            raise RuntimeError(f"only {len(rows) + len(added)} unused locations for {count}")
        drawn = draw_seed(seed, index, tries)
        rng = random.Random(drawn)
        if keeps and (not seats or rng.random() < KEEP_SHARE):
            pick = nudged(rng.choice(keeps), rng)
        else:
            pick = dict(rng.choice(seats))
        source = pick.pop("source")
        if any(same_place(pick, u) for u in used):  # (the plan's own rows included)
            continue
        key = f"{prefix}__{index:03d}"
        location = {"schema": 1, "name": key, **pick}
        row = {"id": key, "seed": drawn, "source": source, "location": location}
        added.append(row)
        used.append(location)
        index += 1
    append_jsonl(path, added)
    return rows + added


def tone_sets(target: Path) -> dict[str, float]:
    from fractal_wallpapers import styles

    held = styles.tones(target)
    return {"/tone/median": round(held["median"], 3), "/tone/p10": round(held["p10"], 3)}


def make_recipe(
    folder: Path,
    mode: str,
    target: Path,
    *,
    map_kind: str,
    accents: bool,
    tint: float | None,
    chroma: float | None = None,
    extra_sets: dict[str, Any] | None = None,
    knobs: dict[str, float] | None = None,
    highlights: bool = True,
    split: str = "auto",
) -> dict[str, Any]:
    """The uncorrected recipe (step 2): its map written into `folder/maps/`. A `tint` or
    `chroma` of None takes the target's default (`TINT` or `TINT_HUES`; `CHROMA` for two
    hues, else none); a `chroma` above 0 brings the target's ramps whatever its hues.
    `highlights` sets `/tone/p90` to the target's; a mode of one hue in a target of two
    gets `/tone/split` (`split_spec`, `split` naming its kind, `auto` taking `SPLIT_AUTO`)
    and the tint `TINT_SPLIT`."""
    from fractal_wallpapers import colour_match, styles

    if map_kind not in MAPS:
        raise ValueError(f"map is one of {', '.join(MAPS)}, not {map_kind!r}")
    document = styles.load(mode)
    maps = folder / "maps"
    hues = len(colour_match.hue_groups(colour_match.picture_lab(target)))
    own = json.loads(library_map(document["suggested_colormap"]).read_text(encoding="utf-8"))
    own_hues = len(colour_match.hue_groups(colour_match.lab_of([s[1] for s in own["stops"]])))
    recolour = map_kind == "recolour" or (map_kind == "auto" and hues > 1 and own_hues > 1)
    if recolour:
        written = colour_match.recoloured_map(own, target, f"{folder.name}_m0")
    else:
        written = colour_match.map_from_picture(target, f"{folder.name}_m0")
    colour_match.write_map(written, maps)
    sets: dict[str, Any] = tone_sets(target)
    tint_given = tint
    if tint is None:
        tint = TINT_HUES if hues > 1 else TINT
    if chroma is None:
        chroma = CHROMA if hues > 1 else 0.0
    if chroma > 0:
        sets["/tone/ramps"] = colour_match.tone_ramps(target)
        sets["/tone/chroma"] = chroma
    if tint > 0:
        sets["/tone/tint"] = tint
        if recolour and hues > 1 and own_hues > 1:
            sets["/tone/tint_hues"] = True
    if highlights:
        # The engine takes a p90 inside (median, 1): one lit to white is held just under.
        light = round(min(styles.tones(target)["p90"], P90_CEILING), 3)
        if light > sets["/tone/median"]:
            sets["/tone/p90"] = light
    split = SPLIT_AUTO if split == "auto" else split
    if split not in SPLITS:
        raise ValueError(f"split is one of {', '.join(SPLITS)}, not {split!r}")
    split_kind = split if hues > 1 and own_hues == 1 and split != "none" else None
    if split_kind:
        sets.setdefault("/tone/ramps", colour_match.tone_ramps(target))
        sets["/tone/split"] = split_spec(split_kind, sets["/tone/ramps"], target)
        sets["/tone/tint"] = TINT_SPLIT if tint_given is None else tint
    if accents:
        sets.update(dict(colour_match.recoloured_paints(document["style"], target)))
    sets.update(extra_sets or {})
    return {
        "schema": 1,
        "mode": mode,
        "target": str(target),
        "colormap": written["name"],
        "map": "recolour" if recolour else "picture",
        "target_hues": hues,
        "map_hues": own_hues,
        "split": split_kind,
        "accents": accents,
        "sets": sets,
        "knobs": knobs or {},
    }


def split_spec(kind: str, ramps: list, target: Path) -> dict[str, Any]:
    """The engine's `/tone/split` for a mode of one hue in `target`'s two (`ramps` the
    target's, the larger hue group first): the second (smaller) group's share of the
    target's chromatic pixels goes to the side `kind` names (`SPLITS`)."""
    from fractal_wallpapers import colour_match

    share = colour_match.hue_groups(colour_match.picture_lab(target))[1]["share"]
    spec: dict[str, Any] = {"share": share, "soft": SPLIT_SOFT}
    if kind == "lightness":
        middle = [sorted(p[0] for p in ramp)[len(ramp) // 2] for ramp in ramps[:2]]
        if middle[1] < middle[0]:
            spec["invert"] = True
        return spec
    field = {"kind": "smooth"} if kind == "smooth" else {"kind": "de"}
    spec["channel"] = {"field": field}
    if kind == "near":
        spec["invert"] = True
    return spec


def library_map(name: str) -> Path:
    from fractal_wallpapers.paths import repo_root

    return repo_root() / "data" / "palettes" / f"{name}.json"


def draw_one(job: tuple) -> dict[str, Any]:
    """One location drawn at a stage in a recipe, scored against its target."""
    from fractal_wallpapers import colour_match, engine, locations, styles

    row, recipe, folder, stage = job
    (width, height), supersample = STAGES[stage]
    out_dir = folder / stage
    out_dir.mkdir(parents=True, exist_ok=True)
    output = out_dir / f"{row['id']}.png"
    started = time.perf_counter()
    base = {"id": row["id"], "stage": stage, "colormap": recipe["colormap"]}
    try:
        document = styles.load(recipe["mode"])
        record = locations.one_location(row["location"], row["id"], drawing=True)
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
            folder=folder / "maps",
            sets=list(recipe["sets"].items()) or None,
        )
        with engine.deadline(DEADLINES[stage]):
            report = engine.render_report(spec)
    except (RuntimeError, styles.StyleError, locations.LocationError) as refusal:
        return {**base, "status": "failed", "why": str(refusal)[-300:]}
    target = Path(recipe["target"])
    scored = colour_match.match(output, target)
    scored["presence"] = colour_match.group_presence(output, target)
    scored["groups"] = colour_match.group_scores(output, target)
    scored["vivid"] = colour_match.vivid(scored["groups"])
    scored["ends"] = colour_match.ends(output, target)
    return {
        **base,
        "status": "ok",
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
            append_jsonl(folder / f"{stage}s.jsonl", [result])
            results.append(result)
            m = result.get("match") or {}
            log(
                f"[{time.strftime('%I:%M:%S%p').lower()}] {n}/{len(jobs)} {result['id']} "
                f"{result['status']} score={m.get('score')} fs={m.get('foreign_share')} "
                f"presence={m.get('presence')} vivid={m.get('vivid')}"
            )
    return results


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
    out["drafts"] = len(ok)
    return out


def passing(match: dict[str, Any]) -> bool:
    """A draft every gate passes: each hue vivid and present, and both ends reached."""
    return bool(match.get("vivid", True) and match.get("ends", {}).get("ranged", True))


def sheets(folder: Path, results: list[dict[str, Any]], per_sheet: int = 24) -> list[Path]:
    """The drafts passing every gate (`passing`: `colour_match.vivid` and `ends`)
    best-first (by score), then the rest, `per_sheet` to a sheet, each captioned (`c` the
    least vivid group's chroma ratio, `DULL` a draft that fails it, `NO LIGHT` or
    `NO DARK` one missing an end)."""
    from fractal_wallpapers import colour_match, style_sheet

    ok = sorted(
        (r for r in results if r["status"] == "ok"),
        key=lambda r: (not passing(r["match"]), r["match"]["score"]),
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
    log=print,
) -> dict[str, Any]:
    """Steps 1 to 4 into `folder`; the finished recipe and the drafts' mean scores."""
    from fractal_wallpapers import locations, styles

    folder.mkdir(parents=True, exist_ok=True)
    # A run's records are its own: an earlier run's in this folder are cleared (the plan,
    # kept, is how two runs share locations).
    for stale in ("drafts.jsonl", "calibration.jsonl"):
        (folder / stale).unlink(missing_ok=True)
    for sheet in (folder / "sheets").glob("sheet_*.jpg"):
        sheet.unlink()
    rows = plan(folder, mode, count, seed, avoid, prefix=folder.name)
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
    # A set or knob that names nothing refuses here, before any draft is drawn.
    styles.spec_of(
        locations.one_location(rows[0]["location"], rows[0]["id"], drawing=True),
        styles.load(mode),
        folder / "check.png",
        colormap=recipe["colormap"],
        knobs=recipe["knobs"] or None,
        folder=folder / "maps",
        sets=list(recipe["sets"].items()) or None,
    )
    first = draw(folder, rows[:calibrate], {**recipe}, "draft", log) if calibrate else []
    uncorrected = mean_scores(first)
    if calibrate and not uncorrected:
        log("no calibration draft was drawn: the map stays uncorrected")
    elif calibrate:
        recipe = corrected(folder, recipe, first, gain)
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
    recipe["scores"] = mean_scores(results)
    (folder / "recipe.json").write_text(
        json.dumps(recipe, indent=1) + "\n", encoding="utf-8", newline="\n"
    )
    sheets(folder, results)
    return recipe


def redraw(folder: Path, ids: list[str], stage: str, log=print) -> list[dict[str, Any]]:
    """Draw chosen plan ids at `stage` from `folder/recipe.json`."""
    recipe = json.loads((folder / "recipe.json").read_text(encoding="utf-8"))
    plan_rows = {r["id"]: r for r in read_jsonl(folder / "plan.jsonl")}
    missing = [i for i in ids if i not in plan_rows]
    if missing:
        raise KeyError(f"not in the plan: {', '.join(missing)}")
    return draw(folder, [plan_rows[i] for i in ids], recipe, stage, log)
