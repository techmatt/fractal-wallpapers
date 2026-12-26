# Palette sets

**A custom render mode is a stack plus a palette set.** Each entry of a row's `palettes`
is a map with its tuned values, keeps and score: `{colormap, was,
reference, values, keeps, score}` (`style_palettes.py` has the shape). The first entry
is the default: the mode's own map, no values; the mode's score is its
best entry's. A value is a knob-style pointer and what is written there; it must name a
member the stack writes (an entry drops at most one layer, `MOST_DROPPED`, as its `opacity`
at 0, a `light` without one set neutral: `ambient` 1, the rest 0). An entry's map is read at
fixed slots of the stack, and screen-blended layers wash towards the map's top, so its albedo
goes well past the reference's saturation. `style render <mode> --colormap <map>` applies them.

**Only picked palettes are saved**: `palettes add --mode` puts a map in a set for a
round, unkept, and `style keep` lays each kept tile's map in; an entry no tile kept
leaves the set, and its map the library by `fractal-wallpapers palettes remove <map>`
(refused while a kept palette or a live style draws in it). A kept map is renamed by
**`palettes rename <old> <new>`**, never by hand. A style merged into a mode still resolves
under its old name (`styles.alias_of`), to its entry or the mode's default.

**A round-two lever or map that becomes the default** is a hand edit: `style keep` only
appends keeps, and writes `values` only for an entry new to the set, never re-reads an
existing entry's. Write the new default into the style file *before* `style keep`, so new
entries' values are read against it; a new default map is the stack taking that entry's
values, the entry moved first with none, the old map an entry with the old values, and
`suggested_colormap` and the row's `public.palette` renamed (`style_catalog.check` holds
`public.palette` to the set's first entry; only `tests/test_style_catalog.py` holds
`suggested_colormap`, for a published row). An existing entry taking a lever's values is
written by hand. **Moving the stack's own constants** moves every entry that leaves those
members to the stack: write each other entry the old value of every member moved, so it
draws what it drew (`style_palettes.apply` before and after proves it).
`style knobs <name> --check` then holds the knobs to every entry and shown keep.

**A round-one re-tune of the default is an entry, not a moved default**: `style keep <mode>
<choices> --as <map>` files one kept reading under `<map>`, a copy of the map it was drawn in
(admitted as `palettes add` would), its values read off its drawn stack; move the default
only once Matt keeps it over the old reading: kept in the default's map where the old tile
sat beside it and was kept at no cell. Re-filed under a second copy, a keep leaves the first
copy's entry empty, so it goes, and the copy with it (kept if still shown or grouped beyond
itself). Several readings of one picker are one `style keep --batch <rows.jsonl>` (`{name,
choices, as, mode_as, keys}` a row): one ledger tally for every copy, not ~20 s each.

