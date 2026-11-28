"""Deleting a custom mode: `style delete <mode>`, the recipe `data/styles/PALETTES.md` gives
under **Deleting a mode**.

A mode is three tracked things under `data/styles/`: its style file `<mode>.json`, its
keeps record `<mode>.keeps.json` and its row in `catalog.json`. [`delete`] removes all
three, then takes out of the palette library each map the mode drew in that no
surviving mode uses, through the code `palettes remove <map>` runs
(`palettes.admit.remove`: the map file and its rows in the produced, carrier and
grouping tables).

A map is **used** while any of these still names it:

- another catalog row's palette entry, `public.palette` or shown example's `colormap`;
- a surviving style file's `suggested_colormap`;
- a keep's `render.colormap` in a surviving `<style>.keeps.json`.

A used map stays, and so does one `palettes remove` refuses (a map the grouping's cut
placed, or one another map joined); either is reported with why. What it never touches:
the kept pictures in `fractal-drive-sync/style-keeps/<mode>/`, and any tracked file that
still names the mode or a removed map, which is listed for the caller to repoint.

A name merged into a mode (an alias) is refused, naming the mode it belongs to: deleting
it would delete that mode.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any


class DeleteError(ValueError):
    """A mode that cannot be deleted: unknown, an alias, or a catalog that cannot be read."""


def _read_catalog(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError as unreadable:
        raise DeleteError(f"the catalog {path.name} is not JSON: {unreadable}") from None


def maps_of(row: dict[str, Any] | None, style: dict[str, Any] | None) -> list[str]:
    """The maps a mode draws in: its palette set, public palette and suggested map."""
    found: list[str] = []
    if row is not None:
        found += [entry["colormap"] for entry in row.get("palettes", [])]
        found.append((row.get("public") or {}).get("palette"))
    if style is not None:
        found.append(style.get("suggested_colormap"))
    return list(dict.fromkeys(name for name in found if name))


def uses(mode: str, catalog: dict[str, Any] | None) -> dict[str, list[str]]:
    """`{map: [what draws in it]}` over everything that survives deleting `mode`."""
    from fractal_wallpapers import style_keeps, styles

    found: dict[str, list[str]] = {}

    def note(name: str | None, what: str) -> None:
        if name:
            found.setdefault(name, []).append(what)

    for row in (catalog or {}).get("modes", []):
        if row["style"] == mode:
            continue
        for entry in row.get("palettes", []):
            note(entry.get("colormap"), f"{row['style']}'s palette set")
        note((row.get("public") or {}).get("palette"), f"{row['style']}'s public palette")
        for shown in row.get("show", []):
            note(shown.get("colormap"), f"{row['style']}'s shown example")
    for style in styles.names():
        if style == mode:
            continue
        document = json.loads((styles.styles_dir() / f"{style}.json").read_text(encoding="utf-8"))
        note(document.get("suggested_colormap"), f"style {style}'s suggested map")
        for keep in style_keeps.read_record(style).get("keeps", []):
            note((keep.get("render") or {}).get("colormap"), f"a keep of {style}")
    return {name: list(dict.fromkeys(what)) for name, what in found.items()}


def cut_refusal(
    name: str, library: Path | None = None, leaving: set[str] | None = None
) -> str | None:
    """Why `palettes remove` would refuse `name` on the grouping, read without writing;
    None when it would not. The same test as `admit.remove`'s, for a dry run; maps in
    `leaving` (removed first in the same run) no longer count as having joined it."""
    leaving = leaving or set()
    from fractal_wallpapers.palettes import groups
    from fractal_wallpapers.paths import colormap_dir

    if not ((library or colormap_dir()) / f"{name}.json").is_file():
        return "the library holds no such map"
    rows = groups.read(library)
    if not rows:
        return None
    admitted = [r for r in rows if r.get("kind") == "admitted" and r.get("map") == name]
    joined = [
        r["map"]
        for r in rows
        if r.get("kind") == "admitted"
        and r.get("map") != name
        and r.get("map") not in leaving
        and r.get("group") == f"map:{name}"
    ]
    if joined:
        return f"{', '.join(joined)} joined its group"
    if not admitted:
        return "the grouping's cut placed it"
    return None


def naming(word: str, *, besides: tuple[str, ...] = ()) -> list[str]:
    """Tracked files that name `word` as a whole word, outside `data/palettes/` and the
    paths in `besides` (repository-relative, forward slashes)."""
    from fractal_wallpapers.paths import repo_root

    excluded = [":(exclude)data/palettes", *(f":(exclude,literal){path}" for path in besides)]
    found = subprocess.run(
        ["git", "grep", "-l", "-w", "-F", "-e", word, "--", ".", *excluded],
        cwd=repo_root(),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if found.returncode not in (0, 1):
        raise DeleteError(f"git grep failed: {found.stderr.strip()}")
    return sorted(line for line in found.stdout.splitlines() if line)


def delete(mode: str, *, dry_run: bool = False, library: Path | None = None) -> dict[str, Any]:
    """Delete one mode and the maps only it used; with `dry_run`, write nothing.

    Returns `{mode, dry_run, files, row, removed, kept, pictures, naming, map_naming}`:
    the style files deleted (or that would be), whether a catalog row went, the maps
    removed, the maps kept with why, the kept-pictures folder left in place (None when
    there is none), and the tracked files still naming the mode and each removed map
    (a dry run's list holds `catalog.json` for the row not yet gone). `library` is the palette
    library's directory, as `admit.remove`'s `directory` (None: `data/palettes/`).
    Every refusal comes before the first write.
    """
    from fractal_wallpapers import style_catalog, style_keeps, styles
    from fractal_wallpapers.palettes import admit
    from fractal_wallpapers.paths import repo_root

    style_path = styles.styles_dir() / f"{mode}.json"
    keeps_path = style_keeps.keeps_path(mode)
    catalog_path = style_catalog.catalog_path()
    catalog = _read_catalog(catalog_path)
    row = next((r for r in (catalog or {}).get("modes", []) if r["style"] == mode), None)
    if row is None and not style_path.is_file():
        alias = styles.alias_of(mode)
        if alias is not None:
            raise DeleteError(
                f"{mode!r} is an alias of {alias[0]!r}, merged into it; deleting it would "
                f"delete {alias[0]!r} (`style delete {alias[0]}`)"
            )
        raise DeleteError(f"no mode {mode!r}: no style file and no catalog row")

    style = json.loads(style_path.read_text(encoding="utf-8")) if style_path.is_file() else None
    candidates = maps_of(row, style)
    used = uses(mode, catalog)
    kept: dict[str, str] = {}
    removable: list[str] = []
    for name in candidates:
        if name in used:
            kept[name] = "still used: " + ", ".join(used[name])
    # Passes until nothing moves: a map whose group only maps leaving in this run joined
    # (a `style keep --as` copy and its source) goes after them, so removal order is
    # each pass's order and `admit.remove`'s own re-check agrees with the dry run.
    waiting = [name for name in candidates if name not in kept]
    while waiting:
        ready = [name for name in waiting if cut_refusal(name, library, set(removable)) is None]
        if not ready:
            break
        removable += ready
        waiting = [name for name in waiting if name not in ready]
    for name in waiting:
        kept[name] = f"`palettes remove` refuses it: {cut_refusal(name, library, set(removable))}"

    files = [path for path in (style_path, keeps_path) if path.is_file()]
    pictures = style_keeps.keeps_folder(mode)
    root = repo_root()

    def relative(path: Path) -> str:
        """Repository-relative when inside the checkout (always, but under a test)."""
        try:
            return path.resolve().relative_to(root.resolve()).as_posix()
        except ValueError:
            return path.as_posix()

    inside = tuple(relative(path) for path in files if not Path(relative(path)).is_absolute())

    removed: list[str] = []
    if dry_run:
        removed = removable
    else:
        # The mode first, so nothing it held reads as a use; then each map, through the
        # code `palettes remove` runs, which re-checks its own refusals.
        if row is not None:
            catalog["modes"] = [r for r in catalog["modes"] if r["style"] != mode]
            style_catalog.write(catalog, catalog_path)
        for path in files:
            path.unlink()
        for name in removable:
            try:
                admit.remove(name, directory=library)
            except admit.AddError as refusal:
                kept[name] = f"`palettes remove` refused it: {refusal}"
            else:
                removed.append(name)

    return {
        "mode": mode,
        "dry_run": dry_run,
        "files": [relative(path) for path in files],
        "row": row is not None,
        "removed": removed,
        "kept": kept,
        "pictures": str(pictures) if pictures.is_dir() else None,
        "naming": naming(mode, besides=inside),
        "map_naming": {name: naming(name, besides=inside) for name in removed},
    }
