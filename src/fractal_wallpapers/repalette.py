"""Redoing target-palette finals in new palettes: the re-palette pass (`style redo-list`).

The goal (Matt, 2026-12-12): the target-palette set over-uses a few colours, so scenes
are redrawn in new palettes to find more good ones in more distinct palettes. A **scene**
is one master under `target_finals.root()`: a mode at a location in a target's colours.

**The redo list is derived, never hand-kept** (`redo_list`), from the masters' log, the
favourites picker's saved choices (`FAVORITES`: at most one keep per palette in a mode)
and its `groups.json` (each tile's palette). It holds, in this order:

1. **over-picked**: a mode row keeping two scenes of one palette (frost_stipple's two
   council keeps) sends the one whose look repeats the set more (`repeats`);
2. **over-cap**: each palette keeps at most `CAP` scenes across the whole set; past it,
   the keeps whose look most repeats another keep of that palette go first, one at a
   time (the nearest pair broken by its more-repeating member, then re-read);
3. **unkept**: every master the favourites picker did not keep.

A keep on the list stays where it is (the masters' folder is never touched); it is also
redrawn. Each scene's state comes from the redo pickers (`PREFIX`, their `scenes.json`
beside the manifest): **pending** (in none), **shown** (in a picker with no saved
choices) or **done** (in a saved one), with the palettes it was drawn in and kept. A
scene with a saved pick is never redone, and its pick reads by `read_pick` (Matt,
2026-12-12): `original` alone keeps the original past the cap, `original` plus a new
palette keeps the original as the better and the new one as an okay second, and a new
palette alone is the better one.

**A look** is a picture's descriptor (`look`): its CIELAB lightness and chroma
percentiles and hue (colour), and its lightness gradients at two scales plus a radial
power spectrum (texture), each feature scaled by its spread over the whole set.

**The palettes** (`PALETTES`) are the website's Popular list (`explorer/popular.json` in
the website repo: Matt's pinned maps first, then by gallery seats), taken in that order
when its picture reads distinct from the ten working targets and from every palette
already taken (`colour_match.match` both ways, `MIN_APART`); each was fitted to one of
Matt's wallpapers in that map. 171 deleted those pictures; their colours are saved in
`TARGETS_FILE` beside the final selection, and a recipe's target names its entry
(`target_ref`, read back by `target_palette`), so a final-selection alternate still
redraws and scores by palette (`final_selection.redraw_alternate`).

**The pass is retired** (172): the final selection (`final_selection.py`) is done, so
the round tooling (`style repalette`, `style redo-list --next`) is gone; the redo list
and `read_pick` stay, as the final selection reads the saved picks through them.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

#: The picker whose saved choices say which masters Matt kept (163).
FAVORITES = "finals_favorites_r1"
#: The most keeps one palette holds across the whole set (Matt, 2026-12-12).
CAP = 5
#: The redo pickers: `artifacts/pickers/<PREFIX><n>/`.
PREFIX = "repalette_r"
#: Two pictures closer than this (`colour_match.match`'s score, the mean of both ways, at
#: 2000 samples) are one palette: the nearest two chromatic working targets, Coral Flame
#: and gold, read 24.9 (A, F and council, three light near-neutrals, read 18 to 30).
MIN_APART = 25.0
#: The new palettes, the website's Popular order (Matt's pinned first, then by seats, then
#: the maps it skipped for overlap): `(map, name, wallpaper)`, the picture one of Matt's
#: wallpapers in that map (164). Passed over: a map a working target is drawn in
#: (Midnight Cobalt, Cobalt Furnace Ultra, Verdigris Foam), one with no wallpaper (Gilded
#: Moss, Pale Fire Rose, Amethyst Veil, Ice Shaft, ...), one under `MIN_APART` from a
#: target or a palette already taken, Emerald Ingot (Matt dropped it from Popular,
#: 2026-09-16), and by eye Cathedral Violet (a third violet) and Amber Gold (Amber
#: Signal's twin).
PALETTES: tuple[tuple[str, str, str], ...] = (
    ("visionary-spires-25", "Aquamarine Sea", "089 Aquamarine Sea Quintic Multibrot.jpg"),
    ("fractal_flowers_abstract_104352_2560x1600", "Azure Ember", "035 Azure Ember Phoenix.jpg"),
    ("wallhaven_wallhaven-6d3zz6", "Ember Lantern", "196 Ember Lantern Quintic Julia.jpg"),
    ("visions-25", "Violet Prism", "017 Violet Prism Quartic Multibrot.jpg"),
    ("Rose Furnace", "Rose Furnace", "059 Rose Furnace Quintic Multibrot.jpg"),
    ("glowdon", "Scarlet Lantern", "003 Scarlet Lantern Julia.jpg"),
    ("Chalcedony", "Chalcedony", "122 Chalcedony Cubic Julia.jpg"),
    ("abstract-3d-wallpapers", "Mint Coal", "081 Mint Coal Julia.jpg"),
    ("rolling", "Spring Lime", "060 Spring Lime Cubic Julia.jpg"),
    ("High Cyan, Low Gold", "High Cyan, Low Gold", "036 High Cyan, Low Gold Sextic Julia.jpg"),
    ("Rose Against Cobalt", "Rose Against Cobalt", "032 Rose Against Cobalt Quintic Multibrot.jpg"),
    ("Amber Signal", "Amber Signal", "124 Amber Signal Quintic Multibrot.jpg"),
    ("cmr.savanna", "Gold Moss", "034 Gold Moss Quintic Julia.jpg"),
    ("02598_asgardrealmofthegods_2560x1600", "Peach Sapphire", "107 Peach Sapphire Phoenix.jpg"),
)
#: The palettes' saved colours under `final_selection.root()`: per map its `target`
#: name, `key` (the `PALETTES` map), deleted `picture` and `hex` / `share`, the
#: picture's `colour_match.palette_colours` (k=8, seed 142).
TARGETS_FILE = "repalette-targets.json"


class RedoError(ValueError):
    """An input the redo list cannot read."""


def pickers_root() -> Path:
    from fractal_wallpapers.paths import under

    return under("pickers")


def targets_path() -> Path:
    from fractal_wallpapers import final_selection

    return final_selection.root() / TARGETS_FILE


def target_ref(entry: dict[str, Any]) -> str:
    """What a recipe's `target` holds for a saved palette: `<TARGETS_FILE>#<target name>`."""
    return f"{TARGETS_FILE}#{entry['target']}"


