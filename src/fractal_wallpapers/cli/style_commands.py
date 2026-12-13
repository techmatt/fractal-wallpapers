"""`style`: the named layer stacks, and the round that makes, keeps and publishes one."""

from __future__ import annotations

import argparse
import json
import subprocess
import time

from fractal_wallpapers import engine
from fractal_wallpapers.cli.common import resolve_input, resolve_output
from fractal_wallpapers.paths import tracked_name
from fractal_wallpapers.style_wasm import (
    PARITY_RESOLUTION,
    PARITY_SUPERSAMPLE,
    PARITY_WORKERS,
    RECOLOUR_RESOLUTION,
)


def style(args: argparse.Namespace) -> int:
    """Dispatch one `style` verb; a style refusal prints as one line."""
    from fractal_wallpapers import styles

    try:
        return VERBS[args.what](args)
    except styles.StyleError as refusal:
        print(refusal)
        return 1


def list_styles(args: argparse.Namespace) -> int:
    """Every style, its suggested colormap and what it is."""
    from fractal_wallpapers import styles

    for name in styles.names():
        document = styles.load(name)
        print(f"{name:<24} {document['suggested_colormap']:<24} {document['description']}")
    return 0


def show_style(args: argparse.Namespace) -> int:
    """One style file, whole."""
    from fractal_wallpapers import styles

    print(json.dumps(styles.load(args.name), indent=2, ensure_ascii=False))
    return 0


def list_knobs(args: argparse.Namespace) -> int:
    """Print a style's public knobs: name, default, range and what each turns."""
    from fractal_wallpapers import styles

    document = styles.load(args.name)
    knobs = (document.get("public") or {}).get("knobs") or []
    if not knobs:
        print(f"style '{document['name']}' exposes no knobs")
        return 1
    # A merged style's old name reads as its mode at the entry that was it, whose values
    # may move a knob's member off its default: the mode's own file is what is checked.
    own = document if document["name"] == args.name else styles.load(document["name"])
    warnings: list[str] = []
    problems = styles.check_public(own, warnings)
    for knob in knobs:
        if styles.knob_shape(knob) is not None:
            continue  # check_public names what is wrong with it, below
        low, high = knob["range"]
        print(f"{knob['name']:<16} {knob['default']:>8g}  {low:g}..{high:g}  {knob['label']}")
        print(f"{'':<16} {knob['what']}")
    for problem in problems:
        print(f"OUT OF STEP: {problem}")
    for warning in warnings:
        print(f"STEPPED: {warning}")  # a warning: a switch may be meant, so it never fails
    return 1 if problems else 0


def style_wasm_command(args: argparse.Namespace) -> int:
    """The WebAssembly module's bundle, and its parity and speed against the engine."""
    from fractal_wallpapers import style_catalog, style_wasm

    try:
        return wasm_verb(args, style_wasm)
    except style_catalog.CatalogError as refusal:
        # The catalog out of step with the style files, as `style gallery` prints it.
        print(refusal)
        return 1


def print_cost(rows: list[dict], style_wasm) -> int:
    """`style cost`'s table: style, seat, maxiter, seconds, and over or under the bar."""
    for row in rows:
        if row["ok"]:
            verdict = "OVER" if row["over"] else "under"
            scaled = (
                f" (read {row['read_seconds']:.1f} s at 1/{row['shrink']}, x{row['shrink'] ** 2})"
                if row.get("shrink")
                else ""
            )
            print(
                f"{row['style']:<20} {row['seat'] or '-':<32} maxiter {row['maxiter']:>6} "
                f"{row['seconds']:8.1f} s  {verdict} the {style_wasm.COST_BAR_SECONDS} s bar"
                f"{scaled}"
            )
        elif row.get("gave_up_seconds"):
            print(
                f"{row['style']:<20} {row['seat'] or '-':<32} OVER: abandoned after "
                f"{row['gave_up_seconds']:.0f} s (--give-up)"
            )
        else:
            print(f"{row['style']:<20} {row['seat'] or '-':<32} FAILED: {row['why']}")
    return 0 if all(row["ok"] or row.get("gave_up_seconds") for row in rows) else 1


def print_recolour(style_wasm, folder, args: argparse.Namespace, started: float) -> int:
    """`wasm-parity --recolour`: each palette switch identical, refused, or what broke."""
    if not args.out:
        folder = style_wasm.out_dir() / "recolour"
    rows = style_wasm.recolour_check(
        folder,
        args.names or None,
        args.workers,
        tuple(args.resolution or style_wasm.RECOLOUR_RESOLUTION),
        args.supersample,
    )
    for row in rows:
        if row.get("refused"):
            print(f"{row['id']:<40} refused: {row['why']}")
        elif row.get("identical"):
            print(f"{row['id']:<40} identical")
        else:
            print(f"{row['id']:<40} {'DIFFERS' if 'identical' in row else row['why']}")
    bad = sum(1 for row in rows if not row["ok"])
    minutes, seconds = divmod(round(time.monotonic() - started), 60)
    print(
        f"{len(rows)} switches, {sum(1 for row in rows if row.get('identical'))} identical, "
        f"{sum(1 for row in rows if row.get('refused'))} refused, {bad} wrong, in "
        f"{minutes} min {seconds} s; rows in {folder / 'recolour.jsonl'}"
    )
    return 1 if bad else 0


def wasm_verb(args: argparse.Namespace, style_wasm) -> int:
    """`bundle`, `wasm-parity` or `wasm-speed`, once the catalog has loaded."""
    if args.what == "bundle":
        out = resolve_output(args.out) if args.out else style_wasm.out_dir() / "bundle.json"
        document = style_wasm.write_bundle(out)
        print(
            f"{len(document['modes'])} published modes, {len(document['colormaps'])} colormaps "
            f"into {out}"
        )
        return 0
    folder = resolve_output(args.out) if args.out else style_wasm.out_dir() / args.what
    try:
        if args.what == "cost":
            from fractal_wallpapers import locations, style_picker, styles

            try:
                location = None
                if args.location:
                    # Checked as `style render --location` checks it, sent as written.
                    source = resolve_input(args.location)
                    locations.read_one(source, drawing=True)
                    location = style_picker.records_as_written(source)[0]
                rows = style_wasm.cost(
                    folder,
                    args.names,
                    args.seat,
                    args.workers,
                    location,
                    args.shrink,
                    give_up=args.give_up,
                )
            except (styles.StyleError, locations.LocationError) as refusal:
                print(refusal)
                return 1
            return print_cost(rows, style_wasm)
        if args.what == "wasm-speed":
            rows = style_wasm.speed(folder)
            for row in rows:
                if row["ok"]:
                    print(f"{row['id']:<20} {row['draw']:8.2f} s  maxiter {row['maxiter']}")
                else:
                    print(f"{row['id']:<20} FAILED: {row['why']}")
            drawn = [row for row in rows if row["ok"]]
            if drawn:
                slowest = max(drawn, key=lambda row: row["draw"])
                print(f"slowest: {slowest['id']} at {slowest['draw']:.2f} s")
            return 0 if len(drawn) == len(rows) else 1
        started = time.monotonic()
        if args.recolour:
            if args.new_only:
                print("--new-only filters a parity run; --recolour has no record to filter")
                return 1
            return print_recolour(style_wasm, folder, args, started)
        if args.member:
            writers = style_wasm.knob_writers(args.member)
            if not writers:
                print(f"no published knob writes {', '.join(args.member)}: no parity run owed")
                return 0
            print(f"knobs writing {', '.join(args.member)}: {' '.join(writers)}")
            args.names = sorted(set(args.names) | set(writers))
        rows = style_wasm.parity(
            folder,
            tuple(args.resolution or style_wasm.PARITY_RESOLUTION),
            args.supersample,
            names=args.names or None,
            workers=args.workers,
            new_only=args.new_only,
        )
    except style_wasm.StyleWasmError as refusal:
        print(refusal)
        return 1
    except RuntimeError as refusal:
        # The native engine's refusal, as `style render` prints it.
        print(str(refusal).removeprefix("engine failed: "))
        return 1
    except subprocess.CalledProcessError as failure:
        print(f"node stopped with exit code {failure.returncode}; rows so far in {folder}")
        return 1
    for row in rows:
        if not row["ok"]:
            print(f"{row['id']:<32} FAILED: {row['why']}")
        elif row["identical"]:
            print(f"{row['id']:<32} identical")
        elif row.get("pixels") is None:
            print(f"{row['id']:<32} {row.get('why', 'not comparable')}")
        else:
            print(f"{row['id']:<32} {row['pixels']} pixels differ, by at most {row['worst']}")
    same = sum(1 for row in rows if row.get("identical"))
    minutes, seconds = divmod(round(time.monotonic() - started), 60)
    carried = sum(1 for row in rows if row.get("carried"))
    drew = ""
    if args.new_only:
        drew = f" ({len(rows) - carried} drawn, {carried} carried from the last run)"
    print(
        f"{same} of {len(rows)} byte-identical{drew} in {minutes} min {seconds} s; "
        f"rows in {folder / 'parity.jsonl'}"
    )
    return 0 if same == len(rows) else 1


def build_gallery(args: argparse.Namespace) -> int:
    """Rebuild the custom-modes page from the catalog, the keeps and the references."""
    from fractal_wallpapers import style_catalog

    out = resolve_output(args.out) if args.out else style_catalog.gallery_folder()
    try:
        done = style_catalog.gallery(out)
    except style_catalog.CatalogError as refusal:
        print(refusal)
        return 1
    print(
        f"{done['modes']} modes ({done['shown']} shown, {done['discarded']} discarded), "
        f"{done['images']} images ({done['written']} written) into {done['page']}"
    )
    return 0


def level_picker(args: argparse.Namespace) -> int:
    """The level picker: build its cards, serve its page, or read a saved round back."""
    import webbrowser
    from pathlib import Path

    from fractal_wallpapers import style_catalog, style_levels

    folder = resolve_output(args.out) if args.out else style_levels.picker_folder()
    try:
        if args.action == "build":
            done = style_levels.build(folder)
            print(
                f"{done['cards']} cards, {done['pictures']} accepted pictures "
                f"({done['thumbs_drawn']} thumbnails drawn) into {done['folder']}"
            )
            for mode in done["empty"]:
                print(f"NO ACCEPTED PICTURES: {mode}")
            return 0
        if args.action == "serve":
            picks = Path(args.picks) if args.picks else None
            server = style_levels.Server(folder, args.port, picks)
            print(f"serving {server.url} ; Save writes {server.target} ; Ctrl+C stops", flush=True)
            if not args.no_open:
                webbrowser.open(server.url)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                server.server_close()
            return 0
        name = style_levels.load_cards(folder)["name"]
        picks = Path(args.picks) if args.picks else None
        levels = style_levels.read(style_levels.choices_path(name, picks), folder)
        if args.action == "land":
            # Read unchecked: a row the round has not placed yet does not check until it has.
            catalog = json.loads(style_catalog.catalog_path().read_text(encoding="utf-8"))
            landed = style_levels.land(catalog, levels)
            style_catalog.write(catalog)
            style_catalog.load()  # the written catalog still checks
            print(f"{landed['landed']} published modes took a level and rank")
            for mode in landed["gone"]:
                print(f"no longer published, its level closed up: {mode}")
            return 0
    except (style_levels.LevelsError, style_catalog.CatalogError) as refusal:
        print(refusal)
        return 1
    for level, rank, mode in style_levels.ordered(levels):
        print(f"{style_levels.TITLES[level]:<14} {rank:>3}  {mode}")
    for mode, (level, _) in levels.items():
        if level is None:
            print(f"{'unlabelled':<14} {'-':>3}  {mode}")
    return 0


