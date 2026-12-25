"""How much of a target-palette round is spirals: read, weighed and capped, never purged.

Matt's ruling (`docs/rulings.md`'s *Target palettes*): spirals are limited for diversity in
the final set. Two readings of the shipped spiral probe serve that, both off without torch:

- **the place** (`spiral_scores` for a published seat, `probe_spirals` for any other), which
  `palette_places.plan` weighs seats by (`spiral_weight`) and caps (`SPIRAL_CAP`);
- **the draft itself** (`probe_pictures`, `spiral_drafts`), which sees the spirals a mode
  draws where the place's neutral render showed none; `spiral_cut` is the reading at which
  a run's draft is captioned `SPIRAL` (`palette_fit.sheets`).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fractal_wallpapers import jsonl

#: A seat whose spiral probability is above this is spiral-dominated (138 read 0.2 and
#: over so by eye, 0.1 to 0.2 mixed; 0.2 marks about 16% of the published seats)...
MAX_P_SPIRAL = 0.2
#: ...and planning weighs every seat away from a classic spiral without purging one (Matt,
#: 2026-12-08: spirals are limited, not purged, for diversity in the final set): a seat
#: the spiral probe reads at or under `SPIRAL_FREE` is planned as drawn, one above it kept
#: at a chance falling linearly to `SPIRAL_FLOOR` at `MAX_P_SPIRAL` and held there
#: (`spiral_weight`), and spiral-dominated seats fill at most `SPIRAL_CAP` of a plan. A
#: seat no record scores (one nudged off a keep) is read by the probe itself
#: (`probe_spirals`).
SPIRAL_FREE = 0.05
SPIRAL_FLOOR = 0.25
SPIRAL_CAP = 0.25
#: A draft the same probe, read off the draft picture itself, puts at or over this, and
#: over `SPIRAL_LIFT` times the run's median draft, is captioned SPIRAL and sheeted after
#: the rest (`spiral_cut`; item 138: on copper_webs' 96 drafts, median 0.06, the four
#: at 0.34 to 0.53 were classic spirals by eye, which the place's neutral render had read
#: at 0.03 to 0.11; stirred_ink's curls read 0.4 to 0.9 with no spiral among them, so
#: the cut is relative to the mode's own texture).
DRAFT_SPIRAL = 0.3
SPIRAL_LIFT = 3.0


def spiral_scores(stamp: str) -> dict[str, float | None]:
    """A published record's seats' spiral probability (`p_spiral`), None where the
    record has none; a seat the probe's verdict calls a spiral reads 1."""
    from fractal_wallpapers.curation import tentative

    try:
        rows = tentative.read_rows(stamp)
    except tentative.TentativeRefused:
        return {}
    out: dict[str, float | None] = {}
    for row in rows:
        p = row.get("p_spiral")
        out[str(row["key"])] = (
            1.0 if row.get("spiral") is True else (None if p is None else float(p))
        )
    return out


def spiral_weight(p: float | None) -> float:
    """The chance a seat of spiral probability `p` is planned (`SPIRAL_FREE`,
    `SPIRAL_FLOOR`); an unread seat (None) is planned as drawn. Never 0: a spiral is
    limited (`SPIRAL_CAP`), not purged."""
    if p is None or p <= SPIRAL_FREE:
        return 1.0
    if p >= MAX_P_SPIRAL:
        return SPIRAL_FLOOR
    t = (p - SPIRAL_FREE) / (MAX_P_SPIRAL - SPIRAL_FREE)
    return 1.0 - t * (1.0 - SPIRAL_FLOOR)


def spiral_dominated(p: float | None) -> bool:
    """A seat the probe reads as spiral-dominated (`MAX_P_SPIRAL`)."""
    return p is not None and p > MAX_P_SPIRAL


def probe_spirals(locations: list[dict[str, Any]], folder: Path) -> list[float] | None:
    """The shipped spiral probe's `P(spiral)` for each location, off its neutral render
    (`models.spiral_probe`; about a second a location on CPU), or None on an install
    without torch, where an unread seat is planned as drawn."""
    try:
        import torch  # noqa: F401

        from fractal_wallpapers.models import spiral_probe
    except ImportError:
        return None
    try:
        features = spiral_probe.features(
            locations, directory=folder / "neutral", log=lambda *_: None
        )
        document = spiral_probe.read(spiral_probe.probe_path(spiral_probe.SHIPPED))
        return [float(p) for p in spiral_probe.score(document, features)]
    except Exception as failure:  # (offline weights, a failed neutral render: plan unread)
        print(f"spiral probe unavailable, seats planned unread: {failure}")
        return None


def probe_pictures(pictures: list[Path], folder: Path) -> list[float] | None:
    """The shipped spiral probe read off finished pictures (each resized to the neutral
    render's frame into `folder/probe/`), or None without torch. A reading of a coloured
    picture, not of the place, so it sees what the drafts show (`DRAFT_SPIRAL`)."""
    try:
        import torch
        from PIL import Image

        from fractal_wallpapers.curation import neutral
        from fractal_wallpapers.models import embedding, spiral_probe
    except ImportError:
        return None
    small = folder / "probe"
    small.mkdir(parents=True, exist_ok=True)
    try:
        paths = []
        for picture in pictures:
            to = small / f"{picture.stem}.png"
            with Image.open(picture) as opened:
                opened.convert("RGB").resize(neutral.RESOLUTION, Image.LANCZOS).save(to)
            paths.append(to)
        device = "cuda" if torch.cuda.is_available() else "cpu"
        model = embedding.build().to(device)
        config = embedding.data_config(model)
        features = embedding.encode(model, paths, device, config["mean"], config["std"])
        document = spiral_probe.read(spiral_probe.probe_path(spiral_probe.SHIPPED))
        return [float(p) for p in spiral_probe.score(document, features)]
    except Exception as failure:  # (a run's drafts outrank their spiral captions)
        print(f"spiral probe unavailable, drafts left unread: {failure}")
        return None


def spiral_cut(results: list[dict[str, Any]]) -> float:
    """The draft spiral reading at or over which a run's draft is called a spiral
    (`DRAFT_SPIRAL`, `SPIRAL_LIFT`); above 1 (none) when no draft was read."""
    import statistics

    read = [r["match"]["spiral"] for r in results if "spiral" in r.get("match", {})]
    if not read:
        return 2.0
    return max(DRAFT_SPIRAL, SPIRAL_LIFT * statistics.median(read))


def spiral_drafts(folder: Path, results: list[dict[str, Any]]) -> bool:
    """Each drawn draft's `match.spiral` (`probe_pictures`) and whether the run calls it a
    spiral (the row's `spiral`: at or over `spiral_cut`), `folder/drafts.jsonl` rewritten
    with them; False (nothing written) without torch."""
    ok = [r for r in results if r["status"] == "ok"]
    read = probe_pictures([folder / r["stage"] / r["picture"] for r in ok], folder) if ok else None
    if read is None:
        return False
    for result, p in zip(ok, read, strict=True):
        result["match"]["spiral"] = round(p, 3)
    cut = spiral_cut(results)
    for result in ok:
        result["spiral"] = result["match"]["spiral"] >= cut
    jsonl.write(folder / "drafts.jsonl", results)
    return True
