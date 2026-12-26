"""Matt's final selection of target-palette and re-palette wallpapers (`style final-selection`).

The goal (Matt, 2026-12-12, item 168, amendment 7293): one flat folder holding exactly
one render per accepted scene, `fractal-drive-sync/final-selection/<mode>__<palette>__<key>.png`,
chosen so the set is as diverse in palettes and colours as it can be, beside one
`renders.jsonl` (a row per file) and `alternates.jsonl` (every scene's other acceptable
options, each with the recipe to draw it later, its colormap in `maps/` beside the
selected files': `redraw_alternate` reads this folder alone). **The selection is derived, never
hand-kept**, from three inputs:

- the masters' log (`target_finals.root()`): every scene, a mode at a location in a
  target's colours;
- the favourites picker's saved choices (`repalette.FAVORITES`): the masters Matt kept;
- the redo pickers (`repalette.PREFIX`, their `scenes.json`) and their saved choices,
  each row read by `repalette.read_pick` (`docs/rulings.md`'s *Target palettes*).

**A scene's acceptable options** (`scenes`): a scene the re-palette pass redid (a saved
pick) has the original when the pick keeps it (tier `better`) and every new palette kept
(`better` alone, `okay` beside a kept original); a scene never redone has its original
when the favourites kept it. A scene redone with new palettes alone has just those; one
unkept and never redone, or redone with nothing kept, has no option and is not accepted.

**The choice** (`assign`): one option per scene, by an exact integer program
(`scipy.optimize.milp`) solved lexicographically, each stage held at its optimum while
the next is minimized:

1. the most-used palette's count (the amendment's first words);
2. the most crowded colour **neighbourhood**'s count: a palette's neighbourhood is itself
   and every palette whose rendered frames read within `CLOSE` of it (`palette_looks`,
   `distances`, `neighbours`), so alike palettes count against each other;
3. the neighbourhoods' spread, as the sum of their squared counts, then 4. the palettes';
5. the `okay` options chosen, then 6. the non-original ones (better over okay and the
   original over an equal alternative only where the spread is no worse);
7. the earlier option in the scene's list (a fixed order, so the result is unique).

`explain` names, for each scene with a choice, the first stage each alternative loses on.

**How each file is made** (Matt, 161's rules, `target_finals.py`'s docstring): 2560x1440,
ss3 (9 spp) where its estimate fits about `target_finals.BUDGET`, else the highest that
fits. An original is copied from the masters' folder (png, `maps/<stem>/`, log row) when it
already sits at that spp (`copies`); else it, like every new palette, is drawn from its
fit folder's recipe and plan id, never re-fitted (`target_finals.run`). Each row adds
`tier`, `selected_by` (the picker that made it acceptable), `scene` and `why`.

Each option picture's hues are read once and cached in the selection folder (`HUES`). The
masters' folder is never touched; a re-run copies and draws only what is missing, and
`prune` drops a file no longer chosen.
"""

from __future__ import annotations

import json
import shutil
import time
from collections import Counter
from pathlib import Path
from typing import Any

from fractal_wallpapers import jsonl

#: The selection's folder in `fractal-drive-sync/`, flat.
ROOT_NAME = "final-selection"
#: The other acceptable options, beside the log.
ALTERNATES = "alternates.jsonl"
#: Each option picture's `hues` (a cache keyed by its path), beside the log.
HUES = "option_hues.json"
#: A selected file's tier: the better one, or an okay second beside a kept original.
TIERS = ("better", "okay")
#: Two palettes whose rendered frames read nearer than this (`distances`) are alike. Set
#: by eye on 168's contact sheets: the pairs under it (council and mardeline 0.16,
#: Midnight Cobalt and Violet Prism 0.23, Amber Signal and gold 0.24, Chalcedony and Violet
#: Prism 0.25, Cobalt Furnace and Coral Flame 0.26, Orchid and Rose Furnace 0.31, Mint Coal
#: and Verdigris Foam 0.32, Coral Flame and Ember Lantern 0.33, ...) read alike; the next
#: (Gold Moss and Scarlet Lantern 0.37) does not. (The target pictures misread it: by
#: `colour_match.match` Cobalt Furnace sat nearer A than Midnight Cobalt.)
CLOSE = 0.35


#: Seconds before `prune` tries once more to remove a folder the Drive client held.
HELD_PAUSE = 1.0


class SelectionError(ValueError):
    """Inputs the selection cannot read."""


