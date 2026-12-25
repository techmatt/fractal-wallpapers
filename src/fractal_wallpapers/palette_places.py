"""Where a target-palette round draws: seeded plans of places no earlier round has shown.

`plan` fills `<folder>/plan.jsonl` with locations from the published records' seats
(`published_seats`) and, at `KEEP_SHARE`, seats beside the mode's own keeps (`nudged`),
weighed away from spirals (`palette_spirals.py`). `same_place` is the one test of "the same
place", near twins included: a plan holds it against every location to avoid, and a picker
choosing across rows holds its picks to it too (`data/styles/CHECKS.md`'s
**A fit round's places**).
"""

from __future__ import annotations

import hashlib
import math
import random
from pathlib import Path
from typing import Any

from fractal_wallpapers import jsonl
from fractal_wallpapers.palette_spirals import (
    SPIRAL_CAP,
    probe_spirals,
    spiral_dominated,
    spiral_scores,
    spiral_weight,
)

#: The share of planned locations taken from the mode's own keeps (nudged), the rest
#: from the published records' seats.
KEEP_SHARE = 0.3
#: Candidates drawn per seat still wanted, so one probe batch usually fills the plan.
SPIRAL_BATCH = 1.5
#: Seats narrower than this are skipped (deep zoom is not a custom mode's).
MIN_WIDTH = 1e-6


def location_of(row: dict[str, Any]) -> dict[str, Any] | None:
    """A row's location: the row itself when it is one, else its `location`."""
    if "viewport" in row and "family" in row:
        return row
    inner = row.get("location")
    return inner if isinstance(inner, dict) and "viewport" in inner else None


#: Two frames of one family within this many of the wider one's widths (and `TWIN_SPAN`
#: of the plane), of widths within `TWIN_SCALE` of each other, are near twins
#: (`same_place`): item 139 drew four frost_stipple tiles at four published multibrot4
#: seats 20 to 113 widths (2e-4 to 8e-4) apart, each a minibrot of one period centred in
#: the same lace, almost identical by eye. Shallow frames far apart are different places.
TWIN_REACH = 200.0
TWIN_SPAN = 2e-3
TWIN_SCALE = 8.0
#: Julia, phoenix and other parameters closer than this are one family to `same_place`.
FAMILY_EPS = 1e-3
#: ... or closer than this share of the wider frame's width: a whole Julia set seen at
#: width 0.75 draws one picture for two `c` 1.3e-3 apart (item 142's frost_stipple sheet).
FAMILY_DRIFT = 0.02
#: ...but never more than this: a whole set at width 3 holds Julias 0.06 apart in `c`
#: that differ (either side of the Mandelbrot boundary: connected against dust).
FAMILY_DRIFT_MAX = 0.015


