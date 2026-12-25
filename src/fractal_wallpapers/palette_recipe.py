"""The recipe that draws a mode in a target picture's colours: a map plus `/tone` values.

`make_recipe` writes the first one from the target alone. The rest each take a recipe and
return another, drawing nothing: `banded` and `cycled` lay a target of many colours over
the frame's structure, and `reaimed` and `resplit` read calibration drafts and move the
tone or add a split. Drawing the drafts they read is `palette_fit.py`'s, whose docstring
says when each applies; what each member does in the engine is `data/styles/STACK.md`'s.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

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
#: A target of many colours (`colour_match.colour_groups` finds a neutral group, or more
#: hue groups than `hue_groups`' two) is drawn in bands (`/tone/split`'s `bands`, a ramp
#: per group at its share of the target), each way of laying them tried on `BAND_PROBE`
#: calibration places beside the recipe without bands, the lowest `band_value` taken
#: (`band_trials`). The ways (`BAND_KINDS`): `de_dark` cuts the distance estimate's rank
#: with the darkest group nearest the set and the lightest the far ground, `de_light` the
#: reverse, `de_share` puts the largest group on the far ground and the smallest beside
#: the set, and `lightness` cuts the toned lightness, darkest group darkest. The first
#: five targets (134 to 138) have no neutral group and at most two hues, so they never
#: reach this.
BAND_KINDS = ("de_dark", "de_light", "de_share", "lightness")
#: `cycled` (`--cycle`, off by default; item 158): the target's colours ride the escape
#: bands, each turn through the groups a run of bands of the smooth count's rank, as a
#: classic fractal palette cycles with depth, in place of one patch per colour cut from
#: the distance estimate (Matt on 144's and 145's patches: "childish", "forced"). About
#: `CYCLE_BANDS` bands in all, never under two turns; `CYCLE_SOFT` either side of each
#: boundary keeps a band's edge a contour line, not a blur (the engine holds it under
#: half the narrower band, so a group under 6% of a turn's rank is soft throughout).
CYCLE_BANDS = 8
CYCLE_SOFT = 0.03
#: The highest light end a recipe asks for: the engine's `p90` lies inside (median, 1).
P90_CEILING = 0.995
#: A mode whose calibration drafts miss the target's dark end (`colour_match.ENDS`) in
#: over this share of places, drawn darker by its own tone than the target's, is
#: re-aimed (`reaimed`): its median and p10 go to the geometric mean of its own and the
#: target's. Item 138: a dark-ground mode's void is its median, so the target's median
#: lifts the void itself, flat, and no place reaches the target's dark (light_shafts in
#: Verdigris Foam, 95 of 96 drafts; flame_wisp_amber 77 of 80); the p10 alone cannot
#: hold it (light_shafts with its own p10: dark end 0.13). The geometric mean overshoots
#: (light_shafts' dark end 5.3 of the target's, flame_wisp_frost's 3.7, its Coral brown),
#: and the dark end rises steeply near it (a linear step from the target's tone read
#: light_shafts' at 0.13), so the step is bisected: `REAIM_ROUNDS` small calibrations of
#: `REAIM_PROBE` drafts (the `reaim` stage), the mean first, then interpolated between
#: the steps either side of a dark end of 1 (`reaim_search`, `reaim_step`).
REAIM_SHARE = 1 / 3
REAIM_PROBE = 12
REAIM_ROUNDS = 2
#: A two-hue target drawn by a mode of two hues (the recoloured map, no split) whose
#: calibration drafts leave a hue short (`colour_match.PRESENT`) in over this share of
#: places also takes the split (`resplit`). Item 138: lace_holes in Cobalt Furnace drew
#: its far field maroon and its blue only in the beads, short in 41 of 64 drafts; split,
#: the far field blue, short in none of 32 and colour distance 9.2 to 8.0 (medians).
SHORT_SHARE = 1 / 3
#: How the recipe's map is drawn: `auto` (by the target's hue groups), `picture` or
#: `recolour` (the module docstring's step 2).
MAPS = ("auto", "picture", "recolour")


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
    lab = colour_match.picture_lab(target)
    groups = colour_match.colour_groups(lab)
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
        "colour_groups": groups,
        # Bands need two groups of a real share each (`SPLIT_SHARE`): a grey target, or a
        # grey with a few stray red pixels, stays unbanded.
        "many": sum(g["share"] >= colour_match.SPLIT_SHARE for g in groups) >= 2
        and (any(g["neutral"] for g in groups) or len(groups) > hues),
        "colours": colour_match.palette_colours(target),
    }


def band_spec(kind: str, groups: list[dict[str, Any]]) -> dict[str, Any]:
    """The engine's `/tone/split` with `bands` for `colour_groups`' groups laid the way
    `kind` names (`BAND_KINDS`): each band a group's ramp at its share of the target."""
    order = list(range(len(groups)))
    if kind == "de_share":
        order.sort(key=lambda i: groups[i]["share"])
    elif kind == "de_light":
        order.sort(key=lambda i: -groups[i]["L"])
    else:
        order.sort(key=lambda i: groups[i]["L"])
    spec: dict[str, Any] = {
        "soft": SPLIT_SOFT,
        "bands": [{"ramp": i, "share": groups[i]["share"]} for i in order],
    }
    if kind != "lightness":
        spec["channel"] = {"field": {"kind": "smooth" if kind == "smooth" else "de"}}
    return spec


