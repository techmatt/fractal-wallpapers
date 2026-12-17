"""Epsilon variant composites (`fractal-wallpapers variants`): an art experiment.

Take a location from the final selection, keep its frame, draw `COUNT` variants of it
nudged along one parameter axis, and composite them into one picture. The engine draws
and composites every pixel (`fractal-engine variants`, `engine/src/variants.rs`); this
module chooses the locations, the axes and the epsilons, and keeps the record. Nothing
here is a style, a mode or a catalog entry, and nothing else reads it.

**The recurrence** is `z ← z^d + c + cubic·z³ + memory·z_prev`, the families' own with
two extra terms at zero and a real degree. **The axes** (`AXES`), each nudging one term:

- `c_along`, `c_across` (a Julia location): `c` along the parameter set's boundary at
  `c`, or across it, the direction read by probing a ring of points around `c`
  (`boundary_normal`);
- `z0` (a Mandelbrot location): the orbit's start, along the real axis;
- `degree` (Mandelbrot): a real exponent near the integer one, on the principal branch,
  so the cut's seams are part of the look;
- `cubic` (both): the extra `eps·z³` term;
- `memory` (both, this item's own axis): a Phoenix-style `eps·z_prev` term, the
  orbit remembering its last step.

**Epsilon** is tuned per location and axis (`tune`): the neighbouring variants' escape
band (the frame's joint smooth rank cut into sixteen bands, the interior one more) should
differ on `TARGET_CHANGE` of the samples, found by bisection in `log eps` on a small
frame. `loose` and `wide` are 3 and 10 times it (`SETTINGS`). The `COUNT` variants sit
at `-2..2` steps of `eps`, centred on the location itself, but for `z0`, which sits at
`0..4` (`ONE_SIDED`): under an even degree `±z0` give the same first step, so a centred
row draws three pictures.

**Modes and operators** (`MODES`, `OPERATORS`; the engine's docstring says what each
does): every composite reads one mode across all its variants, never two, and the
pairings in `SKIPS` are not drawn, each with its reason. `interior` is also skipped
where no variant has interior to count (`INTERIOR_FLOOR`).

**The record** is `composites.jsonl` in the output folder, a row per picture with the
whole join: location, axis, direction, setting, epsilon, the variants as drawn, mode,
operator and its parameters, resolution, and the engine's reading of the picture.
`matrix` draws every location's axes at every setting small (`LOW`); `finals` redraws
chosen keys at `FINAL`; `picker` writes the manifest Matt picks from, a row per picture.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from fractal_wallpapers import engine, final_selection

SCHEMA = 1
#: Variants per composite, centred on the location.
COUNT = 5
#: The share of samples whose escape band a step of epsilon should change. At 0.12
#: (175's first trial) the change sat in the finest filaments and every composite read
#: grey but for a ring at the basins: the structure itself has to move.
TARGET_CHANGE = 0.30
#: Each setting's epsilon, as a multiple of the tuned one. `wide` is past the prompt's
#: two: on a deep Mandelbrot frame `cubic`, `degree` and `memory` shift the count almost
#: uniformly, so at 3x the variants still read as one picture.
SETTINGS = {"tuned": 1.0, "loose": 3.0, "wide": 10.0}
#: A tuned epsilon reading under this share of the target ran to its bound.
REACHED = 0.8
#: The tuning frame: small, unsupersampled, and its iteration cap.
TUNE = (200, 125)
#: The iteration cap, whatever the record's: the variants are drawn five at a time.
MAXITER_CAP = 20000
#: The matrix's size, and the finals'.
LOW = ((320, 200), 2)
#: ss2, not 3: five variants at 1280x800 ss3 ran about five minutes a pass (175).
FINAL = ((1280, 800), 2)
#: A location whose variants are this little interior draws no `interior` composite.
INTERIOR_FLOOR = 0.005
#: The record's name, in an output folder.
RECORD = "composites.jsonl"

MODES = ("smooth", "stripe", "edges")
OPERATORS = ("dispersion", "contours", "interior", "winner", "exposure", "exposure_edges")
#: Pairings not drawn, with why.
SKIPS = {
    ("stripe", "winner"): "stripe averages are not comparable across variants as an "
    "ordering: the highest flips sample to sample, salt-and-pepper",
    ("stripe", "interior"): "interior counts escapes alone; stripe would only shade the "
    "exterior with texture the probability bands drown",
}
#: Each operator's parameters per mode, handed to the engine as written.
PARAMETERS: dict[str, dict[str, dict[str, Any]]] = {
    "dispersion": {"smooth": {"cycles": 5.0}, "stripe": {}, "edges": {"line": 0.5}},
    "contours": {"smooth": {"cycles": 10.0}, "stripe": {"cycles": 3.0}, "edges": {"line": 0.3}},
    "interior": {"smooth": {"cycles": 3.0}, "edges": {"line": 2.0}},
    "winner": {"smooth": {"cycles": 3.0}, "edges": {"lowest": True, "line": 2.0}},
    "exposure": {"smooth": {"cycles": 2.0}, "stripe": {}, "edges": {"line": 2.0}},
    "exposure_edges": {"smooth": {"cycles": 4.0}, "stripe": {}, "edges": {"line": 1.0}},
}
#: The axes each kind of location is nudged along.
AXES = {
    "dynamical": ("c_along", "c_across", "cubic", "memory"),
    "parameter": ("z0", "degree", "cubic", "memory"),
}
#: Axes whose variants run one way from the location rather than centred on it.
ONE_SIDED = ("z0",)
#: The locations: a name, the final selection's picture it is the frame of, and the
#: colormap `interior` and the exposures read. Chosen by eye from the whole selection
#: (item 175) for clear structure beside smooth basins, two of each kind first.
LOCATIONS: dict[str, tuple[str, str]] = {
    "julia_basin": ("bronze_packing__Midnight_Cobalt__bm_t04.png", "Cobalt Furnace Ultra"),
    "julia_plume": ("plume_wash__Orchid_Furnace__plume_orchid__121.png", "Orchid Furnace"),
    "mandel_webs4": ("copper_webs__council__webs_council__000.png", "Amber Signal"),
    "mandel_webs2": ("copper_webs__A__webs_A__022.png", "Chalcedony"),
    "julia_paper": ("paper_layers__Cobalt_Furnace__paper__040.png", "Aurora Curtain"),
    "mandel_grain4": ("grain_fans__Cobalt_Furnace__grain__204_after.png", "Cobalt Furnace Ultra"),
}
#: The matrix's default: the first four (two of each); the rest are spare-time extras.
DEFAULT = ("julia_basin", "julia_plume", "mandel_webs4", "mandel_webs2")


class VariantsError(ValueError):
    """A location or key this experiment cannot read."""


def selection() -> dict[str, dict[str, Any]]:
    """The final selection's log rows, by picture."""
    path = final_selection.root() / "renders.jsonl"
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    return {row["picture"]: row for row in rows}