def root() -> Path:
    """`fractal-drive-sync/final-selection/` beside this checkout."""
    from fractal_wallpapers.paths import drive_sync

    return drive_sync() / ROOT_NAME


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def redo_picks(root: Path, picks: Path) -> dict[str, list[dict[str, Any]]]:
    """Each redone scene's saved picks, `{scene id: [{"picker", "original", "better",
    "okay"}]}` in picker order: `original` the pick's tier for the scene's own master (None
    when dropped), `better` and `okay` lists of `{"map", "key", "folder", "plan_id"}`. Only
    saved pickers count; each row reads by `repalette.read_pick`."""
    from fractal_wallpapers import repalette

    out: dict[str, list[dict[str, Any]]] = {}
    for scenes_json in sorted(
        root.glob(f"{repalette.PREFIX}*/scenes.json"),
        key=lambda p: (len(p.parent.name), p.parent.name),
    ):
        name = scenes_json.parent.name
        saved = picks / f"{name}.choices.json"
        if not saved.is_file():
            continue
        chosen = {r["id"]: r.get("keys") or [] for r in _read_json(saved)["rows"]}
        for row in _read_json(scenes_json)["rows"]:
            options = {o["key"]: o for o in row["options"]}
            try:
                read = repalette.read_pick(
                    chosen.get(row["id"], []), {k: o["map"] for k, o in options.items()}
                )
            except repalette.RedoError as stale:
                raise SelectionError(f"{name} / {row['id']}: {stale}") from None
            by_map = {o["map"]: o for o in row["options"]}
            out.setdefault(row["id"], []).append(
                {
                    "picker": name,
                    "original": "better" if "original" in read["better"] else None,
                    "better": [by_map[m] for m in read["better"] if m != "original"],
                    "okay": [by_map[m] for m in read["second"]],
                }
            )
    return out


def scenes(
    masters: list[dict[str, Any]],
    kept: dict[str, set[str]],
    redone: dict[str, list[dict[str, Any]]],
    favorites: str,
    names: dict[str, str],
) -> list[dict[str, Any]]:
    """Every accepted scene, `{"scene", "mode", "key", "options"}` in the masters' order,
    its options (module docstring) in a fixed order: the original first, then new
    palettes by picker and tier. An option is `{"kind": "original" | "repalette", "tier",
    "selected_by", "mode", "target", "key", "scene"}` plus, for an original, `master` (its
    log row) and, for a re-palette, `map`, `folder` and `id` (the fit folder's plan id).
    `masters` are the masters' log rows, `kept` the favourites' kept keys per row,
    `redone` from `redo_picks`, `names` each map's palette name."""
    from fractal_wallpapers.repalette import scene_id
    from fractal_wallpapers.target_finals import mode_name

    by_scene: dict[str, dict[str, Any]] = {}
    for m in masters:
        sid = scene_id(m["style"], m["key"])
        if sid in by_scene:
            raise SelectionError(f"two masters log scene {sid}")
        by_scene[sid] = m
    unknown = sorted(set(redone) - set(by_scene))
    if unknown:
        raise SelectionError(f"redo pickers show scenes no master logs: {unknown}")
    out: list[dict[str, Any]] = []
    for sid, m in by_scene.items():
        row = mode_name(m["style"])
        base = {"mode": m["style"], "key": m["key"], "scene": sid}
        options: list[dict[str, Any]] = []
        picks = redone.get(sid)
        if picks:
            # (a scene saved in two pickers: the later names the original's fate, and every
            # new palette either kept stays, its first tier standing; an okay second whose
            # original the later pick dropped is a better, as a new palette alone is)
            kept_original = bool(picks[-1]["original"])
            if kept_original:
                options.append(
                    {**base, "kind": "original", "tier": picks[-1]["original"]}
                    | {"target": m["target"], "selected_by": picks[-1]["picker"], "master": m}
                )
            seen: set[str] = set()
            for p in picks:
                for tier in TIERS:
                    for o in p[tier]:
                        if o["map"] in seen:
                            continue
                        seen.add(o["map"])
                        options.append(
                            {**base, "kind": "repalette"}
                            | {"tier": tier if kept_original else "better"}
                            | {"target": names.get(o["map"], o["map"]), "map": o["map"]}
                            | {"selected_by": p["picker"], "folder": o["folder"]}
                            | {"id": o["plan_id"]}
                        )
        elif m["key"] in kept.get(row, set()):
            options.append(
                {**base, "kind": "original", "tier": "better", "target": m["target"]}
                | {"selected_by": favorites, "master": m}
            )
        if options:
            out.append({"scene": sid, "mode": m["style"], "key": m["key"], "options": options})
    names_seen: dict[str, str] = {}
    for s in out:
        for o in s["options"]:
            name = file_name(o)
            if name in names_seen:
                raise SelectionError(f"{name} named twice ({names_seen[name]}, {s['scene']})")
            names_seen[name] = s["scene"]
    return out


