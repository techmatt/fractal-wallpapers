# Checking the library

`style sweep --out <dir>` is the checker after an engine or stack change: every style
small at its keeps, each public knob at both ends and each palette entry, flagged per
`style_sweep.FLAGS`, a contact sheet per style; it exits 1 on any flag. Read the sheets
too: the flag is a symptom. What hunts found is
`docs/qa-findings.md`. A `slow` flag is a timing: re-run it on an idle box. To tell a new
flag from an old one, sweep also through the engine built from the commit before (a
worktree's `cargo build`, `FRACTAL_ENGINE=<worktree>/engine/target/release/fractal-engine`
set for the run: `engine.ENGINE_ENV`) and compare bytes.

A sweep's seats are distinct places: a keep at a place an earlier keep took (a later
round's lever at its seat) is passed over for the next. Knob ends are drawn at the first
seat (since 107 a showcase cell); a knob whose ends match there is drawn again at the
other seats (`<knob>_<end>_seat<n>`), and `dead_knob` stays only when it moves nowhere.

**The page's palette switch**: `style wasm-parity --recolour [names]` measures each published
mode's default entry at its first shown place, recolours it to every other kept entry and
tiles it, against a plain module frame of that entry (96x60 ss2, module only: 67 switches
in 32 s on three workers, quiet box, 085). Each switch reads `identical`, or
`refused` where the entry moves what the frame gathered (a stir's `steps`, a trap's
`largest`, a layer switched on from opacity 0), which the page meets by measuring afresh;
anything else exits 1. A mode with a post stage is drawn whole and never recoloured.

**Explorer cost** is the module's time for one frame. **`style cost <name>...`** reads it
as the bar is set: the published stack and map at each style's deepest kept seat (highest
`maxiter`, ties to the keep record's first; `--seat <name>` for another kept seat), one 1280x800 ss2 frame as WebAssembly on one thread,
printed against Matt's 5-minute bar (`style_wasm.COST_BAR_SECONDS`), rows in `cost.jsonl`.
`--workers 3` reads three styles at once (the render pool's count, never more); read it
idle, as every time here. A round-one mode has no kept seat and no shown one: give it
one with `--location <record>`. A mode already known to be over (a whole frame held a
worker 20+ minutes in 080) reads with `--shrink 4`: a quarter of each side, the time
scaled by 16, the row's `read_seconds` what it took; so does one clearly over (a seat at
`maxiter` 10k or more): never a whole frame first; `--give-up 600` abandons a frame
still drawing after ten minutes and reads it over. And Node reads count against the
three-worker pool as engines do. What drives cost is interior share times `maxiter`
(096: ~100 s native at a 28%-interior seat at 11,946, 7-40 s elsewhere), so wasm ranks
do not predict a native plan. Deepest is not always dearest: dew_bloom
takes 21 s at its own deepest seat and about 260 s at `POST_SEAT`, whose interior runs
every sample to the cap. Before it, `style wasm-parity <name>` writes
each job's `wasm_seconds` (one thread, 640x400 ss2) to `parity.jsonl` and `seconds.json`
in its folder; 1280x800 is about four times that. Read it on an idle box. A round-one style
(no keep) draws at `style_wasm.POST_SEAT` (a Mandelbrot frame at maxiter 2000); its own
deeper seats cost more. To
scale from a native render there, `native_seconds` is the engine on
`style_wasm.PARITY_NATIVE_THREADS` (three), not one thread: compare thread-seconds.

**Pickers** (manifest, pictures, renders sidecar) live in `artifacts/pickers/<name>/`,
never under `experiments/` (excluded here) or `out/`: `style keep` reads them there.
`style render --location` reads a file: a bash `<(...)` substitution is no path on
Windows, so write the record under `out/<item>/` first. A Python printing repo text
(`·`, `λ`, curly quotes) on this box sets `PYTHONIOENCODING=utf-8` (cp1252 console), and
one reading it opens with `encoding="utf-8"`: a bare `open()` decodes cp1252, so a
manifest's `·` reads as `Â·` and looks double-encoded when it is not (112).

