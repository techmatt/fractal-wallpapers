"""Ghost variants (`fractal-wallpapers ghosts`): an art experiment.

Start from a Julia base whose structure falls off almost at once to a flat ground (the
`smooth` mode through a palette whose low end is one colour), draw the same Julia at a
few nearby `c` ("ghosts"), and show each ghost only in the base's empty ground, behind
the base, so its structure fills space the base left plain. The engine draws and
composites every pixel (`fractal-engine ghosts`, `engine/src/ghosts.rs`); this module
chooses the bases and the ghosts' `c`, and keeps the record. Nothing here is a style, a
mode or a catalog entry, and nothing else reads it. It reframes items 175-176's epsilon
composites (`variant_composites.py`), whose nudges were small and whose layers lay over
the base; here the base stays crisp and opaque wherever it has detail, and a ghost's
offset is about the size of a feature.

**The base** is a render spec drawn exactly as `render` draws it; a ghost is shaded
through the base's own palette stretch, so its ground is the base's ground. The
engine's mask is the base's structure (its OKLab distance from the flat ground, past a
threshold) grown by a small halo and feathered: a ghost shows only outside it.

**The search** (`search`) scores candidate `c`s on a small frame (`SEARCH`): rings of
`ANGLES` directions at `RADII` (in frame widths) around the base's `c`, then a finer
ring around the best few (`refine`). A candidate scores the ghost detail landing in the
base's empty ground, less what lands under the base's structure, in its halo, and past
`likeness` times the base's own detail (a far `c` draws a denser Julia that fills the
ground wall to wall and stops reading as a ghost). The engine then picks `max(COUNTS)`
greedily, each by the ground it adds to the picks before it; a picture with `n` ghosts
takes the first `n`, the first nearest.

**The styles** (`STYLES`): `dim` (the ghost pulled toward the ground and desaturated),
`edges` (the ghost's outline from its distance estimate, a few pixels out), `glow` (its
step off the ground blurred, thinned where dense, soft-clipped and added) and `phase`
(the same palette at a shifted phase).
With several ghosts each one further back keeps `falloff` of the one in front's
opacity: a depth stack.

**The record** is `ghosts.jsonl` in the output folder, a row per picture with the whole
join: the base's render spec, the ghosts' `c` and their offsets, the style and its
parameters, the size, and the engine's reading. `searches.jsonl` keeps each base's
search (every candidate's score and the picks), `screen.jsonl` the bases' screen.

**What 177 learned running it.** Measured on the base's ground, a far ghost's own ground
moved and the whole frame read as detail, so a ghost's detail is read off its own ground,
and only where textured (its plateaus drew as flat patches). Unpenalised, the search chose
`c`s a width or more away whose Julias fill the frame wall to wall, hence `excess_area`;
picks bunched in one direction until `separation`. Additive glow burnt light grounds white,
so `glow` adds the ghost's signed step off the ground, softly clipped; on a dusty Julia the
distance estimate's zero line fills whole clusters, so `edges` draws the line a few pixels
out. A faint speck under `core` was only partly masked, so a textured base sample past
`speck` is structure too; a lower `core` instead cut three bases' ghosts along their
grounds' gentle gradients, which `speck`'s texture test leaves as ground. By eye over thirty
bases, one ghost in `dim` or `glow` read best; `glow` with two or three can stack into dark
blots, and `phase` earns its place only where the palette's other half contrasts with the
base.
"""

from __future__ import annotations

import cmath
import math
from pathlib import Path
from typing import Any

from fractal_wallpapers import engine, jsonl

