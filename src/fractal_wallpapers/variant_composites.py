"""Epsilon variant composites (`fractal-wallpapers variants`): an art experiment.

Take a location from the final selection, keep its frame, draw `COUNT` variants of it
nudged along one parameter axis, and lay what they disagree on over a crisp picture of
the location itself. The engine draws and composites every pixel (`fractal-engine
variants`, `engine/src/variants.rs` and its `detail` module); this module chooses the
bases, the axes and the epsilons, and keeps the record. Nothing here is a style, a mode
or a catalog entry, and nothing else reads it.

**Round two** (item 176) never averages. The **base** is the location's own recurrence
drawn once through its final-selection palette by its own smooth rank, a little too
plain on purpose; no nudge moves it. A **detail operator** (`OPERATORS`) builds a layer
only where the other variants differ from the base, and an **ink** (`INKS`) colours
that layer over it, so a region where every variant agrees stays the base, pixel for
pixel. (Round one, item 175, composited the variants themselves: dispersion, winner,
exposure; its kept four still read as blurred, which is why.)

**The recurrence** is `z ← z^d + c + cubic·z³ + memory·z_prev`, the families' own with
two extra terms at zero and a real degree. **The axes** (`AXES`), each nudging one term:

- `c_across` (a Julia location): `c` across the parameter set's boundary at `c`, the
  direction read by probing a ring of points around `c` (`boundary_normal`); `c_along`
  is the same turned a quarter;
- `z0` (a Mandelbrot location): the orbit's start, along the real axis;
- `degree` (both): a real exponent near the integer one, on the principal branch;
- `memory` (both): a Phoenix-style `eps·z_prev` term, the orbit remembering its last step;
- `cubic` (both): the extra `eps·z³` term.

`degree` and `memory` shift the count almost uniformly, so their offset level lines
run parallel (hatching); `z0` and `c_across` move it unevenly, so their bands bend.

**Epsilon** is small: each setting (`SETTINGS`) tunes its own so that one step changes
the escape band (the base's own smooth rank cut into sixteen) on that share of the
samples, read against the base on a small frame (`tune`, a ladder of epsilons drawn in
one engine pass, then a finer one inside the bracket). `above` is one step past the
range, drawn only where a combination needs it. The `COUNT` variants sit at `-2..2`
steps of epsilon, the base in the middle, but for `z0`, which sits at `0..4`
(`ONE_SIDED`): under an even degree `±z0` give the same first step. Its steps are
spaced `k^(1/d)` (`reach`), so its neighbouring pairs change alike.

**The record** is `composites.jsonl` in the output folder, a row per picture with the
whole join: base, axis, direction, setting, epsilon, the variants as drawn, operator,
mode, ink and their parameters, resolution, and the engine's reading of the picture,
its base's, and the share of pixels the layer changed. `crisp` says the composite reads
at least as sharp as its base. `matrix` draws every base's axes at every setting small
(`LOW`); `finals` redraws chosen keys at `FINAL`; `picker` writes the manifest Matt picks
from, a row per picture and one per base (`<base>__base`).

**What 176 learned running it.** At a 2-5% neighbour change the differing samples sit
mostly in the filaments, where any layer reads as grit, so `CALM` lets a layer strike only
the calmest share of the escaped frame. `interference` counts its fringes per the farthest
variant's median shift over calm ground, so one epsilon reads alike on every frame. The
count stays `f64`: in `f32` a deep frame's shift was a few rounding steps and the layer
drew the lattice. Under `relief` a base sample beside a struck one is not the base's bit for
bit, since it lights both sides of a ridge, the set's edge included. The engine's cycle
check is looser here than the families' (`CYCLE` in `engine/src/variants.rs`): at `1e-24` a
near-parabolic Julia basin ran every interior sample to the cap, 2.6x slower for the same
interior share.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from fractal_wallpapers import engine, final_selection, jsonl

SCHEMA = 2
#: Variants per composite, the base among them.
COUNT = 5
#: Each setting's share of samples whose escape band one step of epsilon changes. Matt's
#: round-two ruling: roughly 2-5% (round one tuned to 30%, and its keeps still blurred).
SETTINGS = {"fine": 0.02, "bold": 0.05}
#: One step past the range, for a combination that needs it; recorded as its own setting.
ABOVE = {"above": 0.08}
#: The tuning frame: small and unsupersampled.
TUNE = (200, 125)
#: The coarse ladder's epsilons, then how many the finer one holds inside the bracket.
#: From 1e-16: at 1e-13, `memory` on four of 176's deep Mandelbrot frames (width ~1e-7)
#: already changed 2-9% of the bands, so the ladder ran to its floor.
LADDER = tuple(10.0**k for k in range(-16, 0))
FINE_STEPS = 8
#: The iteration cap, whatever the record's: the variants are drawn five at a time.
MAXITER_CAP = 20000
#: The matrix's size, and the finals'.
LOW = ((320, 200), 2)
FINAL = ((1280, 800), 2)
#: The record's name, and the tuned epsilons', in an output folder.
RECORD = "composites.jsonl"
EPSILONS = "epsilons.jsonl"
#: How many times the base walks its palette over its rank (folded back each time).
BASE_CYCLES = 1.0

#: The share of the frame, calmest first, a layer may strike (the engine's `calm`): at a
#: small epsilon the filaments change chaotically, and a layer there reads as grit
#: (176's pilot), so the detail is kept to the plain ground it is for.
CALM = 0.7
#: How hard a layer that fills its ground strikes: `interference` covers most of the calm
#: ground, and at the line operators' 0.8 it buried the base (176's pilot).
FILLING = 0.5
#: The detail operators: a name, and the engine's operator, mode and parameters.
#: `interference`'s cycles are fringes per typical shift (the engine scales them).
OPERATORS: dict[str, tuple[str, str, dict[str, Any]]] = {
    "stack": ("stack", "smooth", {"cycles": 24.0, "line": 1.0, "calm": CALM}),
    "fringe": ("fringe", "smooth", {"cycles": 12.0, "calm": CALM}),
    "interference": (
        "interference",
        "smooth",
        {"cycles": 1.0, "calm": CALM, "strength": FILLING},
    ),
    "interference_fine": (
        "interference",
        "smooth",
        {"cycles": 3.0, "calm": CALM, "strength": FILLING},
    ),
    "interference_stripe": (
        "interference",
        "stripe",
        {"cycles": 1.0, "calm": CALM, "strength": FILLING},
    ),
    "edge_exposure": ("edge_exposure", "edges", {"line": 2.0}),
    # Round B (176's spare time): the strongest operator's strengths and channels, the
    # calm mask off, denser hatching, and two layers in one picture (`over`).
    "interference_soft": (
        "interference",
        "smooth",
        {"cycles": 1.0, "calm": CALM, "strength": 0.3},
    ),
    "interference_bold": (
        "interference",
        "smooth",
        {"cycles": 1.0, "calm": CALM, "strength": 0.8},
    ),
    "interference_open": ("interference", "smooth", {"cycles": 1.0, "strength": FILLING}),
    "interference_edges": (
        "interference",
        "edges",
        {"cycles": 1.0, "calm": CALM, "strength": FILLING},
    ),
    "stack_dense": ("stack", "smooth", {"cycles": 48.0, "line": 1.0, "calm": CALM}),
    "engraved_satin": (
        "interference",
        "smooth",
        {
            "cycles": 1.0,
            "calm": CALM,
            "strength": FILLING,
            "over": [
                {
                    "operator": "stack",
                    "mode": "smooth",
                    "cycles": 24.0,
                    "ink": "colour",
                    "ink_colour": [0.98, 0.95, 0.86],
                    "strength": 0.8,
                    "calm": CALM,
                },
            ],
        },
    ),
    # Round C: round B's gold contours over the satin.
    "gilded_satin": (
        "interference",
        "smooth",
        {
            "cycles": 1.0,
            "calm": CALM,
            "strength": FILLING,
            "over": [
                {
                    "operator": "stack",
                    "mode": "smooth",
                    "cycles": 24.0,
                    "ink": "colour",
                    "ink_colour": [0.96, 0.80, 0.42],
                    "strength": 0.8,
                    "calm": CALM,
                },
            ],
        },
    ),
}
#: The inks: how the layer is coloured. `colour` is its own (a warm white); `darken`
#: and `lighten` shade the base's own palette; `shift` steps along it; `hues` screens
#: each variant's hue over it; `gold` and `ink` are two more colours of its own (round B);
#: `mirror` takes the base palette's colour from its other end (round C); `relief` lights
#: the layer as a height field, its folds embossed (round D).
INKS: dict[str, dict[str, Any]] = {
    "colour": {"ink": "colour", "ink_colour": [0.98, 0.95, 0.86]},
    "darken": {"ink": "darken"},
    "lighten": {"ink": "lighten"},
    "shift": {"ink": "shift"},
    "mirror": {"ink": "mirror"},
    "relief": {"ink": "relief"},
    "hues": {"ink": "hues"},
    "gold": {"ink": "colour", "ink_colour": [0.96, 0.80, 0.42]},
    "ink": {"ink": "colour", "ink_colour": [0.04, 0.04, 0.08]},
}
#: The axes each kind of location is nudged along, leads first.
AXES = {
    "dynamical": ("c_across", "degree", "memory"),
    "parameter": ("z0", "degree", "memory"),
}
#: Every axis `variants` knows, the drawn ones and the spares.
KNOWN_AXES = ("c_across", "c_along", "z0", "degree", "memory", "cubic")
#: The axes a plane can move: `c` is the pixel on the parameter plane and `z0` on the
#: dynamical one, so neither nudges there.
PLANE_AXES = {
    "dynamical": ("c_across", "c_along", "degree", "memory", "cubic"),
    "parameter": ("z0", "degree", "memory", "cubic"),
}
#: Axes whose variants run one way from the location rather than centred on it.
ONE_SIDED = ("z0",)
#: The bases: a name and the final-selection picture whose frame and palette it takes.
#: Chosen (item 176) from the 121 non-phoenix frames by the plain base's flat share (the
#: engine's `flat` reading, the top 48) and then by eye, for smooth ground beside
#: structure and for spread of palette and plane; the last three on each plane are round
#: one's (item 175) kept locations.
BASES: dict[str, str] = {
    "spark_aqua": "flame_wisp_spark__Aquamarine_Sea__flame_wisp_spark__049.png",
    "veils_coral": "soft_veils__Coral_Flame__veils_coral__023.png",
    "veils_verdigris": "soft_veils__Verdigris_Foam__veils_verdigris__035.png",
    "star_f": "veil_star__F__star_F__016.png",
    "mosaic_chalcedony": "tri_mosaic__Chalcedony__mosaic_council__001.png",
    "dew_amber": "dew_bloom__Amber_Signal__dew_orchid__018.png",
    "plumes_midnight": "feather_plumes__Midnight_Cobalt__plumes_midnight__020.png",
    "storm_coral": "storm_clouds__Coral_Flame__storm_coral__022.png",
    "plumes_gold": "feather_plumes__gold__plumes_gold__022.png",
    "shards_mardeline": "veil_shards__mardeline__shards_mardeline__019.png",
    "plume_orchid": "plume_wash__Orchid_Furnace__plume_orchid__121.png",
    "paper_cobalt": "paper_layers__Cobalt_Furnace__paper__040.png",
    "netted_midnight": "netted_leaves__Midnight_Cobalt__netted_midnight__012.png",
    "webs_orchid": "copper_webs__Orchid_Furnace__webs_orchid__004.png",
    "layers_verdigris": "paper_layers__Verdigris_Foam__layers_verdigris__027.png",
    "frost_fv": "frost_stipple__Verdigris_Foam__fv_t04.png",
    "frost_orchid": "flame_wisp_frost__Orchid_Furnace__frost_orchid__013.png",
    "frost_midnight": "flame_wisp_frost__Midnight_Cobalt__frost_midnight__007.png",
    "grain_cobalt": "grain_fans__Cobalt_Furnace__grain__204_after.png",
    "webs_council": "copper_webs__council__webs_council__000.png",
    # A second pass down the same flat ranking (ranks 21-60), drawn with the operators and
    # inks the first twenty settled on.
    "veils_orchid": "soft_veils__Orchid_Furnace__orchid__055.png",
    "dew_aqua": "dew_bloom__Aquamarine_Sea__dc_t28.png",
    "fans_aqua": "grain_fans__Aquamarine_Sea__fans_verdigris__013.png",
    "plumes_cyan": "feather_plumes__High_Cyan,_Low_Gold__feather_plumes__042.png",
    "stipple_midnight": "frost_stipple__Midnight_Cobalt__midnight__026.png",
    "frost_fv_deep": "frost_stipple__Verdigris_Foam__fv_t28.png",
    "plumes_cobalt": "feather_plumes__Midnight_Cobalt__plumes_midnight__021.png",
    "dew_verdigris": "dew_bloom__Verdigris_Foam__verdigris__279.png",
    "frost_gold": "flame_wisp_frost__Gold_Moss__frost_F__006.png",
    "dew_coral": "dew_bloom__Coral_Flame__dc_t11.png",
    "packing_midnight": "bronze_packing__Midnight_Cobalt__bm_t04.png",
    "mosaic_orchid": "tri_mosaic__Orchid_Furnace__tri_mosaic__025.png",
    "netted_cobalt": "netted_leaves__Midnight_Cobalt__netted_midnight__010.png",
    "shards_coral": "veil_shards__Coral_Flame__shards_coral__007.png",
}
#: New bases: high-ranked locations of the default published gallery (`gallery`), none in
#: the final selection, each drawn in a final-selection picture's palette: a name, the
#: gallery row's key, and that picture. Chosen as `BASES` were, by the plain base's flat
#: share among the top-ranked rows and then by eye.
GALLERY_BASES: dict[str, tuple[str, str]] = {
    "g_bubbles": ("b6bfddcec3bc4ea4", "copper_webs__Azure_Ember__copper_webs__082.png"),
    "g_eye": ("4f1df14e88351d52", "copper_webs__Rose_Furnace__md_copper__045.png"),
    "g_quartic": ("92ba51bb458bfb31", "bronze_packing__Gold_Moss__bm_t23.png"),
    "g_lace": ("7e312206457ba5b2", "frost_stipple__Ember_Lantern__co_frost__054.png"),
    "g_seahorse": ("c89e77a38ac9f883", "copper_webs__Scarlet_Lantern__md_copper__059.png"),
    "g_valley": ("1091f629102bbabe", "feather_plumes__Violet_Prism__feather_coral__011.png"),
    "g_minibrot": ("2fa12527ee1742eb", "bronze_packing__Mint_Coal__bm_t31.png"),
    "g_chain": ("a38595e2a65b2dbc", "bronze_packing__High_Cyan,_Low_Gold__bronze_gold__010.png"),
    "g_cross": ("1a6b9f23e0c9f86c", "bronze_packing__Aquamarine_Sea__bm_t09.png"),
    "g_ribbon": ("eaa10a8b2c096c01", "copper_webs__A__webs_A__022.png"),
    "g_drift": ("83564e56a26ff076", "bronze_packing__Midnight_Cobalt__bm_t02.png"),
    "g_arms": ("fb26e820a8653968", "dew_bloom__Coral_Flame__dc_t11.png"),
    "g_star": ("6c4cf96779a825e6", "copper_webs__Chalcedony__copper_webs__069.png"),
    "g_frame": ("c7973abc7b031aca", "grain_fans__Cobalt_Furnace__grain__046.png"),
    "g_tri": ("fc8c049a25ff3d42", "molten_flow__F__f_molten__102.png"),
    "g_quiet": ("e6ccd4034318ef26", "dew_bloom__gold__dew_gold__016.png"),
    "g_wheel": ("8aa08541fd0196b2", "flame_wisp_frost__mardeline__frost_mardeline__004.png"),
    "g_loops": ("738b735264743810", "copper_webs__council__webs_council__000.png"),
    "g_twins": ("8b4e75f1529dff4e", "copper_webs__Verdigris_Foam__copper_verdigris__009.png"),
    "g_garden": ("d8fd4eba7711718a", "copper_webs__Orchid_Furnace__webs_orchid__004.png"),
    # A second pass down the same ranking, each in a palette no base had yet.
    "g_islands": ("e696b870e1b70809", "veil_star__A__star_A__021.png"),
    "g_drifts3": ("dbcc5ed2d292bb28", "pour_cells__gold__pour_gold__021.png"),
    "g_cells": ("49af35c133145bff", "molten_flow__Orchid_Furnace__molten_orchid__000.png"),
    "g_coral3": ("c8f1fd601d125c46", "storm_clouds__Rose_Furnace__storm_midnight__014.png"),
    "g_fan": ("d205ab497685654d", "light_shafts__Verdigris_Foam__light_shafts__024.png"),
    "g_beads": ("17e354d3a344983c", "paper_layers__Coral_Flame__layers_coral__013.png"),
    "g_quad": ("153eb173aebe2b5b", "pour_cells__Cobalt_Furnace__pour_cells__067.png"),
    "g_spokes": ("ebbe56ff4aa89454", "veil_shards__Violet_Prism__shards_orchid__007.png"),
    "g_lens": ("34419174615355fe", "grain_fans__gold__grain_gold__008.png"),
    "g_pent": ("663691a649d387c4", "storm_clouds__Scarlet_Lantern__storm_clouds__006.png"),
    "g_rays": ("0eb454deb04006d0", "tri_mosaic__F__mosaic_F__016.png"),
    "g_loop4": ("8536662ccfd72a6b", "veil_star__Ember_Lantern__co_veil__011.png"),
    "g_whorl": ("9617b2469fdfc586", "molten_flow__Azure_Ember__molten_flow__033.png"),
}


class VariantsError(ValueError):
    """A location or key this experiment cannot read."""


def selection() -> dict[str, dict[str, Any]]:
    """The final selection's log rows, by picture."""
    path = final_selection.root() / "renders.jsonl"
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    return {row["picture"]: row for row in rows}


