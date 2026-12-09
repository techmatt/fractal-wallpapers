# Palette sets

**A custom render mode is a stack plus a palette set.** Each entry of a row's `palettes`
is a map with its tuned values, keeps and score: `{colormap, was,
reference, values, keeps, score}` (`style_palettes.py` has the shape). The first entry
is the default: the mode's own map, no values; the mode's score is its
best entry's. A value is a knob-style pointer and what is written there; it must name a
member the stack writes (an entry drops at most one layer, `MOST_DROPPED`, as its `opacity` at 0, a `light` without
one set neutral: `ambient` 1, the rest 0). An entry's map is read at fixed slots of the
stack, and screen-blended layers wash towards the map's top, so its albedo goes well
past the reference's saturation. `style render <mode> --colormap <map>` applies them.

**Only picked palettes are saved**: `palettes add --mode` puts a map in a set for a
round, unkept, and `style keep` lays each kept tile's map in; an entry no tile kept
leaves the set, and its map the library by `fractal-wallpapers palettes remove <map>`
(refused while a kept palette or a live style draws in it). A kept map is renamed by
**`palettes rename <old> <new>`**, never by hand. A style merged into a mode still resolves under its old
name (`styles.alias_of`), to its entry or the mode's default.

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
draws what it drew (`style_palettes.apply` before and after proves it). **A round-one
re-tune of the default is an entry, not a moved default**: `style keep <mode> <choices>
--as <map>` files one kept reading under `<map>`, a copy of the map it was drawn in
(admitted as `palettes add` would), its values read off its drawn stack; move the default
only once Matt keeps it over the old reading (106 moved teal's early and pinned eleven
entries; 108 kept both, `soft_veils_teal_echoes`). 111's try-again read "over" as: kept in
the default's map where the old tile sat beside it and was kept at no cell (scaled_folds'
`lift_more`). A reading differing in structure (a channel's `transform`) is no entry: Matt
made 111's log readings modes of their own, whose keeps `style keep <mode> <choices>
--mode-as <new>` files once the new style file exists; 129 merged them back (Matt,
2026-11-28: a `_log` variant merges into its base, keeping every keep and Example): the
base takes the keeps and entries' keeps, and the Examples its stack cannot draw join
`UNREACHED_SHOWN`, the old name an alias.
Re-filed under a second copy, a keep leaves the first copy's entry empty, so it goes, and
the copy with it (kept if still shown or grouped beyond itself). Several readings of one
picker are one `style keep --batch <rows.jsonl>` (`{name, choices, as, mode_as, keys}` a
row): one ledger tally for every copy, not ~20 s each.

**The lever rule: a shown keep is one the published stack draws.** The site opens an
Example as the keep's entry plus the knob settings read off it; a keep showing a member
no entry or knob reaches opens at the defaults instead (089's marbled_pour, 090's
veil_shards). The fast lane's `style_catalog.check_reached` refuses one the moment `show`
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

**Deleting a mode** (092, 107): its style file, keeps file and catalog row; each map in its
set that nothing else uses (another row's entry or `public.palette`, a style file's
`suggested_colormap`, a remaining keep's render) goes with its `data/palettes/<map>.json`
and its rows in `carriers.jsonl` (the method header's `maps`, `carriers` and `uncarried`
recounted), `groups.jsonl` (its `admitted` row; no group id moves) and
`palette_family_shares.csv`: `palettes remove <map>` does this map half once the mode's
files are gone, refusing a map the grouping's cut placed or another map joined.
Its kept pictures stay in `fractal-drive-sync/style-keeps/<mode>/`; a test or doc naming
the mode is repointed. The deleted mode's shown keeps leave the parity run with it.
`style delete <mode>` (`--dry-run` first) runs this recipe and lists what still names it.

`style gallery` rebuilds `fractal-drive-sync/custom-modes/`, one card per mode; `style
bundle` (the website's `custom-modes.json`) carries each published mode's kept entries.
**Re-drawing a shown keep** under a changed default is a one-row picker
(`style_keeps.py`'s docstring has the steps).

**A mode in a target picture's colours** (134's trial, bronze_packing in Coral Flame) is a
palette entry like any other once picked: a map plus values. The map swap alone moves
little, since a stack's lights and blends make its own tans and browns; the recipe is
four levers, each measured by `style match <target> <renders…>` (`colour_match.py`'s
score, lower is closer; a picture against itself about 1): `style match <target>
--write-map <dir>` draws the map from the target's colour at each lightness; the values
set `/tone/median` and `/tone/p10` to the target's (`style match` prints them) and
`/tone/tint` (`STACK.md`), and one `--correct <map> --write-map <dir> <drafts…>` pass
moves the map by what drafts drawn in it show. An entry's values write only members the
stack has, so a mode taking a tinted entry first gains `"tint": 0.0` in its `tone` (a
tint of 0 draws as none). Draft at 640x360 ss2 over many locations (2 to 5 seconds a
draft), score, then choose by eye: the tint and the picks are a person's.

**`style fit <mode> <target> --out <dir> --seed N`** (`palette_fit.py`) runs all of it,
through to scored drafts best-first on contact sheets, for any mode and target (135: four
pairs). It plans unused locations (`--avoid` any JSONL of them), and adds two levers:
every fixed `{"rgb": …}` paint moves to the target's colour at its own lightness, and a
target of two hues (blue and orange) drawn by a mode whose map has two (teal and orange)
gets that map recoloured hue for hue, with `tint_hues` (`STACK.md`). A target of two hues
also brings its own ramps and the chroma pass (`/tone/ramps`, `/tone/chroma` 1.0, tint
0.7; `--chroma` and `--tint` override), and every draft is scored per hue group (share,
lightness, chroma at each lightness: `colour_match.group_scores`): one whose hue reads
under 0.8 of the target's chroma is `DULL` and sheets last (136: 135's Cobalt row read
0.45 to 0.68, every other 135 row 0.89 or more). `--redraw IDS` draws picks larger from the folder's recipe.
Two levers of item 137 are set from the target alone. **The light end**: `/tone/p90` is
the target's (`--no-highlights` leaves it off), and every draft is scored for both ends
(`colour_match.ends`: its share of pixels as light as the target's 90th percentile, and
as dark as its 10th, over the target's 10%); a draft under 0.5 on either is captioned
`NO LIGHT` or `NO DARK` and sheets after the passing ones. **A one-hue mode in a two-hue
target** gets `/tone/split` (`--split`, default `de`): the far ground, by the distance
estimate's rank, in the smaller hue at the target's share, the set's structure in the
larger, and the tint at 0.9. `near` puts the set's near field in the smaller hue instead;
`lightness` blotches a smooth mode's ground, and a stripe or bubble channel splits into
stripes or speckle (137's trial on soft_veils and bronze_packing); `near` on soft_veils
loses its blue at 1280 ss2, the lace's near field too fine to hold a colour. The light
end only lifts, so it is on for every target: of 135's five fits, Orchid's soft_veils
(already lighter than its target) draws as before and the other four move to the
target's light end, their colour distance equal or lower. Spirals are limited, not
purged (Matt, 2026-12-08): every seat is weighed away from them (138), one read over 0.05
kept at a chance falling to a quarter at 0.2, and spiral-dominated seats (`p_spiral` over
0.2) fill at most a quarter of a plan (`SPIRAL_CAP`); a seat no record scores (one nudged
off a keep) is read by the probe off its neutral render, so each plan row carries its
`p_spiral`. The place's reading
misses some spirals a mode draws (copper_webs' four at 0.03 to 0.11), so the probe also
reads each draft itself: one well over its mode's own median (`palette_fit.spiral_cut`;
stirred_ink's curls read 0.4 to 0.9 everywhere) is captioned `SPIRAL` and sheets after
its kind; picks are still checked by eye, a row's 8 holding at most two spirals, good
ones (`--allow-spirals` plans as 137 did, passing over every seat over 0.2). Two default rules of item 138 read the calibration
drafts. **A dark-ground mode** whose drafts mostly miss the target's dark end (its void
is its median, so the target's median lifts the void itself) is re-aimed toward its own
tone, the step bisected on two 12-draft calibrations to where the dark end reads 1
(`--no-reaim` keeps the target's): light_shafts, flame_wisp_amber and _frost,
feather_plumes and veil_star in 138's sweep. The step is interpolated linearly on a
steep curve, so it can overshoot (light_shafts: aimed at 1, its 64 drafts read 2.5).
In Cobalt Furnace (144) it lost the mid blue and the orange (30, 31 of 36 drafts);
`--no-reaim` kept both but lost the near-black (28), the near-white missing either way.
In a one-hue target (Midnight Cobalt in 143, Orchid Furnace in 145) light_shafts draws
flat two-tone lace with no beams, re-aimed or not (Orchid: 1 of 71 drafts passed): skip
the pair. feather_plumes re-aimed in Coral Flame (145) drew 6 of its 16 best drafts as
plain veil with no set; `--no-reaim` scored better (mean 18.4 against 22.8), most drafts still
short of a red or gold (the best two only of the dark end). A split or banded target already has chroma 1.0
and tint 0.9, so `--chroma 1 --tint 0.9` redraws the same drafts.
**A hue left short** by a two-hue mode's
recoloured map in over a third of drafts brings the split as for a one-hue mode (lace_holes in
Cobalt Furnace: blue short in 41 of 64, none of 32 split). `--avoid` the
locations earlier rounds *showed* and the accepted wallpapers, not every earlier draft:
by 137 the published records held about 150 seats no earlier draft had used. A near
twin is the same place (`palette_fit.same_place`: one family, within 200 widths and
0.002, widths within 8x; 139's four frost_stipple tiles were neighbour minibrots), and a
whole Julia set is one family across `c` within 2% of the frame's width.
The gates read drafts at 640x360 ss2 (item 143): at ss1 they were optimistic, a thin
accent or an end the 1280 ss2 redraw averaged away (138: light_shafts NO LIGHT on 4 picks).
What stays a person's: the picks (colour scores barely rank composition) and a knob the
mode's look leans on that a brighter ground washes out (soft_veils' `veils` and `wisps`,
raised for Orchid Furnace with `--knob`). At ss2 a pair of 28 to 48 drafts (8 to 12
calibrating, 6- to 8-place probes) took 3 to 22 minutes in item 143 on 3 to 6 threads;
feather_plumes, pour_cells and flame_wisp_spark ran slowest.
The plan draws on every published seat, degree 6 included (30 of 720 drafts in item
139): a picker shown for keeps leaves `multibrot6` and `julia:multibrot6` drafts out
(`supply.partitions.NEVER_LABELLED`), since its choices become training data.
`style fit --redraw IDS` reads only the folder's `recipe.json`, `plan.jsonl` and `maps/`,
so those three are what to keep to redraw a pick later; the redraw is exact.

**A target of many colours** (item 142: neutrals, three or more hues, a small accent)
is read as `colour_match.colour_groups`: a neutral group (chroma under 12, at 8% of the
picture or more), hue groups split while their halves lie 45 degrees apart at 2% each,
and a hue holding a dull and a vivid colour split by chroma (commons' tans and saturated
gold). Each group gets its own ramp (`group_ramps`: beyond its own lightness the
target's dominant colour there, and never more vivid than the target at a lightness),
and the frame is cut into bands of one field, a group's ramp per band at its share
(`/tone/split`'s `bands`, `STACK.md`). Which way is `style fit`'s call, made on 12
calibration places per way beside the recipe without bands (`band_trials`, `--bands`):
the distance estimate's rank with the darkest group nearest the set (`de_dark`) or the
lightest (`de_light`), with the largest group as the far ground (`de_share`), or the
toned lightness (`lightness`); the lowest colour distance wins, two points added per
target colour missing. A score that only averages misses a 3% accent, so every draft
also reads the target's eight colours (`colour_reads`): one of 2% or more drawn under a
quarter of its share with under 1% of pixels within 10 of it is missing, captioned by
hex, and a draft missing 8% of the target or more (`MISSING_SHARE`, item 143 on Matt's
142 verdicts) sheets after the passing ones. The first five
targets have no neutral group and at most two hues: they never reach any of this.
A vivid group (a chroma split's vivid half) ramps at its own 75th chroma percentile,
uncapped (`VIVID_QUANTILE`): at its median, shadalu's 4% dark gold (chroma 51 in a group
of median 39) was missing from every draft of 240.

**`style ledger`** (`target_ledger.py`) prints the pass's mode x target slots, filled,
tried or pending, derived from the `target_palette_*` pickers and their saved choices
(Matt's exceptions in `NOT_KEEPS` and `REPLACES`); `--next N --seed S` proposes a round.

**`style keep-rates <choices> <sources>`** (`picker_sources.py`) reads a blind picker that
compares ways of choosing: its saved choices and a separate file naming each key's sources
and spiral band, it prints the keep rate (kept/shown) by source and row, by spiral band and
row, and by source and band. A tile two sources chose counts once for each.