def location(name: str, picture: str, colormap: str, rows=None) -> dict[str, Any]:
    """One location, read off its final-selection row."""
    rows = selection() if rows is None else rows
    if picture not in rows:
        raise VariantsError(f"{picture}: not in the final selection")
    record = rows[picture]["location"]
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
        "colormap": colormap,
    }


def locations(names=None) -> list[dict[str, Any]]:
    """The named locations (`DEFAULT` when none are named)."""
    rows = selection()
    chosen = list(DEFAULT) if names is None else list(names)
    for name in chosen:
        if name not in LOCATIONS:
            raise VariantsError(f"{name}: not a location here ({', '.join(LOCATIONS)})")
    return [location(name, *LOCATIONS[name], rows=rows) for name in chosen]


def base(loc: dict[str, Any]) -> dict[str, Any]:
    """The location's own recurrence."""
    return {"plane": loc["plane"], "c": loc["c"], "degree": loc["degree"]}


def boundary_normal(loc: dict[str, Any]) -> list[float]:
    """The unit direction out of the parameter set at a Julia location's `c`.

    A ring of points around `c` is probed on the parameter plane, growing until it
    holds both escaping and staying points; the normal runs from the stayers' mean to
    the escapers'. A ring that never mixes reads the smooth count's slope instead.
    """
    cx, cy = loc["c"]
    recurrence = {"plane": "parameter", "degree": loc["degree"]}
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
            {"probe": {"recurrence": recurrence, "points": points, "maxiter": 5000}}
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