def file_name(entry: dict[str, Any]) -> str:
    """An option's file: `<mode>__<palette>__<key>.png` (`target_finals.picture_name`)."""
    from fractal_wallpapers.target_finals import picture_name

    return picture_name(entry)


def neighbours(
    palettes: list[str],
    dist: dict[tuple[str, str], float],
    close: float = CLOSE,
) -> dict[str, frozenset[str]]:
    """Each palette's colour neighbourhood: itself and every palette nearer than `close`.
    Pairwise, never transitive, so a chain of near pairs never makes one large group."""
    out = {p: {p} for p in palettes}
    for i, a in enumerate(palettes):
        for b in palettes[i + 1 :]:
            if dist.get((a, b), dist.get((b, a), float("inf"))) < close:
                out[a].add(b)
                out[b].add(a)
    return {p: frozenset(n) for p, n in out.items()}


#: The stages `assign` minimizes, in order (module docstring).
STAGES = (
    "most-used palette",
    "most crowded colour neighbourhood",
    "neighbourhood spread",
    "palette spread",
    "okay seconds",
    "non-originals",
    "list order",
)


def loads(chosen: list[dict[str, Any]], near: dict[str, frozenset[str]]) -> Counter:
    """Each neighbourhood's count: the chosen options whose palette is in it."""
    pal = Counter(o["target"] for o in chosen)
    return Counter({p: sum(pal[q] for q in group) for p, group in near.items()})


def score(chosen: list[dict[str, Any]], near: dict[str, frozenset[str]], order: list[int]):
    """A choice's value at each of `STAGES` (`chosen` one option per scene, `order` each
    one's place in its scene's list)."""
    fam = loads(chosen, near)
    pal = Counter(o["target"] for o in chosen)
    return (
        max(pal.values(), default=0),
        max(fam.values(), default=0),
        sum(n * n for n in fam.values()),
        sum(n * n for n in pal.values()),
        sum(o["tier"] == "okay" for o in chosen),
        sum(o["kind"] != "original" for o in chosen),
        sum(order),
    )


def assign(all_scenes: list[dict[str, Any]], near: dict[str, frozenset[str]]) -> list[int]:
    """Each scene's chosen option (its index), minimizing `STAGES` in order, exactly: one
    integer program per stage, every earlier stage held at its optimum."""
    import numpy as np
    from scipy.optimize import Bounds, LinearConstraint, milp

    opts = [(s, i, o) for s, sc in enumerate(all_scenes) for i, o in enumerate(sc["options"])]
    nx = len(opts)
    palettes = sorted({o["target"] for _, _, o in opts})
    fams = palettes
    # (variables: x per option; then per neighbourhood and per palette, one binary per
    # possible count k, "count >= k", so a squared count is the sum of 2k - 1 over them;
    # then the two maxima)
    cap_f = {
        g: sum(any(o["target"] in near[g] for o in sc["options"]) for sc in all_scenes)
        for g in fams
    }
    cap_p = {
        p: sum(any(o["target"] == p for o in sc["options"]) for sc in all_scenes) for p in palettes
    }
    cols: list[tuple[str, Any, int]] = [("x", j, 0) for j in range(nx)]
    cols += [("f", g, k) for g in fams for k in range(1, cap_f[g] + 1)]
    cols += [("p", p, k) for p in palettes for k in range(1, cap_p[p] + 1)]
    cols += [("Mf", None, 0), ("Mp", None, 0)]
    index = {c: n for n, c in enumerate(cols)}
    nv = len(cols)
    rows: list[np.ndarray] = []
    lo: list[float] = []
    hi: list[float] = []

    def add(coef: dict[int, float], low: float, high: float) -> None:
        r = np.zeros(nv)
        for k, v in coef.items():
            r[k] += v
        rows.append(r)
        lo.append(low)
        hi.append(high)

    for s in range(len(all_scenes)):
        add({index[("x", j, 0)]: 1 for j, (t, _, _) in enumerate(opts) if t == s}, 1, 1)
    for kind, keys, of, cap, top in (
        ("f", fams, lambda o, g: o["target"] in near[g], cap_f, "Mf"),
        ("p", palettes, lambda o, g: o["target"] == g, cap_p, "Mp"),
    ):
        for g in keys:
            members = [index[("x", j, 0)] for j, (_, _, o) in enumerate(opts) if of(o, g)]
            steps = [index[(kind, g, k)] for k in range(1, cap[g] + 1)]
            # (the count equals the steps taken; and it is at most the maximum)
            add({**{m: 1 for m in members}, **{st: -1 for st in steps}}, 0, 0)
            add({**{m: 1 for m in members}, index[(top, None, 0)]: -1}, -np.inf, 0)
    objectives = []
    for stage in range(len(STAGES)):
        c = np.zeros(nv)
        if stage == 0:
            c[index[("Mp", None, 0)]] = 1
        elif stage == 1:
            c[index[("Mf", None, 0)]] = 1
        elif stage == 2:
            for g in fams:
                for k in range(1, cap_f[g] + 1):
                    c[index[("f", g, k)]] = 2 * k - 1
        elif stage == 3:
            for p in palettes:
                for k in range(1, cap_p[p] + 1):
                    c[index[("p", p, k)]] = 2 * k - 1
        else:
            for j, (_, i, o) in enumerate(opts):
                c[index[("x", j, 0)]] = (
                    o["tier"] == "okay"
                    if stage == 4
                    else o["kind"] != "original"
                    if stage == 5
                    else i
                )
        objectives.append(c)
    upper = np.ones(nv)
    upper[index[("Mf", None, 0)]] = upper[index[("Mp", None, 0)]] = len(all_scenes)
    bounds = Bounds(np.zeros(nv), upper)
    integrality = np.ones(nv)
    held: list[tuple[np.ndarray, float]] = []
    result = None
    for c in objectives:
        constraints = [LinearConstraint(np.array(rows), lo, hi)]
        for prev, best in held:
            constraints.append(LinearConstraint(prev.reshape(1, -1), -np.inf, best + 0.5))
        result = milp(c, constraints=constraints, integrality=integrality, bounds=bounds)
        if not result.success:
            raise SelectionError(f"the assignment found no solution: {result.message}")
        held.append((c, float(round(result.fun))))
    x = result.x
    chosen = [-1] * len(all_scenes)
    for j, (s, i, _) in enumerate(opts):
        if x[index[("x", j, 0)]] > 0.5:
            chosen[s] = i
    return chosen