**A reading differing in structure** (a channel's `transform`) is no entry: `style keep
<mode> <choices> --mode-as <new>` files its keeps as a mode of its own once the new style
file exists. A `_log` variant instead merges into its base (`docs/rulings.md`): the base takes
its keeps and entries' keeps, the old name becomes an alias, and the Examples the base's stack
cannot draw join `UNREACHED_SHOWN`.

**The lever rule: a shown keep is one the published stack draws.** The site opens an
Example as the keep's entry plus the knob settings read off it; a keep showing a member
no entry or knob reaches opens at the defaults instead. The fast lane's
`style_catalog.check_reached` refuses one the moment `show`
names it: move the stack to the kept reading (as above) or show another keep;
`style_catalog.UNREACHED_SHOWN` (the website's `UNREACHED`) lists the accepted ones. Both
stacks are compared as read: a layer's `blend` and `opacity`, and a post stage's
`opacity`, filled at their defaults where left out, and a layer the entry sets at
`opacity` 0 dropped when the keep was drawn without it (`style_catalog.unreached`).

**Merging a style into a mode** (its kept stack is the mode's up to values): rename its
map to the entry's name, write the entry with `was` the old style name and `values` from
`style_palettes.values_between(mode stack, kept stack)`, add the old name to the row's
`aliases` and its references to the row's; move its keeps (records, stacks and pictures)
into the mode's, then delete its style file, keeps file and catalog row.

**Deleting a mode** is `style delete <mode>` (`--dry-run` first), which also lists what still
names it: its style file, keeps file and catalog row go, and each map in its
set that nothing else uses (another row's entry or `public.palette`, a style file's
`suggested_colormap`, a remaining keep's render) goes with its `data/palettes/<map>.json`
and its rows in `carriers.jsonl` (the method header's `maps`, `carriers` and `uncarried`
recounted), `groups.jsonl` (its `admitted` row; no group id moves) and
`palette_family_shares.csv`. `palettes remove <map>` does this map half once the mode's
files are gone, refusing a map the grouping's cut placed or another map joined.
A test or doc naming the mode is repointed; its shown keeps leave the parity run with it.

`style bundle` (the website's `custom-modes.json`) carries each published mode's kept
entries. **Re-drawing a shown keep** under a changed default is a one-row picker
(`style_keeps.py`'s docstring has the steps).

**A mode in a target picture's colours** is a palette entry like any other once picked: a
map plus values. The map swap alone moves little, since a stack's lights and blends make
their own tans and browns; the recipe is four levers, each measured by `style match <target>
<renders…>` (`colour_match.py`'s score, lower is closer; a picture against itself about 1):

- `style match <target> --write-map <dir>` draws the map from the target's colour at each
  lightness;
- the values set `/tone/median` and `/tone/p10` to the target's (`style match` prints them);
- and `/tone/tint` (`STACK.md`);
- one `--correct <map> --write-map <dir> <drafts…>` pass moves the map by what drafts drawn
  in it show.

An entry's values write only members the stack has, so a mode taking a tinted entry first
gains `"tint": 0.0` in its `tone` (a tint of 0 draws as none). Draft at 640x360 ss2 over many
locations (2 to 5 seconds a draft), score, then choose by eye: the tint and the picks are a
person's.

**`style fit <mode> <target> --out <dir> --seed N`** (`palette_fit.py`) runs all of it,
through to scored drafts best-first on contact sheets, for any mode and target. It plans
unused locations: `--avoid` (any JSONL of them) the places earlier rounds *showed* and the
accepted wallpapers, not every earlier draft. A near twin is the same place
(`palette_places.same_place`: one family, within 200 widths and 0.002, widths within 8x), and
a whole Julia set is one family across `c` within 2% of the frame's width. It adds:

- **Paints**: every fixed `{"rgb": …}` moves to the target's colour at its own lightness.
- **Two hues in both**: a two-hue target (blue and orange) in a mode whose map has two gets
  that map recoloured hue for hue, with `tint_hues` (`STACK.md`), its own ramps and the
  chroma pass (`/tone/ramps`, `/tone/chroma` 1.0, tint 0.7; `--chroma` and `--tint`
  override). A hue left short in over a third of drafts brings the split below.
- **A one-hue mode in a two-hue target** gets `/tone/split` (`--split`, default `de`): the far
  ground, by the distance estimate's rank, in the smaller hue at the target's share, the
  set's structure in the larger, the tint at 0.9 and chroma 1.0 (so `--chroma 1 --tint 0.9`
  redraws the same drafts). `near` puts the near field in the smaller hue instead, and loses it
  at 1280 ss2 on lace too fine to hold a colour (soft_veils); `lightness` blotches a smooth
  mode's ground, and a stripe or bubble channel splits into stripes or speckle.
- **The light end**: `/tone/p90` is the target's (`--no-highlights` leaves it off). It only
  lifts, so it is on for every target.
- **The re-aim**: a dark-ground mode whose drafts mostly miss the target's dark end (its void
  is its median, so the target's median lifts the void itself) is re-aimed toward its own
  tone, the step bisected on two 12-draft calibrations to where the dark end reads 1. It can
  overshoot, and cost a two-hue target its mid hues (light_shafts in Cobalt Furnace) or a
  mode its set (feather_plumes in Coral Flame): `--no-reaim` keeps the target's tone, at the
  risk of its near-black.

**What each draft is held to**, at 640x360 ss2 (ss1 read optimistic); a miss is captioned and
sheets after the passing ones:

- `DULL`: a hue under 0.8 of the target's chroma (`colour_match.group_scores`).
- `NO LIGHT`, `NO DARK`: under 0.5 of the target's share of pixels at its 90th or 10th
  lightness percentile (`colour_match.ends`).

A draft that reads well over its mode's own median for spirals (`palette_spirals.spiral_cut`)
is captioned `SPIRAL` and sheets after the others of its kind, but still counts as passing.

**Spirals are limited, not purged** (`docs/rulings.md`): every seat is weighed away from
them, one read over 0.05 kept at a chance falling to a quarter at 0.2, and spiral-dominated
seats (`p_spiral` over 0.2) fill at most a quarter of a plan (`SPIRAL_CAP`); a seat no record
scores is read by the probe off its neutral render, so each plan row carries its `p_spiral`.
The place's reading misses some spirals a mode draws, hence the draft's own. Picks are still
checked by eye, a row's 8 holding at most two spirals, good ones. `--allow-spirals` drops the
weighing and passes over every seat over 0.2.

**What stays a person's**: the picks (colour scores barely rank composition) and a knob the
mode's look leans on that a brighter ground washes out (soft_veils' `veils` and `wisps`,
raised for Orchid Furnace with `--knob`). light_shafts in a one-hue target draws flat
two-tone lace with no beams, re-aimed or not: skip it (`target_ledger.UNSUITED`). A pair of
28 to 48 drafts takes 3 to 22 minutes on 3 to 6 threads; feather_plumes, pour_cells and
flame_wisp_spark run slowest. The plan draws on every published seat, degree 6 included: a
picker shown for keeps leaves `multibrot6` and `julia:multibrot6` drafts out
(`supply.partitions.NEVER_LABELLED`), since its choices become training data.

**`style fit --redraw IDS`** draws picks larger, exactly, reading only the folder's
`recipe.json`, `plan.jsonl` and `maps/`: those three are what to keep. `recipe.json` holds the
run's seed; a `drafts.jsonl` row says whether the draft is `passing` and a `spiral`. Whether
two palettes look alike is read on rendered frames (`final_selection.palette_looks`), never on
the target pictures, which misjudge it.

**A target of many colours** (neutrals, three or more hues, a small accent)
is read as `colour_match.colour_groups`: a neutral group (chroma under 12, at 8% of the
picture or more), hue groups split while their halves lie 45 degrees apart at 2% each,
and a hue holding a dull and a vivid colour split by chroma. Each group gets its own ramp
(`group_ramps`: beyond its own lightness the target's dominant colour there, and never more
vivid than the target at a lightness; a vivid half ramps at its own 75th chroma percentile,
uncapped, `VIVID_QUANTILE`, or a small accent goes missing), and the frame is cut into bands of
one field, a group's ramp per band at its share (`/tone/split`'s `bands`, `STACK.md`).
`style fit` picks the way on 12 calibration places each, beside the recipe without bands
(`band_trials`, `--bands`): the distance estimate's rank with the darkest group nearest the
set (`de_dark`) or the lightest (`de_light`), with the largest group as the far ground
(`de_share`), or the toned lightness (`lightness`); the lowest colour distance wins, two
points added per target colour missing. A score that only averages misses a 3% accent, so
every draft also reads the target's eight colours (`colour_reads`): one of 2% or more drawn
under a quarter of its share with under 1% of pixels within 10 of it is missing, captioned by
hex, and a draft missing 8% of the target or more (`MISSING_SHARE`) sheets after the
passing ones.

**`style ledger`** (`target_ledger.py`) prints each mode x target slot, filled, tried or
pending, from the `target_palette_*` pickers and their saved choices
(Matt's exceptions in `NOT_KEEPS` and `REPLACES`); `--next N --seed S` proposes a round.

**`style keep-rates <choices> <sources>`** (`picker_sources.py`) reads a blind picker that
compares ways of choosing: its saved choices and a separate file naming each key's sources
and spiral band (in the building item's `out/keep/<item>/`, main checkout). It prints the keep
rate (kept/shown) by source and row, by spiral band and row, and by source and band. A tile
two sources chose counts once for each. `--exact` tests whether a gap between sources is more
than chance.
