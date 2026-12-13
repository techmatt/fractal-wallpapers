"""Redoing target-palette finals in new palettes (`style redo-list`, `style repalette`).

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
already taken (`colour_match.match` both ways, `MIN_APART`); the picture each is fitted
to is one of Matt's wallpapers in that map (`target_picture`).

**A round** (`plan_round`) takes the first pending scenes, gives each `PER_SCENE`
palettes it has not been drawn in and that sit clear of its own target (`NEAR_OWN`),
never one holding `CAP` picks as the better (`capped_palettes`, from 167), the
least-used across every redo round first, a use being a draw or a saved pick
(`palette_use`; ties by the less-picked, then a palette this round has not given the
same mode, then popularity), and draws each pair through `style fit`'s target path
(`palette_fit.run`) at the scene's own location: one planned place, calibrated on
itself, redrawn at 1280x720 ss2. A round's plan is held in its fit root (`round.json`);
a re-run draws it again, reusing every drawn pair, and swaps out a palette capped since
the plan (`swap_capped`: an earlier round's picker saved while this one drew, 167) until
the round's own picker is saved.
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
#: New palettes a scene is drawn in per round, and scenes a round takes.
PER_SCENE = 3
SCENES = 20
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
#: A scene is never drawn in a palette this near its own target (the same distance as
#: `MIN_APART`): passing the set-wide cut, Violet Prism still drew 164's Midnight Cobalt
#: scenes almost as they were.
NEAR_OWN = 30.0
#: Each palette's working targets nearer than `NEAR_OWN` (164's `distinct.json`).
NEAR_TARGETS: dict[str, tuple[str, ...]] = {
    "wallhaven_wallhaven-6d3zz6": ("Coral Flame",),
    "visions-25": ("Midnight Cobalt",),
    "Rose Furnace": ("council", "Orchid Furnace"),
    "rolling": ("F",),
    "02598_asgardrealmofthegods_2560x1600": ("mardeline",),
}
#: Where the palettes' pictures are copied, under `paths.drive_sync()`.
TARGETS_DIR = "repalette-targets"


class RedoError(ValueError):
    """An input the redo list cannot read."""


def pickers_root() -> Path:
    from fractal_wallpapers.paths import under

    return under("pickers")


def target_picture(name: str) -> Path:
    """The picture palette `name` (a `PALETTES` map) is fitted to."""
    from fractal_wallpapers.paths import drive_sync

    return drive_sync() / TARGETS_DIR / f"{slug(name)}.jpg"


def slug(text: str) -> str:
    """A key- and file-safe spelling of a map name."""
    out = "".join(c.lower() if c.isalnum() else "_" for c in text)
    while "__" in out:
        out = out.replace("__", "_")
    return out.strip("_")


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
    vector weighted by chroma) and texture (`_gray_features`), read at 320x180."""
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
        # of them are; a round still never redraws one before its picker is saved)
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


def palette_use(root: Path, picks: Path) -> dict[str, int]:
    """Each map's use, what a round spreads: its draws plus its picks, so a palette Matt
    keeps often is drawn less (Matt, 2026-12-12, 165: picks count toward use, not only
    draws)."""
    return {p: n["drawn"] + n["picked"] for p, n in palette_draws(root, picks).items()}


def plan_round(
    rows: list[dict[str, Any]],
    use: dict[str, int],
    palettes: tuple[str, ...],
    n: int = SCENES,
    per: int = PER_SCENE,
    picked: dict[str, int] | None = None,
    capped: frozenset[str] = frozenset(),
) -> list[dict[str, Any]]:
    """The next round: the first `n` pending scenes, each given `per` of `palettes` it
    was never drawn in (nor its own target, nor one `NEAR_TARGETS` puts near it, nor one
    in `capped`), the least used so far first (`use`, draws plus saved picks, this round's
    draws counted as made), ties by the less-picked (`picked`), then a palette this round
    has not given the same mode, then by `palettes`' order."""
    use = dict(use)
    picked = picked or {}
    given: dict[str, set[str]] = {}
    out = []
    for r in [r for r in rows if r["state"] == "pending"][:n]:
        tried = set(r["palettes"])
        free = [
            p
            for p in palettes
            if p not in tried
            and p not in capped
            and p != r["palette"]
            and r["palette"] not in NEAR_TARGETS.get(p, ())
        ]
        if len(free) < per:
            raise RedoError(f"{r['id']}: only {len(free)} palettes left to try")
        mode_had = given.setdefault(r["mode"], set())
        chosen = sorted(
            free,
            key=lambda p: (use.get(p, 0), picked.get(p, 0), p in mode_had, palettes.index(p)),
        )[:per]
        for p in chosen:
            use[p] = use.get(p, 0) + 1
            mode_had.add(p)
        out.append({**r, "new": chosen})
    return out


