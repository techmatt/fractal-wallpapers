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
    `gain` and held to 0.7-1.6, and its hue turned by `gain` of the hue miss."""
    import numpy as np

    rendered = np.concatenate([_sample(picture_lab(p), 135) for p in renders])
    stops = document["stops"]
    lab = lab_of(np.array([s[1] for s in stops], dtype=np.float64))
    wanted = _by_lightness(picture_lab(target), lab[:, 0])
    got = _by_lightness(rendered, lab[:, 0])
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


def write_map(document: dict[str, Any], folder: Path) -> Path:
    """Write a map file into `folder` as `<name>.json` (the engine reads a map by name)."""
    path = folder / f"{document['name']}.json"
    folder.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=1) + "\n", encoding="utf-8", newline="\n")
    return path
