"""Style keeps: the renders Matt kept from a style's pickers, saved past the picker.

A picker's images live under `artifacts/pickers/`, which git ignores and a later round
retires, so a keep that only lived there would be lost. `style keep` reads a saved
picker's choices and writes two things:

- `data/styles/<name>.keeps.json` (tracked): the style's reference picture and, per kept
  render, everything needed to draw it again: the location record, the colormap, the
  stack it was drawn with, the size, and Matt's note.
- the pictures themselves, full size, with the reference beside them, in
  `fractal-drive-sync/style-keeps/<name>/`, a sibling of this checkout and never git.

The picker manifest says which picture each kept key was; what it was *drawn from* is
the **renders sidecar**, a JSONL the picker's builder writes beside its manifest, one
row per option:

    {"key": "<option key>", "location": {<location record>}, "style": "<style name>",
     "colormap": "<map>", "resolution": [2560, 1600], "supersample": 2,
     "stack": {<the stack as drawn; absent means the style file's own>}}

A row with `mode` in place of `style` is a named mode's render (a baseline tile).

**A keep belongs to the mode that drew it, not the row it sits in** (`rows_of`): a
round-one picker ends a style's row with a tile of another catalog mode, so `style keep
<mode>` also takes the kept keys from any row whose render row names `<mode>`, and
`style keep <style>` leaves those keys out. A named mode's baseline and a draft
formulation's own name name no catalog mode and stay with the row's style.

Re-running merges: a keep already recorded stays, a new round's keeps are added, and a
keep picked again gains the new row and note. A picture whose picker image is gone is
drawn again from its record.

**A redraw is not the picture kept.** The record holds what the picture was drawn
from, not the engine that drew it, and the engine's tone pass has moved under it: since
2026-11-04 it measures the block-averaged picture rather than the samples, so a keep
drawn at supersample 2 before then comes back a little darker or lighter (up to ~0.03
of median lightness). The saved picture is the keep; a redraw says so ([`REDRAWN`]).

**Re-drawing a shown keep** under a changed default is a one-row picker: `style render`
at the keep's location and public palette (a draft `.json` named as the keep's stack, or
it is refused), `style picker`, a choices file keeping it (`{name, rows: [{id, keys,
notes}]}`), `style keep` (`--manifest <picker>/manifest.json` when the choices name
none); then point the catalog's `show` at the new id and rebuild `style bundle` and
`style gallery`. **When only the engine's bits moved** (the record unchanged, as 116's
libm view turn moved flame-veil keeps), redraw in place instead: back up the saved
picture, then `engine.render_report(spec_for(entry, record["stacks"], folder /
entry["image"]))`; the id, record and catalog stay as they are.

**A try-again against a showcase cell** (108) is the same route from a picker's renders
sidecar: the cell's row in `artifacts/pickers/showcase_g<N>/renders.jsonl` holds its
`location` and `stack` as drawn (entry values in). `style render --from-key
showcase_g<N>/<key>` redraws it byte for byte (120 read one cell identical), and with
`--set /<pointer>=<value>`, `--knob` or `--colormap` the change; picker the redraw beside
the cell. A kept reading lands under the lever rule (`data/styles/PALETTES.md`); a cell's
entry is its `colormap`, never parsed from a label. A reading kept as a mode of its own is
`style keep <drawn mode> <choices> --mode-as <new mode>` ([`moved_to`]).
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

from fractal_wallpapers import style_picker
from fractal_wallpapers.paths import DRIVE_SYNC_NAME, drive_sync, repo_root

#: The folder under `fractal-drive-sync/` the kept pictures go to, one folder a style.
KEEPS_FOLDER = "style-keeps"

#: The one schema a keeps file carries today.
SCHEMA = 1

#: What `style keep` says when it drew a keep again rather than copying its picture.
REDRAWN = (
    "{count} drawn again from the record under the current engine: a redraw, not the "
    "picture kept. The tone pass measures the averaged picture since 2026-11-04, so a "
    "supersampled keep drawn before then can read up to ~0.03 lighter or darker."
)


class KeepError(ValueError):
    """Choices, a manifest or a sidecar that cannot be turned into keeps."""


def keeps_path(name: str) -> Path:
    """The tracked record of one style's keeps."""
    from fractal_wallpapers import styles

    return styles.styles_dir() / f"{name}.keeps.json"