def location(name: str, picture: str, rows=None) -> dict[str, Any]:
    """One base, read off its final-selection row: frame, recurrence and palette."""
    rows = selection() if rows is None else rows
    if picture not in rows:
        raise VariantsError(f"{picture}: not in the final selection")
    row = rows[picture]
    record = row["location"]
    family, view = record["family"], record["viewport"]
    kind = family["kind"]
    if kind not in ("julia", "mandelbrot", "multibrot"):
        raise VariantsError(f"{picture}: a {kind} location has no axis here")
    return {
        "name": name,
        "picture": picture,
        "plane": "dynamical" if kind == "julia" else "parameter",
        "degree": float(family.get("degree", 2)),
        "c": [float(x) for x in family.get("c", ("0", "0"))],
        "center": [float(view["center_re"]), float(view["center_im"])],
        "width": float(view["width"]),
        "maxiter": min(int(record.get("maxiter") or MAXITER_CAP), MAXITER_CAP),
        "colormap": row["colormap"],
        "colormap_dir": str(final_selection.root() / "maps" / Path(picture).stem),
    }


def gallery() -> dict[str, dict[str, Any]]:
    """The default published gallery's rows (`tentative.DEFAULT`), by key."""
    from fractal_wallpapers.curation import tentative

    path = tentative.gallery_dir(tentative.DEFAULT) / "gallery.jsonl"
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    return {row["key"]: row for row in rows}