def explain(
    all_scenes: list[dict[str, Any]], chosen: list[int], near: dict[str, frozenset[str]]
) -> list[str]:
    """Each scene's reason: the only option, or, per alternative, the first of `STAGES`
    swapping to it alone would make worse, and the count it would raise."""
    picked = [sc["options"][i] for sc, i in zip(all_scenes, chosen, strict=True)]
    base = score(picked, near, chosen)
    before = loads(picked, near)
    pal = Counter(o["target"] for o in picked)
    out = []
    for s, sc in enumerate(all_scenes):
        if len(sc["options"]) == 1:
            out.append("its only acceptable option")
            continue
        parts = []
        for i, o in enumerate(sc["options"]):
            if i == chosen[s]:
                continue
            trial = picked[:s] + [o] + picked[s + 1 :]
            value = score(trial, near, chosen[:s] + [i] + chosen[s + 1 :])
            stage = next(n for n, (a, b) in enumerate(zip(value, base, strict=True)) if a != b)
            if stage in (1, 2):
                after = loads(trial, near)
                # (the neighbourhood it crowds most: the largest count the swap raises)
                g = max((p for p in after if after[p] > before[p]), key=lambda p: (after[p], p))
                parts.append(
                    f"{o['target']} would lift {g}'s neighbourhood to {after[g]} ({STAGES[stage]})"
                )
            elif stage in (0, 3):
                parts.append(
                    f"{o['target']} would lift {o['target']} to {pal[o['target']] + 1} "
                    f"({STAGES[stage]})"
                )
            else:
                parts.append(f"{o['target']} ties on spread, loses on {STAGES[stage]}")
        out.append("; ".join(parts))
    return out


#: The hue histogram's bins (10 degrees each), the circular blur's width in bins, and the
#: chroma below which a pixel counts as grey (`colour_match.GREY_CHROMA`), its weight.
HUE_BINS = 36
HUE_BLUR = 1.5


def option_picture(option: dict[str, Any], finals: Path) -> Path:
    """The picture an option already has: an original's master, a new palette's 1280x720
    redraw in its fit folder."""
    if option["kind"] == "original":
        return finals / option["master"]["picture"]
    return Path(option["folder"]) / "redraw" / f"{option['id']}.png"