def read_record(name: str) -> dict[str, Any]:
    """One style's keeps record, `{keeps, stacks, …}`; empty lists when it has none.

    The one reader of `<name>.keeps.json`: the catalog reads its `keeps`, the
    WebAssembly bundle its `stacks`.
    """
    path = keeps_path(name)
    if not path.is_file():
        return {"keeps": [], "stacks": {}}
    return json.loads(path.read_text(encoding="utf-8"))


def keeps_folder(name: str) -> Path:
    """Where one style's kept pictures go: beside the reference pictures, never git."""
    return drive_sync() / KEEPS_FOLDER / name


def read_json(path: Path, what: str) -> Any:
    """One JSON document, or a refusal naming what it was meant to be."""
    if not path.is_file():
        raise KeepError(f"no {what} at {path}")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError as unreadable:
        raise KeepError(f"the {what} {path} is not JSON: {unreadable}") from unreadable


def manifest_of(choices: dict[str, Any]) -> Path:
    """The picker manifest a choices file names, relative to this checkout's parent."""
    named = choices.get("manifest")
    if not named:
        named_as = f"'{choices['name']}'" if choices.get("name") else "file"
        raise KeepError(f"the choices {named_as} names no manifest; pass --manifest")
    return repo_root().parent / named


def read_renders(path: Path) -> dict[str, dict[str, Any]]:
    """The renders sidecar, by option key."""
    if not path.is_file():
        raise KeepError(f"no renders sidecar at {path}; pass --renders")
    rows: dict[str, dict[str, Any]] = {}
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError as unreadable:
            raise KeepError(f"{path.name} line {number} is not JSON: {unreadable}") from None
        if not isinstance(row, dict):
            raise KeepError(f"{path.name} line {number}: a row is an object")
        if "key" not in row or "location" not in row or ("style" in row) == ("mode" in row):
            raise KeepError(f"{path.name} line {number}: a row is key, location, style or mode")
        rows[row["key"]] = row
    return rows


def stack_key(style: str, stack: dict[str, Any]) -> str:
    """A stack's name in the keeps file: its style and the first bytes of its hash."""
    text = json.dumps(stack, sort_keys=True, separators=(",", ":"))
    return f"{style}@{hashlib.sha256(text.encode('utf-8')).hexdigest()[:8]}"