def gallery_location(name: str, key: str, palette: str, rows=None, chosen=None) -> dict:
    """A base from a gallery row's location, drawn in a final-selection picture's palette.

    The row's `location` is `[partition, degree, [c], centre re, centre im, width]`; its
    iteration cap is the engine's policy for the width (`engine.maxiter_for`)."""
    rows = gallery() if rows is None else rows
    chosen = selection() if chosen is None else chosen
    if key not in rows:
        raise VariantsError(f"{key}: not in the default gallery")
    if palette not in chosen:
        raise VariantsError(f"{palette}: not in the final selection")
    partition, degree, cs, re, im, width = json.loads(rows[key]["location"])
    family = partition.split(":")[-1]
    if partition.startswith("phoenix") or not family.startswith(("mandelbrot", "multibrot")):
        raise VariantsError(f"{key}: a {partition} location has no axis here")
    plane = "dynamical" if partition.startswith("julia:") else "parameter"
    return {
        "name": name,
        "picture": f"gallery:{key}",
        "plane": plane,
        "degree": float(degree),
        "c": [float(x) for x in cs[0]] if plane == "dynamical" else [0.0, 0.0],
        "center": [float(re), float(im)],
        "width": float(width),
        "maxiter": min(engine.maxiter_for([width])[0], MAXITER_CAP),
        "colormap": chosen[palette]["colormap"],
        "colormap_dir": str(final_selection.root() / "maps" / Path(palette).stem),
    }