def wallpaper_picker(args: argparse.Namespace) -> int:
    """The wallpaper picker: build its cards, serve its page, or read a saved round back."""
    import webbrowser
    from pathlib import Path

    from fractal_wallpapers import style_catalog, style_wallpapers

    picks = Path(args.picks) if args.picks else None
    try:
        name = style_wallpapers.round_named(args.round).name
        folder = resolve_output(args.out) if args.out else style_wallpapers.picker_folder(name)
        root = resolve_input(args.finals) if args.finals else None
        if args.action == "build":
            done = style_wallpapers.build(folder, root, name=name)
            print(
                f"{done['cards']} modes, {done['pictures']} finals "
                f"({done['thumbs_drawn']} thumbnails drawn) into {done['folder']}"
            )
            return 0
        if args.action == "serve":
            server = style_wallpapers.Server(folder, args.port, picks)
            print(f"serving {server.url} ; Save writes {server.target} ; Ctrl+C stops", flush=True)
            if not args.no_open:
                webbrowser.open(server.url)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                server.server_close()
            return 0
        name = style_wallpapers.load_cards(folder)["name"]
        kept = style_wallpapers.read(style_wallpapers.choices_path(name, picks), folder)
        if args.action == "keep":
            done = style_wallpapers.keep(kept, name, root)
            print(
                f"{done['moved']} finals moved into {style_wallpapers.kept_root()} "
                f"({done['already']} already there), {done['jpg']} JPGs written"
            )
            rebuilt = style_wallpapers.build(folder, root, name=name)
            print(f"{name} rebuilt: {rebuilt['pictures']} finals, kept ones from their new home")
            return 0
    except (style_wallpapers.WallpapersError, style_catalog.CatalogError) as refusal:
        print(refusal)
        return 1
    for mode, keys in kept.items():
        print(f"{mode:<22} {len(keys)} kept  {' '.join(keys)}")
    return 0


def list_references(args: argparse.Namespace) -> int:
    """Each reference file the catalog names and its modes; `--unused` a triage's
    `yes` rows no row names yet."""
    from fractal_wallpapers import style_catalog, style_sheet

    try:
        catalog = style_catalog.load()
        if args.sheet and not args.unused:
            print("--sheet draws the --unused rows: name the triage choices with --unused")
            return 1
        if args.unused:
            rows = style_catalog.unused_references(resolve_input(args.unused), catalog)
            for row in rows:
                print(f"{row['id']:<56} {row['file']}")
            print(f"{len(rows)} picked yes and named by no catalog row")
            if args.sheet:
                done = style_catalog.unused_sheets(rows, resolve_output(args.sheet))
                for sheet in done["sheets"]:
                    print(f"sheet  {sheet}")
                print(f"list   {done['list']}")
                if done["missing"]:
                    print(f"{done['missing']} with no thumbnail to draw (marked in the list)")
            return 0
    except (style_catalog.CatalogError, style_sheet.SheetError) as refusal:
        print(refusal)
        return 1
    named = style_catalog.named_references(catalog)
    for name, modes in sorted(named.items(), key=lambda item: item[0].lower()):
        print(f"{name:<64} {', '.join(modes)}")
    print(f"{len(named)} reference files named by {len(catalog['modes'])} modes")
    return 0


#: The members one `style keep --batch` row may carry, as the flags of one `style keep`.
BATCH_MEMBERS = ("name", "choices", "as", "mode_as", "keys", "manifest", "renders")


def batch_rows(path) -> list[dict]:
    """A `--batch` file's rows (JSONL, or a JSON list), each checked for its members."""
    from fractal_wallpapers import style_keeps, style_picker

    try:
        rows = style_picker.records_as_written(path)
    except (OSError, ValueError) as unreadable:
        raise style_keeps.KeepError(f"cannot read the batch {path}: {unreadable}") from None
    if not rows:
        raise style_keeps.KeepError(f"the batch {path} holds no rows")
    for number, row in enumerate(rows, 1):
        extra = sorted(set(row) - set(BATCH_MEMBERS) - {"schema"})
        keys = row.get("keys")
        if keys is not None and not (
            isinstance(keys, list) and keys and all(isinstance(k, str) for k in keys)
        ):
            extra.append("keys is a list of option keys")
        if extra or not row.get("name") or not row.get("choices"):
            raise style_keeps.KeepError(
                f"batch row {number}: a row is name and choices, with as, mode_as, keys, "
                f"manifest or renders ({', '.join(extra) or 'name or choices missing'})"
            )
    return rows


def keep_style(args: argparse.Namespace) -> int:
    """Record a style picker's keeps and copy their pictures beside the reference; with
    `--batch`, one keep per row of a file, every `--as` copy sharing one ledger tally."""
    import functools

    from fractal_wallpapers import style_keeps

    try:
        if args.batch:
            named = (
                args.name,
                args.choices,
                args.as_map,
                args.mode_as,
                args.manifest,
                args.renders,
            )
            if any(named):
                print("--batch reads every keep from its rows: name nothing else")
                return 1
            rows = batch_rows(resolve_input(args.batch))
        elif not (args.name and args.choices):
            print("name the style and its choices file, or give --batch")
            return 1
        else:
            rows = [
                {
                    "name": args.name,
                    "choices": args.choices,
                    "as": args.as_map,
                    "mode_as": args.mode_as,
                    "manifest": args.manifest,
                    "renders": args.renders,
                }
            ]
    except style_keeps.KeepError as refusal:
        print(refusal)
        return 1
    counts_of = functools.cache(style_keeps.ledger_counts)  # one tally for the whole run
    for number, row in enumerate(rows, 1):
        if len(rows) > 1:
            flags = "".join(
                f" --{k.replace('_', '-')} {row[k]}" for k in ("as", "mode_as") if row.get(k)
            )
            print(f"[{number}/{len(rows)}] style keep {row['name']} {row['choices']}{flags}")
        try:
            done = style_keeps.keep(
                row["name"],
                resolve_input(row["choices"]),
                manifest_path=resolve_input(row["manifest"]) if row.get("manifest") else None,
                renders_path=resolve_input(row["renders"]) if row.get("renders") else None,
                as_map=row.get("as"),
                mode_as=row.get("mode_as"),
                keys=row.get("keys"),
                counts_of=counts_of,
            )
        except (style_keeps.KeepError, RuntimeError) as refusal:
            print(str(refusal).removeprefix("engine failed: "))
            if number > 1:
                print(f"stopped at row {number}: the rows before it are kept (re-running merges)")
            return 1
        print_kept(done, row)
    return 0


def print_kept(done: dict, row: dict) -> None:
    """What one `style keep` did: counts, the record, map copies and palette entries."""
    from fractal_wallpapers import style_keeps

    saved = done["kept"] - done["copied"] - done["drawn"]
    already = f", {saved} already saved" if saved else ""
    print(
        f"{done['kept']} kept ({done['copied']} copied, {done['drawn']} drawn again{already}); "
        f"{done['total']} in {tracked_name(done['record'])}; pictures in {done['folder']}"
    )
    if done["drawn"]:
        print(style_keeps.REDRAWN.format(count=done["drawn"]))
    if done.get("copied_map"):
        print(done["copied_map"])
    if done["palettes"] is None:
        print(
            f"{done['mode']} has no catalog row yet: once step 10 writes it, "
            f"`style palettes {done['mode']} --sync` lays its keeps' maps into its set"
        )
    elif done["palettes"]:
        print(f"new in {done['mode']}'s palette set: {', '.join(done['palettes'])}")
    for line in done.get("released", []):
        print(line)
    for other, keys in sorted(done.get("others", {}).items()):
        print(
            f"left to {other} (it drew them): {', '.join(keys)}; "
            f"run `style keep {other} {row['choices']}`"
        )


def delete_style(args: argparse.Namespace) -> int:
    """Delete one mode and the maps only it drew in; list what still names it."""
    from fractal_wallpapers import style_delete

    try:
        report = style_delete.delete(args.name, dry_run=args.dry_run)
    except style_delete.DeleteError as refusal:
        print(f"[delete] refused: {refusal}")
        return 1
    verb = "would delete" if report["dry_run"] else "deleted"
    row = "; catalog row" if report["row"] else ""
    print(f"[delete] {report['mode']}: {verb} {', '.join(report['files']) or 'no files'}{row}")
    for name in report["removed"]:
        print(f"[delete]   map {name}: {'would be ' if report['dry_run'] else ''}removed")
    for name, why in report["kept"].items():
        print(f"[delete]   map {name}: stays ({why})")
    if report["pictures"]:
        print(f"[delete] kept pictures left in place: {report['pictures']}")
    named = {report["mode"]: report["naming"], **report["map_naming"]}  # a map may share it
    for what, files in named.items():
        if files:
            print(f"[delete] still naming {what} (repoint): {', '.join(files)}")
    return 0


def show_palettes(args: argparse.Namespace) -> int:
    """A mode's palette set; `--sync` lays every keep's map into it first."""
    from fractal_wallpapers import style_keeps, style_palettes, styles

    document = styles.load(args.name)
    mode = document["name"]
    if args.sync:
        record = style_keeps.read_record(mode)
        left: list[str] = []
        added = style_keeps.palettes_from(mode, record["keeps"], record["stacks"], left=left)
        if added is None:
            print(f"{mode} has no catalog row: write it first (README's step 10)")
            return 1
        print(f"new in {mode}'s set: {', '.join(added) or 'none'}")
        for line in style_keeps.release_copies(left):
            print(line)
    rows = styles.catalog_rows()
    row = next((r for r in rows if r["style"] == mode), None)
    if row is None:
        print(f"{mode} has no catalog row")
        return 1
    for index, entry in enumerate(row.get("palettes", [])):
        score = f"{entry['score']}/5" if "score" in entry else "-"
        was = f"  (was {entry['was']})" if entry.get("was") else ""
        default = "  default" if not index else ""
        print(
            f"{entry['colormap']:<24} {score:>4}  {len(entry.get('keeps', []))} kept  "
            f"{len(entry.get('values') or {})} values{was}{default}"
        )
    best = style_palettes.score_of(row)
    scored = f"score {best}" if best is not None else "no score"
    status = f" ({row['status']})" if row.get("status") else ""
    print(f"{mode}: {len(row.get('palettes', []))} palettes, {scored}{status}")
    return 0