def target_palette(ref: str, path: Path | None = None) -> dict[str, Any] | None:
    """The saved palette entry `ref` names: a `target_ref`, a `PALETTES` map or name, or
    the deleted picture a pass-era fit folder's `recipe.json` still names (matched by file
    name); None when nothing matches or the file is missing."""
    path = path or targets_path()
    if not path.is_file():
        return None
    name = ref.split("#", 1)[1] if ref.startswith(f"{TARGETS_FILE}#") else ref
    file = ref.replace("\\", "/").rsplit("/", 1)[-1]
    for entry in _read_json(path)["targets"]:
        if name in (entry["target"], entry["key"]) or file == entry["picture"]:
            return entry
    return None


def target_colours(entry: dict[str, Any]) -> list[dict[str, Any]]:
    """A saved palette's colours in `colour_match.palette_colours`' shape
    (`{"lab", "share", "hex"}`), what `colour_match.colour_reads` scores a drawing by."""
    from fractal_wallpapers import colour_match

    rgb = [[int(h[i : i + 2], 16) for i in (1, 3, 5)] for h in entry["hex"]]
    lab = colour_match.lab_of(rgb)
    return [
        {"lab": [round(float(v), 2) for v in lab[i]], "share": s, "hex": h}
        for i, (h, s) in enumerate(zip(entry["hex"], entry["share"], strict=True))
    ]


def scene_id(mode: str, key: str) -> str:
    """A scene's id in the list and the redo pickers' row ids (a mode may be a draft
    style file's path: its stem)."""
    return f"{Path(mode).stem if mode.endswith('.json') else mode}__{key}"


def scenes(finals: Path) -> list[dict[str, Any]]:
    """Every logged master as a scene: `{id, mode, row, key, palette, picture, location}`,
    `row` the favourites picker's row (the mode, a draft's stem)."""
    from fractal_wallpapers.target_finals import logged

    out = []
    for r in logged(finals):
        row = Path(r["style"]).stem if r["style"].endswith(".json") else r["style"]
        out.append(
            {
                "id": scene_id(r["style"], r["key"]),
                "mode": r["style"],
                "row": row,
                "key": r["key"],
                "palette": r["target"],
                "picture": r["picture"],
                "location": r["location"],
            }
        )
    return out