SCHEMA = 1
#: The seed base (Matt's, item 177): the `smooth` mode through `visionary-spires-25`.
SEED: dict[str, Any] = {
    "name": "seed",
    "source": "Matt's seed (item 177)",
    "family": {
        "kind": "julia",
        "degree": 2,
        "c": ["-0.07772292710279927", "0.6494776166180645"],
    },
    "viewport": {
        "center_re": "0.6554162169668665",
        "center_im": "-0.2516827949431022",
        "width": "0.0003678071417288175",
    },
    "colormap": "visionary-spires-25",
    "palette": {"phase": 0.46006},
}
#: The screen's frame, the search's, and the finals'.
SCREEN = ((240, 150), 1)
SEARCH = ((240, 150), 1)
LOW = ((640, 400), 1)
FINAL = ((1280, 800), 2)
#: The search's rings, in frame widths from the base's `c`, and directions per ring.
#: The seed's pilot: under a tenth of a width a ghost mostly hides under the base;
#: past about one it is a denser, different Julia.
RADII = (0.05, 0.08, 0.12, 0.17, 0.24, 0.35, 0.5, 0.7, 1.0, 1.4)
ANGLES = 16
#: How many of the best coarse candidates get a finer ring, and its steps.
REFINE = 6
REFINE_RADII = (0.8, 0.9, 1.0, 1.12, 1.25)
REFINE_TURNS = (-1 / 48, 0.0, 1 / 48)
#: Ghost counts compared.
COUNTS = (1, 2, 3)
#: The styles: the engine's style and its parameters (the engine's defaults otherwise).
STYLES: dict[str, dict[str, Any]] = {
    "dim": {"style": "dim"},
    "edges": {"style": "edges"},
    "glow": {"style": "glow"},
    "phase": {"style": "phase"},
}
#: A screened Julia is a candidate base when its falloff is this tight (the share of
#: samples neither ground nor structure) and its empty ground in this band. 0.06 kept 60
#: of the 2,777 published Julias; 0.10 (136) found as many good bases again.
SOFT_MAX = 0.10
EMPTY_BAND = (0.35, 0.85)
#: The record's names in an output folder.
RECORD = "ghosts.jsonl"
SEARCHES = "searches.jsonl"
SCREENED = "screen.jsonl"
#: Bases beside the seed: gallery keys (`gallery_julias`), chosen from the screen of every
#: published gallery's Julia rows drawn in `smooth` (tight falloff, ground in the band),
#: then by eye for structure beside open ground: the thirty item 177 drew as finals.
GALLERY_BASES: tuple[str, ...] = (
    "a38595e2a65b2dbc",
    "e696b870e1b70809",
    "2faeb21fc4e2bee0",
    "99dc1c2d79f955da",
    "29e0b1cde8661861",
    "06abe945a486b272",
    "c904428b3e392ed7",
    "9cf619afa4ee1a1d",
    "0711b098c7cbca29",
    "9b17b71e2f1602d5",
    "d545e02b6e469fb0",
    "889eaccdc9983bf9",
    "99edc2bf1a68b839",
    "70d34669beeb7a5c",
    "f6e2146c3f234758",
    "65048ba78bc6ecb6",
    "fc29ee1577baf00b",
    "f8ce85e13e0e664b",
    "9b2b1525310d8926",
    "b5980097d319470d",
    "523d6b080cebb662",
    "74a75c30aa03b214",
    "d019208e990257cc",
    "4001dfc7d1cf289f",
    "998e630f522f34b6",
    "dfd40165e5dc837d",
    "b80d6e0eb20ea090",
    "25dadd9ea1c3043c",
    "72ede9cc0749dfb7",
    "10a42bc19677c6ca",
)


class GhostsError(ValueError):
    """A base or key this experiment cannot read."""


def read_rows(path: Path) -> list[dict[str, Any]]:
    """A record's rows, one that is not there refused."""
    if not path.is_file():
        raise GhostsError(f"no {path}")
    return jsonl.read(path)


def gallery_julias() -> dict[str, dict[str, Any]]:
    """Every published gallery's Julia recipes as bases, by name (`g_<key>`), drawn in
    `smooth` through the recipe's own colormap and palette (its autolevel left out)."""
    from fractal_wallpapers.curation import tentative

    bases: dict[str, dict[str, Any]] = {}
    for stamp in tentative.PUBLISHED:
        path = tentative.gallery_dir(stamp) / "recipes.jsonl"
        for row in read_rows(path):
            recipe = row["recipe"]
            if recipe["family"]["kind"] != "julia":
                continue
            name = f"g_{row['key']}"
            bases.setdefault(
                name,
                {
                    "name": name,
                    "source": f"gallery {stamp} key {row['key']} (drawn {recipe['mode']})",
                    "family": recipe["family"],
                    "viewport": recipe["viewport"],
                    "maxiter": recipe.get("maxiter"),
                    "colormap": recipe["colormap"],
                    "palette": recipe.get("palette", {}),
                },
            )
    return bases


def bases(names=None) -> list[dict[str, Any]]:
    """The named bases (the seed and `GALLERY_BASES` when none are named)."""
    chosen = list(names) if names else ["seed", *(f"g_{k}" for k in GALLERY_BASES)]
    known = gallery_julias() if any(n != "seed" for n in chosen) else {}
    known["seed"] = SEED
    refuse_unknown(chosen, known)
    return [known[n] for n in chosen]


def refuse_unknown(chosen: list[str], known: dict[str, dict[str, Any]]) -> None:
    """Refuse the chosen names that are no base."""
    missing = [n for n in chosen if n not in known]
    if missing:
        raise GhostsError(f"not a base: {', '.join(missing)} (the seed, or g_<gallery key>)")


