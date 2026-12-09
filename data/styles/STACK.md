# The stack: channels, layers and their members

A style file's `style` member is the stack, handed to the engine untouched as the render
spec's `style` key (`engine/src/style.rs` parses it; `engine/src/projection.rs` holds the
projection). This is its reference; `README.md` beside it is the procedure that makes a
style, and each style file's `notes` say what that style used and taught.

**A number is written as a float** (`6.0`, never `6`) unless its member is in
`styles.INTEGER_MEMBERS`: both engines round by those names (`tests/test_style_wasm.py`).

## The stack and its tone

The stack is `{name, interior, tone, projection, stir, layers, post}`; `stir` and `post`
are `POST.md`'s. `interior` is a paint for a
sample whose orbit never escaped and that no layer coloured (black when absent). `tone`
(`{median, p10}`, optional) holds the frame's tonal balance: once the stack is
composited, the frame's median lightness (CIE L\* over 100) is carried to `median`, and
its 10th percentile to `p10` when given, through one curve `L ↦ b + (1 − b)·L^g` that
keeps hue and pins white. It keeps a stack fitted at one location in the reference's key
at another, where more far field would otherwise draw it paler. `tone` also takes
`log_density` (`k`): a flame fractal's log-density curve `Y ↦ ln(1 + k·Y) / ln(1 + k)`
on each sample's luminance, hue kept, laid before the median and p10 are measured, so
faint structure beside a bright core is lifted (the flame styles use `k` 8 to 10).
`tone` also takes `tint` (`0` to `1`, off when absent): after the curve, each sample's
OKLab `a`, `b` move that share of the way to the map's own colour at the sample's
lightness (the map read as a ramp by lightness), its lightness kept, so the lighting
stands and only the colour at each lightness walks toward the palette's. It is how a
stack whose lights and blends make tans and browns is held to a target picture's
colours (item 134: a map drawn from the picture's colour at each lightness, the
picture's `median` and `p10`, `tint` 0.35); a colour pushed out of gamut loses chroma.
`tint_hues: true` (off when absent) reads a map of two hues as two ramps, each sample
walking toward the one nearer its own colour, so a blue-and-orange map's blues stay blue
where one ramp would average them to grey (item 135, grain_fans in Cobalt Furnace).
`ramps` (off when absent) gives the tint a target's own colour by lightness, one list of
OKLab `[L, a, b]` per hue group, larger first, each sample choosing its group by hue (a
grey one the first): a map's own ramp carries its stops' blends, duller than the target.
`chroma` (`0` to `1`, off when absent) then moves each sample's chroma that share toward
its group's at its lightness, lightness and hue kept, undoing what the layers dulled
(item 136: 135's oranges, brown at 0.45 to 0.68 of the target's chroma, read 0.83 to 0.98).
`p90` (off when absent, in `(median, 1)`) is the light end: above the median the curve's
lightness goes through a monotone remap carrying the picture's 90th percentile there,
slope 1 at the median and the median and p10 re-solved with it, so a mode whose lights
stop short (no cream) has its brightest structure lifted; it only lifts (a frame already
that bright is left alone) and its mean rise is held within 3x, so a frame with nothing
bright to lift is left short, not flattened (item 137: grain_fans in Cobalt Furnace, p90 0.59 to 0.76 at 1280).
`split` (off when absent; needs `ramps` of two groups) draws a one-hue frame in both:
`{"channel": <a field of the frame's own view>, "share": s,
"soft": 0.05, "invert": false}` sends the frame's top `s` of that channel by rank (no
channel: of the toned lightness) to the second ramp, a `soft` band in rank either side
(item 137: `de`, the far ground in the target's blue, as Cobalt Furnace draws it).
`"bands": [{"ramp": i, "share": s}, …]` (any number of ramps) cuts the channel's rank
into bands in order, lowest first, each in its ramp at its share of the samples where the
channel is defined (an interior sits whole in the first band; `share` then unread),
`soft` held under half the narrower band at each boundary (item 142: a target's neutral
ground, hues and a 3% accent each in a band of the distance estimate).

A **paint** is `{"rgb": "#rrggbb"}` or `{"palette": t}`, a position on whatever map the
render was given; the second keeps a style in key with every palette.

## Projection

`projection` (optional) is where each sample looks: a per-sample pre-map of the frame
before anything is iterated. The **kaleidoscope** fold, `{"kaleidoscope": {center, turns,
angle}}`, is a mirror box: the disc round `center` is cut into `2·turns` wedges and every
sample reads the one at `angle`°, mirrored in every other (`turns` 1 to 64), at the straight view's radius,
so lengths and the light keep their meaning. The other kind is the **log-polar** (exponential-map) view,
`{"log_polar": {center, turns, power, twist, angle, ring}}`: about a vanishing point at
`center` (fractions of the frame from its top-left; the location's viewport `center` is
the plane point it shows), a sample at frame radius `r` and angle `θ` reads
`c = center + (width/2)·exp(u + i·v)` with `u = power·ln(r / half the frame width)` and
`v = turns·θ + twist·u + angle°`. Every octave round the point is one ring of the
picture, so a location whose structure repeats per octave (a Misiurewicz point, a Julia
set's repelling fixed point) tiles the disc in rings of self-similar cells. `turns` (a
whole number) copies the plane's full turn that many times round the disc; `power`
defaults to `turns`, the conformal map; `twist` (radians per e-fold of the plane radius)
shears the strip, and at a point whose structure turns by `arg λ` as it shrinks by `|λ|`
a twist of `arg λ / ln|λ|` (less whole turns) stacks every ring's copy straight above
the last; `ring` is how many escape steps make one ring (below). The distance estimate and the light's
gradient go through its Jacobian, so `de` is a distance in samples and a light's
`azimuth` is the frame's.

**What only a place knows rides on its location record**: a record may carry
`"projection": {"log_polar": {"twist": …, "ring": …}}`, and `style render` lays it over
the style's projection member by member (`styles.projected`); a style with no
projection ignores it. Both come from the point's multiplier `λ` (the derivative of its
cycle) and the steps `p` per repeat: the smooth count climbs by `p` each time the
structure shrinks by `|λ|`, so `ring = k·p` with `k` the repeats nearest the ring size
the style wants. For a quadratic Julia set at its fixed point `(1 ∓ √(1 − 4c))/2`,
`λ = 2z`; a Misiurewicz point is found by Newton on `f^{k+p}(0) = f^k(0)`.

