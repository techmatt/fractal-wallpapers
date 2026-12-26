"""The Python-to-Rust boundary.

The spec-building half runs anywhere. The half that actually renders needs a
built binary, and CI lints and tests before it compiles the crate, so those
tests skip rather than fail when the engine is absent.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import unittest.mock
from pathlib import Path

import pytest

from conftest import needs_engine
from fractal_wallpapers import cli, engine, paths, process_control
from fractal_wallpapers.paths import anchors_file


def arguments(**overrides) -> argparse.Namespace:
    """A parsed `render` command line, with overrides applied."""
    parser = cli.build_parser()
    args = parser.parse_args(["render"])
    for key, value in overrides.items():
        setattr(args, key, value)
    return args


def test_the_render_subcommand_is_registered() -> None:
    assert cli.build_parser().parse_args(["render"]).handler is cli.render


def test_a_default_spec_names_a_family_and_a_colormap() -> None:
    spec = cli.render_spec(arguments())
    assert spec["schema"] == 1
    assert spec["family"] == {"kind": "mandelbrot"}
    assert spec["colormap"] == "twilight_shifted"
    assert "viewport" not in spec, "an unspecified view is left for the engine to default"
    assert "maxiter" not in spec, "an unspecified cap is left to the policy"


def test_coordinates_reach_the_spec_as_the_strings_they_were_written_as() -> None:
    written = "0.41041350545462440"
    spec = cli.render_spec(arguments(center_re=written, width="0.5622541254857749"))
    assert spec["viewport"]["center_re"] == written
    assert spec["viewport"]["width"] == "0.5622541254857749"
    assert "center_im" not in spec["viewport"]


def test_each_family_carries_its_own_constants() -> None:
    julia = cli.render_spec(arguments(family="julia", c=["-0.4", "0.6"]))
    assert julia["family"] == {"kind": "julia", "degree": 2, "c": ["-0.4", "0.6"]}

    multibrot = cli.render_spec(arguments(family="multibrot", degree=4))
    assert multibrot["family"] == {"kind": "multibrot", "degree": 4}

    phoenix = cli.render_spec(arguments(family="phoenix", p=["-0.5", "0.1"]))
    assert phoenix["family"] == {"kind": "phoenix", "p": ["-0.5", "0.1"]}


def test_a_julia_render_without_its_constant_is_refused() -> None:
    assert cli.render(arguments(family="julia")) == 1


def test_a_relative_output_lands_under_the_repository() -> None:
    """Never the shell's cwd — and, for the ignored tree, never the wrong disk.

    `artifacts/` is a setting, so this default follows the tree wherever it has
    been put rather than resolving under the checkout unconditionally. Output is
    hot by definition, so the top-level name of a picture nothing has made yet
    resolves to the tier writes land on.
    """
    resolved = cli.resolve_output("artifacts/render.png")
    assert resolved.is_absolute()
    assert resolved.parent == paths.hot_root()

    other = cli.resolve_output("data/anchors.jsonl")
    assert other == cli.repo_root() / "data" / "anchors.jsonl"


@needs_engine
def test_a_render_produces_a_png_and_a_report(tmp_path) -> None:
    output = tmp_path / "small.png"
    report = engine.render_report(
        {
            "schema": 1,
            "family": {"kind": "julia", "c": ["-0.4", "0.6"]},
            "resolution": [48, 27],
            "supersample": 1,
            "colormap": "twilight_shifted",
            "colormap_dir": str(cli.colormap_dir()),
            "maxiter": 200,
            "output": str(output),
        }
    )
    assert output.is_file()
    assert output.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    assert report["maxiter"] == 200
    assert report["location"]["c"] == ["-0.4", "0.6"]
    assert report["resolution"] == [48, 27]


def anchors() -> list[dict]:
    """The tracked anchor records, one JSON object per line."""
    text = anchors_file().read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def test_the_anchor_records_are_versioned_and_named() -> None:
    records = anchors()
    assert len(records) >= 3
    assert {record["anchor"] for record in records} == {"julia", "mandelbrot", "phoenix"}
    for record in records:
        assert record["schema"] == 1
        assert record["note"], record["anchor"]
        assert "kind" in record["family"]


@needs_engine
def test_every_anchor_is_a_location_the_engine_will_render(tmp_path) -> None:
    """An anchor is a comparison point, so it has to still be renderable — a
    record that has drifted out of the engine's vocabulary is worse than none."""
    for record in anchors():
        output = tmp_path / f"{record['anchor']}.png"
        report = engine.render_report(
            {
                "schema": 1,
                "family": record["family"],
                "viewport": record.get("viewport", {}),
                "resolution": [48, 27],
                "supersample": 1,
                "maxiter": 200,
                "colormap": "twilight_shifted",
                "colormap_dir": str(cli.colormap_dir()),
                "output": str(output),
            }
        )
        assert output.is_file()
        assert report["location"]["family"] == record["family"]["kind"]


