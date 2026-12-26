"""`ghosts`: the ghost variants experiment (`ghost_variants.py`)."""

from __future__ import annotations

import argparse
import json
import os

from fractal_wallpapers.cli.common import resolve_output

#: Threads each engine pass takes unless the environment already says.
GHOST_THREADS = 6


def ghosts(args: argparse.Namespace) -> int:
    """Run one step of the experiment: the bases' screen, a run, or the picker.
    A name the experiment does not know prints as one line."""
    from fractal_wallpapers import ghost_variants as gv

    try:
        return ghosts_step(args, gv)
    except gv.GhostsError as refusal:
        print(refusal)
        return 1


def ghosts_step(args: argparse.Namespace, gv) -> int:
    from fractal_wallpapers import engine

    os.environ.setdefault(engine.THREADS_ENV, str(GHOST_THREADS))
    log = lambda line: print(line, flush=True)  # noqa: E731
    if args.what == "screen":
        rows = gv.screen(resolve_output(args.out), args.base or None, log=log)
        print(f"{len(rows)} bases in {resolve_output(args.out) / gv.SCREENED}")
    elif args.what == "run":
        folder = resolve_output(args.out)
        rows = gv.run(args.base or None, folder, final=args.final, styles=args.style, log=log)
        print(f"{len(rows)} pictures in {folder / gv.RECORD}")
    else:
        folder = resolve_output(args.folder)
        keys = None
        if args.keys:
            keys = [
                line.strip()
                for line in resolve_output(args.keys).read_text(encoding="utf-8").splitlines()
                if line.strip() and not line.startswith("#")
            ]
        document = gv.manifest(folder, args.name, args.title, args.intro, keys)
        path = folder / "manifest.json"
        path.write_text(json.dumps(document, indent=1) + "\n", encoding="utf-8", newline="\n")
        print(f"{len(document['rows'])} rows in {path}")
    return 0


def add_commands(subcommands) -> None:
    """Register this group's commands, in the order they ship in."""
    group = subcommands.add_parser(
        "ghosts",
        help="ghost variants: a Julia base with nearby-c copies drawn in its empty ground",
        description=(
            "An art experiment: a tight-falloff Julia base, crisp and opaque where it has "
            "detail, with the same Julia at a few nearby c drawn only in its flat ground, "
            "behind it. `ghost_variants.py`'s docstring is the whole design."
        ),
    )
    verbs = group.add_subparsers(dest="what", required=True)
    screening = verbs.add_parser("screen", help="read every gallery Julia's base small")
    screening.add_argument(
        "--base", action="append", help="screen only this base (repeatable; default: every one)"
    )
    screening.add_argument("--out", required=True, help="the folder the screen goes in")
    running = verbs.add_parser("run", help="search each base's ghosts and draw them")
    running.add_argument(
        "--base",
        action="append",
        help="`seed` or g_<gallery key> (repeatable; default: the seed and `GALLERY_BASES`)",
    )
    running.add_argument(
        "--style", action="append", help="draw only this style (repeatable; default: every one)"
    )
    running.add_argument("--final", action="store_true", help="draw at the final size")
    running.add_argument("--out", required=True, help="the folder pictures and record go in")
    picking = verbs.add_parser("picker", help="write a picker manifest over a folder's record")
    picking.add_argument("folder", help="the folder holding the pictures and their record")
    picking.add_argument("--name", required=True, help="the picker's name (a slug)")
    picking.add_argument("--keys", help="a text file, one picture key per line (default: all)")
    picking.add_argument("--title", default="Ghost variants", help="its title")
    picking.add_argument("--intro", default="", help="text above the rows")
    group.set_defaults(handler=ghosts)
