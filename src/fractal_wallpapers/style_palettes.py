"""A mode's palette set: one stack, the maps Matt kept it in, and the values each was tuned to.

A custom render mode is a **stack plus a palette set**. Styles whose stacks have the same
layers and channels, differing only in numbers or a colour, are one mode: the stack is
the mode's style file, and each palette entry in its `catalog.json` row is a map with
the few values tuned for it, its keeps and its score:

    {"colormap": "<library map>", "was": "<an old style name, optional>",
     "reference": "<the reference this entry was fitted to, optional>",
     "values": {"/layers/3/color": {"rgb": "#5a7cff"}, "/tone/median": 0.238},
     "keeps": ["<keep id in <mode>.keeps.json>", ...], "score": 1-5}

The first entry is the mode's default and is the stack's own (`values` empty); the
mode's score is its best entry's. A value is a pointer into the stack (`/`-separated,
list indices as numbers, as a public knob's) and what it writes there whole: a number,
or a colour as `{"rgb": ...}` or `{"palette": ...}`. A layer one entry does without is
its `opacity` at 0.

**A palette joins a set only through a kept tile** (Matt's rule): `style keep` adds each
kept map to the mode's set, and a map no tile kept leaves the library
(`palettes remove`). `palettes add --mode <mode>` admits a map for a mode's next round as
an entry with no keeps yet: the round in flight, which its keeps fill or its removal ends.
On an empty set it first lays in the mode's own map as entry 0 (`open_round`).
"""

from __future__ import annotations

import copy
import json
from collections.abc import Iterator
from typing import Any, NamedTuple

#: The members of a colour value: a whole value, never compared member by member.
COLOR_KEYS = {"rgb", "palette"}

#: How many whole layers an entry may do without (each at opacity 0) and still be the
#: same structure: `golden_petals` in `glossy_spirals`, which lacks only the spine glow
#: its three siblings were tuned with. More is a superset stack wearing unused layers,
#: which is never a merge (Matt's ruling, item 038): the stacks must already match.
MOST_DROPPED = 1


class Incompatible(ValueError):
    """Two stacks that differ in their layers or channels, not only in values."""


def is_color(node: Any) -> bool:
    return isinstance(node, dict) and bool(node) and set(node) <= COLOR_KEYS


def _walk(base: Any, other: Any, path: str, out: dict[str, Any]) -> None:
    if is_color(base) and is_color(other):
        if base != other:
            out[path] = copy.deepcopy(other)
        return
    if isinstance(base, bool) or isinstance(other, bool):
        if base != other:
            raise Incompatible(f"{path or '/'}: {base!r} against {other!r}")
        return
    if isinstance(base, (int, float)) and isinstance(other, (int, float)):
        if base != other:
            out[path] = other
        return
    if isinstance(base, dict) and isinstance(other, dict):
        if set(base) != set(other):
            raise Incompatible(f"{path or '/'}: members {sorted(set(base) ^ set(other))}")
        for key in base:
            if key != "name" or path:
                _walk(base[key], other[key], f"{path}/{key}", out)
        return
    if isinstance(base, list) and isinstance(other, list):
        if len(base) != len(other):
            raise Incompatible(f"{path or '/'}: {len(base)} members against {len(other)}")
        if all(isinstance(v, (int, float)) for v in base + other):
            if base != other:
                out[path] = list(other)
            return
        for index, (one, two) in enumerate(zip(base, other, strict=True)):
            _walk(one, two, f"{path}/{index}", out)
        return
    if base != other:
        raise Incompatible(f"{path or '/'}: {base!r} against {other!r}")


def values_between(base: dict[str, Any], other: dict[str, Any]) -> dict[str, Any]:
    """The values that turn stack `base` into `other`; `Incompatible` when they differ in
    structure.

    `other` may lack whole layers `base` has: each is written as its `opacity` at 0,
    which draws the same picture. Any other difference (a kind, a channel, a blend, a
    member present in one) is structure, and refused.
    """
    layers, theirs = base.get("layers", []), other.get("layers", [])
    missing = len(layers) - len(theirs)
    if missing < 0 or missing > MOST_DROPPED:
        raise Incompatible(f"/layers: {len(layers)} layers against {len(theirs)}")
    best: Incompatible | None = None
    for dropped in _drops(len(layers), missing):
        kept = [layer for index, layer in enumerate(layers) if index not in dropped]
        out: dict[str, Any] = {}
        try:
            _walk({**base, "layers": kept}, other, "", out)
        except Incompatible as refusal:
            best = best or refusal
            continue
        # Pointers were taken against the kept layers: put them back on the base's.
        index_of = [index for index in range(len(layers)) if index not in dropped]
        values = {f"/layers/{index}/opacity": 0.0 for index in sorted(dropped)}
        for pointer, value in out.items():
            steps = pointer.split("/")
            if len(steps) > 2 and steps[1] == "layers":
                steps[2] = str(index_of[int(steps[2])])
            values["/".join(steps)] = value
        return dict(sorted(values.items(), key=lambda item: _order(item[0])))
    raise best or Incompatible("/layers: no alignment")