def hues(picture: Path) -> list[float]:
    """A picture's colour: a chroma-weighted CIELAB hue histogram (`HUE_BINS`), then a
    last bin for its grey pixels (each weighted `GREY_CHROMA`), summing to 1: do two
    palettes read alike? `repalette.look` adds texture, for whether two pictures do."""
    import numpy as np

    from fractal_wallpapers import colour_match

    lab = colour_match.picture_lab(picture)
    chroma = np.hypot(lab[:, 1], lab[:, 2])
    hue = np.degrees(np.arctan2(lab[:, 2], lab[:, 1])) % 360
    chromatic = chroma > colour_match.GREY_CHROMA
    h = np.zeros(HUE_BINS + 1)
    np.add.at(h, (hue[chromatic] // (360 / HUE_BINS)).astype(int), chroma[chromatic])
    h[HUE_BINS] = (~chromatic).sum() * colour_match.GREY_CHROMA
    return [round(float(v), 5) for v in h / h.sum()]


def palette_looks(all_scenes: list[dict[str, Any]], finals: Path, cache: Path, log=print):
    """Each palette's look in the rendered frames, `{palette: histogram}`: the mean of
    `hues` over every acceptable option drawn in it (amendment 7293 and Matt's answer
    7308: alike is measured on the renders, not the target pictures), the hue part blurred
    circularly (`HUE_BLUR`) so a bin edge never splits two near hues. Each picture's
    `hues` is cached in `cache`, keyed by its path."""
    import numpy as np

    stored = _read_json(cache) if cache.is_file() else {}
    pooled: dict[str, list[list[float]]] = {}
    for sc in all_scenes:
        for o in sc["options"]:
            picture = option_picture(o, finals)
            key = picture.as_posix()
            if key not in stored:
                if not picture.is_file():
                    raise SelectionError(f"no picture {picture} to read {o['target']} from")
                if len(stored) % 20 == 0:
                    log(f"reading hues ({len(stored)} pictures so far)")
                stored[key] = hues(picture)
            pooled.setdefault(o["target"], []).append(stored[key])
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(stored, indent=0) + "\n", encoding="utf-8", newline="\n")
    reach = int(3 * HUE_BLUR) + 1
    kernel = np.exp(-0.5 * (np.arange(-reach, reach + 1) / HUE_BLUR) ** 2)
    kernel /= kernel.sum()
    out = {}
    for name, rows in pooled.items():
        h = np.mean(rows, axis=0)
        blurred = sum(
            w * np.roll(h[:HUE_BINS], i)
            for i, w in zip(range(-reach, reach + 1), kernel, strict=True)
        )
        out[name] = np.append(blurred, h[HUE_BINS])
    return out


def distances(looks: dict[str, Any]) -> dict[tuple[str, str], float]:
    """Every pair of palettes' distance, both ways: 1 less their histograms' overlap (0
    the same colours, 1 none shared)."""
    import numpy as np

    names = sorted(looks)
    out = {}
    for i, a in enumerate(names):
        for b in names[i + 1 :]:
            d = round(1 - float(np.minimum(looks[a], looks[b]).sum()), 3)
            out[(a, b)] = out[(b, a)] = d
    return out


def copies(master: dict[str, Any]) -> bool:
    """Whether an original master is already at the spp 161's rule gives it: ss3; or what
    its own probe chose (`target_finals.choose`), or one stepped down from an overrun;
    with no probe logged, its drawing's wall clock, scaled to the next supersample up,
    past the slack budget."""
    from fractal_wallpapers.target_finals import BUDGET, SLACK, SUPERSAMPLES, choose

    ss = int(master["supersample"])
    if ss == SUPERSAMPLES[0] or master.get("overran"):
        return True
    if master.get("probe_seconds"):
        return choose(master["probe_seconds"], BUDGET) <= ss
    wall = master.get("wall_seconds")
    if not wall:
        return False
    return wall * ((ss + 1) / ss) ** 2 > BUDGET * SLACK


def _log(out_root: Path) -> Path:
    from fractal_wallpapers.target_finals import LOG_NAME

    return out_root / LOG_NAME


def _append(out_root: Path, row: dict[str, Any]) -> None:
    jsonl.append(_log(out_root), [row])


def _added(entry: dict[str, Any]) -> dict[str, Any]:
    """What the selection adds to a file's log row."""
    return {
        "tier": entry["tier"],
        "selected_by": entry["selected_by"],
        "scene": entry["scene"],
        "why": entry.get("why", ""),
    }


def copy_original(entry: dict[str, Any], finals: Path, out_root: Path) -> dict[str, Any]:
    """An original master copied into the selection: its png, its map folder and its log
    row with `_added` and `copied_from`; the row (appended to the log)."""
    master = entry["master"]
    name = file_name(entry)
    source = finals / master["picture"]
    if not source.is_file():
        raise SelectionError(f"no master {source}")
    out_root.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, out_root / name)
    row = dict(master)
    maps = finals / "maps" / Path(master["picture"]).stem
    if maps.is_dir():
        shutil.copytree(maps, out_root / "maps" / Path(name).stem, dirs_exist_ok=True)
        if master.get("colormap_file"):
            row["colormap_file"] = f"maps/{Path(name).stem}/{Path(master['colormap_file']).name}"
    row.update({"picture": name, **_added(entry)})
    row["copied_from"] = f"{finals.name}/{master['picture']}"
    _append(out_root, row)
    return row