def banded(recipe: dict[str, Any], kind: str, tint: float | None = None) -> dict[str, Any]:
    """`recipe` drawn in bands (`band_spec`): the groups' own ramps (`group_ramps`), the
    chroma pass at `CHROMA` and the tint at `TINT_SPLIT` unless given."""
    from fractal_wallpapers import colour_match

    groups = recipe["colour_groups"]
    sets = dict(recipe["sets"])
    sets.pop("/tone/tint_hues", None)
    sets["/tone/ramps"] = colour_match.group_ramps(Path(recipe["target"]), groups)
    sets["/tone/split"] = band_spec(kind, groups)
    sets["/tone/chroma"] = CHROMA
    sets["/tone/tint"] = TINT_SPLIT if tint is None else tint
    return {**recipe, "sets": sets, "split": f"bands:{kind}"}


def cycled(recipe: dict[str, Any], tint: float | None = None) -> dict[str, Any]:
    """`recipe` with the target's colours cycling along the escape bands (`CYCLE_BANDS`):
    `/tone/split` cut into bands of the smooth count's rank, turn after turn through the
    target's groups, each at its share of a turn. A target of many colours cycles its
    `colour_groups` (their ramps as `banded` lays them), any other target of two hues its
    hue groups (`colour_match.tone_ramps`); a target of one hue has nothing to cycle
    (a `RuntimeError`, the refusal `style fit` prints). The chroma pass at `CHROMA` and
    the tint at `TINT_SPLIT` unless given, as `banded` sets them."""
    from fractal_wallpapers import colour_match

    target = Path(recipe["target"])
    sets = dict(recipe["sets"])
    if recipe.get("many"):
        groups = recipe["colour_groups"]
        sets["/tone/ramps"] = colour_match.group_ramps(target, groups)
    else:
        groups = colour_match.hue_groups(colour_match.picture_lab(target))
        sets["/tone/ramps"] = colour_match.tone_ramps(target)
    if len(groups) < 2 or len(sets["/tone/ramps"]) != len(groups):
        raise RuntimeError("a target of one hue has no colours to cycle (--cycle)")
    turns = max(2, round(CYCLE_BANDS / len(groups)))
    total = sum(g["share"] for g in groups)
    each = total * turns
    turn = [{"ramp": i, "share": round(g["share"] / each, 4)} for i, g in enumerate(groups)]
    sets.pop("/tone/tint_hues", None)
    sets["/tone/split"] = {
        "channel": {"field": {"kind": "smooth"}},
        "soft": CYCLE_SOFT,
        "bands": turn * turns,
    }
    sets["/tone/chroma"] = CHROMA
    sets["/tone/tint"] = TINT_SPLIT if tint is None else tint
    return {**recipe, "sets": sets, "split": "cycle"}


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


