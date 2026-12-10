"""Which mode and target slots of the target-palette pass are filled (`style ledger`).

The goal (Matt, 2026-12-08): five great renders in each mode of `MODES`, each in a
different target's colours (`TARGETS`), no target over-used across the set; only
recoloured picks count, never the accepted wallpapers, and a mode that can't reach five
stays below (2026-12-09). A **slot** is one mode in one target, and it is:

- **filled**: a pick kept from a saved picker;
- **tried**: shown in a saved picker with nothing kept;
- **pending**: shown in a picker whose choices are not saved yet;
- empty otherwise.

A filled slot is also **drawn** when a full-size master of one of its keeps is logged
under `target_finals.root()` (`drawn`; `style finals` draws them): its cell reads
`K<n>d`, and `undrawn` lists every keep still owing a master.

The ledger is derived, never hand-kept: every `target_palette_*` picker's manifest
(`artifacts/pickers/<name>/manifest.json`) and its saved choices
(`<control>/picks/<name>.choices.json`, `style_levels.control_picks`). A row names its
pair in its label, `<mode> in <target> (...)` (a parenthetical after the mode,
`<mode> (<note>) in <target>: ...`, is allowed), the target read by name up to
the first ` (`, `,` or `:` (`target_of`). A row whose label names no pair keeps only keys
`REPLACES` places. Matt's verdicts the files do not say are `NOT_KEEPS` and `REPLACES`.

`next_round` proposes a round: the modes with the fewest filled and pending slots (ties
at random, seeded), each given a target in turn, the least-filled targets first, never a
pair already shown. Which pairs suit is still a person's call.
"""

from __future__ import annotations

import json
import random
import re
from pathlib import Path
from typing import Any

#: The modes the pass fills (Matt, 2026-12-08).
MODES = (
    "bronze_packing",
    "dew_bloom",
    "soft_veils",
    "frost_stipple",
    "grain_fans",
    "paper_layers",
    "tri_mosaic",
    "light_shafts",
    "molten_flow",
    "pour_cells",
    "netted_leaves",
    "storm_clouds",
    "copper_webs",
    "veil_star",
    "veil_shards",
    "flame_wisp_spark",
    "flame_wisp_frost",
    "feather_plumes",
)
#: The working targets, as rows name them (Matt, 2026-12-08)...
TARGETS = (
    "Coral Flame",
    "Midnight Cobalt",
    "Orchid Furnace",
    "Verdigris Foam",
    "Cobalt Furnace",
    "council",
    "F",
    "mardeline",
    "A",
    "gold",  # (Matt, 2026-12-10)
)
#: ...and the targets tried that stay out of the pass.
OTHER_TARGETS = ("commons", "shadalu")
#: How many slots a mode fills.
PER_MODE = 5
#: The pickers the ledger reads: `artifacts/pickers/<PREFIX>*`.
PREFIX = "target_palette_"
#: Rows whose picks are not keeps, `(picker, row)`: 135's Cobalt row is below the bar
#: (Matt, 2026-12-09; item 136 redrew the pair).
NOT_KEEPS = {("target_palette_pairs_r1", "cobalt")}
#: Keys that stand for an earlier picker's key, `(picker, key)` to `(picker, key)`: the
#: replacement fills the original's slot and the original stops counting (Matt,
#: 2026-12-09: 137's redraws of 136's `grain__204` and 134's `cf__030`).
REPLACES = {
    ("target_palette_levers_r1", "grain__204_after"): ("target_palette_cobalt_r2", "grain__204"),
    ("target_palette_levers_r1", "cf__030_after"): ("target_palette_coral_r1", "cf__030"),
}