def _gray_features(rgb) -> list[float]:
    """Texture: lightness-gradient percentiles at two scales and a radial power spectrum."""
    import numpy as np

    y = rgb.astype(np.float64) @ np.array([0.2126, 0.7152, 0.0722]) / 255.0
    feats: list[float] = []
    for step in (1, 4):
        g = y[::step, ::step]
        gx, gy = np.diff(g, axis=1)[:-1], np.diff(g, axis=0)[:, :-1]
        mag = np.hypot(gx, gy)
        feats += [float(v) for v in np.percentile(mag, (50, 90))]
    power = np.abs(np.fft.fftshift(np.fft.fft2(y - y.mean()))) ** 2
    h, w = power.shape
    yy, xx = np.mgrid[0:h, 0:w]
    radius = np.hypot((yy - h / 2) / h, (xx - w / 2) / w)
    edges = np.geomspace(0.01, 0.5, 7)
    total = power.sum() or 1.0
    for lo, hi in zip(edges[:-1], edges[1:], strict=True):
        feats.append(math.log10(power[(radius >= lo) & (radius < hi)].sum() / total + 1e-9))
    return feats


def look(picture: Path) -> list[float]:
    """A picture's look: colour (lightness and chroma percentiles, mean hue as a unit
    vector weighted by chroma) and texture (`_gray_features`), read at 320x180: do two
    wallpapers repeat each other? `final_selection.hues` is colour alone, for whether two
    palettes read alike."""
    import numpy as np
    from PIL import Image

    from fractal_wallpapers import colour_match

    with Image.open(picture) as im:
        im.draft("RGB", (640, 360))
        rgb = np.asarray(im.convert("RGB").resize((320, 180), Image.LANCZOS))
    lab = np.asarray(colour_match.lab_of(rgb.reshape(-1, 3)))
    chroma = np.hypot(lab[:, 1], lab[:, 2])
    weight = chroma.sum() or 1.0
    hue = [float((lab[:, 1]).sum() / weight), float((lab[:, 2]).sum() / weight)]
    colour = [float(v) for v in np.percentile(lab[:, 0], (10, 50, 90))]
    colour += [float(v) for v in np.percentile(chroma, (50, 90))] + hue
    return colour + _gray_features(rgb)


def distances(looks: dict[str, list[float]]) -> dict[tuple[str, str], float]:
    """Each pair's distance: features scaled by their spread over `looks`, Euclidean."""
    import numpy as np

    ids = sorted(looks)
    a = np.array([looks[i] for i in ids])
    spread = a.std(axis=0)
    spread[spread == 0] = 1.0
    z = (a - a.mean(axis=0)) / spread
    out = {}
    for i, x in enumerate(ids):
        for j in range(i + 1, len(ids)):
            d = float(np.linalg.norm(z[i] - z[j]))
            out[(x, ids[j])] = out[(ids[j], x)] = round(d, 3)
    return out


def repeats(sid: str, others: list[str], dist: dict[tuple[str, str], float]) -> float:
    """How closely scene `sid` repeats the nearest of `others` (its distance: smaller
    repeats more); infinite with none."""
    near = [dist[(sid, o)] for o in others if o != sid]
    return min(near) if near else math.inf


def over_cap(
    keeps: list[dict[str, Any]], dist: dict[tuple[str, str], float], cap: int = CAP
) -> list[dict[str, Any]]:
    """The keeps past `cap` in each palette, in the order they leave: while a palette
    holds more than `cap`, its nearest two keeps lose the member nearer the rest. Each
    leaving keep carries `repeat`, its distance to the nearest keep still there."""
    out = []
    by_palette: dict[str, list[str]] = {}
    for k in keeps:
        by_palette.setdefault(k["palette"], []).append(k["id"])
    scene = {k["id"]: k for k in keeps}
    for palette in sorted(by_palette):
        left = sorted(by_palette[palette])
        while len(left) > cap:
            pair = min(
                ((a, b) for i, a in enumerate(left) for b in left[i + 1 :]),
                key=lambda p: (dist[p], p),
            )
            # (of the nearest two, the one nearer the rest of the palette's keeps leaves)
            gone = min(
                pair,
                key=lambda s: (repeats(s, [o for o in left if o not in pair], dist), s),
            )
            out.append({**scene[gone], "repeat": dist[pair]})
            left.remove(gone)
    return out


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


#: How a saved repalette pick reads (Matt, 2026-12-12, 166's parked P1), by whether the
#: kept keys hold `original` and whether they hold a new palette.
VERDICTS = {
    # (the three new ones were much worse: the original stays, past the per-palette cap)
    (True, False): "original",
    # (the original is the better, each new one kept an okay second: a lower tier)
    (True, True): "original+second",
    # (a new palette alone is the better one)
    (False, True): "new",
    (False, False): "none",
}