def draw_row(entry: dict[str, Any]) -> dict[str, Any]:
    """A `target_finals` manifest row for an option drawn from its fit folder; `log`
    carries what the selection adds to its log row."""
    extra = _added(entry)
    if entry["kind"] == "repalette":
        extra["palette_map"] = entry["map"]
        return {
            "picker": entry["selected_by"],
            "key": entry["key"],
            "mode": entry["mode"],
            "target": entry["target"],
            "folder": Path(entry["folder"]).as_posix(),
            "id": entry["id"],
            "log": extra,
        }
    master = entry["master"]
    if not master.get("plan") or not master.get("draft"):
        raise SelectionError(f"{file_name(entry)}: below its spp and no fit folder to redraw")
    return {
        "picker": master["picker"],
        "key": master["key"],
        "mode": master["style"],
        "target": master["target"],
        "folder": Path(master["plan"]).parent.as_posix(),
        "id": master["draft"],
        "log": extra,
    }


def save_map(source: Path, out_root: Path, file: str) -> str:
    """An alternate's colormap copied into the selection's own `maps/<stem>/`, where a
    selected file's is; its path from `out_root`. A source gone since leaves the copy
    already there standing."""
    saved = out_root / "maps" / Path(file).stem / source.name
    if source.is_file():
        saved.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, saved)
    elif not saved.is_file():
        raise SelectionError(f"{file}: no colormap {source} and no saved copy")
    return saved.relative_to(out_root).as_posix()


def alternate_row(
    entry: dict[str, Any],
    finals: Path,
    out_root: Path,
    earlier: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """An option not chosen, with all that draws it (`redraw_alternate`), its colormap
    saved under `out_root` (`save_map`; `colormap_file` is that path): an original's whole
    master log row; a new palette's recipe and location, read from its fit folder or, once
    that is gone, from its `earlier` row (`earlier_rows`). `master`, `folder` and a recipe's
    `plan` say where it came from; nothing reads them to draw."""
    file = file_name(entry)
    row = {
        "scene": entry["scene"],
        "file": file,
        "kind": entry["kind"],
        "mode": entry["mode"],
        "key": entry["key"],
        "target": entry["target"],
        "tier": entry["tier"],
        "selected_by": entry["selected_by"],
    }
    if entry["kind"] == "original":
        row["master"] = f"{finals.as_posix()}/{entry['master']['picture']}"
        row["recipe"] = dict(entry["master"])
        if entry["master"].get("colormap_file"):
            source = finals / entry["master"]["colormap_file"]
            row["recipe"]["colormap_file"] = save_map(source, out_root, file)
        return row
    folder = Path(entry["folder"])
    row.update({"palette_map": entry["map"], "folder": folder.as_posix(), "id": entry["id"]})
    recipe = folder / "recipe.json"
    if recipe.is_file():
        full = _read_json(recipe)
        keep = ("mode", "target", "colormap", "map", "split", "knobs", "sets")
        row["recipe"] = {k: full[k] for k in keep if k in full}
        # (the pass's target pictures are deleted: the recipe names the saved palette, 172)
        from fractal_wallpapers import repalette

        saved = repalette.target_palette(full["target"])
        if saved is not None:
            row["recipe"]["target"] = repalette.target_ref(saved)
        for planned in jsonl.read(folder / "plan.jsonl"):
            if planned.get("id") == entry["id"]:
                row["location"] = planned["location"]
    elif earlier and earlier.get("id") == entry["id"]:
        row.update({k: earlier[k] for k in ("recipe", "location") if k in earlier})
        row["recipe"] = dict(row.get("recipe") or {})
    if "location" not in row or not row.get("recipe", {}).get("colormap"):
        raise SelectionError(f"{file}: no recipe and location in {folder} or an earlier row")
    source = folder / "maps" / f"{row['recipe']['colormap']}.json"
    row["recipe"]["colormap_file"] = save_map(source, out_root, file)
    return row


def earlier_rows(out_root: Path) -> dict[str, dict[str, Any]]:
    """By file, what the folder already holds to draw each re-palette option, `{"id",
    "recipe", "location"}`: its log row while it was the chosen one (read before `prune`
    drops it), else its `alternates.jsonl` row."""
    from fractal_wallpapers import repalette

    out = {}
    for r in jsonl.read(_log(out_root)):
        if r.get("palette_map"):
            saved = repalette.target_palette(r["target"])
            recipe = {"mode": r["style"]}
            recipe["target"] = repalette.target_ref(saved) if saved else r["target"]
            recipe |= {k: r[k] for k in ("colormap", "knobs", "sets")}
            out[r["picture"]] = {"id": r["draft"], "recipe": recipe, "location": r["location"]}
    for r in jsonl.read(out_root / ALTERNATES):
        if r["kind"] == "repalette":
            out[r["file"]] = r
    return out


def check_drawable(entries: list[dict[str, Any]]) -> None:
    """Refuse, before a run writes anything, a chosen file whose fit folder is gone: a
    failed drawing would clear the map its alternate's row still redraws from."""
    for e in entries:
        folder = Path(draw_row(e)["folder"])
        if not (folder / "recipe.json").is_file():
            file = file_name(e)
            raise SelectionError(
                f"{file} is chosen now, but its fit folder {folder} is gone: nothing changed. "
                f"`--redraw-alternate {file} --into <dir> --stage final` draws it"
            )


def redraw_alternate(
    row: dict[str, Any], out_root: Path, folder: Path, stage: str = "draft", log=print
):
    """Redraw an alternate (an `alternates.jsonl` row of the selection in `out_root`) from
    that folder alone into a fresh fit folder `folder` at a `palette_fit.STAGES` size: its
    saved colormap copied into `folder/maps`, its location as the plan, scored by the saved
    palette of its target (`repalette.target_palette`; unscored when none is saved);
    `palette_fit.redraw`'s result."""
    from fractal_wallpapers import palette_fit, repalette

    recipe = dict(row.get("recipe") or {})
    if not recipe.get("colormap_file"):
        raise SelectionError(f"{row.get('file')}: its recipe names no colormap file")
    source = out_root / recipe.pop("colormap_file")
    if row.get("kind") == "original":  # (its recipe is its master's log row)
        saved = repalette.target_palette(recipe["target"])
        at, location = recipe["draft"], recipe["location"]
        recipe = {
            "mode": recipe["style"],
            "target": repalette.target_ref(saved) if saved else None,
            "colormap": recipe["colormap"],
            "knobs": recipe.get("knobs") or {},
            "sets": recipe.get("sets") or {},
        }
    elif "location" in row:
        at, location = row["id"], row["location"]
    else:
        raise SelectionError(f"{row.get('file')}: its row carries no location")
    if not source.is_file():
        raise SelectionError(f"{row.get('file')}: no colormap {source}")
    if (folder / "recipe.json").exists():
        raise SelectionError(f"{folder} holds a recipe already: a redraw takes a fresh folder")
    (folder / "maps").mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, folder / "maps" / source.name)
    recipe.setdefault("schema", 1)
    text = json.dumps(recipe, indent=1) + "\n"
    (folder / "recipe.json").write_text(text, encoding="utf-8", newline="\n")
    plan_row = {"id": at, "seed": 0, "source": f"alternate:{row['file']}"}
    plan_row["location"] = location
    jsonl.write(folder / "plan.jsonl", [plan_row])
    return palette_fit.redraw(folder, [at], stage, log=log)


