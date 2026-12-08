"""How close a rendered picture's colours are to a target picture's, and the maps that get there.

A target-palette fit (`data/styles/STACK.md`'s *The stack and its tone*, `tint`) draws a
mode so its frame's colours *on screen* read as one target picture's. Three steps run
unattended, and this module is all three:

1. **A map from the target** (`map_from_picture`): the picture's median CIELAB `a*`, `b*`
   in equal-count bins of lightness, darkest first, so the map spends its length where
   the picture spends its pixels and its hue moves with brightness as the picture's does.
2. **A score** (`match`): read at 480x270 in CIELAB, `cover` is the mean distance (dE76)
   from the target's colours to the nearest rendered colour (is every target colour
   there?), `foreign` the mean distance the other way (is anything there the target has
   not?), `foreign_share` the share of the render farther than `FOREIGN_DE` from every
   target colour, and `dL` the mean miss of five lightness percentiles; `score` is
   `cover + foreign + dL / 2`, 0 for the target itself up to the sampling (about 1).
3. **A corrected map** (`corrected_map`): a map drawn into renders, moved at each stop's
   lightness by the chroma ratio and hue turn between the target and those renders,
   damped by `gain`; out-of-gamut colours lose chroma, not lightness or hue.

The tone half (the target's `median` and `p10`) is `styles.tones`'; what stays a
person's is the tint, how far to push past the stack's own lights, and the picks.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

#: The size a picture is read at: the statistics are of areas, not of hairlines.
SIZE = (480, 270)
#: The lightness percentiles `match` compares.
PERCENTILES = (5, 25, 50, 75, 95)
#: A rendered colour farther than this (dE76) from every target colour is foreign.
FOREIGN_DE = 15.0
#: How many pixels of each picture `match` compares (seeded, so a score repeats).
SAMPLE = 4000

_M = ((0.4124, 0.3576, 0.1805), (0.2126, 0.7152, 0.0722), (0.0193, 0.1192, 0.9505))
_WHITE = (0.95047, 1.0, 1.08883)


def lab_of(rgb8):
    """CIELAB (D65) of sRGB8 colours, an `(…, 3)` array."""
    import numpy as np

    c = np.asarray(rgb8, dtype=np.float64) / 255.0
    linear = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    xyz = linear @ np.array(_M).T / np.array(_WHITE)
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    return np.stack(
        [116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])], -1
    )


def srgb8_of(lab):
    """sRGB8 of CIELAB colours, each outside the gamut scaled toward grey (its chroma cut,
    its lightness and hue kept) until it fits."""
    import numpy as np

    lab = np.asarray(lab, dtype=np.float64)
    inverse = np.linalg.inv(np.array(_M))

    def linear(scale):
        fy = (lab[..., 0] + 16) / 116
        f = np.stack([fy + lab[..., 1] * scale / 500, fy, fy - lab[..., 2] * scale / 200], -1)
        xyz = np.where(f > 0.206893, f**3, (f - 16 / 116) / 7.787) * np.array(_WHITE)
        return xyz @ inverse.T

    def inside(rgb):
        return np.all((rgb >= -1e-4) & (rgb <= 1 + 1e-4), -1)

    low, high = np.zeros(lab.shape[:-1]), np.ones(lab.shape[:-1])
    whole = inside(linear(1.0))
    for _ in range(14):
        middle = (low + high) / 2
        fits = inside(linear(middle))
        low, high = np.where(fits, middle, low), np.where(fits, high, middle)
    rgb = np.clip(linear(np.where(whole, 1.0, low)), 0, 1)
    encoded = np.where(rgb <= 0.0031308, 12.92 * rgb, 1.055 * rgb ** (1 / 2.4) - 0.055)
    return np.clip(np.round(encoded * 255), 0, 255).astype(int)


def picture_lab(path: Path):
    """A picture's pixels in CIELAB, read at `SIZE` (box-averaged), one row a pixel."""
    import numpy as np
    from PIL import Image

    with Image.open(path) as image:
        small = image.convert("RGB").resize(SIZE, Image.BOX)
    return lab_of(np.asarray(small).reshape(-1, 3))


def _sample(lab, seed: int):
    import numpy as np

    rng = np.random.default_rng(seed)
    return lab[rng.choice(len(lab), size=min(SAMPLE, len(lab)), replace=False)]


