"""`style ledger`: the target-palette pass's slots, derived from pickers and saved choices."""

import json

import pytest

from fractal_wallpapers import target_ledger
from fractal_wallpapers.cli import main


def _picker(root, name, rows, choices=None, picks=None):
    folder = root / name
    folder.mkdir(parents=True)
    manifest = {
        "name": name,
        "rows": [
            {"id": rid, "label": label, "options": [{"key": "target"}] + [{"key": k} for k in keys]}
            for rid, label, keys in rows
        ],
    }
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    if choices is not None:
        saved = {"name": name, "rows": [{"id": rid, "keys": keys} for rid, keys in choices.items()]}
        (picks / f"{name}.choices.json").write_text(json.dumps(saved), encoding="utf-8")


@pytest.fixture
def store(tmp_path, monkeypatch):
    pickers, picks = tmp_path / "pickers", tmp_path / "picks"
    pickers.mkdir()
    picks.mkdir()
    monkeypatch.setattr(
        target_ledger, "REPLACES", {("target_palette_b", "x1_after"): ("target_palette_a", "x1")}
    )
    monkeypatch.setattr(target_ledger, "NOT_KEEPS", {("target_palette_a", "low")})
    _picker(
        pickers,
        "target_palette_a",
        [
            ("r1", "grain_fans in Cobalt Furnace, new locations (1280x720 ss2)", ["x1", "x2"]),
            ("r2", "soft_veils (one hue) in Coral Flame: split", ["y1"]),
            ("low", "dew_bloom in F (1280x720 ss2)", ["z1"]),
            ("r4", "storm_clouds in commons_Mandelbrot_3 (1280x720 ss2)", ["w1"]),
        ],
        {"r1": ["x1"], "r2": [], "low": ["z1"], "r4": ["w1"]},
        picks,
    )
    _picker(
        pickers,
        "target_palette_b",
        [("before_after", "Before and after", ["x1_before", "x1_after"])],
        {"before_after": ["x1_after"]},
        picks,
    )
    _picker(pickers, "target_palette_c", [("p", "veil_star in council (1280x720 ss2)", ["v1"])])
    _picker(pickers, "other_picker", [("q", "tri_mosaic in council", ["u1"])], {"q": ["u1"]}, picks)
    return pickers, picks


def test_target_names_read_from_labels():
    assert target_ledger.pair_of("grain_fans in Cobalt Furnace, new (x)") == (
        "grain_fans",
        "Cobalt Furnace",
    )
    assert target_ledger.pair_of("netted_leaves in F (1280x720 ss2)") == ("netted_leaves", "F")
    assert target_ledger.pair_of("pour_cells in commons_Mandelbrot_3_X (1280)")[1] == "commons"
    assert target_ledger.pair_of("Before and after: three picks") is None
    assert target_ledger.pair_of("grain_fans in Nowhere") is None


def test_slots_are_filled_tried_or_pending(store):
    ledger = target_ledger.read(*store)
    slots = ledger["slots"]
    # a replacement fills the original's slot, and the original stops counting
    assert slots[("grain_fans", "Cobalt Furnace")]["keeps"] == [("target_palette_b", "x1_after")]
    assert target_ledger.state(slots[("soft_veils", "Coral Flame")]) == "tried"
    # a row Matt ruled below the bar keeps nothing
    assert target_ledger.state(slots[("dew_bloom", "F")]) == "tried"
    assert target_ledger.state(slots[("veil_star", "council")]) == "pending"
    assert target_ledger.state(slots[("storm_clouds", "commons")]) == "filled"
    # only target_palette_* pickers are read
    assert ("tri_mosaic", "council") not in slots
    counts = target_ledger.counts(ledger)
    assert counts["grain_fans"] == {"filled": 1, "pending": 0, "tried": 0}
    assert counts["veil_star"]["pending"] == 1