def capped_palettes(draws: dict[str, dict[str, int]], cap: int = CAP) -> frozenset[str]:
    """The maps whose saved picks hold `cap` scenes as the better one: never drawn again
    (Matt, 2026-12-12, 166's message 7198: the pass exists to spread colours, so a capped
    palette makes room for the rest; an okay second does not count)."""
    return frozenset(p for p, c in draws.items() if c.get("better", 0) >= cap)


def swap_capped(
    planned: list[dict[str, Any]],
    use: dict[str, int],
    palettes: tuple[str, ...],
    picked: dict[str, int] | None = None,
    capped: frozenset[str] = frozenset(),
) -> tuple[list[dict[str, Any]], list[tuple[str, str, str]]]:
    """A held round's plan short of the palettes capped since it was planned (a picker
    saved while the round drew, 167): each capped palette in a scene's `new` is replaced
    by one `plan_round` would give it now (never tried, nor in `new`, nor capped, nor near
    its own target; least used first, `use` counting the swaps as made). The new plan and
    the swaps made, `(scene id, capped map, its replacement)`."""
    use = dict(use)
    picked = picked or {}
    swaps: list[tuple[str, str, str]] = []
    out = []
    for r in planned:
        new = list(r["new"])
        for i, p in enumerate(new):
            if p not in capped:
                continue
            free = [
                q
                for q in palettes
                if q not in r["palettes"]
                and q not in new
                and q not in capped
                and q != r["palette"]
                and r["palette"] not in NEAR_TARGETS.get(q, ())
            ]
            if not free:
                raise RedoError(f"{r['id']}: no uncapped palette left to replace {p}")
            q = min(free, key=lambda q: (use.get(q, 0), picked.get(q, 0), palettes.index(q)))
            new[i] = q
            use[q] = use.get(q, 0) + 1
            swaps.append((r["id"], p, q))
        out.append({**r, "new": new})
    return out, swaps


def plan_next(rows: list[dict[str, Any]], root: Path, picks: Path, n: int = SCENES):
    """`plan_round` over the `PALETTES` short of the capped ones (`capped_palettes`), its
    use and picks read from the redo pickers."""
    draws = palette_draws(root, picks)
    picked = {p: c["picked"] for p, c in draws.items()}
    names = tuple(p[0] for p in PALETTES)
    capped = capped_palettes(draws)
    return plan_round(rows, palette_use(root, picks), names, n=n, picked=picked, capped=capped)


def replan_held(planned: list[dict[str, Any]], root: Path, picks: Path):
    """`swap_capped` over a held round's plan, use and caps read from the redo pickers
    now."""
    draws = palette_draws(root, picks)
    picked = {p: c["picked"] for p, c in draws.items()}
    names = tuple(p[0] for p in PALETTES)
    return swap_capped(
        planned, palette_use(root, picks), names, picked=picked, capped=capped_palettes(draws)
    )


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
        mark = "  capped: drawn no more" if c["better"] >= CAP else ""
        lines.append(
            f"  {name:20s} drawn {c['drawn']:2d}  picked {c['picked']:2d} "
            f"(better {c['better']:2d}, second {c['second']:2d})  ({m}){mark}"
        )
    return lines


def fit_one(job: tuple) -> dict[str, Any]:
    """One scene drawn in one palette: a fit folder holding the scene's location as its
    whole plan, calibrated on it (`palette_fit.run`), then redrawn at 1280x720 ss2."""
    import os

    from fractal_wallpapers import engine, palette_fit

    scene, palette, folder = job
    os.environ.setdefault(engine.THREADS_ENV, str(palette_fit.ENGINE_THREADS))
    pid = f"{folder.name}__000"
    picture = folder / "redraw" / f"{pid}.png"
    base = {"id": scene["id"], "map": palette, "folder": str(folder), "plan_id": pid}
    if picture.is_file():
        return {**base, "status": "ok", "picture": str(picture), "reused": True}
    lines: list[str] = []
    try:
        folder.mkdir(parents=True, exist_ok=True)
        plan = folder / "plan.jsonl"
        if not plan.is_file():
            location = {**scene["location"], "name": pid}
            row = {"id": pid, "seed": 0, "source": f"redo:{scene['id']}", "location": location}
            row["p_spiral"] = None
            plan.write_text(json.dumps(row) + "\n", encoding="utf-8", newline="\n")
        recipe = palette_fit.run(
            folder,
            scene["mode"],
            target_picture(palette),
            count=1,
            seed=0,
            avoid=[],
            calibrate=1,
            log=lines.append,
        )
        drawn = palette_fit.redraw(folder, [pid], "redraw", log=lines.append)
    except Exception as refusal:  # one pair's failure never costs the round
        lines.append(f"failed: {type(refusal).__name__}: {refusal}")
        _write_log(folder, lines)
        return {**base, "status": "failed", "why": f"{type(refusal).__name__}: {refusal}"[-300:]}
    _write_log(folder, lines)
    result = drawn[0] if drawn else {"status": "failed", "why": "nothing drawn"}
    if result.get("status") != "ok":
        return {**base, "status": "failed", "why": result.get("why", "")}
    return {
        **base,
        "status": "ok",
        "picture": str(picture),
        "match": result.get("match", {}).get("score"),
        "vivid": result.get("match", {}).get("vivid"),
        "split": recipe.get("split"),
    }