def _nearest(a, b):
    """Each row of `a`'s distance to its nearest row of `b`."""
    import numpy as np

    out = np.empty(len(a))
    for start in range(0, len(a), 1000):
        chunk = a[start : start + 1000]
        out[start : start + 1000] = np.sqrt(((chunk[:, None] - b[None]) ** 2).sum(-1).min(1))
    return out


def match(picture: Path, target: Path) -> dict[str, Any]:
    """How close `picture`'s colours are to `target`'s (the module docstring's step 2)."""
    import numpy as np

    rendered, wanted = picture_lab(picture), picture_lab(target)
    ours, theirs = _sample(rendered, 135), _sample(wanted, 134)
    to_render, to_target = _nearest(theirs, ours), _nearest(ours, theirs)
    lightness = np.percentile(rendered[:, 0], PERCENTILES)
    miss = float(np.abs(lightness - np.percentile(wanted[:, 0], PERCENTILES)).mean())
    out = {
        "cover": round(float(to_render.mean()), 2),
        "foreign": round(float(to_target.mean()), 2),
        "foreign_share": round(float((to_target > FOREIGN_DE).mean()), 3),
        "dL": round(miss, 1),
        "L": [round(float(x), 1) for x in lightness],
    }
    out["score"] = round(out["cover"] + out["foreign"] + miss / 2, 2)
    return out


def map_from_picture(target: Path, name: str, stops: int = 32) -> dict[str, Any]:
    """A sequential colormap of `target`'s colour at each lightness (step 1)."""
    import numpy as np

    lab = picture_lab(target)
    bins = np.array_split(np.argsort(lab[:, 0]), stops)
    rgb = srgb8_of(np.array([np.median(lab[b], axis=0) for b in bins]))
    return {
        "schema": 1,
        "name": name,
        "kind": "sequential",
        "source": f"{target.name}'s median colour in {stops} equal-count lightness bins, "
        "darkest first (`fractal-wallpapers style match --write-map`)",
        "stops": [[round(i / (stops - 1), 4), [int(v) for v in c]] for i, c in enumerate(rgb)],
    }


def _by_lightness(lab, centres, width: float = 6.0):
    """Median chroma and hue angle of the pixels within `width` of each lightness; NaN
    where fewer than 50 are."""
    import numpy as np

    chroma = np.hypot(lab[:, 1], lab[:, 2])
    out = np.full((len(centres), 2), np.nan)
    for i, lightness in enumerate(centres):
        near = np.abs(lab[:, 0] - lightness) < width
        if near.sum() >= 50:
            hue = np.arctan2(np.median(lab[near, 2]), np.median(lab[near, 1]))
            out[i] = (np.median(chroma[near]), hue)
    return out


def corrected_map(
    document: dict[str, Any], renders: list[Path], target: Path, name: str, gain: float = 0.6
) -> dict[str, Any]:
    """`document` (a map) moved toward `target` by what `renders` drawn in it show (step 3):
    each stop's chroma scaled by (target / rendered) chroma at its own lightness, raised to
    `gain` and held to 0.7-1.6, and its hue turned by `gain` of the hue miss. A target of
    two hues (`hue_groups`) is read per group: a stop is compared within the group nearest
    its hue, target and rendered pixels alike split by nearest group, so a blue stop is not
    turned by the oranges of its lightness."""
    import numpy as np

    rendered = np.concatenate([_sample(picture_lab(p), 135) for p in renders])
    wanted_lab = picture_lab(target)
    stops = document["stops"]
    lab = lab_of(np.array([s[1] for s in stops], dtype=np.float64))
    groups = hue_groups(wanted_lab)

    def group_of(pixels):
        hue = np.degrees(np.arctan2(pixels[:, 2], pixels[:, 1]))
        return np.argmin(np.stack([_angle(hue, g["hue"]) for g in groups]), 0)

    wanted = np.full((len(lab), 2), np.nan)
    got = np.full((len(lab), 2), np.nan)
    stop_group = group_of(lab)
    stop_group[np.hypot(lab[:, 1], lab[:, 2]) < GREY_CHROMA / 2] = 0
    target_group, rendered_group = group_of(wanted_lab), group_of(rendered)
    for g in range(len(groups)):
        mine = stop_group == g
        if len(groups) == 1:
            wanted[mine] = _by_lightness(wanted_lab, lab[mine, 0])
            got[mine] = _by_lightness(rendered, lab[mine, 0])
        else:
            wanted[mine] = _by_lightness(wanted_lab[target_group == g], lab[mine, 0])
            got[mine] = _by_lightness(rendered[rendered_group == g], lab[mine, 0])
    with np.errstate(divide="ignore", invalid="ignore"):
        ratio = wanted[:, 0] / got[:, 0]
    ratio = np.clip(np.where(np.isfinite(ratio), ratio, 1.0) ** gain, 0.7, 1.6)
    turn = np.angle(np.exp(1j * (wanted[:, 1] - got[:, 1])))
    turn = np.where(np.isfinite(turn), turn, 0.0) * gain
    chroma = np.hypot(lab[:, 1], lab[:, 2]) * ratio
    hue = np.arctan2(lab[:, 2], lab[:, 1]) + turn
    moved = srgb8_of(np.stack([lab[:, 0], chroma * np.cos(hue), chroma * np.sin(hue)], -1))
    return {
        **document,
        "name": name,
        "source": f"{document['name']} corrected toward {target.name} by {len(renders)} "
        f"renders (gain {gain})",
        "stops": [[s[0], [int(v) for v in c]] for s, c in zip(stops, moved, strict=True)],
    }