## Channels

A **channel** is `{"field": <a field spec>, "transform": <curve>}`,
`{"inside": {"iterations": N}, "transform": ...}` or `{"radial": {"center": [x, y]}}`,
and any of them takes `"invert": true` to read the position from the other end. A field
spec is anything the mode catalog's fields are made of (`smooth`, `decomposition`, `de`,
`threads` with its `sigma`, `trap_cross`, `stripe`, `tia`, …; not `itinerary`); the curve
is `linear`, `sqrt`, `log` or `scurve`, applied after the frame's stretch (its 0.5th to
99.5th percentile mapped to 0..1, `engine/src/coloring.rs`'s `Stretch::over`) and the
invert. `inside` is the one channel defined only inside the set: a smooth convergence count, highest at each bulb's nucleus, so banding it draws rings into every bulb. Every
`inside` channel in a stack reads one loop, run at the largest `iterations` any asks
for. Each loop (the frame's, and each view's) keeps one running sum per `stripe`
density, up to four; a fifth is refused. `radial` is the one channel not read off the
orbit: nearness to a frame point
(`center` in fractions from the top-left), 1 at the core and 0 at the farthest corner.
It has no gradient, so a `light` cannot read it, and the location has to put its core
where `center` says.

A `field` channel also takes **`view`** (`{turn, zoom, shift, c}`): the field read off
its own escape loop at a moved point, `p' = m + zoom·e^(i·turn)·(p − m) + shift·w` (`m`
the frame's centre, `w` its width in the plane, `turn` in degrees, `shift` `[x, y]` in
frame widths with `y` up), with `c` (`[re, im]`, plane units) added to the orbit's `c`.
One loop's fields share their level lines, so their bands nest and never cross; a viewed
field has level lines of its own, so sheets of several views laid additively cross as a
flame's veils do. Each view is one more loop per sample. A `de` read through a view is
divided by `zoom`, so a falloff glow keeps its width; a `light` cannot read a viewed
channel. `turn`, `zoom` and `shift` are frame-relative and hold at any depth; `c` is in
plane units, so it is for shallow, hand-placed seats.