def locations(names=None) -> list[dict[str, Any]]:
    """The named bases (every one of `BASES` and `GALLERY_BASES` when none are named)."""
    known = [*BASES, *GALLERY_BASES]
    chosen = known if names is None else list(names)
    for name in chosen:
        if name not in known:
            raise VariantsError(f"{name}: not a base here ({', '.join(known)})")
    rows = selection()
    drawn_from = gallery() if any(name in GALLERY_BASES for name in chosen) else {}
    return [
        location(name, BASES[name], rows=rows)
        if name in BASES
        else gallery_location(name, *GALLERY_BASES[name], rows=drawn_from, chosen=rows)
        for name in chosen
    ]


def recurrence(loc: dict[str, Any]) -> dict[str, Any]:
    """The location's own recurrence."""
    return {"plane": loc["plane"], "c": loc["c"], "degree": loc["degree"]}


def boundary_normal(loc: dict[str, Any]) -> list[float]:
    """The unit direction out of the parameter set at a Julia location's `c`.

    A ring of points around `c` is probed on the parameter plane, growing until it
    holds both escaping and staying points; the normal runs from the stayers' mean to
    the escapers'. A ring that never mixes reads the smooth count's slope instead.
    """
    cx, cy = loc["c"]
    plane = {"plane": "parameter", "degree": loc["degree"]}
    radius, ring = 1e-6, 48
    last = None
    while radius < 0.5:
        points = [
            [
                cx + radius * math.cos(2 * math.pi * k / ring),
                cy + radius * math.sin(2 * math.pi * k / ring),
            ]
            for k in range(ring)
        ]
        counts = engine.variants(
            {"probe": {"recurrence": plane, "points": points, "maxiter": 5000}}
        )["probe"]
        outside = [p for p, m in zip(points, counts, strict=True) if m is not None]
        inside = [p for p, m in zip(points, counts, strict=True) if m is None]
        if outside and inside:
            mean = lambda group, k: sum(p[k] for p in group) / len(group)  # noqa: E731
            dx = mean(outside, 0) - mean(inside, 0)
            dy = mean(outside, 1) - mean(inside, 1)
            return _unit(dx, dy)
        last = (points, counts)
        radius *= 3.0
    points, counts = last
    if any(m is None for m in counts):
        raise VariantsError(f"{loc['name']}: c sits deep inside the set; no boundary near it")
    # All outside: the count rises toward the set, so the normal is down its slope.
    mean_count = sum(counts) / len(counts)
    dx = -sum((m - mean_count) * (p[0] - cx) for p, m in zip(points, counts, strict=True))
    dy = -sum((m - mean_count) * (p[1] - cy) for p, m in zip(points, counts, strict=True))
    return _unit(dx, dy)