#: A pixel below this CIELAB chroma has no hue worth grouping.
GREY_CHROMA = 12.0
#: A second hue group counts when it holds this share of the chromatic pixels and its
#: centre is at least `GROUP_APART` degrees from the first.
GROUP_SHARE = 0.15
GROUP_APART = 60.0


def _angle(a, b):
    """The unsigned difference of two hue angles, in degrees."""
    import numpy as np

    return np.abs((np.asarray(a) - np.asarray(b) + 180.0) % 360.0 - 180.0)


def hue_groups(lab) -> list[dict[str, float]]:
    """The hues a set of CIELAB colours is made of: one group, or two where the
    chromatic colours split into two hues `GROUP_APART` apart each holding
    `GROUP_SHARE` (a blue-and-orange target). Each `{"hue": degrees, "share": of the
    chromatic colours}`, the larger first. Grey colours alone make one group at hue 0."""
    import numpy as np

    lab = np.asarray(lab, dtype=np.float64)
    chroma = np.hypot(lab[:, 1], lab[:, 2])
    hue = np.degrees(np.arctan2(lab[:, 2], lab[:, 1]))[chroma >= GREY_CHROMA]
    if len(hue) == 0:
        return [{"hue": 0.0, "share": 1.0}]

    def centre(angles):
        radians = np.radians(angles)
        return float(np.degrees(np.arctan2(np.sin(radians).mean(), np.cos(radians).mean())))

    one = centre(hue)
    # Two-means on the circle, started from the colour farthest from the mean hue.
    centres = [one, float(hue[np.argmax(_angle(hue, one))])]
    for _ in range(20):
        nearer = _angle(hue, centres[0]) <= _angle(hue, centres[1])
        if nearer.all() or not nearer.any():
            break
        centres = [centre(hue[nearer]), centre(hue[~nearer])]
    nearer = _angle(hue, centres[0]) <= _angle(hue, centres[1])
    shares = [float(nearer.mean()), float(1 - nearer.mean())]
    if min(shares) < GROUP_SHARE or _angle(*centres) < GROUP_APART:
        return [{"hue": round(one, 1), "share": 1.0}]
    order = np.argsort(shares)[::-1]
    return [{"hue": round(centres[i], 1), "share": round(shares[i], 3)} for i in order]


def group_presence(picture: Path, target: Path) -> list[float]:
    """Each of `target`'s hue groups' share of `picture`'s chromatic pixels over its share
    of the target's, the larger group first: 1 is the target's balance, near 0 a hue the
    picture has lost (a blue-and-orange target drawn nearly all orange)."""
    import numpy as np

    groups = hue_groups(picture_lab(target))
    if len(groups) < 2:
        return [1.0]
    lab = picture_lab(picture)
    hue = np.degrees(np.arctan2(lab[:, 2], lab[:, 1]))[np.hypot(lab[:, 1], lab[:, 2]) >= 12]
    if len(hue) == 0:
        return [0.0] * len(groups)
    nearest = np.argmin(np.stack([_angle(hue, g["hue"]) for g in groups]), 0)
    return [round(float((nearest == i).mean()) / g["share"], 2) for i, g in enumerate(groups)]