def base_spec(base: dict[str, Any], size, supersample: int, output: Path) -> dict[str, Any]:
    """The base's render spec at a size: `smooth`, its colormap and palette."""
    spec = {
        "schema": 1,
        "family": base["family"],
        "viewport": base["viewport"],
        "resolution": list(size),
        "supersample": supersample,
        "mode": "smooth",
        "colormap": base["colormap"],
        "palette": base.get("palette", {}),
        "output": str(output),
    }
    if base.get("maxiter"):
        spec["maxiter"] = base["maxiter"]
    return spec


def c_of(base: dict[str, Any]) -> complex:
    re, im = base["family"]["c"]
    return complex(float(re), float(im))


def width_of(base: dict[str, Any]) -> float:
    return float(base["viewport"]["width"])


def offset(base: dict[str, Any], r: float, turn: float) -> dict[str, Any]:
    """A candidate `r` frame widths from the base's `c`, `turn` turns round."""
    z = c_of(base) + r * width_of(base) * cmath.exp(2j * math.pi * turn)
    return {"r": r, "turn": turn % 1.0, "c": [repr(z.real), repr(z.imag)]}


def ring(base: dict[str, Any]) -> list[dict[str, Any]]:
    """The coarse candidates: `ANGLES` directions at each of `RADII`."""
    return [offset(base, r, k / ANGLES) for r in RADII for k in range(ANGLES)]