def _drops(count: int, missing: int):
    """Every way of dropping `missing` of `count` layers, in index order: the earliest
    layer first. `values_between` takes the first that aligns."""
    from itertools import combinations

    yield from (set(chosen) for chosen in combinations(range(count), missing))


def _order(pointer: str) -> list:
    return [int(step) if step.isdigit() else step for step in pointer.split("/")]


def apply(stack: dict[str, Any], values: dict[str, Any]) -> dict[str, Any]:
    """The stack with each value written at its pointer; a pointer naming nothing refuses."""
    from fractal_wallpapers import styles

    stack = copy.deepcopy(stack)
    for pointer, value in values.items():
        places = styles.targets(stack, pointer)
        if not places or "*" in pointer:
            raise styles.StyleError(f"value {pointer} names nothing in the stack")
        for node, key in places:
            node[key] = copy.deepcopy(value)
    return stack


def _is_number(node: Any) -> bool:
    return isinstance(node, (int, float)) and not isinstance(node, bool)


def knob_readings(
    stack: dict[str, Any], values: dict[str, Any], knob: dict[str, Any]
) -> list[float]:
    """Every setting of `knob` an entry's tuned members read back to: each member the
    knob writes that the entry moves off the stack's own value, as `(value − offset) /
    scale`. Empty when the entry tunes none of them.

    These are the values a slider must reach for the entry's own picture to sit on its
    range, so each lies inside it (`check_row`; Matt's ruling, 2026-11-25).
    """
    from fractal_wallpapers import styles

    tuned = apply(stack, values) if values else stack
    readings = []
    for pointer, scale, offset in styles.knob_targets(knob):
        own = [node[key] for node, key in styles.targets(stack, pointer)]
        found = styles.targets(tuned, pointer)
        if len(found) != len(own):
            own = [None] * len(found)  # a value replaced a whole subtree: every member counts
        for (node, key), base in zip(found, own, strict=True):
            if _is_number(node[key]) and node[key] != base:
                reading = styles.knob_setting(node[key], scale, offset)
                readings.append(float(f"{reading:.12g}"))
    return readings


def knob_rest(stack: dict[str, Any], values: dict[str, Any], knob: dict[str, Any]) -> float:
    """What `knob` rests at on an entry: the setting the entry's picture is, which a page
    shows on the slider while the reader has set nothing.

    The entry's tuned value of the knob's **first** member read back through it, where
    the entry moves that member; else the knob's `default`. The website's `knobRest`
    (`explorer/style.js`) reads it the same way, to twelve significant digits and rounded
    half to even where every member the knob writes is whole (`styles.INTEGER_MEMBERS`).
    A knob writing several members an entry tuned apart rests at its first member's.
    """
    from fractal_wallpapers import styles

    pointer, scale, offset = styles.knob_targets(knob)[0]
    tuned = apply(stack, values) if values else stack
    found = styles.targets(tuned, pointer)
    own = styles.targets(stack, pointer)
    if not found or not own:
        return knob["default"]
    value, base = found[0][0][found[0][1]], own[0][0][own[0][1]]
    if not _is_number(value) or value == base:
        return knob["default"]
    rest = float(f"{styles.knob_setting(value, scale, offset):.12g}")
    whole = all(
        path.rsplit("/", 1)[-1] in styles.INTEGER_MEMBERS
        for path, _, _ in styles.knob_targets(knob)
    )
    return round(rest) if whole else rest


def knob_rests(
    stack: dict[str, Any], values: dict[str, Any], knobs: list[dict[str, Any]]
) -> dict[str, float]:
    """`{knob name: rest}` for each knob an entry rests off its default (`knob_rest`)."""
    rests = {}
    for knob in knobs:
        rest = knob_rest(stack, values, knob)
        if rest != knob["default"]:
            rests[knob["name"]] = rest
    return rests


def entry_for(row: dict[str, Any], colormap: str) -> dict[str, Any] | None:
    """The row's palette entry for `colormap`, or None."""
    return next((e for e in row.get("palettes", []) if e["colormap"] == colormap), None)


class MapUse(NamedTuple):
    """One thing that draws in a library map ([`map_uses`])."""

    colormap: str
    #: The mode or style it belongs to, and the use in words.
    style: str
    what: str
    #: A palette entry no tile kept yet: `palettes remove` drops it with its map.
    unkept: bool = False
    #: A discarded style's own suggested map or keep: no longer drawn.
    discarded: bool = False