#: `group_scores` reads chroma in CIELAB lightness bins this wide...
CHROMA_BIN = 10.0
#: ...comparing only bins where the target's group has at least this many pixels.
CHROMA_BIN_MIN = 30
#: A drawn hue group is vivid when its chroma at each lightness is at least this share of
#: the target's (`vivid`; calibrated in item 136 on Matt's verdict on 135's Cobalt row).
VIVID = 0.8
#: ...and present when its share of the chromatic pixels is at least this share of the
#: target's (`group_presence`'s reading).
PRESENT = 0.4


def _group_index(lab, groups):
    """Each colour's nearest hue group by hue, -1 for a grey one."""
    import numpy as np

    hue = np.degrees(np.arctan2(lab[:, 2], lab[:, 1]))
    nearest = np.argmin(np.stack([_angle(hue, g["hue"]) for g in groups]), 0)
    nearest[np.hypot(lab[:, 1], lab[:, 2]) < GREY_CHROMA] = -1
    return nearest


def group_scores(picture: Path, target: Path) -> list[dict[str, float]]:
    """Per hue group of `target` (`hue_groups`), the larger first, how `picture` draws it:
    `share` (the group's share of `picture`'s chromatic pixels over its share of the
    target's, as `group_presence`: a dark ground lowers neither),
    `dL` (its median CIELAB lightness less the target group's) and `chroma` (its median
    chroma at each lightness over the target group's at the same lightness, the bins
    `CHROMA_BIN` wide weighted by `picture`'s pixels in them: 1 is as vivid as the
    target, a layer-dulled orange about 0.6). A group `picture` lacks reads 0."""
    import numpy as np

    wanted = picture_lab(target)
    groups = hue_groups(wanted)
    drawn = picture_lab(picture)
    theirs, ours = _group_index(wanted, groups), _group_index(drawn, groups)
    out = []
    t_all, d_all = max(int((theirs >= 0).sum()), 1), max(int((ours >= 0).sum()), 1)
    for i in range(len(groups)):
        t, d = wanted[theirs == i], drawn[ours == i]
        row = {"share": round(len(d) / d_all / max(len(t) / t_all, 1e-9), 2)}
        if len(d) < CHROMA_BIN_MIN or len(t) < CHROMA_BIN_MIN:
            out.append({**row, "dL": 0.0, "chroma": 0.0})
            continue
        row["dL"] = round(float(np.median(d[:, 0]) - np.median(t[:, 0])), 1)
        t_c, d_c = np.hypot(t[:, 1], t[:, 2]), np.hypot(d[:, 1], d[:, 2])
        ratios, weights = [], []
        for low in np.arange(0.0, 100.0, CHROMA_BIN):
            in_t = (t[:, 0] >= low) & (t[:, 0] < low + CHROMA_BIN)
            in_d = (d[:, 0] >= low) & (d[:, 0] < low + CHROMA_BIN)
            if in_t.sum() >= CHROMA_BIN_MIN and in_d.any():
                ratios.append(np.median(d_c[in_d]) / np.median(t_c[in_t]))
                weights.append(in_d.sum())
        chroma = float(np.average(ratios, weights=weights)) if weights else 0.0
        out.append({**row, "chroma": round(chroma, 2)})
    return out


def vivid(scores: list[dict[str, float]]) -> bool:
    """Whether every hue group `group_scores` read is drawn as vivid as the target
    (`VIVID`) and present (`PRESENT`): 135's dull Cobalt oranges fail, the target passes."""
    return all(g["chroma"] >= VIVID and g["share"] >= PRESENT for g in scores)


#: A drawn frame has a light (dark) end when its share of pixels at least as light as the
#: target's 90th percentile (as dark as its 10th) is at least this share of the target's
#: 10% (`ends`; item 137: 136's grain_fans in Cobalt Furnace, its cream missing, read
#: 0.1 to 0.3 light, the target 1).
ENDS = 0.5


def ends(picture: Path, target: Path) -> dict[str, float]:
    """Whether `picture` reaches `target`'s light and dark ends: `light` is the share of
    its pixels at least as light (CIELAB `L*`) as the target's 90th percentile over the
    target's own 10%, `dark` the share at most as light as its 10th over 10%; 1 is the
    target's, near 0 an end the picture never reaches (a frame with no cream, or no
    shadow). `ranged` is both at least `ENDS`."""
    import numpy as np

    wanted, drawn = picture_lab(target)[:, 0], picture_lab(picture)[:, 0]
    low, high = np.percentile(wanted, [10, 90])
    light = float((drawn >= high).mean()) / max(float((wanted >= high).mean()), 1e-9)
    dark = float((drawn <= low).mean()) / max(float((wanted <= low).mean()), 1e-9)
    out = {"light": round(light, 2), "dark": round(dark, 2)}
    return {**out, "ranged": bool(light >= ENDS and dark >= ENDS)}