def read_pick(keys: list[str] | set[str], key_map: dict[str, str]) -> dict[str, Any]:
    """One saved repalette row read by the rule (`VERDICTS`): `{"verdict", "better",
    "second", "past_cap"}`, `better` and `second` lists of maps (`"original"` standing
    for the scene's own master; several new ones kept alone are each a better), `past_cap`
    true when the original stays kept whatever its palette's `CAP` count. `key_map` maps
    each candidate key to its map; a key it lacks refuses (a stale choice never reads as a
    quiet verdict). Any finals manifest reads repalette picks through this, as `style
    redo-list` does."""
    keys = set(keys)
    unknown = sorted(k for k in keys if k != "original" and k not in key_map)
    if unknown:
        raise RedoError(f"saved keys {unknown} name no candidate the picker drew")
    new = [key_map[k] for k in sorted(keys) if k != "original"]
    verdict = VERDICTS[("original" in keys, bool(new))]
    better: list[str] = []
    second: list[str] = []
    if verdict == "original":
        better = ["original"]
    elif verdict == "original+second":
        better, second = ["original"], new
    elif verdict == "new":
        better = new
    return {
        "verdict": verdict,
        "better": better,
        "second": second,
        "past_cap": verdict in ("original", "original+second"),
    }


def redo_state(root: Path, picks: Path) -> dict[str, dict[str, Any]]:
    """Each scene a redo picker drew: `{id: {"state", "palettes", "kept", "pickers",
    "verdict", "better", "second"}}`, `state` done (a saved picker showed it: a scene with
    a saved pick is never redone) or shown; `palettes` every map it was drawn in, `kept`
    those Matt kept; `verdict`, `better` and `second` its saved pick read by `read_pick`
    (`None` and empty until saved)."""
    out: dict[str, dict[str, Any]] = {}
    for folder in sorted(root.glob(f"{PREFIX}*/scenes.json")):
        name = folder.parent.name
        drawn = _read_json(folder)
        saved = picks / f"{name}.choices.json"
        chosen = None
        if saved.is_file():
            chosen = {r["id"]: set(r.get("keys") or []) for r in _read_json(saved)["rows"]}
        for row in drawn["rows"]:
            entry = out.setdefault(
                row["id"],
                {
                    "state": "shown",
                    "palettes": [],
                    "kept": [],
                    "pickers": [],
                    "verdict": None,
                    "better": [],
                    "second": [],
                },
            )
            entry["pickers"].append(name)
            for option in row["options"]:
                entry["palettes"].append(option["map"])
            if chosen is not None:
                entry["state"] = "done"
                keys = chosen.get(row["id"], set())
                entry["kept"] += [o["map"] for o in row["options"] if o["key"] in keys]
                try:
                    read = read_pick(keys, {o["key"]: o["map"] for o in row["options"]})
                except RedoError as stale:
                    raise RedoError(f"{name} / {row['id']}: {stale}") from None
                # (a scene saved in two pickers keeps both picks; the later verdict names it)
                entry["verdict"] = read["verdict"]
                entry["better"] += [p for p in read["better"] if p not in entry["better"]]
                entry["second"] += read["second"]
    return out