def map_uses(rows: list[dict[str, Any]]) -> Iterator[MapUse]:
    """Everything that draws in a library map: each catalog row's palette entries,
    `public.palette` and shown Examples (`rows`), then each style file's suggested map and
    its keeps' renders. The one list `palettes remove` (`admit.users`) and `style delete`
    (`style_delete.uses`) both read, each leaving out what it may let go."""
    from fractal_wallpapers import style_keeps, styles

    for row in rows:
        name = row["style"]
        for entry in row.get("palettes", []):
            if entry.get("colormap"):
                unkept = not entry.get("keeps")
                yield MapUse(entry["colormap"], name, f"{name}'s palette set", unkept=unkept)
        public = (row.get("public") or {}).get("palette")
        if public:
            yield MapUse(public, name, f"{name}'s public palette")
        for shown in row.get("show", []):
            if shown.get("colormap"):
                yield MapUse(shown["colormap"], name, f"{name}'s shown example")
    gone = {row["style"] for row in rows if row.get("status") == "discarded"}
    for name in styles.names():
        out = name in gone
        path = styles.styles_dir() / f"{name}.json"
        suggested = json.loads(path.read_text(encoding="utf-8")).get("suggested_colormap")
        if suggested:
            yield MapUse(suggested, name, f"style {name}'s suggested map", discarded=out)
        for keep in style_keeps.read_record(name).get("keeps", []):
            drawn = (keep.get("render") or {}).get("colormap")
            if drawn:
                yield MapUse(drawn, name, f"a keep of {name}", discarded=out)


def is_score(value: Any) -> bool:
    """A score Matt gives: a whole number 1 to 5, never a float such as `4.0` (which
    `in range(1, 6)` admits and the gallery's stars cannot draw) or a bool."""
    return isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 5


def library_maps() -> set[str]:
    """The library's map names, exactly as spelled: a path test is case-blind on Windows,
    and `entry_for` matches a name exactly, so membership is read off this set."""
    from fractal_wallpapers.paths import colormap_dir

    return {path.stem for path in colormap_dir().glob("*.json")}


def score_of(row: dict[str, Any]) -> int | None:
    """The mode's score: its best entry's."""
    scores = [entry["score"] for entry in row.get("palettes", []) if "score" in entry]
    return max(scores) if scores else None


def open_round(row: dict[str, Any], colormap: str, default: str) -> bool:
    """Put `colormap` in the row's set for its next round; whether the set changed.

    An empty set (a round-one row) gains the mode's own map, `default` (its style file's
    `suggested_colormap`), as entry 0 first: the set's first entry is the stack's own, so
    a tuned entry never lands in that seat.
    """
    palettes = row.setdefault("palettes", [])
    changed = False
    for name in ([default] if not palettes else []) + [colormap]:
        if entry_for(row, name) is None:
            palettes.append({"colormap": name, "values": {}, "keeps": []})
            changed = True
    return changed


#: Members the engine reads at a default when a stage leaves them out, and that default:
#: a drawn stack that omits one draws what the stack spelling it at the default draws.
DEFAULTED = {"opacity": 1.0, "blend": "normal"}


def filled_like(base: dict[str, Any], other: dict[str, Any]) -> dict[str, Any]:
    """`other` with each [`DEFAULTED`] member that `base` spells on a layer or post stage,
    and `other` leaves out, written at the engine's default: a draft that never spelled a
    knob's `opacity` is the same stack, not another structure ([`values_between`])."""
    other = copy.deepcopy(other)
    for part in ("layers", "post"):
        ours, theirs = base.get(part), other.get(part)
        # Stages pair by index only when none is missing: a drawn stack short a layer is
        # aligned by `values_between`'s drops, and a fill here would land on the wrong one.
        if not isinstance(ours, list) or not isinstance(theirs, list) or len(ours) != len(theirs):
            continue
        for mine, stage in zip(ours, theirs, strict=False):
            if isinstance(mine, dict) and isinstance(stage, dict):
                for member, default in DEFAULTED.items():
                    if member in mine and member not in stage:
                        stage[member] = default
    return other


