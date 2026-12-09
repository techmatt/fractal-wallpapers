"""`style finals`: the target-palette picks' masters, drawn from a manifest (no engine here)."""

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


def test_a_manifest_row_needs_every_field_and_a_picture_of_its_own(tmp_path):
    assert target_finals.read_manifest(_manifest(tmp_path, [PICK])) == [PICK]
    with pytest.raises(target_finals.FinalsError, match="no folder"):
        target_finals.read_manifest(_manifest(tmp_path, [{**PICK, "folder": ""}]))
    with pytest.raises(target_finals.FinalsError, match="grain_fans__x1.png twice"):
        target_finals.read_manifest(_manifest(tmp_path, [PICK, {**PICK, "picker": "b"}]))


def test_a_pick_whose_estimate_ends_past_the_bound_is_not_started(tmp_path):
    late = {**PICK, "estimate_seconds": 600}
    outcome = target_finals.draw_one((late, tmp_path, time.time() + 60))
    assert outcome["status"] == "skipped"
    assert not (tmp_path / "grain_fans").exists()


def test_a_logged_pick_is_not_drawn_again(tmp_path):
    (tmp_path / "grain_fans").mkdir()
    row = {"picture": "grain_fans__x1.png", "picker": PICK["picker"], "key": PICK["key"]}
    (tmp_path / "grain_fans" / target_finals.LOG_NAME).write_text(
        json.dumps(row) + "\n", encoding="utf-8"
    )
    assert target_finals.logged(tmp_path) == [row]
    assert target_finals.run([PICK], tmp_path, log=lambda _: None, workers=1) == []
