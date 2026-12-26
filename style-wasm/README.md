The style compositor as WebAssembly: a custom mode drawn in a page by the engine's own
`style::measure`/`tile` split (`engine/README.md`'s *Styles: a layer stack over one orbit*).

## The style module: a custom mode in a page

`style-wasm/` is that split as a raw `wasm32-unknown-unknown` module (no wasm-bindgen,
JSON in, length-prefixed JSON or bare RGBA out), and `js/style-wasm.mjs` is its whole
glue, for a browser or Node:

```
cargo build --release --target wasm32-unknown-unknown --manifest-path style-wasm/Cargo.toml
   -> style-wasm/target/wasm32-unknown-unknown/release/style_wasm.wasm

open(request)               -> {ok, handle, maxiter, resolution, supersample, samples,
                                mirror, post (drawn whole: `frame`, never `tile`),
                                style (the stack as drawn)} | {ok: false, why}
measure(h, w, hgt, ss)      -> {ok, measured, supersample, tone: {b, g} | null,
                                interior_fraction}         zeros: the picture's own frame
tile(h, x, y, w, hgt)       -> RGBA, w·hgt·4 bytes, against the last measure; null: last_error()
frame(h)                    -> RGBA of the whole picture in one pass (the native path)
export_measure(h)           -> length-prefixed bytes: the measure report; null: last_error()
import_measure(h, ptr, len) -> measure's answer: the report taken as h's measures, unmeasured
recolour(h, ptr, len)       -> measure's answer + {recoloured, style, mirror}: h re-measured
                                under a new request from its kept frame | {ok: false, why}
close(h)
```

`last_error()` is a plain sentence, length-prefixed like the rest, never JSON. The glue's
`Picture` has them as `exportMeasure()` (a `Uint8Array`), `importMeasure(report)` and
`recolour(request)`.

**The shared measure**: one worker measures the picture and posts `exportMeasure()`'s bytes
(transferable); every other worker opens the same request, `importMeasure`s them, and only
tiles, its tiles the bytes a session measuring itself draws. A report names its picture (the
place, the stack as drawn, the map; not the size, so a preview's report shares too) and is
refused by a session of another. Its size is a few hundred bytes plus eight per valid sample
for each rank-spent layer (about 8 MB per such layer at 1280x800, supersample 1).

**The recolour**: `measure` keeps the frame's escape loop (every channel the stack reads,
per sample, about what the measure allocated; the next `measure`, an `importMeasure` or
`close` frees it). `recolour(request)` with another palette entry (its map and its `values`
over the stack) at the same place, size and knobs re-takes the measures from that frame
without iterating, the same bits as a fresh `measure`, and the session becomes the new
request's; `exportMeasure` then shares them. It refuses, leaving the session as it was, when
the request moves the place or size, or when its stack reads channels the kept frame did not
gather (an entry moving a trap's `largest` or a stroke's members, or turning off the only
layer reading a channel): measure afresh.
Colours, opacities above 0, a palette's settings, a light's, the tone and the post stage's
settings all recolour.

A **request** is the CLI's inputs, not the engine's spec: `{schema: 1, location, style,
knobs, settings, colormap, resolution, supersample}`. `location` is a record as
`style render --location` reads it (`family`, `viewport`, `maxiter`, a place's own
`projection` members); `style` is a stack; `knobs` its style file's `public.knobs` and
`settings` `{name: value}` inside their ranges; `colormap` a `data/palettes/<name>.json` file
whole. The module applies `style render`'s three rules (`src/lib.rs`'s docstring has them
and why) and hands the engine the spec as JSON text. Plain `f64` only: no `deep`.

**Progressive drawing**: `measure` a small frame of the same aspect, tile at full size against
it, then `measure()` at the picture's own size and tile again. `frame` costs one pass,
`measure()` plus tiles about two; a full frame takes seconds to over a minute on one thread.

## The bundle a page draws from

`fractal-wallpapers style bundle` writes it (default `artifacts/style-wasm/bundle.json`):
`{schema, modes: [{name, style, level, rank, palette, palettes, aliases, variant, what, knobs, stack,
shown: [{keep, caption, location, colormap, stack}]}], colormaps: {name: file}}`, one mode
per published row of `data/styles/catalog.json` (`style_wasm.bundle`'s docstring), best
first. `level` is `great`, `good` or `okay` (the sub-groups *Custom: Great*, *Custom: Good*,
*Custom: Okay*), `rank` the place in it; a shown example has no `keep` (a draft's place, drawn with the mode's own stack).
`palettes` is `[{colormap, was, values, rests, score}]`, the mode's own map first (values `{}`,
there whether or not a keep was drawn in it) and then each kept entry; the page writes `values` over `stack` at their
pointers (`style_palettes.apply`) before opening a session, and switches entries with
`recolour`. `rests` is `{knob: value}` where a knob rests off its `default` on that entry:
the entry's tuned first member read back through the knob (`style_palettes.knob_rest`, the
website's `knobRest`), always inside the knob's range, so a slider moved off the entry can
come back to its picture. `aliases` are old style names merged into the mode (`styles.alias_of`): a link
naming one opens the entry whose `was` it is, else the mode's default. A shown keep carries the stack it
was drawn with.

