"""`variants`: the epsilon variant composites experiment (`variant_composites.py`)."""

from __future__ import annotations

import argparse
import json
import os

from fractal_wallpapers.cli.common import resolve_output

#: Threads each engine pass takes unless the environment already says.
THREADS = 6


def variants(args: argparse.Namespace) -> int:
    """Run one step of the experiment: the small matrix, the finals, or the picker."""
    from fractal_wallpapers import engine
    from fractal_wallpapers import variant_composites as vc

    os.environ.setdefault(engine.THREADS_ENV, str(THREADS))
    if args.what == "matrix":
        rows = vc.matrix(args.location or None, resolve_output(args.out), axes=args.axis)
        print(f"{len(rows)} composites in {resolve_output(args.out) / vc.RECORD}")
    elif args.what == "finals":
        keys = [
            line.strip()
            for line in resolve_output(args.keys).read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.startswith("#")
        ]
        rows = vc.finals(keys, resolve_output(args.source), resolve_output(args.out))
        print(f"{len(rows)} finals in {resolve_output(args.out) / vc.RECORD}")
    else:
        folder = resolve_output(args.folder)
        document = vc.manifest(folder, args.name, args.title, args.intro)
        path = folder / "manifest.json"
        path.write_text(json.dumps(document, indent=1) + "\n", encoding="utf-8", newline="\n")
        print(f"{len(document['rows'])} rows in {path}")
    return 0


def add_commands(subcommands) -> None:
    """Register this group's commands, in the order they ship in."""
    group = subcommands.add_parser(
        "variants",
        help="epsilon variant composites: one frame drawn along a parameter axis, composited",
        description=(
            "An art experiment: a final-selection location drawn five times with one "
            "parameter nudged, the five composited by one operator in one mode. "
            "`variant_composites.py`'s docstring is the whole design."
        ),
    )
    verbs = group.add_subparsers(dest="what", required=True)
    small = verbs.add_parser("matrix", help="tune each axis and draw every pairing small")
    small.add_argument(
        "--location",
        action="append",
        help="a location of `variant_composites.LOCATIONS` (repeatable; default: DEFAULT)",
    )
    small.add_argument(
        "--axis", action="append", help="draw only this axis (repeatable; default: every one)"
    )
    small.add_argument("--out", required=True, help="the folder pictures and record go in")
    final = verbs.add_parser("finals", help="redraw chosen matrix keys at the final size")
    final.add_argument("--keys", required=True, help="a text file, one matrix key per line")
    final.add_argument("--source", required=True, help="the matrix folder the keys are in")
    final.add_argument("--out", required=True, help="the folder the finals and record go in")
    picking = verbs.add_parser("picker", help="write a picker manifest over a folder's record")
    picking.add_argument("folder", help="the folder holding the pictures and their record")
    picking.add_argument("--name", required=True, help="the picker's name (a slug)")
    picking.add_argument("--title", default="Epsilon variant composites", help="its title")
    picking.add_argument("--intro", default="", help="text above the rows")
    group.set_defaults(handler=variants)
