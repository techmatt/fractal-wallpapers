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
    n = len(target_ledger.TARGETS)  # (one pair per working target)
    pairs = target_ledger.next_round(ledger, n, seed=1)
    assert len(pairs) == n
    assert len({m for m, _ in pairs}) == n
    assert all(m in target_ledger.MODES and t in target_ledger.TARGETS for m, t in pairs)
    # each target once before any twice
    targets = [t for _, t in pairs]
    assert len(set(targets)) == len(target_ledger.TARGETS)
    shown = {p for p, e in ledger["slots"].items() if target_ledger.state(e) != "empty"}
    assert not shown & set(pairs)
    # the modes with something already (grain_fans filled, veil_star pending) come last
    assert "grain_fans" not in {m for m, _ in pairs}
    assert target_ledger.next_round(ledger, n, seed=1) == pairs
    # whatever the seed (an early version could give one target twice and another none)
    for seed in range(20):
        targets = [t for _, t in target_ledger.next_round(ledger, n, seed)]
        assert sorted(targets) == sorted(target_ledger.TARGETS)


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
        assert pair[0] == last
        assert pair[1] in ("Cobalt Furnace", "council", "mardeline", "A", "gold")


def test_next_round_skips_unsuited_pairs_and_ranks_empty_modes_last():
    slots = {
        (m, "Coral Flame"): {"keeps": [("p", "k")], "tried": [], "pending": []}
        for m in target_ledger.MODES
    }
    # light_shafts at 0 with nothing shown comes first, never in an unsuited target
    del slots[("light_shafts", "Coral Flame")]
    ledger = {"slots": slots, "unread": []}
    for seed in range(8):
        pairs = target_ledger.next_round(ledger, len(target_ledger.TARGETS), seed)
        assert pairs[0][0] == "light_shafts"
        assert not set(pairs) & set(target_ledger.UNSUITED)
    # tried and empty, it ranks below every mode that is filling, though it has fewer
    slots[("light_shafts", "Coral Flame")] = {"keeps": [], "tried": ["p"], "pending": []}
    for seed in range(8):
        pairs = target_ledger.next_round(ledger, len(target_ledger.TARGETS), seed)
        assert "light_shafts" not in {m for m, _ in pairs}


def test_a_mode_with_no_target_left_is_passed_over_never_refused():
    # light_shafts: every target unsuited or shown, yet it ranks first (nothing kept);
    # the round still comes out, each target at most once, and says what it passed over.
    kept = {"keeps": [("p", "k")], "tried": [], "pending": []}
    slots = {("light_shafts", t): kept for t in ("Verdigris Foam", "Cobalt Furnace", "mardeline")}
    slots[("light_shafts", "gold")] = {"keeps": [], "tried": ["p"], "pending": []}
    others = [m for m in target_ledger.MODES if m != "light_shafts"]
    for i, m in enumerate(others):
        half = target_ledger.TARGETS[:4] if i % 2 else target_ledger.TARGETS[5:9]
        slots.update({(m, t): kept for t in half})
    ledger = {"slots": slots, "unread": []}
    for seed in range(8):
        passed: list[str] = []
        pairs = target_ledger.next_round(ledger, 9, seed, passed)
        assert passed == ["light_shafts"]
        assert pairs and "light_shafts" not in {m for m, _ in pairs}
        targets = [t for _, t in pairs]
        assert len(set(targets)) == len(targets)
    # a round too big for its targets comes out short rather than repeating one
    few = {
        (m, t): {"keeps": [], "tried": ["p"], "pending": []}
        for m in target_ledger.MODES
        for t in target_ledger.TARGETS[1:]
    }
    passed = []
    pairs = target_ledger.next_round({"slots": few, "unread": []}, 9, 0, passed)
    assert pairs and len(pairs) == 1 and pairs[0][1] == target_ledger.TARGETS[0]
    assert len(passed) == len(target_ledger.MODES) - 1  # (the one target taken)
    # past nine, every target once before any twice
    for seed in range(4):
        pairs = target_ledger.next_round({"slots": {}, "unread": []}, 12, seed)
        uses = [sum(t == u for _, u in pairs) for t in target_ledger.TARGETS]
        assert len(pairs) == 12 and min(uses) == 1 and max(uses) == 2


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