def kept(
    choices: dict[str, Any],
    manifest: dict[str, Any],
    renders: dict[str, dict[str, Any]],
    manifest_dir: Path,
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """Each kept picture once, with its render record; and the stacks they name.

    A picture kept under two keys (a baseline row reusing a shortlist tile) is one keep
    picked twice. Returns `(keeps, stacks)`; each keep carries a `source`, its picker
    image's path, which the caller drops before writing.
    """
    from fractal_wallpapers import styles

    picker = choices["name"]
    options = {
        row["id"]: {option["key"]: option for option in row["options"]} for row in manifest["rows"]
    }
    keeps: dict[str, dict[str, Any]] = {}
    stacks: dict[str, dict[str, Any]] = {}
    for row in choices["rows"]:
        row_notes = row.get("notes") or {}
        for key in row["keys"]:
            option = (options.get(row["id"]) or {}).get(key)
            if option is None:
                raise KeepError(f"{picker}: row '{row['id']}' has no option '{key}'")
            drawn = renders.get(key)
            if drawn is None:
                raise KeepError(f"{picker}: no render row for kept key '{key}'")
            if drawn.get("colormap_file"):
                # A scouting map read from a file: a keep in it is a keep in no library map.
                raise KeepError(
                    f"{picker}: '{key}' was drawn in a map from a file "
                    f"({drawn['colormap_file']}); admit it (`palettes add`) and draw it again"
                )
            image = Path(option["image"])
            ident = f"{picker}/{image.with_suffix('').as_posix()}"
            render: dict[str, Any] = {"location": drawn["location"]}
            if "style" in drawn:
                stack = drawn.get("stack") or styles.load(drawn["style"])["style"]
                name = stack_key(drawn["style"], stack)
                stacks[name] = stack
                render.update(style=drawn["style"], stack=name)
            else:
                render["mode"] = drawn["mode"]
            render.update(
                colormap=drawn["colormap"],
                resolution=list(drawn["resolution"]),
                supersample=int(drawn["supersample"]),
            )
            note = (row_notes.get(key) or row.get("note") or "").strip()
            entry = keeps.setdefault(
                ident,
                {
                    "id": ident,
                    "picker": picker,
                    "picked": [],
                    "label": option.get("label", ""),
                    "image": f"{picker}__{image.stem}{image.suffix}",
                    "render": render,
                    "source": manifest_dir / image,
                },
            )
            entry["picked"].append({"row": row["id"], "key": key})
            if note:
                entry["note"] = note
    return list(keeps.values()), stacks


def drawn_by(render: dict[str, Any] | None, modes: dict[str, str]) -> str | None:
    """The catalog mode a render row names, or None: a named mode's baseline (`mode`), a
    draft formulation's own name, or no row at all names none."""
    return modes.get((render or {}).get("style", ""))


def catalog_modes() -> dict[str, str]:
    """Each catalog mode's name, and each name merged into one, to the mode it is."""
    from fractal_wallpapers import styles

    rows = styles.catalog_rows()
    return {name: row["style"] for row in rows for name in [row["style"], *row.get("aliases", [])]}


def rows_of(
    choices: dict[str, Any],
    name: str,
    renders: dict[str, dict[str, Any]] | None = None,
    modes: dict[str, str] | None = None,
) -> dict[str, Any]:
    """The choices rows, and the keys in them, that are style `name`'s keeps.

    A picker for one style has plain row ids (`locations`), all its own. A picker for a
    group of styles scopes each row as `<style>/<row>`, and only the named style's rows
    are its own, so `style keep` runs once per style on the one choices file.

    With the renders sidecar, a key goes by the mode that drew it, not the row it sits
    in: a round-one picker ends a style's row with another mode's tile, and a keep of
    that tile is the other mode's. So an own row loses the keys whose render names
    another catalog mode, and any other row lends the keys whose render names this one.
    `modes` is `catalog_modes()`, read here when not given.
    """
    renders = renders or {}
    modes = modes if modes is not None else (catalog_modes() if renders else {})
    mine = modes.get(name, name)
    rows = []
    for row in choices["rows"]:
        own = "/" not in row["id"] or row["id"].split("/", 1)[0] == name
        drawers = {key: drawn_by(renders.get(key), modes) for key in row["keys"]}
        if own:
            keys = [key for key in row["keys"] if drawers[key] in (None, mine)]
        else:
            keys = [key for key in row["keys"] if drawers[key] == mine]
        if keys or (own and not row["keys"]):
            rows.append({**row, "keys": keys})
    return {**choices, "rows": rows}


def left_to(
    choices: dict[str, Any],
    name: str,
    renders: dict[str, dict[str, Any]],
    modes: dict[str, str] | None = None,
) -> dict[str, list[str]]:
    """The kept keys in style `name`'s own rows that another catalog mode drew, by mode:
    what `rows_of` leaves out, so `style keep` can name the runs that save them."""
    modes = modes if modes is not None else (catalog_modes() if renders else {})
    mine = modes.get(name, name)
    out: dict[str, list[str]] = {}
    for row in choices["rows"]:
        if "/" in row["id"] and row["id"].split("/", 1)[0] != name:
            continue
        for key in row["keys"]:
            drawer = drawn_by(renders.get(key), modes)
            if drawer not in (None, mine):
                out.setdefault(drawer, []).append(key)
    return out


def merge(old: dict[str, Any], keeps: list[dict[str, Any]], stacks: dict) -> dict[str, Any]:
    """The keeps file with a round's keeps laid over it; nothing recorded is dropped."""
    by_id = {entry["id"]: entry for entry in old.get("keeps", [])}
    for entry in keeps:
        entry = {k: v for k, v in entry.items() if k != "source"}
        previous = by_id.get(entry["id"])
        if previous is not None:
            picked = list(previous["picked"])
            picked += [pick for pick in entry["picked"] if pick not in picked]
            entry["picked"] = picked
            if "note" not in entry and "note" in previous:
                entry["note"] = previous["note"]
        by_id[entry["id"]] = entry
    merged_stacks = {**old.get("stacks", {}), **stacks}
    return {
        "keeps": [by_id[ident] for ident in sorted(by_id)],
        "stacks": {name: merged_stacks[name] for name in sorted(merged_stacks)},
    }


def spec_for(entry: dict[str, Any], stacks: dict[str, Any], output: Path) -> dict[str, Any]:
    """The engine spec that draws one keep again from its record."""
    from fractal_wallpapers import locations, styles

    render = entry["render"]
    row = locations.one_location(render["location"], entry["id"], drawing=True)
    row["render"] = {
        **row["render"],
        "resolution": list(render["resolution"]),
        "supersample": render["supersample"],
    }
    if "mode" in render:
        row["render"].update(mode=render["mode"], colormap=render["colormap"])
        return locations.spec_of(row, output)
    document = {"style": stacks[render["stack"]], "suggested_colormap": render["colormap"]}
    return styles.spec_of(row, document, output, colormap=render["colormap"])


def copy_source(as_map: str) -> str:
    """The `source` line a map copy made by `style keep --as` carries."""
    return f"a copy of {{map}}'s stops, for the {{mode}} entry `style keep --as {as_map}` filed"


def filed_as(keeps: list[dict[str, Any]], as_map: str) -> str:
    """File a round's kept tiles under map `as_map`; the map they were drawn in.

    `--as` is for one re-tuned reading at a time: every keep is a style render in one
    map, which the copy repeats stop for stop, so the picture is the one drawn and only
    its entry differs. A baseline tile or a round of several maps is refused.
    """
    if not keeps:
        raise KeepError(f"--as {as_map}: the choices keep nothing for this style")
    drawn = {entry["render"].get("colormap") for entry in keeps}
    if any("style" not in entry["render"] for entry in keeps) or len(drawn) != 1:
        raise KeepError(
            f"--as {as_map} files one reading in one map; these keeps were drawn in "
            f"{', '.join(sorted(str(each) for each in drawn))}"
            + (" and include a named mode's baseline" if len(drawn) == 1 else "")
        )
    (source,) = drawn
    if source == as_map:
        raise KeepError(f"--as {as_map}: the keeps were drawn in {as_map} already")
    for entry in keeps:
        entry["render"]["colormap"] = as_map
    return source


def moved_to(
    keeps: list[dict[str, Any]], stacks: dict[str, dict[str, Any]], mode: str, drew: str
) -> dict[str, dict[str, Any]]:
    """File a round's kept tiles under another mode, `--mode-as`: each keep's stack
    renamed to it (a stack's `name` is its mode's), keyed afresh; the stacks they name.

    What 111 wrote a renders sidecar by hand for: a reading of mode `drew` (its log
    transform) kept as a new mode of its own, whose style file is that reading's stack.
    A named mode's baseline is no reading of `drew` and is refused.
    """
    if not keeps:
        raise KeepError(f"--mode-as {mode}: the choices keep nothing for {drew}")
    if any("style" not in entry["render"] for entry in keeps):
        raise KeepError(f"--mode-as {mode} files style renders; a named mode's baseline is kept")
    moved: dict[str, dict[str, Any]] = {}
    for entry in keeps:
        render = entry["render"]
        stack = {**stacks[render["stack"]], "name": mode}
        name = stack_key(mode, stack)
        moved[name] = stack
        render.update(style=mode, stack=name)
    return moved


def stay_filed(keeps: list[dict[str, Any]], record: Path) -> None:
    """A keep an earlier `--as` filed under a map copy stays there when the same picker is
    kept again without it: its recorded map wins over the map it was drawn in, so a re-run
    never undoes a filing (the copy is the drawn map, stop for stop)."""
    if not record.is_file():
        return
    old = {entry["id"]: entry["render"] for entry in read_json(record, "keeps file")["keeps"]}
    for entry in keeps:
        before = old.get(entry["id"])
        render = entry["render"]
        if before and before.get("stack") == render.get("stack") and "stack" in render:
            render["colormap"] = before["colormap"]


def ledger_counts() -> dict | None:
    """The ledger tally an admission reads (`produced.tally`, ~20 s), or None when the
    ledger cannot be read: what `style keep --batch` reads once for all its copies."""
    from fractal_wallpapers.palettes import produced

    try:
        counts, _read = produced.tally()
    except produced.ProducedError:
        return None
    return counts


def is_copy(name: str, directory: Path | None = None) -> bool:
    """Whether the library's map `name` is a copy `style keep --as` made (its `source`)."""
    from fractal_wallpapers.palettes import admit

    path = admit.library_dir(directory) / f"{name}.json"
    if not path.is_file():
        return False
    source = str(json.loads(path.read_text(encoding="utf-8")).get("source", ""))
    prefix, _, suffix = copy_source(name).partition("{map}")
    return source.startswith(prefix) and source.endswith(suffix.split("{mode}")[-1])


def release_copies(maps: list[str]) -> list[str]:
    """Take out of the library each `--as` copy whose entry a re-filed keep left empty
    (`palettes remove`'s whole removal); what happened to each. A map that is no copy
    stays, as does one still drawn in or grouped beyond itself, said so."""
    from fractal_wallpapers.palettes import admit

    out = []
    for name in maps:
        if not is_copy(name):
            out.append(f"{name}'s empty entry left the palette set (the map stays: no copy)")
            continue
        try:
            admit.remove(name)
        except admit.AddError as why:
            out.append(f"{name}'s entry is empty but its copy stays: {why}")
            continue
        out.append(f"{name} removed: its entry was left empty by the re-filing")
    return out


def copy_map(
    source: str,
    as_map: str,
    mode: str,
    directory: Path | None = None,
    counts_of=ledger_counts,
) -> str | None:
    """Admit `as_map` to the library as a copy of `source` (`palettes add`'s whole
    admission: carriers, produced table, groups row); what it did, or None when the
    library holds that copy already. A map of that name with other stops is refused.
    `counts_of` reads the ledger tally; a batch passes one that reads it once."""
    from fractal_wallpapers.palettes import admit, library_import

    where = directory or admit.library_dir()
    original = read_json(where / f"{source}.json", f"library map {source}")
    target = where / f"{as_map}.json"
    if target.is_file():
        held = read_json(target, f"library map {as_map}")
        if held.get("stops") != original.get("stops"):
            raise KeepError(f"--as {as_map}: the library's {as_map} is not a copy of {source}")
        return None
    clashes = admit.case_clashes(as_map, directory)
    if clashes:
        raise KeepError(f"--as {as_map}: differs only in case from the library's {clashes[0]}")
    document = {
        **original,
        "name": as_map,
        "source": copy_source(as_map).format(map=source, mode=mode),
    }
    target.write_text(library_import.text_of(document), encoding="utf-8", newline="\n")
    try:
        report = admit.run(target, directory=directory, counts=counts_of())
    except Exception:
        target.unlink(missing_ok=True)
        raise
    admission = report.get("admission") or {}
    return f"{as_map} admitted as a copy of {source} (group {admission.get('group', 'none')})"


def keep(
    name: str,
    choices_path: Path,
    *,
    manifest_path: Path | None = None,
    renders_path: Path | None = None,
    folder: Path | None = None,
    record: Path | None = None,
    catalog: bool = True,
    as_map: str | None = None,
    mode_as: str | None = None,
    keys: list[str] | None = None,
    counts_of=ledger_counts,
) -> dict[str, Any]:
    """Record a picker's keeps for style `name` and copy (or redraw) their pictures.

    Each kept tile's map joins the mode's palette set in `catalog.json` (`catalog`
    False leaves it alone). Returns `{record, folder, kept, copied, drawn, total, mode,
    palettes, others, copied_map}`: the counts are this round's, `palettes` the maps new
    to the set, `others` the keys in `name`'s own rows that another mode drew
    (`left_to`), which a `style keep <that mode>` on the same choices file saves.

    `as_map` files the keeps under a copy of the map they were drawn in ([`filed_as`],
    [`copy_map`]): a re-tuned reading kept beside its map's own becomes an entry of its
    own, its values read off its drawn stack, entries still keyed by map. A re-filing that
    leaves an earlier copy's entry empty takes that copy out (`released`).

    `mode_as` files them under another mode instead ([`moved_to`]): `name`'s keys, as
    `style keep <name>` picks them, kept into `mode_as`'s record, palette set and folder;
    its style file must exist. `keys`, when given, keeps only those of the picked keys
    (one reading of a picker kept several ways in a `--batch`). `counts_of` is
    [`copy_map`]'s.
    """
    from fractal_wallpapers import engine, styles

    document = styles.load(name)
    # A style merged into a mode keeps under the mode: its picker's rows are still
    # scoped by the name it was drawn under.
    mode = document["name"]
    try:
        target = styles.load(mode_as) if mode_as else document
    except styles.StyleError as why:
        # The refusal's first clause: a missing style's lists every style there is.
        reason = str(why).split(";")[0]
        raise KeepError(f"--mode-as {mode_as}: {reason} (write its style file first)") from None
    if mode_as and target["name"] == mode:
        raise KeepError(f"--mode-as {mode_as} is {name}'s own mode; leave it out")
    choices = read_json(choices_path, "choices file")
    if (
        not isinstance(choices, dict)
        or not choices.get("name")
        or not isinstance(choices.get("rows"), list)
    ):
        raise KeepError(f"the choices file {choices_path} names no picker and rows")
    manifest_path = manifest_path or manifest_of(choices)
    manifest = read_json(manifest_path, "picker manifest")
    renders = read_renders(renders_path or manifest_path.parent / style_picker.SIDECAR_NAME)
    others = left_to(choices, name, renders)
    choices = rows_of(choices, name, renders)
    if keys is not None:
        picked = {key for row in choices["rows"] for key in row["keys"]}
        missing = sorted(set(keys) - picked)
        if missing:
            raise KeepError(f"{name}: the choices keep no {', '.join(missing)} for it")
        rows = [{**row, "keys": [k for k in row["keys"] if k in keys]} for row in choices["rows"]]
        choices = {**choices, "rows": [row for row in rows if row["keys"]]}
    keeps, stacks = kept(choices, manifest, renders, manifest_path.parent)
    source = filed_as(keeps, as_map) if as_map else None
    if mode_as:
        stacks = moved_to(keeps, stacks, target["name"], mode)
        document, mode = target, target["name"]

    folder = folder or keeps_folder(mode)
    # Only a keep into the tracked record moves the tracked catalog: a test's scratch
    # record never does.
    catalog = catalog and record is None
    record = record or keeps_path(mode)
    if not as_map:
        stay_filed(keeps, record)
    reference = styles.reference_path(document)
    if not reference.is_file():
        raise KeepError(f"no reference picture at {reference}")
    # After the last refusal: a refused keep leaves no map copy admitted to the library.
    copied_map = copy_map(source, as_map, mode, counts_of=counts_of) if as_map and catalog else None
    folder.mkdir(parents=True, exist_ok=True)
    shutil.copy2(reference, folder / reference.name)

    copied = drawn = 0
    for entry in keeps:
        target = folder / entry["image"]
        if entry["source"].is_file():
            shutil.copy2(entry["source"], target)
            copied += 1
        elif not target.is_file():
            engine.render_report(spec_for(entry, stacks, target))
            drawn += 1

    old = json.loads(record.read_text(encoding="utf-8")) if record.is_file() else {}
    merged = merge(old, keeps, stacks)
    written = {
        "schema": SCHEMA,
        "name": mode,
        "reference": old.get("reference") or document["reference"],
        "folder": f"{DRIVE_SYNC_NAME}/{KEEPS_FOLDER}/{mode}",
        **merged,
    }
    with record.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(written, indent=2, ensure_ascii=False) + "\n")
    left: list[str] = []
    added = palettes_from(mode, keeps, merged["stacks"], left=left) if catalog else None
    return {
        "released": release_copies(left),
        "record": record,
        "folder": folder,
        "kept": len(keeps),
        "copied": copied,
        "drawn": drawn,
        "total": len(merged["keeps"]),
        "mode": mode,
        "palettes": added,
        "others": others,
        "copied_map": copied_map,
    }


