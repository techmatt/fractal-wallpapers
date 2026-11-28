"""`style delete <mode>` (`style_delete.py`): the mode's three files go, and only the maps
nothing surviving draws in.

A scratch styles directory and a small palette library in `tmp_path`, built as
`test_palette_add.py` builds its library; no renders.
"""

from __future__ import annotations

import json
import shutil

import pytest

from fractal_wallpapers import style_catalog, style_delete, styles
from fractal_wallpapers.palettes import carriers, groups, produced
from fractal_wallpapers.paths import colormap_dir

#: Admitted maps that started their own group and that nothing joined: removable.
ALONE = "copper_arms"
#: A map the grouping's cut placed: `palettes remove` refuses it.
PLACED = "Garnet Tide"
#: A map a surviving mode also draws in.
SHARED = "twilight"
LIBRARY = sorted([ALONE, PLACED, SHARED, "atlas_grey"])

#: The synthetic mode deleted, the one that survives it, and an alias of the survivor.
# Spelled in pieces: `delete` lists tracked files naming the mode, this one included if
# the name stood whole here.
GONE, STAYS, ALIAS = ("zz_delete_" + part for part in ("probe", "survivor", "alias"))


def _carrier_text(names: list[str]) -> str:
    rows = carriers.read()
    header = dict(rows[0])
    kept = [row for row in rows[1:] if row["map"] in names]
    header["maps"] = len(names)
    header["carriers"] = sum(1 for row in kept if row["kind"] == carriers.CARRIER_ROW)
    header["uncarried"] = sum(1 for row in kept if row["kind"] == carriers.UNCARRIED_ROW)
    return carriers.text_of([header, *kept])


def _produced_text(names: list[str]) -> str:
    return produced.text_of([row for row in produced.read() if row[produced.NAME_COLUMN] in names])


def _write_json(path, document) -> None:
    path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8", newline="\n")


def _style(name: str, suggested: str) -> dict:
    return {"schema": 1, "name": name, "suggested_colormap": suggested, "style": {"name": name}}


def _keeps(name: str, colormap: str) -> dict:
    keep = {"id": f"p/{name}/k", "render": {"style": name, "colormap": colormap}}
    return {"schema": 1, "name": name, "keeps": [keep], "stacks": {}}


@pytest.fixture
def box(tmp_path, monkeypatch):
    """`(styles dir, library dir)`: two synthetic modes and a four-map library."""
    where = tmp_path / "styles"
    where.mkdir()
    monkeypatch.setattr(styles, "styles_dir", lambda: where)
    library = tmp_path / "palettes"
    library.mkdir()
    for name in LIBRARY:
        shutil.copyfile(colormap_dir() / f"{name}.json", library / f"{name}.json")
    shutil.copyfile(groups.record_path(), library / groups.RECORD_NAME)
    (library / produced.RECORD_NAME).write_text(
        _produced_text(LIBRARY), encoding="utf-8", newline="\n"
    )
    (library / carriers.RECORD_NAME).write_text(
        _carrier_text(LIBRARY), encoding="utf-8", newline="\n"
    )
    _write_json(where / f"{GONE}.json", _style(GONE, ALONE))
    _write_json(where / f"{GONE}.keeps.json", _keeps(GONE, ALONE))
    _write_json(where / f"{STAYS}.json", _style(STAYS, "atlas_grey"))
    _write_json(where / f"{STAYS}.keeps.json", _keeps(STAYS, SHARED))
    catalog = {
        "schema": 1,
        "modes": [
            {
                "style": GONE,
                "public": {"palette": ALONE},
                "palettes": [{"colormap": c} for c in (ALONE, PLACED, SHARED)],
            },
            {
                "style": STAYS,
                "aliases": [ALIAS],
                "public": {"palette": "atlas_grey"},
                "palettes": [{"colormap": "atlas_grey"}],
            },
        ],
    }
    style_catalog.write(catalog, where / styles.CATALOG_FILE)
    return where, library


def _files(root) -> dict:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_delete_takes_the_mode_and_only_the_maps_nothing_else_draws_in(box) -> None:
    where, library = box
    report = style_delete.delete(GONE, library=library)
    assert not (where / f"{GONE}.json").exists() and not (where / f"{GONE}.keeps.json").exists()
    assert report["row"] and [r["style"] for r in styles.catalog_rows()] == [STAYS]
    assert report["removed"] == [ALONE]
    assert not (library / f"{ALONE}.json").exists()
    assert (library / produced.RECORD_NAME).read_text(encoding="utf-8") == _produced_text(
        sorted(set(LIBRARY) - {ALONE})
    )
    assert not [r for r in groups.read(library) if r.get("map") == ALONE]
    assert set(report["kept"]) == {PLACED, SHARED}
    assert "cut placed it" in report["kept"][PLACED]
    assert f"a keep of {STAYS}" in report["kept"][SHARED]
    assert (library / f"{PLACED}.json").is_file() and (library / f"{SHARED}.json").is_file()
    assert (where / f"{STAYS}.json").is_file() and (where / f"{STAYS}.keeps.json").is_file()
    assert report["naming"] == []


def test_a_dry_run_writes_nothing_and_says_what_would_go(box) -> None:
    where, library = box
    before = {**_files(where), **{f"lib/{k}": v for k, v in _files(library).items()}}
    report = style_delete.delete(GONE, dry_run=True, library=library)
    after = {**_files(where), **{f"lib/{k}": v for k, v in _files(library).items()}}
    assert after == before
    assert report["dry_run"] and report["removed"] == [ALONE]
    assert set(report["kept"]) == {PLACED, SHARED}


def test_an_unknown_mode_and_an_alias_are_refused_before_any_write(box) -> None:
    where, library = box
    before = _files(where)
    with pytest.raises(style_delete.DeleteError, match="no mode"):
        style_delete.delete("zz_no_such_mode", library=library)
    with pytest.raises(style_delete.DeleteError, match=f"alias of '{STAYS}'"):
        style_delete.delete(ALIAS, library=library)
    assert _files(where) == before