def variants(loc: dict[str, Any], axis: str, eps: float, way, steps=None) -> list[dict[str, Any]]:
    """The recurrences at `steps` (default `-2..2`, `0..4` one-sided) multiples of `eps`."""
    if steps is None:
        steps = range(COUNT) if axis in ONE_SIDED else range(-(COUNT // 2), COUNT // 2 + 1)
    drawn = []
    for k in steps:
        r = base(loc)
        offset = k * eps
        if axis == "degree":
            r["degree"] = loc["degree"] + offset
        else:
            moved = [offset * way[0], offset * way[1]]
            if axis in ("c_along", "c_across"):
                r["c"] = [loc["c"][0] + moved[0], loc["c"][1] + moved[1]]
            elif axis in ("z0", "cubic", "memory"):
                r[axis] = moved
            else:
                raise VariantsError(f"{axis}: not an axis")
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


def change(loc: dict[str, Any], axis: str, eps: float, way) -> float:
    """The mean escape-band change between neighbours at `eps`, on the tuning frame."""
    report = engine.variants(
        {
            "frame": frame(loc, TUNE, 1),
            "variants": variants(
                loc, axis, eps, way, steps=(0, 1, 2) if axis in ONE_SIDED else (-1, 0, 1)
            ),
        }
    )
    pairs = report["neighbour_change"]
    return sum(pairs) / len(pairs)


def tune(loc: dict[str, Any], axis: str, way, target: float = TARGET_CHANGE, rounds=18):
    """The epsilon whose step changes `target` of the samples' bands, and what it read."""
    lo, hi = math.log(1e-13), math.log(0.5)
    reading = None
    for _ in range(rounds):
        mid = (lo + hi) / 2
        reading = change(loc, axis, math.exp(mid), way)
        if reading < target:
            lo = mid
        else:
            hi = mid
    eps = math.exp((lo + hi) / 2)
    return eps, change(loc, axis, eps, way) if reading is not None else None


def pairings(interior: bool = True) -> list[tuple[str, str]]:
    """Every (mode, operator) drawn: the matrix less `SKIPS` (and `interior` if none)."""
    return [
        (mode, operator)
        for operator in OPERATORS
        for mode in MODES
        if (mode, operator) not in SKIPS and (interior or operator != "interior")
    ]


def key_of(loc: str, axis: str, setting: str, mode: str, operator: str) -> str:
    return f"{loc}__{axis}__{setting}__{mode}__{operator}"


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
    """One engine pass: every pairing for one location, axis and setting. The rows."""
    drawn = variants(loc, axis, eps, way)
    outputs = []
    for mode, operator in pairs:
        key = key_of(loc["name"], axis, setting, mode, operator)
        outputs.append(
            {
                "mode": mode,
                "operator": operator,
                **PARAMETERS[operator][mode],
                **({"colormap": loc["colormap"]} if operator in _MAPPED else {}),
                "output": str(folder / f"{key}{suffix}"),
            }
        )
    report = engine.variants(
        {"frame": frame(loc, size, supersample), "variants": drawn, "outputs": outputs}
    )
    rows = []
    for out, written in zip(outputs, report["outputs"], strict=True):
        key = Path(out["output"]).stem
        rows.append(
            {
                "schema": SCHEMA,
                "key": key,
                "picture": Path(out["output"]).name,
                "location": {k: loc[k] for k in loc if k != "colormap"},
                "axis": axis,
                "direction": way,
                "setting": setting,
                "epsilon": eps,
                "count": COUNT,
                "variants": drawn,
                "mode": out["mode"],
                "operator": out["operator"],
                "parameters": PARAMETERS[out["operator"]][out["mode"]],
                "colormap": out.get("colormap"),
                "resolution": list(size),
                "supersample": supersample,
                "interior_fraction": report["interior_fraction"],
                "neighbour_change": report["neighbour_change"],
                "reading": written["reading"],
                "seconds": report["seconds"],
            }
        )
    return rows


_MAPPED = ("interior", "exposure", "exposure_edges")


def append(rows: list[dict[str, Any]], folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / RECORD).open("a", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row) + "\n")


def read(folder: Path) -> dict[str, dict[str, Any]]:
    """A folder's record, by key (a later row for a key wins)."""
    path = folder / RECORD
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    return {row["key"]: row for row in rows}


def matrix(names, folder: Path, axes=None, log=print) -> list[dict[str, Any]]:
    """Tune and draw every axis (or the named ones) of each location at each setting, small.

    Rows append to the folder's record, so a redrawn group's rows replace the old ones
    on read."""
    rows: list[dict[str, Any]] = []
    tuned_path = folder / "epsilons.jsonl"
    folder.mkdir(parents=True, exist_ok=True)
    for loc in locations(names):
        normal = boundary_normal(loc) if loc["plane"] == "dynamical" else None
        for axis in AXES[loc["plane"]]:
            if axes and axis not in axes:
                continue
            way = direction(loc, axis, normal)
            eps, read_change = tune(loc, axis, way)
            if read_change < TARGET_CHANGE * REACHED:
                log(
                    f"{loc['name']} {axis}: eps ran to its bound ({eps:.3g}), change only "
                    f"{read_change:.3f}; drawn anyway, flagged in the epsilons record"
                )
            with tuned_path.open("a", encoding="utf-8", newline="\n") as handle:
                handle.write(
                    json.dumps(
                        {
                            "schema": SCHEMA,
                            "location": loc["name"],
                            "axis": axis,
                            "direction": way,
                            "epsilon": eps,
                            "change": read_change,
                            "target": TARGET_CHANGE,
                            "reached": read_change >= TARGET_CHANGE * REACHED,
                        }
                    )
                    + "\n"
                )
            for setting, scale in SETTINGS.items():
                group = draw_group(
                    loc, axis, setting, eps * scale, way, pairings(), folder, *LOW, ".jpg"
                )
                interior = max(group[0]["interior_fraction"]) >= INTERIOR_FLOOR
                if not interior:
                    for row in group:
                        if row["operator"] == "interior":
                            Path(folder / row["picture"]).unlink(missing_ok=True)
                    group = [row for row in group if row["operator"] != "interior"]
                append(group, folder)
                rows += group
                log(
                    f"{loc['name']} {axis} {setting} eps={eps * scale:.3g} "
                    f"change={group[0]['neighbour_change']} {group[0]['seconds']:.1f}s"
                    + ("" if interior else f" (interior dropped: under {INTERIOR_FLOOR})")
                )
    return rows


def finals(keys, source: Path, folder: Path, log=print) -> list[dict[str, Any]]:
    """Redraw the chosen matrix keys at `FINAL`, one engine pass per group."""
    known = read(source)
    missing = [k for k in keys if k not in known]
    if missing:
        raise VariantsError(f"not in {source / RECORD}: {', '.join(missing)}")
    groups: dict[tuple, list[dict[str, Any]]] = {}
    for key in keys:
        row = known[key]
        groups.setdefault((row["location"]["name"], row["axis"], row["setting"]), []).append(row)
    names = {name: None for name, _, _ in groups}
    by_name = {loc["name"]: loc for loc in locations(names)}
    rows = []
    for (name, axis, setting), chosen in groups.items():
        first = chosen[0]
        pairs = [(row["mode"], row["operator"]) for row in chosen]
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
        log(f"{name} {axis} {setting}: {len(group)} in {group[0]['seconds']:.1f}s")
    return rows


def label(row: dict[str, Any]) -> str:
    """A picker row's label: location, axis, operator, mode and epsilon."""
    return (
        f"{row['location']['name']} | axis {row['axis']} | {row['operator']} | "
        f"{row['mode']} | eps {row['epsilon']:.3g} ({row['setting']})"
    )


def manifest(folder: Path, name: str, title: str, intro: str) -> dict[str, Any]:
    """The picker: one row per picture in `folder`'s record, keep-or-drop, none chosen."""
    rows = sorted(read(folder).values(), key=lambda r: r["key"])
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