def palettes_from(
    mode: str,
    keeps: list[dict[str, Any]],
    stacks: dict[str, Any],
    path: Path | None = None,
    left: list[str] | None = None,
) -> list[str] | None:
    """Lay kept tiles' maps into the mode's palette set in `catalog.json`; the maps new to
    it, or None when the mode has no catalog row yet (step 10 writes it, then `style
    palettes <mode> --sync` reads every keep in). `left` gains each map whose entry a
    re-filed keep left empty, and so dropped (`style_palettes.add_keeps`)."""
    from fractal_wallpapers import style_catalog, style_palettes, styles

    path = path or style_catalog.catalog_path()
    if not path.is_file():
        return None
    catalog = read_json(path, "catalog")
    row = next((r for r in catalog["modes"] if r.get("style") == mode), None)
    if row is None:
        return None
    document = styles.load(mode)
    empty = not row.get("palettes")
    added = style_palettes.add_keeps(row, document["style"], keeps, stacks, left)
    if empty:
        # A new row's set: the map the stack was fitted with is its default.
        suggested = document["suggested_colormap"]
        row["palettes"].sort(key=lambda e: e["colormap"] != suggested)
        first = row["palettes"][0] if row["palettes"] else None
        if first is not None and first["colormap"] != suggested:
            # No tile was kept in the map the stack was fitted with: it still heads the
            # set, the stack's own, unkept, rather than a tuned map taking its place.
            first = {"colormap": suggested, "values": {}, "keeps": []}
            row["palettes"].insert(0, first)
        if first is not None:
            # The default is the stack's own by definition. Its values were read off the
            # first keep in the map, often a round-one formulation, and a default with
            # values is a catalog `style_catalog.load` refuses (gallery, bundle, parity).
            first["values"] = {}
    style_catalog.write(catalog, path)
    return added