def redo_list(
    finals: Path, favorites: Path, picks: Path, root: Path | None = None
) -> dict[str, Any]:
    """The redo list: `{"rows": [...], "counts": {...}}`, each row a scene with its
    `reason` (over-picked, over-cap, unkept), `repeat` where one was read, and its
    `state`, `palettes` and `kept` from the redo pickers."""
    from fractal_wallpapers import picker_sources

    all_scenes = scenes(finals)
    choices_path = picks / f"{FAVORITES}.choices.json"
    if not choices_path.is_file():
        raise RedoError(f"no saved choices at {choices_path}")
    choices = _read_json(choices_path)
    groups = _read_json(favorites / "groups.json")
    manifest = _read_json(favorites / "manifest.json")
    kept = picker_sources.kept_keys(choices)
    group_of = {(t["row"], t["key"]): t["group"] for t in groups["tiles"]}
    image_of = {
        (row["id"], o["key"]): favorites / o["image"]
        for row in manifest["rows"]
        for o in row["options"]
    }
    by_cell = {(s["row"], s["key"]): s for s in all_scenes}
    for cell in group_of:
        if cell not in by_cell:
            raise RedoError(f"{FAVORITES} shows {cell[0]}/{cell[1]}, no master logs it")
        if group_of[cell] != by_cell[cell]["palette"]:
            raise RedoError(f"{cell}: groups.json and the log disagree on its palette")
    looks = {
        s["id"]: look(image_of.get((s["row"], s["key"]), finals / s["picture"])) for s in all_scenes
    }
    dist = distances(looks)
    keeps = [s for s in all_scenes if s["key"] in kept.get(s["row"], set())]
    unkept = [s for s in all_scenes if s["key"] not in kept.get(s["row"], set())]
    picked: list[dict[str, Any]] = []
    for row, shared in picker_sources.clashes(choices, groups).items():
        for _palette, keys in shared.items():
            ids = [scene_id(by_cell[(row, k)]["mode"], k) for k in keys]
            mode_mates = [s["id"] for s in keeps if s["row"] == row and s["id"] not in ids]
            # (each is read against the rest of its mode's keeps and its palette's, never
            # against the other of the pair; the one nearer them leaves, the nearest one
            # alone staying)
            mates = mode_mates + [
                s["id"]
                for s in keeps
                if s["palette"] == by_cell[(row, keys[0])]["palette"] and s["id"] not in ids
            ]
            order = sorted(ids, key=lambda s: (repeats(s, mates, dist), s))
            for gone in order[:-1]:
                scene = next(s for s in keeps if s["id"] == gone)
                picked.append({**scene, "repeat": repeats(gone, mates, dist)})
    gone_ids = {s["id"] for s in picked}
    capped = over_cap([s for s in keeps if s["id"] not in gone_ids], dist)
    capped.sort(key=lambda s: (s["repeat"], s["id"]))
    rows = (
        [{**s, "reason": "over-picked"} for s in picked]
        + [{**s, "reason": "over-cap"} for s in capped]
        + [{**s, "reason": "unkept"} for s in sorted(unkept, key=lambda s: s["id"])]
    )
    state = redo_state(root or pickers_root(), picks)
    for r in rows:
        drawn = state.get(r["id"], {})
        r["state"] = drawn.get("state", "pending")
        r["palettes"] = drawn.get("palettes", [])
        r["kept"] = drawn.get("kept", [])
        r["verdict"] = drawn.get("verdict")
        r["better"] = drawn.get("better", [])
        r["second"] = drawn.get("second", [])
    counts = {
        "total": len(rows),
        "over-picked": len(picked),
        "over-cap": len(capped),
        "unkept": len(unkept),
        # (a scene in an unsaved picker counts as pending, Matt, 165: `shown` says how many
        # of them are)
        "pending": sum(r["state"] in ("pending", "shown") for r in rows),
        "shown": sum(r["state"] == "shown" for r in rows),
        "done": sum(r["state"] == "done" for r in rows),
    }
    # (the done scenes' saved picks by `read_pick`'s verdict)
    counts["verdicts"] = {
        v: sum(r["verdict"] == v for r in rows) for v in dict.fromkeys(VERDICTS.values())
    }
    return {"rows": rows, "counts": counts}


def palette_draws(root: Path, picks: Path) -> dict[str, dict[str, int]]:
    """Each map's `{"drawn", "picked", "better", "second"}`: how many scenes every redo
    picker drew in it, how many of those Matt kept in a saved picker's choices, and of
    the kept, how many as the better one and how many as an okay second (`read_pick`)."""
    out: dict[str, dict[str, int]] = {}

    def of(p: str) -> dict[str, int]:
        return out.setdefault(p, {"drawn": 0, "picked": 0, "better": 0, "second": 0})

    for entry in redo_state(root, picks).values():
        for p in entry["palettes"]:
            of(p)["drawn"] += 1
        for p in entry["kept"]:
            of(p)["picked"] += 1
        for p in entry["better"]:
            if p != "original":
                of(p)["better"] += 1
        for p in entry["second"]:
            of(p)["second"] += 1
    return out


def use_table(root: Path, picks: Path) -> list[str]:
    """The palettes' use as printable lines: each `PALETTES` map's draws and saved picks
    across every redo picker, most used first."""
    draws = palette_draws(root, picks)
    lines = [
        "palette use (drawn, picked; use = drawn + picked; a pick is the better one or "
        "an okay second beside a kept original):"
    ]
    order = sorted(
        PALETTES,
        key=lambda p: (
            -(draws.get(p[0], {}).get("drawn", 0) + draws.get(p[0], {}).get("picked", 0)),
            p[1],
        ),
    )
    for m, name, _ in order:
        c = draws.get(m, {"drawn": 0, "picked": 0, "better": 0, "second": 0})
        mark = "  capped" if c["better"] >= CAP else ""
        lines.append(
            f"  {name:20s} drawn {c['drawn']:2d}  picked {c['picked']:2d} "
            f"(better {c['better']:2d}, second {c['second']:2d})  ({m}){mark}"
        )
    return lines