def contact_sheet(args: argparse.Namespace) -> int:
    """Lay finished pictures out as one labelled contact sheet."""
    from fractal_wallpapers import style_sheet

    out = resolve_output(args.out)
    try:
        pictures = style_sheet.pictures_of([resolve_input(source) for source in args.sources])
        done = style_sheet.contact_sheet(
            pictures,
            out,
            columns=args.columns,
            width=args.tile_width,
            crop=tuple(args.crop) if args.crop else None,
            labels=not args.no_labels,
        )
    except style_sheet.SheetError as refusal:
        print(refusal)
        return 1
    print(
        f"{done['tiles']} tiles, {done['columns']}x{done['rows']}, "
        f"{done['width']}x{done['height']} into {tracked_name(out)}"
    )
    return 0


def scout_style(args: argparse.Namespace) -> int:
    """Draw a picker's candidate locations from the published galleries, never a spiral
    unless `--spiral` asks for only spirals."""
    from collections import Counter

    from fractal_wallpapers import style_scout
    from fractal_wallpapers.curation import tentative

    if args.n < 1 and not args.measure:
        # A negative count sliced from the end and drew nearly the whole gallery.
        print(f"--n is how many seats to draw, at least 1; got {args.n}")
        return 1
    if args.probe_limit is not None and args.probe_limit < 1:
        print(f"--probe-limit is at least 1; got {args.probe_limit}")
        return 1
    if args.points:
        return scout_points(args)
    if args.measure:
        print("--measure reads a --points file whole; a gallery draw keeps --n")
        return 1
    named = args.record or [style_scout.default_record()]
    try:
        seats, passed = style_scout.candidates(
            named,
            max_p_spiral=args.max_p_spiral,
            partitions=args.partition,
            kinds=args.kind,
            degrees=args.degree,
            modes=args.mode,
            spiral=args.spiral,
        )
    except (style_scout.ScoutError, tentative.TentativeRefused) as refusal:
        print(refusal)
        return 1
    out = resolve_output(args.out)
    scratch = out.parent / f"{out.stem}.probe"
    try:
        drawn, readings = style_scout.draw(
            seats,
            args.n,
            args.seed,
            max_ink=args.max_ink,
            thinnest=args.thinnest,
            limit=args.probe_limit,
            scratch=scratch,
            log=None if args.quiet else print,
            min_ink=args.min_ink,
        )
    except RuntimeError as refusal:
        print(str(refusal).removeprefix("engine failed: "))
        return 1
    finally:
        if scratch.is_dir() and not any(scratch.iterdir()):
            scratch.rmdir()
    if drawn:  # an empty draw leaves an earlier manifest at --out alone
        style_scout.write(drawn, out)
    if args.spiral:
        passed["not spiral"] = passed.pop("spiral")
    skipped = ", ".join(f"{count} {why}" for why, count in passed.items() if count)
    by = Counter(row["name"].rsplit("_", 1)[0] for row in drawn)
    print(f"{len(seats)} seats to draw from ({skipped or 'none'} passed over)")
    if readings:
        ordered = sorted(readings)
        print(
            f"{len(readings)} probed: ink {ordered[0]:.4f} to {ordered[-1]:.4f}, median "
            f"{ordered[len(ordered) // 2]:.4f}; {len(drawn)} kept"
        )
    partitions = dict(sorted(by.items()))
    print(f"{len(drawn)} drawn (seed {args.seed}) into {tracked_name(out)}: {partitions}")
    return 0 if drawn else 1


def scout_points(args: argparse.Namespace) -> int:
    """Measure hand-placed or atlas points for a structure the galleries lack."""
    from fractal_wallpapers import style_picker, style_scout

    if args.max_ink is None and args.min_ink is None and not (args.thinnest or args.measure):
        print(
            "--points is for a structure the galleries lack: give --max-ink, --min-ink, "
            "--thinnest, or --measure to read every point"
        )
        return 1
    try:
        points = style_picker.records_as_written(resolve_input(args.points))
    except (OSError, ValueError) as unreadable:
        print(f"cannot read the points {args.points}: {unreadable}")
        return 1
    if not points:
        print(f"{args.points} holds no location records (JSONL, one object a line)")
        return 1
    out = resolve_output(args.out)
    scratch = out.parent / f"{out.stem}.probe"
    try:
        kept, readings = style_scout.measure(
            points[: args.probe_limit or None],
            args.n,
            args.max_ink,
            args.thinnest,
            scratch,
            log=None if args.quiet else print,
            min_ink=args.min_ink,
            every=args.measure,
        )
    except RuntimeError as refusal:
        print(str(refusal).removeprefix("engine failed: "))
        return 1
    finally:
        if scratch.is_dir() and not any(scratch.iterdir()):
            scratch.rmdir()
    if kept:  # an empty draw leaves an earlier manifest at --out alone
        style_scout.write(kept, out)
    print(
        f"{len(readings)} points probed, {len(kept)} kept into {tracked_name(out)}; none of "
        "them was read by the spiral probe, so check each by eye"
    )
    return 0 if kept else 1