**Every knob's ends at a mode's Example** (130's `knob_ends_r1` picker): 567 pictures
(each mode's rest plus 257 knobs' two ends) took 35 minutes at 640x400 ss2 on three
engines of two threads; 1280x800 ss2 reads about four times that, over two hours.
flame_wisp_frost alone is ~240 s a picture at 640x400 (16x its sweep size), the next
dearest (flame_wisp_crimson, _waves, _amber) under a minute.

**Wallpapers in a mode** (131's `great_wallpapers_r1`): finals at 2560x1440 go to
`fractal-drive-sync/wallpapers-custom/<mode>/` with a render log beside them, and
`style wallpapers build|serve|read` is their keep-or-not page (`style_wallpapers.py`'s
docstring). What a final costs scales from a 1280x720 ss2 redraw by the sample count:
x9 at ss3, x16 at ss4, measured at 1.1x that on a shared box. A 640x360 ss1 draft predicts
it poorly (x13 to x25 to the redraw), because interior share, not size, sets the time.
flame_wisp_frost and _spark, feather_plumes and lace_holes at a phoenix or deep-interior
place take 25 to 65 minutes a final on two threads. tri_mosaic, cube_facets and
paper_layers take one to three.

Good modes (132's `good_wallpapers_r1`), redraw seconds mean and worst: stirred_ink 98
and 431, frost_stipple 65 and 254, molten_flow 40 and 138, ribbed_tubes 28 and 145,
cauliflower_scales 26 and 87; flame_veil_blue and _violet, draped_folds, dew_bloom and
lit_petals 11 to 19, never past 50; veil_shards 87 and over 400, flame_wisp_amber 75,
veil_star 69, starburst_veils 66 and 206, floating_on_dreams 59 and 290 (a phoenix place;
its final took 55 minutes on a shared box), glossy_lobes 51 and 124, hollow_webs 44,
light_shafts 32 and 50, grain_fans 32, smooth_bands 15, hairline_rays 14 and 30 (lines:
finals at ss4, x16 to x19; the worst nine minutes, its lines clean at 100%). pour_cells 41 and 113. flame_wisp_amber's 126 s redraw took 20 minutes as a final,
pour_cells' 113 s one 16. A redraw over 400 s is a final over an hour: drop it. Each round is a `style_wallpapers.ROUNDS` entry
sharing the mode folders (a row's `round` names it, none meaning the first); a bare
`serve` opens the newest, `--round` an older one. `style wallpapers keep --round <name>`
moves a round's picked finals and their rows to `fractal-drive-sync/final-wallpapers/`,
where that round's page still shows them: a full-size JPG of each at the top (quality 95,
4:4:4, about 2 MB), the PNG masters in `png/`. Writing 47 JPGs took about 45 seconds.

**Target-palette finals** (146, 157): `style finals <manifest> --until 11:35am` draws each
kept target-palette pick from its fit folder's recipe and plan (never re-fitted) at
2560x1440 into one flat folder, `fractal-drive-sync/target-palette-finals/`, as
`<mode>__<target>__<key>.png`, a `renders.jsonl` row per master naming its target,
picker, key and `spp`, its map copied beside it; a pick already logged is skipped, so a
re-run resumes (`--workers 1|2` beside another item: a live pool never shrinks), and
`style ledger` marks a slot with a master `K<n>d` (`--undrawn` lists the keeps still
owed). The manifest (`target_finals.py`'s docstring) says which fit folder each key lives
in; the item's `REDRAW.md` does, for each picker (157's `build_manifest.py` resolves every
picker through chunk 11). Samples per pixel (Matt, 157): ss3 is the ideal and a master
gets about 20 minutes (`--budget-minutes`): a 1280x720 one-sample probe, x36 per ss3
and x1.1 (`PROBE_RATIO`), picks the highest supersample that fits with 10% over allowed
(`SLACK`, Matt, 159), and one still drawing
at 27.5 minutes (1.25 of the slack budget) is redrawn a step lower. 157's eleven masters took 0.95 to 1.17x their
own probe's per-sample rate (median 1.02) on three engines of two threads; 146's,
probed afresh in 157, 1.06 to 1.47x (median 1.22) on a quiet box and 1.5 to 3.0x when
confined to three cores, so a probe and its master belong in one run. 146's forty ss3
masters were copied in from `final-wallpapers/target-palettes/` (their rows'
`adopted_from`); the ledger reads only the flat folder. A shared box lowers the spp the
probe picks: in 161, all 10 of 135 masters drawn below ss3 had run while other items held
the threads. Re-probed one at a time afterwards, 4 rose a step (probes 1.2 to 3.0x faster),
6 held. A redraw moves the png, `maps/<stem>/` and log row aside. Re-run unfixed on a
shared box, only 2 of the 4 drew higher, because the in-run probe under-picked again. The
other 2 took a manifest row with a fixed `supersample`, estimated from their own masters'
wall clock. A fixed supersample is never stepped down: it draws to the fit's own bound.
To go from three engines to two, 157's `pause_queue.py` starves the queue by hiding the
queued picks' fit folders, and the run then relaunches with `--workers 2`. Most masters in
flight finish. A pick between its probe and its draw re-reads its folder, so it fails
unlogged and draws on the relaunch.

**Stopping a fit round between pairs** (149): `taskkill /T` on a round's bash launcher
can leave its Python driver alive (seen once, its parent pid not the launcher's), each
later pair then failing with `BrokenProcessPool` into the same fit folders as a relaunch.
Find the driver by its command line (`Get-CimInstance Win32_Process`), kill its tree
(Git Bash `taskkill //F //T //PID <driver>`; `Stop-Process` on the driver alone leaves its
pool workers and their engines running, and a `Get-CimInstance` tree walk can outlast a
60 s call, 151), and
clear the half-written pair folders before relaunching. Killing the driver first is
enough (152, twice): its launcher then writes its done line and exits on its own, so
that line alone never proves a round finished.

**A fit round's places** (153): each pair's plan avoids the places shown before, not the
other pairs' plans, so a round's rows draw the same seats: picked without seeing the
other rows' picks, 13 of 153's 74 tiles shared a place across rows. Choose each row
against the picks already made (dropping its drafts at their places), and sweep every
pick with `palette_fit.same_place` before redrawing. Unshown seats are
running out: at 153's launch 438 of the 4,649 published seats were unshown, 107 of them
degree 6, so a quarter of each plan (50 of 192 places) was degree 6, which no picker shows.
At 154's launch 352 were unshown, still 107 of them degree 6: 90 of its 233 rendered drafts
(39%) were degree 6, and 22 more, in nine of ten pairs, sat at earlier rows' picks; picking
rows in run order against the picks so far left no repeat to sweep. Four rows got five tiles
or fewer. At 155's launch 274 were unshown, still 107 of them degree 6: half its 262 rendered
drafts (130) were degree 6, and six rows got five tiles or fewer. At 156's launch 216 were
unshown, still 107 of them degree 6: 110 of its 187 rendered drafts (59%) were degree 6,
and `palette_fit.plan` found only 28 unused places for copper_webs' 32 drafts, the full
pass's first plan to come up short (`RuntimeError`): the next round asks for 16 a pair.

**When the unshown seats run out** (158): 176 published seats were unshown, 107 of them
degree 6, and 43 of the other 69 carried the spiral flag (`p_spiral` 1), several twice
(one place in two records): 19 usable. A fresh place is then a `palette_fit.nudged`
neighbour, 1.1 to 1.6 widths off a place Matt kept (the masters' and the accepted
wallpapers' `renders.jsonl`) or off a low-spiral published seat, checked by
`palette_fit.same_place` against every shown tile and the pool itself. About half of such
a pool is plain far field (bands, no set): draft the pool once in a fast mode
(paper_layers, 139 drafts in four minutes on three engines), keep the framed half by eye,
and draft the slow modes only there. A seat with a fifth of its frame interior takes 85 to
140 s a 640x360 ss2 draft where the rest take 3 to 8. 158's pool kept 73 framed seats;
159 seeded its two plans (`plan.jsonl` written before `style fit` runs, the fit filling the
rest) with the 30 still unshown, so the next round drafts a fresh pool.

**The target's colours on the escape bands** (`style fit --cycle`, `palette_fit.cycled`;
158, off by default): bands of the smooth count's rank, turn after turn through the
target's colours, in place of the split's one patch per colour (Matt on 144's and 145's
patches: "childish", "forced"). It reads on a mode that draws the smooth count's bands
(frost_stipple in Cobalt Furnace and in A); on a cloud of several views (soft_veils) the
bands blur back into patches, and on bronze_packing the discs hide them.

**A draft can panic in the tone solve** (155): two of storm_clouds' drafts in gold died
with `min > max ... min = 1.0, max = 0.999`. `tone_of` in `engine/src/style.rs` clamps a
re-aimed `p90` to `[median + 0.01, 0.999]` after the re-aimed median may reach 0.99, an
empty range. The draft is recorded `failed` and the round goes on; the fix is an engine
item (its parity is owed).

**The re-palette pass** (164, `repalette.py`'s docstring): `style redo-list` prints the
redo list, its counts and each palette's use (draws and saved picks, the two summed being
what a round spreads: 165), derived at each launch; `--next N` plans a round. `style
repalette repalette_r<N> --fit-root <dir>` draws it, a fit folder per scene and palette
whose plan is the scene's own location alone (calibrated on it, about 70 s a pair at three
at once), then writes the picker; a re-run reuses `round.json` and every drawn pair. The
palettes' pictures sit in `fractal-drive-sync/repalette-targets/`. A saved pick reads by
`repalette.read_pick` (Matt, 166): `original` alone keeps the original past the cap,
`original` plus a new palette keeps the original as the better and the new one as an okay
second, a new palette alone is the better; any finals manifest reads picks through it. A
palette with `CAP` picks as the better is drawn no more (message 7198, from 167 on).

**The final selection** (168, `final_selection.py`'s docstring): `style final-selection`
reads each accepted scene's options (kept original, every kept new palette) from the
favourites and the saved redo picks (`read_pick`). It picks one per scene by a staged
`milp` for palette spread, alike palettes counted together (rendered-frame hues; target
pictures misread it). Files go to `fractal-drive-sync/final-selection/`, with
`renders.jsonl` (`tier`, `selected_by`, `why`) and `alternates.jsonl` (the rest, with
recipes). Originals at their spp are copied; new palettes are drawn as in `style finals`.
`--plan-only` prints the choice and why; `--prune` drops files no longer chosen. 168:
134 scenes of 160 options; the most-used palette fell from 16 to 13, the most crowded
neighbourhood from 29 to 21. One engine at `RAYON_NUM_THREADS=6` drew 50 masters in
2h10m beside a 14 GB blender job, where two or three engines ran the box out of memory.
