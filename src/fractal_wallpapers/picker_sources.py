"""Keep rates of a blind picker by where its tiles came from (`style keep-rates`).

A picker that compares ways of choosing candidates shows every tile under a key that
says nothing of its source; a separate **sources file** maps each key back:

    {"name": "<picker name>",
     "tiles": [{"row": "<row id>", "key": "<key>", "sources": ["eye", "random"],
                "spiral": 0.04, "spiral_band": "none"}, ...]}

A tile two sources chose is shown once and credited to both, so a source's rate is
its tiles kept over its tiles shown, and the sources' counts may sum past the row's.
`spiral_band` is the tile's spiral dominance as the file names it (a call by eye, such as
none, detail or dominant); a tile without one is banded from `spiral`, the spiral probe's
reading of the shown picture (`SPIRAL_BANDS`). The saved choices are conductor's
`<name>.choices.json`: a row's kept keys under `rows[].keys`, every row listed.

A picker that keeps at most one tile per group in a row (one render per palette, say)
gives each tile a `group` instead of `sources`; `style keep-clashes` is its `on_pick`,
listing every row where two kept keys share a group, since the picker itself cannot
limit picks."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

#: The fallback bands by the probe's reading of the shown picture: under 0.1 low, from
#: `palette_fit.DRAFT_SPIRAL` (0.3) spiral-dominated, mixed between.
SPIRAL_BANDS = ((0.1, "low"), (0.3, "mixed"), (float("inf"), "spiral"))


def spiral_band(p: float | None) -> str:
    if p is None:
        return "unread"
    for edge, name in SPIRAL_BANDS:
        if p < edge:
            return name
    return SPIRAL_BANDS[-1][1]


def kept_keys(choices: dict[str, Any]) -> dict[str, set[str]]:
    kept: dict[str, set[str]] = {}
    for row in choices.get("rows", []):
        kept.setdefault(row["id"], set()).update(row.get("keys") or [])
    return kept


def tally(choices: dict[str, Any], sources: dict[str, Any]) -> dict[str, dict]:
    """{table: {(group, row): [kept, shown]}} for tables `source` (by source and row),
    `band` (by spiral band and row) and `source_band` (by source and band, every row)."""
    kept = kept_keys(choices)
    out: dict[str, dict] = {"source": {}, "band": {}, "source_band": {}}

    def add(table: str, cell: tuple[str, str], hit: bool) -> None:
        count = out[table].setdefault(cell, [0, 0])
        count[0] += int(hit)
        count[1] += 1

    for tile in sources["tiles"]:
        hit = tile["key"] in kept.get(tile["row"], set())
        band = tile.get("spiral_band") or spiral_band(tile.get("spiral"))
        for source in tile["sources"]:
            add("source", (source, tile["row"]), hit)
            add("source_band", (source, band), hit)
        add("band", (band, tile["row"]), hit)
    return out


def table_lines(counts: dict[tuple[str, str], list[int]], first: str, second: str) -> list[str]:
    groups = sorted({g for g, _ in counts})
    columns = sorted({c for _, c in counts})
    width = max([len(first), *map(len, groups)]) + 2
    head = f"{first:<{width}}" + "".join(f"{c:>14}" for c in columns) + f"{'all':>14}"
    lines = [f"{first} by {second}", head]
    for g in groups:
        cells, k_all, n_all = [], 0, 0
        for c in columns:
            k, n = counts.get((g, c), [0, 0])
            k_all, n_all = k_all + k, n_all + n
            cells.append(f"{k}/{n} {k / n:4.0%}" if n else "-")
        cells.append(f"{k_all}/{n_all} {k_all / n_all:4.0%}" if n_all else "-")
        lines.append(f"{g:<{width}}" + "".join(f"{x:>14}" for x in cells))
    return lines


def report(choices_path: Path, sources_path: Path) -> list[str]:
    choices = json.loads(Path(choices_path).read_text(encoding="utf-8"))
    sources = json.loads(Path(sources_path).read_text(encoding="utf-8"))
    if choices.get("name") and sources.get("name") and choices["name"] != sources["name"]:
        raise ValueError(f"choices are {choices['name']!r}, sources {sources['name']!r}")
    known = {(t["row"], t["key"]) for t in sources["tiles"]}
    stray = [
        f"{row}/{key}"
        for row, keys in kept_keys(choices).items()
        for key in keys
        if (row, key) not in known
    ]
    counts = tally(choices, sources)
    lines = [f"{sources.get('name', '?')}: keep rate (kept/shown) of {len(known)} tiles"]
    lines += table_lines(counts["source"], "source", "row")
    lines += [""] + table_lines(counts["band"], "spiral band", "row")
    lines += [""] + table_lines(counts["source_band"], "source", "spiral band")
    if stray:
        lines += ["", f"kept keys no tile names (a reference, or another picker's): {stray}"]
    missing = sorted({t["row"] for t in sources["tiles"]} - set(kept_keys(choices)))
    if missing:
        lines += ["", f"rows the choices do not list, read as nothing kept: {missing}"]
    return lines


def clashes(choices: dict[str, Any], sources: dict[str, Any]) -> dict[str, dict[str, list[str]]]:
    """{row: {group: [kept keys]}} for every group holding two or more of a row's keeps."""
    group_of = {(t["row"], t["key"]): t["group"] for t in sources["tiles"] if "group" in t}
    out: dict[str, dict[str, list[str]]] = {}
    for row, keys in sorted(kept_keys(choices).items()):
        by_group: dict[str, list[str]] = {}
        for key in sorted(keys):
            if (row, key) in group_of:
                by_group.setdefault(group_of[row, key], []).append(key)
        shared = {g: ks for g, ks in sorted(by_group.items()) if len(ks) > 1}
        if shared:
            out[row] = shared
    return out


def clash_report(choices_path: Path, sources_path: Path) -> list[str]:
    choices = json.loads(Path(choices_path).read_text(encoding="utf-8"))
    sources = json.loads(Path(sources_path).read_text(encoding="utf-8"))
    if choices.get("name") and sources.get("name") and choices["name"] != sources["name"]:
        raise ValueError(f"choices are {choices['name']!r}, sources {sources['name']!r}")
    found = clashes(choices, sources)
    kept = sum(len(keys) for keys in kept_keys(choices).values())
    grouped = {(t["row"], t["key"]) for t in sources["tiles"] if "group" in t}
    stray = sorted(
        f"{row}/{key}"
        for row, keys in kept_keys(choices).items()
        for key in keys
        if (row, key) not in grouped
    )
    if not found:
        lines = [f"{kept} kept: no row keeps two of one group"]
    else:
        lines = [f"{kept} kept; {len(found)} row(s) keep two of one group:"]
    for row, shared in found.items():
        for group, keys in shared.items():
            lines.append(f"  {row}: {group}: {', '.join(keys)}")
    if stray:
        lines.append(f"kept keys with no group (unchecked): {stray}")
    return lines