#: Pairs `next_round` never proposes, as clearly unsuited, `(mode, target)` to why: in a
#: one-hue target light_shafts draws flat two-tone lace with no beams (`data/styles/PALETTES.md`'s
#: **A mode in a target picture's colours**), and item 144 left it out of the light grounds
#: of council, F and A as washing its beams out, and item 151 gold's for the same reason.
#: (Verdigris Foam reads one-hue too, but light_shafts drew a keep there.)
UNSUITED = {
    ("light_shafts", "Midnight Cobalt"): "one-hue target: no beams, 0 of 26 drafts passed (143)",
    ("light_shafts", "Orchid Furnace"): "one-hue target: no beams, 1 of 71 drafts passed (145)",
    ("light_shafts", "Coral Flame"): "one-hue target: no beams, 0 of 36 drafts passed (148)",
    ("light_shafts", "council"): "light ground washes out the beams (144)",
    ("light_shafts", "F"): "light ground washes out the beams (144)",
    ("light_shafts", "A"): "light ground washes out the beams (144)",
    ("light_shafts", "gold"): "light ground (`style tones` median 0.66) washes out the beams (151)",
}

_PAIR = re.compile(r"^(?P<mode>[a-z][a-z0-9_]*)(?: \([^)]*\))? in (?P<target>.+)$")


class LedgerError(ValueError):
    """A picker the ledger cannot read: a kept key it cannot place."""


def target_of(text: str) -> str | None:
    """The target a label's tail names: its text up to the first ` (`, `,` or `:`, matched
    to a name of `TARGETS` or `OTHER_TARGETS` exactly or as the head of a longer file name
    (`<target>_<rest>`); None for one it does not know."""
    head = re.split(r" \(|,|:", text, maxsplit=1)[0].strip()
    for name in sorted(TARGETS + OTHER_TARGETS, key=len, reverse=True):
        if head == name or head.startswith(name + "_") or head.startswith(name + " "):
            return name
    return None


def pair_of(label: str) -> tuple[str, str] | None:
    """`(mode, target)` a row's label names, or None."""
    m = _PAIR.match(label or "")
    if not m:
        return None
    target = target_of(m["target"])
    return (m["mode"], target) if target else None


def pickers(root: Path) -> list[Path]:
    """Every target-palette picker folder under `root` with a manifest, by name."""
    return sorted(p.parent for p in root.glob(f"{PREFIX}*/manifest.json"))


def read(root: Path, picks: Path) -> dict[str, Any]:
    """The ledger: `slots[(mode, target)]` as `{"keeps": [(picker, key)], "tried":
    [picker], "pending": [picker]}`, plus `unread` (rows naming no pair, with nothing kept
    to place)."""
    rows_by_key: dict[tuple[str, str], tuple[str, str]] = {}
    slots: dict[tuple[str, str], dict[str, list]] = {}
    unread: list[str] = []
    replaced = set(REPLACES.values())
    kept_later: list[tuple[tuple[str, str], tuple[str, str]]] = []

    def slot(pair: tuple[str, str]) -> dict[str, list]:
        return slots.setdefault(pair, {"keeps": [], "tried": [], "pending": []})

    for folder in pickers(root):
        name = folder.name
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        saved = picks / f"{name}.choices.json"
        chosen = None
        if saved.is_file():
            choices = json.loads(saved.read_text(encoding="utf-8"))
            chosen = {r["id"]: list(r.get("keys") or []) for r in choices.get("rows", [])}
        for row in manifest.get("rows", []):
            pair = pair_of(row.get("label", ""))
            keys = [] if chosen is None else chosen.get(row["id"], [])
            if pair:
                for option in row.get("options", []):
                    rows_by_key[(name, option["key"])] = pair
            if pair is None:
                for key in keys:
                    if (name, key) not in REPLACES:
                        raise LedgerError(f"{name}/{row['id']}: kept {key} names no pair")
                    kept_later.append(((name, key), REPLACES[(name, key)]))
                if not keys:
                    unread.append(f"{name}/{row['id']}")
                continue
            if chosen is None:
                slot(pair)["pending"].append(name)
                continue
            keeps = [
                (name, k) for k in keys if not k.startswith("target") and (name, k) not in replaced
            ]
            if (name, row["id"]) in NOT_KEEPS:
                keeps = []
            if keeps:
                slot(pair)["keeps"].extend(keeps)
            elif not any((name, k) in replaced for k in keys):
                slot(pair)["tried"].append(name)
    for key, original in kept_later:
        if original not in rows_by_key:
            raise LedgerError(f"{key[0]}: {key[1]} replaces {original[1]}, shown nowhere")
        slot(rows_by_key[original])["keeps"].append(key)
    return {"slots": slots, "unread": unread}