def same_family(a: Any, b: Any, eps: float = FAMILY_EPS) -> bool:
    """Two families equal, their numeric parameters to within `eps` (two Julia seats a
    hair apart in `c` draw one picture)."""
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(same_family(a[k], b[k], eps) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(same_family(x, y, eps) for x, y in zip(a, b, strict=True))
    try:
        return abs(float(a) - float(b)) < eps
    except (TypeError, ValueError):
        return a == b


def same_place(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """One family, and centres closer than the wider of the two frames; or near twins:
    centres within `TWIN_REACH` of the wider frame's width and within `TWIN_SPAN`, and
    widths within `TWIN_SCALE` of each other (a neighbour minibrot of the same period).
    One family is to `FAMILY_EPS`, or `FAMILY_DRIFT` of the wider width when that is more
    (at most `FAMILY_DRIFT_MAX`)."""
    va, vb = a["viewport"], b["viewport"]
    wa, wb = float(va["width"]), float(vb["width"])
    width = max(wa, wb)
    eps = max(FAMILY_EPS, min(FAMILY_DRIFT * width, FAMILY_DRIFT_MAX))
    if not same_family(a["family"], b["family"], eps):
        return False
    re = abs(float(va["center_re"]) - float(vb["center_re"]))
    im = abs(float(va["center_im"]) - float(vb["center_im"]))
    if re < width and im < width:
        return True
    apart = math.hypot(re, im)
    return width <= TWIN_SCALE * min(wa, wb) and apart < min(TWIN_REACH * width, TWIN_SPAN)


def published_seats() -> list[dict[str, Any]]:
    """Every published record's seats as locations, de-duplicated, sorted by key, each
    carrying its `p_spiral` (None where unscored; 1 where the probe's verdict calls it a
    spiral), spiral-dominated ones included: `plan` limits them."""
    from fractal_wallpapers.curation import tentative

    seen, out = set(), []
    for stamp in tentative.PUBLISHED:
        recipes = tentative.gallery_dir(stamp) / "recipes.jsonl"
        if not recipes.is_file():
            continue
        scores = spiral_scores(stamp)
        for row in jsonl.read(recipes):
            p = scores.get(str(row["key"]))
            if row["key"] in seen:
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
                    "p_spiral": p,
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
    folder: Path,
    mode: str,
    count: int,
    seed: int,
    avoid: list[Path],
    prefix: str,
    spirals: bool = True,
) -> list[dict[str, Any]]:
    """Fill `folder/plan.jsonl` to `count` locations (step 1, a plan already there kept,
    so a copied plan pairs two runs' locations); the whole plan. With `spirals` each
    candidate is kept at its `spiral_weight`, a seat no record scores read by
    `probe_spirals` in batches, and spiral-dominated seats fill at most `SPIRAL_CAP` of
    the plan; without, a spiral-dominated published seat is passed over (item 137). Each
    row records its `p_spiral` (None: unread)."""
    path = folder / "plan.jsonl"
    rows = jsonl.read(path)
    used = [location_of(r) for p in avoid for r in jsonl.read(p)]
    seats, keeps = published_seats(), keep_seats(mode)
    used = [u for u in used if u] + [r["location"] for r in rows]
    used += [{k: v for k, v in keep.items() if k != "source"} for keep in keeps]
    if not seats and not keeps:
        raise RuntimeError("no published record's seats and no keeps to plan from")
    index, added = len(rows), []
    tries = 0
    # Rounded up: a plan of under four rows still has room for one (a cap, not a purge).
    spiral_room = math.ceil(SPIRAL_CAP * count) - sum(
        spiral_dominated(r.get("p_spiral")) for r in rows
    )
    while len(rows) + len(added) < count:
        wanted = count - len(rows) - len(added)
        batch: list[tuple[int, random.Random, str, float | None, dict[str, Any]]] = []
        while len(batch) < (math.ceil(SPIRAL_BATCH * wanted) if spirals else wanted):
            tries += 1
            if tries > 50 * count + 1000:
                break
            drawn = draw_seed(seed, index, tries)
            rng = random.Random(drawn)
            if keeps and (not seats or rng.random() < KEEP_SHARE):
                pick = nudged(rng.choice(keeps), rng)
            else:
                pick = dict(rng.choice(seats))
            source = pick.pop("source")
            p = pick.pop("p_spiral", None)
            if not spirals and spiral_dominated(p):
                continue
            # (the plan's own rows and this batch's included)
            if any(same_place(pick, u) for u in used) or any(same_place(pick, b[4]) for b in batch):
                continue
            batch.append((drawn, rng, source, p, pick))
        if not batch:
            raise RuntimeError(f"only {len(rows) + len(added)} unused locations for {count}")
        unread = [i for i, b in enumerate(batch) if b[3] is None]
        if spirals and unread:
            probed = probe_spirals([batch[i][4] for i in unread], folder)
            for i, p in zip(unread, probed or [None] * len(unread), strict=True):
                if p is not None:
                    batch[i] = (*batch[i][:3], round(p, 3), batch[i][4])
        for drawn, rng, source, p, pick in batch:
            if len(rows) + len(added) >= count:
                break
            used.append(pick)  # (a seat refused here is never drawn again)
            if spirals and rng.random() >= spiral_weight(p):
                continue
            if spirals and spiral_dominated(p):
                if spiral_room <= 0:
                    continue
                spiral_room -= 1
            key = f"{prefix}__{index:03d}"
            location = {"schema": 1, "name": key, **pick}
            row = {"id": key, "seed": drawn, "source": source, "location": location}
            row["p_spiral"] = p
            added.append(row)
            index += 1
    jsonl.append(path, added)
    return rows + added