def refine(base: dict[str, Any], best: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A finer ring round each of the best coarse candidates."""
    return [
        offset(base, b["r"] * dr, b["turn"] + dt)
        for b in best
        for dr in REFINE_RADII
        for dt in REFINE_TURNS
        if (dr, dt) != (1.0, 0.0)
    ]


def score(base: dict[str, Any], candidates: list[dict[str, Any]], pick: int, folder: Path) -> dict:
    """One engine pass: the base's reading and every candidate's score, and `pick` greedy picks."""
    return engine.ghosts(
        {
            "base": base_spec(base, *SEARCH, folder / f"{base['name']}__search.png"),
            "search": {"candidates": [c["c"] for c in candidates], "pick": pick},
        }
    )


def search(base: dict[str, Any], folder: Path) -> dict[str, Any]:
    """Score the coarse ring, refine round its best, and pick the ghosts; the row recorded."""
    coarse = ring(base)
    first = score(base, coarse, 0, folder)
    order = sorted(range(len(coarse)), key=lambda i: -first["candidates"][i]["score"])
    best = [coarse[i] for i in order[:REFINE]]
    candidates = coarse + refine(base, best)
    report = score(base, candidates, max(COUNTS), folder)
    for cand, scored in zip(candidates, report["candidates"], strict=True):
        cand.update({k: v for k, v in scored.items() if k != "c"})
    picks = [{**candidates[p["index"]], **p} for p in report["picks"]]
    row = {
        "schema": SCHEMA,
        "base": base["name"],
        "source": base["source"],
        "reading": report["base"],
        "picks": picks,
        "top": sorted(candidates, key=lambda c: -c["score"])[:12],
        "candidates": len(candidates),
    }
    append([row], folder, SEARCHES)
    return row


def offsets_label(picks: list[dict[str, Any]]) -> str:
    """Each ghost's offset: frame widths from the base's `c`, and its direction in degrees."""
    return ", ".join(f"{p['r']:.2f}w@{round(p['turn'] * 360) % 360}°" for p in picks)


def key_of(base: str, style: str, count: int) -> str:
    return f"{base}__{style}__{count}"


def draw(
    base: dict[str, Any],
    picks: list[dict[str, Any]],
    folder: Path,
    size,
    supersample: int,
    styles=None,
    counts=COUNTS,
    suffix: str = ".png",
) -> list[dict[str, Any]]:
    """One engine pass: the base's ghosts in each style and count; the rows recorded."""
    chosen = list(styles or STYLES)
    unknown = [s for s in chosen if s not in STYLES]
    if unknown:
        raise GhostsError(f"not a style: {', '.join(unknown)} ({', '.join(STYLES)})")
    folder.mkdir(parents=True, exist_ok=True)
    outputs, keys = [], []
    for style in chosen:
        for n in counts:
            if n > len(picks):
                continue
            key = key_of(base["name"], style, n)
            path = folder / f"{key}{suffix}"
            outputs.append({**STYLES[style], "ghosts": list(range(n)), "output": str(path)})
            keys.append((key, style, n))
    plain = folder / f"{base['name']}__base{suffix}"
    report = engine.ghosts(
        {
            "base": base_spec(base, size, supersample, plain),
            "write_base": True,
            "ghosts": [p["c"] for p in picks],
            "outputs": outputs,
        }
    )
    rows = []
    for (key, style, n), out, written in zip(keys, outputs, report["outputs"], strict=True):
        rows.append(
            {
                "schema": SCHEMA,
                "key": key,
                "picture": Path(out["output"]).name,
                "base": {k: v for k, v in base.items()},
                "plain": plain.name,
                "mode": "smooth",
                "style": style,
                "output": written["settings"],
                "mask": report["mask"],
                "count": n,
                "ghosts": [
                    {k: p[k] for k in ("c", "r", "turn", "score", "marginal") if k in p}
                    for p in picks[:n]
                ],
                "offsets": offsets_label(picks[:n]),
                "resolution": list(size),
                "supersample": supersample,
                "reading": report["base"],
                "changed": written["changed"],
                "struck": written["struck"],
                "seconds": report["seconds"],
            }
        )
    append(rows, folder)
    return rows


def screen(folder: Path, names=None, log=print) -> list[dict[str, Any]]:
    """Read every gallery Julia's base (or the named ones) small, the plain base written
    beside its row; the rows recorded, `candidate` set where the falloff is tight."""
    known = gallery_julias()
    known["seed"] = SEED
    chosen = list(names) if names else list(known)
    refuse_unknown(chosen, known)
    pictures = folder / "screen"
    pictures.mkdir(parents=True, exist_ok=True)
    rows = []
    for name in chosen:
        base = known[name]
        try:
            report = engine.ghosts(
                {
                    "base": base_spec(base, *SCREEN, pictures / f"{name}.jpg"),
                    "write_base": True,
                }
            )
        except RuntimeError as error:
            log(f"{name}: {error}")
            continue
        reading = report["base"]
        row = {
            "schema": SCHEMA,
            "base": name,
            "source": base["source"],
            "reading": reading,
            "candidate": reading["soft"] <= SOFT_MAX
            and EMPTY_BAND[0] <= reading["empty"] <= EMPTY_BAND[1],
            "seconds": report["seconds"],
        }
        rows.append(row)
        append([row], folder, SCREENED)
    log(f"{sum(r['candidate'] for r in rows)} of {len(rows)} screened bases are candidates")
    return rows


def run(names, folder: Path, final: bool = False, styles=None, log=print) -> list[dict[str, Any]]:
    """Search each base's ghosts and draw every style and count (`LOW`, or `FINAL`)."""
    rows = []
    size, supersample = FINAL if final else LOW
    for base in bases(names):
        found = search(base, folder)
        drawn = draw(base, found["picks"], folder, size, supersample, styles)
        rows += drawn
        log(
            f"{base['name']}: empty {found['reading']['empty']:.2f}, picks "
            f"{offsets_label(found['picks'])} (union fill "
            f"{found['picks'][-1]['union_fill'] if found['picks'] else 0:.2f}); "
            f"{len(drawn)} pictures in {drawn[0]['seconds'] if drawn else 0:.1f}s"
        )
    return rows


def append(rows: list[dict[str, Any]], folder: Path, name: str = RECORD) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    jsonl.append(folder / name, rows)


def read(folder: Path, name: str = RECORD) -> dict[str, dict[str, Any]]:
    """A folder's record, by key (a later row for a key wins)."""
    path = folder / name
    return {row.get("key", row.get("base")): row for row in read_rows(path)}


def label(row: dict[str, Any]) -> str:
    """A picker row's label: base, ghost count, style and offsets."""
    count = row["count"]
    return (
        f"{row['base']['name']} | {count} ghost{'s' if count > 1 else ''} | {row['style']} | "
        f"offsets {row['offsets']}"
    )


def manifest(folder: Path, name: str, title: str, intro: str, keys=None) -> dict[str, Any]:
    """The picker: one keep-or-drop row per picture in `folder`'s record (or the named
    keys, in their order), none chosen, no plain-base rows."""
    record = read(folder)
    chosen = list(keys) if keys else sorted(record)
    missing = [k for k in chosen if k not in record]
    if missing:
        raise GhostsError(f"not a picture in {folder / RECORD}: {', '.join(missing)}")
    return {
        "name": name,
        "title": title,
        "intro": intro,
        "rows": [
            {
                "id": key,
                "label": label(record[key]),
                "kind": "many",
                "options": [
                    {"key": "keep", "image": record[key]["picture"], "label": label(record[key])}
                ],
            }
            for key in chosen
        ],
    }