def drawn(ledger: dict[str, Any], finals: Path) -> dict[str, Any]:
    """The ledger with each slot's `drawn` keeps, `(picker, key)`, read from the masters'
    logs under `finals` (`target_finals.logged`): a master counts toward the slot whose
    keeps name its picker and key."""
    from fractal_wallpapers.target_finals import logged

    rows = logged(finals) if finals.is_dir() else []
    masters = {(r.get("picker"), r.get("key")) for r in rows}
    for entry in ledger["slots"].values():
        entry["drawn"] = [k for k in entry["keeps"] if k in masters]
    return ledger


def undrawn(ledger: dict[str, Any]) -> list[tuple[str, str, str, str]]:
    """Every keep in a pass slot with no master, `(mode, target, picker, key)`, in
    `MODES` then `TARGETS` order (`drawn` read first)."""
    out = []
    for mode in MODES:
        for target in TARGETS:
            entry = ledger["slots"].get((mode, target)) or {}
            have = set(entry.get("drawn") or [])
            keeps = entry.get("keeps", [])
            out.extend((mode, target, p, k) for p, k in keeps if (p, k) not in have)
    return out


def state(entry: dict[str, list] | None) -> str:
    """A slot's state: filled, pending, tried or empty (in that precedence)."""
    if not entry:
        return "empty"
    for name in ("keeps", "pending", "tried"):
        if entry[name]:
            return {"keeps": "filled"}.get(name, name)
    return "empty"


def counts(ledger: dict[str, Any]) -> dict[str, dict[str, int]]:
    """Per mode of `MODES`: its `filled`, `pending` and `tried` slots in `TARGETS`."""
    out = {}
    for mode in MODES:
        states = [state(ledger["slots"].get((mode, t))) for t in TARGETS]
        out[mode] = {s: states.count(s) for s in ("filled", "pending", "tried")}
    return out


def table(ledger: dict[str, Any]) -> list[str]:
    """The slot table: a line per mode of `MODES`, a column per target of `TARGETS`
    (`K<n>` filled with n keeps, `d` after it once a master is drawn (`drawn`), `p`
    pending, `t` tried, `.` empty), then filled and filled + pending per mode, and filled
    per target."""
    width = max(len(m) for m in MODES)
    heads = [t if len(t) <= 6 else t.split()[0][:6] for t in TARGETS]
    lines = [f"{'mode':<{width}} " + " ".join(f"{h:>6}" for h in heads) + "  filled  +pend"]
    per_mode = counts(ledger)
    per_target = dict.fromkeys(TARGETS, 0)
    slots_drawn = keeps = keeps_drawn = 0
    for mode in MODES:
        cells = []
        for target in TARGETS:
            entry = ledger["slots"].get((mode, target))
            s = state(entry)
            cell = {"filled": f"K{len(entry['keeps'])}" if entry else "", "pending": "p"}.get(
                s, {"tried": "t", "empty": "."}.get(s, "?")
            )
            if s == "filled" and entry.get("drawn"):
                cell += "d"
                slots_drawn += 1
            if s == "filled":
                keeps += len(entry["keeps"])
                keeps_drawn += len(entry.get("drawn") or [])
            if s == "filled" and entry["pending"]:
                cell += "+p"
            per_target[target] += s == "filled"
            cells.append(f"{cell:>6}")
        c = per_mode[mode]
        totals = f"  {c['filled']:>6}  {c['filled'] + c['pending']:>5}"
        lines.append(f"{mode:<{width}} " + " ".join(cells) + totals)
    lines.append(f"{'filled':<{width}} " + " ".join(f"{per_target[t]:>6}" for t in TARGETS))
    full = sum(min(c["filled"], PER_MODE) for c in per_mode.values())
    lines.append(f"{full} of {PER_MODE * len(MODES)} slots filled toward the goal")
    filled = sum(c["filled"] for c in per_mode.values())
    lines.append(
        f"{slots_drawn} of {filled} filled slots drawn full size ({keeps_drawn} of {keeps} keeps)"
    )
    outside = sorted(
        f"{m} in {t}: {state(e)}"
        for (m, t), e in ledger["slots"].items()
        if (m not in MODES or t not in TARGETS) and state(e) in ("filled", "pending")
    )
    if outside:
        lines.append("outside the pass: " + "; ".join(outside))
    if ledger["unread"]:
        lines.append("rows naming no pair (nothing kept): " + ", ".join(ledger["unread"]))
    return lines