def write_alternates(rows: list[dict[str, Any]], out_root: Path) -> Path:
    path = out_root / ALTERNATES
    jsonl.write(path, rows)
    return path


def plan(chosen: list[dict[str, Any]], out_root: Path):
    """What a run still owes: `(to copy, to draw)`, the chosen options whose file is not
    yet in `out_root`'s log, split by `copies`."""
    done = {r["picture"] for r in jsonl.read(_log(out_root))}
    left = [e for e in chosen if file_name(e) not in done]
    to_copy = [e for e in left if e["kind"] == "original" and copies(e["master"])]
    to_draw = [e for e in left if e not in to_copy]
    return to_copy, to_draw


def refresh(chosen: list[dict[str, Any]], out_root: Path) -> int:
    """Rewrite each logged file's selection fields (`_added`) from the current choice, so
    a row made by an earlier run carries today's tier, scene and why. Rows changed."""
    by_name = {file_name(e): _added(e) for e in chosen}
    rows = jsonl.read(_log(out_root))
    changed = 0
    for r in rows:
        now = by_name.get(r["picture"])
        if now and any(r.get(k) != v for k, v in now.items()):
            r.update(now)
            changed += 1
    if changed:
        jsonl.write(_log(out_root), rows)
    return changed


def prune(chosen: list[dict[str, Any]], out_root: Path, others: list[dict[str, Any]]) -> list[str]:
    """Drop every logged file no longer chosen: its png, its log row and its map folder,
    unless it is one of `others` (the alternates), whose maps stay. The names dropped."""
    wanted = {file_name(e) for e in chosen}
    stems = {Path(n).stem for n in wanted | {file_name(e) for e in others}}
    rows = jsonl.read(_log(out_root))
    gone = [r["picture"] for r in rows if r["picture"] not in wanted]
    for name in gone:
        (out_root / name).unlink(missing_ok=True)
        if Path(name).stem not in stems:
            shutil.rmtree(out_root / "maps" / Path(name).stem, ignore_errors=True)
    if gone:
        jsonl.write(_log(out_root), (r for r in rows if r["picture"] in wanted))
    # (a map folder a killed drawing left for a file no longer an option goes too, and a
    # killed probe's scratch folder; the synced folder can hold an emptied folder a
    # while, refusing its removal: it is named as kept, and the next prune takes it)
    maps = out_root / "maps"
    leftovers = [f for f in sorted(maps.iterdir()) if f.name not in stems] if maps.is_dir() else []
    leftovers += sorted(out_root.glob(".probe-*"))
    for folder in leftovers:
        if folder.is_dir():
            shutil.rmtree(folder, ignore_errors=True)
            if folder.exists():
                time.sleep(HELD_PAUSE)
                shutil.rmtree(folder, ignore_errors=True)
            where = folder.relative_to(out_root).as_posix()
            gone.append(f"{where}/" if not folder.exists() else f"{where}/ (held, kept)")
    return gone