def _unit(dx: float, dy: float) -> list[float]:
    length = math.hypot(dx, dy) or 1.0
    return [dx / length, dy / length]


def direction(loc: dict[str, Any], axis: str, normal=None) -> list[float] | None:
    """The axis's unit direction in the complex plane; `None` for the real degree."""
    if axis == "c_across":
        return normal or boundary_normal(loc)
    if axis == "c_along":
        nx, ny = normal or boundary_normal(loc)
        return [-ny, nx]
    if axis == "degree":
        return None
    return [1.0, 0.0]


def steps_of(axis: str) -> range:
    """The variants' steps of epsilon: `-2..2`, or `0..4` one-sided."""
    if axis in ONE_SIDED:
        return range(COUNT)
    return range(-(COUNT // 2), COUNT // 2 + 1)


def reach(axis: str, k: float, degree: float) -> float:
    """How many epsilons step `k` sits from the base.

    `k` everywhere but one-sided `z0`, which sits at `k^(1/d)`: the start enters the
    orbit as `z0^d` (its first step is `z0^d + c`), so even steps would move it as `k^d`
    and each neighbouring pair would change more of the frame than the last (item 176
    measured 5% then 28% at `bold`); at `k^(1/d)` the first step moves by `k·eps^d`, one
    even stride a pair."""
    if axis in ONE_SIDED:
        return k ** (1.0 / degree) if k > 0 else 0.0
    return k


def base_index(axis: str) -> int:
    """Which of the variants is the location itself (step zero)."""
    return list(steps_of(axis)).index(0)


def variants(loc: dict[str, Any], axis: str, eps: float, way, steps=None) -> list[dict[str, Any]]:
    """The recurrences at `steps` (default `steps_of(axis)`) multiples of `eps`."""
    if axis not in KNOWN_AXES:
        raise VariantsError(f"{axis}: not an axis ({', '.join(KNOWN_AXES)})")
    drawn = []
    for k in steps_of(axis) if steps is None else steps:
        r = recurrence(loc)
        offset = reach(axis, k, loc["degree"]) * eps
        if axis == "degree":
            r["degree"] = loc["degree"] + offset
        else:
            moved = [offset * way[0], offset * way[1]]
            if axis in ("c_along", "c_across"):
                r["c"] = [loc["c"][0] + moved[0], loc["c"][1] + moved[1]]
            else:
                r[axis] = moved
        drawn.append(r)
    return drawn


def frame(loc: dict[str, Any], size, supersample: int) -> dict[str, Any]:
    return {
        "center": loc["center"],
        "width": loc["width"],
        "resolution": list(size),
        "supersample": supersample,
        "maxiter": loc["maxiter"],
    }


def ladder(loc: dict[str, Any], axis: str, way, epsilons) -> list[float]:
    """Each epsilon's band change against the base, one step out, in one engine pass."""
    drawn = [recurrence(loc)] + [variants(loc, axis, e, way, steps=(1,))[0] for e in epsilons]
    report = engine.variants({"frame": frame(loc, TUNE, 1), "variants": drawn, "base": 0})
    return report["base_change"][1:]


def crossing(epsilons, readings, target: float) -> tuple[int, int] | None:
    """The first pair of neighbouring rungs whose readings bracket `target`."""
    for i in range(len(epsilons) - 1):
        if readings[i] < target <= readings[i + 1]:
            return i, i + 1
    return None


def tune(loc: dict[str, Any], axis: str, way, target: float) -> tuple[float, float, bool]:
    """The epsilon one step of which changes `target` of the bands; what it read; reached.

    A coarse ladder (`LADDER`) brackets the target, a finer one inside the bracket
    narrows it, and the epsilon is read off between its two rungs, in log epsilon."""
    coarse = list(LADDER)
    readings = ladder(loc, axis, way, coarse)
    if readings[0] >= target:
        return coarse[0], readings[0], False
    found = crossing(coarse, readings, target)
    if found is None:
        return coarse[-1], readings[-1], False
    lo, hi = coarse[found[0]], coarse[found[1]]
    ratio = (hi / lo) ** (1.0 / (FINE_STEPS + 1))
    fine = [lo * ratio**k for k in range(FINE_STEPS + 2)]
    inner = [readings[found[0]]] + ladder(loc, axis, way, fine[1:-1]) + [readings[found[1]]]
    found = crossing(fine, inner, target) or found
    a, b = found
    span = inner[b] - inner[a]
    share = (target - inner[a]) / span if span > 0 else 0.5
    eps = math.exp(math.log(fine[a]) + share * (math.log(fine[b]) - math.log(fine[a])))
    return eps, inner[a] + share * span, True


def key_of(base: str, axis: str, setting: str, operator: str, ink: str) -> str:
    return f"{base}__{axis}__{setting}__{operator}__{ink}"


def base_key(base: str) -> str:
    return f"{base}__base"


def output(loc: dict[str, Any], operator: str, ink: str, path: Path) -> dict[str, Any]:
    """One engine output: a detail operator under an ink (or the base, `operator` None)."""
    common = {"colormap": loc["colormap"], "base_cycles": BASE_CYCLES, "output": str(path)}
    if operator is None:
        return {"mode": "smooth", "operator": "base", **common}
    kind, mode, parameters = OPERATORS[operator]
    return {"mode": mode, "operator": kind, **parameters, **INKS[ink], **common}


def draw_group(
    loc: dict[str, Any],
    axis: str,
    setting: str,
    eps: float,
    way,
    pairs,
    folder: Path,
    size,
    supersample: int,
    suffix: str,
) -> list[dict[str, Any]]:
    """One engine pass: the base and each (operator, ink) for one base, axis and setting.

    The rows, the base's first (written again by every pass; it is the same picture)."""
    drawn = variants(loc, axis, eps, way)
    plain = folder / f"{base_key(loc['name'])}{suffix}"
    outputs = [output(loc, None, "", plain)]
    keys = [base_key(loc["name"])]
    for operator, ink in pairs:
        key = key_of(loc["name"], axis, setting, operator, ink)
        outputs.append(output(loc, operator, ink, folder / f"{key}{suffix}"))
        keys.append(key)
    report = engine.variants(
        {
            "frame": frame(loc, size, supersample),
            "variants": drawn,
            "base": base_index(axis),
            "colormap_dir": loc["colormap_dir"],
            "outputs": outputs,
        }
    )
    under = report["outputs"][0]["reading"]
    rows = []
    for key, (operator, ink), out, written in zip(
        keys, [(None, None), *pairs], outputs, report["outputs"], strict=True
    ):
        row = {
            "schema": SCHEMA,
            "key": key,
            "picture": Path(out["output"]).name,
            "location": {k: loc[k] for k in loc if k != "colormap_dir"},
            "resolution": list(size),
            "supersample": supersample,
            "reading": written["reading"],
        }
        if operator is not None:
            row.update(
                {
                    "axis": axis,
                    "direction": way,
                    "setting": setting,
                    "epsilon": eps,
                    "count": COUNT,
                    "base": base_index(axis),
                    "variants": drawn,
                    "operator": operator,
                    "ink": ink,
                    "output": {k: v for k, v in out.items() if k != "output"},
                    "interior_fraction": report["interior_fraction"],
                    "neighbour_change": report["neighbour_change"],
                    "base_change": report["base_change"],
                    "changed": written["changed"],
                    "base_sharpness": under["sharpness"],
                    "crisp": written["reading"]["sharpness"] >= under["sharpness"],
                    "seconds": report["seconds"],
                }
            )
        rows.append(row)
    return rows


def append(rows: list[dict[str, Any]], folder: Path, name: str = RECORD) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    jsonl.append(folder / name, rows)


def read(folder: Path, name: str = RECORD) -> dict[str, dict[str, Any]]:
    """A folder's record, by key (a later row for a key wins)."""
    path = folder / name
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    return {row["key"]: row for row in rows}


def every_pair(operators=None, inks=None) -> list[tuple[str, str]]:
    """Every (operator, ink) drawn, the named ones only when named; a name neither table
    knows is refused, never dropped."""
    unknown = [o for o in operators or () if o not in OPERATORS]
    unknown += [i for i in inks or () if i not in INKS]
    if unknown:
        raise VariantsError(f"not an operator or ink: {', '.join(unknown)}")
    return [(operator, ink) for operator in (operators or OPERATORS) for ink in (inks or INKS)]


def matrix(
    names, folder: Path, axes=None, settings=None, operators=None, inks=None, log=print
) -> list[dict[str, Any]]:
    """Tune and draw each base's axes (or the named ones) at each setting, small.

    Rows append to the folder's record, so a redrawn group's rows replace the old ones
    on read; the tuned epsilons append to its `EPSILONS`."""
    targets = {**SETTINGS, **ABOVE}
    chosen = list(settings or SETTINGS)
    unknown = [s for s in chosen if s not in targets]
    if unknown:
        raise VariantsError(f"not a setting: {', '.join(unknown)} ({', '.join(targets)})")
    pairs = every_pair(operators, inks)
    strange = [a for a in axes or () if a not in KNOWN_AXES]
    if strange:
        raise VariantsError(f"not an axis: {', '.join(strange)} ({', '.join(KNOWN_AXES)})")
    rows: list[dict[str, Any]] = []
    folder.mkdir(parents=True, exist_ok=True)
    for loc in locations(names):
        normal = boundary_normal(loc) if loc["plane"] == "dynamical" else None
        named = axes or AXES[loc["plane"]]
        for axis in [a for a in named if a in PLANE_AXES[loc["plane"]]]:
            way = direction(loc, axis, normal)
            for setting in chosen:
                eps, reading, reached = tune(loc, axis, way, targets[setting])
                append(
                    [
                        {
                            "schema": SCHEMA,
                            "key": f"{loc['name']}__{axis}__{setting}",
                            "location": loc["name"],
                            "axis": axis,
                            "setting": setting,
                            "direction": way,
                            "epsilon": eps,
                            "change": reading,
                            "target": targets[setting],
                            "reached": reached,
                        }
                    ],
                    folder,
                    EPSILONS,
                )
                group = draw_group(loc, axis, setting, eps, way, pairs, folder, *LOW, ".jpg")
                append(group, folder)
                rows += group
                log(
                    f"{loc['name']} {axis} {setting} eps={eps:.3g} tuned={reading:.3f}"
                    f"{'' if reached else ' (bound)'} neighbours="
                    f"{[round(x, 3) for x in group[1]['neighbour_change']]} "
                    f"{group[1]['seconds']:.1f}s"
                )
    return rows


def finals(keys, source: Path, folder: Path, log=print) -> list[dict[str, Any]]:
    """Redraw the chosen matrix keys at `FINAL`, one engine pass per group, with each
    group's base."""
    known = read(source)
    missing = [k for k in keys if k not in known or "axis" not in known[k]]
    if missing:
        raise VariantsError(f"not a composite in {source / RECORD}: {', '.join(missing)}")
    groups: dict[tuple, list[dict[str, Any]]] = {}
    for key in keys:
        row = known[key]
        groups.setdefault((row["location"]["name"], row["axis"], row["setting"]), []).append(row)
    by_name = {loc["name"]: loc for loc in locations({name: None for name, _, _ in groups})}
    rows = []
    for (name, axis, setting), chosen in groups.items():
        first = chosen[0]
        pairs = [(row["operator"], row["ink"]) for row in chosen]
        group = draw_group(
            by_name[name],
            axis,
            setting,
            first["epsilon"],
            first["direction"],
            pairs,
            folder,
            *FINAL,
            ".png",
        )
        append(group, folder)
        rows += group
        soft = [row["key"] for row in group[1:] if not row["crisp"]]
        log(
            f"{name} {axis} {setting}: {len(group) - 1} in {group[1]['seconds']:.1f}s"
            + (f"; softer than the base: {', '.join(soft)}" if soft else "")
        )
    return rows


def label(row: dict[str, Any]) -> str:
    """A picker row's label: base, axis, operator, coloring (ink) and epsilon, with the
    share of samples neighbouring variants changed as drawn."""
    name = row["location"]["name"]
    if "axis" not in row:
        return f"{name} | the plain base, no detail layer"
    pairs = row.get("neighbour_change") or [0.0]
    lo, hi = min(pairs), max(pairs)
    moved = f"{lo:.0%}" if round(lo, 2) == round(hi, 2) else f"{lo:.0%}-{hi:.0%}"
    soft = "" if row.get("crisp", True) else " | softer than its base"
    return (
        f"{name} | axis {row['axis']} | {row['operator']} | ink {row['ink']} | "
        f"eps {row['epsilon']:.3g} ({row['setting']}: neighbours change {moved}){soft}"
    )


def manifest(folder: Path, name: str, title: str, intro: str) -> dict[str, Any]:
    """The picker: one keep-or-drop row per picture in `folder`'s record, none chosen,
    each base's plain row first among its composites (a base none of whose composites
    the record still holds is left out)."""
    record = read(folder).values()
    drawn_on = {r["location"]["name"] for r in record if "axis" in r}
    rows = sorted(
        (r for r in record if r["location"]["name"] in drawn_on),
        key=lambda r: (r["location"]["name"], "axis" in r, r["key"]),
    )
    return {
        "name": name,
        "title": title,
        "intro": intro,
        "rows": [
            {
                "id": row["key"],
                "label": label(row),
                "kind": "many",
                "options": [{"key": "keep", "image": row["picture"], "label": label(row)}],
            }
            for row in rows
        ],
    }