@needs_engine
def test_a_rejected_spec_surfaces_the_engine_s_complaint() -> None:
    with pytest.raises(RuntimeError, match="degree"):
        engine.render_report(
            {
                "schema": 1,
                "family": {"kind": "multibrot", "degree": 9},
                "resolution": [8, 8],
                "colormap": "twilight_shifted",
                "colormap_dir": str(cli.colormap_dir()),
                "output": "unreachable.png",
            }
        )


# --------------------------------------------------------------------------- #
# The priority the engine is started at.
# --------------------------------------------------------------------------- #
def test_every_engine_call_is_started_below_normal() -> None:
    """The render pool's priority half, and it holds for calls nobody wrote a leg for.

    Asserted on the spawn rather than on a running process: what a caller can get
    wrong is forgetting to drop itself first, and this is the arrangement where
    there is nothing to forget. Both `subprocess.run` sites are checked, because
    the logged one is the path a bulk build takes and it is the one that runs for
    hours.
    """
    calls = []

    def spawn(command, **keywords):
        calls.append(keywords)
        raise subprocess.TimeoutExpired(command, 0.0)

    for log in (None, Path("scratch") / "unwritten.log"):
        calls.clear()
        with (
            unittest.mock.patch.object(subprocess, "run", spawn),
            pytest.raises(engine.EngineTimeout),
            engine.deadline(5.0),
        ):
            engine.run("render", {"schema": 1}, log=log)
        assert calls, "the engine was never spawned"
        assert calls[0]["creationflags"] == process_control.child_priority_flags()


def test_a_refusal_is_read_as_the_utf8_the_engine_writes(monkeypatch) -> None:
    """Not as the console's codepage, which garbles a dash. An interpreter stands in."""
    monkeypatch.setattr(engine, "engine_path", lambda: Path(sys.executable))
    script = "import sys; sys.stderr.buffer.write(b'no field \\xe2\\x80\\x94 a trap'); sys.exit(1)"
    with pytest.raises(RuntimeError, match="no field \u2014 a trap"):
        engine.run("-c", arguments=(script,))


def test_the_priority_flag_is_a_windows_argument_and_nothing_elsewhere() -> None:
    flags = process_control.child_priority_flags()
    if process_control.IS_WINDOWS:
        assert flags == subprocess.BELOW_NORMAL_PRIORITY_CLASS
    else:
        assert flags == 0


# --------------------------------------------------------------------------- #
# The cap door.
# --------------------------------------------------------------------------- #
@needs_engine
def test_the_cap_policy_is_asked_and_never_restated_on_this_side() -> None:
    """The cap decides what counts as interior, so it is a rendering parameter and
    the engine owns it — the same arrangement `home-view` has, and for the same
    reason: two halves that each held a copy would agree until one of them moved.

    Nothing is asserted about the *values* here. What is pinned is that the door
    exists, answers in order, and behaves like the policy it fronts: deeper is a
    higher cap, and the far ends clamp.
    """
    widths = ["3.0", "0.75", "1e-9"]
    caps = engine.maxiter_for(widths)
    assert len(caps) == len(widths)
    assert caps == sorted(caps), "the cap grows with the zoom"
    assert engine.maxiter_for([]) == [], "an empty question costs no subprocess"
    assert engine.maxiter_for(["1e-40"]) == engine.maxiter_for(["1e-60"]), "the ceiling clamps"


@needs_engine
def test_a_width_that_is_not_a_number_is_refused_rather_than_defaulted() -> None:
    """A cap silently fallen back to would be a picture nobody asked for."""
    with pytest.raises(RuntimeError, match="widths"):
        engine.maxiter_for(["wide"])


def test_the_engine_variable_names_another_binary_and_refuses_a_missing_one(tmp_path, monkeypatch):
    """CHECKS.md's byte comparison against the commit before renders through a worktree's
    build: `FRACTAL_ENGINE` names it, and a name that is no file refuses, never falls back."""
    other = tmp_path / "fractal-engine.exe"
    other.write_bytes(b"")
    monkeypatch.setenv(engine.ENGINE_ENV, str(other))
    assert engine.engine_path() == other
    monkeypatch.setenv(engine.ENGINE_ENV, str(tmp_path / "gone"))
    with pytest.raises(FileNotFoundError, match=engine.ENGINE_ENV):
        engine.engine_path()
    assert not engine.is_built()