def _matchable(modes: list[str], caps: dict[str, int], free: dict[str, list[str]]) -> bool:
    """Whether every one of `modes` can take a target of its `free` list, no target taken
    more than its `caps` (augmenting paths over the targets' copies)."""
    holder: dict[tuple[str, int], str] = {}

    def take(mode: str, seen: set) -> bool:
        for t in free[mode]:
            for k in range(caps[t]):
                if (t, k) in seen:
                    continue
                seen.add((t, k))
                if (t, k) not in holder or take(holder[(t, k)], seen):
                    holder[(t, k)] = mode
                    return True
        return False

    return all(take(m, set()) for m in modes)


def next_round(
    ledger: dict[str, Any], n: int, seed: int, passed: list[str] | None = None
) -> list[tuple[str, str]]:
    """Up to `n` pairs for the next round: the modes with the fewest filled + pending slots
    (ties broken by `seed`), none already filled to `PER_MODE`, each given a target in turn (the
    least-filled targets first), never a pair shown before nor one `UNSUITED`, and no target
    twice before every target once (as many times as `n` needs). A mode whose tried pairs
    all came up empty ranks below every mode that is filling (Matt, 2026-12-10; item 148).
    A mode no target is left for, alongside the modes before it, is passed over and named
    in `passed`, so a round may come out short, never refused."""
    rng = random.Random(seed)
    per_mode = counts(ledger)
    seen = {pair for pair, e in ledger["slots"].items() if state(e) != "empty"} | set(UNSUITED)
    filled = {t: 0 for t in TARGETS}
    for (m, t), e in ledger["slots"].items():
        if t in filled and m in MODES and state(e) == "filled":
            filled[t] += 1
    modes = [m for m in MODES if per_mode[m]["filled"] < PER_MODE]
    rng.shuffle(modes)

    def rank(m: str) -> tuple[bool, int]:
        c = per_mode[m]
        empty = c["tried"] > 0 and c["filled"] == 0 and c["pending"] == 0
        return empty, c["filled"] + c["pending"]

    modes.sort(key=rank)
    order = sorted(TARGETS, key=lambda t: (filled[t], rng.random()))
    # Each target is used at most as often as `n` needs (once for one pair a target): an early
    # version allowed one more copy and, in item 148, gave F twice and Orchid Furnace none.
    caps = dict.fromkeys(order, -(-n // len(order)))
    free = {m: [t for t in order if (m, t) not in seen] for m in modes}
    chosen: list[str] = []
    for m in modes:
        if len(chosen) == n:
            break
        if _matchable([*chosen, m], caps, free):
            chosen.append(m)
        elif passed is not None:
            passed.append(m)
    # Each chosen mode in turn takes the least-used target, first in order, that leaves the
    # rest placeable.
    out: list[tuple[str, str]] = []
    for i, m in enumerate(chosen):
        used = {t: sum(t == u for _, u in out) for t in order}
        for t in sorted(free[m], key=lambda t: used[t]):  # (stable: order breaks ties)
            if caps[t] and _matchable(chosen[i + 1 :], {**caps, t: caps[t] - 1}, free):
                caps[t] -= 1
                out.append((m, t))
                break
    return out