def oklab_of(rgb8):
    """OKLab of sRGB8 colours, an `(…, 3)` array (the engine's tint reads OKLab)."""
    import numpy as np

    c = np.asarray(rgb8, dtype=np.float64) / 255.0
    linear = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    lms = (
        linear
        @ np.array(
            [
                [0.4122214708, 0.5363325363, 0.0514459929],
                [0.2119034982, 0.6806995451, 0.1073969566],
                [0.0883024619, 0.2817188376, 0.6299787005],
            ]
        ).T
    )
    return (
        np.cbrt(lms)
        @ np.array(
            [
                [0.2104542553, 0.7936177850, -0.0040720468],
                [1.9779984951, -2.4285922050, 0.4505937099],
                [0.0259040371, 0.7827717662, -0.8086757660],
            ]
        ).T
    )


def tone_ramps(target: Path, bins: int = 16) -> list[list[list[float]]]:
    """`target`'s colour by lightness per hue group, for the engine's `/tone/ramps`: each
    group's pixels (a grey one joining the group nearest its hue, as `TargetColours`') in
    `bins` equal-count bins of OKLab lightness, each bin its median lightness, its median
    chroma and its mean hue as OKLab `[L, a, b]`, darkest first. The median chroma is the
    target's own pixels' (a map's ramp would carry its stops' blends, duller)."""
    import numpy as np
    from PIL import Image

    with Image.open(target) as image:
        small = np.asarray(image.convert("RGB").resize(SIZE, Image.BOX)).reshape(-1, 3)
    lab, ok = lab_of(small), oklab_of(small)
    groups = hue_groups(lab)
    hue = np.degrees(np.arctan2(lab[:, 2], lab[:, 1]))
    nearest = np.argmin(np.stack([_angle(hue, g["hue"]) for g in groups]), 0)
    out = []
    for i in range(len(groups)):
        own = ok[nearest == i]
        own = own[np.argsort(own[:, 0])]
        ramp = []
        for part in np.array_split(own, min(bins, max(1, len(own)))):
            if not len(part):
                continue
            turn = np.arctan2(part[:, 2], part[:, 1])
            mean = np.arctan2(np.sin(turn).mean(), np.cos(turn).mean())
            c = float(np.median(np.hypot(part[:, 1], part[:, 2])))
            l_mid = float(np.median(part[:, 0]))
            ramp.append([round(l_mid, 4), round(c * np.cos(mean), 4), round(c * np.sin(mean), 4)])
        out.append(ramp)
    return out


class TargetColours:
    """A target picture's colour at any lightness within any of its hue groups: per group,
    the median `a*`, `b*` of its pixels in equal-count lightness bins, read between bins
    and held flat beyond its ends. Grey pixels join the group nearest their hue."""

    BINS = 16

    def __init__(self, target: Path):
        import numpy as np

        lab = picture_lab(target)
        self.groups = hue_groups(lab)
        hue = np.degrees(np.arctan2(lab[:, 2], lab[:, 1]))
        nearest = np.argmin(np.stack([_angle(hue, g["hue"]) for g in self.groups]), 0)
        self.ramps = []
        for i in range(len(self.groups)):
            own = lab[nearest == i]
            bins = np.array_split(own[np.argsort(own[:, 0])], min(self.BINS, max(1, len(own))))
            self.ramps.append(np.array([np.median(b, axis=0) for b in bins if len(b)]))

    def group_of(self, hue: float, chroma: float) -> int:
        """The group a colour of this hue belongs to; a grey one, the largest group."""
        if chroma < GREY_CHROMA / 2 or len(self.groups) == 1:
            return 0
        return min(range(len(self.groups)), key=lambda i: _angle(hue, self.groups[i]["hue"]))

    def at(self, lightness: float, group: int = 0):
        """The CIELAB colour of `group` at `lightness` (that lightness kept)."""
        import numpy as np

        ramp = self.ramps[group]
        a = np.interp(lightness, ramp[:, 0], ramp[:, 1])
        b = np.interp(lightness, ramp[:, 0], ramp[:, 2])
        return np.array([lightness, a, b])