def test_a_kept_key_naming_no_pair_refuses(store):
    pickers, picks = store
    _picker(pickers, "target_palette_d", [("x", "Something", ["k"])], {"x": ["k"]}, picks)
    with pytest.raises(target_ledger.LedgerError, match="names no pair"):
        target_ledger.read(pickers, picks)


def test_next_round_takes_the_emptiest_modes_and_never_repeats_a_pair(store):
    ledger = target_ledger.read(*store)
    pairs = target_ledger.next_round(ledger, 9, seed=1)
    assert len(pairs) == 9
    assert len({m for m, _ in pairs}) == 9
    assert all(m in target_ledger.MODES and t in target_ledger.TARGETS for m, t in pairs)
    # each target once before any twice
    targets = [t for _, t in pairs]
    assert len(set(targets)) == len(target_ledger.TARGETS)
    shown = {p for p, e in ledger["slots"].items() if target_ledger.state(e) != "empty"}
    assert not shown & set(pairs)
    # the modes with something already (grain_fans filled, veil_star pending) come last
    assert "grain_fans" not in {m for m, _ in pairs}
    assert target_ledger.next_round(ledger, 9, seed=1) == pairs


def test_next_round_passes_a_shown_target_to_the_next_free_one(tmp_path):
    # Every mode but one filled to the goal in the first five targets; the one left has
    # four of those and has been shown in F: whichever target sorts first, it gets a
    # free one (an early version cut the targets to `n` and refused).
    slots = {
        (m, t): {"keeps": [("p", "k")], "tried": [], "pending": []}
        for m in target_ledger.MODES[1:]
        for t in target_ledger.TARGETS[:5]
    }
    last = target_ledger.MODES[0]
    for t in target_ledger.TARGETS[:4]:
        slots[(last, t)] = {"keeps": [("p", "k")], "tried": [], "pending": []}
    slots[(last, "F")] = {"keeps": [], "tried": ["p"], "pending": []}
    ledger = {"slots": slots, "unread": []}
    for seed in range(8):
        (pair,) = target_ledger.next_round(ledger, 1, seed)
        assert pair[0] == last and pair[1] in ("Cobalt Furnace", "council", "mardeline", "A")


def test_cli_prints_the_table(store, capsys, tmp_path):
    pickers, picks = store
    finals = tmp_path / "finals"
    args = ["style", "ledger", "--pickers", str(pickers), "--picks", str(picks)]
    assert main([*args, "--finals", str(finals), "--undrawn"]) == 0
    out = capsys.readouterr().out
    assert "grain_fans" in out and "K1" in out and "K1d" not in out
    assert "outside the pass: storm_clouds in commons: filled" in out
    assert "0 of 1 filled slots drawn full size (0 of 1 keeps)" in out
    assert "grain_fans in Cobalt Furnace: target_palette_b x1_after" in out


def test_a_logged_master_draws_its_slot(store, tmp_path):
    finals = tmp_path / "finals"
    (finals / "grain_fans").mkdir(parents=True)
    row = {
        "picture": "grain_fans__x1_after.png",
        "style": "grain_fans",
        "picker": "target_palette_b",
        "key": "x1_after",
        "target": "Cobalt Furnace",
    }
    stray = {**row, "key": "x2"}  # a master no keep names counts toward nothing
    (finals / "grain_fans" / "renders.jsonl").write_text(
        json.dumps(row) + "\n" + json.dumps(stray) + "\n", encoding="utf-8"
    )
    ledger = target_ledger.drawn(target_ledger.read(*store), finals)
    assert ledger["slots"][("grain_fans", "Cobalt Furnace")]["drawn"] == [
        ("target_palette_b", "x1_after")
    ]
    assert target_ledger.undrawn(ledger) == []
    lines = target_ledger.table(ledger)
    assert any(line.startswith("grain_fans") and "K1d" in line for line in lines)
    assert "1 of 1 filled slots drawn full size (1 of 1 keeps)" in lines
