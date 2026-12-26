# Standing rulings

Matt's rulings for this repository that outlive the item they were made in. An executor
reads this beside `CLAUDE.md`; changing one is his call. Each keeps the wording it was
given in, with its date and the item it came from.

## Styles and custom modes

- **The fractal feel is the goal of every style** (2026-11-05/06): a render should promise
  more detail if you zoomed in, and read as the fractal's own structure. Large shapes
  never occlude the finer scales into a finite set of objects (018's blades); a few
  frame-filling lines with no tie to the set fail even when they match the reference
  (032's wisps).
- **A custom mode is a stack plus a palette set** (2026-11-07, 038): styles whose stacks
  match up to palette and numeric values are one mode, each palette carrying its tuned
  values; only palettes with a kept tile are saved; a new reference whose stack fits an
  existing mode becomes a palette entry (`palettes add --mode`).
- **Styles may post-process** (Matt, 2026-11-19): image-space passes with neighbour reads
  are allowed as a separate post stage (layers stay per-sample); post-processed modes go
  to Mandelnaut too, with explorer extensions as needed, never wallpaper-only.
- Lighting is a style layer only, never a catalog mode; the mode catalog and `de` stay
  unlit (Matt, 2026-11-04).
- Custom modes never use deep zoom (Matt, 2026-11-05).
- Custom modes reach the browser as this pipeline's own style compositor compiled to
  WebAssembly, checked for parity against the keeps; a GPU shader is a later speed-up only
  (2026-11-05).
- **The stroke trap keeps its `steps` cap** (Matt, 2026-11-20; 061-063's audit).
- **The post stage's explorer side waits** until a post-stage look leaves lab (Matt,
  2026-11-20; 061-063's audit).
- **An additive engine member owes its own style's parity** (Matt, 2026-11-21; 066's
  audit, message 2525): an item that adds an engine member no other stack sets owes
  `identity` (0 differ) plus `style wasm-parity <name>` for its own style, not the whole
  run.
- **Style files keep their written form** (Matt, 2026-11-27; 111's parked P2): the seven
  hand-wrapped style files (`style_catalog.write`'s docstring names them) keep their
  compact hand form, never a canonical dump. Explorer cost stays in a style's notes; the
  catalog gets no `cost` field.
- ~~New modes enter the lab tier~~ (2026-11-19), superseded when 129 landed the levels:
  **a newly published mode goes at the bottom of Okay until a level round places it**
  (Matt, 2026-11-29; 129's default, confirmed).
- **Custom levels replace the Custom / Custom (lab) tiers** (Matt, 2026-11-28; 124): every
  published mode is **Custom**, in one of three levels, **Great**, **Good** or **Okay**. On
  the site they show as the sub-groups "Custom: Great", "Custom: Good" and "Custom: Okay",
  in that order. Each mode's position within its level is set by Matt (the level picker,
  `style levels build|serve|read|land`: `style_levels.py`'s docstring). Landed by 129.
- **Every mode shows whatever knobs an artist would plausibly want** (Matt, 2026-11-28;
  124), so former lab modes get public knobs too: landed by 129, three to five each.
- **A `_log` variant merges into its base mode** (Matt, 2026-11-28; 129), keeping every
  keep and Example, even where the merged mode can't redraw some of them
  (`style_catalog.UNREACHED_SHOWN`). The merged `_log` readings stay shown images: no
  engine enum knob is added to reach them (Matt, 2026-11-29).
- **A round-one style gets a catalog row at once** (Matt, 2026-11-19; 059's audit):
  `style_catalog.check` accepts an unscored row with no status, so its references stop
  reading as untried in `style refs --unused`.
- **A round-one picker holds about twenty tiles** (Matt, 2026-11-19; 059's audit):
  formulations at one seat and the best four at a second, plus locations.

## Palettes and tone

- The tone pass measures the block-averaged picture, not the samples (Matt, 2026-11-04;
  012). `style tones` reads pictures at 640 wide in sRGB.
- `groups.jsonl` admits new maps incrementally (nearest group within the cut, else a new
  group; no existing id moves), never a full re-cut (2026-11-04; 012).

## Target palettes

Matt's rulings for drawing a mode in a target picture's colours (`style fit`;
`data/styles/PALETTES.md`), 2026-12-07, item 137:

- The match is on the rendered frame's colors, not the colormap. Proportions may drift if
  every target color is represented; no hues that aren't in the target; each hue as vivid
  as the target's; brightness near the target's, unless the mode stops reading as itself.
- Locations never repeat, across candidates, rounds or the accepted wallpapers; diversity
  of family, composition and scale is a goal.
- Render modes and the engine may change or grow. Anything new is opt-in and off by
  default, so everything existing draws as before; nothing needs to ship.
- Trial maps and stacks stay working files until Matt says otherwise.
- **Spirals are limited, not purged** (message 5637, clarified 2026-12-08, item 142):
  spirals are not objectively bad; the goal is diversity in the final wallpaper set across
  every measure. Limit the share of spiral-dominated frames (classic pure ones are
  generally less interesting, with exceptions: at most 1 or 2 a row, and good ones) and
  don't purge them; the gallery records' `p_spiral` may help, checked by eye.
- **Fewer spirals, in `style fit` itself** (amendment 5640, 2026-12-07, item 138; capped,
  not purged, since 142): the location sampling is weighted away from spiral-dominated
  frames, locations with no `p_spiral` covered too, and caps their share of a plan rather
  than dropping them. Small spirals as detail inside a larger composition are fine.
- **Repalette picks** (Matt, 2026-12-12, item 166's parked P1): `original` alone keeps the
  original past the 5-per-palette cap (the 3 new ones were much worse); `original` plus a
  new palette keeps the original as better and the new one as an okay second (a tier); a
  new palette alone is the better one. `style redo-list` and any finals manifest read
  repalette picks this way (`repalette.read_pick`), and a scene with a saved pick is never
  redone. **A palette stops being drawn once its "better" picks reach the cap of 5**;
  okay-seconds don't count (Matt, 2026-12-12, 166's message 7198: the pass exists to avoid
  over-used colors, so a capped palette makes room for the rest).

## Checks and docs

- **No wording or prose checks** (Matt, 2026-11-13; removed by 051): checks cover
  structure and data only, and none is to be added back. A prose pass runs only when a
  prompt asks for one.
- **15 KB (15,000 bytes) is the standing bar for the style docs** (Matt, 2026-11-19;
  059's audit): the post stage and the stir leave `STACK.md` for `data/styles/POST.md`;
  `style sweep` leaves `README.md` for `data/styles/CHECKS.md` (064). `FORMATS.md` is
  exempt (Matt, 2026-11-19; 060): the bar is for the style docs, and it stays whole at
  about 16.5 KB, its bytes being field names `tests/test_formats.py` requires. No split.
  `CLAUDE.md` is exempt as `FORMATS.md` is (Matt, 2026-11-20; 064's audit): the bar is
  15,000 bytes for the style docs alone.
- `CLAUDE.md` cleanup picks standing (2026-11-04): the build-era section stays until
  publication, and the lane rules stay in `CLAUDE.md`.
- **No copy of an item's report goes to Drive** (Matt, 2026-12-26; replaces 059's audit
  ruling of 2026-11-19 to keep one): conductor keeps the original, and its "Report written
  to <path>" last line stands. A memory note that still asks for the copy is out of date.

## The website and zoom videos

- A website item never commits into this repo; an engine change the website needs is its
  own item here.
- Zoom videos use non-flowing colouring (fixed escape-count → colour); `knee` mapping is
  the default; final zoom renders raise the iteration cap.