**As a texture** (064's probe, a glow over smooth bands): `stripe` at density 24 to 128
draws fine feathered grain along the escape flow, decorrelating sample to sample near the
set; at 3 it swings slowly into soft folds; `gaussian_int` inverted at power 30 to 60
draws sparkle points along the set; `tia` and `curvature` draw soft plumes; `velocity` and
`trap_circle` band too hard. `gaussian_int`, the traps and `velocity` are defined inside
the set too, so a layer on one paints the interior unless masked.

The **trap channels** read an orbit against a shape of its own plane, each in a loop
of its own, and `TRAPS.md` beside this has them: `bubble` (a disc or strip read at an
entry: a circle packing, blades), `lines` (the angle where the orbit crosses a circle:
field lines) and `stroke` (the nearest pullback of a line or circle, measured in the
frame: pen strokes of one weight).

## Layers

Each **layer** is `{kind, blend, opacity, mask, …}`; `blend` is one of `normal`,
`multiply`, `screen`, `overlay`, `min`, `add` (applied per channel in linear light; a
`light` takes `normal` only, mixing its relit colour in by opacity),
`opacity` is in [0, 1], and `mask` (`{channel, invert, power}`) multiplies the opacity by
a channel's position. A layer only touches samples where its channel has a value.

| kind | members | what it does |
| --- | --- | --- |
| `palette` | `channel`, `palette`, `warp` | the channel through the leveled spend to the map; `palette` is the engine's palette recipe (`cycles`, `gamma`, `phase`, `transfer`: `value`, `edge`, or `rank`, which spends the map evenly over the frame's samples), refusing `mirror`, `reverse`, `rolloff` and a named mode's `scale`, `lambda`, `period` and `knee`. `warp` (`{channel, amount}`) adds a second channel's frame rank, centred on 0, times `amount` to the position before the map is read |
| `light` | `channel`, `light` | relights the stack: the channel's position is a height, cut into `bands` rings whose cross-section is a tube (`rings` of the normal; the rest is a `slope` up the field), lit Blinn–Phong from `azimuth`/`elevation` with `ambient`, `diffuse`, `specular`, `shininess`, a `rim` (sharpened by `rim_power`) and an optional `highlight` paint. At `rings` 0 the normal is the slope alone, so `bands` and `period` draw nothing. The normal is read off the orbit, never off neighbouring samples: on a `field` channel it is the smooth count's gradient, on `inside` and a bubble read its own (a bubble's `step` and `angle` borrow the height's) |
| `glow` | `channel`, `color`, `power`, `falloff` | the channel's position to `power` is an alpha for `color` under the blend. With `falloff` (on the `de` channel only) the position is `exp(−d / falloff)`, `d` the distance to the set in frame widths: the same width at every location, resolution and supersample. 2e-4 (half a pixel at 2560) is a hot core; 1e-3 a halo; 1e-2 a bloom |
| `pattern` | `checker`, `color` | a checker of escape bands (`per_iteration`) by escape-angle sectors (`sectors`, 2 is binary decomposition) |
| `sheet` | `channel`, `sheet`, `color` | translucent sheets: the channel cut into `bands` steps (offset by `phase`), by the sample's frame rank (`rank`) or by the stretch; across each step the alpha rises from 0 to `fill` (the scoop) and then to 1 within `edge` of its far end (the rim). Without a `color` it paints the stack beneath, so `add` or `screen` brightens in whatever hue is there. One band of an inverted channel is a glow falling off exponentially from the channel's low end |

`light` and `sheet` also take **`period`**: cut a ring every `period` of the channel's
*raw* value instead of `bands` across the frame's rank or stretch, counted in the
projection's `ring`s (escape steps without one). A frame-wide cut spends its steps over
whatever range the frame holds, so under a log-polar view, whose smooth count climbs
without end towards the vanishing point, they smear into the deep end; a periodic cut is
the same at every depth. On the smooth count it draws one equipotential tube per ring.
Too many tubes (108): `bands` on a `log` channel, not a longer `period`, which leaves them crowding by the set.

Under a style the render spec's own `palette` carries the bake and the rolloff only. The
CLI folds a sequential map (`mirror`) only when a palette layer repeats it (`cycles` > 1):
at one traversal the fold would run the near-set end back to the far field's colour.

## Defaults

What a member left out reads as (`engine/src/style.rs`'s `Default`s and serde defaults;
the stack refuses unknown members):

| where | defaults |
| --- | --- |
| stack | `interior` black; `tone` and `projection` absent; `stir` and `post` empty (`POST.md`) |
| `log_polar` | `center` [0.5, 0.5], `turns` 1, `power` = `turns`, `twist` 0, `angle` 0, `ring` 1 |
| `kaleidoscope` | `center` [0.5, 0.5], `turns` 6, `angle` 0 |
| channel | `transform` `linear`, `invert` false |
| `inside` | `iterations` 1000 |
| `radial` | `center` [0.5, 0.5] |
| `view` | `turn` 0, `zoom` 1, `shift` [0, 0], `c` [0, 0] |
| layer | `blend` `normal`, `opacity` 1 |
| `mask` | `invert` false, `power` 1 |
| palette recipe | `cycles` 1, `gamma` 1, `phase` 0, `transfer` `value` |
| `light` | `bands` 8, `rings` 0.7, `slope` 0.2, `azimuth` 135, `elevation` 45, `ambient` 0.5, `diffuse` 0.6, `specular` 0.6, `shininess` 30, `rim` 0, `rim_power` 3, `highlight` white, `period` absent |
| `sheet` | `bands` 8, `phase` 0, `edge` 0.08, `fill` 0.05, `rank` true, `period` absent |
| `checker` | `per_iteration` 1, `sectors` 2 |