def build_picker(args: argparse.Namespace) -> int:
    """Turn a plan of rendered pictures into a picker and its renders sidecar."""
    from pathlib import Path

    from fractal_wallpapers import style_picker
    from fractal_wallpapers.paths import repo_root

    plan_path = resolve_input(args.plan)
    try:
        plan = json.loads(plan_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as unreadable:
        print(f"cannot read the plan {plan_path}: {unreadable}")
        return 1
    if not isinstance(plan, dict):
        print(f"the plan {plan_path.name} is an object (style_picker.py's docstring has it)")
        return 1
    folder = Path(resolve_output(args.out or f"artifacts/pickers/{plan.get('name', '')}"))
    try:
        done = style_picker.build(plan, folder, repo_root(), resolve=resolve_input)
    except style_picker.PickerError as refusal:
        print(refusal)
        return 1
    except KeyError as missing:
        print(f"the plan {plan_path.name} lacks a member: {missing}")
        return 1
    print(
        f"{done['options']} options in {done['rows']} rows: {tracked_name(done['manifest'])}, "
        f"sidecar {tracked_name(done['renders'])}"
    )
    return 0


def check_tones(args: argparse.Namespace) -> int:
    """Hold each picture's lightness against the style's reference; 1 when any misses."""
    from pathlib import Path

    from fractal_wallpapers import styles

    document = styles.load(args.name)
    reference = reference_of(document, args.reference)
    if not reference.is_file():
        print(f"no reference picture at {reference}; pass --reference")
        return 1
    try:
        held = styles.tones(reference)
    except OSError as unreadable:
        print(f"cannot read the reference {reference}: {unreadable}")
        return 1
    header = " ".join(f"{key:>6}" for key in styles.TONES)
    print(f"{'':<8} {header}  picture")
    print(f"{'ref':<8} {' '.join(f'{held[k]:6.3f}' for k in styles.TONES)}  {reference.name}")
    failed = drafts = 0
    for name in args.pictures:
        try:
            stats = styles.tones(resolve_input(name))
        except OSError as unreadable:
            failed += 1
            print(f"{'UNREAD':<8} {Path(name).name}: {unreadable}")
            continue
        misses = styles.tone_misses(stats, held)
        small = stats["width"] < styles.CHECKED_WIDTH
        failed += bool(misses) or small
        drafts += small
        verdict = "DRAFT" if small else "holds" if not misses else "MISSES"
        row = " ".join(f"{stats[k]:6.3f}" for k in styles.TONES)
        print(f"{verdict:<8} {row}  {Path(name).name}{'  ' + '; '.join(misses) if misses else ''}")
    if args.pictures:
        held_count = len(args.pictures) - failed
        print(f"{held_count} of {len(args.pictures)} hold the reference's balance")
    if drafts:
        size = "x".join(map(str, styles.DRAFT_RESOLUTION))
        print(
            f"{drafts} under {styles.CHECKED_WIDTH} wide: a picture that small reads about as "
            f"the tone pass measured it whatever the stack, so its tones are a guide, not the "
            f"check; "
            f"draft at --draft ({size} ss{styles.DRAFT_SUPERSAMPLE}) to check"
        )
    return 1 if failed else 0


def match_colours(args: argparse.Namespace) -> int:
    """Score pictures' colours against a target picture, or write a map toward it."""
    import json as json_

    from fractal_wallpapers import colour_match, styles

    target = resolve_input(args.target)
    if not target.is_file():
        print(f"no target picture at {target}")
        return 1
    pictures = [resolve_input(name) for name in args.pictures]
    if args.correct and not args.write_map:
        print("--correct writes a map: give --write-map FOLDER")
        return 1
    if args.write_map:
        folder = resolve_output(args.write_map)
        if args.correct:
            source = json_.loads(resolve_input(args.correct).read_text(encoding="utf-8"))
            if not pictures:
                print("--correct needs the pictures drawn in that map")
                return 1
            document = colour_match.corrected_map(
                source, pictures, target, args.name or f"{source['name']}_fit", args.gain
            )
        else:
            document = colour_match.map_from_picture(target, args.name or "target_map")
        print(f"map {document['name']}: {tracked_name(colour_match.write_map(document, folder))}")
        return 0
    held = styles.tones(target)
    print(f"target {target.name}: tone median {held['median']:.3f}, p10 {held['p10']:.3f}")
    keys = ("score", "cover", "foreign", "foreign_share", "dL")
    print(" ".join(f"{key:>13}" for key in keys) + "  picture")
    totals = dict.fromkeys(keys, 0.0)
    for path in pictures:
        row = colour_match.match(path, target)
        for key in keys:
            totals[key] += row[key]
        print(" ".join(f"{row[key]:>13}" for key in keys) + f"  {path.name}")
    if len(pictures) > 1:
        print(" ".join(f"{totals[k] / len(pictures):>13.2f}" for k in keys) + "  (mean)")
    return 0


def keep_rates(args: argparse.Namespace) -> int:
    """Print a blind picker's keep rates by source, row and spiral band (picker_sources.py)."""
    from pathlib import Path

    from fractal_wallpapers import picker_sources

    for line in picker_sources.report(Path(args.choices), Path(args.sources)):
        print(line)
    return 0


def keep_clashes(args: argparse.Namespace) -> int:
    """List rows where two kept keys share a group, a picker's `on_pick` (picker_sources.py)."""
    from pathlib import Path

    from fractal_wallpapers import picker_sources

    for line in picker_sources.clash_report(Path(args.choices), Path(args.sources)):
        print(line)
    return 0


def _redo_inputs(args: argparse.Namespace):
    from pathlib import Path

    from fractal_wallpapers import repalette, style_levels, target_finals
    from fractal_wallpapers.paths import under

    pickers = Path(args.pickers) if args.pickers else under("pickers")
    picks = Path(args.picks) if args.picks else style_levels.control_picks()
    finals = Path(args.finals) if args.finals else target_finals.root()
    listed = repalette.redo_list(finals, pickers / repalette.FAVORITES, picks, pickers)
    return pickers, picks, finals, listed


def redo_list(args: argparse.Namespace) -> int:
    """Print the re-palette pass's redo list, its counts and each palette's use (draws and
    saved picks), derived from the masters, the favourites picker's saved choices and the
    redo pickers (repalette.py); `--next N` proposes the next round."""
    from fractal_wallpapers import repalette

    pickers, picks, _finals, listed = _redo_inputs(args)
    c = listed["counts"]
    print(
        f"redo list: {c['total']} scenes ({c['over-picked']} over-picked, {c['over-cap']} "
        f"over-cap, {c['unkept']} unkept); {c['pending']} pending ({c['shown']} of them in "
        f"an unsaved picker), {c['done']} done"
    )
    v = c["verdicts"]
    print(
        f"saved picks: {v['original']} original alone (kept past the cap), "
        f"{v['original+second']} original plus an okay second, {v['new']} a new palette "
        f"the better, {v['none']} nothing kept"
    )
    if not args.brief:
        for n, r in enumerate(listed["rows"], 1):
            repeat = f" repeat {r['repeat']:.2f}" if "repeat" in r else ""
            drawn = f" drawn in {', '.join(r['palettes'])}" if r["palettes"] else ""
            pick = ""
            if r["verdict"]:
                pick = f" pick {r['verdict']}: better {', '.join(r['better']) or '-'}"
                if r["second"]:
                    pick += f", second {', '.join(r['second'])}"
            print(
                f"{n:3d} {r['state']:7s} {r['reason']:11s} {r['id']} ({r['palette']})"
                f"{repeat}{drawn}{pick}"
            )
    for line in repalette.use_table(pickers, picks):
        print(line)
    if args.next:
        planned = repalette.plan_next(listed["rows"], pickers, picks, n=args.next)
        print(f"next round ({len(planned)} scenes):")
        for r in planned:
            print(f"  {r['id']}: {', '.join(r['new'])}")
    return 0


def repalette_round(args: argparse.Namespace) -> int:
    """Draw the next re-palette round and write its picker (repalette.py)."""
    import json
    from pathlib import Path

    from fractal_wallpapers import repalette

    pickers, picks, finals, listed = _redo_inputs(args)
    fit_root = Path(args.fit_root)
    fit_root.mkdir(parents=True, exist_ok=True)
    saved = fit_root / "round.json"
    if saved.is_file():  # (a re-run draws what the first planned, never a new plan)
        held = json.loads(saved.read_text(encoding="utf-8"))
        if held.get("name") != args.name:
            print(
                f"{saved} plans {held.get('name')!r}, not {args.name!r}: "
                "a new round takes a new --fit-root"
            )
            return 2
        planned = held["scenes"]
        if not (picks / f"{args.name}.choices.json").is_file():
            # (a palette capped since the plan, by a picker saved while this round drew, is
            # swapped out: a capped palette is never drawn, 167)
            planned, swaps = repalette.replan_held(planned, pickers, picks)
            for sid, gone, now in swaps:
                print(f"  {sid}: {gone} is capped, drawn in {now} instead")
            if swaps:
                held = {"name": args.name, "scenes": planned}
                text = json.dumps(held, indent=1) + "\n"
                saved.write_text(text, encoding="utf-8", newline="\n")
    else:
        if (pickers / args.name / "manifest.json").is_file():
            print(f"{args.name} already has a picker: a new round takes a new name")
            return 2
        planned = repalette.plan_next(listed["rows"], pickers, picks, n=args.scenes)
        held = {"name": args.name, "scenes": planned}
        saved.write_text(json.dumps(held, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"{len(planned)} scenes, {sum(len(r['new']) for r in planned)} pairs", flush=True)
    if args.plan_only:
        return 0
    results = repalette.draw_round(
        planned, fit_root, args.workers, log=lambda line: print(line, flush=True)
    )
    names = {p[0]: p[1] for p in repalette.PALETTES}
    path = repalette.build_picker(args.name, planned, results, pickers / args.name, finals, names)
    failed = [r for r in results if r["status"] != "ok"]
    print(f"picker {path}: {len(results) - len(failed)} drawn, {len(failed)} failed")
    for r in failed:
        print(f"  {r['id']} in {r['map']}: {r.get('why')}")
    for line in repalette.use_table(pickers, picks):
        print(line)
    return 0


def target_slots(args: argparse.Namespace) -> int:
    """Print the target-palette pass's slot table, derived from its pickers and saved
    choices (target_ledger.py); `--next N` proposes the next round's pairs."""
    from pathlib import Path

    from fractal_wallpapers import style_levels, target_finals, target_ledger
    from fractal_wallpapers.paths import under

    pickers = Path(args.pickers) if args.pickers else under("pickers")
    picks = Path(args.picks) if args.picks else style_levels.control_picks()
    finals = Path(args.finals) if args.finals else target_finals.root()
    try:
        ledger = target_ledger.drawn(target_ledger.read(pickers, picks), finals)
        for line in target_ledger.table(ledger):
            print(line)
        if args.undrawn:
            left = target_ledger.undrawn(ledger)
            print(f"keeps with no master ({len(left)}):")
            for mode, target, picker, key in left:
                print(f"  {mode} in {target}: {picker} {key}")
        if args.next:
            passed: list[str] = []
            pairs = target_ledger.next_round(ledger, args.next, args.seed, passed)
            print(f"next round (seed {args.seed}):")
            for mode, target in pairs:
                print(f"  {mode} in {target}")
            for mode in passed:
                print(
                    f"  passed over: {mode}, no target left for it (each suited one shown, "
                    "or taken by the modes before it)"
                )
            print("never proposed, as unsuited:")
            for (mode, target), why in target_ledger.UNSUITED.items():
                print(f"  {mode} in {target}: {why}")
    except target_ledger.LedgerError as refusal:
        print(refusal)
        return 1
    return 0


def draw_finals(args: argparse.Namespace) -> int:
    """Draw the target-palette picks a manifest names as full-size masters, each logged
    beside it (target_finals.py)."""
    import datetime
    from pathlib import Path

    from fractal_wallpapers import target_finals

    until = None
    if args.until:
        try:
            text = args.until.replace(" ", "").lower()
            clock = datetime.datetime.strptime(text, "%I:%M%p").time()
        except ValueError:
            print(f"--until takes a 12-hour clock time today (11:40am); got '{args.until}'")
            return 1
        stamp = datetime.datetime.combine(datetime.date.today(), clock)
        if stamp <= datetime.datetime.now():
            print(f"--until {args.until} is already past")
            return 1
        until = stamp.timestamp()
    try:
        picks = target_finals.read_manifest(Path(args.manifest))
    except target_finals.FinalsError as refusal:
        print(refusal)
        return 1
    out = Path(args.out) if args.out else target_finals.root()
    outcomes = target_finals.run(
        picks,
        out,
        until,
        log=lambda line: print(line, flush=True),
        workers=args.workers,
        budget=args.budget_minutes * 60 or None,
    )
    counts = {s: sum(o["status"] == s for o in outcomes) for s in ("ok", "skipped", "failed")}
    print(f"drawn {counts['ok']}, skipped {counts['skipped']}, failed {counts['failed']}")
    return 1 if counts["failed"] else 0


def final_selection(args: argparse.Namespace) -> int:
    """Copy and draw Matt's final selection into one folder, each file's tier logged
    (final_selection.py)."""
    from collections import Counter
    from pathlib import Path

    from fractal_wallpapers import final_selection as fs
    from fractal_wallpapers import style_levels, target_finals
    from fractal_wallpapers.paths import under

    pickers = Path(args.pickers) if args.pickers else under("pickers")
    picks = Path(args.picks) if args.picks else style_levels.control_picks()
    finals = Path(args.finals) if args.finals else target_finals.root()
    out = Path(args.out) if args.out else fs.root()
    try:
        scenes, chosen, near, dist = fs.derive(finals, pickers, picks, out)
    except fs.SelectionError as refusal:
        print(refusal)
        return 1
    every = [o for s in scenes for o in s["options"]]
    print(f"{len(scenes)} accepted scenes, {len(every)} acceptable options")
    alike = sorted((d, a, b) for (a, b), d in dist.items() if a < b and d < fs.CLOSE)
    print(
        f"alike (rendered hues under {fs.CLOSE}): " + ", ".join(f"{a}~{b} {d}" for d, a, b in alike)
    )
    print("every pick:")
    for line in fs.spread(every, near):
        print(line)
    print("the selection:")
    for line in fs.spread(chosen, near):
        print(line)
    kinds = Counter((e["kind"], e["tier"]) for e in chosen)
    print("chosen: " + ", ".join(f"{k} {t} {n}" for (k, t), n in sorted(kinds.items())))
    for s, e in zip(scenes, chosen, strict=True):
        if len(s["options"]) > 1:
            others = ", ".join(f"{o['target']} ({o['tier']})" for o in s["options"])
            print(f"  {s['scene']}: chose {e['target']} of {others}; {e['why']}")
    if args.prune and not args.plan_only:
        for name in fs.prune(chosen, out):
            print(f"  pruned {name}")
    to_copy, to_draw = fs.plan(chosen, out)
    try:
        manifest = [fs.draw_row(e) for e in to_draw]
    except fs.SelectionError as refusal:
        print(refusal)
        return 1
    print(f"to copy {len(to_copy)}, to draw {len(to_draw)}", flush=True)
    for e in to_draw:
        print(f"  draw {fs.file_name(e)} ({e['kind']}, {e['tier']}, {e['selected_by']})")
    if args.plan_only:
        return 0
    alternates = [
        fs.alternate_row(o, finals)
        for s, e in zip(scenes, chosen, strict=True)
        for o in s["options"]
        if fs.file_name(o) != fs.file_name(e)
    ]
    print(f"{len(alternates)} alternates in {fs.write_alternates(alternates, out)}")
    for e in to_copy:
        fs.copy_original(e, finals, out)
    print(f"copied {len(to_copy)}", flush=True)
    failed = 0
    if manifest:
        outcomes = target_finals.run(
            manifest,
            out,
            log=lambda line: print(line, flush=True),
            workers=args.workers,
            budget=args.budget_minutes * 60 or None,
        )
        failed = sum(o["status"] == "failed" for o in outcomes)
    print(f"{fs.refresh(chosen, out)} log rows given the current tier, scene and why")
    for line in fs.summary(chosen, out):
        print(line)
    return 1 if failed else 0


def fit_target(args: argparse.Namespace) -> int:
    """Draw a mode in a target picture's colours through to scored drafts (palette_fit.py),
    or redraw chosen drafts from the folder's recipe."""
    from fractal_wallpapers import palette_fit, styles

    folder = resolve_output(args.out)
    if args.redraw:
        try:
            palette_fit.redraw(folder, args.redraw.split(","), args.stage)
        except (KeyError, FileNotFoundError) as refusal:
            print(refusal)
            return 1
        return 0
    if not args.mode or not args.target or args.seed is None:
        print("style fit needs MODE, TARGET and --seed (only --redraw needs neither)")
        return 1
    target = resolve_input(args.target)
    if not target.is_file():
        print(f"no target picture at {target}")
        return 1
    try:
        styles.load(args.mode)
        extra_sets = dict(styles.parse_sets(args.set))
        knobs = styles.parse_knobs(args.knob)
    except styles.StyleError as refusal:
        print(refusal)
        return 1
    try:
        recipe = palette_fit.run(
            folder,
            args.mode,
            target,
            count=args.drafts,
            seed=args.seed,
            avoid=[resolve_input(p) for p in args.avoid or []],
            map_kind=args.map,
            accents=not args.no_accents,
            tint=args.tint,
            chroma=args.chroma,
            calibrate=args.calibrate,
            gain=args.gain,
            extra_sets=extra_sets,
            knobs=knobs,
            highlights=not args.no_highlights,
            split=args.split,
            spirals=not args.allow_spirals,
            reaim=not args.no_reaim,
            bands={"auto": palette_fit.BAND_KINDS, "none": ()}.get(args.bands, (args.bands,)),
            cycle=args.cycle,
        )
    except (styles.StyleError, RuntimeError) as refusal:
        print(refusal)
        return 1
    print(f"uncorrected: {recipe['uncorrected']}")
    print(f"drafts: {recipe['scores']}")
    print(f"recipe, drafts and sheets in {tracked_name(folder)}")
    return 0


def reference_of(document: dict, named: str | None):
    """The picture `style tones --reference` names: a path; a palette entry of the mode
    (its `reference`); or a file name in the style's reference folder (style-refs/)."""
    from pathlib import Path

    from fractal_wallpapers import styles

    if not named:
        return styles.reference_path(document)
    path = resolve_input(named)
    if path.is_file() or len(Path(named).parts) > 1:
        return path
    row = next((r for r in styles.catalog_rows() if r["style"] == document["name"]), {})
    entry = next((e for e in row.get("palettes", []) if e["colormap"] == named), {})
    image = entry.get("reference") or named
    return styles.reference_path({"reference": {**document["reference"], "image": image}})


def file_name(text: str) -> str:
    """One picture's file name: a record's name may hold a separator or a character Windows
    refuses (a hand point named `a/b` once drew into a folder `00_a`); spaces, which
    colormap names hold, stay."""
    return "".join("_" if ch in '/\\:*?"<>|' else ch for ch in text)


#: `style render`'s size when neither the arguments nor a `--from-key` cell name one.
RENDER_RESOLUTION = (2560, 1600)
RENDER_SUPERSAMPLE = 2


def colormap_from(named: str | None):
    """`--colormap`'s map as `(name, folder)`: a library name reads from the library
    (`folder` None); a path (a `.json`, or anything with a folder in it) reads that file,
    named by its stem, so a scouting map is drawn without being written into
    `data/palettes/`. The engine reads `<folder>/<name>.json` and refuses a file whose
    `name` is not its stem, so that is asked here first."""
    from pathlib import Path

    from fractal_wallpapers import styles

    if not named or not (named.endswith(".json") or len(Path(named).parts) > 1):
        return named, None
    path = resolve_input(named)
    if not path.is_file():
        raise styles.StyleError(f"no colormap file at {path}")
    try:
        called = json.loads(path.read_text(encoding="utf-8")).get("name", path.stem)
    except (ValueError, AttributeError) as unreadable:
        raise styles.StyleError(f"the colormap file {path} is not a map: {unreadable}") from None
    if called != path.stem:
        raise styles.StyleError(
            f"the colormap file {path.name} names itself {called!r}: rename one"
        )
    return path.stem, path.parent


def render_inputs(args: argparse.Namespace, styles, style_picker, locations):
    """`(document, rows, written)` a render draws: a style and its location records, or a
    picker cell (`--from-key`: its drawn stack, entry values in, at its location)."""
    if not args.from_key:
        if not args.name:
            raise styles.StyleError("name the style to draw, or redraw a cell with --from-key")
        document = styles.load(args.name)
        # A map in the mode's palette set draws with the values tuned for it. A draft is
        # drawn as written, and so is any stack under a map read from a file, whose stops
        # are not the library entry's of that name.
        if not args.name.endswith(".json") and args.colormap_folder is None:
            document = styles.at_palette(document, args.colormap)
        # Inputs: read through the tiers, where an archived record is still readable.
        if args.location:
            source = resolve_input(args.location)
            rows = [locations.read_one(source, drawing=True)]
        else:
            source = resolve_input(args.manifest)
            rows = locations.read(source, drawing=True)
        # The records as written: what names a picture and what the render log keeps,
        # since the read above folds `maxiter` into the render and drops `name` and `note`.
        written = style_picker.records_as_written(source)
        return document, rows, written if len(written) == len(rows) else rows
    try:
        cell = style_picker.sidecar_row(args.from_key, resolve=resolve_input)
    except style_picker.PickerError as refusal:
        raise styles.StyleError(str(refusal)) from None
    if "style" not in cell:
        raise styles.StyleError(
            f"{args.from_key} is a named mode's tile ({cell.get('mode')}): `render` draws it"
        )
    try:
        document = styles.load(cell["style"])
    except styles.StyleError:
        if not cell.get("stack"):
            raise
        # A deleted mode's cell (112 sheeted them) still draws: its stack is all in the
        # row, only its knobs and provenance went with the file.
        document = {"name": cell["style"], "suggested_colormap": cell["colormap"]}
    if args.name and styles.load(args.name)["name"] != document["name"]:
        raise styles.StyleError(
            f"{args.from_key} was drawn in {cell['style']}, not {args.name}: name it, or none"
        )
    # The cell's stack as drawn (the entry's values in, knobs turned), never the file's.
    document = {**document, "style": cell.get("stack") or document["style"]}
    if not args.colormap and cell.get("colormap_file"):
        # Drawn from a map file: read it again from there, never the library's namesake.
        args.colormap, args.colormap_folder = colormap_from(cell["colormap_file"])
    args.colormap = args.colormap or cell["colormap"]
    args.resolution = args.resolution or cell["resolution"]
    args.supersample = args.supersample or cell["supersample"]
    row = locations.one_location(cell["location"], args.from_key, drawing=True)
    # The drawn stack has the record's projection laid in already (`styles.projected`),
    # and a knob turned after it: laid again it would undo that knob.
    row.pop("projection", None)
    return document, [row], [cell["location"]]


def render_style(args: argparse.Namespace) -> int:
    """Draw one location record, every row of a manifest, or a picker cell again, in a
    style."""
    from fractal_wallpapers import locations, style_picker, styles

    args.colormap, args.colormap_folder = colormap_from(args.colormap)
    changes = styles.parse_sets(args.set)
    try:
        document, rows, written = render_inputs(args, styles, style_picker, locations)
    except locations.LocationError as refusal:
        print(refusal)
        return 1
    folder = args.colormap_folder  # after a cell may have named its own map file
    styles.with_sets(document["style"], changes)  # refuses a bad pointer before any render
    knobs = styles.parse_knobs(args.knob)
    styles.with_knobs(document, knobs)  # refuses a bad knob before any render; spec_of turns them

    resolution = list(args.resolution or RENDER_RESOLUTION)
    supersample = args.supersample or RENDER_SUPERSAMPLE
    if args.draft:
        resolution, supersample = list(styles.DRAFT_RESOLUTION), styles.DRAFT_SUPERSAMPLE
    for row in rows:
        row["render"] = {**row["render"], "resolution": resolution, "supersample": supersample}
    colormap = args.colormap or document["suggested_colormap"]
    if args.location or args.from_key:
        targets = [resolve_output(args.out)]
        targets[0].parent.mkdir(parents=True, exist_ok=True)
    else:
        directory = resolve_output(args.out_dir)
        directory.mkdir(parents=True, exist_ok=True)
        targets = [
            directory
            / file_name(f"{index:02d}_{raw.get('name') or locations.name_of(row)}_{colormap}.png")
            for index, (row, raw) in enumerate(zip(rows, written, strict=True))
        ]

    for row, raw, output in zip(rows, written, targets, strict=True):
        spec = styles.spec_of(
            row, document, output, args.colormap, knobs, folder=folder, sets=changes
        )
        try:
            report = engine.render_report(spec)
        except RuntimeError as refusal:
            print(str(refusal).removeprefix("engine failed: "))
            return 1
        report.pop("style", None)
        print(json.dumps({"output": tracked_name(output), **report}, ensure_ascii=False))
        drawn = style_picker.log_row(
            output,
            raw,
            document["name"],
            colormap,
            resolution,
            supersample,
            spec["style"],
            name=raw.get("name") or locations.name_of(row),
            report=report,
            colormap_file=tracked_name(folder / f"{colormap}.json") if folder else None,
        )
        before = style_picker.read_log(output.parent).get(output.name)
        if before is not None and before.get("stack") != drawn["stack"]:
            # Two formulations at one seat and map share a picture name: the folder keeps
            # only the last, so each stack wants its own folder (README's step 6).
            print(
                f"REPLACED {output.name}: it was drawn by another stack; give each its own folder"
            )
        style_picker.append_log([drawn], output.parent)
    return 0


def sweep_styles(args: argparse.Namespace) -> int:
    """Draw every style small at its kept seats, knob ends and palette entries; check each."""
    import functools
    from collections import Counter

    from fractal_wallpapers import style_sweep, styles

    names = args.names or styles.names()
    for name in names:
        styles.load(name)  # a misspelt name refuses before anything is drawn
    out = resolve_output(args.out)
    rows = style_sweep.sweep(
        out,
        names,
        seats=args.seats,
        seed=args.seed,
        resolution=tuple(args.resolution),
        supersample=args.supersample,
        # Flushed: a sweep is backgrounded with its output to a log someone is reading.
        log=None if args.quiet else functools.partial(print, flush=True),
        from_gallery=args.gallery,
        tones=args.tones,
    )
    flagged = [row for row in rows if row["flags"]]
    for row in flagged:
        why = f"  {row['why']}" if row.get("why") else ""
        print(f"FLAG {row['style']}/{row['variant']}: {', '.join(row['flags'])}{why}")
    counts = Counter(flag for row in flagged for flag in row["flags"])
    summary = ", ".join(f"{count} {flag}" for flag, count in sorted(counts.items()))
    print(
        f"{len(rows)} pictures of {len(set(row['style'] for row in rows))} styles, "
        f"{len(flagged)} flagged ({summary or 'none'}); rows in {tracked_name(out)}/sweep.jsonl, "
        "contact sheets in sheets/"
    )
    return 1 if flagged else 0


#: Each `style` verb's handler, by the verb's name.
VERBS = {
    "list": list_styles,
    "show": show_style,
    "tones": check_tones,
    "match": match_colours,
    "fit": fit_target,
    "keep-rates": keep_rates,
    "keep-clashes": keep_clashes,
    "redo-list": redo_list,
    "repalette": repalette_round,
    "ledger": target_slots,
    "finals": draw_finals,
    "final-selection": final_selection,
    "keep": keep_style,
    "delete": delete_style,
    "scout": scout_style,
    "picker": build_picker,
    "knobs": list_knobs,
    "palettes": show_palettes,
    "gallery": build_gallery,
    "levels": level_picker,
    "wallpapers": wallpaper_picker,
    "refs": list_references,
    "sheet": contact_sheet,
    "bundle": style_wasm_command,
    "wasm-parity": style_wasm_command,
    "wasm-speed": style_wasm_command,
    "cost": style_wasm_command,
    "render": render_style,
    "sweep": sweep_styles,
}


def add_commands(subcommands) -> None:
    """Register this group's commands, in the order they ship in."""
    from fractal_wallpapers import palette_fit, style_sheet, style_sweep

    group = subcommands.add_parser(
        "style",
        help="the named layer stacks (data/styles/): render, scout, tone-check, pick, keep, "
        "publish and sweep-check them",
    )
    group.set_defaults(handler=style)
    verbs = group.add_subparsers(dest="what", required=True)
    verbs.add_parser("list", help="every style, its suggested colormap and what it is")
    show = verbs.add_parser("show", help="print one style file whole")
    show.add_argument("name", help="a style name `style list` prints, or a draft .json")
    tones = verbs.add_parser(
        "tones",
        help="hold rendered pictures' lightness against the style's reference picture",
    )
    tones.add_argument("name", help="a style name `style list` prints, or a draft .json")
    tones.add_argument(
        "pictures",
        nargs="*",
        help="rendered pictures to check (none: print the reference's own numbers)",
    )
    tones.add_argument(
        "--reference",
        help="the reference picture (default: the style file's, beside this checkout): a "
        "path, a file name in style-refs/, or one of the mode's palette entries, which "
        "reads the reference its catalog entry names (an entry against its own picture)",
    )
    match = verbs.add_parser(
        "match",
        help="score pictures' on-screen colours against a target picture "
        "(colour_match.py), or write a map drawn from it or corrected toward it",
    )
    match.add_argument("target", help="the target picture")
    match.add_argument("pictures", nargs="*", help="rendered pictures to score")
    match.add_argument(
        "--write-map",
        metavar="FOLDER",
        help="write a map into FOLDER instead of scoring: the target's colour at each "
        "lightness, or with --correct that map moved toward the target by the pictures",
    )
    match.add_argument("--correct", metavar="MAP", help="the map file the pictures were drawn in")
    match.add_argument("--name", help="the written map's name")
    match.add_argument(
        "--gain", type=float, default=0.6, help="how far one correction moves (default: 0.6)"
    )
    fit = verbs.add_parser(
        "fit",
        help="draw a mode in a target picture's colours through to scored drafts: plan "
        "unused locations, write the map, calibrate, draft, score, sheet (palette_fit.py)",
    )
    fit.add_argument("mode", nargs="?", help="a style name `style list` prints")
    fit.add_argument("target", nargs="?", help="the target picture")
    fit_places = fit.add_argument_group("the run and its places")
    fit_colours = fit.add_argument_group("the target's colours")
    fit_calibration = fit.add_argument_group("calibration")
    fit_stack = fit.add_argument_group("the mode's stack")
    fit_again = fit.add_argument_group("drawing kept places again")
    fit_places.add_argument("--out", required=True, help="the run's folder (plan, maps, drafts)")
    fit_places.add_argument(
        "--drafts", type=int, default=120, help="locations to draft (default 120)"
    )
    fit_places.add_argument("--seed", type=int, help="the plan's base seed (not for --redraw)")
    fit_places.add_argument(
        "--avoid",
        action="append",
        metavar="JSONL",
        help="locations never to reuse: any JSONL of locations or rows carrying one "
        "(another run's plan.jsonl, a renders.jsonl); repeatable",
    )
    fit_colours.add_argument(
        "--map",
        choices=("auto", "picture", "recolour"),
        default="auto",
        help="picture: the target's colour at each lightness (134's map); recolour: the "
        "mode's own map in the target's colours at each stop's lightness; auto (default): "
        "recolour, with tint_hues, when target and map both have two hues, else picture",
    )
    fit_colours.add_argument(
        "--no-accents", action="store_true", help="leave the stack's fixed rgb paints as they are"
    )
    fit_colours.add_argument(
        "--tint", type=float, help="/tone/tint (default 0.45; 0.7 for a target of two hues)"
    )
    fit_colours.add_argument(
        "--chroma",
        type=float,
        help="/tone/chroma with the target's own /tone/ramps (default 1.0 for a target of two "
        "hues, else none; 0: none)",
    )
    fit_colours.add_argument(
        "--no-highlights",
        action="store_true",
        help="leave the light end as the tone's median and p10 put it (default: /tone/p90 "
        "is the target's, so a mode's lights reach the target's)",
    )
    fit_colours.add_argument(
        "--split",
        choices=("auto", *palette_fit.SPLITS),
        default="auto",
        help="how a mode of one hue is drawn in a target's two (/tone/split): by the "
        "distance estimate (de: the far ground in the smaller hue; near: the set's near "
        "field in it), the smooth count, or lightness; auto (default): "
        f"{palette_fit.SPLIT_AUTO}",
    )
    fit_colours.add_argument(
        "--bands",
        choices=("auto", "none", *palette_fit.BAND_KINDS),
        default="auto",
        help="how a target of many colours (a neutral group, or over two hues) is laid in "
        "bands of /tone/split: auto (default) tries every way on calibration places and "
        "keeps the closest (palette_fit.band_trials), or the recipe without bands; none: "
        "no bands; or one way",
    )
    fit_colours.add_argument(
        "--cycle",
        action="store_true",
        help="the target's colours ride the escape bands (palette_fit.cycled): bands of "
        "the smooth count's rank, turn after turn through the target's colours, in place "
        "of --split and --bands (off by default; a target of two hues or more)",
    )
    fit_places.add_argument(
        "--allow-spirals",
        action="store_true",
        help="plan as item 137 did: only a record's seats over palette_fit.MAX_P_SPIRAL "
        "skipped (default: every seat weighed away from spirals, an unscored one read by "
        "the spiral probe)",
    )
    fit_calibration.add_argument(
        "--no-reaim",
        action="store_true",
        help="keep the target's median and p10 even when most calibration drafts miss its "
        "dark end (default: such a mode is drawn between its own tone and the target's, "
        "palette_fit.reaimed)",
    )
    fit_calibration.add_argument(
        "--calibrate", type=int, default=24, help="drafts the map correction reads (0: none)"
    )
    fit_calibration.add_argument("--gain", type=float, default=0.6, help="the correction's gain")
    fit_stack.add_argument(
        "--set", action="append", metavar="/POINTER=VALUE", help="extra stack sets"
    )
    fit_stack.add_argument(
        "--knob", action="append", metavar="NAME=VALUE", help="turn a public knob; repeatable"
    )
    fit_again.add_argument(
        "--redraw",
        metavar="IDS",
        help="redraw these plan ids (comma-separated, whole as in plan.jsonl: <folder>__NNN)",
    )
    fit_again.add_argument(
        "--stage", choices=("redraw", "final"), default="redraw", help="--redraw's stage"
    )

    scout = verbs.add_parser(
        "scout",
        help="draw a picker's candidate locations from the published galleries, never a "
        "spiral, stratified over partitions and seeded; filters say what structure a style "
        "needs",
    )
    scout.add_argument("--out", required=True, help="the location manifest to write (JSONL)")
    scout.add_argument("--n", type=int, default=40, help="how many to draw (default: 40)")
    scout.add_argument("--seed", type=int, default=0, help="the draw's seed (default: 0)")
    scout.add_argument(
        "--record",
        action="append",
        help="a published record, by name (final139_green) or stamp; repeatable, a seat in "
        "two counts once (default: tentative.DEFAULT's, final139_general)",
    )
    scout.add_argument(
        "--max-p-spiral",
        type=float,
        help="pass over a seat whose spiral probe reads above this, beside the `spiral` flag "
        "every row carries (the flag sits near 0.3)",
    )
    scout.add_argument(
        "--spiral",
        action="store_true",
        help="only seats the probe flagged a spiral, never otherwise: for a reference that "
        "is itself a spiral zoom (README's step 4)",
    )
    scout.add_argument(
        "--partition",
        action="append",
        help="only this gallery partition (mandelbrot, julia:multibrot3, ...); repeatable",
    )
    scout.add_argument(
        "--kind",
        action="append",
        choices=["julia", "plane"],
        help="dynamical plane (julia and phoenix seats) or parameter plane",
    )
    scout.add_argument("--degree", action="append", type=int, help="only this degree; repeatable")
    scout.add_argument(
        "--mode", action="append", help="only seats seated in this named mode; repeatable"
    )
    scout.add_argument(
        "--max-ink",
        type=float,
        help="probe each drawn seat (a 320x200 render, about a second) and keep it when a "
        "hair of light at the set paints at most this share of the frame: 0.03 is thin "
        "dendrites, 0.10 is what a distance glow draws without flooding (README)",
    )
    scout.add_argument(
        "--min-ink",
        type=float,
        help="keep a probed seat only when its ink is at least this: for a look that wants "
        "the set dense (dark structure on a light ground)",
    )
    scout.add_argument(
        "--thinnest",
        action="store_true",
        help="probe a batch (--probe-limit) and keep the --n thinnest, thinnest first: for a "
        "style that needs thin sets, which the galleries hold few of",
    )
    scout.add_argument(
        "--probe-limit",
        type=int,
        help="seats a measured draw probes at most (default: ten per seat asked for; under "
        "--points, every point in the file)",
    )
    scout.add_argument(
        "--points",
        metavar="FILE",
        help="measure these hand-placed or atlas location records (JSONL) instead of a "
        "gallery, in the file's order (the gallery filters and --seed do not apply): only for "
        "a style that needs a structure the galleries lack; needs --max-ink, --min-ink, "
        "--thinnest or --measure",
    )
    scout.add_argument(
        "--measure",
        action="store_true",
        help="with --points: probe every point and write each, in the file's order, with its "
        "ink, keeping none back (--n and the ink filters do not apply)",
    )
    scout.add_argument("--quiet", action="store_true", help="do not print each probe")

    picker = verbs.add_parser(
        "picker",
        help="build a picker from a plan of rendered pictures: JPEGs, a manifest whose rows "
        "default to nothing selected, and the renders sidecar `style keep` reads",
    )
    picker.add_argument("plan", help="the plan JSON (style_picker.py's docstring has its shape)")
    picker.add_argument(
        "--out",
        help="the picker folder (default: artifacts/pickers/<plan name>/)",
    )

    rates = verbs.add_parser(
        "keep-rates",
        help="a blind picker's keep rate by source, row and spiral band, from its saved "
        "choices and the file mapping keys to sources (picker_sources.py)",
    )
    rates.add_argument("choices", help="the picker's saved <name>.choices.json")
    rates.add_argument("sources", help="the sources file mapping each key to its sources")

    clash = verbs.add_parser(
        "keep-clashes",
        help="rows of a picker's saved choices keeping two keys of one group (one palette, "
        "say), from the file giving each key its group (picker_sources.py)",
    )
    clash.add_argument("choices", help="the picker's saved <name>.choices.json")
    clash.add_argument("sources", help="the sources file giving each key its group")

    def redo_sources(parser) -> None:
        parser.add_argument("--pickers", help="the pickers folder (default: artifacts/pickers/)")
        parser.add_argument(
            "--picks",
            help="the saved choices folder (default: fractals-control/picks/ beside this checkout)",
        )
        parser.add_argument(
            "--finals",
            help="the target-palette masters' folder (default: fractal-drive-sync/"
            "target-palette-finals/ beside this checkout)",
        )

    redo = verbs.add_parser(
        "redo-list",
        help="the re-palette pass's redo list (over-picked, over-cap and unkept masters) "
        "with its counts and each scene's state, derived from the favourites picker's "
        "saved choices and the redo pickers (repalette.py)",
    )
    redo_sources(redo)
    redo.add_argument(
        "--brief", action="store_true", help="print the counts line and palette use alone"
    )
    redo.add_argument(
        "--next", type=int, default=0, metavar="N", help="also plan a round of N scenes"
    )

    again = verbs.add_parser(
        "repalette",
        help="draw the redo list's next pending scenes, each in new palettes through the "
        "target-palette fit at its own location, and write the round's picker "
        "(repalette.py)",
    )
    again.add_argument("name", help="the round's picker name (repalette_r<N>)")
    again.add_argument(
        "--fit-root",
        required=True,
        help="the round's fit folders (one per scene and palette); a re-run on one draws "
        "its held plan, a palette capped since swapped out until the round's picker is saved",
    )
    again.add_argument("--scenes", type=int, default=20, help="scenes the round takes")
    again.add_argument(
        "--workers",
        type=int,
        default=None,
        help="pairs drawn at once, one engine each (default and most: the render pool's three)",
    )
    again.add_argument("--plan-only", action="store_true", help="write the round's plan and stop")
    redo_sources(again)

    ledger = verbs.add_parser(
        "ledger",
        help="the target-palette pass's mode x target slots (filled, tried, pending), "
        "derived from the target_palette_* pickers and their saved choices "
        "(target_ledger.py)",
    )
    ledger.add_argument("--pickers", help="the pickers folder (default: artifacts/pickers/)")
    ledger.add_argument(
        "--picks",
        help="the saved choices folder (default: fractals-control/picks/ beside this checkout)",
    )
    ledger.add_argument(
        "--next", type=int, default=0, metavar="N", help="also propose N pairs for a round"
    )
    ledger.add_argument("--seed", type=int, default=0, help="breaks --next's ties")
    ledger.add_argument(
        "--finals",
        help="the target-palette masters' folder a drawn slot is read from (default: "
        "fractal-drive-sync/target-palette-finals/ beside this checkout)",
    )
    ledger.add_argument(
        "--undrawn", action="store_true", help="also list every kept pick with no master"
    )

    selection = verbs.add_parser(
        "final-selection",
        help="Matt's final selection (favourites keeps and re-palette picks, each with its "
        "tier) at 2560x1440 in fractal-drive-sync/final-selection/: masters already at their "
        "spp copied, the rest drawn from their fit folders (final_selection.py)",
    )
    redo_sources(selection)
    selection.add_argument(
        "--out",
        help="the selection's folder (default: fractal-drive-sync/final-selection/ beside "
        "this checkout)",
    )
    selection.add_argument(
        "--budget-minutes",
        type=float,
        default=20.0,
        help="the wall clock a drawn file should take (default 20, as style finals)",
    )
    selection.add_argument(
        "--workers",
        type=int,
        help="engines at once (default and most: the render pool's three); 2 when another "
        "item shares the box",
    )
    selection.add_argument(
        "--plan-only",
        action="store_true",
        help="print the choice per scene and what a run would copy and draw, then stop",
    )
    selection.add_argument(
        "--prune",
        action="store_true",
        help="drop each logged file no longer chosen (png, map folder, log row) before "
        "drawing; without it they are listed",
    )

    finals = verbs.add_parser(
        "finals",
        help="draw target-palette picks as 2560x1440 masters from their fit folders' "
        "recipes, at the most samples up to ss3 a probe says fit the budget, each logged in "
        "the folder's renders.jsonl (target_finals.py)",
    )
    finals.add_argument(
        "manifest",
        help='JSONL, a row per pick: {"picker", "key", "mode", "target", "folder", "id"} '
        "(optional estimate_seconds, supersample); picks already logged are skipped",
    )
    finals.add_argument(
        "--out",
        help="the masters' folder (default: fractal-drive-sync/target-palette-finals/ "
        "beside this checkout)",
    )
    finals.add_argument(
        "--budget-minutes",
        type=float,
        default=20.0,
        help="the wall clock a master should take (default 20, Matt's): each pick's probe "
        "picks the highest supersample up to ss3 whose estimate fits (10%% over allowed, "
        "target_finals.SLACK); 0 draws ss3 unprobed",
    )
    finals.add_argument(
        "--until",
        help="a local 12-hour clock time (11:40am): a pick whose estimate would end past "
        "it is not started, and one running is killed at it",
    )
    finals.add_argument(
        "--workers",
        type=int,
        help="engines at once (default and most: the render pool's three); 1 or 2 when "
        "another item shares the box, since the pool cannot shrink once running",
    )

    keep = verbs.add_parser(
        "keep",
        help="record a style picker's keeps (data/styles/<name>.keeps.json) and copy their "
        "pictures to fractal-drive-sync/style-keeps/<name>/; re-running merges",
    )
    keep.add_argument("name", nargs="?", help="the style the picker was for")
    keep.add_argument("choices", nargs="?", help="the picker's saved <picker>.choices.json")
    keep.add_argument(
        "--manifest",
        help="the picker manifest (default: the one the choices file names)",
    )
    keep.add_argument(
        "--renders",
        help="the renders sidecar, one row per option key (default: renders.jsonl beside "
        "the manifest)",
    )
    keep.add_argument(
        "--as",
        dest="as_map",
        metavar="MAP",
        help="file the kept tiles (one reading, drawn in one map) under MAP, a copy of that "
        "map admitted to the library if new: the reading becomes an entry of its own, its "
        "values read off its drawn stack (data/styles/PALETTES.md); re-filed under a "
        "second copy, the first copy's emptied entry and map go",
    )
    keep.add_argument(
        "--mode-as",
        metavar="MODE",
        help="file the kept tiles (the style's keys, as picked) under MODE instead, for a "
        "reading that becomes a mode of its own (its style file written first): each stack "
        "renamed to "
        "MODE, into MODE's keeps record, palette set and folder, no renders sidecar rewritten",
    )
    keep.add_argument(
        "--batch",
        metavar="FILE",
        help="one keep per row of FILE (JSONL: {name, choices, as, mode_as, keys, manifest, "
        "renders}, `keys` keeping only those of the picked keys), in order, in place of "
        "NAME and CHOICES: every --as copy shares one ledger tally (~20 s each alone)",
    )

    delete = verbs.add_parser(
        "delete",
        help="delete a mode (data/styles/PALETTES.md, **Deleting a mode**): its style file, "
        "keeps file and catalog row, and each map no surviving mode uses",
    )
    delete.add_argument("name", help="a mode `style list` prints (an alias is refused)")
    delete.add_argument(
        "--dry-run",
        action="store_true",
        help="print what would go and what would stay, writing nothing",
    )

    knobs = verbs.add_parser(
        "knobs", help="a style's public knobs: default, range, and what each one turns"
    )
    knobs.add_argument("name", help="a style name `style list` prints, or a draft .json")

    palettes = verbs.add_parser(
        "palettes",
        help="a mode's palette set (catalog.json): each kept map, its score, keeps and tuned "
        "values, the default first",
    )
    palettes.add_argument("name", help="a mode, or a style name merged into one")
    palettes.add_argument(
        "--sync",
        action="store_true",
        help="first lay every keep's map into the set (after step 10 writes a new row)",
    )

    gallery = verbs.add_parser(
        "gallery",
        help="rebuild the custom-modes page (index.html and its downscaled images) from "
        "data/styles/catalog.json, the keeps and the references",
    )
    gallery.add_argument(
        "--out",
        help="the page's folder (default: fractal-drive-sync/custom-modes/ beside this checkout)",
    )

    levels = verbs.add_parser(
        "levels",
        help="the level picker (style_levels.py): every published mode on a card of its "
        "accepted showcase pictures, labelled Great, Good or Okay, then ordered in each level",
    )
    levels.add_argument(
        "action",
        choices=("build", "serve", "read", "land"),
        help="build: the cards and thumbnails; serve: the page on 127.0.0.1, Save writing the "
        "choices file; read: a saved round as level and rank per mode; land: that round "
        "written onto data/styles/catalog.json's published rows",
    )
    levels.add_argument(
        "--out",
        help="the picker folder (default: artifacts/pickers/custom_levels_r1/)",
    )
    levels.add_argument("--port", type=int, default=0, help="serve: the port (default: a free one)")
    levels.add_argument(
        "--picks",
        help="serve: the folder Save writes <picker>.choices.json into; read: the folder it "
        "is read from (default, both: fractals-control/picks/ beside this checkout)",
    )
    levels.add_argument(
        "--no-open", action="store_true", help="serve: print the URL, opening no browser"
    )

    wallpapers = verbs.add_parser(
        "wallpapers",
        help="the wallpaper picker (style_wallpapers.py): each mode's full-screen finals "
        "from fractal-drive-sync/wallpapers-custom/, kept or not",
    )
    wallpapers.add_argument(
        "action",
        choices=("build", "serve", "read", "keep"),
        help="build: the cards and thumbnails; serve: the page on 127.0.0.1, Save writing the "
        "choices file; read: a saved round as the kept finals per mode; keep: move a saved "
        "round's kept finals into fractal-drive-sync/final-wallpapers/ and rebuild its cards",
    )
    wallpapers.add_argument(
        "--round",
        help="the round (default: the newest, style_wallpapers.ROUNDS' last; an older one "
        "by its name, <name>_r<N>)",
    )
    wallpapers.add_argument(
        "--out",
        help="the picker folder (default: artifacts/pickers/<round>/)",
    )
    wallpapers.add_argument(
        "--finals",
        help="build, keep: the finals' folder, one subfolder per mode (default: "
        "fractal-drive-sync/wallpapers-custom/ beside this checkout)",
    )
    wallpapers.add_argument(
        "--port", type=int, default=0, help="serve: the port (default: a free one)"
    )
    wallpapers.add_argument(
        "--picks",
        help="serve: the folder Save writes <picker>.choices.json into; read: the folder it "
        "is read from (default, both: fractals-control/picks/ beside this checkout)",
    )
    wallpapers.add_argument(
        "--no-open", action="store_true", help="serve: print the URL, opening no browser"
    )

    refs = verbs.add_parser(
        "refs",
        help="each reference file the catalog's rows name (`references`) and the modes "
        "naming it; --unused lists a triage's yes rows no row names",
    )
    refs.add_argument(
        "--unused",
        metavar="CHOICES",
        help="a triage picker's saved choices (wallpaper_triage.choices.json): print its "
        "`yes` rows that no catalog row names, so no one matches names by hand",
    )
    refs.add_argument(
        "--sheet",
        metavar="DIR",
        help="with --unused, also write those references into DIR as contact sheets "
        "(unused-01.jpg, ...: thirty thumbnails each, its file name under each) and "
        "unused.txt, so the triage is read as pictures",
    )

    bundle = verbs.add_parser(
        "bundle",
        help="write the published modes (stacks, knobs, shown keeps) and their colormaps as "
        "the one JSON file a page draws them from",
    )
    bundle.add_argument(
        "--out", help="the bundle (default: artifacts/style-wasm/bundle.json on the hot root)"
    )
    parity = verbs.add_parser(
        "wasm-parity",
        help="draw every keep the catalog shows for a published mode natively and as "
        "WebAssembly under Node, and compare the bytes",
    )
    parity.add_argument(
        "names",
        nargs="*",
        help="only these styles (default: every published mode, and every unpublished "
        "style with a post stage or a stir; a named unpublished style is drawn whatever "
        "its stack): one style after a change to it, the whole run after an engine or "
        "module change",
    )
    parity.add_argument(
        "--workers",
        type=int,
        default=PARITY_WORKERS,
        help=f"Node threads drawing the module's pictures (default: {PARITY_WORKERS})",
    )
    parity.add_argument(
        "--resolution",
        nargs=2,
        type=int,
        metavar=("W", "H"),
        default=None,
        help="output size in pixels (default: {} {}; {} {} with --recolour)".format(
            *PARITY_RESOLUTION, *RECOLOUR_RESOLUTION
        ),
    )
    parity.add_argument(
        "--recolour",
        action="store_true",
        help="hold the page's palette switch instead, module against module: each published "
        "mode's default entry measured and recoloured to each other kept entry, tiled, "
        "against a plain frame of that entry",
    )
    parity.add_argument(
        "--member",
        action="append",
        metavar="NAME",
        help="also every published mode whose public knob writes this stack member: the "
        "owed check after an edit to a name list both engines read (`INTEGER_MEMBERS`), "
        "not the whole run; repeatable",
    )
    parity.add_argument(
        "--new-only",
        action="store_true",
        help="draw only the jobs new or changed since the --out folder's last run (no row in "
        "its parity.jsonl, or the row's drawn_sha256 differs or is missing) and carry the "
        "rest of its rows forward: enough after data edits (keeps, shown keeps, stacks); an "
        "engine or module change still owes the whole run. Names and --member restrict the "
        "run first, then this filters it",
    )
    parity.add_argument(
        "--supersample",
        type=int,
        default=PARITY_SUPERSAMPLE,
        help=f"samples per output pixel, per axis (default: {PARITY_SUPERSAMPLE})",
    )
    parity.add_argument(
        "--out", help="the pictures and parity.jsonl (default: artifacts/style-wasm/wasm-parity)"
    )
    speed = verbs.add_parser(
        "wasm-speed",
        help="time one 1280x800 ss2 frame per published mode as WebAssembly, one thread",
    )
    speed.add_argument(
        "--out", help="the pictures and speed.jsonl (default: artifacts/style-wasm/wasm-speed)"
    )
    cost = verbs.add_parser(
        "cost",
        help="the explorer's cost: one 1280x800 ss2 frame as WebAssembly on one thread, at "
        "each named style's deepest kept seat, against the 5-minute bar",
    )
    cost.add_argument("names", nargs="+", help="the styles to time")
    where = cost.add_mutually_exclusive_group()
    where.add_argument("--seat", help="a kept seat's name instead of the deepest")
    where.add_argument(
        "--location",
        help="one location record to read at instead (a round-one style has no kept seat)",
    )
    cost.add_argument(
        "--shrink",
        type=int,
        default=1,
        help="draw at 1/N of each side and scale the time by N squared: for a mode already "
        "known to be over the bar (default 1, the whole frame)",
    )
    cost.add_argument(
        "--give-up",
        type=float,
        default=None,
        metavar="SECONDS",
        help="abandon a frame still drawing after this many seconds and read it as over "
        "(e.g. 600: an over-bar mode reads as over in minutes; default: draw every frame)",
    )
    cost.add_argument(
        "--workers",
        type=int,
        default=1,
        help="Node threads, one style each (default 1; at most 3, the render pool's count)",
    )
    cost.add_argument(
        "--out", help="the pictures and cost.jsonl (default: artifacts/style-wasm/cost)"
    )

    sheet = verbs.add_parser(
        "sheet",
        help="lay finished pictures out as one labelled contact sheet (each tile "
        "<folder>/<name>), for looking at a round's drafts at once",
    )
    sheet.add_argument("out", help="the sheet to write (.png, or .jpg)")
    sheet.add_argument(
        "sources",
        nargs="+",
        help="folders (their pictures by name), pictures, or .txt manifests of one picture "
        "path per line, relative to the manifest's folder; in the order given (a relative "
        "argument is the repository's, not the shell's working directory)",
    )
    sheet.add_argument(
        "--columns",
        "--cols",
        type=int,
        default=style_sheet.COLUMNS,
        help=f"tiles per row (default: {style_sheet.COLUMNS}; a manifest "
        "render's variants-by-seats grid wants one column per variant)",
    )
    sheet.add_argument(
        "--tile-width",
        type=int,
        default=style_sheet.TILE_WIDTH,
        help=f"each tile's width in pixels (default: {style_sheet.TILE_WIDTH})",
    )
    sheet.add_argument(
        "--crop",
        nargs=4,
        type=int,
        metavar=("X", "Y", "W", "H"),
        help="a box in each picture's own pixels, taken before scaling (a detail at full size)",
    )
    sheet.add_argument("--no-labels", action="store_true", help="tiles without their names")

    render = verbs.add_parser(
        "render",
        help="draw a location record, or each row of a manifest, in a style with any colormap",
    )
    render.add_argument(
        "name",
        nargs="?",
        help="a style name `style list` prints, or a draft .json (with --from-key: none, or "
        "the cell's own style)",
    )
    where = render.add_mutually_exclusive_group(required=True)
    where.add_argument(
        "--location",
        metavar="FILE",
        help="one location record: the {family, viewport, maxiter} object `render` reads",
    )
    where.add_argument(
        "--manifest",
        metavar="FILE",
        help="a JSONL of location records, one picture per row, into --out-dir",
    )
    where.add_argument(
        "--from-key",
        metavar="PICKER/KEY",
        help="redraw one picker cell into --out: its renders sidecar row's stack as drawn "
        "(entry values in), location, map and size, each overridable (--colormap, --knob, "
        "--set, --resolution, --supersample, --draft); PICKER is a name under "
        "artifacts/pickers/ or a folder",
    )
    render.add_argument(
        "--colormap",
        help="any colormap `palettes list` prints (default: the style's suggested one); a map "
        "in the mode's palette set draws with the values tuned for it. A path (a .json) "
        "reads that map file instead, named by its stem, the stack drawn as it is",
    )
    render.add_argument(
        "--knob",
        action="append",
        metavar="NAME=VALUE",
        help="turn one of the style's public knobs (its file's `public` block; `style knobs` "
        "lists them) inside its range; repeatable",
    )
    render.add_argument(
        "--set",
        action="append",
        metavar="/POINTER=VALUE",
        help="write one stack member before drawing, a knob pointer (`*` steps match every "
        "member; a missing last member is added) and a JSON value or plain text, e.g. "
        "/layers/*/channel/transform=log; repeatable, applied over the record's projection "
        "and before --knob (Git Bash rewrites a leading /: set MSYS_NO_PATHCONV=1)",
    )
    render.add_argument(
        "--resolution",
        nargs=2,
        type=int,
        metavar=("W", "H"),
        default=None,
        help="output size in pixels (default: {} {}, or a --from-key cell's)".format(
            *RENDER_RESOLUTION
        ),
    )
    render.add_argument(
        "--supersample",
        type=int,
        default=None,
        help=f"samples per output pixel, per axis (default: {RENDER_SUPERSAMPLE}, or a "
        "--from-key cell's)",
    )
    render.add_argument(
        "--draft",
        action="store_true",
        help="draw at the draft size whose tones are the full size's (1280x800 ss2), in "
        "place of --resolution and --supersample",
    )
    render.add_argument(
        "--out",
        default="artifacts/style.png",
        help="the picture, for --location or --from-key (default: artifacts/style.png)",
    )
    render.add_argument(
        "--out-dir",
        default="artifacts/styles",
        help="where a --manifest run's pictures go (default: artifacts/styles)",
    )

    sweep = verbs.add_parser(
        "sweep",
        help="the style checker: draw every style small at its kept seats, each public knob "
        "at both ends and each palette entry, and flag refusals, flat, washed or black "
        "frames, dead knobs, palette entries drawing the default, and slow renders",
    )
    sweep.add_argument("names", nargs="*", help="styles to sweep (default: every style)")
    sweep.add_argument("--out", required=True, help="the folder for pictures, rows and sheets")
    sweep.add_argument(
        "--seats",
        type=int,
        default=style_sweep.SEATS,
        help=f"kept seats drawn per style (default: {style_sweep.SEATS})",
    )
    sweep.add_argument(
        "--seed", type=int, default=0, help="the gallery draw's seed, for styles with no keeps"
    )
    sweep.add_argument(
        "--gallery",
        action="store_true",
        help="draw every style at --seats seeded gallery seats instead of its keeps: places "
        "it was never tuned on (vary --seed for more)",
    )
    sweep.add_argument(
        "--tones",
        action="store_true",
        help="hold each seat and palette entry to its reference's tone band (`style tones`); "
        "flagged only at 1280 wide or more, so pair it with --resolution 1280 800 "
        "--supersample 2",
    )
    sweep.add_argument(
        "--resolution",
        nargs=2,
        type=int,
        metavar=("W", "H"),
        default=list(style_sweep.RESOLUTION),
        help="picture size (default: {} {})".format(*style_sweep.RESOLUTION),
    )
    sweep.add_argument(
        "--supersample",
        type=int,
        default=style_sweep.SUPERSAMPLE,
        help=f"samples per pixel, per axis (default: {style_sweep.SUPERSAMPLE})",
    )
    sweep.add_argument("--quiet", action="store_true", help="print only the flags and summary")