## Parity: which run is owed

`style wasm-parity` and `style wasm-speed` hold the module to the native engine under Node
(`style_wasm.py`). The whole run is about an hour and a half at its default three
workers, the render pool's count and its cap (six threads with the native side; 119 read
398 module jobs in 85 minutes on an idle box, the longest jobs first, against 107's 71
minutes for 357): a detached run of its own, too long for
a 2 h item beside its code, so owe it only where
nothing cheaper covers the change. It prints how many module jobs are done as it goes,
and `<out>/results.jsonl` has a row per job. What a change owes, after its last code edit:

| The change | Owed |
|---|---|
| Docs, tests, catalog metadata (`score`, `level`, `rank`, captions), a palette entry's values | nothing beyond the fast lane: no parity job reads them (below) |
| A name list both engines read on a knob's write (`styles.INTEGER_MEMBERS` and `src/lib.rs`'s twin) | `tests/test_style_wasm.py` plus `style wasm-parity --member <name>` per name added or removed: the modes whose knobs write it (none: nothing owed) |
| One style's stack, knobs or a new `show` | `style wasm-parity <name>` (a knob's `label` or `what` too: the request carries the knobs whole, so `--new-only` redraws its jobs; 129's knobs on 41 modes left 289 of 394 jobs to draw) |
| Data edits across styles: keeps, `show` items, stacks added or changed | `style wasm-parity --new-only` |
| An engine member no other stack sets | `identity` (0 differ; it sees only what its battery draws, so a move it misses is measured on the parity natives) plus `style wasm-parity <name>` for the style setting it |
| Any other engine or module code | the whole run, never `--new-only` |

`--new-only` draws a job only when the folder's `parity.jsonl` has no row for it or the
row's `drawn_sha256` (`style_wasm.drawn_hash`: the request, how it is drawn, the native
picture it is held to) differs or is missing; every other row is carried forward
(`carried`), so the file stays the whole run's record and a job the run lost drops out.
The hash holds no code, so it cannot see an engine or module change: that is why code
still owes the whole run. A row from before the hash is backfilled once
(`style_wasm.backfill`): its native picture alone is drawn again, the cheap side, and a row
that was ok and identical is stamped and carried when the pixels are its saved
`<id>.native.png`'s (a tiled job follows its frame's); any other is drawn whole. That is
sound because the native picture is what the job draws, from the same location, stack
and map as the module's request: the same pixels mean the same data, and with no code
change the module, last identical to them, still is. Names and `--member` restrict the run first; `--new-only` then
filters what is left. A restricted run rewrites its own styles' rows and leaves every other
style's in `parity.jsonl`, so a one-style check between whole runs costs the next
`--new-only` nothing.

The native side draws beside the workers (`style_wasm.PARITY_WORKERS` and
`PARITY_NATIVE_THREADS` have the counts and what bounds the run; never shorter than its
longest job, one keep's tiled draw). The baseline is 119's whole run on a1b09d8 (116's
libm view turn, knob `min` floor and `Root.offset`): 398 of 398 byte-identical, in 85
minutes at the default workers on an idle box. 116 had
closed its last five misses, each read identical directly. Those five misses, multi-view flame stacks with a view turned 137°, were the platform's
`sin`: the MSVC runtime's is one ulp off the pure-Rust one a `wasm32` build gets, so
`style::View::point` takes `libm`'s on both (`engine/README.md`'s *The whole lib compiles
to wasm32, and draws the same bytes*). Any other miss is the change. Other engine trig still reads the
platform's, identical on every shipped job so far: a new miss at a new angle is that. A mode's jobs are its shown keeps (`style_catalog.shown_of`), not its
palette entries: an entry's new values or a new entry moves no job, a new `show` does. What
draws the other entries is `style wasm-parity --recolour`, `data/styles/CHECKS.md`'s
**The page's palette switch**. A
draft not yet in `data/styles/` is checked with its job list (`style_wasm.request`, `run_node`, `native_rgb`,
`compare`).