def _matched_groups(source_groups, target_groups) -> list[int]:
    """Which target group each source group takes: by nearest hue for one target group or
    one source group, else the pairing of two with the smaller total hue turn."""
    if len(target_groups) == 1:
        return [0] * len(source_groups)
    if len(source_groups) == 1:
        hue = source_groups[0]["hue"]
        return [min(range(len(target_groups)), key=lambda i: _angle(hue, target_groups[i]["hue"]))]
    straight = sum(
        _angle(s["hue"], t["hue"]) for s, t in zip(source_groups, target_groups, strict=False)
    )
    crossed = _angle(source_groups[0]["hue"], target_groups[1]["hue"]) + _angle(
        source_groups[1]["hue"], target_groups[0]["hue"]
    )
    return [0, 1] if straight <= crossed else [1, 0]


def _colours_toward(rgb8, target: TargetColours):
    """sRGB8 colours each moved to `target`'s colour at its own lightness, in the target
    group its own hue group is matched with (`_matched_groups`)."""
    import numpy as np

    lab = lab_of(np.asarray(rgb8, dtype=np.float64).reshape(-1, 3))
    own = hue_groups(lab)
    pairing = _matched_groups(own, target.groups)
    chroma = np.hypot(lab[:, 1], lab[:, 2])
    hue = np.degrees(np.arctan2(lab[:, 2], lab[:, 1]))
    out = []
    for colour, c, h in zip(lab, chroma, hue, strict=True):
        if len(own) == 1:
            group = pairing[0]
        elif c < GREY_CHROMA / 2:
            group = 0
        else:
            group = pairing[min(range(len(own)), key=lambda i: _angle(h, own[i]["hue"]))]
        out.append(target.at(colour[0], group))
    return srgb8_of(np.array(out))


def recoloured_map(document: dict[str, Any], target: Path, name: str) -> dict[str, Any]:
    """A mode's own map with each stop's colour taken from `target` at the stop's own
    lightness: the map's lightness structure (where it is dark, where light, what a
    `{"palette": t}` paint reads) is kept, and its hues become the target's, a map of two
    hue groups (teal and orange) giving each its matched target group (blue and orange)."""
    import numpy as np

    colours = _colours_toward([s[1] for s in document["stops"]], TargetColours(target))
    return {
        **document,
        "name": name,
        "source": f"{document['name']} recoloured from {target.name} at each stop's "
        "lightness (`colour_match.recoloured_map`)",
        "stops": [
            [s[0], [int(v) for v in c]]
            for s, c in zip(document["stops"], np.asarray(colours), strict=False)
        ],
    }


def recoloured_paints(stack: dict[str, Any], target: Path) -> list[tuple[str, dict]]:
    """`(pointer, paint)` sets moving every fixed `{"rgb": …}` paint in a stack (a layer's
    colour, a light's highlight, the interior) to `target`'s colour at the paint's own
    lightness, nearest its hue among the target's groups: a pink-white highlight in a
    green target becomes a green-white one, a dark plum ink a dark green."""
    import numpy as np

    found: list[tuple[str, str]] = []

    def walk(node, pointer):
        if isinstance(node, dict):
            if set(node) == {"rgb"} and isinstance(node["rgb"], str):
                found.append((pointer, node["rgb"]))
                return
            for key, value in node.items():
                walk(value, f"{pointer}/{key}")
        elif isinstance(node, list):
            for i, value in enumerate(node):
                walk(value, f"{pointer}/{i}")

    walk(stack, "")
    if not found:
        return []
    colours = TargetColours(target)
    rgb = np.array([[int(h[i : i + 2], 16) for i in (1, 3, 5)] for _, h in found], float)
    lab = lab_of(rgb)
    out = []
    for (pointer, _), colour in zip(found, lab, strict=True):
        hue = float(np.degrees(np.arctan2(colour[2], colour[1])))
        group = colours.group_of(hue, float(np.hypot(colour[1], colour[2])))
        moved = srgb8_of(colours.at(colour[0], group)[None])[0]
        out.append((pointer, {"rgb": "#" + "".join(f"{int(v):02x}" for v in moved)}))
    return out


def write_map(document: dict[str, Any], folder: Path) -> Path:
    """Write a map file into `folder` as `<name>.json` (the engine reads a map by name)."""
    path = folder / f"{document['name']}.json"
    folder.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=1) + "\n", encoding="utf-8", newline="\n")
    return path