def reaimed(
    recipe: dict[str, Any],
    document: dict[str, Any],
    drafts: list[dict[str, Any]],
    step: float = 1.0,
) -> dict[str, Any] | None:
    """The recipe re-aimed toward the mode's own tone (`REAIM_SHARE`): its median and p10
    moved `step` of the way, in log, to the geometric mean of the mode's own and the
    target's (1: the mean itself), the old aim recorded in its `reaimed`; None when its
    drafts reach the dark end, or the mode's own tone is no darker than the target's or
    unwritten."""
    from fractal_wallpapers import colour_match

    ok = [r["match"] for r in drafts if r["status"] == "ok"]
    own = document["style"].get("tone") or {}
    sets = dict(recipe["sets"])
    aim = sets.get("/tone/median")
    if not ok or aim is None or "median" not in own or float(own["median"]) >= aim:
        return None
    missed = sum(m.get("ends", {}).get("dark", 1.0) < colour_match.ENDS for m in ok) / len(ok)
    if missed <= REAIM_SHARE:
        return None
    was = {"median": aim, "missed_dark": round(missed, 2), "step": round(step, 3)}

    def toward(target: float, mine: float) -> float:
        return round(target * (max(mine, 1e-3) / target) ** (step / 2), 3)

    sets["/tone/median"] = toward(aim, float(own["median"]))
    if "p10" in own and "/tone/p10" in sets:
        was["p10"] = sets["/tone/p10"]
        sets["/tone/p10"] = toward(sets["/tone/p10"], float(own["p10"]))
    return {**recipe, "sets": sets, "reaimed": was}


def resplit(
    recipe: dict[str, Any], drafts: list[dict[str, Any]], kind: str = SPLIT_AUTO
) -> dict[str, Any] | None:
    """The recipe of a two-hue target in a recoloured map, not split, given the split
    (`split_spec` of `kind`, tint `TINT_SPLIT`) when its calibration drafts leave a hue short
    (`colour_match.PRESENT`) in over `SHORT_SHARE` of places; None otherwise."""
    from fractal_wallpapers import colour_match

    if recipe.get("split") or recipe.get("target_hues", 1) < 2 or recipe["map"] != "recolour":
        return None
    ok = [r["match"] for r in drafts if r["status"] == "ok" and "groups" in r["match"]]
    if not ok:
        return None
    short = sum(any(g["share"] < colour_match.PRESENT for g in m["groups"]) for m in ok) / len(ok)
    if short <= SHORT_SHARE:
        return None
    target = Path(recipe["target"])
    sets = dict(recipe["sets"])
    sets.setdefault("/tone/ramps", colour_match.tone_ramps(target))
    sets["/tone/split"] = split_spec(kind, sets["/tone/ramps"], target)
    sets["/tone/tint"] = max(float(sets.get("/tone/tint", 0.0)), TINT_SPLIT)
    return {**recipe, "sets": sets, "split": kind, "resplit": {"short": round(short, 2)}}


def dark_end(drafts: list[dict[str, Any]]) -> float:
    """The drafts' median dark end (`colour_match.ends`: 1 is the target's)."""
    import statistics

    read = [r["match"]["ends"]["dark"] for r in drafts if r["status"] == "ok"]
    return statistics.median(read) if read else 0.0


def reaim_step(reads: dict[float, float]) -> float:
    """How far to re-aim (`reaimed`'s `step`) from the dark end read at each step tried
    (0: the target's tone): where it reads 1, linear between the nearest steps either
    side; the whole way (1) when every step stays short."""
    over = [s for s, d in reads.items() if d >= 1.0]
    under = [s for s, d in reads.items() if d < 1.0]
    if not over:
        return 1.0
    hi = min(over)
    lo = max((s for s in under if s < hi), default=None)
    if lo is None:
        return hi
    d_lo, d_hi = reads[lo], reads[hi]
    return round(lo + (hi - lo) * (1.0 - d_lo) / (d_hi - d_lo), 3)