def spread(options: list[dict[str, Any]], near: dict[str, frozenset[str]]) -> list[str]:
    """Printable palette counts of `options`: by palette (most first), then each
    neighbourhood of more than one palette with its count, most crowded first."""
    pal = Counter(o["target"] for o in options)
    order = sorted(pal.items(), key=lambda kv: (-kv[1], kv[0]))
    lines = [f"  {len(pal)} palettes, most {order[0][1] if order else 0}: "]
    lines[0] += ", ".join(f"{p} {n}" for p, n in order)
    load = loads(options, near)
    crowded = sorted(
        ((n, p) for p, n in load.items() if len(near[p]) > 1), key=lambda t: (-t[0], t[1])
    )
    lines.append(
        "  neighbourhoods: "
        + ", ".join(f"{p} (+{', '.join(sorted(near[p] - {p}))}) {n}" for n, p in crowded)
    )
    return lines


def summary(chosen: list[dict[str, Any]], out_root: Path) -> list[str]:
    """Printable lines: the chosen files against the folder (missing ones named), and the
    logged files' counts by tier, by palette and by spp."""
    rows = {r["picture"]: r for r in jsonl.read(_log(out_root))}
    wanted = [file_name(e) for e in chosen]
    missing = [n for n in wanted if n not in rows or not (out_root / n).is_file()]
    extra = sorted(set(rows) - set(wanted))
    have = [rows[n] for n in wanted if n in rows]
    lines = [f"selection: {len(wanted)} files, {len(have)} logged, {len(missing)} missing"]
    lines += [f"  missing: {n}" for n in missing]
    lines += [f"  logged but not chosen (prune drops it): {n}" for n in extra]
    for title, field in (("tier", "tier"), ("palette", "target"), ("spp", "spp")):
        counts = Counter(r.get(field) for r in have)
        order = sorted(counts.items(), key=lambda kv: (-kv[1], str(kv[0])))
        lines.append(f"by {title}: " + ", ".join(f"{k} {n}" for k, n in order))
    made = Counter(("copied" if "copied_from" in r else "drawn") for r in have)
    lines.append("made: " + ", ".join(f"{k} {n}" for k, n in sorted(made.items())))
    return lines


def derive(finals: Path, pickers: Path, picks: Path, out_root: Path, log=print):
    """The selection: `(scenes, chosen per scene, near, dist)`, each chosen option carrying
    its `why`, from the masters' folder, the pickers' root and the saved picks
    (`out_root` holds the hue cache)."""
    from fractal_wallpapers import picker_sources, repalette, target_finals

    choices_path = picks / f"{repalette.FAVORITES}.choices.json"
    if not choices_path.is_file():
        raise SelectionError(f"no saved choices at {choices_path}")
    kept = picker_sources.kept_keys(_read_json(choices_path))
    names = {p[0]: p[1] for p in repalette.PALETTES}
    all_scenes = scenes(
        target_finals.logged(finals), kept, redo_picks(pickers, picks), repalette.FAVORITES, names
    )
    dist = distances(palette_looks(all_scenes, finals, out_root / HUES, log=log))
    near = neighbours(sorted({o["target"] for sc in all_scenes for o in sc["options"]}), dist)
    chosen_at = assign(all_scenes, near)
    whys = explain(all_scenes, chosen_at, near)
    chosen = []
    for sc, i, why in zip(all_scenes, chosen_at, whys, strict=True):
        chosen.append({**sc["options"][i], "why": why})
    return all_scenes, chosen, near, dist