def _write_log(folder: Path, lines: list[str]) -> None:
    """A pair's fit log beside its drafts (never raising: the result says what happened)."""
    import contextlib

    with contextlib.suppress(OSError):
        (folder / "log.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


TILE = (1280, 720)


def _tile(source: Path, out: Path) -> None:
    from PIL import Image

    if out.is_file():
        return
    out.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(source) as im:
        im.convert("RGB").resize(TILE, Image.LANCZOS).save(out, quality=90)


def build_picker(
    name: str,
    planned: list[dict[str, Any]],
    results: list[dict[str, Any]],
    folder: Path,
    finals: Path,
    names: dict[str, str],
) -> Path:
    """The round's picker in `folder`: a `kind: many` row per scene, its original first as
    the labelled reference (key `original`), then a candidate per palette drawn (key the
    map's `slug`), nothing selected; `scenes.json` beside it says which map each key is,
    which is what `redo_state` reads. The manifest's path."""
    drawn = {(r["id"], r["map"]): r for r in results if r["status"] == "ok"}
    rows, scene_rows = [], []
    for scene in planned:
        sid = scene["id"]
        original = folder / sid / "original.jpg"
        _tile(finals / scene["picture"], original)
        options = [
            {
                "key": "original",
                "image": f"{sid}/original.jpg",
                "label": f"original, for reference: {scene['palette']}",
            }
        ]
        mapped = []
        for p in scene["new"]:
            r = drawn.get((sid, p))
            if not r:
                continue
            key = slug(p)
            _tile(Path(r["picture"]), folder / sid / f"{key}.jpg")
            options.append({"key": key, "image": f"{sid}/{key}.jpg", "label": names.get(p, p)})
            mapped.append({"key": key, "map": p, "folder": r["folder"], "plan_id": r["plan_id"]})
        if not mapped:
            continue
        why = {
            "over-picked": "a second keep of one palette in its mode",
            "over-cap": (f"over the {CAP}-keep cap for {scene['palette']}"),
            "unkept": "not kept",
        }
        rows.append(
            {
                "id": sid,
                "label": f"{scene['row']} · {scene['key']} (was {scene['palette']})",
                "kind": "many",
                "note": why[scene["reason"]],
                "options": options,
            }
        )
        scene_rows.append(
            {
                "id": sid,
                "mode": scene["mode"],
                "key": scene["key"],
                "palette": scene["palette"],
                "reason": scene["reason"],
                "options": mapped,
            }
        )
    if not rows:
        raise RedoError(f"{name}: no scene has a drawn candidate, so no picker is written")
    manifest = {
        "name": name,
        "title": "Re-palette: scenes redrawn in new palettes",
        "intro": (
            "One row per scene from the redo list (`style redo-list`): the original first, "
            "for reference, then the scene at its own location and mode in new palettes from "
            "the website's Popular list. How a pick reads: the original alone keeps it "
            "(past its palette's cap); the original plus a new palette keeps the original "
            "as the better and the new one as an okay second; a new palette alone is the "
            "better one."
        ),
        "rows": rows,
    }
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "manifest.json"
    path.write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8", newline="\n")
    (folder / "scenes.json").write_text(
        json.dumps({"name": name, "rows": scene_rows}, indent=1) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return path


def draw_round(planned: list[dict[str, Any]], fit_root: Path, workers: int, log=print):
    """Every pair of a planned round drawn, `workers` at once (each one engine, never more
    than the render pool's `engine.POOL_WORKERS`)."""
    import concurrent.futures

    from fractal_wallpapers import engine

    workers = max(1, min(workers or engine.POOL_WORKERS, engine.POOL_WORKERS))
    jobs = [
        (scene, p, fit_root / f"{scene['id']}__{slug(p)}")
        for scene in planned
        for p in scene["new"]
    ]
    results = []
    with concurrent.futures.ProcessPoolExecutor(workers) as pool:
        for n, result in enumerate(pool.map(fit_one, jobs), 1):
            results.append(result)
            log(f"{n}/{len(jobs)} {result['id']} in {result['map']}: {result['status']}")
            with (fit_root / "results.jsonl").open("a", encoding="utf-8", newline="\n") as f:
                f.write(json.dumps(result) + "\n")
    return results