def add_keeps(
    row: dict[str, Any],
    stack: dict[str, Any],
    keeps: list[dict[str, Any]],
    stacks: dict[str, dict[str, Any]],
    left: list[str] | None = None,
) -> list[str]:
    """Lay a round's keeps into the row's palette set; the maps newly in it.

    Each kept tile drawn in the style joins its map's entry, which is made when the set
    lacks it, with the values its drawn stack holds against the mode's (none when the
    tile was a formulation of another structure: the keep's record holds that stack).
    A baseline tile (a named mode's render) is no palette of this mode's. A keep filed
    under another map than before (`style keep --as`) leaves the entry it was in, and an
    entry that leaves empty goes (only kept palettes are saved), its map put in `left`;
    the default entry, the stack's own, stays kept or not, as does a scored one.
    """
    added = []
    held = {id(entry) for entry in row.get("palettes", []) if entry.get("keeps")}
    palettes = row.setdefault("palettes", [])
    for keep in keeps:
        render = keep["render"]
        if "style" not in render:
            continue
        entry = entry_for(row, render["colormap"])
        if entry is None:
            try:
                values = values_between(stack, filled_like(stack, stacks[render["stack"]]))
            except Incompatible:
                values = {}
            entry = {"colormap": render["colormap"], "values": values, "keeps": []}
            palettes.append(entry)
            added.append(render["colormap"])
        for other in palettes:
            if other is not entry and keep["id"] in other.get("keeps", []):
                other["keeps"].remove(keep["id"])
        if keep["id"] not in entry["keeps"]:
            entry["keeps"].append(keep["id"])
    # A scored entry stays even emptied: its score is Matt's, and the row's own `score`
    # is its best entry's (`check_row`), so dropping it is his call, not a re-filing's.
    emptied = [
        entry
        for entry in palettes[1:]
        if id(entry) in held
        and not entry.get("keeps")
        and entry["colormap"] not in added
        and "score" not in entry
    ]
    for entry in emptied:
        palettes.remove(entry)
        if left is not None:
            left.append(entry["colormap"])
    return added


def check_row(
    row: dict[str, Any],
    stack: dict[str, Any],
    keeps: dict[str, Any],
    *,
    maps: set[str] | None = None,
    knobs: list[dict[str, Any]] | None = None,
) -> list[str]:
    """Each way a row's palette set disagrees with its stack, keeps, score and knobs.

    `maps` is the library's map names (`library_maps`), read here when not given: a
    caller checking many rows reads them once. `knobs` is the style's public knobs: every
    setting an entry's tuned members read back to (`knob_readings`) lies in its knob's
    range, so a slider moved off the entry can always come back to it.
    """
    from fractal_wallpapers import styles

    name = row.get("style", "?")
    discarded = row.get("status") == "discarded"
    # A round-one row (no score, no status) has no set until its keeps are back.
    round_one = "status" not in row and "score" not in row
    palettes = row.get("palettes", [] if round_one else None)
    if not isinstance(palettes, list) or (not palettes and not (discarded or round_one)):
        return [f"{name}: names no palettes (a mode is a stack and a palette set)"]
    problems = []
    seen = set()
    maps = maps if maps is not None else library_maps()
    for index, entry in enumerate(palettes):
        colormap = entry.get("colormap")
        if colormap in seen:
            problems.append(f"{name}: palette {colormap} is in the set twice")
        seen.add(colormap)
        if colormap not in maps:
            problems.append(f"{name}: no colormap '{colormap}' in the library")
        values = entry.get("values")
        if not isinstance(values, dict):
            problems.append(f"{name}: palette {colormap} has no values map")
            continue
        if index == 0 and values:
            problems.append(f"{name}: the default palette {colormap} is the stack's own")
        try:
            apply(stack, values)
        except styles.StyleError as refusal:
            problems.append(f"{name}: palette {colormap}: {refusal}")
        else:
            for knob in knobs or []:
                if styles.knob_shape(knob) is not None:
                    continue  # styles.check_public names it
                low, high = knob["range"]
                for reading in sorted(set(knob_readings(stack, values, knob))):
                    if not low - 1e-9 <= reading <= high + 1e-9:
                        problems.append(
                            f"{name}: palette {colormap} sets knob '{knob['name']}' at "
                            f"{reading:g}, outside its range {low:g}..{high:g}"
                        )
        if "score" in entry and not is_score(entry["score"]):
            problems.append(f"{name}: palette {colormap} scores {entry['score']}, not 1 to 5")
        named = entry.get("keeps", [])
        for ident in sorted({ident for ident in named if named.count(ident) > 1}):
            problems.append(f"{name}: palette {colormap} names keep '{ident}' twice")
        for ident in named:
            keep = keeps.get(ident)
            if keep is None:
                problems.append(f"{name}: palette {colormap} names '{ident}', not in its keeps")
            elif keep["render"]["colormap"] != colormap:
                problems.append(f"{name}: keep '{ident}' was drawn in another map")
    for ident, keep in keeps.items():
        render = keep["render"]
        if "style" in render and not any(ident in e.get("keeps", []) for e in palettes):
            problems.append(f"{name}: keep '{ident}' ({render['colormap']}) is in no palette")
    best = score_of(row)
    if best is not None and row.get("score") != best:
        problems.append(f"{name}: score {row.get('score')}, its best palette's is {best}")
    public = row.get("public")
    if public and palettes and public.get("palette") != palettes[0]["colormap"]:
        problems.append(f"{name}: public palette {public.get('palette')} is not the set's first")
    return problems
