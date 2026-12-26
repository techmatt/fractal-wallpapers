"""`style finals`: the target-palette picks' masters, drawn from a manifest (no engine here)."""

import concurrent.futures
import json
import time

import pytest

from fractal_wallpapers import target_finals

PICK = {
    "picker": "target_palette_a",
    "key": "x1",
    "mode": "grain_fans",
    "target": "Cobalt Furnace",
    "folder": "out/fit/grain",
    "id": "grain__001",
}


def _manifest(tmp_path, rows):
    path = tmp_path / "manifest.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return path


def test_a_master_is_named_mode_then_target_then_key():
    assert target_finals.picture_name(PICK) == "grain_fans__Cobalt_Furnace__x1.png"
    # (a draft style file's mode reads its stem, so the folder stays flat)
    drafted = {**PICK, "mode": "out/item/modes/plume_wash.json"}
    assert target_finals.picture_name(drafted) == "plume_wash__Cobalt_Furnace__x1.png"


def test_a_manifest_row_needs_every_field_and_a_picture_of_its_own(tmp_path):
    assert target_finals.read_manifest(_manifest(tmp_path, [PICK])) == [PICK]
    with pytest.raises(target_finals.FinalsError, match="no folder"):
        target_finals.read_manifest(_manifest(tmp_path, [{**PICK, "folder": ""}]))
    with pytest.raises(target_finals.FinalsError, match="Cobalt_Furnace__x1.png twice"):
        target_finals.read_manifest(_manifest(tmp_path, [PICK, {**PICK, "picker": "b"}]))
    with pytest.raises(target_finals.FinalsError, match="supersample 4"):
        target_finals.read_manifest(_manifest(tmp_path, [{**PICK, "supersample": 4}]))
    with pytest.raises(target_finals.FinalsError, match="no .*absent.jsonl"):
        target_finals.read_manifest(tmp_path / "absent.jsonl")


def test_the_supersample_is_the_highest_whose_estimate_fits_the_budget():
    budget = target_finals.BUDGET
    # (probe seconds at which ss3, then ss2, stop fitting, `SLACK` over the budget allowed)
    edge3 = budget * target_finals.SLACK / target_finals.estimate(1.0, 3)
    edge2 = budget * target_finals.SLACK / target_finals.estimate(1.0, 2)
    assert target_finals.choose(budget / target_finals.estimate(1.0, 3) * 1.05, budget) == 3
    assert target_finals.choose(edge3 * 0.99, budget) == 3
    assert target_finals.choose(edge3 * 1.01, budget) == 2
    assert target_finals.choose(edge2 * 1.01, budget) == 1
    assert target_finals.choose(edge2 * 100, budget) == 1  # never none
    assert target_finals.estimate(10.0, 3) == pytest.approx(target_finals.estimate(10.0, 1) * 9)


def test_a_pick_whose_estimate_ends_past_the_bound_is_not_started(tmp_path):
    late = {**PICK, "estimate_seconds": 600}
    outcome = target_finals.draw_one((late, tmp_path, time.time() + 60, None, None))
    assert outcome["status"] == "skipped"
    assert not list(tmp_path.iterdir())


def test_a_logged_pick_is_not_drawn_again_in_either_layout(tmp_path):
    # (a pick is its picker, key and target: one re-palette scene kept in two palettes is two)
    row = {"picture": "grain_fans__Cobalt_Furnace__x1.png", "picker": "target_palette_a"}
    row["target"] = "Cobalt Furnace"
    (tmp_path / target_finals.LOG_NAME).write_text(
        json.dumps({**row, "key": "x1"}) + "\n", encoding="utf-8"
    )
    (tmp_path / "grain_fans").mkdir()  # 146's per-mode layout
    (tmp_path / "grain_fans" / target_finals.LOG_NAME).write_text(
        json.dumps({**row, "key": "x2"}) + "\n", encoding="utf-8"
    )
    assert [r["key"] for r in target_finals.logged(tmp_path)] == ["x1", "x2"]
    second = {**PICK, "key": "x2"}
    assert target_finals.run([PICK, second], tmp_path, log=lambda _: None, workers=1) == []


def test_a_stop_file_lets_no_new_master_start_and_a_rerun_draws_the_rest(tmp_path, monkeypatch):
    stop, out = tmp_path / "stop", tmp_path / "out"
    picks = [{**PICK, "key": k} for k in ("x1", "x2", "x3")]

    class Inline:  # (the pool, in this process: jobs run one after another)
        def __init__(self, workers):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def submit(self, call, job):
            future = concurrent.futures.Future()
            future.set_result(call(job))
            return future

    def drawn(pick, out_root, until, budget, stop_file):
        if pick["key"] == "x2":
            stop.write_text("", encoding="utf-8")  # (appears while x2 draws: it finishes)
        return {k: pick[k] for k in ("picker", "key", "target")} | {"spp": 9, "wall_seconds": 1}

    monkeypatch.setattr(target_finals.concurrent.futures, "ProcessPoolExecutor", Inline)
    monkeypatch.setattr(target_finals, "_drawn", drawn)
    said = []
    outcomes = target_finals.run(picks, out, log=said.append, stop_file=stop)
    assert sorted(o["status"] for o in outcomes) == ["ok", "ok", "skipped"]
    assert sorted(r["key"] for r in target_finals.logged(out)) == ["x1", "x2"]
    assert "1 left" in said[-1]
    stop.unlink()
    (last,) = target_finals.run(picks, out, log=said.append, stop_file=stop)
    assert last["row"]["key"] == "x3"


def test_a_stop_file_that_appears_during_the_probe_leaves_the_master_undrawn(tmp_path, monkeypatch):
    stop, out = tmp_path / "stop", tmp_path / "out"

    def probe(pick, out_root, until=None):
        (out_root / "maps" / "grain_fans__Cobalt_Furnace__x1").mkdir(parents=True)
        stop.write_text("", encoding="utf-8")
        return 1.0

    monkeypatch.setattr(target_finals, "probe", probe)
    outcome = target_finals.draw_one((PICK, out, None, target_finals.BUDGET, stop))
    assert (outcome["status"], outcome["why"]) == ("skipped", "stop file, after its probe")
    assert list((out / "maps").iterdir()) == []
