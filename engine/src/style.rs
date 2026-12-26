//! A **style**: a declarative stack of layers over the channels one orbit gives.
//!
//! A named mode ([`crate::mode`]) is one field, or two blended, through the
//! colormap. A style is the next shape up, made for capturing the *feel* of a
//! reference picture rather than one more statistic of the orbit: several
//! channels read off **one** escape loop per sample, each layer turning one of
//! them into colour or into light, and the layers stacked by a blend and an
//! opacity. The stack is data — a style file under `data/styles/` carries it,
//! the render spec's `style` key hands it here — so a new style is mostly a new
//! file, and a new primitive (a channel, a layer kind, a blend) is added only
//! when a reference needs one.
//!
//! **The compositor is a pure per-sample function of the channels, the layer
//! parameters and the colormap**, once the frame-wide stretch of each channel is
//! measured — the same measure-then-samples split the explorer already makes for
//! the named colorings. Nothing here reads a neighbouring sample: the one thing
//! that looks like it must, a surface normal, is read analytically off the orbit
//! (`z` and `dz` at the escape), so a band of rows composites to the same bytes
//! as the whole frame, and `style-wasm/` compiles this file unchanged for a page.
//! The one part of a style that does read neighbours is its optional **post stage**
//! ([`crate::post`]): passes over the whole composited frame, run before the tone is
//! measured, which is why a style with one is painted whole and never in tiles.
//!
//! What the channels are (`data/styles/STACK.md` has every member, `TRAPS.md` the traps'):
//!
//! ```text
//! any FieldSpec    smooth, decomposition, de, threads, trap_cross, stripe, … —
//!                  the field catalog read as channels, each its own reduce();
//!                  through a `view`, the same read off a moved point's own loop
//! gradient         the unit direction ∇ν points, from w = dz/z: (−Re w, Im w);
//!                  a light on any field channel builds its normal on it
//! inside           a convergence count, defined only inside the set
//! radial           how near a sample is to a point of the frame
//! bubble           a disc or strip trap read at an entry (height, step, angle,
//!                  crescent, across)
//! lines            the angle or step where the orbit crosses a circle of its own
//! stroke           the nearest pullback of a line or circle, its distance taken in
//!                  the frame: a pen stroke of one weight (height, step, glow, across)
//! ```
//!
//! The layer kinds, in the order a stack usually has them:
//!
//! ```text
//! palette   a channel through the existing leveled spend → the colormap
//! light     the stack so far, lit: a height read off a channel, banded into
//!           rings, a Blinn–Phong highlight and a rim, on the gradient's normal
//! glow      a channel as an alpha, a constant or palette colour blended through it
//! pattern   a checker of escape bands × escape-angle sectors, as an alpha
//! sheet     a channel cut into steps, each a scooped face under a bright rim
//! ```
//!
//! Every layer may carry a `mask`, a channel read as an extra alpha. Blends are
//! [`Blend`]'s, applied per channel in linear light on values clamped to `[0, 1]`.
//! The spec's own `palette` keeps the bake (`mirror`, `reverse`) and the rolloff;
//! where on the map each layer lands is that layer's (`palette`'s `cycles`,
//! `gamma`, `phase`, `transfer`).

use num_complex::Complex;
use rayon::prelude::*;
use serde::{Deserialize, Serialize};

use crate::coloring::{
    self, Blend, Painted, Palette, Rolloff, Spend, Stretch, Transfer, Transform,
};
use crate::colormap::{Bake, Colormap, srgb_to_linear};
use crate::family::Family;
use crate::field::{Field, FieldSpec};
use crate::iterate::{self, Wants};
use crate::post::{self, Pass};
use crate::projection::Projection;
use crate::resample::{self, Crop};
use crate::stir::{MAX_PASSES, Stir, Stirring};
use crate::viewport::Viewport;

/// A style as the render spec carries it: the stack, and what the set's inside is.
///
/// Everything a style *file* says beyond this — its reference image, what it
/// reuses, its suggested map — is provenance for a reader and never reaches the
/// engine; the CLI strips it.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Style {
    pub name: String,
    /// The colour of a sample whose orbit never escaped. Black when absent.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub interior: Option<Paint>,
    pub layers: Vec<Layer>,
    /// The frame's tonal balance, held after the stack is composited. Absent: the
    /// stack's own balance, whatever the location makes of it.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub tone: Option<Tone>,
    /// Where each sample looks: a per-sample pre-map of the frame before anything is
    /// iterated ([`crate::projection`]). Absent: the straight view.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub projection: Option<Projection>,
    /// The stir: passes that carry each sample's point along a copy of the fractal's
    /// own level lines, after the projection and before anything is iterated
    /// ([`crate::stir`]). Empty: the point the projection gave.
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub stir: Vec<Stir>,
    /// The post stage: passes over the whole composited frame, in order, before the
    /// tone is measured ([`crate::post`]). Empty: the stack as composited.
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub post: Vec<Pass>,
}

/// Per-frame tonal normalisation: the composite's median lightness moved to `median`,
/// and optionally its 10th percentile to `p10`.
///
/// A stack fitted on one location is fitted to that location's share of field
/// against structure; at a location with more far field the same stack draws a
/// paler (or darker) picture, and the style's balance does not hold. This is the
/// one frame-wide measurement taken of the **composite** rather than of a channel:
/// the median of CIE `L*` (over 100) across the finished picture — each pixel its
/// block of supersamples averaged, not the samples themselves ([`toned`]) — and then every
/// sample's lightness goes through the one curve `L ↦ b + (1 − b)·L^g` that carries
/// that median to the target, its hue and chroma ratios kept (each linear channel
/// scaled by the change in luminance, so a lifted saturated colour can clip at the
/// encode). The curve always fixes 1, so a highlight stays a highlight. Without a
/// `p10` the floor `b` is 0 and black stays black, so only the middle moves; with
/// one, `b` lifts the darks (a black becomes a grey of lightness `b`) or, below 0,
/// crushes the deepest of them to black.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Tone {
    /// The target median lightness, CIE `L*` over 100, in `(0, 1)`.
    pub median: f64,
    /// The target 10th-percentile lightness, below the median. With it the curve
    /// is `L ↦ b + (1 − b)·L^g`, the two constants solved so both the median and
    /// the shadows land: the floor `b` lifts (or sinks) the darks, so the frame's
    /// contrast is held as well as its key. Without it `b` is 0.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub p10: Option<f64>,
    /// A flame fractal's log-density curve, laid on the composite before its
    /// lightness is measured: each sample's luminance `Y` becomes
    /// `ln(1 + k·Y) / ln(1 + k)`, its hue kept (a colour too saturated to be lifted
    /// that far whitens instead, [`lifted`]; [`log_density`]). A faint thread
    /// is lifted by far more than a bright one, so faint structure beside a hot
    /// core stays visible, and the median and p10 targets are then met on the
    /// compressed frame. Absent: no curve.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub log_density: Option<f64>,
    /// The palette's colour by lightness, laid after the curve: each sample's OKLab
    /// `a`, `b` move `tint` of the way to the map's own at the sample's OKLab lightness
    /// (the map read as a ramp from its darkest colour to its lightest, [`TintRamp`]),
    /// its lightness kept, so the lighting and the key stand and only the colour at
    /// each lightness walks toward the palette's: a darkened cream turns the map's
    /// orange or red where it would turn tan. `0` changes nothing, `1` is a gradient
    /// map of the frame's lightness; a colour the mix puts out of the gamut loses
    /// chroma, not lightness. The lightness kept is OKLab's, so the CIE `L*` the curve
    /// was solved on can fall a little where a grey takes on chroma (about 0.01 of the
    /// median at 0.45, measured on bronze_packing); and a tinted sample is clipped to
    /// `[0, 1]` before the palette's rolloff, so a rolloff knee sees no over-range
    /// colour. Absent: no tint.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub tint: Option<f64>,
    /// With `true`, [`Tone::tint`] keeps a map of two hues apart: the map's colours
    /// split into its hue groups (two where its chromatic colours fall into two hues at
    /// least [`TintRamp::GROUP_APART`] apart, each holding [`TintRamp::GROUP_SHARE`];
    /// otherwise one), each group read as its own ramp by lightness, and each sample
    /// walks toward the group whose colour at its lightness is nearest its own. A
    /// blue-and-orange map's blues stay blue and its oranges orange where the one ramp
    /// would average them to grey. Absent or `false`: the one ramp.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub tint_hues: Option<bool>,
    /// A target picture's colour by lightness, one ramp per hue group, each a list of
    /// OKLab `[L, a, b]` points by rising `L` (a target-palette fit writes them from the
    /// picture itself, `colour_match.tone_ramps`). Present, [`Tone::tint`] and
    /// [`Tone::chroma`] read these ramps instead of the map's ([`TintRamp::given`]): a
    /// map's own ramp carries the blends between its stops, duller than the colours it
    /// was drawn from, and nothing between them. Absent: the map's.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub ramps: Option<Vec<Vec<[f64; 3]>>>,
    /// After the tint, each sample's OKLab chroma moves `chroma` of the way to its hue
    /// group's chroma at the sample's lightness (the group nearest its hue among the
    /// ramps'), its lightness and hue kept, so a colour the layers dulled (a multiply
    /// sheet's brown, a pale screen's tan) is as vivid as the target is at that
    /// lightness while its lighting and grain stand; a colour the gamut cannot hold
    /// keeps what fits. `0` changes nothing. Absent: no chroma pass.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub chroma: Option<f64>,
    /// The target 90th-percentile lightness, above the median: the light end. The curve
    /// below the median is left as `median` and `p10` solved it; above it the lightness
    /// goes through a monotone remap ([`highlight`]) carrying the picture's 90th
    /// percentile here, so a mode whose lights stop short of a target's (a frame with no
    /// cream) has its brightest structure lifted, the median and p10 kept. It only
    /// lifts: a frame whose lights already reach the target keeps its own. The remap is
    /// smooth at the median (slope 1 there, no kink) and its mean slope from the median
    /// to the 90th percentile is held within [`HIGHLIGHT_LIMIT`] times the even one: a
    /// frame with nothing bright enough to lift that far gets the most the limit allows,
    /// not flat patches of white. Absent: no remap.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub p90: Option<f64>,
    /// With [`Tone::ramps`] of two groups, draw a one-hue frame in both: each sample's
    /// tint and chroma pass read the second ramp where a channel of the stack is in the
    /// frame's top `share`, else the first ([`Split`]); with [`Split::bands`], in any
    /// number of ramps, a band of the channel's rank each. Absent: each sample's group
    /// goes by its own hue.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub split: Option<Split>,
}

/// Which of a tone's two ramps ([`Tone::ramps`]) each sample is tinted toward, by the
/// structure of the frame rather than the sample's own hue: a frame drawn in one hue
/// has no second hue to sort by, so one channel's rank carries the second. The samples
/// in the frame's top `share` of the channel take the second ramp, the rest the first,
/// over a soft band of `soft` either side in rank, so the two read as two materials
/// (the set's filigree against its far ground, under `de`) or two lights (the lit
/// against the shadowed, with no channel) rather than as noise. A channel is read by
/// rank: its own transform has no effect, and a sample where it is undefined (an orbit
/// that never escaped, for an exterior field) ranks below every defined one.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Split {
    /// The channel ranked: a field of the frame's own view (`de`, `smooth`, ...).
    /// Absent: the sample's lightness after the tone curve.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub channel: Option<Source>,
    /// The share of the frame's samples drawn in the second ramp, in `(0, 1)`; unread
    /// with [`Split::bands`].
    #[serde(default)]
    pub share: f64,
    /// Half the width in rank of the band over which a sample goes from one ramp to the
    /// other, in `[0, 0.5]`; with [`Split::bands`], held under half of either band at
    /// each boundary.
    #[serde(default = "split_soft")]
    pub soft: f64,
    /// Rank from the other end: the bottom `share` takes the second ramp (with
    /// [`Split::bands`], the first band is the top).
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub invert: bool,
    /// Any number of ramps instead of two: the channel's rank cut into these bands in
    /// order, lowest first, each drawn in its own ramp at its share of the frame (shares
    /// read relative to their sum), a soft band at each boundary. A target of many hue
    /// groups, a neutral one among them, takes each in a band of one structure (the far
    /// ground, the near field, the filigree) rather than by its hue. Empty: the two-ramp
    /// split of `share`.
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub bands: Vec<Band>,
}

/// One band of a [`Split::bands`]: which of the tone's ramps it is drawn in, and its share.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Band {
    /// The index of a ramp in [`Tone::ramps`].
    pub ramp: usize,
    /// The band's share of the frame's samples, positive (relative to the bands' sum).
    pub share: f64,
}

fn split_soft() -> f64 {
    0.05
}

impl Split {
    /// The ramp each band is drawn in, lowest rank first: the first two ramps for a
    /// two-ramp split.
    fn order(&self) -> Vec<usize> {
        if self.bands.is_empty() {
            vec![0, 1]
        } else {
            self.bands.iter().map(|band| band.ramp).collect()
        }
    }
}

/// How far [`Tone::p90`]'s remap may steepen the lightness between the median and the
/// 90th percentile, as a mean slope against the even 1; past it the light end is left
/// short.
pub(crate) const HIGHLIGHT_LIMIT: f64 = 3.0;

/// The log-density curve [`Tone::log_density`] lays on a luminance in `[0, 1]`:
/// `ln(1 + k·Y) / ln(1 + k)`, which fixes 0 and 1 and lifts everything between.
pub(crate) fn log_density(luminance: f64, k: f64) -> f64 {
    (k * luminance.clamp(0.0, 1.0)).ln_1p() / k.ln_1p()
}

/// A colour in `[0, 1]` of luminance `before` carried to luminance `after ≥ before`
/// without clipping a channel: scaled while its brightest channel allows, then mixed
/// towards white for the rest, so its hue holds and only a colour too saturated to
/// be lifted that far loses chroma, the way an overexposed highlight does.
fn lifted(rgb: [f64; 3], before: f64, after: f64) -> [f64; 3] {
    let after = after.clamp(before, 1.0);
    let peak = rgb.iter().cloned().fold(0.0, f64::max);
    let scale = (after / before).min(1.0 / peak);
    let scaled = rgb.map(|c| c * scale);
    let reached = before * scale;
    if after - reached <= 1e-12 || reached >= 1.0 {
        return scaled;
    }
    let t = (after - reached) / (1.0 - reached);
    scaled.map(|c| c + (1.0 - c) * t)
}

/// The farthest a tone curve's exponent goes either way: a frame a stack draws
/// almost all white or all black is a stack wrong for it, not one to rescue.
const TONE_LIMIT: f64 = 8.0;

/// A channel and the curve its stretched position goes through: a field of the
/// catalog, the inside channel, the radial channel, a bubble or field lines — exactly
/// one.
#[derive(Clone, Copy, Debug, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Source {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub field: Option<FieldSpec>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub inside: Option<Inside>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub radial: Option<Radial>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub bubble: Option<Bubble>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub lines: Option<Lines>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub stroke: Option<Stroke>,
    /// `field` only: read the field off its own escape loop at a moved point of the
    /// plane ([`View`]), so several layers can each draw one field of a different
    /// view, crossing as translucent sheets. Absent: the frame's own view.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub view: Option<View>,
    #[serde(default)]
    pub transform: Transform,
    /// Read the channel from the other end: `1 − position`, before the curve.
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub invert: bool,
}

impl Source {
    /// A stretched position in `[0, 1]` through the invert and the curve.
    pub fn curve(&self, position: f64) -> f64 {
        let position = position.clamp(0.0, 1.0);
        self.transform.apply(if self.invert {
            1.0 - position
        } else {
            position
        })
    }
}

/// Where a viewed field looks: the sample's plane point `p` moved to
/// `p' = m + zoom·e^(i·turn)·(p − m) + shift·w` (`m` the frame's centre, `w` its
/// width in the plane, `shift` in frame widths with `y` up), and its orbit run with
/// `c` moved by `c` — the set's parameter on a dynamical plane, and so the pixel
/// itself, a second shift in plane units, on a parameter plane.
///
/// A flame's veils are sheets of accumulated density crossing one another, which one
/// escape loop cannot draw: every field of one orbit shares its level lines, so its
/// bands nest and never cross. A field read through a turned, scaled or shifted view
/// (or of a neighbouring Julia set) has level lines of its own, and translucent
/// sheets of two or three views laid additively cross as veils do, brightest where
/// they overlap. Still a pure function of one sample: a second escape loop at a
/// second point, never a neighbour's value. A distance estimate read through a view
/// is divided by `zoom`, so it stays a length in the frame.
#[derive(Clone, Copy, Debug, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields, default)]
pub struct View {
    /// Degrees, anticlockwise about the frame's centre.
    pub turn: f64,
    /// How many times wider than the frame the view is.
    pub zoom: f64,
    /// The view's centre moved by this many frame widths, `[x, y]` with `y` up.
    pub shift: [f64; 2],
    /// Added to the orbit's `c`, `[re, im]` in plane units.
    pub c: [f64; 2],
}

impl Default for View {
    fn default() -> View {
        View {
            turn: 0.0,
            zoom: 1.0,
            shift: [0.0; 2],
            c: [0.0; 2],
        }
    }
}

impl View {
    /// The family this view's loop runs: a dynamical plane's `c` moved; a parameter
    /// plane's family as it is, its `c` being the pixel ([`View::point`]).
    pub fn family(&self, family: &Family) -> Family {
        let dc = Complex::new(self.c[0], self.c[1]);
        match *family {
            Family::Julia { degree, c } => Family::Julia { degree, c: c + dc },
            Family::Phoenix { c, p, z_prev } => Family::Phoenix {
                c: c + dc,
                p,
                z_prev,
            },
            Family::Multibrot { .. }
            | Family::PhoenixM { .. }
            | Family::FractionalMultibrot { .. } => *family,
        }
    }

    /// The plane point this view reads for a sample at `pixel` of `frame`.
    pub fn point(&self, family: &Family, frame: &Viewport, pixel: Complex<f64>) -> Complex<f64> {
        // `libm`, never `f64::sin`/`cos`: those are the platform's maths library, which
        // differs in the last bit between targets (the MSVC runtime's `sin` of 137° is one
        // ulp off the pure-Rust one a `wasm32` build gets), and a view's point one ulp
        // apart moves pixels at a deep seat. One implementation on every target keeps the
        // module's moved views the native's bits.
        let radians = self.turn.to_radians();
        let turn = Complex::new(
            self.zoom * libm::cos(radians),
            self.zoom * libm::sin(radians),
        );
        let shift = Complex::new(self.shift[0], self.shift[1]) * frame.width;
        let moved = frame.center + turn * (pixel - frame.center) + shift;
        match family.pixel_is_z0() {
            true => moved,
            false => moved + Complex::new(self.c[0], self.c[1]),
        }
    }

    pub(crate) fn is_valid(&self) -> bool {
        self.turn.is_finite()
            && self.zoom.is_finite()
            && self.zoom > 0.0
            && self.shift.iter().chain(&self.c).all(|v| v.is_finite())
    }
}

/// The one channel that is not read off the orbit: how **near** each sample is to
/// a point of the frame — its distance in frame heights, negated, so a circle is
/// round at any aspect and the frame's stretch puts the core at 1 and the farthest
/// corner at 0, the end most maps keep their light colours at.
///
/// A picture whose hue and brightness fall away from a core — a whirl around a
/// bright centre — is coloured by *where* a sample is as much as by what its orbit
/// did, and no field says that: the smooth count is as high on every arm's edge as
/// at the core. Defined on every sample, inside the set too.
#[derive(Clone, Copy, Debug, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields, default)]
pub struct Radial {
    /// The core, as fractions of the frame from its top-left corner.
    pub center: [f64; 2],
}

impl Default for Radial {
    fn default() -> Radial {
        Radial { center: [0.5, 0.5] }
    }
}

/// The one channel a style reads **inside** the set: `−ln min|zₙ|` over the first
/// `iterations` steps of an orbit that never escaped, with its own gradient.
///
/// The smooth count says nothing inside, so a style that left the inside to a flat
/// colour drew every bulb as a hole. The closest approach to the critical point is
/// what an interior orbit does have: it climbs without bound towards each preimage
/// of a superattracting cycle's nucleus, so its level sets are the nested rings an
/// interior "atom" colouring shows, and it is differentiable — the gradient comes
/// from `z` and `dz` at the step the minimum was taken, exactly as the smooth
/// count's does at the escape. `NaN` on every sample that escaped.
///
/// It costs a second orbit, run only for interior samples and only this far.
#[derive(Clone, Copy, Debug, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields, default)]
pub struct Inside {
    pub iterations: u32,
}

impl Default for Inside {
    fn default() -> Inside {
        Inside { iterations: 1000 }
    }
}

/// The **bubble** trap: the disc `|z − center| < radius`, read at the step the orbit
/// enters it for the `hit`-th time.
///
/// The circle trap ([`FieldSpec::TrapCircle`]) keeps the orbit's closest pass to a
/// circle, which draws rings that cross and merge. Reading the disc at an **entry**
/// draws discs instead: the samples whose orbit first lands in the disc at step `n`
/// are a conformal preimage of the disc under `n` steps, so each is a round bubble,
/// and the bubbles of every later step fill the gaps the earlier ones leave — a
/// circle packing, the smallest crowding into the cusps where two meet. Within one
/// bubble, `z` at the entry runs over the whole disc, so `1 − |z − center|/radius`
/// is a dome over it (`height`), its angle a set of rays from its middle (`angle`),
/// and the step a number per bubble (`step`). A later `hit` is the same disc
/// entered again after the orbit left it: a packing of smaller bubbles *inside*
/// each bubble of the hit before.
///
/// Its own loop, like [`Inside`]'s, because the gradient needs `dz` at the chosen
/// step; it stops at the entry, so a sample's cost is its step, not the cap. `NaN`
/// on a sample whose orbit escapes or runs out of steps before the entry.
#[derive(Clone, Copy, Debug, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields, default)]
pub struct Bubble {
    /// The disc's centre, a point of the orbit's plane `[re, im]`.
    pub center: [f64; 2],
    pub radius: f64,
    /// Which entry: 1 is the first time the orbit lands in the disc.
    pub hit: u32,
    pub read: BubbleRead,
    /// Repeat the disc on a square lattice of this spacing through `center`, so the
    /// trap is every disc `|z − center − spacing·(j + ik)| < radius`. One disc is a
    /// target an orbit can miss for good; a lattice of them is one almost every orbit
    /// lands in sooner or later, so the bubbles fill the frame. Absent: the one disc.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub spacing: Option<f64>,
    /// Read only orbits that escape: inside the set the channel is `NaN`. A bounded
    /// orbit falls into its attracting cycle, and where that cycle sits in a disc,
    /// every sample of the basin enters it — one smeared bubble over the whole
    /// component rather than a packing, which the inside channel paints better.
    #[serde(skip_serializing_if = "std::ops::Not::not")]
    pub escaped: bool,
    /// The largest bubble drawn, as a fraction of the frame's width: an entry whose
    /// disc pulls back larger than that (`radius / |dz| > largest · width`, `dz` the
    /// orbit's derivative in the pixel) is passed over, not counted. Deep in a zoom
    /// every early step's disc pulls back far larger than the frame and draws one
    /// straight edge across it; with this the packing starts at a frame-relative size
    /// wherever the frame is, as a glow's `falloff` does. Absent: every entry counts.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub largest: Option<f64>,
    /// The smallest shape drawn, as a fraction of the frame's width: the read ends,
    /// `NaN`, at the first counted entry whose shape pulls back smaller than that
    /// (`radius / |dz| < smallest · width`), and the sample is left to the layers
    /// beneath. Entries only shrink along an orbit, so this is where the trap's
    /// detail stops: the shapes stay large and solid, and what the frame holds finer
    /// than the bound is whatever is under them. Absent: no bound.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub smallest: Option<f64>,
    /// A share in (0, 1]: thin each entry's `height` to 0 as its shape nears a bound,
    /// as a stroke thins:
    /// from `(1 − fade)·largest` up to `largest`, and from `(1 + fade)·smallest` down
    /// to `smallest` (`size` the entry's `radius / (|dz|·width)`). An entry read stops
    /// at a bound all at once, so where `largest` passes over an entry a neighbour
    /// reading the next one meets it at a seam; faded, the shapes come and go softly,
    /// and layers of several `hit`s laid additively draw each shape whole. Absent: no
    /// fade.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub fade: Option<f64>,
    /// The **face**: a smaller disc inside each bubble, internally tangent to its rim,
    /// its centre moved from the bubble's by `shift` (a vector in radii, of length
    /// below 1) and its radius `(1 − |shift|)·radius`. What the `crescent` read paints
    /// is the lune between the two: widest opposite the shift, nothing where the face
    /// touches the rim. The shift is in the disc's own plane, so each bubble's pullback
    /// turns it by its own `arg dz`: the crescents face every way. Absent: no face.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub shift: Option<[f64; 2]>,
    /// The trap's shape: the disc, or the **strip** `|Im((z − center)·e^{−i·tilt})| <
    /// radius` about the line through `center` at `tilt`, the line trap read at an
    /// entry. Where a disc pulls back round, a strip pulls back through each critical
    /// point of the iterate as a cross of arms tapering to points, so its entries are
    /// pointed blades radiating from where they meet. With `spacing` the strip repeats
    /// as parallel lines `spacing` apart. A strip has no face and no angle.
    #[serde(skip_serializing_if = "BubbleShape::is_disc")]
    pub shape: BubbleShape,
    /// The direction, in degrees, that the `across` read is measured across (and the
    /// strip's line runs along): 0 is the real axis.
    #[serde(skip_serializing_if = "is_zero")]
    pub tilt: f64,
}

fn is_zero(value: &f64) -> bool {
    *value == 0.0
}

/// A bubble trap's shape.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum BubbleShape {
    #[default]
    Disc,
    Strip,
}

impl BubbleShape {
    fn is_disc(&self) -> bool {
        *self == BubbleShape::Disc
    }
}

impl Default for Bubble {
    fn default() -> Bubble {
        Bubble {
            center: [0.0, 0.0],
            radius: 1.0,
            hit: 1,
            read: BubbleRead::Height,
            spacing: None,
            escaped: false,
            largest: None,
            smallest: None,
            fade: None,
            shift: None,
            shape: BubbleShape::Disc,
            tilt: 0.0,
        }
    }
}

impl Bubble {
    /// The loop this reads: every read of one disc and hit shares it when the rest of
    /// their members match, `fade` too (it weights the height alone, but the loop lays
    /// it on the entry): a step read beside a faded height shares its loop only when it
    /// carries the same `fade`.
    fn trap(&self) -> Bubble {
        Bubble {
            read: BubbleRead::Height,
            ..*self
        }
    }
}

/// What a bubble channel reads off the entry.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum BubbleRead {
    /// `1 − |z − center|/radius`: 1 at the bubble's middle, 0 at its rim. Its
    /// gradient points inwards, so a light at `period` 2 lights each bubble as a
    /// hemisphere, and a glow on it inverted is a bright rim.
    #[default]
    Height,
    /// The step of the entry: one number per bubble, larger for the smaller
    /// bubbles in the cusps.
    Step,
    /// The angle of `z − center` at the entry, as a fraction of a turn: rays from
    /// each bubble's middle, which a sheet cuts into a star.
    Angle,
    /// Across the lune between the rim and the face ([`Bubble::shift`]): 0 at the
    /// face's edge, 1 at the rim, `NaN` on the face. Its gradient points across the
    /// band towards the rim, so a light lights each lune as a curved band — on the
    /// early, large bubbles a ribbon sweeping the frame.
    Crescent,
    /// Across the shape, perpendicular to [`Bubble::tilt`]: 0 at one edge, 1 at the
    /// other (`(v/radius + 1)/2`, `v` the offset's component across). Its gradient is
    /// one direction over the whole shape, pulled back through `dz`, so a light on it
    /// shades each strip's blade from one edge to the other, as brushed metal.
    Across,
}

/// How many reads a bubble loop has, one lane each.
const BUBBLE_READS: usize = 5;

/// The **field-lines** channel: which way the orbit was heading where it crossed a
/// circle of its own, outside the set and inside it.
///
/// The escape angle ([`FieldSpec::Decomposition`]) is read at the engine's bailout,
/// `2¹⁶`, where `zₙ` is so far out that its angle has turned `2ⁿ` times round each
/// band: the frame fills with straight rays crowding into moiré. Read the angle where
/// the orbit **first leaves `|z| < radius`** with `radius` a few units instead, and each
/// band's level lines are the pullbacks of rays through a circle the orbit crosses
/// slowly: fine curves fanning out of the points that map to `0`, cut into sectors by
/// the band seams, which is what a "field lines" render draws.
///
/// **Inside**, an orbit falling into an attracting cycle is read the same way at its
/// **arrival**: the first step it comes within `arrive` of a point of the cycle, at the
/// angle of `z − w` there. Every interior cell then holds the pullback of a disc of
/// rays round its centre, turned by the cycle's multiplier at each step, so a spiral
/// multiplier draws a pinwheel of lines into each cell. The cycle is found per sample:
/// `settle` steps, then the first repeat within [`LINES_LONGEST_CYCLE`] steps; an orbit
/// that never repeats (a parabolic or Siegel point, a cap reached first) has no lines.
///
/// `read` is `angle` (a fraction of a turn, so a palette at many `cycles` or a sheet at
/// a small `period` cuts it into lines) or `step` (the crossing's step: one number per
/// band or ring, for a tone per sector). `side` keeps one half of the frame. Its own
/// loop, stopping at the crossing outside; inside, two orbits of `settle` steps. It has
/// no gradient, so a `light` cannot read it.
#[derive(Clone, Copy, Debug, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields, default)]
pub struct Lines {
    /// The circle an escaping orbit is read leaving, about `0`.
    pub radius: f64,
    /// How near a point of its cycle a bounded orbit is read arriving.
    pub arrive: f64,
    /// Steps a bounded orbit runs before its cycle is read, and the most its arrival may take.
    pub settle: u32,
    /// Turns the angle by `twist·ln(|z| / radius)` radians outside (`ln(|z − w| / arrive)`
    /// inside): the crossing's `|z|` runs across each band from the circle outwards, so
    /// a twist bends every band's lines into arcs that sweep round it, and inside, at
    /// `−arg λ / ln|λ|` for the cycle's multiplier `λ` (`|λ| < 1`, so the same sign as
    /// `arg λ`), it lines the rings up into one log spiral per line. 0 leaves the
    /// straight pullbacks.
    pub twist: f64,
    /// Outside only: divide the angle by `divide^step`. Each band's angle turns `dⁿ`
    /// times round the set (`d` the degree), so at `divide` 1 every band holds twice the
    /// lines of the band outside it (at degree 2) and the bands near the set average
    /// into flat tone; at `divide = d` every band holds the same number of lines, which
    /// thin out towards the set instead. A sheet's `period` cuts the divided value; a
    /// palette's stretch would be spent on the outermost band, so lines take a sheet.
    pub divide: f64,
    pub read: LinesRead,
    pub side: Side,
}

impl Default for Lines {
    fn default() -> Lines {
        Lines {
            radius: 4.0,
            arrive: 0.05,
            settle: 1000,
            twist: 0.0,
            divide: 1.0,
            read: LinesRead::Angle,
            side: Side::Both,
        }
    }
}

impl Lines {
    /// The loop this reads: both reads of one circle share it.
    fn trap(&self) -> Lines {
        Lines {
            read: LinesRead::Angle,
            ..*self
        }
    }
}

/// What the field-lines channel reads at the crossing.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum LinesRead {
    /// The direction of `z` (outside) or of `z − w` (inside), a fraction of a turn.
    #[default]
    Angle,
    /// The step of the crossing.
    Step,
}

/// Which samples a field-lines channel reads.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Side {
    #[default]
    Both,
    /// Only orbits that escape.
    Outside,
    /// Only orbits that never escape.
    Inside,
}

/// The longest cycle the field-lines channel looks for inside the set.
pub(crate) const LINES_LONGEST_CYCLE: u32 = 64;

/// The field-lines channel's two reads, `[angle, step]`, for one orbit, or `None`
/// where it has none: see [`Lines`]. `escaped` is the escape loop's verdict.
pub(crate) fn lines(
    family: &Family,
    pixel: Complex<f64>,
    escaped: bool,
    trap: &Lines,
) -> Option<[f64; 2]> {
    let turn = |w: Complex<f64>, scale: f64| {
        // An arrival exactly on the cycle point has no length to bend by.
        let bend = match (trap.twist, w.norm()) {
            (0.0, _) | (_, 0.0) => 0.0,
            (twist, length) => twist * (length / scale).ln(),
        };
        ((w.arg() + bend) / std::f64::consts::TAU).rem_euclid(1.0)
    };
    let (mut z, mut z_prev, c) = family.seed(pixel);
    if escaped {
        // The orbit passed the bailout, and `radius` is below it (`Style::validate`), so
        // it crosses the circle within the escape loop's own steps.
        let radius_sq = trap.radius * trap.radius;
        let mut step = 0u32;
        while z.norm_sqr() < radius_sq {
            let next = family.step(z, z_prev, c);
            (z_prev, z) = (z, next);
            step += 1;
            if z.norm_sqr().is_nan() || step == u32::MAX {
                return None;
            }
        }
        let angle = match trap.divide {
            1.0 => turn(z, trap.radius),
            divide => turn(z, trap.radius) / divide.powi(step as i32),
        };
        return Some([angle, step as f64]);
    }
    // Settle on the cycle, then find its length.
    for _ in 0..trap.settle {
        let next = family.step(z, z_prev, c);
        (z_prev, z) = (z, next);
    }
    let tolerance = 1e-9 * z.norm().max(1.0);
    let anchor = z;
    let mut cycle = Vec::with_capacity(LINES_LONGEST_CYCLE as usize);
    let (mut w, mut w_prev) = (z, z_prev);
    for _ in 0..LINES_LONGEST_CYCLE {
        cycle.push(w);
        let next = family.step(w, w_prev, c);
        (w_prev, w) = (w, next);
        if (w - anchor).norm() < tolerance {
            break;
        }
    }
    if !(w - anchor).norm().is_finite() || (w - anchor).norm() >= tolerance {
        return None;
    }
    // Run the orbit again and read its arrival within `arrive` of a point of the cycle.
    let (mut z, mut z_prev, c) = family.seed(pixel);
    let arrive_sq = trap.arrive * trap.arrive;
    for step in 0..=trap.settle {
        if let Some(point) = cycle
            .iter()
            .find(|&&point| (z - point).norm_sqr() < arrive_sq)
        {
            return Some([turn(z - point, trap.arrive), step as f64]);
        }
        let next = family.step(z, z_prev, c);
        (z_prev, z) = (z, next);
    }
    None
}

/// The **stroke** trap: a curve of the orbit's plane (a line or a circle) drawn as a
/// pen stroke along every pullback of it, each stroke one weight along its length.
///
/// A trap read in the orbit's plane ([`Bubble`]'s strip, [`FieldSpec::TrapCross`]) is
/// as wide in the frame as `1/|dz|` makes it, so a line pulls back as blades that
/// swell and pinch along their length and vanish where the derivative is large: no
/// stroke is thin along its whole pullback. Here the distance to the curve is taken
/// **in the frame**: at step `n` the orbit is `t` from the curve, which is
/// `t / |dzₙ|` in the pixel to first order, so `s = t / (|dzₙ|·w)` frame widths
/// (`w` the frame's width in the plane). The curve's own size there is
/// `S = radius / (|dzₙ|·w)` frame widths, and the stroke's half-width is
/// `width · S^taper`: at `taper` 0 every pullback is a hairline of one width, at 1 it
/// is the plane trap again, and between the two a frame-wide curve is a thick tube
/// and its small copies thin towards hairlines. The read is the nearest stroke over
/// the steps, `d = min s / (width · S^taper)`, in half-widths.
///
/// A line pulls back through each critical point of the iterate as a cross of arms,
/// so its strokes are stars joined by long curves; a circle pulls back as closed
/// loops (hearts and petals where it passes a critical value). Its own loop with
/// `dz`, stopping once `steps` steps were read. `NaN` where none was.
#[derive(Clone, Copy, Debug, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields, default)]
pub struct Stroke {
    pub shape: StrokeShape,
    /// A point of the line, or the circle's centre: a point of the orbit's plane.
    pub center: [f64; 2],
    /// Measure `center` from the orbit's `c` instead of from `0`. A line through the
    /// critical value pulls back through the critical point as a cross, so on a
    /// Julia set every preimage of `0` is a star of strokes; a line that misses it
    /// pulls back as hyperbolas that never meet.
    #[serde(skip_serializing_if = "std::ops::Not::not")]
    pub on_c: bool,
    /// The circle's radius, and for either shape the length the curve's size in the
    /// frame is counted from.
    pub radius: f64,
    /// The line's direction, in degrees: 0 is the real axis.
    pub tilt: f64,
    /// The half-width, in frame widths, of a stroke whose curve is one frame wide.
    pub width: f64,
    /// How a stroke's weight follows its curve's size, in `[0, 1]`.
    pub taper: f64,
    /// The least a step is counted as stretching the plane (0: the derivative as it
    /// is). Where strokes cross, at a critical point of the iterate, the derivative
    /// is 0 and the curve's size has no bound; with a floor the crossing is a round
    /// **node** the strokes run out of, larger for a larger floor.
    pub node: f64,
    /// A step whose curve is larger than this many frame widths is passed over: deep
    /// in a zoom every early step's curve is one straight edge across the frame.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub largest: Option<f64>,
    /// A step whose curve is smaller than this many frame widths is passed over, so
    /// the strokes stop at a size instead of filling the field with lace.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub smallest: Option<f64>,
    /// The most steps read: those whose curve is within the two bounds, counted from
    /// the first. The loop ends there, at the escape, or at the frame's `maxiter`,
    /// which a bounded orbit whose curves stay out of the bounds runs whole.
    pub steps: u32,
    pub read: StrokeRead,
    pub side: Side,
}

impl Default for Stroke {
    fn default() -> Stroke {
        Stroke {
            shape: StrokeShape::Line,
            center: [0.0, 0.0],
            on_c: false,
            radius: 1.0,
            tilt: 0.0,
            width: 0.004,
            taper: 0.5,
            node: 0.0,
            largest: None,
            smallest: None,
            steps: 256,
            read: StrokeRead::Height,
            side: Side::Both,
        }
    }
}

impl Stroke {
    /// The loop this reads: every read of one curve shares it.
    fn trap(&self) -> Stroke {
        Stroke {
            read: StrokeRead::Height,
            ..*self
        }
    }

    fn is_valid(&self) -> bool {
        let positive = |v: f64| v.is_finite() && v > 0.0;
        self.center.iter().all(|c| c.is_finite())
            && positive(self.radius)
            && self.tilt.is_finite()
            && positive(self.width)
            && (0.0..=1.0).contains(&self.taper)
            && self.node.is_finite()
            && self.node >= 0.0
            && self.largest.is_none_or(positive)
            && self.smallest.is_none_or(positive)
            && self.steps >= 1
    }
}

/// A stroke trap's curve.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum StrokeShape {
    /// The line through `center` at `tilt`.
    #[default]
    Line,
    /// The circle `|z − center| = radius`.
    Circle,
}

/// What a stroke channel reads off the nearest stroke. Every read but `step` is
/// already a position in `[0, 1]`, taken as it is by a glow, a light, an unranked
/// sheet and a mask; a palette layer and a ranked sheet spend it over the frame as
/// they do any channel.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum StrokeRead {
    /// `1 − d` on the stroke (`d < 1`), `NaN` off it: 1 on the curve, 0 at the
    /// stroke's edge. Its gradient points at the curve, so a light at `period` 2
    /// lights each stroke as a tube.
    #[default]
    Height,
    /// The step of the nearest stroke, on the stroke only.
    Step,
    /// `exp(−d)` wherever a step was read: 1 on the curve, falling off by the
    /// stroke's own half-width, so a thick stroke glows wide and a hairline narrow.
    Glow,
    /// Across the stroke, 0 at one edge and 1 at the other (`(±d + 1)/2`, the sign
    /// the side of the curve the orbit is on), on the stroke only.
    Across,
}

/// How many reads a stroke loop has, one lane each.
const STROKE_READS: usize = 4;

/// The nearest stroke of one orbit: see [`Stroke`].
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Nearest {
    pub step: u32,
    /// The distance to the curve in half-widths, signed by the side of the curve.
    pub distance: f64,
    /// The unit direction of the orbit's plane towards the curve at that step.
    toward: Complex<f64>,
    derivative: Complex<f64>,
}

impl Nearest {
    /// The four reads, in [`StrokeRead`]'s order.
    pub fn reads(&self) -> [f64; STROKE_READS] {
        let d = self.distance.abs();
        let on = d < 1.0;
        [
            if on { 1.0 - d } else { f64::NAN },
            if on { self.step as f64 } else { f64::NAN },
            (-d).exp(),
            if on {
                (self.distance + 1.0) / 2.0
            } else {
                f64::NAN
            },
        ]
    }

    /// The unit direction the height climbs in the pixel: towards the curve.
    pub fn uphill(&self) -> Option<[f64; 2]> {
        pulled_back(self.derivative, self.toward)
    }
}

/// The nearest stroke of `trap` to the orbit of `pixel` over its first steps, or
/// `None` where no step was read. `width` is the frame's width in the plane and
/// `scale` what a pre-map (a projection, a stir) multiplies a frame length by there.
#[cfg(test)]
pub(crate) fn stroke(
    family: &Family,
    pixel: Complex<f64>,
    maxiter: u32,
    trap: &Stroke,
    width: f64,
    scale: f64,
) -> Option<Nearest> {
    strokes(family, pixel, maxiter, &[trap], width, scale)[0]
}

/// The nearest stroke of each of several traps over one orbit, in `traps`' order: the
/// same bits as one loop per trap. The orbit and its derivative are the
/// loop's cost, and every pen reads the same ones, so a stack of several curves (a mesh
/// of tilts) iterates each sample once rather than once per curve; a pen whose steps are
/// read stops reading, and the loop ends when every pen has or the orbit escapes.
pub(crate) fn strokes(
    family: &Family,
    pixel: Complex<f64>,
    maxiter: u32,
    traps: &[&Stroke],
    width: f64,
    scale: f64,
) -> Vec<Option<Nearest>> {
    let (mut z, mut z_prev, c) = family.seed(pixel);
    let (mut dz, mut dz_prev) = family.derivative_seed();
    let bailout_sq = iterate::BAILOUT * iterate::BAILOUT;
    let mut pens: Vec<Pen> = traps.iter().map(|trap| Pen::new(trap, c)).collect();
    let mut open = pens.len();
    let on_c_plane = !family.pixel_is_z0();
    for step in 1..=maxiter {
        if open == 0 {
            break;
        }
        let next = family.derivative_step(z, dz, dz_prev);
        dz_prev = dz;
        dz = next;
        let next = family.step(z, z_prev, c);
        z_prev = z;
        z = next;
        let magnitude_sq = z.norm_sqr();
        if magnitude_sq > bailout_sq || magnitude_sq.is_nan() {
            break;
        }
        let (dz_norm, dz_prev_norm) = (dz.norm(), dz_prev.norm());
        for pen in pens.iter_mut() {
            if pen.read == pen.trap.steps {
                continue;
            }
            pen.visit(step, z, dz, dz_norm, dz_prev_norm, on_c_plane, width, scale);
            if pen.read == pen.trap.steps {
                open -= 1;
            }
        }
    }
    pens.into_iter().map(|pen| pen.best).collect()
}

/// One stroke trap's running read over a shared orbit ([`strokes`]).
struct Pen<'a> {
    trap: &'a Stroke,
    center: Complex<f64>,
    across: Complex<f64>,
    largest: f64,
    smallest: f64,
    best: Option<Nearest>,
    read: u32,
    first_entering: Option<f64>,
}

impl<'a> Pen<'a> {
    fn new(trap: &'a Stroke, c: Complex<f64>) -> Pen<'a> {
        let center = Complex::new(trap.center[0], trap.center[1]);
        Pen {
            trap,
            center: if trap.on_c { center + c } else { center },
            across: Complex::from_polar(1.0, trap.tilt.to_radians()) * Complex::i(),
            largest: trap.largest.unwrap_or(f64::INFINITY),
            smallest: trap.smallest.unwrap_or(0.0),
            best: None,
            read: 0,
            first_entering: None,
        }
    }

    /// Read one step of the orbit: `z` and `dz` after `step` steps, and the norms of
    /// `dz` and the step before's.
    #[allow(clippy::too_many_arguments)]
    fn visit(
        &mut self,
        step: u32,
        z: Complex<f64>,
        dz: Complex<f64>,
        dz_norm: f64,
        dz_prev_norm: f64,
        on_c_plane: bool,
        width: f64,
        scale: f64,
    ) {
        let trap = self.trap;
        let (largest, smallest, center, across) =
            (self.largest, self.smallest, self.center, self.across);
        // On a parameter plane `z₁` is `c` itself: a curve through `c` is the whole frame.
        if step == 1 && trap.on_c && on_c_plane {
            return;
        }
        // The curve's size in the frame at this step, in frame widths, a step counted
        // as stretching the plane by `node` at least: at a critical point of the
        // iterate, where `dz` is 0 and the strokes cross, the size stays the step
        // before's and the distance flattens, so the crossing swells into a node.
        let stretch = dz_norm.max(trap.node * dz_prev_norm);
        let size = trap.radius * scale / (stretch * width);
        if !(size.is_finite() && size <= largest && size >= smallest) {
            return;
        }
        self.read += 1;
        let read = self.read;
        // A stroke thins to nothing as its curve nears either bound, and the last
        // step read thins as the first fills out, so no stroke ends at a cut: the
        // read is continuous across the lines where a step enters or leaves.
        let (entering, bounded) = match largest.is_finite() {
            true => (
                ((largest - size) / (STROKE_FADE * largest)).clamp(0.0, 1.0),
                true,
            ),
            false => (1.0, false),
        };
        let leaving = match smallest > 0.0 {
            true => ((size - smallest) / (STROKE_FADE * smallest)).clamp(0.0, 1.0),
            false => 1.0,
        };
        let first = *self
            .first_entering
            .get_or_insert(if bounded { entering } else { 0.0 });
        let weight = if read == trap.steps && read > 1 {
            entering.min(leaving) * (1.0 - first)
        } else {
            entering.min(leaving)
        };
        if weight <= 0.0 || weight.is_nan() {
            return;
        }
        let offset = z - center;
        // The signed distance to the curve, and the unit direction away from it.
        let (signed, outward) = match trap.shape {
            StrokeShape::Line => ((offset * across.conj()).re, across),
            StrokeShape::Circle => {
                let length = offset.norm();
                if length == 0.0 {
                    return;
                }
                (length - trap.radius, offset / length)
            }
        };
        // `S^(1 − taper)`, by a square root where it is one: the common tapers then
        // read the same bits under any maths library.
        let spread = match trap.taper {
            1.0 => 1.0,
            0.0 => size,
            0.5 => size.sqrt(),
            taper => size.powf(1.0 - taper),
        };
        let distance = signed / trap.radius * spread / (trap.width * weight);
        if self
            .best
            .is_none_or(|best| distance.abs() < best.distance.abs())
        {
            self.best = Some(Nearest {
                step,
                distance,
                toward: -outward * signed.signum(),
                derivative: dz,
            });
        }
    }
}

/// The share of a bound over which a stroke thins to nothing as its curve nears it.
const STROKE_FADE: f64 = 0.25;

/// Which lane a source reads.
#[derive(Clone, Copy, Debug, PartialEq)]
enum Key {
    Field(FieldSpec),
    Viewed(FieldSpec, View),
    Inside,
    Radial([f64; 2]),
    Bubble(Bubble),
    Lines(Lines),
    Stroke(Stroke),
}

impl Source {
    fn key(&self) -> Key {
        match (
            self.field,
            self.radial,
            self.bubble,
            self.lines,
            self.stroke,
        ) {
            (Some(field), _, _, _, _) => match self.view {
                Some(view) => Key::Viewed(field, view),
                None => Key::Field(field),
            },
            (None, Some(radial), _, _, _) => Key::Radial(radial.center),
            (None, None, Some(bubble), _, _) => Key::Bubble(bubble),
            (None, None, None, Some(lines), _) => Key::Lines(lines),
            (None, None, None, None, Some(stroke)) => Key::Stroke(stroke),
            (None, None, None, None, None) => Key::Inside,
        }
    }

    /// The frame-wide stretch of this channel's lane; a stroke's reads but `step` are
    /// positions already.
    fn stretch(&self, lane: &[f32]) -> Stretch {
        match self.stroke {
            Some(stroke) if stroke.read != StrokeRead::Step => Stretch::UNIT,
            _ => Stretch::over(lane.iter().map(|&v| v as f64)),
        }
    }
}

/// A colour a layer paints with: a literal sRGB hex, or a position on the map.
///
/// The map position is what lets a style follow whatever palette it is given — a
/// glow that is "the map's far end" stays in key with any map, where a literal
/// white is the same white under all of them.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case", deny_unknown_fields)]
pub enum Paint {
    Rgb(String),
    Palette(f64),
}

/// What a layer does.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Kind {
    Palette,
    Light,
    Glow,
    Pattern,
    Sheet,
}

/// One layer of the stack. Which members a kind takes is checked in
/// [`Style::validate`], so a member given to a kind that ignores it is refused
/// rather than silently dropped.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Layer {
    pub kind: Kind,
    #[serde(default = "normal")]
    pub blend: Blend,
    #[serde(default = "one")]
    pub opacity: f64,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub mask: Option<Mask>,
    /// The channel the layer reads: the palette position, the light's height,
    /// the glow's alpha. Not on a pattern.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub channel: Option<Source>,
    /// `palette` only: where on the map the channel lands.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub palette: Option<Palette>,
    /// `light` only.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub light: Option<Light>,
    /// `glow` and `pattern`: what they paint.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub color: Option<Paint>,
    /// `glow` only: the alpha is the channel's position to this power.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub power: Option<f64>,
    /// `glow` on the distance estimate only: read the channel as a length rather
    /// than a frame-wide stretch, its position `exp(−d / falloff)` with `d` the
    /// distance to the set in frame widths ([`falloff`]).
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub falloff: Option<f64>,
    /// `pattern` only.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub checker: Option<Checker>,
    /// `sheet` only.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub sheet: Option<Sheet>,
    /// `palette` only: a second channel that bends where on the map the first lands.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub warp: Option<Warp>,
}

impl Layer {
    /// Every channel the layer reads: its own, its mask's and its warp's.
    fn sources(&self) -> impl Iterator<Item = &Source> {
        self.channel
            .iter()
            .chain(self.mask.iter().map(|m| &m.channel))
            .chain(self.warp.iter().map(|w| &w.channel))
    }
}

/// A palette layer's position bent by a second channel: the warp channel's rank in
/// the frame, centred on 0, times `amount`, is added to the position before the map
/// is read (and the sum clamped to `[0, 1]`).
///
/// A palette laid along the radial channel draws concentric rings of the map, which
/// with the map a style was fitted to is a glow, and with a map whose colours are not
/// in lightness order is a target. Bending the position by the structure — the
/// smooth count, the distance estimate — makes the rings follow the arms, so the hue
/// still falls away from the core but along the picture's own shapes.
#[derive(Clone, Copy, Debug, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Warp {
    pub channel: Source,
    pub amount: f64,
}

/// A stack of translucent sheets cut from one channel: the field read as nested
/// shells, each a faint film whose far edge is a bright rim.
///
/// The channel's position is cut into `bands` equal steps, offset by `phase` (in
/// bands). Across each step `p` runs `0 → 1`, and the sheet's alpha is
/// `fill·p + (1 − fill)·exp(−(1 − p)/edge)`: a face that rises gently across the
/// step, a rim at full at its far edge, and a drop to the next sheet's face — a
/// scooped cavity under a lit lip. One band of an inverted channel is a glow that
/// falls off exponentially from wherever the channel is lowest. Where the field turns sharply the steps crowd together
/// and so do the rims, so the brightness lands on creases and edges and the flat
/// stretches stay dim; that is the whole of how the picture gets its glass webbing,
/// and several sheets on different channels, or one channel at different `bands`,
/// overlap into it. Without a `color` a sheet paints the stack beneath it, so under
/// `screen` it lightens in whatever hue the stack already has.
#[derive(Clone, Copy, Debug, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields, default)]
pub struct Sheet {
    pub bands: f64,
    pub phase: f64,
    /// The rim's width, as a fraction of a step.
    pub edge: f64,
    /// How far the face rises towards its rim, in `[0, 1]`: the face's alpha
    /// climbs linearly from 0 at its near edge to `fill`, the scoop.
    pub fill: f64,
    /// Cut the steps by the sample's rank in the frame (the default), so each
    /// sheet covers an equal share of the picture wherever the frame is; `false`
    /// cuts them by the channel's stretch, equal spans of value.
    pub rank: bool,
    /// Cut a step every `period` of the channel's **raw** value instead, neither
    /// rank nor stretch (and `bands` unread): see [`Light::period`].
    #[serde(skip_serializing_if = "Option::is_none")]
    pub period: Option<f64>,
}

impl Default for Sheet {
    fn default() -> Sheet {
        Sheet {
            bands: 8.0,
            phase: 0.0,
            edge: 0.08,
            fill: 0.05,
            rank: true,
            period: None,
        }
    }
}

/// Where in its step a raw value sits, for a layer cut every `period` of the
/// channel's own value: `value / period + phase`, wrapped into `[0, 1)`.
///
/// A frame-wide cut (the rank, the stretch) spends its steps over whatever range the
/// frame holds, so a view that runs ever deeper — the log-polar view, whose smooth
/// count climbs by the same amount every octave inwards, without end — gets its
/// steps smeared across the deep end. A cut in the value's own units is the same
/// at every octave: at `period` 1 on the smooth count, one step per escape step,
/// each step an equipotential ring, and the rings tile the self-similar view.
pub(crate) fn periodic(value: f64, period: f64, phase: f64) -> f64 {
    (value / period + phase).rem_euclid(1.0)
}

impl Sheet {
    /// The sheet's alpha at a channel position in `[0, 1]`.
    pub fn alpha(&self, position: f64) -> f64 {
        let x = position * self.bands + self.phase;
        // The top of the range is approached from below: a sample the stretch
        // clipped to exactly 1 sits on the last rim, not at the foot of a face the
        // wrap would otherwise start — which, on an inverted channel, is the line
        // the glow is brightest along.
        let p = if position >= 1.0 {
            1.0 - (-x).rem_euclid(1.0)
        } else {
            x.rem_euclid(1.0)
        };
        self.fill * p + (1.0 - self.fill) * (-(1.0 - p) / self.edge).exp()
    }
}

/// A glow's position at distance `d` from the set, both it and `width` in frame
/// widths: `exp(−d / width)`, 1 on the set and `1/e` one `width` away.
///
/// A frame-wide stretch of the distance estimate spends its range on whatever the
/// frame holds, so a frame with one far void and a frame of dense filigree draw
/// their threads at different widths, and the stretch's nearly-zero end crowds
/// every thread into the same few percent. Read as a length, the distance is the
/// same at every location and resolution: a thread is `width` of the frame wide,
/// its core at full and its halo falling off exponentially, the way a flame
/// fractal's luminous strands look. Two glows on the one channel at a hair's
/// `width` and a wide one draw the hot core and the bloom round it.
pub(crate) fn falloff(distance: f64, width: f64) -> f64 {
    (-distance.max(0.0) / width).exp()
}

/// A channel read as an extra alpha on a layer.
#[derive(Clone, Copy, Debug, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Mask {
    pub channel: Source,
    #[serde(default)]
    pub invert: bool,
    #[serde(default = "one")]
    pub power: f64,
}

/// A lit height field: the channel's position is the height, banded into rings.
///
/// The normal is never differenced off neighbours. Its direction in the plane is
/// the **gradient** channel — the way the smooth count climbs, read off `dz/z` —
/// and how far it tilts is a profile of the height: a `slope` that tilts every
/// sample the same way up the field, and a `rings` profile that is a cylinder's
/// cross-section across each of `bands` equal steps of the height, so each band
/// reads as a glass tube with its highlight on the side facing the light.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields, default)]
pub struct Light {
    /// Rings across the frame's height range.
    pub bands: f64,
    /// How much of the normal is the ring's tube, in `[0, 1]`; the rest is flat.
    pub rings: f64,
    /// A constant tilt up the field, so the stack reads as one rising surface.
    pub slope: f64,
    /// Where the light comes from, degrees anticlockwise from the plane's +x.
    pub azimuth: f64,
    /// And how high, degrees above the plane.
    pub elevation: f64,
    pub ambient: f64,
    pub diffuse: f64,
    pub specular: f64,
    pub shininess: f64,
    /// A Fresnel-like brightening where the surface turns away from the viewer.
    pub rim: f64,
    pub rim_power: f64,
    /// The highlight's colour. White when absent.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub highlight: Option<Paint>,
    /// Cut a ring every `period` of the channel's **raw** value instead of `bands`
    /// across the frame's stretch ([`periodic`]); the channel's curve and invert
    /// then shape the height within each ring. On the smooth count at 1, every
    /// ring is one escape step: equipotential tubes, the same at every depth.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub period: Option<f64>,
}

impl Default for Light {
    fn default() -> Light {
        Light {
            bands: 8.0,
            rings: 0.7,
            slope: 0.2,
            azimuth: 135.0,
            elevation: 45.0,
            ambient: 0.5,
            diffuse: 0.6,
            specular: 0.6,
            shininess: 30.0,
            rim: 0.0,
            rim_power: 3.0,
            highlight: None,
            period: None,
        }
    }
}

/// A checker over the escape: bands of the smooth count across, sectors of the
/// escape angle along — binary decomposition at `sectors: 2`.
#[derive(Clone, Copy, Debug, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields, default)]
pub struct Checker {
    /// Cells per unit of the smooth count, across the equipotentials.
    pub per_iteration: f64,
    /// Cells per turn of the escape angle, along the field lines.
    pub sectors: u32,
}

impl Default for Checker {
    fn default() -> Checker {
        Checker {
            per_iteration: 1.0,
            sectors: 2,
        }
    }
}

fn normal() -> Blend {
    Blend::Normal
}

fn one() -> f64 {
    1.0
}

impl Paint {
    pub(crate) fn linear(&self, colormap: &Colormap) -> [f64; 3] {
        match self {
            Paint::Rgb(hex) => parse_hex(hex)
                .map(|rgb| rgb.map(|c| srgb_to_linear(c as f64 / 255.0)))
                .unwrap_or([0.0; 3]),
            Paint::Palette(t) => colormap.lookup(*t),
        }
    }

    pub(crate) fn validate(&self, what: &str) -> Result<(), String> {
        match self {
            Paint::Rgb(hex) => parse_hex(hex)
                .map(|_| ())
                .ok_or_else(|| format!("{what}: '{hex}' is not a #rrggbb colour")),
            Paint::Palette(t) if !(0.0..=1.0).contains(t) => {
                Err(format!("{what}: a palette position is in [0, 1], got {t}"))
            }
            Paint::Palette(_) => Ok(()),
        }
    }
}

fn parse_hex(text: &str) -> Option<[u8; 3]> {
    let digits = text.strip_prefix('#')?;
    if digits.len() != 6 || !digits.is_ascii() {
        return None;
    }
    let byte = |at: usize| u8::from_str_radix(&digits[at..at + 2], 16).ok();
    Some([byte(0)?, byte(2)?, byte(4)?])
}

impl Style {
    /// Refuse a stack that would draw something other than what it says.
    pub fn validate(&self) -> Result<(), String> {
        if self.layers.is_empty() {
            return Err(format!("style '{}' has no layers", self.name));
        }
        if let Some(paint) = &self.interior {
            paint.validate("style interior")?;
        }
        if let Some(projection) = &self.projection {
            projection
                .validate()
                .map_err(|refusal| format!("style '{}': {refusal}", self.name))?;
        }
        if self.stir.len() > MAX_PASSES {
            return Err(format!(
                "style '{}': a stir is at most {MAX_PASSES} passes",
                self.name
            ));
        }
        for stir in &self.stir {
            stir.validate()
                .map_err(|refusal| format!("style '{}': {refusal}", self.name))?;
        }
        if let Some(tone) = &self.tone {
            if !(tone.median > 0.0 && tone.median < 1.0) {
                return Err(format!(
                    "style '{}': tone median is a lightness in (0, 1), got {}",
                    self.name, tone.median
                ));
            }
            if tone
                .p10
                .is_some_and(|p10| !(p10 >= 0.0 && p10 < tone.median))
            {
                return Err(format!(
                    "style '{}': tone p10 is a lightness in [0, median)",
                    self.name
                ));
            }
            if tone
                .log_density
                .is_some_and(|k| !(k.is_finite() && k > 0.0))
            {
                return Err(format!(
                    "style '{}': tone log_density is a positive gain",
                    self.name
                ));
            }
            if tone.tint.is_some_and(|t| !(0.0..=1.0).contains(&t)) {
                return Err(format!(
                    "style '{}': tone tint is a share in [0, 1]",
                    self.name
                ));
            }
            if tone.chroma.is_some_and(|t| !(0.0..=1.0).contains(&t)) {
                return Err(format!(
                    "style '{}': tone chroma is a share in [0, 1]",
                    self.name
                ));
            }
            if tone.ramps.as_ref().is_some_and(|ramps| {
                ramps.is_empty()
                    || ramps.iter().any(|points| {
                        points.is_empty() || points.iter().flatten().any(|v| !v.is_finite())
                    })
            }) {
                return Err(format!(
                    "style '{}': tone ramps are one or more lists of finite [L, a, b] points",
                    self.name
                ));
            }
            if tone
                .p90
                .is_some_and(|p90| !(p90 > tone.median && p90 < 1.0))
            {
                return Err(format!(
                    "style '{}': tone p90 is a lightness in (median, 1)",
                    self.name
                ));
            }
            if let Some(split) = &tone.split {
                self.validate_split(split)?;
            }
        }
        for pass in &self.post {
            pass.validate()
                .map_err(|refusal| format!("style '{}' post: {refusal}", self.name))?;
        }
        let mut sigmas = Vec::new();
        for (index, layer) in self.layers.iter().enumerate() {
            let at = format!("style '{}' layer {index} ({:?})", self.name, layer.kind);
            if !(0.0..=1.0).contains(&layer.opacity) {
                return Err(format!("{at}: opacity is in [0, 1], got {}", layer.opacity));
            }
            let period = (layer.light.as_ref().and_then(|light| light.period))
                .or(layer.sheet.and_then(|sheet| sheet.period));
            if period.is_some_and(|period| !(period.is_finite() && period > 0.0)) {
                return Err(format!(
                    "{at}: period is a positive number of the channel's units"
                ));
            }
            let allowed: &[&str] = match layer.kind {
                Kind::Palette => &["channel", "palette", "warp"],
                Kind::Light => &["channel", "light"],
                Kind::Glow => &["channel", "color", "power", "falloff"],
                Kind::Pattern => &["color", "checker"],
                Kind::Sheet => &["channel", "sheet", "color"],
            };
            for (name, present) in [
                ("channel", layer.channel.is_some()),
                ("palette", layer.palette.is_some()),
                ("light", layer.light.is_some()),
                ("color", layer.color.is_some()),
                ("power", layer.power.is_some()),
                ("falloff", layer.falloff.is_some()),
                ("checker", layer.checker.is_some()),
                ("sheet", layer.sheet.is_some()),
                ("warp", layer.warp.is_some()),
            ] {
                if present && !allowed.contains(&name) {
                    return Err(format!("{at}: a {:?} layer takes no '{name}'", layer.kind));
                }
            }
            if layer.kind != Kind::Pattern && layer.channel.is_none() {
                return Err(format!("{at}: needs a 'channel'"));
            }
            if matches!(layer.kind, Kind::Glow | Kind::Pattern) && layer.color.is_none() {
                return Err(format!("{at}: needs a 'color'"));
            }
            if let Some(color) = &layer.color {
                color.validate(&at)?;
            }
            if let Some(power) = layer.power {
                if !(power.is_finite() && power > 0.0) {
                    return Err(format!("{at}: power must be positive, got {power}"));
                }
            }
            if let Some(falloff) = layer.falloff {
                if !(falloff.is_finite() && falloff > 0.0) {
                    return Err(format!(
                        "{at}: falloff is a positive fraction of the frame width, got {falloff}"
                    ));
                }
                match layer.channel.and_then(|source| source.field) {
                    Some(FieldSpec::De { scale }) if scale.is_finite() && scale > 0.0 => {}
                    Some(FieldSpec::De { .. }) => {
                        return Err(format!(
                            "{at}: a falloff divides the estimate's scale out; it must be positive"
                        ));
                    }
                    _ => {
                        return Err(format!(
                            "{at}: a falloff reads a length, so its channel is the field 'de'"
                        ));
                    }
                }
            }
            if let Some(palette) = &layer.palette {
                palette.validate()?;
                if palette.bake != Bake::default() || palette.rolloff != Rolloff::None {
                    return Err(format!(
                        "{at}: mirror, reverse and rolloff are the spec's palette, not a \
                         layer's — the map is baked once for the whole stack"
                    ));
                }
                // A layer spends its map through the frame's leveled spend of the raw
                // channel: these members were parsed and then read wrongly (a lambda
                // measured the compressed field but placed the raw one, an absolute
                // scale clamped every smooth count to the map's end).
                if palette.scale != coloring::Scale::Leveled
                    || palette.lambda != 1.0
                    || palette.period != 1.0
                    || palette.knee.is_some()
                {
                    return Err(format!(
                        "{at}: a layer's palette is cycles, gamma, phase and transfer; \
                         scale, lambda, period and knee are a named mode's, not a layer's"
                    ));
                }
            }
            if layer.kind == Kind::Light {
                if layer.blend != Blend::Normal {
                    return Err(format!(
                        "{at}: a light layer relights the stack; its blend is normal"
                    ));
                }
                let light = layer.light.clone().unwrap_or_default();
                if !(light.bands.is_finite() && light.bands > 0.0) {
                    return Err(format!("{at}: bands must be positive"));
                }
                if !(0.0..=1.0).contains(&light.rings) {
                    return Err(format!("{at}: rings is in [0, 1]"));
                }
                if !(light.shininess > 0.0 && light.rim_power > 0.0) {
                    return Err(format!("{at}: shininess and rim_power must be positive"));
                }
                if let Some(paint) = &light.highlight {
                    paint.validate(&at)?;
                }
            }
            if let Some(checker) = layer.checker {
                if checker.sectors == 0
                    || !checker.per_iteration.is_finite()
                    || checker.per_iteration <= 0.0
                {
                    return Err(format!(
                        "{at}: a checker needs sectors >= 1 and per_iteration > 0"
                    ));
                }
            }
            if let Some(sheet) = layer.sheet {
                if !(sheet.bands.is_finite() && sheet.bands > 0.0)
                    || !(sheet.edge.is_finite() && sheet.edge > 0.0)
                    || !sheet.phase.is_finite()
                    || !(0.0..=1.0).contains(&sheet.fill)
                {
                    return Err(format!(
                        "{at}: a sheet needs bands > 0, edge > 0, a finite phase and fill in [0, 1]"
                    ));
                }
            }
            if layer.warp.is_some_and(|warp| !warp.amount.is_finite()) {
                return Err(format!("{at}: a warp's amount must be finite"));
            }
            if let Some(mask) = layer.mask {
                if !(mask.power.is_finite() && mask.power > 0.0) {
                    return Err(format!("{at}: mask power must be positive"));
                }
            }
            if layer.kind == Kind::Light
                && layer
                    .channel
                    .is_some_and(|s| s.radial.is_some() || s.lines.is_some())
            {
                return Err(format!(
                    "{at}: a light needs a channel with a gradient; radial has none, nor do lines"
                ));
            }
            // The one gradient a stroke loop keeps is the height's, which turns over at
            // the curve; `across` climbs straight through it.
            if layer.kind == Kind::Light
                && layer.channel.is_some_and(|s| {
                    s.stroke
                        .is_some_and(|stroke| stroke.read == StrokeRead::Across)
                })
            {
                return Err(format!(
                    "{at}: a light on a stroke reads its height, glow or step, not 'across'"
                ));
            }
            if layer.kind == Kind::Light && layer.channel.is_some_and(|s| s.view.is_some()) {
                return Err(format!(
                    "{at}: a light reads the frame's own gradient; its channel takes no 'view'"
                ));
            }
            for source in layer.sources() {
                if let Some(view) = source.view {
                    if source.field.is_none() {
                        return Err(format!("{at}: a 'view' moves a 'field' channel only"));
                    }
                    if !view.is_valid() {
                        return Err(format!(
                            "{at}: a view needs a finite turn, shift and c and a positive zoom"
                        ));
                    }
                }
                if let Some(stroke) = source.stroke {
                    let only = source.field.is_none()
                        && source.inside.is_none()
                        && source.radial.is_none()
                        && source.bubble.is_none()
                        && source.lines.is_none();
                    if !only {
                        return Err(format!(
                            "{at}: a channel names exactly one of 'field', 'inside', 'radial', \
                             'bubble', 'lines' and 'stroke'"
                        ));
                    }
                    if !stroke.is_valid() {
                        return Err(format!(
                            "{at}: a stroke needs a finite centre and tilt, a positive radius, \
                             width, largest and smallest, a taper in [0, 1], a node >= 0 and \
                             steps >= 1"
                        ));
                    }
                    continue;
                }
                if let Some(lines) = source.lines {
                    let only = source.field.is_none()
                        && source.inside.is_none()
                        && source.radial.is_none()
                        && source.bubble.is_none();
                    if !only {
                        return Err(format!(
                            "{at}: a channel names exactly one of 'field', 'inside', 'radial', \
                             'bubble', 'lines' and 'stroke'"
                        ));
                    }
                    if !(lines.radius.is_finite()
                        && lines.radius > 0.0
                        && lines.radius < iterate::BAILOUT
                        && lines.arrive.is_finite()
                        && lines.arrive > 0.0
                        && lines.settle >= 1
                        && lines.twist.is_finite()
                        && lines.divide.is_finite()
                        && lines.divide >= 1.0)
                    {
                        return Err(format!(
                            "{at}: lines need a radius in (0, the bailout), a positive arrive, \
                             settle >= 1, a finite twist and divide >= 1"
                        ));
                    }
                    continue;
                }
                match (source.field, source.inside, source.radial, source.bubble) {
                    (Some(_), None, None, None) => {}
                    (None, Some(inside), None, None) if inside.iterations > 0 => {}
                    (None, Some(_), None, None) => {
                        return Err(format!("{at}: inside needs iterations >= 1"));
                    }
                    (None, None, Some(radial), None)
                        if radial.center.iter().all(|c| c.is_finite()) => {}
                    (None, None, Some(_), None) => {
                        return Err(format!("{at}: a radial centre is two finite fractions"));
                    }
                    (None, None, None, Some(bubble))
                        if bubble.hit >= 1
                            && bubble.radius.is_finite()
                            && bubble.radius > 0.0
                            && bubble.center.iter().all(|c| c.is_finite())
                            && bubble.spacing.is_none_or(|s| s.is_finite() && s > 0.0)
                            && bubble.largest.is_none_or(|l| l.is_finite() && l > 0.0)
                            && bubble.smallest.is_none_or(|l| l.is_finite() && l > 0.0)
                            && bubble.fade.is_none_or(|f| f > 0.0 && f <= 1.0)
                            && bubble.shift.is_none_or(|[x, y]| {
                                let length = x.hypot(y);
                                length.is_finite() && length > 0.0 && length < 1.0
                            })
                            && (bubble.read != BubbleRead::Crescent || bubble.shift.is_some())
                            && bubble.tilt.is_finite()
                            && (bubble.shape == BubbleShape::Disc
                                || (bubble.shift.is_none()
                                    && bubble.read != BubbleRead::Angle)) => {}
                    (None, None, None, Some(_)) => {
                        return Err(format!(
                            "{at}: a bubble needs hit >= 1, a positive radius, spacing, largest and smallest, a fade in (0, 1], \
                             a finite centre and tilt, a shift of length in (0, 1), a shift to read \
                             a crescent, and no shift or angle on a strip"
                        ));
                    }
                    _ => {
                        return Err(format!(
                            "{at}: a channel names exactly one of 'field', 'inside', 'radial' \
                             and 'bubble'"
                        ));
                    }
                }
                match source.field.unwrap_or(FieldSpec::Smooth) {
                    FieldSpec::Itinerary { .. } => {
                        return Err(format!(
                            "{at}: itinerary is not a style channel — its value is an address \
                             whose deep digits a stretch through f32 would lose"
                        ));
                    }
                    FieldSpec::Threads { sigma } => sigmas.push(sigma),
                    _ => {}
                }
            }
        }
        // A pass's height joins the frame's loop, so it is held as a layer's channel is.
        for pass in &self.post {
            match pass.height().and_then(|height| height.field) {
                Some(FieldSpec::Itinerary { .. }) => {
                    return Err(format!(
                        "style '{}' post: a pass's height cannot be an itinerary",
                        self.name
                    ));
                }
                Some(FieldSpec::Threads { sigma }) => sigmas.push(sigma),
                _ => {}
            }
        }
        // One escape loop feeds every channel, and it accumulates one threads kernel.
        sigmas.dedup();
        if sigmas.len() > 1 {
            return Err(format!(
                "style '{}' asks for threads at {} kernel widths; one loop carries one",
                self.name,
                sigmas.len()
            ));
        }
        // Each loop (the frame's, and one per view) keeps one running sum per stripe
        // density, up to `1 + MORE_STRIPES` of them.
        let loops = std::iter::once(self.fields()).chain(self.views().into_iter().map(|(_, f)| f));
        for fields in loops {
            let densities: Vec<f64> = fields
                .iter()
                .filter_map(|field| match field {
                    FieldSpec::Stripe { density } => Some(*density),
                    _ => None,
                })
                .collect();
            let count = Wants::stripe_count(&densities);
            if count > 1 + iterate::MORE_STRIPES {
                return Err(format!(
                    "style '{}' asks one escape loop for {count} stripe densities; it carries {}",
                    self.name,
                    1 + iterate::MORE_STRIPES
                ));
            }
        }
        Ok(())
    }

    /// A tone's [`Split`]: two ramps to split between, a share and a band inside their
    /// ranges, and a channel the frame gathers (a field of its own view, or one a layer
    /// reads).
    fn validate_split(&self, split: &Split) -> Result<(), String> {
        let ramps = self
            .tone
            .as_ref()
            .and_then(|tone| tone.ramps.as_ref())
            .map_or(0, Vec::len);
        if ramps < 2 {
            return Err(format!(
                "style '{}': a tone split needs tone ramps of two groups",
                self.name
            ));
        }
        let share_ok = if split.bands.is_empty() {
            split.share > 0.0 && split.share < 1.0
        } else {
            true
        };
        if !share_ok || !(0.0..=0.5).contains(&split.soft) {
            return Err(format!(
                "style '{}': a tone split's share is in (0, 1) and its soft in [0, 0.5]",
                self.name
            ));
        }
        if !split.bands.is_empty()
            && (split.bands.len() < 2
                || split.bands.iter().any(|band| {
                    band.ramp >= ramps || !(band.share.is_finite() && band.share > 0.0)
                }))
        {
            return Err(format!(
                "style '{}': a tone split's bands are two or more, each a ramp of the tone's {ramps} \
                 and a positive share",
                self.name
            ));
        }
        if let Some(channel) = &split.channel {
            // Only a field of the frame's own view: `fields()` gathers it whatever the
            // layers draw, where a channel only a layer reads is gone once that layer is
            // dropped (opacity 0), and the layer channels tried split into stripes or speckle.
            if !matches!(channel.key(), Key::Field(_)) {
                return Err(format!(
                    "style '{}': a tone split reads a field of the frame's own view",
                    self.name
                ));
            }
        }
        Ok(())
    }

    /// Every field a layer reads, once each, in first-use order.
    fn fields(&self) -> Vec<FieldSpec> {
        let mut fields = vec![FieldSpec::Smooth];
        let mut take = |field: FieldSpec| {
            if !fields.contains(&field) {
                fields.push(field);
            }
        };
        for layer in &self.layers {
            for source in layer.sources().filter(|source| source.view.is_none()) {
                if let Some(field) = source.field {
                    take(field);
                }
            }
            if layer.kind == Kind::Pattern {
                take(FieldSpec::Decomposition);
            }
        }
        for pass in &self.post {
            if matches!(pass, Pass::Mosaic(_)) {
                take(POST_DISTANCE);
            }
            if let Some(field) = pass.height().and_then(|height| height.field) {
                take(field);
            }
        }
        if let Some(Key::Field(field)) = self.split_channel().map(Source::key) {
            take(field);
        }
        fields
    }

    /// The channel a tone's [`Split`] ranks, when it ranks one.
    fn split_channel(&self) -> Option<&Source> {
        self.tone.as_ref()?.split.as_ref()?.channel.as_ref()
    }

    /// Every view a layer reads through, once each, with its fields in first-use order.
    fn views(&self) -> Vec<(View, Vec<FieldSpec>)> {
        let mut views: Vec<(View, Vec<FieldSpec>)> = Vec::new();
        for source in self.layers.iter().flat_map(|layer| layer.sources()) {
            let (Some(view), Some(field)) = (source.view, source.field) else {
                continue;
            };
            let at = match views.iter().position(|(v, _)| *v == view) {
                Some(at) => at,
                None => {
                    views.push((view, Vec::new()));
                    views.len() - 1
                }
            };
            if !views[at].1.contains(&field) {
                views[at].1.push(field);
            }
        }
        views
    }

    fn lights(&self) -> bool {
        self.layers.iter().any(|layer| layer.kind == Kind::Light)
    }

    /// How far the inside channel runs, when any layer reads it: the longest asked.
    fn inside(&self) -> Option<u32> {
        self.layers
            .iter()
            .flat_map(|layer| layer.sources())
            .filter_map(|source| source.inside.map(|inside| inside.iterations))
            .max()
    }

    /// Every bubble loop a layer reads (one per disc and hit), once each, and the
    /// reads asked of it: height, step, angle, crescent, across.
    fn bubbles(&self) -> Vec<(Bubble, [bool; BUBBLE_READS])> {
        let mut traps: Vec<(Bubble, [bool; BUBBLE_READS])> = Vec::new();
        for source in self.layers.iter().flat_map(|layer| layer.sources()) {
            let Some(bubble) = source.bubble else {
                continue;
            };
            let trap = bubble.trap();
            let at = match traps.iter().position(|(t, _)| *t == trap) {
                Some(at) => at,
                None => {
                    traps.push((trap, [false; BUBBLE_READS]));
                    traps.len() - 1
                }
            };
            traps[at].1[bubble.read as usize] = true;
        }
        traps
    }

    /// Every field-lines loop a layer reads (one per circle), once each.
    fn lines(&self) -> Vec<Lines> {
        let mut traps: Vec<Lines> = Vec::new();
        for source in self.layers.iter().flat_map(|layer| layer.sources()) {
            if let Some(lines) = source.lines {
                if !traps.contains(&lines.trap()) {
                    traps.push(lines.trap());
                }
            }
        }
        traps
    }

    /// Every stroke loop a layer reads (one per curve), once each.
    fn strokes(&self) -> Vec<Stroke> {
        let mut traps: Vec<Stroke> = Vec::new();
        for source in self.layers.iter().flat_map(|layer| layer.sources()) {
            if let Some(stroke) = source.stroke {
                if !traps.contains(&stroke.trap()) {
                    traps.push(stroke.trap());
                }
            }
        }
        traps
    }

    /// Every radial centre a layer reads, once each.
    fn radials(&self) -> Vec<[f64; 2]> {
        let mut centers: Vec<[f64; 2]> = Vec::new();
        for layer in &self.layers {
            for source in layer.sources() {
                if let Some(radial) = source.radial {
                    if !centers.contains(&radial.center) {
                        centers.push(radial.center);
                    }
                }
            }
        }
        centers
    }
}

/// The distance estimate a post pass reads, in the plane's own units.
const POST_DISTANCE: FieldSpec = FieldSpec::De { scale: 1.0 };

/// The style's post stage over a composited frame ([`crate::post`]): each pass in
/// order, reading the channels the frame's escape loop left.
fn posted(
    view: &Viewport,
    style: &Style,
    colormap: &Colormap,
    channels: &Channels,
    mut linear: Vec<[f64; 3]>,
) -> Result<Vec<[f64; 3]>, String> {
    if style.post.is_empty() {
        return Ok(linear);
    }
    let escaped: Vec<bool> = channels
        .lane(Key::Field(FieldSpec::Smooth))
        .iter()
        .map(|value| value.is_finite())
        .collect();
    // Only a mosaic reads the distance, so only a stack with one carries its lane.
    let near: Vec<f32> = if style
        .post
        .iter()
        .any(|pass| matches!(pass, Pass::Mosaic(_)))
    {
        channels
            .lane(Key::Field(POST_DISTANCE))
            .iter()
            .map(|&distance| (distance as f64 / view.width) as f32)
            .collect()
    } else {
        Vec::new()
    };
    for pass in &style.post {
        let heights: Vec<f32> = match (pass, pass.height()) {
            // Rays read the picture alone.
            (_, None) | (Pass::Rays(_), _) => Vec::new(),
            (Pass::Mosaic(_), Some(source)) => {
                let lane = channels.lane(source.key());
                let stretch = Stretch::over(lane.iter().map(|&v| v as f64));
                lane.iter()
                    .map(|&value| match value.is_finite() {
                        true => source.curve(stretch.position(value as f64)) as f32,
                        false => f32::NAN,
                    })
                    .collect()
            }
            // Paper cuts on the rank, so it takes the raw value, turned over by `invert`;
            // a field that has a value inside the set too is given none there, so the
            // set is the same samples whatever the height.
            (Pass::Paper(_), Some(source)) => channels
                .lane(source.key())
                .iter()
                .zip(&escaped)
                .map(
                    |(&value, &out)| match (out && value.is_finite(), source.invert) {
                        (false, _) => f32::NAN,
                        (true, true) => -value,
                        (true, false) => value,
                    },
                )
                .collect(),
        };
        let frame = post::Frame {
            width: channels.width as usize,
            height: channels.height as usize,
            linear: &linear,
            escaped: &escaped,
            near: &near,
            heights: &heights,
        };
        linear = match pass {
            Pass::Mosaic(mosaic) => post::mosaic(mosaic, &frame, colormap),
            Pass::Paper(paper) => post::paper(paper, &frame, colormap),
            Pass::Rays(rays) => post::rays(rays, &frame, colormap),
        }
        .map_err(|refusal| format!("style '{}' post: {refusal}", style.name))?;
    }
    Ok(linear)
}

/// The radial channel of one sample: its distance from `center`, in frame heights.
pub(crate) fn radial(center: [f64; 2], col: u32, row: u32, width: u32, height: u32) -> f64 {
    let (width, height) = (width as f64, height as f64);
    let x = (col as f64 + 0.5 - center[0] * width) / height;
    let y = (row as f64 + 0.5 - center[1] * height) / height;
    x.hypot(y)
}

/// What one escape loop left per sample: a lane per field, and the gradients.
struct Channels {
    /// The window of the frame's sample grid these lanes cover, in samples.
    width: u32,
    height: u32,
    fields: Vec<FieldSpec>,
    lanes: Vec<Vec<f32>>,
    /// Unit `∇ν` in the plane, `NaN` where the orbit did not escape.
    gradient: Vec<[f32; 2]>,
    /// The inside channel, and its unit gradient; `NaN` where the orbit escaped.
    inside: Vec<f32>,
    inside_gradient: Vec<[f32; 2]>,
    /// One lane per radial centre the stack reads.
    radials: Vec<([f64; 2], Vec<f32>)>,
    /// One entry per bubble loop: its reads (empty where unasked), the height's unit
    /// gradient (empty without a light) and the crescent's (empty unless both asked).
    bubbles: Vec<BubbleLanes>,
    /// One entry per field-lines loop: its angle and step lanes.
    lines: Vec<(Lines, [Vec<f32>; 2])>,
    /// One entry per stroke loop: its four reads, and the height's unit gradient
    /// (empty without a light).
    strokes: Vec<StrokeLanes>,
    /// One entry per view: the fields read through it and a lane per field.
    viewed: Vec<(View, Vec<FieldSpec>, Vec<Vec<f32>>)>,
    interior_fraction: f64,
}

struct StrokeLanes {
    trap: Stroke,
    reads: [Vec<f32>; STROKE_READS],
    gradient: Vec<[f32; 2]>,
}

struct BubbleLanes {
    trap: Bubble,
    reads: [Vec<f32>; BUBBLE_READS],
    gradient: Vec<[f32; 2]>,
    crescent_gradient: Vec<[f32; 2]>,
    across_gradient: Vec<[f32; 2]>,
}

impl Channels {
    fn lane(&self, key: Key) -> &[f32] {
        match key {
            Key::Inside => &self.inside,
            Key::Radial(center) => {
                &self
                    .radials
                    .iter()
                    .find(|(c, _)| *c == center)
                    .expect("every radial centre a layer reads was gathered")
                    .1
            }
            Key::Field(field) => {
                let index = self
                    .fields
                    .iter()
                    .position(|f| *f == field)
                    .expect("every field a layer reads was gathered");
                &self.lanes[index]
            }
            Key::Viewed(field, view) => {
                let (_, fields, lanes) = self
                    .viewed
                    .iter()
                    .find(|(v, _, _)| *v == view)
                    .expect("every view a layer reads was gathered");
                let index = fields
                    .iter()
                    .position(|f| *f == field)
                    .expect("every field a view's layers read was gathered");
                &lanes[index]
            }
            Key::Bubble(bubble) => &self.bubble(bubble).reads[bubble.read as usize],
            Key::Lines(lines) => {
                &self
                    .lines
                    .iter()
                    .find(|(trap, _)| *trap == lines.trap())
                    .expect("every field-lines loop a layer reads was gathered")
                    .1[lines.read as usize]
            }
            Key::Stroke(stroke) => &self.stroke(stroke).reads[stroke.read as usize],
        }
    }

    fn stroke(&self, stroke: Stroke) -> &StrokeLanes {
        self.strokes
            .iter()
            .find(|lanes| lanes.trap == stroke.trap())
            .expect("every stroke loop a layer reads was gathered")
    }

    fn bubble(&self, bubble: Bubble) -> &BubbleLanes {
        self.bubbles
            .iter()
            .find(|lanes| lanes.trap == bubble.trap())
            .expect("every bubble a layer reads was gathered")
    }

    fn gradient(&self, key: Key) -> &[[f32; 2]] {
        match key {
            Key::Inside => &self.inside_gradient,
            Key::Field(_) => &self.gradient,
            Key::Bubble(bubble) if bubble.read == BubbleRead::Crescent => {
                &self.bubble(bubble).crescent_gradient
            }
            Key::Bubble(bubble) if bubble.read == BubbleRead::Across => {
                &self.bubble(bubble).across_gradient
            }
            Key::Bubble(bubble) => &self.bubble(bubble).gradient,
            Key::Stroke(stroke) => &self.stroke(stroke).gradient,
            // Refused by `Style::validate`: none has an orbit gradient to light (a
            // view's would have to be turned back into the frame; no style lights one).
            Key::Radial(_) | Key::Lines(_) | Key::Viewed(..) => &[],
        }
    }
}

/// The inside channel of one orbit that never escaped, and its unit gradient.
///
/// **Where the orbit falls into `|z| < ε`** — every interior sample of a Julia set
/// whose `c` is a nucleus, and the samples near a minibrot's own nucleus — the value
/// is the escape count turned inside out: a smooth *convergence* count. Near a
/// superattracting cycle through `0`, one period raises `|z|` to the local degree
/// `d`, exactly as one step does near infinity, so the first step `n` inside the
/// disc and the period `p` (the steps to the next arrival) give
/// `s = n − p·log_d(ln|zₙ| / ln ε)`, continuous across each arrival ring. The value
/// is `−s`: highest at the nucleus, falling by one a period outwards, so a layer
/// banding it draws concentric rings into every bulb.
///
/// **Elsewhere** — an attracting cycle that stays away from `0` — it is
/// `asinh(−ln min|zₙ|)` over the first `iterations` steps, the closest approach to
/// the critical point, read at the step it was taken. The two pieces meet in
/// different components, never inside one.
///
/// Both gradients are `−∇ln|z|` at the step read, so [`gradient`] is the formula. Its
/// own loop rather than a channel of [`iterate::run`]: it needs `dz` at one chosen
/// step, which no field keeps, and it runs only for the samples the escape loop
/// already found inside. The recurrence is [`Family::step`]'s, not a copy of it.
pub(crate) fn inside(
    family: &Family,
    pixel: Complex<f64>,
    iterations: u32,
) -> Option<(f64, [f64; 2])> {
    let (mut z, mut z_prev, c) = family.seed(pixel);
    let (mut dz, mut dz_prev) = family.derivative_seed();
    let mut best = (f64::INFINITY, z, dz);
    let mut arrival: Option<(u32, Complex<f64>, Complex<f64>)> = None;
    let mut left = false;
    for n in 1..=iterations {
        let next = family.derivative_step(z, dz, dz_prev);
        dz_prev = dz;
        dz = next;
        let next = family.step(z, z_prev, c);
        z_prev = z;
        z = next;
        let magnitude_sq = z.norm_sqr();
        if magnitude_sq < best.0 {
            best = (magnitude_sq, z, dz);
        }
        match arrival {
            None if magnitude_sq < EPSILON * EPSILON && magnitude_sq > 0.0 => {
                arrival = Some((n, z, dz));
            }
            Some(_) if magnitude_sq >= EPSILON * EPSILON => left = true,
            Some((first, z, dz)) if left => {
                let period = (n - first) as f64;
                let depth = (0.5 * z.norm_sqr().ln()) / EPSILON.ln();
                let count = first as f64 - period * depth.ln() / family.escape_exponent().ln();
                return Some((-count, gradient(z, dz)?));
            }
            _ => {}
        }
    }
    let (magnitude_sq, z, dz) = best;
    if !(magnitude_sq.is_finite() && magnitude_sq > 0.0) {
        return None;
    }
    Some(((-0.5 * magnitude_sq.ln()).asinh(), gradient(z, dz)?))
}

/// The disc an orbit has arrived at the critical point's cycle in.
const EPSILON: f64 = 1e-3;

/// One bubble entry: the step, `z − center` there, `dz/d(pixel)` there, and the
/// weight [`Bubble::fade`] lays on its height (1 without one).
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Entry {
    pub step: u32,
    pub offset: Complex<f64>,
    pub derivative: Complex<f64>,
    pub weight: f64,
}

impl Entry {
    /// The five reads, in [`BubbleRead`]'s order; the crescent is `NaN` off the lune
    /// and on a trap without a face.
    pub fn reads(&self, trap: &Bubble) -> [f64; BUBBLE_READS] {
        let across = (self.offset * across_axis(trap).conj()).re / trap.radius;
        let (height, turn) = match trap.shape {
            BubbleShape::Disc => (
                1.0 - self.offset.norm() / trap.radius,
                (self.offset.arg() / std::f64::consts::TAU).rem_euclid(1.0),
            ),
            BubbleShape::Strip => (1.0 - across.abs(), f64::NAN),
        };
        let crescent = self.lune(trap).map_or(f64::NAN, |(across, _)| across);
        [
            height * self.weight,
            self.step as f64,
            turn,
            crescent,
            (across + 1.0) / 2.0,
        ]
    }

    /// The unit direction the `across` read climbs in the pixel: the trap's across
    /// axis pulled back through `dz`.
    pub fn across_uphill(&self, trap: &Bubble) -> Option<[f64; 2]> {
        pulled_back(self.derivative, across_axis(trap))
    }

    /// Where the entry sits across the lune between the rim and the face, and that
    /// position's gradient in the disc's plane, when it is on the lune at all.
    ///
    /// With `a` the distance outside the face's edge and `b` the distance inside the
    /// rim, the position is `a / (a + b)`: 0 at the face, 1 at the rim, the same
    /// fraction of the band's width wherever the band is wide or thin. Its gradient
    /// is `(b·∇a − a·∇b) / (a + b)²`, with `∇a` the unit vector from the face's centre
    /// and `∇b` the unit vector towards the bubble's.
    fn lune(&self, trap: &Bubble) -> Option<(f64, Complex<f64>)> {
        let [x, y] = trap.shift?;
        let shift = Complex::new(x, y) * trap.radius;
        let face = trap.radius * (1.0 - shift.norm() / trap.radius);
        let from_face = self.offset - shift;
        let (a, b) = (from_face.norm() - face, trap.radius - self.offset.norm());
        if !(a > 0.0 && b >= 0.0) {
            return None;
        }
        let along = |v: Complex<f64>| v / v.norm();
        let grad = (along(from_face) * b + along(self.offset) * a) / (a + b).powi(2);
        Some((a / (a + b), grad))
    }

    /// The unit direction the crescent read climbs in the pixel, towards the rim:
    /// the plane gradient pulled back through `dz` (`∇ₚ = conj(dz)·∇`, as in
    /// [`gradient`]).
    pub fn crescent_uphill(&self, trap: &Bubble) -> Option<[f64; 2]> {
        let (_, grad) = self.lune(trap)?;
        pulled_back(self.derivative, grad)
    }

    /// The unit direction the height climbs: towards the bubble's middle. On a disc
    /// the height is `1 − |z − center|/radius`, a negative multiple of
    /// `ln|z − center|`, so this is [`gradient`] with the offset in place of `z`; on a
    /// strip it is the across axis towards the line, pulled back.
    pub fn uphill(&self, trap: &Bubble) -> Option<[f64; 2]> {
        match trap.shape {
            BubbleShape::Disc => gradient(self.offset, self.derivative),
            BubbleShape::Strip => {
                let across = (self.offset * across_axis(trap).conj()).re;
                pulled_back(self.derivative, -across.signum() * across_axis(trap))
            }
        }
    }
}

/// The unit vector across the trap's shape, perpendicular to its tilt: `i·e^{i·tilt}`.
fn across_axis(trap: &Bubble) -> Complex<f64> {
    Complex::from_polar(1.0, trap.tilt.to_radians()) * Complex::i()
}

/// A direction of the orbit's plane pulled back to the pixel (`∇ₚ = conj(dz)·∇`, as
/// in [`gradient`]) and normalized.
fn pulled_back(derivative: Complex<f64>, direction: Complex<f64>) -> Option<[f64; 2]> {
    let pulled = derivative.conj() * direction;
    let length = pulled.norm();
    (length.is_finite() && length > 0.0).then_some([pulled.re / length, pulled.im / length])
}

/// Where the orbit of `pixel` enters `trap`'s disc for the `hit`-th time, within
/// `maxiter` steps and before it escapes. An entry is a step inside the disc after
/// one outside it; the seed counts as outside, so `z₁` in the disc is the first.
/// `width` is the frame's width in the plane, read by [`Bubble::largest`],
/// [`Bubble::smallest`] and [`Bubble::fade`].
pub(crate) fn bubble(
    family: &Family,
    pixel: Complex<f64>,
    maxiter: u32,
    trap: &Bubble,
    width: f64,
) -> Option<Entry> {
    // |dz| an entry needs for its disc to pull back no larger than `largest` frames.
    let least_sq = trap
        .largest
        .map_or(0.0, |largest| (trap.radius / (largest * width)).powi(2));
    // |dz| past which an entry's shape pulls back smaller than `smallest` frames.
    let most_sq = trap.smallest.map_or(f64::INFINITY, |smallest| {
        (trap.radius / (smallest * width)).powi(2)
    });
    let (mut z, mut z_prev, c) = family.seed(pixel);
    let (mut dz, mut dz_prev) = family.derivative_seed();
    let center = Complex::new(trap.center[0], trap.center[1]);
    let turn_back = Complex::from_polar(1.0, -trap.tilt.to_radians());
    let (radius_sq, bailout_sq) = (
        trap.radius * trap.radius,
        iterate::BAILOUT * iterate::BAILOUT,
    );
    let mut was_inside = false;
    let mut hits = 0;
    for step in 1..=maxiter {
        let next = family.derivative_step(z, dz, dz_prev);
        dz_prev = dz;
        dz = next;
        let next = family.step(z, z_prev, c);
        z_prev = z;
        z = next;
        let magnitude_sq = z.norm_sqr();
        if magnitude_sq > bailout_sq || magnitude_sq.is_nan() {
            return None;
        }
        let (offset, inside) = match trap.shape {
            BubbleShape::Disc => {
                let offset = match trap.spacing {
                    None => z - center,
                    Some(spacing) => {
                        let cell = (z - center) / spacing;
                        z - center - Complex::new(cell.re.round(), cell.im.round()) * spacing
                    }
                };
                (offset, offset.norm_sqr() < radius_sq)
            }
            BubbleShape::Strip => {
                // In the strip's own frame the line is the real axis: keep the part
                // along it, and wrap the part across it onto the nearest line.
                let own = (z - center) * turn_back;
                let across = match trap.spacing {
                    None => own.im,
                    Some(spacing) => own.im - (own.im / spacing).round() * spacing,
                };
                let offset = Complex::new(own.re, across) * turn_back.conj();
                (offset, across.abs() < trap.radius)
            }
        };
        if inside && !was_inside && dz.norm_sqr() >= least_sq {
            if dz.norm_sqr() > most_sq {
                return None;
            }
            hits += 1;
            if hits == trap.hit {
                return Some(Entry {
                    step,
                    offset,
                    derivative: dz,
                    weight: faded(trap, trap.radius / (dz.norm() * width)),
                });
            }
        }
        was_inside = inside;
    }
    None
}

/// The weight [`Bubble::fade`] lays on an entry whose shape pulls back `size` frame
/// widths: 1 between the two ramps, falling linearly to 0 at either bound.
fn faded(trap: &Bubble, size: f64) -> f64 {
    let Some(fade) = trap.fade else {
        return 1.0;
    };
    let entering = trap
        .largest
        .map_or(1.0, |largest| (largest - size) / (fade * largest));
    let leaving = trap
        .smallest
        .map_or(1.0, |smallest| (size - smallest) / (fade * smallest));
    let weight = entering.min(leaving).clamp(0.0, 1.0);
    if weight.is_nan() { 0.0 } else { weight }
}

/// The unit direction in which the smooth count climbs, from the escape's `z` and
/// `dz/d(pixel)`.
///
/// `ν = n + 1 − log_d(ln|z|/ln B)`, so `∇ν` is a negative multiple of `∇ln|z|`, and
/// for `z` holomorphic in the pixel `∇ln|z| = (Re w, −Im w)` with `w = z′/z`. The
/// multiple is positive wherever the orbit escaped (`ln|z| > ln B > 0`), so the
/// direction is `(−Re w, Im w)` normalized, and its length — which runs off to
/// infinity at the boundary — is deliberately thrown away: the light layer spends
/// its tilt on the *profile* of the height, not on how steep the count is here.
pub(crate) fn gradient(last: Complex<f64>, derivative: Complex<f64>) -> Option<[f64; 2]> {
    let w = derivative / last;
    let (x, y) = (-w.re, w.im);
    let length = x.hypot(y);
    (length.is_finite() && length > 0.0).then_some([x / length, y / length])
}

/// What one escape loop asks for its fields, with the proof of interior it may stop on.
fn wants_of(fields: &[FieldSpec], family: &Family) -> Wants {
    let wants = fields
        .iter()
        .map(FieldSpec::wants)
        .fold(Wants::default(), Wants::union);
    // The same proof of interior `field::sweep_row` hands a pass whose every field
    // reads an escape or a statistic a repeat makes final; never the cardioid skips.
    let escape_only = fields.iter().all(|field| {
        matches!(
            field,
            FieldSpec::Smooth
                | FieldSpec::Stripe { .. }
                | FieldSpec::Tia
                | FieldSpec::Curvature
                | FieldSpec::Threads { .. }
                | FieldSpec::ExpSmoothing
                | FieldSpec::Decomposition
                | FieldSpec::De { .. }
        )
    });
    let settle = if escape_only {
        Some(iterate::Interior::of(family))
    } else {
        fields
            .iter()
            .all(FieldSpec::is_final_at_a_repeat)
            .then_some(iterate::Interior::REPEAT)
    };
    Wants {
        interior: settle,
        ..wants
    }
}

/// Whether a light reads a field channel. The frame's own loop keeps its derivative only
/// for one: a light on a trap or the inside reads that loop's, and the derivative is what
/// bars the frame's loop from its proofs of interior.
fn field_lit(style: &Style) -> bool {
    style.layers.iter().any(|layer| {
        layer.kind == Kind::Light
            && layer
                .channel
                .is_none_or(|source| matches!(source.key(), Key::Field(_)))
    })
}

/// Every lane `style` reads over `window` of `view`'s samples, from one escape loop
/// (and one per view or trap). It reads the stack only through what [`Reads`] holds:
/// a new read here is a new member there, or a recolour could reuse a frame it should not.
fn gather(
    view: &Viewport,
    family: &Family,
    maxiter: u32,
    style: &Style,
    window: Window,
) -> Channels {
    let fields = style.fields();
    let lights = style.lights();
    let field_lit = field_lit(style);
    let wants = Wants {
        derivative: field_lit || fields.iter().any(|field| field.wants().derivative),
        ..wants_of(&fields, family)
    };
    // Each view runs its own loop on its own family, asking only what its fields need.
    let views: Vec<(View, Family, Vec<FieldSpec>, Wants)> = style
        .views()
        .into_iter()
        .map(|(view, fields)| {
            let moved = view.family(family);
            let wants = wants_of(&fields, &moved);
            (view, moved, fields, wants)
        })
        .collect();

    // The window's coordinates are the whole frame's — `sample_point(col, row)` with
    // the global indices — so a window draws the same bits the whole frame would there.
    let (frame_width, frame_height) = (view.sample_width(), view.sample_height());
    let (width, height) = (window.width, window.height);
    let reach = style.inside();
    let traps = style.bubbles();
    let circles = style.lines();
    let pens = style.strokes();
    let stirring = Stirring::of(&style.stir, family);
    // The stirred map's Jacobian is two more runs of its passes: taken only where a
    // gradient or a distance is carried through it (a bubble's gradients are a
    // light's, and its `largest` and `smallest` are plane lengths under any pre-map; a
    // stroke's distance is a frame length, so it is carried through as `de` is).
    let is_distance = |field: &FieldSpec| matches!(field, FieldSpec::De { .. });
    let stirred_jacobian = lights
        || reach.is_some()
        || !pens.is_empty()
        || fields.iter().any(is_distance)
        || views
            .iter()
            .any(|(_, _, fields, _)| fields.iter().any(is_distance));
    type BubbleRow = (
        [Vec<f32>; BUBBLE_READS],
        Vec<[f32; 2]>,
        Vec<[f32; 2]>,
        Vec<[f32; 2]>,
    );
    /// One row's lanes, stitched into the frame's in row order below.
    struct Row {
        lanes: Vec<Vec<f32>>,
        gradients: Vec<[f32; 2]>,
        insides: Vec<(f32, [f32; 2])>,
        inside: u64,
        bubbles: Vec<BubbleRow>,
        lines: Vec<[Vec<f32>; 2]>,
        viewed: Vec<Vec<Vec<f32>>>,
        strokes: Vec<StrokeRow>,
    }
    type StrokeRow = ([Vec<f32>; STROKE_READS], Vec<[f32; 2]>);
    let rows: Vec<Row> = (window.row..window.row + height)
        .into_par_iter()
        .map(|row| {
            let mut viewed_rows: Vec<Vec<Vec<f32>>> = views
                .iter()
                .map(|(_, _, fields, _)| vec![Vec::with_capacity(width as usize); fields.len()])
                .collect();
            let mut bubble_rows: Vec<BubbleRow> =
                traps.iter().map(|_| Default::default()).collect();
            let mut lines_rows: Vec<[Vec<f32>; 2]> =
                circles.iter().map(|_| Default::default()).collect();
            let mut stroke_rows: Vec<StrokeRow> = pens.iter().map(|_| Default::default()).collect();
            let mut lanes = vec![Vec::with_capacity(width as usize); fields.len()];
            let mut gradients = Vec::with_capacity(if lights { width as usize } else { 0 });
            let mut insides = Vec::with_capacity(if reach.is_some() { width as usize } else { 0 });
            let mut inside = 0u64;
            for col in window.col..window.col + width {
                // Straight, or through the projection with its Jacobian: a distance
                // estimate is rescaled to the local sample spacing (so the straight
                // view's own is untouched) and a gradient pulled back to the frame.
                let (pixel, projected) = match &style.projection {
                    None => (view.sample_point(col, row), None),
                    Some(projection) => {
                        let sample = projection.sample(view, col, row);
                        (sample.point, Some(sample))
                    }
                };
                // Then the stir, from the point the projection gave and its Jacobian.
                let (pixel, projected) = match &stirring {
                    None => (pixel, projected),
                    Some(stirring) => {
                        let spacing = view.sample_spacing();
                        let straight = [Complex::new(spacing, 0.0), Complex::new(0.0, spacing)];
                        let (steps, known) = match projected {
                            None => (straight, true),
                            Some(sample) => (
                                sample.jacobian.unwrap_or(straight),
                                sample.jacobian.is_some(),
                            ),
                        };
                        let wanted = stirred_jacobian && known;
                        let sample = stirring.sample(view, maxiter, pixel, steps, wanted);
                        (sample.point, Some(sample))
                    }
                };
                let to_frame = |unit: Option<[f64; 2]>| match projected {
                    None => unit,
                    Some(sample) => unit.and_then(|unit| sample.pull_back(unit)),
                };
                let de_scale = projected.map(|sample| {
                    sample
                        .spacing()
                        .map_or(f64::NAN, |spacing| view.sample_spacing() / spacing)
                });
                let orbit = iterate::run(family, pixel, maxiter, &wants);
                if !orbit.escaped {
                    inside += 1;
                }
                if let Some(iterations) = reach {
                    let read = (!orbit.escaped)
                        .then(|| self::inside(family, pixel, iterations))
                        .flatten()
                        .and_then(|(value, unit)| Some((value, to_frame(Some(unit))?)));
                    insides.push(read.map_or((f32::NAN, [f32::NAN; 2]), |(value, [x, y])| {
                        (value as f32, [x as f32, y as f32])
                    }));
                }
                for (lane, field) in lanes.iter_mut().zip(&fields) {
                    let value = field.reduce(&orbit).map(|value| match (field, de_scale) {
                        (FieldSpec::De { .. }, Some(scale)) => value * scale,
                        _ => value,
                    });
                    lane.push(value.map_or(f32::NAN, |value| value as f32));
                }
                for ((moved, family, fields, wants), lanes) in views.iter().zip(&mut viewed_rows) {
                    let orbit =
                        iterate::run(family, moved.point(family, view, pixel), maxiter, wants);
                    for (lane, field) in lanes.iter_mut().zip(fields) {
                        // A distance in the view's plane is `zoom` times one in the frame's.
                        let value = field.reduce(&orbit).map(|value| match field {
                            FieldSpec::De { .. } => value * de_scale.unwrap_or(1.0) / moved.zoom,
                            _ => value,
                        });
                        lane.push(value.map_or(f32::NAN, |value| value as f32));
                    }
                }
                if field_lit {
                    let unit = to_frame(
                        orbit
                            .escaped
                            .then(|| gradient(orbit.last, orbit.derivative))
                            .flatten(),
                    );
                    gradients.push(unit.map_or([f32::NAN; 2], |[x, y]| [x as f32, y as f32]));
                }
                for ((trap, wanted), (reads, unit_lane, lune_lane, across_lane)) in
                    traps.iter().zip(&mut bubble_rows)
                {
                    let entry = (orbit.escaped || !trap.escaped)
                        .then(|| bubble(family, pixel, maxiter, trap, view.width))
                        .flatten();
                    let values = entry.map_or([f64::NAN; BUBBLE_READS], |entry| entry.reads(trap));
                    for ((lane, value), want) in reads.iter_mut().zip(values).zip(wanted) {
                        if *want {
                            lane.push(value as f32);
                        }
                    }
                    let unit = |unit: Option<[f64; 2]>| {
                        to_frame(unit).map_or([f32::NAN; 2], |[x, y]| [x as f32, y as f32])
                    };
                    if lights {
                        unit_lane.push(unit(entry.and_then(|entry| entry.uphill(trap))));
                    }
                    if lights && wanted[BubbleRead::Crescent as usize] {
                        lune_lane.push(unit(entry.and_then(|entry| entry.crescent_uphill(trap))));
                    }
                    if lights && wanted[BubbleRead::Across as usize] {
                        across_lane.push(unit(entry.and_then(|entry| entry.across_uphill(trap))));
                    }
                }
                for (trap, [angles, steps]) in circles.iter().zip(&mut lines_rows) {
                    let read = match (trap.side, orbit.escaped) {
                        (Side::Outside, false) | (Side::Inside, true) => None,
                        _ => lines(family, pixel, orbit.escaped, trap),
                    };
                    let [angle, step] = read.map_or([f32::NAN; 2], |[a, s]| [a as f32, s as f32]);
                    angles.push(angle);
                    steps.push(step);
                }
                // Every pen this sample's side admits reads one shared orbit (`strokes`).
                let admitted = |trap: &Stroke| {
                    !matches!(
                        (trap.side, orbit.escaped),
                        (Side::Outside, false) | (Side::Inside, true)
                    )
                };
                let reading: Vec<&Stroke> = pens.iter().filter(|trap| admitted(trap)).collect();
                let mut nearests = match reading.is_empty() {
                    true => Vec::new(),
                    false => {
                        let scale = de_scale.unwrap_or(1.0);
                        strokes(family, pixel, maxiter, &reading, view.width, scale)
                    }
                }
                .into_iter();
                for (trap, (reads, unit_lane)) in pens.iter().zip(&mut stroke_rows) {
                    let nearest = match admitted(trap) {
                        true => nearests.next().flatten(),
                        false => None,
                    };
                    let values = nearest.map_or([f64::NAN; STROKE_READS], |near| near.reads());
                    for (lane, value) in reads.iter_mut().zip(values) {
                        lane.push(value as f32);
                    }
                    if lights {
                        let unit = to_frame(nearest.and_then(|near| near.uphill()));
                        unit_lane.push(unit.map_or([f32::NAN; 2], |[x, y]| [x as f32, y as f32]));
                    }
                }
            }
            Row {
                lanes,
                gradients,
                insides,
                inside,
                bubbles: bubble_rows,
                lines: lines_rows,
                viewed: viewed_rows,
                strokes: stroke_rows,
            }
        })
        .collect();

    let total = (width * height) as usize;
    let mut lanes = vec![Vec::with_capacity(total); fields.len()];
    let mut gradient = Vec::with_capacity(if lights { total } else { 0 });
    let mut inside_lane = Vec::with_capacity(if reach.is_some() { total } else { 0 });
    let mut inside_gradient = Vec::with_capacity(if reach.is_some() { total } else { 0 });
    let mut inside = 0u64;
    let mut bubbles: Vec<BubbleLanes> = traps
        .iter()
        .map(|(trap, _)| BubbleLanes {
            trap: *trap,
            reads: Default::default(),
            gradient: Vec::new(),
            crescent_gradient: Vec::new(),
            across_gradient: Vec::new(),
        })
        .collect();
    let mut lines_lanes: Vec<(Lines, [Vec<f32>; 2])> = circles
        .iter()
        .map(|trap| (*trap, Default::default()))
        .collect();
    let mut viewed: Vec<(View, Vec<FieldSpec>, Vec<Vec<f32>>)> = views
        .iter()
        .map(|(view, _, fields, _)| {
            (
                *view,
                fields.clone(),
                vec![Vec::with_capacity(total); fields.len()],
            )
        })
        .collect();
    let mut strokes: Vec<StrokeLanes> = pens
        .iter()
        .map(|trap| StrokeLanes {
            trap: *trap,
            reads: Default::default(),
            gradient: Vec::new(),
        })
        .collect();
    for Row {
        lanes: row_lanes,
        gradients: row_gradient,
        insides: row_insides,
        inside: row_inside,
        bubbles: row_bubbles,
        lines: row_lines,
        viewed: row_viewed,
        strokes: row_strokes,
    } in rows
    {
        for (whole, (reads, unit_lane)) in strokes.iter_mut().zip(row_strokes) {
            for (lane, part) in whole.reads.iter_mut().zip(reads) {
                lane.extend(part);
            }
            whole.gradient.extend(unit_lane);
        }
        for (lane, part) in lanes.iter_mut().zip(row_lanes) {
            lane.extend(part);
        }
        for ((_, _, whole), part) in viewed.iter_mut().zip(row_viewed) {
            for (lane, part) in whole.iter_mut().zip(part) {
                lane.extend(part);
            }
        }
        for ((_, whole), part) in lines_lanes.iter_mut().zip(row_lines) {
            for (lane, part) in whole.iter_mut().zip(part) {
                lane.extend(part);
            }
        }
        for (whole, (reads, unit_lane, lune_lane, across_lane)) in
            bubbles.iter_mut().zip(row_bubbles)
        {
            for (lane, part) in whole.reads.iter_mut().zip(reads) {
                lane.extend(part);
            }
            whole.gradient.extend(unit_lane);
            whole.crescent_gradient.extend(lune_lane);
            whole.across_gradient.extend(across_lane);
        }
        gradient.extend(row_gradient);
        for (value, unit) in row_insides {
            inside_lane.push(value);
            inside_gradient.push(unit);
        }
        inside += row_inside;
    }
    let radials = style
        .radials()
        .into_iter()
        .map(|center| {
            let lane = (0..total)
                .map(|i| {
                    let (col, row) = (window.col + i as u32 % width, window.row + i as u32 / width);
                    -radial(center, col, row, frame_width, frame_height) as f32
                })
                .collect();
            (center, lane)
        })
        .collect();
    Channels {
        width,
        height,
        fields,
        lanes,
        gradient,
        inside: inside_lane,
        inside_gradient,
        radials,
        bubbles,
        lines: lines_lanes,
        strokes,
        viewed,
        interior_fraction: inside as f64 / (width as f64 * height as f64).max(1.0),
    }
}

/// A layer's frame-wide measurements, taken once before any sample is composited.
enum Measured {
    Palette { spend: Spend, palette: Palette },
    Ranked(Spend),
    Stretched(Stretch),
    Nothing,
}

/// A rectangle of a frame's sample grid, in samples from its top-left.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Window {
    pub col: u32,
    pub row: u32,
    pub width: u32,
    pub height: u32,
}

impl Window {
    /// The whole of `view`'s sample grid.
    pub fn whole(view: &Viewport) -> Window {
        Window {
            col: 0,
            row: 0,
            width: view.sample_width(),
            height: view.sample_height(),
        }
    }
}

/// Every frame-wide statistic a stack's samples are composited against: each layer's
/// stretch or spend, each warp's and mask's, and the tone curve the composite needed.
///
/// This is the **measure half** of a style render, held apart from the samples half so
/// a frame can be drawn in pieces: [`measure`] takes it once over one frame (the frame
/// itself, for the picture [`paint`] draws; a smaller frame of the same view, for a
/// quick one), and [`tile`] composites any part of a frame against it.
pub struct Measures {
    layers: Vec<Measured>,
    warps: Vec<Option<Spend>>,
    masks: Vec<Option<Stretch>>,
    tone: Option<Curve>,
    /// A tone [`Split`]'s band in its channel's (or the lightness's) rank keys: the
    /// values at ranks `1 − share ∓ soft`; with [`Split::bands`], two such values for
    /// each boundary between bands, lowest first.
    split: Option<Vec<f64>>,
    /// Share of the measured frame's samples whose orbit never escaped.
    pub interior_fraction: f64,
}

impl Measures {
    /// The tone curve `(b, g)` of `L ↦ b + (1 − b)·L^g` the measured frame needed;
    /// `None` without a `tone`, or when the frame already met it.
    pub fn tone_curve(&self) -> Option<(f64, f64)> {
        self.tone.map(|curve| (curve.b, curve.g))
    }
}

/// The tone curve a frame was measured to need: `L ↦ b + (1 − b)·L^g`, then, with a
/// [`Tone::p90`], the light end's remap ([`highlight`]) on its knots `[m, x, t]`.
#[derive(Clone, Copy, Debug, PartialEq)]
pub(crate) struct Curve {
    b: f64,
    g: f64,
    high: Option<[f64; 3]>,
}

impl Curve {
    fn lightness(&self, l: f64) -> f64 {
        let base = (self.b + (1.0 - self.b) * l.powf(self.g)).clamp(0.0, 1.0);
        self.high.map_or(base, |knots| highlight(base, knots))
    }
}

/// [`Tone::p90`]'s remap of a lightness `l` on knots `[m, x, t]`: below the median `m`
/// unchanged; above it a monotone cubic through `(m, m)`, `(x, t)` and `(1, 1)`, slope 1
/// at `m` (so the curve has no kink there), the slope at `x` the harmonic mean of the
/// two sides' and at 1 its last side's, which keeps it monotone while `(t − m)/(x − m)`
/// is within [`HIGHLIGHT_LIMIT`] (the solve holds it there).
pub(crate) fn highlight(l: f64, [m, x, t]: [f64; 3]) -> f64 {
    if l <= m {
        return l;
    }
    let rise = (t - m) / (x - m);
    let last = (1.0 - t) / (1.0 - x);
    let at_x = if rise > 0.0 && last > 0.0 {
        2.0 * rise * last / (rise + last)
    } else {
        0.0
    };
    let hermite = |x0: f64, x1: f64, y0: f64, y1: f64, d0: f64, d1: f64, l: f64| {
        let h = x1 - x0;
        let s = (l - x0) / h;
        let (s2, s3) = (s * s, s * s * s);
        (2.0 * s3 - 3.0 * s2 + 1.0) * y0
            + (s3 - 2.0 * s2 + s) * h * d0
            + (3.0 * s2 - 2.0 * s3) * y1
            + (s3 - s2) * h * d1
    };
    let out = if l <= x {
        hermite(m, x, m, t, 1.0, at_x, l)
    } else {
        hermite(x, 1.0, t, 1.0, at_x, last, l.min(1.0))
    };
    out.clamp(0.0, 1.0)
}

/// The measure half over gathered channels: every layer's frame-wide statistic, once.
/// The tone curve is the composite's, so it is left for [`measured_frame`] to fill.
fn measure_layers(style: &Style, channels: &Channels) -> Measures {
    let field_of = |key: Key| Field {
        values: channels.lane(key).to_vec(),
        width: channels.width,
        height: channels.height,
    };
    let measured: Vec<Measured> = style
        .layers
        .iter()
        .map(|layer| match (layer.kind, layer.channel) {
            (Kind::Palette, Some(source)) => {
                let palette = layer.palette.unwrap_or_default();
                let field = field_of(source.key());
                Measured::Palette {
                    spend: Spend::of(&field, &palette),
                    palette,
                }
            }
            (Kind::Sheet, Some(source)) if layer.sheet.unwrap_or_default().rank => {
                Measured::Ranked(Spend::measure(&field_of(source.key()), Transfer::Rank))
            }
            (_, Some(source)) => Measured::Stretched(source.stretch(channels.lane(source.key()))),
            _ => Measured::Nothing,
        })
        .collect();
    let warps: Vec<Option<Spend>> = style
        .layers
        .iter()
        .map(|layer| {
            layer
                .warp
                .map(|warp| Spend::measure(&field_of(warp.channel.key()), Transfer::Rank))
        })
        .collect();
    let masks: Vec<Option<Stretch>> = style
        .layers
        .iter()
        .map(|layer| {
            layer
                .mask
                .map(|mask| mask.channel.stretch(channels.lane(mask.channel.key())))
        })
        .collect();
    Measures {
        layers: measured,
        warps,
        masks,
        tone: None,
        // A split on a channel is measured here; on the lightness, after the curve.
        split: style
            .tone
            .as_ref()
            .and_then(|tone| tone.split.as_ref())
            .and_then(|split| {
                let channel = split.channel.as_ref()?;
                let lane = channels.lane(channel.key());
                split_band(lane.iter().map(|&v| v as f64), lane.len(), split)
            }),
        interior_fraction: channels.interior_fraction,
    }
}

/// A [`Split`]'s rank key for one value: undefined below every defined value, then
/// negated when the split ranks from the other end.
fn split_key(value: f64, split: &Split) -> f64 {
    let key = if value.is_finite() {
        value
    } else {
        f64::NEG_INFINITY
    };
    if split.invert { -key } else { key }
}

/// A [`Split`]'s band over a frame's values: the keys at ranks `1 − share − soft` and
/// `1 − share + soft`, read on at most a million evenly strided values. With
/// [`Split::bands`], the two keys either side of each boundary between bands (at the
/// bands' running share of the *defined* values, so a frame's interior never fills a
/// small band; an undefined sample sits wholly in the band its key's end reaches), the
/// soft held under half of the narrower band beside it.
fn split_band(values: impl Iterator<Item = f64>, len: usize, split: &Split) -> Option<Vec<f64>> {
    let stride = (len / 1_000_000).max(1);
    let mut keys: Vec<f64> = values
        .step_by(stride)
        .map(|v| split_key(v, split))
        .collect();
    if !split.bands.is_empty() {
        keys.retain(|key| key.is_finite());
    }
    if keys.is_empty() {
        return None;
    }
    let last = keys.len() - 1;
    let mut at = |rank: f64| {
        let index = ((rank.clamp(0.0, 1.0) * last as f64).round() as usize).min(last);
        *keys.select_nth_unstable_by(index, f64::total_cmp).1
    };
    if split.bands.is_empty() {
        let low = at(1.0 - split.share - split.soft);
        let high = at(1.0 - split.share + split.soft);
        return Some(vec![low, high]);
    }
    let total: f64 = split.bands.iter().map(|band| band.share).sum();
    let mut out = Vec::with_capacity(2 * (split.bands.len() - 1));
    let mut running = 0.0;
    for pair in split.bands.windows(2) {
        running += pair[0].share / total;
        let soft = split
            .soft
            .min(0.5 * pair[0].share / total)
            .min(0.5 * pair[1].share / total);
        out.push(at(running - soft));
        out.push(at(running + soft));
    }
    Some(out)
}

/// How far into the second ramp a value sits against one boundary's band: 0 below it,
/// 1 above, smoothstepped between (a step where the band has no width).
fn split_side(value: f64, split: &Split, [low, high]: [f64; 2]) -> f64 {
    let key = split_key(value, split);
    if !low.is_finite() || !high.is_finite() || !key.is_finite() || high <= low {
        return if key >= high { 1.0 } else { 0.0 };
    }
    let s = ((key - low) / (high - low)).clamp(0.0, 1.0);
    s * s * (3.0 - 2.0 * s)
}

/// Where a value sits among a [`Split`]'s bands: 0 the first band's ramp, 1 the next,
/// and so on, fractional inside a boundary's soft band ([`split_side`] summed over the
/// boundaries); for a two-ramp split, its one side.
fn split_position(value: f64, split: &Split, band: &[f64]) -> f64 {
    band.chunks_exact(2)
        .map(|pair| split_side(value, split, [pair[0], pair[1]]))
        .sum()
}

/// The samples half: a pure function of one sample's channels and the measures, so a
/// window of the frame composites to the bytes the whole frame has there.
fn composite(
    view: &Viewport,
    style: &Style,
    colormap: &Colormap,
    channels: &Channels,
    measures: &Measures,
) -> Vec<[f64; 3]> {
    let samples = (channels.width * channels.height) as usize;
    let measured = &measures.layers;
    let masks = &measures.masks;
    let warps: Vec<Option<(Warp, &Spend, &[f32])>> = style
        .layers
        .iter()
        .zip(&measures.warps)
        .map(|(layer, spend)| {
            layer
                .warp
                .zip(spend.as_ref())
                .map(|(warp, spend)| (warp, spend, channels.lane(warp.channel.key())))
        })
        .collect();
    let interior = style
        .interior
        .as_ref()
        .map_or(coloring::INTERIOR, |paint| paint.linear(colormap));
    let colors: Vec<Option<[f64; 3]>> = style
        .layers
        .iter()
        .map(|layer| layer.color.as_ref().map(|paint| paint.linear(colormap)))
        .collect();
    let highlights: Vec<[f64; 3]> = style
        .layers
        .iter()
        .map(|layer| {
            layer
                .light
                .as_ref()
                .and_then(|light| light.highlight.clone())
                .map_or([1.0; 3], |paint| paint.linear(colormap))
        })
        .collect();
    // A layer's period is counted in the view's rings: escape steps, unprojected.
    let ring = style.projection.map_or(1.0, |projection| projection.ring());
    let lights: Vec<Light> = style
        .layers
        .iter()
        .map(|layer| {
            let light = layer.light.clone().unwrap_or_default();
            // A periodic light's height is already its place in one ring.
            match light.period {
                Some(_) => Light {
                    bands: 1.0,
                    ..light
                },
                None => light,
            }
        })
        .collect();
    let smooth = channels.lane(Key::Field(FieldSpec::Smooth));
    let lanes: Vec<&[f32]> = style
        .layers
        .iter()
        .map(|layer| {
            layer
                .channel
                .map_or(&[][..], |source| channels.lane(source.key()))
        })
        .collect();
    let mask_lanes: Vec<&[f32]> = style
        .layers
        .iter()
        .map(|layer| {
            layer
                .mask
                .map_or(&[][..], |mask| channels.lane(mask.channel.key()))
        })
        .collect();
    let angle = style
        .layers
        .iter()
        .any(|layer| layer.kind == Kind::Pattern)
        .then(|| channels.lane(Key::Field(FieldSpec::Decomposition)));

    // A pure function of one sample's channels and the above.
    (0..samples)
        .into_par_iter()
        .map(|i| {
            let escaped = smooth[i].is_finite();
            let mut rgb = if escaped { [0.0; 3] } else { interior };
            for (index, layer) in style.layers.iter().enumerate() {
                let mut alpha = layer.opacity;
                if let (Some(mask), Some(stretch)) = (layer.mask, &masks[index]) {
                    let value = mask_lanes[index][i];
                    if !value.is_finite() {
                        continue;
                    }
                    let mut m = mask.channel.curve(stretch.position(value as f64));
                    if mask.invert {
                        m = 1.0 - m;
                    }
                    alpha *= m.powf(mask.power);
                }
                if alpha <= 0.0 {
                    continue;
                }
                match (&measured[index], layer.kind) {
                    (Measured::Palette { spend, palette }, _) => {
                        let value = lanes[index][i];
                        if !value.is_finite() {
                            continue;
                        }
                        let curve = |x: f64| layer.channel.map_or(x, |s| s.curve(x));
                        let mut position = curve(spend.position(value as f64));
                        if let Some((warp, bend, lane)) = &warps[index] {
                            let by = lane[i];
                            if by.is_finite() {
                                let toward = warp.channel.curve(bend.position(by as f64)) - 0.5;
                                position = (position + warp.amount * toward).clamp(0.0, 1.0);
                            }
                        }
                        let over = colormap.lookup(palette.place(position));
                        rgb = blend(rgb, over, layer.blend, alpha);
                    }
                    (Measured::Stretched(stretch), Kind::Light) => {
                        let value = lanes[index][i];
                        let [gx, gy] = layer.channel.map_or([f32::NAN; 2], |source| {
                            channels
                                .gradient(source.key())
                                .get(i)
                                .copied()
                                .unwrap_or([f32::NAN; 2])
                        });
                        if !(value.is_finite() && gx.is_finite()) {
                            continue;
                        }
                        let curve = |x: f64| layer.channel.map_or(x, |s| s.curve(x));
                        let height = curve(match lights[index].period {
                            Some(period) => periodic(value as f64, period * ring, 0.0),
                            None => stretch.position(value as f64),
                        });
                        let lit = shade(
                            rgb,
                            height,
                            [gx as f64, gy as f64],
                            &lights[index],
                            highlights[index],
                        );
                        rgb = mix(rgb, lit, alpha);
                    }
                    (Measured::Ranked(_) | Measured::Stretched(_), Kind::Sheet) => {
                        let value = lanes[index][i];
                        if !value.is_finite() {
                            continue;
                        }
                        let curve = |x: f64| layer.channel.map_or(x, |s| s.curve(x));
                        let mut sheet = layer.sheet.unwrap_or_default();
                        let position = curve(match (&measured[index], sheet.period) {
                            (_, Some(period)) => {
                                let position = periodic(value as f64, period * ring, sheet.phase);
                                (sheet.bands, sheet.phase) = (1.0, 0.0);
                                position
                            }
                            (Measured::Ranked(spend), None) => spend.position(value as f64),
                            (Measured::Stretched(stretch), None) => stretch.position(value as f64),
                            _ => unreachable!("the arm matched one of the two"),
                        });
                        let over = colors[index].unwrap_or(rgb);
                        rgb = blend(rgb, over, layer.blend, alpha * sheet.alpha(position));
                    }
                    (Measured::Ranked(_), _) => unreachable!("only a sheet is ranked"),
                    (Measured::Stretched(stretch), _) => {
                        let value = lanes[index][i];
                        if !value.is_finite() {
                            continue;
                        }
                        let curve = |x: f64| layer.channel.map_or(x, |s| s.curve(x));
                        let position = curve(match (layer.falloff, layer.channel) {
                            (Some(width), Some(source)) => {
                                let scale = match source.field {
                                    Some(FieldSpec::De { scale }) => scale,
                                    _ => 1.0,
                                };
                                falloff(value as f64 / (scale * view.width), width)
                            }
                            _ => stretch.position(value as f64),
                        });
                        let strength = position.powf(layer.power.unwrap_or(1.0));
                        let over = colors[index].unwrap_or([1.0; 3]);
                        rgb = blend(rgb, over, layer.blend, alpha * strength);
                    }
                    (Measured::Nothing, _) => {
                        let checker = layer.checker.unwrap_or_default();
                        let (Some(nu), Some(turn)) = (
                            smooth[i].is_finite().then_some(smooth[i] as f64),
                            angle.map(|lane| lane[i]).filter(|t| t.is_finite()),
                        ) else {
                            continue;
                        };
                        let across = (nu * checker.per_iteration).floor() as i64;
                        let along = (turn as f64 * checker.sectors as f64).floor() as i64;
                        if (across + along).rem_euclid(2) == 1 {
                            let over = colors[index].unwrap_or([1.0; 3]);
                            rgb = blend(rgb, over, layer.blend, alpha);
                        }
                    }
                }
            }
            rgb
        })
        .collect()
}

/// The stack as it is drawn: a layer at opacity 0 adds nothing to any sample (the
/// composite skips an alpha of 0), so it is dropped before anything is gathered or
/// measured for it, and its channel, view, trap or loop runs only if another layer reads
/// it. A knob or palette value turning a layer off thus saves that layer's work. The
/// measures of [`measure`] are of this stack, as [`paint_window`] reads them.
fn drawn(style: &Style) -> std::borrow::Cow<'_, Style> {
    if style.layers.iter().all(|layer| layer.opacity > 0.0) {
        return std::borrow::Cow::Borrowed(style);
    }
    let mut kept = style.clone();
    kept.layers.retain(|layer| layer.opacity > 0.0);
    std::borrow::Cow::Owned(kept)
}

/// Gather the whole of `view`, measure it, composite it and tone it: the frame's
/// measures, and its linear samples before the palette's rolloff.
fn measured_frame(
    view: &Viewport,
    family: &Family,
    maxiter: u32,
    style: &Style,
    colormap: &Colormap,
) -> Result<(Measures, Vec<[f64; 3]>), String> {
    style.validate()?;
    let style = &*drawn(style);
    let channels = gather(view, family, maxiter, style, Window::whole(view));
    measured_from(view, style, colormap, &channels)
}

/// The measure half over a frame's gathered channels, `style` already [`drawn`]: the
/// frame's measures, and its linear samples before the palette's rolloff. Everything
/// [`measured_frame`] does after the escape loop, which is all a recolour redoes.
fn measured_from(
    view: &Viewport,
    style: &Style,
    colormap: &Colormap,
    channels: &Channels,
) -> Result<(Measures, Vec<[f64; 3]>), String> {
    let mut measures = measure_layers(style, channels);
    let linear = composite(view, style, colormap, channels, &measures);
    let linear = posted(view, style, colormap, channels, linear)?;
    let linear = match &style.tone {
        Some(tone) => {
            let lifted = lift(linear, tone);
            measures.tone = tone_of(
                &lifted,
                tone,
                view.sample_width() as usize,
                view.supersample as usize,
            );
            let toned = tone_applied(lifted, measures.tone);
            if let Some(split) = tone.split.as_ref().filter(|split| split.channel.is_none()) {
                measures.split =
                    split_band(toned.iter().map(|&rgb| lightness(rgb)), toned.len(), split);
            }
            let sides = sides_of(tone, channels, &toned, measures.split.as_deref());
            tinted(toned, tone, colormap, sides.as_deref())
        }
        None => linear,
    };
    Ok((measures, linear))
}

/// Each sample's side of a tone's [`Split`] (0 the first ramp, 1 the second), from its
/// channel's lane or the toned sample's lightness; `None` without a split.
fn sides_of(
    tone: &Tone,
    channels: &Channels,
    toned: &[[f64; 3]],
    band: Option<&[f64]>,
) -> Option<Vec<f64>> {
    let (split, band) = (tone.split.as_ref()?, band?);
    Some(match &split.channel {
        Some(channel) => channels
            .lane(channel.key())
            .par_iter()
            .map(|&v| split_position(v as f64, split, band))
            .collect(),
        None => toned
            .par_iter()
            .map(|&rgb| split_position(lightness(rgb), split, band))
            .collect(),
    })
}

/// Iterate `view` once and composite the style's stack, sample by sample.
pub fn paint(
    view: &Viewport,
    family: &Family,
    maxiter: u32,
    style: &Style,
    palette: &Palette,
    colormap: &Colormap,
) -> Result<Painted, String> {
    let (measures, linear) = measured_frame(view, family, maxiter, style, colormap)?;
    Ok(Painted {
        linear: coloring::toned(linear, palette),
        interior_fraction: measures.interior_fraction,
        texture_flat: None,
    })
}

/// The measure half alone: every frame-wide statistic of `view`, its tone curve with
/// them. Measured over the frame a picture is then drawn at, [`tile`] draws exactly
/// [`paint`]'s picture; measured over a smaller frame of the same view (a preview),
/// the tiles are that preview's balance at full detail, at the preview's cost.
pub fn measure(
    view: &Viewport,
    family: &Family,
    maxiter: u32,
    style: &Style,
    colormap: &Colormap,
) -> Result<Measures, String> {
    Ok(measured_frame(view, family, maxiter, style, colormap)?.0)
}

/// What [`gather`] reads of a stack, and nothing else: two stacks with the same reads
/// gather the same channels over the same frame, whatever their colours, opacities above
/// 0, palettes, lights' settings or tone. A layer at opacity 0 is not drawn ([`drawn`]),
/// so it reads nothing: setting the only reader of a channel to 0 changes the reads. A
/// recolour ([`measure_gathered`]) is allowed exactly when the new stack's reads are the
/// gathered one's.
#[derive(PartialEq)]
struct Reads {
    fields: Vec<FieldSpec>,
    views: Vec<(View, Vec<FieldSpec>)>,
    lights: bool,
    field_lit: bool,
    inside: Option<u32>,
    bubbles: Vec<(Bubble, [bool; BUBBLE_READS])>,
    lines: Vec<Lines>,
    strokes: Vec<Stroke>,
    radials: Vec<[f64; 2]>,
    stir: Vec<Stir>,
    projection: Option<Projection>,
}

impl Reads {
    /// The reads of a stack already [`drawn`].
    fn of(style: &Style) -> Reads {
        Reads {
            fields: style.fields(),
            views: style.views(),
            lights: style.lights(),
            field_lit: field_lit(style),
            inside: style.inside(),
            bubbles: style.bubbles(),
            lines: style.lines(),
            strokes: style.strokes(),
            radials: style.radials(),
            stir: style.stir.clone(),
            projection: style.projection,
        }
    }
}

/// One frame's escape loop, kept: every channel a stack read over the whole of a view,
/// so the measure half can be taken again under another colormap or another stack with
/// the same [`Reads`] without iterating a single orbit ([`measure_gathered`]).
///
/// It holds a lane per channel per sample (four bytes each, more with gradients or
/// traps), so keeping one costs about what the measure itself allocated.
pub struct Gathered {
    view: Viewport,
    family: Family,
    maxiter: u32,
    reads: Reads,
    channels: Channels,
}

/// The escape loop of [`measure`] alone, over the whole of `view`, kept.
pub fn gather_frame(
    view: &Viewport,
    family: &Family,
    maxiter: u32,
    style: &Style,
) -> Result<Gathered, String> {
    style.validate()?;
    let style = &*drawn(style);
    Ok(Gathered {
        view: *view,
        family: *family,
        maxiter,
        reads: Reads::of(style),
        channels: gather(view, family, maxiter, style, Window::whole(view)),
    })
}

/// The measure half over a kept frame: exactly [`measure`]'s measures of
/// `gathered`'s view under `style` and `colormap`, the escape loop not run again.
/// Refused when `style` reads channels the gathered stack did not ([`Reads`]).
pub fn measure_gathered(
    gathered: &Gathered,
    style: &Style,
    colormap: &Colormap,
) -> Result<Measures, String> {
    style.validate()?;
    let style = &*drawn(style);
    if Reads::of(style) != gathered.reads {
        return Err(format!(
            "style '{}' reads channels the kept frame did not gather: measure it afresh",
            style.name
        ));
    }
    Ok(measured_from(&gathered.view, style, colormap, &gathered.channels)?.0)
}

impl Gathered {
    /// Whether this frame is `view` of `family` at `maxiter`: what a caller checks before
    /// recolouring a picture from it.
    pub fn is_of(&self, view: &Viewport, family: &Family, maxiter: u32) -> bool {
        // `Viewport` has no `PartialEq`; its `Debug` spells every `f64` exactly.
        format!("{:?}", self.view) == format!("{view:?}")
            && self.family == *family
            && self.maxiter == maxiter
    }
}

/// The first bytes of [`Measures::to_bytes`], with its version.
const MEASURES_MAGIC: &[u8; 4] = b"FWM1";

impl Measures {
    /// Every statistic here as exact bytes, each `f64` its bits: what another thread,
    /// worker or instance drawing the same picture reads back with
    /// [`Measures::from_bytes`] to composite tiles to the same bytes, instead of
    /// measuring the frame itself. A rank spend carries every valid sample (eight bytes
    /// each); the rest are a few hundred bytes.
    pub fn to_bytes(&self) -> Vec<u8> {
        let mut out = MEASURES_MAGIC.to_vec();
        out.extend_from_slice(&(self.layers.len() as u64).to_le_bytes());
        for measured in &self.layers {
            match measured {
                Measured::Palette { spend, .. } => {
                    out.push(0);
                    spend.write(&mut out);
                }
                Measured::Ranked(spend) => {
                    out.push(1);
                    spend.write(&mut out);
                }
                Measured::Stretched(stretch) => {
                    out.push(2);
                    stretch.write(&mut out);
                }
                Measured::Nothing => out.push(3),
            }
        }
        for spend in &self.warps {
            out.push(spend.is_some() as u8);
            if let Some(spend) = spend {
                spend.write(&mut out);
            }
        }
        for stretch in &self.masks {
            out.push(stretch.is_some() as u8);
            if let Some(stretch) = stretch {
                stretch.write(&mut out);
            }
        }
        out.push(self.tone.is_some() as u8);
        let (b, g) = self.tone_curve().unwrap_or((0.0, 0.0));
        out.extend_from_slice(&b.to_le_bytes());
        out.extend_from_slice(&g.to_le_bytes());
        out.extend_from_slice(&self.interior_fraction.to_le_bytes());
        // The light end's knots and a split's band follow only where a tone asked for
        // them, so the measures of every other stack are the bytes they always were.
        // Two keys (a split of two ramps, or of two bands) are written under flag 1; more
        // (three bands or over), flag 2, the count of its keys and then the keys.
        let high = self.tone.and_then(|curve| curve.high);
        if high.is_some() || self.split.is_some() {
            for (values, is_split) in [
                (high.map(|h| h.to_vec()), false),
                (self.split.clone(), true),
            ] {
                let banded = is_split && values.as_ref().is_some_and(|v| v.len() != 2);
                out.push(if banded { 2 } else { values.is_some() as u8 });
                if banded {
                    let count = values.as_ref().map_or(0, Vec::len) as u64;
                    out.extend_from_slice(&count.to_le_bytes());
                }
                for value in values.unwrap_or_default() {
                    out.extend_from_slice(&value.to_le_bytes());
                }
            }
        }
        out
    }

    /// The measures [`Measures::to_bytes`] wrote, for `style` (the stack they were
    /// measured under: a palette layer's settings are read from it, not carried).
    /// Refused when the bytes do not fit the stack's layers.
    pub fn from_bytes(bytes: &[u8], style: &Style) -> Result<Measures, String> {
        let style = &*drawn(style);
        let Some(rest) = bytes.strip_prefix(MEASURES_MAGIC) else {
            return Err("measures: these bytes are not a measure report".into());
        };
        let mut bytes = coloring::Bytes { rest };
        let count = bytes.u64()? as usize;
        if count != style.layers.len() {
            return Err(format!(
                "measures: they are of a stack of {count} layers, and style '{}' draws {}",
                style.name,
                style.layers.len()
            ));
        }
        let mut layers = Vec::with_capacity(count);
        for layer in &style.layers {
            let tag = bytes.u8()?;
            // The measure `measure_layers` takes of this layer, arm for arm.
            let expected = match (layer.kind, layer.channel) {
                (Kind::Palette, Some(_)) => 0,
                (Kind::Sheet, Some(_)) if layer.sheet.unwrap_or_default().rank => 1,
                (_, Some(_)) => 2,
                _ => 3,
            };
            if tag != expected {
                return Err(format!(
                    "measures: layer measure {tag} does not fit a {:?} layer of style '{}'",
                    layer.kind, style.name
                ));
            }
            layers.push(match tag {
                0 => Measured::Palette {
                    spend: Spend::read(&mut bytes)?,
                    palette: layer.palette.unwrap_or_default(),
                },
                1 => Measured::Ranked(Spend::read(&mut bytes)?),
                2 => Measured::Stretched(Stretch::read(&mut bytes)?),
                _ => Measured::Nothing,
            });
        }
        // A warp's and a mask's measure is there exactly when the layer has one.
        let present = |bytes: &mut coloring::Bytes, has: bool, what: &str| {
            let flag = bytes.u8()?;
            if flag > 1 || (flag == 1) != has {
                return Err(format!("measures: a {what} measure does not fit the stack"));
            }
            Ok(has)
        };
        let mut warps = Vec::with_capacity(count);
        for layer in &style.layers {
            let has = present(&mut bytes, layer.warp.is_some(), "warp")?;
            warps.push(if has {
                Some(Spend::read(&mut bytes)?)
            } else {
                None
            });
        }
        let mut masks = Vec::with_capacity(count);
        for layer in &style.layers {
            let has = present(&mut bytes, layer.mask.is_some(), "mask")?;
            masks.push(if has {
                Some(Stretch::read(&mut bytes)?)
            } else {
                None
            });
        }
        let toned = bytes.u8()? != 0;
        let (b, g) = (bytes.f64()?, bytes.f64()?);
        let interior_fraction = bytes.f64()?;
        let (mut high, mut split) = (None, None);
        if !bytes.rest.is_empty() {
            if bytes.u8()? == 1 {
                high = Some([bytes.f64()?, bytes.f64()?, bytes.f64()?]);
            }
            match bytes.u8()? {
                1 => split = Some(vec![bytes.f64()?, bytes.f64()?]),
                2 => {
                    let count = bytes.u64()? as usize;
                    if count > 1 << 16 {
                        return Err("measures: a split of too many bands".into());
                    }
                    let mut keys = Vec::with_capacity(count);
                    for _ in 0..count {
                        keys.push(bytes.f64()?);
                    }
                    split = Some(keys);
                }
                _ => {}
            }
        }
        if !bytes.rest.is_empty() {
            return Err("measures: bytes are left over after the last statistic".into());
        }
        let tone = &style.tone;
        if high.is_some() && !tone.as_ref().is_some_and(|tone| tone.p90.is_some()) {
            return Err("measures: a light end's knots do not fit the stack's tone".into());
        }
        let keys = |split: &Split| 2 * (split.order().len() - 1);
        if split.as_ref().is_some_and(|band| {
            !tone
                .as_ref()
                .and_then(|tone| tone.split.as_ref())
                .is_some_and(|split| keys(split) == band.len())
        }) {
            return Err("measures: a split's band does not fit the stack's tone".into());
        }
        Ok(Measures {
            layers,
            warps,
            masks,
            tone: toned.then_some(Curve { b, g, high }),
            split,
            interior_fraction,
        })
    }
}

/// The samples half over one window of `view`'s sample grid, against `measures`:
/// linear-light samples with the tone curve and the palette's rolloff laid on, as
/// [`Painted::linear`] holds them for the same samples of the whole frame.
#[allow(clippy::too_many_arguments)]
pub(crate) fn paint_window(
    view: &Viewport,
    family: &Family,
    maxiter: u32,
    style: &Style,
    palette: &Palette,
    colormap: &Colormap,
    measures: &Measures,
    window: Window,
) -> Result<Vec<[f64; 3]>, String> {
    style.validate()?;
    if !style.post.is_empty() {
        return Err(format!(
            "style '{}' has a post stage, which reads the whole frame: draw it whole, not in tiles",
            style.name
        ));
    }
    let style = &*drawn(style);
    if measures.layers.len() != style.layers.len() {
        return Err(format!(
            "the measures are of a stack of {} layers, and style '{}' has {}",
            measures.layers.len(),
            style.name,
            style.layers.len()
        ));
    }
    let whole = Window::whole(view);
    let beyond = |start: u32, len: u32, end: u32| start.checked_add(len).is_none_or(|e| e > end);
    if window.width == 0
        || window.height == 0
        || beyond(window.col, window.width, whole.width)
        || beyond(window.row, window.height, whole.height)
    {
        return Err(format!(
            "window {window:?} is not inside the frame's {}x{} samples",
            whole.width, whole.height
        ));
    }
    let channels = gather(view, family, maxiter, style, window);
    let linear = composite(view, style, colormap, &channels, measures);
    let linear = match &style.tone {
        Some(tone) => {
            let toned = tone_applied(lift(linear, tone), measures.tone);
            let sides = sides_of(tone, &channels, &toned, measures.split.as_deref());
            tinted(toned, tone, colormap, sides.as_deref())
        }
        None => linear,
    };
    Ok(coloring::toned(linear, palette))
}

/// One tile of the finished picture: output pixels `[x, x + width) × [y, y + height)`
/// of `view`, as sRGB8 (`RGB`, row-major), composited against `measures`.
///
/// The tile gathers the samples the whole frame's Lanczos reduction reads for those
/// pixels — its own and an apron of the filter's reach — at the frame's own sample
/// coordinates, and reduces them through the frame's own kernels
/// ([`crate::resample::downsample_crop`]). So tiles measured against [`measure`] of
/// `view` itself stitch to [`paint`]'s picture byte for byte.
#[allow(clippy::too_many_arguments)]
pub fn tile(
    view: &Viewport,
    family: &Family,
    maxiter: u32,
    style: &Style,
    palette: &Palette,
    colormap: &Colormap,
    measures: &Measures,
    crop: Crop,
) -> Result<Vec<u8>, String> {
    let (out_width, out_height) = (view.out_width as usize, view.out_height as usize);
    let beyond =
        |start: usize, len: usize, end: usize| start.checked_add(len).is_none_or(|e| e > end);
    if crop.width == 0
        || crop.height == 0
        || beyond(crop.x, crop.width, out_width)
        || beyond(crop.y, crop.height, out_height)
    {
        return Err(format!(
            "tile {crop:?} is not inside the {out_width}x{out_height} picture"
        ));
    }
    let (source_width, source_height) =
        (view.sample_width() as usize, view.sample_height() as usize);
    let source = resample::source_of(
        crop,
        source_width,
        source_height,
        out_width,
        out_height,
        view.supersample,
    );
    let window = Window {
        col: source.x as u32,
        row: source.y as u32,
        width: source.width as u32,
        height: source.height as u32,
    };
    let linear = paint_window(
        view, family, maxiter, style, palette, colormap, measures, window,
    )?;
    Ok(resample::downsample_crop(
        &linear,
        source,
        source_width,
        source_height,
        out_width,
        out_height,
        crop,
        view.supersample,
    ))
}

/// CIE `L*` over 100 of a linear-light colour, clamped to `[0, 1]` first.
pub(crate) fn lightness(rgb: [f64; 3]) -> f64 {
    let y = (0.2126 * rgb[0].clamp(0.0, 1.0)
        + 0.7152 * rgb[1].clamp(0.0, 1.0)
        + 0.0722 * rgb[2].clamp(0.0, 1.0))
    .clamp(0.0, 1.0);
    let f = if y > LSTAR_KNEE.powi(3) {
        y.cbrt()
    } else {
        y / (3.0 * LSTAR_KNEE * LSTAR_KNEE) + 4.0 / 29.0
    };
    (116.0 * f - 16.0) / 100.0
}

/// The luminance a lightness ([`lightness`]) is of.
fn luminance_of(lightness: f64) -> f64 {
    let f = (lightness * 100.0 + 16.0) / 116.0;
    if f > LSTAR_KNEE {
        f * f * f
    } else {
        3.0 * LSTAR_KNEE * LSTAR_KNEE * (f - 4.0 / 29.0)
    }
}

const LSTAR_KNEE: f64 = 6.0 / 29.0;

/// The exponent [`Tone`] spends: `g` with `median^g = target`, within the limit.
pub(crate) fn tone_exponent(median: f64, target: f64) -> f64 {
    if !(median > 0.0 && median < 1.0) {
        return 1.0;
    }
    (target.ln() / median.ln()).clamp(1.0 / TONE_LIMIT, TONE_LIMIT)
}

/// The tone curve's constants `(b, g)`: `L ↦ b + (1 − b)·L^g` carrying the measured
/// `median` to `tone.median` and, when the tone asks, the measured `p10` to its own.
///
/// With no `p10` the floor is 0 and `g` is solved outright. With one, `b` follows
/// from `g` through the median and `g` is searched on a log grid within the limit
/// for the 10th percentile's best fit — a grid rather than a root-finder because
/// the fit need not cross zero, and the nearest miss is still the right curve.
pub(crate) fn tone_curve(median: f64, p10: f64, tone: &Tone) -> (f64, f64) {
    let Some(target_low) = tone.p10 else {
        return (0.0, tone_exponent(median, tone.median));
    };
    if !(median > 0.0 && median < 1.0 && p10 >= 0.0 && p10 < median) {
        return (0.0, tone_exponent(median, tone.median));
    }
    let floor = |g: f64| {
        let m = median.powf(g);
        (tone.median - m) / (1.0 - m)
    };
    let mut best = (f64::INFINITY, 0.0, 1.0);
    for step in 0..=400 {
        let g = TONE_LIMIT.powf(step as f64 / 200.0 - 1.0);
        let b = floor(g);
        if !b.is_finite() || b >= tone.median {
            continue;
        }
        let miss = (b + (1.0 - b) * p10.powf(g) - target_low).abs();
        if miss < best.0 {
            best = (miss, b, g);
        }
    }
    (best.1, best.2)
}

/// How close the picture's median and p10 must come to the targets before the tone
/// pass stops re-solving its curve: well inside the band `style tones` checks.
const TONE_SETTLED: f64 = 0.001;

/// How many times the curve is re-solved against the picture it makes.
const TONE_REFINEMENTS: usize = 3;

/// One sample through the tone curve ([`Curve`]), its hue and chroma kept.
fn tone_sample(rgb: [f64; 3], curve: &Curve) -> [f64; 3] {
    let l = lightness(rgb);
    let before = luminance_of(l);
    if before <= 0.0 {
        return [luminance_of(curve.lightness(0.0)); 3];
    }
    let scale = luminance_of(curve.lightness(l)) / before;
    rgb.map(|c| c.clamp(0.0, 1.0) * scale)
}

/// The **picture's** median, 10th- and 90th-percentile lightness: each output pixel the
/// mean of its `ss × ss` block of samples in linear light (each sample through the
/// curve first, when one is given), read on every `stride`-th pixel.
///
/// The block mean stands in for the resample's Lanczos filter: the percentiles of the
/// two agree to the third decimal, and the mean is a few additions a pixel.
fn picture_percentiles(
    linear: &[[f64; 3]],
    width: usize,
    ss: usize,
    curve: Option<&Curve>,
) -> Option<(f64, f64, f64)> {
    let ss = ss.max(1);
    let out_width = width / ss;
    let pixels = if out_width == 0 {
        0
    } else {
        linear.len() / (ss * ss * out_width) * out_width
    };
    let stride = (pixels / 1_000_000).max(1);
    let mut sampled: Vec<f64> = (0..pixels)
        .into_par_iter()
        .step_by(stride)
        .map(|pixel| {
            let (row, col) = (pixel / out_width, pixel % out_width);
            let mut sum = [0.0; 3];
            for dy in 0..ss {
                let start = (row * ss + dy) * width + col * ss;
                for &rgb in &linear[start..start + ss] {
                    let rgb = match curve {
                        Some(curve) => tone_sample(rgb, curve),
                        None => rgb.map(|c| c.clamp(0.0, 1.0)),
                    };
                    for k in 0..3 {
                        sum[k] += rgb[k];
                    }
                }
            }
            let n = (ss * ss) as f64;
            lightness(sum.map(|c| c / n))
        })
        .collect();
    if sampled.is_empty() {
        return None;
    }
    let middle = sampled.len() / 2;
    let median = *sampled.select_nth_unstable_by(middle, f64::total_cmp).1;
    let tenth = sampled.len() / 10;
    let p10 = *sampled.select_nth_unstable_by(tenth, f64::total_cmp).1;
    let ninetieth = (sampled.len() * 9 / 10).min(sampled.len() - 1);
    let p90 = *sampled.select_nth_unstable_by(ninetieth, f64::total_cmp).1;
    Some((median, p10, p90))
}

/// Measure the **picture's** lightness and carry it to the tone's targets.
///
/// The percentiles are the finished picture's, not the samples': each output pixel
/// is its block of supersamples averaged ([`picture_percentiles`]), because that is
/// what a person, and `style tones`, reads. A thin dark filament or a sub-pixel bead
/// is a dark sample but only a darker pixel, so the samples' median sits below the
/// picture's, and by how much depends on the supersample: measured on the samples, a
/// 2560x1600 ss2 frame drew up to 0.03 lighter than the target its samples met.
///
/// The curve is applied to the samples and the average is taken after it, and the
/// average of a curve is not the curve of the average, so one solve lands near the
/// target rather than on it. The picture the curve would make is measured without
/// being made, and the solve is repeated with the targets moved by the miss, up to
/// [`TONE_REFINEMENTS`] times; one curve is applied, once. At supersample 1 the
/// picture is the samples and the first solve is exact.
///
/// The pass is three steps so a frame drawn in tiles can take the curve from one frame
/// and lay it on another: [`lift`] and [`tone_applied`] are per sample, and only
/// [`tone_of`] reads the frame.
#[cfg(test)]
fn toned(linear: Vec<[f64; 3]>, tone: &Tone, width: usize, ss: usize) -> Vec<[f64; 3]> {
    let linear = lift(linear, tone);
    let curve = tone_of(&linear, tone, width, ss);
    tone_applied(linear, curve)
}

/// The tone's log-density curve on every sample ([`Tone::log_density`]); the samples
/// as they are without one.
fn lift(linear: Vec<[f64; 3]>, tone: &Tone) -> Vec<[f64; 3]> {
    match tone.log_density {
        None => linear,
        Some(k) => linear
            .into_par_iter()
            .map(|rgb| {
                let rgb = rgb.map(|c| c.clamp(0.0, 1.0));
                let before = luminance_of(lightness(rgb));
                if before <= 0.0 {
                    return rgb;
                }
                lifted(rgb, before, log_density(before, k))
            })
            .collect(),
    }
}

/// The curve carrying a lifted frame's picture to the tone's targets, or `None` where
/// the frame has no picture or already meets them.
///
/// With a [`Tone::p90`] the light end's remap is solved on the base curve's picture
/// ([`highlight_of`]), and the refinements then move all three aims together, since the
/// remap lifts samples a pixel's block averages with others below the median.
fn tone_of(linear: &[[f64; 3]], tone: &Tone, width: usize, ss: usize) -> Option<Curve> {
    let (median, p10, _) = picture_percentiles(linear, width, ss, None)?;
    let (mut b, mut g) = tone_curve(median, p10, tone);
    let solve_high = |b: f64, g: f64, aim: Option<f64>| {
        aim.and_then(|aim| highlight_of(linear, width, ss, Curve { b, g, high: None }, aim))
    };
    let mut high = solve_high(b, g, tone.p90);
    if ss > 1 {
        let mut aim = tone.clone();
        let rounds = match tone.p90 {
            Some(_) => HIGHLIGHT_REFINEMENTS,
            None => TONE_REFINEMENTS,
        };
        for _ in 0..rounds {
            let curve = Curve { b, g, high };
            let Some((got, got_low, got_high)) =
                picture_percentiles(linear, width, ss, Some(&curve))
            else {
                break;
            };
            let low_miss = tone.p10.map_or(0.0, |target| target - got_low);
            let miss = tone.median - got;
            // A light end already past the target is the frame's own (the remap only
            // lifts): only one the remap is carrying is pulled back to it.
            let high_miss = tone.p90.map_or(0.0, |target| match high {
                Some(_) => target - got_high,
                None => (target - got_high).max(0.0),
            });
            if miss.abs() < TONE_SETTLED
                && low_miss.abs() < TONE_SETTLED
                && high_miss.abs() < TONE_SETTLED
            {
                break;
            }
            aim.median = (aim.median + miss).clamp(0.01, 0.99);
            aim.p10 = aim
                .p10
                .map(|low| (low + low_miss).clamp(0.0, aim.median - 0.01));
            // The median's own ceiling is within 0.01 of the light end's, so the floor
            // under the light end stops at that ceiling.
            aim.p90 = aim
                .p90
                .map(|top| (top + high_miss).clamp((aim.median + 0.01).min(0.999), 0.999));
            (b, g) = tone_curve(median, p10, &aim);
            high = solve_high(b, g, aim.p90);
        }
    }
    if b == 0.0 && (g - 1.0).abs() < 1e-9 && high.is_none() {
        return None;
    }
    Some(Curve { b, g, high })
}

/// How many times a tone with a [`Tone::p90`] is re-solved against the picture it makes:
/// three aims moving together settle more slowly than two.
const HIGHLIGHT_REFINEMENTS: usize = 6;

/// The knots `[m, x, t]` of [`Tone::p90`]'s remap over the frame under the curve `base`:
/// `m` and `x` the picture's median and 90th percentile under it and `t` the aim, held
/// so the rise from `m` to `x` is within [`HIGHLIGHT_LIMIT`] of the even slope (and `t`
/// below 1). `None` where the picture has no light end above its median to remap, or
/// already reaches the aim: the remap only lifts.
fn highlight_of(
    linear: &[[f64; 3]],
    width: usize,
    ss: usize,
    base: Curve,
    aim: f64,
) -> Option<[f64; 3]> {
    let (m, _, x) = picture_percentiles(linear, width, ss, Some(&base))?;
    if !(x > m + 1e-3 && x < 1.0 - 1e-3) || aim <= x {
        return None;
    }
    let high = (m + (x - m) * HIGHLIGHT_LIMIT).min(1.0 - 1e-3);
    Some([m, x, aim.min(high.max(x))])
}

/// A tone curve [`tone_of`] solved, laid on every sample; the samples untouched
/// without one.
fn tone_applied(linear: Vec<[f64; 3]>, curve: Option<Curve>) -> Vec<[f64; 3]> {
    let Some(curve) = curve else {
        return linear;
    };
    linear
        .into_par_iter()
        .map(|rgb| tone_sample(rgb, &curve))
        .collect()
}

/// The palette as a ramp by lightness, which [`Tone::tint`] reads: the map's OKLab
/// `a`, `b` in [`TintRamp::BINS`] bins of OKLab lightness over `[0, 1]`, each bin the
/// mean of the map's colours of that lightness (read at [`TintRamp::SAMPLES`] even
/// positions), a bin no colour fell in interpolated from its neighbours and held
/// flat beyond the map's own ends. A map whose lightness climbs end to end (a ramp
/// drawn from a picture's colour at each lightness) reads back exactly; one that
/// turns back on itself averages the colours it gives a lightness.
pub(crate) struct TintRamp {
    /// One ramp per hue group ([`Tone::tint_hues`]), each `a`, `b` by lightness bin.
    groups: Vec<Vec<[f64; 2]>>,
    /// Given ramps ([`Tone::ramps`], the larger group first) choose a sample's group by
    /// hue, a grey one joining the first ([`TintRamp::group_of`]); a map's, by colour.
    by_hue: bool,
}

impl TintRamp {
    const BINS: usize = 256;
    const SAMPLES: usize = 1024;
    /// Below this OKLab chroma a map colour has no hue worth grouping.
    const GREY_CHROMA: f64 = 0.04;
    /// A second hue group needs this share of the map's chromatic colours...
    pub(crate) const GROUP_SHARE: f64 = 0.15;
    /// ...and its centre this many degrees from the first's.
    pub(crate) const GROUP_APART: f64 = 60.0;
    /// Below this OKLab chroma a sample's hue is noise: given ramps send it to their
    /// first group.
    const GREY_SAMPLE: f64 = 0.02;

    fn samples(colormap: &Colormap) -> Vec<[f64; 3]> {
        (0..Self::SAMPLES)
            .map(|k| {
                let rgb = colormap.lookup(k as f64 / (Self::SAMPLES - 1) as f64);
                crate::colormap::linear_srgb_to_oklab(rgb.map(|c| c.clamp(0.0, 1.0)))
            })
            .collect()
    }

    /// The one ramp of every colour of the map.
    pub(crate) fn of(colormap: &Colormap) -> TintRamp {
        TintRamp {
            groups: vec![Self::ramp(&Self::samples(colormap))],
            by_hue: false,
        }
    }

    /// A ramp per hue group of the map ([`Tone::tint_hues`]); grey colours join none
    /// unless the map has only one group.
    pub(crate) fn of_hues(colormap: &Colormap) -> TintRamp {
        let samples = Self::samples(colormap);
        let hue = |lab: &[f64; 3]| lab[2].atan2(lab[1]).to_degrees();
        let apart = |a: f64, b: f64| ((a - b + 540.0) % 360.0 - 180.0).abs();
        let centre = |angles: &[f64]| {
            let (s, c) = angles.iter().fold((0.0, 0.0), |(s, c), a| {
                (s + a.to_radians().sin(), c + a.to_radians().cos())
            });
            s.atan2(c).to_degrees()
        };
        let chromatic: Vec<&[f64; 3]> = samples
            .iter()
            .filter(|lab| lab[1].hypot(lab[2]) >= Self::GREY_CHROMA)
            .collect();
        let hues: Vec<f64> = chromatic.iter().map(|lab| hue(lab)).collect();
        if hues.is_empty() {
            return Self::of(colormap);
        }
        let first = centre(&hues);
        let far = hues.iter().copied().fold(first, |best, h| {
            if apart(h, first) > apart(best, first) {
                h
            } else {
                best
            }
        });
        let mut centres = [first, far];
        for _ in 0..20 {
            let (near, other): (Vec<f64>, Vec<f64>) = hues
                .iter()
                .partition(|&&h| apart(h, centres[0]) <= apart(h, centres[1]));
            if near.is_empty() || other.is_empty() {
                break;
            }
            centres = [centre(&near), centre(&other)];
        }
        let in_first = |h: f64| apart(h, centres[0]) <= apart(h, centres[1]);
        let share = hues.iter().filter(|&&h| in_first(h)).count() as f64 / hues.len() as f64;
        if share.min(1.0 - share) < Self::GROUP_SHARE
            || apart(centres[0], centres[1]) < Self::GROUP_APART
        {
            return Self::of(colormap);
        }
        let (a, b): (Vec<[f64; 3]>, Vec<[f64; 3]>) =
            chromatic.into_iter().partition(|lab| in_first(hue(lab)));
        TintRamp {
            groups: vec![Self::ramp(&a), Self::ramp(&b)],
            by_hue: false,
        }
    }

    /// The ramps a tone gives ([`Tone::ramps`]): each group's `[L, a, b]` points read
    /// as samples, so a point fills its bin, the bins between two are interpolated and
    /// the ends held flat.
    pub(crate) fn given(ramps: &[Vec<[f64; 3]>]) -> TintRamp {
        TintRamp {
            groups: ramps.iter().map(|points| Self::ramp(points)).collect(),
            by_hue: true,
        }
    }

    fn ramp(samples: &[[f64; 3]]) -> Vec<[f64; 2]> {
        let mut sums = vec![[0.0f64; 3]; Self::BINS];
        for lab in samples {
            let bin = Self::bin(lab[0]).round() as usize;
            sums[bin][0] += lab[1];
            sums[bin][1] += lab[2];
            sums[bin][2] += 1.0;
        }
        let filled: Vec<(usize, [f64; 2])> = sums
            .iter()
            .enumerate()
            .filter(|(_, s)| s[2] > 0.0)
            .map(|(i, s)| (i, [s[0] / s[2], s[1] / s[2]]))
            .collect();
        (0..Self::BINS)
            .map(|i| {
                let after = filled.partition_point(|&(j, _)| j < i);
                match (after.checked_sub(1).map(|b| filled[b]), filled.get(after)) {
                    (_, Some(&(j, ab))) if j == i => ab,
                    (Some((j0, a0)), Some(&(j1, a1))) => {
                        let t = (i - j0) as f64 / (j1 - j0) as f64;
                        [a0[0] + (a1[0] - a0[0]) * t, a0[1] + (a1[1] - a0[1]) * t]
                    }
                    (Some((_, ab)), None) | (None, Some(&(_, ab))) => ab,
                    (None, None) => [0.0; 2],
                }
            })
            .collect()
    }

    fn bin(lightness: f64) -> f64 {
        lightness.clamp(0.0, 1.0) * (Self::BINS - 1) as f64
    }

    /// The map's `a`, `b` at an OKLab lightness, between bins linearly (the first
    /// group's: the whole map's when it has one).
    #[cfg(test)]
    pub(crate) fn at(&self, lightness: f64) -> [f64; 2] {
        Self::read(&self.groups[0], lightness)
    }

    /// The `a`, `b` a sample of OKLab `lab` walks toward: the group whose colour at its
    /// lightness is nearest its own.
    pub(crate) fn toward(&self, lab: [f64; 3]) -> [f64; 2] {
        if self.by_hue {
            return Self::read(&self.groups[self.group_of(lab)], lab[0]);
        }
        let mut best = Self::read(&self.groups[0], lab[0]);
        for group in &self.groups[1..] {
            let other = Self::read(group, lab[0]);
            let miss = |c: [f64; 2]| (c[0] - lab[1]).hypot(c[1] - lab[2]);
            if miss(other) < miss(best) {
                best = other;
            }
        }
        best
    }

    /// The `a`, `b` at an OKLab lightness of a [`Split`]'s position among its bands
    /// (`order`, each band's group): a whole position is that band's group, one between
    /// two the mix of theirs. A two-ramp split's order is the first two groups, its
    /// position its side (0 the first, 1 the second).
    pub(crate) fn along(&self, lightness: f64, position: f64, order: &[usize]) -> [f64; 2] {
        let last = order.len().saturating_sub(1);
        let position = position.clamp(0.0, last as f64);
        let index = (position.floor() as usize).min(last.saturating_sub(1));
        let side = position - index as f64;
        let group = |at: usize| &self.groups[order[at].min(self.groups.len() - 1)];
        let first = Self::read(group(index), lightness);
        let second = Self::read(group((index + 1).min(last)), lightness);
        [
            first[0] + (second[0] - first[0]) * side,
            first[1] + (second[1] - first[1]) * side,
        ]
    }

    /// The chroma [`Tone::chroma`] moves a sample of OKLab `lab` toward: that of the
    /// group whose hue at its lightness is nearest its own.
    pub(crate) fn chroma_toward(&self, lab: [f64; 3]) -> f64 {
        let [a, b] = Self::read(&self.groups[self.group_of(lab)], lab[0]);
        a.hypot(b)
    }

    /// The group whose hue at the sample's lightness is nearest the sample's own; a
    /// sample below [`TintRamp::GREY_SAMPLE`] chroma has no hue to go by and joins the
    /// first group when the ramps were given (the larger), else none is preferred.
    fn group_of(&self, lab: [f64; 3]) -> usize {
        if self.by_hue && lab[1].hypot(lab[2]) < Self::GREY_SAMPLE {
            return 0;
        }
        let hue = lab[2].atan2(lab[1]);
        let turn = |group: &Vec<[f64; 2]>| {
            let [a, b] = Self::read(group, lab[0]);
            ((b.atan2(a) - hue + 3.0 * std::f64::consts::PI).rem_euclid(2.0 * std::f64::consts::PI)
                - std::f64::consts::PI)
                .abs()
        };
        (0..self.groups.len())
            .min_by(|&i, &j| turn(&self.groups[i]).total_cmp(&turn(&self.groups[j])))
            .unwrap_or(0)
    }

    fn read(ab: &[[f64; 2]], lightness: f64) -> [f64; 2] {
        let position = Self::bin(lightness);
        let index = (position.floor() as usize).min(Self::BINS - 2);
        let t = position - index as f64;
        let (a, b) = (ab[index], ab[index + 1]);
        [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t]
    }
}

/// How many halvings [`tint_sample`] spends finding the most chroma a tinted colour
/// keeps inside the gamut: 2⁻¹² of its chroma, well under a step of 8-bit sRGB.
const TINT_GAMUT_STEPS: usize = 12;

/// One sample through [`Tone::tint`]: its OKLab `a`, `b` moved `amount` of the way to
/// the ramp's at its lightness, then scaled back toward grey only as far as the gamut
/// needs. Lightness is the sample's own throughout.
pub(crate) fn tint_sample(rgb: [f64; 3], ramp: &TintRamp, amount: f64) -> [f64; 3] {
    use crate::colormap::linear_srgb_to_oklab;
    let lab = linear_srgb_to_oklab(rgb.map(|c| c.clamp(0.0, 1.0)));
    let [ta, tb] = ramp.toward(lab);
    let a = lab[1] + (ta - lab[1]) * amount;
    let b = lab[2] + (tb - lab[2]) * amount;
    in_gamut(lab[0], a, b)
}

/// One sample through [`Tone::chroma`]: its OKLab chroma moved `amount` of the way to
/// its hue group's at its lightness ([`TintRamp::chroma_toward`]), its lightness and
/// hue kept, then scaled back toward grey only as far as the gamut needs. A sample
/// below [`TintRamp::GREY_SAMPLE`] chroma, its hue noise, is returned as it came.
pub(crate) fn chroma_sample(rgb: [f64; 3], ramp: &TintRamp, amount: f64) -> [f64; 3] {
    use crate::colormap::linear_srgb_to_oklab;
    let rgb = rgb.map(|c| c.clamp(0.0, 1.0));
    let lab = linear_srgb_to_oklab(rgb);
    if lab[1].hypot(lab[2]) < TintRamp::GREY_SAMPLE {
        return rgb;
    }
    chroma_to(rgb, ramp.chroma_toward(lab), amount)
}

/// A sample's OKLab chroma moved `amount` of the way to `wanted`, its lightness and hue
/// kept, then scaled back toward grey only as far as the gamut needs; a sample below
/// [`TintRamp::GREY_SAMPLE`] chroma, its hue noise, as it came.
fn chroma_to(rgb: [f64; 3], wanted: f64, amount: f64) -> [f64; 3] {
    let rgb = rgb.map(|c| c.clamp(0.0, 1.0));
    let lab = crate::colormap::linear_srgb_to_oklab(rgb);
    let chroma = lab[1].hypot(lab[2]);
    if chroma < TintRamp::GREY_SAMPLE {
        return rgb;
    }
    let scale = (chroma + (wanted - chroma) * amount).max(0.0) / chroma;
    in_gamut(lab[0], lab[1] * scale, lab[2] * scale)
}

/// The linear sRGB of OKLab `(l, a, b)`, its chroma scaled back toward grey (lightness
/// and hue kept) only as far as the gamut needs, within 2⁻[`TINT_GAMUT_STEPS`].
fn in_gamut(l: f64, a: f64, b: f64) -> [f64; 3] {
    use crate::colormap::oklab_to_linear_srgb;
    let at = |scale: f64| oklab_to_linear_srgb([l, a * scale, b * scale]);
    let inside = |rgb: [f64; 3]| rgb.iter().all(|c| (-1e-9..=1.0 + 1e-9).contains(c));
    let full = at(1.0);
    if inside(full) {
        return full.map(|c| c.clamp(0.0, 1.0));
    }
    let (mut low, mut high) = (0.0, 1.0);
    for _ in 0..TINT_GAMUT_STEPS {
        let middle = 0.5 * (low + high);
        if inside(at(middle)) {
            low = middle;
        } else {
            high = middle;
        }
    }
    at(low).map(|c| c.clamp(0.0, 1.0))
}

/// The tone's tint ([`Tone::tint`]) and then its chroma pass ([`Tone::chroma`]) on
/// every sample, both reading the tone's own ramps where it gives them
/// ([`Tone::ramps`]), else the map's; the samples as they are with neither, or both
/// at 0.
///
/// With a [`Split`]'s `sides` (one per sample, 0 the first ramp and 1 the second; with
/// bands, a position among them, [`TintRamp::along`]), both walk toward the two ramps'
/// colour at the sample's lightness mixed by its side, and the chroma pass toward that
/// mix's chroma, so a sample in the soft band between greys a little rather than taking
/// a hue of neither.
fn tinted(
    linear: Vec<[f64; 3]>,
    tone: &Tone,
    colormap: &Colormap,
    sides: Option<&[f64]>,
) -> Vec<[f64; 3]> {
    let amount = tone.tint.filter(|&amount| amount > 0.0);
    let chroma = tone.chroma.filter(|&share| share > 0.0);
    if amount.is_none() && chroma.is_none() {
        return linear;
    }
    let ramp = match &tone.ramps {
        Some(ramps) => TintRamp::given(ramps),
        None if tone.tint_hues == Some(true) => TintRamp::of_hues(colormap),
        None => TintRamp::of(colormap),
    };
    if let Some(sides) = sides.filter(|_| ramp.groups.len() > 1) {
        let order = tone.split.as_ref().map_or_else(|| vec![0, 1], Split::order);
        return linear
            .into_par_iter()
            .zip(sides.par_iter())
            .map(|(rgb, &side)| {
                let rgb = rgb.map(|c| c.clamp(0.0, 1.0));
                let lab = crate::colormap::linear_srgb_to_oklab(rgb);
                let [ta, tb] = ramp.along(lab[0], side, &order);
                let rgb = amount.map_or(rgb, |amount| {
                    in_gamut(
                        lab[0],
                        lab[1] + (ta - lab[1]) * amount,
                        lab[2] + (tb - lab[2]) * amount,
                    )
                });
                chroma.map_or(rgb, |share| chroma_to(rgb, ta.hypot(tb), share))
            })
            .collect();
    }
    linear
        .into_par_iter()
        .map(|rgb| {
            let rgb = amount.map_or(rgb, |amount| tint_sample(rgb, &ramp, amount));
            chroma.map_or(rgb, |share| chroma_sample(rgb, &ramp, share))
        })
        .collect()
}

/// Blend `over` onto `under` channel by channel, then take `alpha` of the result.
fn blend(under: [f64; 3], over: [f64; 3], mode: Blend, alpha: f64) -> [f64; 3] {
    let mut out = [0.0; 3];
    for k in 0..3 {
        let a = under[k].clamp(0.0, 1.0);
        let b = over[k].clamp(0.0, 1.0);
        out[k] = under[k] + (mode.apply(a, b) - under[k]) * alpha.clamp(0.0, 1.0);
    }
    out
}

fn mix(a: [f64; 3], b: [f64; 3], t: f64) -> [f64; 3] {
    let t = t.clamp(0.0, 1.0);
    [
        a[0] + (b[0] - a[0]) * t,
        a[1] + (b[1] - a[1]) * t,
        a[2] + (b[2] - a[2]) * t,
    ]
}

/// Light one sample of the stack.
///
/// The ring profile is a cylinder's: across each band `x` runs `−1 → 1`, the
/// normal's in-plane part is `x` along the gradient and its height `√(1 − x²)`.
/// The slope tilts the whole surface down the gradient — a surface rising towards
/// the set faces away from it — and `rings` mixes the two.
pub(crate) fn shade(
    rgb: [f64; 3],
    height: f64,
    along: [f64; 2],
    light: &Light,
    highlight: [f64; 3],
) -> [f64; 3] {
    let phase = (height * light.bands).rem_euclid(1.0);
    let x = 2.0 * phase - 1.0;
    let tube = (1.0 - x * x).max(0.0).sqrt();
    let tilt = light.rings * x - (1.0 - light.rings) * light.slope;
    let up = light.rings * tube + (1.0 - light.rings);
    let normal = normalize([tilt * along[0], tilt * along[1], up]);

    let (azimuth, elevation) = (light.azimuth.to_radians(), light.elevation.to_radians());
    let to_light = [
        elevation.cos() * azimuth.cos(),
        elevation.cos() * azimuth.sin(),
        elevation.sin(),
    ];
    let halfway = normalize([to_light[0], to_light[1], to_light[2] + 1.0]);
    let diffuse = dot(normal, to_light).max(0.0);
    let specular = dot(normal, halfway).max(0.0).powf(light.shininess);
    let rim = (1.0 - normal[2].clamp(0.0, 1.0)).powf(light.rim_power);
    let gain = light.ambient + light.diffuse * diffuse;
    let shine = light.specular * specular + light.rim * rim;
    [
        rgb[0] * gain + shine * highlight[0],
        rgb[1] * gain + shine * highlight[1],
        rgb[2] * gain + shine * highlight[2],
    ]
}

fn dot(a: [f64; 3], b: [f64; 3]) -> f64 {
    a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
}

fn normalize(v: [f64; 3]) -> [f64; 3] {
    let length = dot(v, v).sqrt();
    if length > 0.0 {
        [v[0] / length, v[1] / length, v[2] / length]
    } else {
        [0.0, 0.0, 1.0]
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_gradient_points_up_the_smooth_count() {
        // Mandelbrot at c = 2 + 0.1i escapes on the first steps; step the pixel a
        // hair along the returned direction and the smooth count must rise.
        let family = Family::Multibrot { degree: 2 };
        let wants = Wants {
            derivative: true,
            ..Wants::default()
        };
        for pixel in [
            Complex::new(0.3, 0.6),
            Complex::new(-0.8, 0.2),
            Complex::new(-1.9, 0.01),
        ] {
            let orbit = iterate::run(&family, pixel, 1000, &wants);
            assert!(orbit.escaped);
            let [x, y] = gradient(orbit.last, orbit.derivative).unwrap();
            let h = 1e-7;
            let ahead = iterate::run(&family, pixel + Complex::new(x * h, y * h), 1000, &wants);
            let behind = iterate::run(&family, pixel - Complex::new(x * h, y * h), 1000, &wants);
            assert!(
                ahead.smooth > behind.smooth,
                "{pixel}: {} vs {}",
                ahead.smooth,
                behind.smooth
            );
        }
    }

    fn grid() -> impl Iterator<Item = Complex<f64>> {
        (0..40).flat_map(|i| {
            (0..25).map(move |j| Complex::new(-2.0 + i as f64 * 0.06, -1.2 + j as f64 * 0.1))
        })
    }

    fn trap(hit: u32, spacing: Option<f64>) -> Bubble {
        Bubble {
            center: [0.5, 0.5],
            radius: 0.3,
            hit,
            spacing,
            ..Bubble::default()
        }
    }

    #[test]
    fn a_bubble_entry_is_inside_its_disc_and_a_later_hit_comes_later() {
        let family = Family::Multibrot { degree: 2 };
        let mut entered = 0;
        for pixel in grid() {
            for spacing in [None, Some(1.0)] {
                let Some(first) = bubble(&family, pixel, 500, &trap(1, spacing), 1.0) else {
                    assert!(bubble(&family, pixel, 500, &trap(2, spacing), 1.0).is_none());
                    continue;
                };
                entered += 1;
                assert!(first.offset.norm() < 0.3, "{pixel}: {}", first.offset);
                let [height, _, turn, crescent, _] = first.reads(&trap(1, spacing));
                assert!(crescent.is_nan(), "no face, no crescent");
                assert!((0.0..=1.0).contains(&height) && (0.0..1.0).contains(&turn));
                if let Some(second) = bubble(&family, pixel, 500, &trap(2, spacing), 1.0) {
                    assert!(second.step > first.step, "{pixel}");
                }
            }
        }
        assert!(
            entered > 100,
            "only {entered} entries: the grid does not exercise the trap"
        );
    }

    #[test]
    fn a_crescent_is_the_lune_between_the_rim_and_the_face() {
        // Face shifted right by half a radius: radius 0.15, centred at +0.15. The lune
        // is widest on the left, 0 at the face's edge, 1 at the rim, NaN on the face.
        let face = Bubble {
            shift: Some([0.5, 0.0]),
            ..trap(1, None)
        };
        let at = |x: f64, y: f64| Entry {
            step: 3,
            offset: Complex::new(x, y),
            derivative: Complex::new(2.0, 0.0),
            weight: 1.0,
        };
        let across = |x: f64, y: f64| at(x, y).reads(&face)[3];
        assert!(
            across(0.2, 0.0).is_nan() && across(0.15, 0.1).is_nan(),
            "on the face"
        );
        assert!(across(0.31, 0.0).is_nan() || across(0.31, 0.0) > 1.0 - 1e-9);
        assert!(across(-0.2999, 0.0) > 0.99 && across(-0.0001, 0.0) < 0.01);
        let middle = across(-0.15, 0.0);
        assert!((middle - 0.5).abs() < 1e-9, "{middle}");
        // Climbs towards the rim: leftwards on the left, through a real dz.
        let [x, y] = at(-0.15, 0.0).crescent_uphill(&face).unwrap();
        assert!(x < -0.99 && y.abs() < 1e-9, "{x} {y}");
        // A conformal turn of dz turns the direction with it (∇ₚ = conj(dz)·∇).
        let turned = Entry {
            derivative: Complex::new(0.0, 2.0),
            ..at(-0.15, 0.0)
        };
        let [x, y] = turned.crescent_uphill(&face).unwrap();
        assert!(x.abs() < 1e-9 && (y.abs() - 1.0).abs() < 1e-9, "{x} {y}");
        // A face needs a shift of length in (0, 1), and a crescent needs a face.
        let style = |bubble: serde_json::Value| {
            serde_json::from_value::<Style>(serde_json::json!({
                "name": "lune",
                "layers": [{"kind": "glow", "channel": {"bubble": bubble}, "color": {"palette": 0.5}}]
            }))
            .unwrap()
            .validate()
        };
        assert!(style(serde_json::json!({"radius": 0.3, "read": "crescent"})).is_err());
        assert!(style(serde_json::json!({"radius": 0.3, "shift": [1.0, 0.0]})).is_err());
        assert_eq!(
            style(serde_json::json!({"radius": 0.3, "shift": [0.3, 0.2], "read": "crescent"})),
            Ok(())
        );
    }

    #[test]
    fn a_lattice_of_discs_catches_more_orbits_than_one_disc() {
        let family = Family::Multibrot { degree: 2 };
        let caught = |spacing| {
            grid()
                .filter(|&pixel| bubble(&family, pixel, 500, &trap(1, spacing), 1.0).is_some())
                .count()
        };
        let (one, lattice) = (caught(None), caught(Some(1.0)));
        assert!(lattice > one + 100, "one disc {one}, the lattice {lattice}");
    }

    #[test]
    fn a_largest_bubble_passes_over_the_entries_that_pull_back_too_big() {
        // At a frame a thousandth wide, a disc counts only once |dz| has grown past
        // radius / (largest · width): never earlier than the unbounded entry, and
        // always at a derivative that large.
        let family = Family::Multibrot { degree: 2 };
        let (width, largest) = (1e-3, 0.05);
        let bounded = Bubble {
            largest: Some(largest),
            ..trap(1, Some(1.0))
        };
        let mut later = 0;
        for pixel in grid() {
            let (Some(free), Some(held)) = (
                bubble(&family, pixel, 500, &trap(1, Some(1.0)), width),
                bubble(&family, pixel, 500, &bounded, width),
            ) else {
                continue;
            };
            assert!(held.step >= free.step, "{pixel}");
            assert!(held.derivative.norm() >= 0.3 / (largest * width) * (1.0 - 1e-12));
            later += usize::from(held.step > free.step);
        }
        assert!(
            later > 50,
            "only {later} entries moved: the bound is not exercised"
        );
    }

    #[test]
    fn a_fade_thins_the_height_towards_either_bound_and_nothing_else() {
        // The faded trap enters where the plain one does; its height is the plain
        // height times a weight that is 1 between the ramps and falls to 0 at a bound.
        let family = Family::Multibrot { degree: 2 };
        let (width, largest, smallest, fade) = (1e-3, 2.0, 0.05, 0.5);
        let plain = Bubble {
            largest: Some(largest),
            smallest: Some(smallest),
            ..trap(1, Some(1.0))
        };
        let faded_trap = Bubble {
            fade: Some(fade),
            ..plain
        };
        let (mut whole, mut thinned) = (0, 0);
        for pixel in grid() {
            let free = bubble(&family, pixel, 500, &plain, width);
            let held = bubble(&family, pixel, 500, &faded_trap, width);
            let (Some(free), Some(held)) = (free, held) else {
                assert_eq!(free.is_some(), held.is_some(), "{pixel}");
                continue;
            };
            assert_eq!(
                (held.step, held.offset),
                (free.step, free.offset),
                "{pixel}"
            );
            assert_eq!(free.weight, 1.0);
            let size = 0.3 / (held.derivative.norm() * width);
            let inside = size <= largest * (1.0 - fade) && size >= smallest * (1.0 + fade);
            assert!((0.0..=1.0).contains(&held.weight), "{pixel}");
            assert_eq!(held.weight == 1.0, inside, "{pixel}: size {size}");
            let [plain_height, step, ..] = free.reads(&plain);
            let [height, faded_step, ..] = held.reads(&faded_trap);
            assert!((height - plain_height * held.weight).abs() < 1e-12);
            assert_eq!(step, faded_step, "the fade thins the height alone");
            whole += usize::from(inside);
            thinned += usize::from(!inside);
        }
        assert!(
            whole > 50 && thinned > 50,
            "whole {whole}, thinned {thinned}"
        );
        let style = |fade: f64| {
            serde_json::from_value::<Style>(serde_json::json!({
                "name": "fade",
                "layers": [{"kind": "glow", "color": {"palette": 0.5},
                            "channel": {"bubble": {"radius": 0.3, "fade": fade}}}]
            }))
            .unwrap()
            .validate()
        };
        assert!(style(0.0).is_err() && style(-1.0).is_err() && style(1.5).is_err());
        assert_eq!(style(0.25), Ok(()));
        assert_eq!(style(1.0), Ok(()));
    }

    #[test]
    fn a_smallest_bound_ends_the_read_where_the_shapes_get_too_small() {
        // Every entry the bounded trap keeps is the unbounded trap's own entry, at a
        // derivative within the bound; the ones it drops were past it.
        let family = Family::Multibrot { degree: 2 };
        let (width, smallest) = (1e-3, 2.0);
        let bounded = Bubble {
            smallest: Some(smallest),
            ..trap(1, Some(1.0))
        };
        let most = 0.3 / (smallest * width);
        let (mut kept, mut dropped) = (0, 0);
        for pixel in grid() {
            let Some(free) = bubble(&family, pixel, 500, &trap(1, Some(1.0)), width) else {
                assert!(bubble(&family, pixel, 500, &bounded, width).is_none());
                continue;
            };
            match bubble(&family, pixel, 500, &bounded, width) {
                Some(held) => {
                    assert_eq!(held, free, "{pixel}");
                    assert!(held.derivative.norm() <= most * (1.0 + 1e-12));
                    kept += 1;
                }
                None => {
                    assert!(free.derivative.norm() > most * (1.0 - 1e-12), "{pixel}");
                    dropped += 1;
                }
            }
        }
        assert!(kept > 50 && dropped > 50, "kept {kept}, dropped {dropped}");
    }

    #[test]
    fn the_bubble_gradients_point_up_the_height_and_across_the_crescent() {
        // Step the pixel a hair along the returned direction: the entry step is the
        // same and the height rises, so a light at period 2 domes every disc.
        // The same claim for the crescent's direction, across the lune towards the rim.
        let family = Family::Multibrot { degree: 2 };
        let shape = Bubble {
            shift: Some([0.4, 0.3]),
            ..trap(1, Some(1.0))
        };
        let (mut checked, mut lunes) = (0, 0);
        for pixel in grid() {
            let Some(entry) = bubble(&family, pixel, 500, &shape, 1.0) else {
                continue;
            };
            let [height, _, _, crescent, _] = entry.reads(&shape);
            let (read, [x, y]) = if (0.1..0.9).contains(&crescent) {
                (3, entry.crescent_uphill(&shape).unwrap())
            } else if (0.1..0.9).contains(&height) {
                (0, entry.uphill(&shape).unwrap())
            } else {
                continue;
            };
            let h = 1e-8;
            let nudge = Complex::new(x * h, y * h);
            // A hair away the orbit can cross into another disc, or out of the cap:
            // the claim is about one disc, so only a pair on the same entry counts.
            let (Some(ahead), Some(behind)) = (
                bubble(&family, pixel + nudge, 500, &shape, 1.0),
                bubble(&family, pixel - nudge, 500, &shape, 1.0),
            ) else {
                continue;
            };
            if ahead.step != entry.step || behind.step != entry.step {
                continue;
            }
            let (ahead, behind) = (ahead.reads(&shape)[read], behind.reads(&shape)[read]);
            assert!(ahead > behind, "{pixel}: read {read}, {ahead} vs {behind}");
            checked += 1;
            lunes += usize::from(read == 3);
        }
        assert!(checked > 50, "only {checked} samples checked");
        assert!(lunes > 10, "only {lunes} crescent samples checked");
    }

    #[test]
    fn a_strip_is_entered_across_its_line_and_its_reads_climb_their_gradients() {
        // A tilted strip on parallel lines: every entry lies within a radius of its
        // line, the height and across reads are in [0, 1], and a hair along either
        // read's returned direction raises that read on the same entry.
        let family = Family::Multibrot { degree: 2 };
        let strip = Bubble {
            shape: BubbleShape::Strip,
            tilt: 30.0,
            radius: 0.2,
            ..trap(1, Some(1.0))
        };
        let axis = Complex::from_polar(1.0, 30f64.to_radians()) * Complex::i();
        let (mut entered, mut checked) = (0, [0; 2]);
        for pixel in grid() {
            let Some(entry) = bubble(&family, pixel, 500, &strip, 1.0) else {
                continue;
            };
            entered += 1;
            let reads = entry.reads(&strip);
            let across = (entry.offset * axis.conj()).re;
            assert!(across.abs() < 0.2, "{pixel}: {across}");
            assert!((0.0..=1.0).contains(&reads[0]) && (0.0..=1.0).contains(&reads[4]));
            assert!(
                reads[2].is_nan() && reads[3].is_nan(),
                "no angle or face on a strip"
            );
            for (slot, read) in [(0, 0usize), (1, 4)] {
                if !(0.1..0.9).contains(&reads[read]) {
                    continue;
                }
                let [x, y] = if read == 0 {
                    entry.uphill(&strip).unwrap()
                } else {
                    entry.across_uphill(&strip).unwrap()
                };
                let nudge = Complex::new(x * 1e-8, y * 1e-8);
                let (Some(ahead), Some(behind)) = (
                    bubble(&family, pixel + nudge, 500, &strip, 1.0),
                    bubble(&family, pixel - nudge, 500, &strip, 1.0),
                ) else {
                    continue;
                };
                if ahead.step != entry.step || behind.step != entry.step {
                    continue;
                }
                let (ahead, behind) = (ahead.reads(&strip)[read], behind.reads(&strip)[read]);
                assert!(ahead > behind, "{pixel}: read {read}, {ahead} vs {behind}");
                checked[slot] += 1;
            }
        }
        assert!(entered > 100, "only {entered} entries");
        assert!(
            checked[0] > 30 && checked[1] > 30,
            "only {checked:?} checked"
        );
        // A strip has no face and no angle; a disc keeps its old reads and spelling.
        let style = |bubble: serde_json::Value| {
            serde_json::from_value::<Style>(serde_json::json!({
                "name": "strip",
                "layers": [{"kind": "glow", "channel": {"bubble": bubble}, "color": {"palette": 0.5}}]
            }))
            .unwrap()
            .validate()
        };
        let refused = [
            serde_json::json!({"radius": 0.2, "shape": "strip", "shift": [0.3, 0.0]}),
            serde_json::json!({"radius": 0.2, "shape": "strip", "read": "angle"}),
        ];
        assert!(refused.into_iter().all(|bubble| style(bubble).is_err()));
        assert_eq!(
            style(
                serde_json::json!({"radius": 0.2, "shape": "strip", "tilt": 30.0, "read": "across"})
            ),
            Ok(())
        );
        let disc = serde_json::to_value(trap(1, Some(1.0))).unwrap();
        assert!(disc.get("shape").is_none() && disc.get("tilt").is_none());
    }

    #[test]
    fn a_bubble_without_a_disc_is_refused() {
        for bubble in [
            r#"{"radius": 0.0}"#,
            r#"{"hit": 0}"#,
            r#"{"spacing": 0.0}"#,
            r#"{"largest": 0.0}"#,
            r#"{"center": [0.5, 0.5], "radius": -1.0}"#,
        ] {
            let text = format!(
                r#"{{"name": "x", "layers": [{{"kind": "palette", "channel": {{"bubble": {bubble}}}}}]}}"#
            );
            let style: Style = serde_json::from_str(&text).unwrap();
            assert!(style.validate().is_err(), "{bubble} was accepted");
        }
        let both = r#"{"name": "x", "layers": [{"kind": "palette",
            "channel": {"bubble": {}, "field": {"kind": "smooth"}}}]}"#;
        let style: Style = serde_json::from_str(both).unwrap();
        assert!(style.validate().is_err());
    }

    #[test]
    fn a_member_a_kind_ignores_is_refused() {
        let text = r##"{"name": "x", "layers": [{"kind": "glow", "channel": {"field": {"kind": "smooth"}},
            "color": {"rgb": "#ffffff"}, "palette": {}}]}"##;
        let style: Style = serde_json::from_str(text).unwrap();
        assert!(style.validate().unwrap_err().contains("takes no 'palette'"));
    }

    #[test]
    fn a_sheet_is_dim_over_its_face_and_full_at_its_rim() {
        let sheet = Sheet {
            bands: 4.0,
            phase: 0.0,
            edge: 0.05,
            fill: 0.1,
            rank: true,
            period: None,
        };
        // Mid-face of the second step is half way up the scoop; just short of its
        // far edge is the rim.
        assert!((sheet.alpha(0.375) - 0.05).abs() < 1e-3);
        assert!(sheet.alpha(0.4999) > 0.99);
        // Past the edge the next sheet starts at the foot of its face again.
        assert!(sheet.alpha(0.5001) < 0.01);
        // The very top of the range is the last rim, never a wrap to a new face,
        // and the very bottom is the first face's foot.
        assert!(sheet.alpha(1.0) > 0.99);
        assert!(sheet.alpha(0.0) < 0.01);
    }

    #[test]
    fn a_period_cuts_the_raw_value_the_same_at_every_depth() {
        assert!((periodic(7.25, 1.0, 0.0) - 0.25).abs() < 1e-12);
        assert!((periodic(107.25, 1.0, 0.0) - 0.25).abs() < 1e-12);
        assert!((periodic(9.0, 4.0, 0.5) - 0.75).abs() < 1e-12);
        assert!((periodic(-0.25, 1.0, 0.0) - 0.75).abs() < 1e-12);
        let text = r#"{"name": "x", "layers": [{"kind": "light", "channel": {"field": {"kind": "smooth"}},
            "light": {"period": 0.0}}]}"#;
        let style: Style = serde_json::from_str(text).unwrap();
        assert!(style.validate().unwrap_err().contains("period"));
    }

    #[test]
    fn a_layer_palette_refuses_the_named_modes_members_it_would_misread() {
        for member in [
            r#""lambda": 0.0"#,
            r#""scale": "absolute""#,
            r#""knee": 3.0"#,
            r#""period": 2.0"#,
        ] {
            let text = format!(
                r#"{{"name": "x", "layers": [{{"kind": "palette",
                    "channel": {{"field": {{"kind": "smooth"}}}}, "palette": {{{member}}}}}]}}"#
            );
            let style: Style = serde_json::from_str(&text).unwrap();
            let refusal = style.validate().unwrap_err();
            assert!(refusal.contains("not a layer's"), "{member}: {refusal}");
        }
        let plain = r#"{"name": "x", "layers": [{"kind": "palette",
            "channel": {"field": {"kind": "smooth"}}, "palette": {"cycles": 3.0}}]}"#;
        let style: Style = serde_json::from_str(plain).unwrap();
        assert!(style.validate().is_ok());
    }

    #[test]
    fn a_falloff_glow_is_full_on_the_set_and_one_over_e_one_width_out() {
        assert!((falloff(0.0, 0.01) - 1.0).abs() < 1e-12);
        assert!((falloff(0.01, 0.01) - (-1.0f64).exp()).abs() < 1e-12);
        assert!(falloff(0.1, 0.01) < 1e-4);
        // A non-positive estimate (rounding at the boundary) is on the set.
        assert!((falloff(-1e-9, 0.01) - 1.0).abs() < 1e-12);
        let text = r##"{"name": "x", "layers": [{"kind": "glow", "channel": {"field": {"kind": "smooth"}},
            "color": {"rgb": "#ffffff"}, "falloff": 0.01}]}"##;
        let style: Style = serde_json::from_str(text).unwrap();
        assert!(style.validate().unwrap_err().contains("field 'de'"));
        let text = r##"{"name": "x", "layers": [{"kind": "glow", "channel": {"field": {"kind": "de", "scale": 0.0}},
            "color": {"rgb": "#ffffff"}, "falloff": 0.01}]}"##;
        let style: Style = serde_json::from_str(text).unwrap();
        assert!(style.validate().unwrap_err().contains("scale"));
        let text = r##"{"name": "x", "layers": [{"kind": "glow", "channel": {"field": {"kind": "de"}},
            "color": {"rgb": "#ffffff"}, "falloff": -1.0}]}"##;
        let style: Style = serde_json::from_str(text).unwrap();
        assert!(style.validate().unwrap_err().contains("falloff"));
    }

    #[test]
    fn a_falloff_glow_reads_a_length_whatever_the_estimate_is_scaled_by() {
        let glow = |scale: f64, width: f64| {
            let text = format!(
                r##"{{"name": "x", "layers": [{{"kind": "glow", "channel":
                {{"field": {{"kind": "de", "scale": {scale}}}}}, "color": {{"rgb": "#ffffff"}},
                "blend": "add", "falloff": {width}}}]}}"##
            );
            let style: Style = serde_json::from_str(&text).unwrap();
            let view = Viewport {
                center: Complex::new(-0.1011, 0.9563),
                width: 0.05,
                out_width: 40,
                out_height: 25,
                supersample: 1,
            };
            let map = Colormap::from_stops(
                "ramp",
                crate::colormap::Kind::Sequential,
                &[(0.0, [0, 0, 0]), (1.0, [255, 255, 255])],
            )
            .unwrap();
            let family = Family::Multibrot { degree: 2 };
            paint(&view, &family, 500, &style, &Palette::default(), &map)
                .unwrap()
                .linear
        };
        let plain = glow(1.0, 0.01);
        let scaled = glow(1000.0, 0.01);
        let close = plain
            .iter()
            .zip(&scaled)
            .all(|(a, b)| (0..3).all(|k| (a[k] - b[k]).abs() < 1e-4));
        assert!(close, "the estimate's scale moved the glow");
        // A wider falloff lights more of the frame.
        let wide = glow(1.0, 0.05);
        let mean = |frame: &[[f64; 3]]| frame.iter().map(|rgb| rgb[1]).sum::<f64>();
        assert!(mean(&wide) > mean(&plain));
    }

    /// One escape-time view, small, and a stack that reads every channel the
    /// projection carries a Jacobian into: the distance estimate and the gradient.
    fn painted(projection: Option<&str>) -> Painted {
        let text = format!(
            r#"{{"name": "x", {} "layers": [
                {{"kind": "palette", "channel": {{"field": {{"kind": "de"}}}}}},
                {{"kind": "light", "channel": {{"field": {{"kind": "smooth"}}}}, "light": {{"period": 1.0}}}}]}}"#,
            projection.map_or(String::new(), |p| format!(r#""projection": {p},"#))
        );
        let style: Style = serde_json::from_str(&text).unwrap();
        let view = Viewport {
            center: Complex::new(-0.1011, 0.9563),
            width: 0.05,
            out_width: 40,
            out_height: 25,
            supersample: 1,
        };
        let map = Colormap::from_stops(
            "ramp",
            crate::colormap::Kind::Sequential,
            &[(0.0, [10, 20, 60]), (1.0, [200, 250, 250])],
        )
        .unwrap();
        let family = Family::Multibrot { degree: 2 };
        paint(&view, &family, 500, &style, &Palette::default(), &map).unwrap()
    }

    /// Tiles measured against the frame itself stitch to [`paint`]'s picture byte for
    /// byte, at both reductions (the ss1 skip and Lanczos), with every frame-wide
    /// statistic in play: a rank spend, a warp, a mask, a radial, a bubble with its
    /// gradient, a periodic sheet, the tone pass with a p10 and a log-density lift.
    #[test]
    fn tiles_stitch_to_the_whole_picture() {
        let style: Style = serde_json::from_str(
            r##"{"name": "x", "interior": {"palette": 0.8}, "layers": [
                {"kind": "palette", "channel": {"field": {"kind": "smooth"}},
                 "palette": {"transfer": {"kind": "rank"}, "cycles": 2.0},
                 "warp": {"channel": {"radial": {}}, "amount": 0.2}},
                {"kind": "palette", "channel": {"inside": {"iterations": 200}}},
                {"kind": "light", "channel": {"bubble": {"center": [0.5, 0.5], "radius": 0.3,
                 "read": "height", "spacing": 1.0}}, "light": {"period": 2.0}},
                {"kind": "glow", "channel": {"field": {"kind": "de"}}, "falloff": 0.002,
                 "color": {"rgb": "#ffeedd"}, "blend": "screen",
                 "mask": {"channel": {"radial": {}}, "power": 2.0}},
                {"kind": "sheet", "channel": {"field": {"kind": "smooth"}},
                 "sheet": {"period": 3.0, "fill": 0.3}, "blend": "add", "opacity": 0.3}],
              "tone": {"median": 0.4, "p10": 0.08, "log_density": 5.0}}"##,
        )
        .unwrap();
        let map = Colormap::from_stops(
            "ramp",
            crate::colormap::Kind::Sequential,
            &[
                (0.0, [10, 20, 60]),
                (0.5, [180, 60, 40]),
                (1.0, [250, 240, 200]),
            ],
        )
        .unwrap();
        let family = Family::Multibrot { degree: 2 };
        for supersample in [1, 2] {
            let view = Viewport {
                center: Complex::new(-0.7436, 0.1318),
                width: 0.02,
                out_width: 37,
                out_height: 23,
                supersample,
            };
            let palette = Palette::default();
            let whole = paint(&view, &family, 400, &style, &palette, &map).unwrap();
            let expected = resample::downsample(
                &whole.linear,
                view.sample_width() as usize,
                view.sample_height() as usize,
                37,
                23,
                supersample,
            );
            let measures = measure(&view, &family, 400, &style, &map).unwrap();
            assert!(measures.tone_curve().is_some());
            let mut stitched = vec![0u8; 37 * 23 * 3];
            for (x, width) in [(0, 10), (10, 17), (27, 10)] {
                for (y, height) in [(0, 9), (9, 14)] {
                    let crop = Crop {
                        x,
                        y,
                        width,
                        height,
                    };
                    let rgb =
                        tile(&view, &family, 400, &style, &palette, &map, &measures, crop).unwrap();
                    for row in 0..height {
                        let at = ((y + row) * 37 + x) * 3;
                        stitched[at..at + width * 3]
                            .copy_from_slice(&rgb[row * width * 3..(row + 1) * width * 3]);
                    }
                }
            }
            assert_eq!(stitched, expected, "supersample {supersample}");
        }
    }

    /// A light end and a split are measured over the whole frame and carried in the
    /// measures' bytes, so tiles stitch to the whole picture with either; a stack with
    /// neither writes the bytes it always did (no trailing members).
    #[test]
    fn tiles_stitch_with_a_light_end_and_a_split() {
        let ramps = r#"[[[0.3, 0.08, 0.06], [0.8, 0.05, 0.05]], [[0.2, -0.03, -0.1], [0.7, -0.02, -0.08]]]"#;
        let map = Colormap::from_stops(
            "ramp",
            crate::colormap::Kind::Sequential,
            &[(0.0, [40, 20, 10]), (1.0, [250, 200, 150])],
        )
        .unwrap();
        let family = Family::Multibrot { degree: 2 };
        for split in [
            r#"{"channel": {"field": {"kind": "de"}}, "share": 0.3}"#,
            r#"{"share": 0.3, "soft": 0.1, "invert": true}"#,
            r#"{"channel": {"field": {"kind": "de"}}, "bands": [{"ramp": 0, "share": 0.5},
                {"ramp": 1, "share": 0.3}, {"ramp": 0, "share": 0.2}]}"#,
        ] {
            let style: Style = serde_json::from_str(&format!(
                r#"{{"name": "x", "layers": [
                    {{"kind": "palette", "channel": {{"field": {{"kind": "smooth"}}}}}}],
                  "tone": {{"median": 0.4, "p10": 0.1, "p90": 0.85, "tint": 0.9,
                            "chroma": 1.0, "ramps": {ramps}, "split": {split}}}}}"#
            ))
            .unwrap();
            style.validate().unwrap();
            let view = Viewport {
                center: Complex::new(-0.7436, 0.1318),
                width: 0.02,
                out_width: 37,
                out_height: 23,
                supersample: 2,
            };
            let palette = Palette::default();
            let whole = paint(&view, &family, 400, &style, &palette, &map).unwrap();
            let expected = resample::downsample(
                &whole.linear,
                view.sample_width() as usize,
                view.sample_height() as usize,
                37,
                23,
                2,
            );
            let measured = measure(&view, &family, 400, &style, &map).unwrap();
            assert!(measured.tone.is_some_and(|curve| curve.high.is_some()));
            assert!(measured.split.is_some());
            let measures = Measures::from_bytes(&measured.to_bytes(), &style).unwrap();
            let mut stitched = vec![0u8; 37 * 23 * 3];
            for (x, width) in [(0, 20), (20, 17)] {
                let crop = Crop {
                    x,
                    y: 0,
                    width,
                    height: 23,
                };
                let rgb =
                    tile(&view, &family, 400, &style, &palette, &map, &measures, crop).unwrap();
                for row in 0..23 {
                    let at = (row * 37 + x) * 3;
                    stitched[at..at + width * 3]
                        .copy_from_slice(&rgb[row * width * 3..(row + 1) * width * 3]);
                }
            }
            assert_eq!(stitched, expected, "{split}");
            // The bytes refuse a stack whose tone asked for neither.
            let mut plain = style.clone();
            if let Some(tone) = plain.tone.as_mut() {
                (tone.p90, tone.split) = (None, None);
            }
            assert!(Measures::from_bytes(&measured.to_bytes(), &plain).is_err());
            let bare = measure(&view, &family, 400, &plain, &map).unwrap();
            // Bands write their count of keys before the keys: four here.
            let split_bytes = if split.contains("bands") { 8 + 32 } else { 16 };
            assert_eq!(
                bare.to_bytes().len(),
                measured.to_bytes().len() - 1 - 24 - 1 - split_bytes
            );
        }
    }

    #[test]
    fn the_log_polar_view_at_one_turn_about_the_middle_draws_the_straight_view() {
        let straight = painted(None);
        let projected = painted(Some(r#"{"log_polar": {}}"#));
        // The two form each point by different arithmetic, a few ulps apart, and an
        // orbit at the boundary can carry that into a different escape: allow a
        // handful of samples, never a drift.
        let differ = straight
            .linear
            .iter()
            .zip(&projected.linear)
            .filter(|(a, b)| (0..3).any(|k| (a[k] - b[k]).abs() > 1e-6))
            .count();
        assert!(
            differ * 50 < straight.linear.len(),
            "{differ} samples differ"
        );
        let turned = painted(Some(r#"{"log_polar": {"turns": 4, "twist": 0.3}}"#));
        assert_ne!(straight.linear, turned.linear);
    }

    /// One layer reading `channel` (a source's JSON) at `family` over `center`/`width`.
    fn viewed(
        channel: &str,
        layer: &str,
        family: Family,
        center: Complex<f64>,
        width: f64,
    ) -> Vec<[f64; 3]> {
        let text = format!(
            r##"{{"name": "x", "interior": {{"rgb": "#000000"}}, "layers": [
                {{"channel": {channel}, {layer}}}]}}"##
        );
        let style: Style = serde_json::from_str(&text).unwrap();
        style.validate().unwrap();
        let view = Viewport {
            center,
            width,
            out_width: 40,
            out_height: 25,
            supersample: 1,
        };
        let map = Colormap::from_stops(
            "ramp",
            crate::colormap::Kind::Sequential,
            &[(0.0, [10, 20, 60]), (1.0, [250, 240, 200])],
        )
        .unwrap();
        paint(&view, &family, 300, &style, &Palette::default(), &map)
            .unwrap()
            .linear
    }

    /// How many samples of two pictures differ: the same picture formed by different
    /// arithmetic is a few ulps apart, and an orbit on a boundary can carry that
    /// into another escape, so a handful are allowed and never a drift.
    fn differing(a: &[[f64; 3]], b: &[[f64; 3]]) -> usize {
        a.iter()
            .zip(b)
            .filter(|(a, b)| (0..3).any(|k| (a[k] - b[k]).abs() > 1e-6))
            .count()
    }

    const SMOOTH_SHEET: &str = r##""kind": "sheet", "sheet": {"period": 1.0, "fill": 0.3},
        "color": {"rgb": "#ffffff"}, "blend": "add""##;

    #[test]
    fn a_view_moves_the_point_its_field_is_read_at() {
        let julia = Family::Julia {
            degree: 2,
            c: Complex::new(-0.12, 0.75),
        };
        let origin = Complex::new(0.0, 0.0);
        let plain = r#"{"field": {"kind": "smooth"}}"#;
        let frame = viewed(plain, SMOOTH_SHEET, julia, origin, 3.0);
        // The identity view is the frame's own field.
        let identity = viewed(
            r#"{"field": {"kind": "smooth"}, "view": {}}"#,
            SMOOTH_SHEET,
            julia,
            origin,
            3.0,
        );
        assert!(differing(&frame, &identity) * 50 < frame.len());
        // A quadratic Julia set is symmetric under z ↦ −z: a half turn about its
        // centre draws it again, and a quarter turn does not.
        let half = viewed(
            r#"{"field": {"kind": "smooth"}, "view": {"turn": 180.0}}"#,
            SMOOTH_SHEET,
            julia,
            origin,
            3.0,
        );
        assert!(differing(&frame, &half) * 50 < frame.len());
        let quarter = viewed(
            r#"{"field": {"kind": "smooth"}, "view": {"turn": 90.0}}"#,
            SMOOTH_SHEET,
            julia,
            origin,
            3.0,
        );
        assert!(differing(&frame, &quarter) * 2 > frame.len());
        // A zoom of 2 is a frame twice as wide, and a shift (in frame widths, y up)
        // a frame centred there.
        let wide = viewed(plain, SMOOTH_SHEET, julia, Complex::new(0.3, -0.15), 6.0);
        let zoomed = viewed(
            r#"{"field": {"kind": "smooth"}, "view": {"zoom": 2.0, "shift": [0.1, -0.05]}}"#,
            SMOOTH_SHEET,
            julia,
            origin,
            3.0,
        );
        assert!(differing(&wide, &zoomed) * 50 < wide.len());
    }

    #[test]
    fn a_views_c_moves_a_julia_sets_parameter_and_a_parameter_planes_pixel() {
        let origin = Complex::new(0.0, 0.0);
        let at = |c: Complex<f64>| Family::Julia { degree: 2, c };
        let moved = viewed(
            r#"{"field": {"kind": "smooth"}, "view": {"c": [0.05, -0.1]}}"#,
            SMOOTH_SHEET,
            at(Complex::new(-0.12, 0.75)),
            origin,
            3.0,
        );
        let there = viewed(
            r#"{"field": {"kind": "smooth"}}"#,
            SMOOTH_SHEET,
            at(Complex::new(-0.07, 0.65)),
            origin,
            3.0,
        );
        assert!(differing(&moved, &there) * 50 < moved.len());
        let mandelbrot = Family::Multibrot { degree: 2 };
        let shifted = viewed(
            r#"{"field": {"kind": "smooth"}, "view": {"c": [0.002, 0.001]}}"#,
            SMOOTH_SHEET,
            mandelbrot,
            Complex::new(-0.745, 0.11),
            0.03,
        );
        let centred = viewed(
            r#"{"field": {"kind": "smooth"}}"#,
            SMOOTH_SHEET,
            mandelbrot,
            Complex::new(-0.743, 0.111),
            0.03,
        );
        assert!(differing(&shifted, &centred) * 50 < shifted.len());
    }

    #[test]
    fn a_distance_read_through_a_zoomed_view_is_a_frame_length() {
        let glow =
            r##""kind": "glow", "falloff": 0.01, "color": {"rgb": "#ffffff"}, "blend": "add""##;
        let mandelbrot = Family::Multibrot { degree: 2 };
        let center = Complex::new(-0.1011, 0.9563);
        let wide = viewed(
            r#"{"field": {"kind": "de"}}"#,
            glow,
            mandelbrot,
            center,
            0.1,
        );
        let zoomed = viewed(
            r#"{"field": {"kind": "de"}, "view": {"zoom": 2.0}}"#,
            glow,
            mandelbrot,
            center,
            0.05,
        );
        assert!(differing(&wide, &zoomed) * 50 < wide.len());
    }

    #[test]
    fn a_view_is_a_field_channels_and_no_lights() {
        let refused = |channel: &str, kind: &str| {
            let text = format!(
                r#"{{"name": "x", "layers": [{{"kind": "{kind}", "channel": {channel}}}]}}"#
            );
            let style: Style = serde_json::from_str(&text).unwrap();
            style.validate().unwrap_err()
        };
        assert!(
            refused(r#"{"inside": {"iterations": 10}, "view": {}}"#, "palette").contains("view")
        );
        assert!(refused(r#"{"field": {"kind": "smooth"}, "view": {}}"#, "light").contains("view"));
        assert!(
            refused(
                r#"{"field": {"kind": "smooth"}, "view": {"zoom": 0.0}}"#,
                "palette"
            )
            .contains("zoom")
        );
        let style: Style = serde_json::from_str(
            r#"{"name": "x", "layers": [
                {"kind": "palette", "channel": {"field": {"kind": "smooth"}, "view": {"turn": 30.0}}},
                {"kind": "palette", "channel": {"field": {"kind": "de"}, "view": {"turn": 30.0}}},
                {"kind": "palette", "channel": {"field": {"kind": "smooth"}, "view": {"turn": 60.0}}}]}"#,
        )
        .unwrap();
        style.validate().unwrap();
        // One loop per view, and the frame's own reads only the smooth count it always has.
        assert_eq!(style.views().len(), 2);
        assert_eq!(style.views()[0].1.len(), 2);
        assert_eq!(style.fields(), vec![FieldSpec::Smooth]);
    }

    #[test]
    fn an_inverted_channel_reads_from_the_other_end() {
        let text = r#"{"field": {"kind": "de"}, "transform": "sqrt", "invert": true}"#;
        let source: Source = serde_json::from_str(text).unwrap();
        assert!((source.curve(0.75) - 0.5).abs() < 1e-12);
        assert_eq!(source.curve(1.0), 0.0);
    }

    #[test]
    fn radial_is_round_in_frame_heights() {
        // A 16:10 frame of 160x100 samples: the centre is 0, a point half a height
        // right of it and one half a height above it are the same distance.
        let at = |col, row| radial([0.5, 0.5], col, row, 160, 100);
        assert!(at(80, 50) < 0.01);
        assert!((at(130, 50) - at(80, 0)).abs() < 0.011);
        assert!((at(130, 50) - 0.505).abs() < 1e-3);
    }

    #[test]
    fn field_lines_cross_the_circle_outside_and_arrive_at_the_cycle_inside() {
        // c inside the main cardioid, multiplier 0.9·e^(0.3·2πi): an attracting fixed
        // point w with 2w = mu, so every interior orbit spirals into it.
        let mu = Complex::from_polar(0.9, 0.3 * std::f64::consts::TAU);
        let c = mu / 2.0 - mu * mu / 4.0;
        let w = mu / 2.0;
        let family = Family::Julia { degree: 2, c };
        let trap = Lines::default();
        let wants = Wants::default();
        let (mut outside, mut inside) = (0, 0);
        for pixel in grid() {
            let orbit = iterate::run(&family, pixel, 2000, &wants);
            let Some([angle, step]) = lines(&family, pixel, orbit.escaped, &trap) else {
                assert!(orbit.escaped, "{pixel}: an attracting basin always arrives");
                continue;
            };
            assert!((0.0..1.0).contains(&angle), "{pixel}: {angle}");
            // Replay the orbit to the crossing the channel reports.
            let mut z = pixel;
            for _ in 0..step as u32 {
                z = z * z + c;
            }
            let at = if orbit.escaped {
                outside += 1;
                assert!(z.norm() >= trap.radius, "{pixel}: crossed at {z}");
                if step >= 1.0 {
                    let mut before = pixel;
                    for _ in 0..step as u32 - 1 {
                        before = before * before + c;
                    }
                    assert!(
                        before.norm() < trap.radius,
                        "{pixel}: not the first crossing"
                    );
                }
                z
            } else {
                inside += 1;
                assert!(
                    (z - w).norm() < trap.arrive,
                    "{pixel}: arrived at {z}, not {w}"
                );
                z - w
            };
            let turn = (at.arg() / std::f64::consts::TAU).rem_euclid(1.0);
            assert!((turn - angle).abs() < 1e-6, "{pixel}: {turn} vs {angle}");
        }
        assert!(
            outside > 100 && inside > 100,
            "{outside} outside, {inside} inside"
        );
        // A side keeps its half: the outside read of a bounded orbit is refused by the
        // caller, so here only the loops differ; a cycle that never repeats has no lines.
        let parabolic = Family::Julia {
            degree: 2,
            c: Complex::new(0.25, 0.0),
        };
        assert!(lines(&parabolic, Complex::new(0.1, 0.0), false, &trap).is_none());
    }

    #[test]
    fn pens_sharing_an_orbit_read_what_each_reads_alone() {
        // A mesh of tilts with different step caps and bounds, on both planes: each
        // pen's nearest stroke is the same bits with or without the others.
        let pen = |tilt: f64, steps: u32, largest: Option<f64>| Stroke {
            on_c: true,
            tilt,
            width: 0.0005,
            taper: 0.0,
            largest,
            smallest: Some(0.02),
            steps,
            ..Stroke::default()
        };
        let pens = [
            pen(20.0, 40, Some(3.0)),
            pen(80.0, 3, Some(3.0)),
            pen(140.0, 40, None),
            Stroke {
                shape: StrokeShape::Circle,
                radius: 0.25,
                ..pen(0.0, 7, Some(1.0))
            },
        ];
        let traps: Vec<&Stroke> = pens.iter().collect();
        let mut read = [0; 4];
        for family in [
            Family::Julia {
                degree: 2,
                c: Complex::new(-0.75, -0.13),
            },
            Family::Multibrot { degree: 2 },
        ] {
            for k in 0..200 {
                let pixel = Complex::new(-1.5 + 0.0151 * k as f64, 0.37 - 0.0029 * k as f64);
                let together = strokes(&family, pixel, 500, &traps, 0.25, 1.0);
                for ((trap, shared), count) in pens.iter().zip(together).zip(&mut read) {
                    let alone = stroke(&family, pixel, 500, trap, 0.25, 1.0);
                    assert_eq!(format!("{alone:?}"), format!("{shared:?}"), "{pixel}");
                    *count += usize::from(shared.is_some());
                }
            }
        }
        // Every pen read somewhere, or the comparison held nothing.
        assert!(read.iter().all(|&count| count > 0), "{read:?}");
    }

    #[test]
    fn a_stroke_is_as_far_as_the_frame_says_whatever_the_derivative() {
        // One step of z² + c with the line through c: z₁ − c = p², real on the two
        // axes, so the strokes are a cross through 0 and a pixel `e` above the real
        // axis is `e` from it in the frame, wherever along the arm it sits.
        let family = Family::Julia {
            degree: 2,
            c: Complex::new(0.3, 0.1),
        };
        let (frame, half) = (2.0, 0.001);
        let pen = |taper: f64| Stroke {
            on_c: true,
            width: half,
            taper,
            steps: 1,
            ..Stroke::default()
        };
        for x in [0.2, 0.7, 1.5] {
            let pixel = Complex::new(x, 1e-4);
            let near = stroke(&family, pixel, 100, &pen(0.0), frame, 1.0).unwrap();
            let expected = 1e-4 / (frame * half);
            assert!(
                (near.distance / expected - 1.0).abs() < 1e-3,
                "{x}: {near:?}"
            );
            let [height, step, glow, across] = near.reads();
            assert!((height - (1.0 - expected)).abs() < 1e-3 && step == 1.0);
            assert!((glow - (-expected).exp()).abs() < 1e-3);
            assert!((across - (expected + 1.0) / 2.0).abs() < 1e-3);
            // Uphill is towards the curve: straight down, for a pixel above the axis.
            let [ux, uy] = near.uphill().unwrap();
            assert!(ux.abs() < 1e-3 && (uy + 1.0).abs() < 1e-3, "{x}: {ux} {uy}");
            // At taper 1 the stroke is the plane's own trap: `|Im p²| / width`.
            let plain = stroke(&family, pixel, 100, &pen(1.0), frame, 1.0).unwrap();
            assert!((plain.distance - 2.0 * x * 1e-4 / half).abs() < 1e-9);
        }
        // Off the stroke the glow is all that reads.
        let far = stroke(&family, Complex::new(0.7, 0.5), 100, &pen(0.0), frame, 1.0).unwrap();
        let [height, step, glow, across] = far.reads();
        assert!(height.is_nan() && step.is_nan() && across.is_nan());
        assert!((0.0..1e-6).contains(&glow));
        // A circle about c of radius 0.25 pulls back as the circle |p| = 0.5.
        let ring = Stroke {
            shape: StrokeShape::Circle,
            radius: 0.25,
            ..pen(0.0)
        };
        let near = stroke(&family, Complex::new(0.0, 0.5001), 100, &ring, frame, 1.0).unwrap();
        assert!((near.distance / (1e-4 / (frame * half)) - 1.0).abs() < 1e-2);
        // Within a quarter of a bound the stroke thins: halfway in, it is half as wide.
        let size = 1.0 / (2.0 * 0.7f64.hypot(1e-4) * frame);
        let fading = Stroke {
            largest: Some(size / 0.875),
            ..pen(0.0)
        };
        let thin = stroke(&family, Complex::new(0.7, 1e-4), 1, &fading, frame, 1.0).unwrap();
        assert!((thin.distance / (2e-4 / (frame * half)) - 1.0).abs() < 1e-3);
        // A bound the curve's size is outside of passes the step over.
        for bound in [
            Stroke {
                smallest: Some(10.0),
                ..pen(0.0)
            },
            Stroke {
                largest: Some(1e-3),
                ..pen(0.0)
            },
        ] {
            assert!(stroke(&family, Complex::new(0.7, 1e-4), 1, &bound, frame, 1.0).is_none());
        }
    }

    #[test]
    fn a_stroke_stands_alone_takes_a_light_and_is_held_to_its_ranges() {
        let stack = |channel: &str| -> Style {
            serde_json::from_str(&format!(
                r##"{{"name": "x", "layers": [{{"kind": "light", "channel": {channel}}}]}}"##
            ))
            .unwrap()
        };
        assert!(
            stack(r#"{"stroke": {"shape": "circle", "read": "glow"}}"#)
                .validate()
                .is_ok()
        );
        let both = stack(r#"{"stroke": {}, "field": {"kind": "smooth"}}"#);
        assert!(both.validate().unwrap_err().contains("exactly one"));
        let across = stack(r#"{"stroke": {"read": "across"}}"#);
        assert!(across.validate().unwrap_err().contains("not 'across'"));
        for bad in [r#"{"taper": 1.5}"#, r#"{"width": 0.0}"#, r#"{"steps": 0}"#] {
            let style = stack(&format!(r#"{{"stroke": {bad}}}"#));
            assert!(style.validate().unwrap_err().contains("a stroke needs"));
        }
        // Its positions are taken as they are: a frame holding only faint glow is
        // not stretched up to full strength.
        let source: Source = serde_json::from_str(r#"{"stroke": {"read": "glow"}}"#).unwrap();
        assert!((source.stretch(&[0.1, 0.2]).position(0.2) - 0.2).abs() < 1e-12);
        let steps: Source = serde_json::from_str(r#"{"stroke": {"read": "step"}}"#).unwrap();
        assert!((steps.stretch(&[3.0, 5.0, 7.0]).position(7.0) - 1.0).abs() < 0.05);
    }

    #[test]
    fn a_stroke_under_a_stir_reads_finite_samples() {
        // A stroke's distance is a frame length, carried through the stir by its
        // Jacobian; a stack whose only trap is a stroke glow once had no Jacobian taken,
        // and every stroke sample came back NaN.
        let style: Style = serde_json::from_str(
            r##"{"name": "x", "stir": [{"strength": 1.0, "steps": 3}], "layers": [
                {"kind": "glow", "channel": {"stroke": {"read": "glow"}},
                 "color": {"rgb": "#ffffff"}}]}"##,
        )
        .unwrap();
        style.validate().unwrap();
        let view = Viewport {
            center: Complex::new(-0.75, 0.25),
            width: 0.6,
            out_width: 24,
            out_height: 15,
            supersample: 1,
        };
        let family = Family::Multibrot { degree: 2 };
        let channels = gather(&view, &family, 200, &style, Window::whole(&view));
        let [lanes] = channels.strokes.as_slice() else {
            panic!("{} stroke loops", channels.strokes.len());
        };
        let glow = &lanes.reads[StrokeRead::Glow as usize];
        assert_eq!(
            glow.len(),
            (view.sample_width() * view.sample_height()) as usize
        );
        assert!(glow.iter().all(|value| value.is_finite()), "{glow:?}");
        assert!(glow.iter().any(|&value| value > 0.01), "no stroke drawn");
    }

    #[test]
    fn a_layer_at_opacity_zero_is_never_gathered() {
        // dew_bloom's sparkle at opacity 0 once still ran its `gaussian_int` loop.
        let stack = |opacity: f64| -> Style {
            serde_json::from_str(&format!(
                r##"{{"name": "x", "layers": [
                {{"kind": "palette", "channel": {{"field": {{"kind": "smooth"}}}}}},
                {{"kind": "glow", "channel": {{"field": {{"kind": "gaussian_int"}}}},
                 "color": {{"rgb": "#ffffff"}}, "blend": "screen", "opacity": {opacity}}},
                {{"kind": "light", "channel": {{"field": {{"kind": "smooth"}}}},
                 "opacity": {opacity}}}]}}"##
            ))
            .unwrap()
        };
        let off = stack(0.0);
        off.validate().unwrap();
        let kept = drawn(&off);
        assert_eq!(kept.layers.len(), 1);
        assert_eq!(kept.fields(), vec![FieldSpec::Smooth]);
        assert!(!kept.lights());
        // A layer drawn at all is kept whole.
        assert_eq!(drawn(&stack(0.25)).layers.len(), 3);
    }

    #[test]
    fn a_light_on_lines_is_refused_and_lines_stand_alone() {
        let light = r##"{"name": "x", "layers": [{"kind": "light", "channel": {"lines": {}}}]}"##;
        let style: Style = serde_json::from_str(light).unwrap();
        assert!(style.validate().unwrap_err().contains("nor do lines"));
        let both = r##"{"name": "x", "layers": [{"kind": "glow", "color": {"rgb": "#ffffff"},
            "channel": {"lines": {}, "field": {"kind": "smooth"}}}]}"##;
        let style: Style = serde_json::from_str(both).unwrap();
        assert!(style.validate().unwrap_err().contains("exactly one"));
        let past = r##"{"name": "x", "layers": [{"kind": "glow", "color": {"rgb": "#ffffff"},
            "channel": {"lines": {"radius": 1e9}}}]}"##;
        let style: Style = serde_json::from_str(past).unwrap();
        assert!(style.validate().unwrap_err().contains("bailout"));
    }

    #[test]
    fn a_light_on_radial_is_refused() {
        let text = r##"{"name": "x", "layers": [{"kind": "light", "channel": {"radial": {}}}]}"##;
        let style: Style = serde_json::from_str(text).unwrap();
        assert!(style.validate().unwrap_err().contains("radial has none"));
    }

    #[test]
    fn tint_hues_keeps_a_two_hue_maps_blues_blue_and_its_oranges_orange() {
        use crate::colormap::{Kind as MapKind, linear_srgb_to_oklab};
        // Blue climbing to pale blue, then orange climbing to cream: both hues at every
        // middle lightness, as a blue-and-orange target's map has them.
        let map = Colormap::from_stops(
            "two",
            MapKind::Sequential,
            &[
                (0.0, [2, 35, 87]),
                (0.45, [60, 130, 220]),
                (0.55, [106, 25, 6]),
                (1.0, [222, 149, 85]),
            ],
        )
        .unwrap();
        let one = TintRamp::of(&map);
        let two = TintRamp::of_hues(&map);
        assert_eq!(one.groups.len(), 1);
        assert_eq!(two.groups.len(), 2);
        let hue = |rgb: [f64; 3]| {
            let lab = linear_srgb_to_oklab(rgb);
            (lab[2].atan2(lab[1]).to_degrees(), lab[1].hypot(lab[2]))
        };
        // A muted blue and a muted orange of one lightness each keep their own hue.
        for (rgb, blue) in [([0.10, 0.13, 0.22], true), ([0.22, 0.12, 0.07], false)] {
            let (h, c) = hue(tint_sample(rgb, &two, 1.0));
            assert!(c > 0.05, "{rgb:?} kept chroma {c}");
            assert_eq!(h < -60.0 && h > -150.0, blue, "{rgb:?} -> hue {h}");
            assert_eq!(h > 20.0 && h < 90.0, !blue, "{rgb:?} -> hue {h}");
        }
        // A map of one hue reads as the one ramp, and the member is opt-in.
        let ember = Colormap::from_stops(
            "ember",
            MapKind::Sequential,
            &[(0.0, [116, 19, 22]), (1.0, [252, 226, 185])],
        )
        .unwrap();
        assert_eq!(TintRamp::of_hues(&ember).groups.len(), 1);
        let tone: Tone = serde_json::from_str(r#"{"median": 0.5, "tint": 0.5}"#).unwrap();
        assert_eq!(tone.tint_hues, None);
    }

    #[test]
    fn chroma_restores_each_hue_groups_chroma_at_its_lightness_from_given_ramps() {
        use crate::colormap::{linear_srgb_to_oklab, oklab_to_linear_srgb};
        // Two given ramps: an orange of chroma 0.15 and a blue of 0.10, flat in lightness.
        let ramps = vec![
            vec![[0.2, 0.15 * 0.8, 0.15 * 0.6], [0.8, 0.15 * 0.8, 0.15 * 0.6]],
            vec![[0.2, -0.03, -0.1 * 0.95], [0.8, -0.03, -0.1 * 0.95]],
        ];
        let ramp = TintRamp::given(&ramps);
        let hue_chroma = |lab: [f64; 3]| (lab[2].atan2(lab[1]), lab[1].hypot(lab[2]));
        // A dull orange (chroma 0.05) is raised to the orange group's chroma at 1, its
        // lightness and hue kept; halfway at 0.5; a dull blue to the blue group's.
        let dull = oklab_to_linear_srgb([0.55, 0.04, 0.03]);
        let (hue, _) = hue_chroma(linear_srgb_to_oklab(dull));
        let full = linear_srgb_to_oklab(chroma_sample(dull, &ramp, 1.0));
        assert!((full[0] - 0.55).abs() < 1e-6);
        let (h, c) = hue_chroma(full);
        assert!((h - hue).abs() < 1e-6 && (c - 0.15).abs() < 1e-3, "{h} {c}");
        let (_, half) = hue_chroma(linear_srgb_to_oklab(chroma_sample(dull, &ramp, 0.5)));
        assert!((half - 0.10).abs() < 1e-3, "{half}");
        let navy = oklab_to_linear_srgb([0.35, -0.01, -0.03]);
        let (_, c) = hue_chroma(linear_srgb_to_oklab(chroma_sample(navy, &ramp, 1.0)));
        assert!((c - ramp.chroma_toward([0.35, -0.01, -0.03])).abs() < 1e-3);
        assert!((c - 0.0995).abs() < 1e-3, "{c}");
        // A grey, or a near-grey whose hue is noise, is left alone; at 0 nothing moves.
        assert_eq!(chroma_sample([0.2; 3], &ramp, 1.0), [0.2; 3]);
        let faint = oklab_to_linear_srgb([0.5, 0.004, -0.003]);
        assert_eq!(
            chroma_sample(faint, &ramp, 1.0),
            faint.map(|c| c.clamp(0.0, 1.0))
        );
        // The tint walks a sample toward its own hue's ramp (a navy toward the blue even
        // where the orange is nearer in a, b), a grey toward the first group's.
        let blue = ramp.toward([0.5, -0.01, -0.02]);
        assert!(blue[1] < -0.09, "{blue:?}");
        assert!(ramp.toward([0.5, 0.0, 0.0])[0] > 0.1);
        let none = chroma_sample(dull, &ramp, 0.0);
        assert!(none.iter().zip(dull).all(|(a, b)| (a - b).abs() < 1e-6));
        // A tone without `chroma` and `ramps` reads as before; with them it validates.
        let tone: Tone = serde_json::from_str(r#"{"median": 0.5, "tint": 0.5}"#).unwrap();
        assert_eq!((tone.chroma, tone.ramps), (None, None));
        let given: Tone = serde_json::from_str(
            r#"{"median": 0.5, "chroma": 0.8, "ramps": [[[0.3, 0.1, 0.05], [0.7, 0.1, 0.08]]]}"#,
        )
        .unwrap();
        assert_eq!(given.ramps.as_ref().map(Vec::len), Some(1));
        let style = |tone: &str| -> Style {
            serde_json::from_str(&format!(
                r#"{{"name": "x", "layers": [{{"kind": "palette",
                    "channel": {{"field": {{"kind": "smooth"}}}}}}], "tone": {tone}}}"#
            ))
            .unwrap()
        };
        assert!(
            style(r#"{"median": 0.5, "chroma": 0.8, "ramps": [[[0.3, 0.1, 0.05]]]}"#)
                .validate()
                .is_ok()
        );
        for refused in [
            r#"{"median": 0.5, "chroma": 1.5}"#,
            r#"{"median": 0.5, "ramps": []}"#,
            r#"{"median": 0.5, "ramps": [[]]}"#,
        ] {
            assert!(style(refused).validate().is_err(), "{refused}");
        }
        let mut infinite = style(r#"{"median": 0.5, "ramps": [[[0.3, 0.1, 0.05]]]}"#);
        if let Some(tone) = infinite.tone.as_mut() {
            tone.ramps = Some(vec![vec![[0.3, f64::INFINITY, 0.0]]]);
        }
        assert!(infinite.validate().is_err());
    }

    #[test]
    fn tint_walks_colour_toward_the_map_at_each_lightness_and_keeps_lightness() {
        use crate::colormap::{Kind as MapKind, linear_srgb_to_oklab};
        // A ramp from dark red through orange to cream, lightness climbing throughout.
        let map = Colormap::from_stops(
            "ramp",
            MapKind::Sequential,
            &[
                (0.0, [116, 19, 22]),
                (0.5, [236, 98, 51]),
                (1.0, [252, 226, 185]),
            ],
        )
        .unwrap();
        let ramp = TintRamp::of(&map);
        // At 1 a grey takes the map's own colour of its lightness.
        let mid = map.lookup(0.5);
        let mid_lab = linear_srgb_to_oklab(mid);
        let grey_lab = [mid_lab[0], 0.0, 0.0];
        let grey = crate::colormap::oklab_to_linear_srgb(grey_lab);
        let out = linear_srgb_to_oklab(tint_sample(grey, &ramp, 1.0));
        assert!((out[0] - mid_lab[0]).abs() < 1e-6, "{out:?} {mid_lab:?}");
        assert!((out[1] - mid_lab[1]).abs() < 0.01 && (out[2] - mid_lab[2]).abs() < 0.01);
        // At 0.5 a tan goes halfway, its lightness kept; at 0 nothing moves.
        let tan = [0.45, 0.33, 0.18];
        let tan_lab = linear_srgb_to_oklab(tan);
        let target = ramp.at(tan_lab[0]);
        let half = linear_srgb_to_oklab(tint_sample(tan, &ramp, 0.5));
        assert!((half[0] - tan_lab[0]).abs() < 1e-6);
        for k in 0..2 {
            let want = tan_lab[k + 1] + 0.5 * (target[k] - tan_lab[k + 1]);
            assert!((half[k + 1] - want).abs() < 1e-3, "{half:?} {want}");
        }
        let none = tint_sample(tan, &ramp, 0.0);
        // (to the OKLab round trip's precision: its matrices are given to ten digits)
        assert!(none.iter().zip(tan).all(|(a, b)| (a - b).abs() < 1e-6));
        // A frame without a tint, or at 0, is returned as it came.
        let frame = vec![tan, grey, [1.0; 3], [0.0; 3]];
        let tone = Tone {
            median: 0.5,
            p10: None,
            log_density: None,
            tint: None,
            tint_hues: None,
            ramps: None,
            chroma: None,
            p90: None,
            split: None,
        };
        assert_eq!(tinted(frame.clone(), &tone, &map, None), frame);
        let zero = Tone {
            tint: Some(0.0),
            ..tone.clone()
        };
        assert_eq!(tinted(frame.clone(), &zero, &map, None), frame);
        // Every tinted sample stays inside the gamut.
        let full = Tone {
            tint: Some(1.0),
            ..tone.clone()
        };
        for rgb in tinted(
            vec![[0.0, 0.0, 1.0], [0.0, 1.0, 0.0], [1.0; 3]],
            &full,
            &map,
            None,
        ) {
            assert!(rgb.iter().all(|c| (0.0..=1.0).contains(c)), "{rgb:?}");
        }
    }

    #[test]
    fn tone_carries_the_median_to_its_target_and_keeps_the_ends() {
        // A frame of greys whose median lightness is 0.8, toned to 0.6.
        let greys: Vec<[f64; 3]> = (0..=100)
            .map(|k| luminance_of(0.6 + 0.4 * k as f64 / 100.0))
            .chain([0.0, 1.0])
            .map(|y| [y; 3])
            .collect();
        let width = greys.len();
        let out = toned(
            greys,
            &Tone {
                median: 0.6,
                p10: None,
                log_density: None,
                tint: None,
                tint_hues: None,
                ramps: None,
                chroma: None,
                p90: None,
                split: None,
            },
            width,
            1,
        );
        let mut light: Vec<f64> = out.iter().map(|&c| lightness(c)).collect();
        light.sort_by(f64::total_cmp);
        assert!(
            (light[light.len() / 2] - 0.6).abs() < 0.01,
            "{}",
            light[light.len() / 2]
        );
        assert_eq!(light[0], 0.0);
        assert!((light[light.len() - 1] - 1.0).abs() < 1e-9);
        // Hue is kept: a colour's channels scale together.
        let warm = toned(
            vec![[0.8, 0.4, 0.2]; 3],
            &Tone {
                median: 0.3,
                p10: None,
                log_density: None,
                tint: None,
                tint_hues: None,
                ramps: None,
                chroma: None,
                p90: None,
                split: None,
            },
            3,
            1,
        );
        assert!((warm[0][0] / warm[0][1] - 2.0).abs() < 1e-9);
    }

    #[test]
    fn the_light_end_remap_is_smooth_at_the_median_and_monotone() {
        let knots = [0.4, 0.6, 0.8];
        assert_eq!(highlight(0.3, knots), 0.3);
        assert_eq!(highlight(0.4, knots), 0.4);
        assert!((highlight(0.6, knots) - 0.8).abs() < 1e-12);
        assert!((highlight(1.0, knots) - 1.0).abs() < 1e-12);
        let slope = (highlight(0.4 + 1e-7, knots) - 0.4) / 1e-7;
        assert!((slope - 1.0).abs() < 1e-3, "{slope}");
        for knots in [
            [0.4, 0.6, 0.8],
            [0.3, 0.5, 0.95],
            [0.5, 0.8, 0.6],
            [0.4, 0.5, 0.7],
        ] {
            let mut last = 0.0;
            for k in 0..=2000 {
                let l = highlight(k as f64 / 2000.0, knots);
                assert!(l >= last - 1e-12, "{knots:?} at {k}: {l} < {last}");
                last = l;
            }
        }
    }

    #[test]
    fn a_p90_lifts_the_light_end_and_keeps_the_median_and_p10() {
        // Greys evenly over lightness [0.05, 0.65]: median 0.35, p10 0.11, p90 0.59.
        let greys: Vec<[f64; 3]> = (0..=1000)
            .map(|k| [luminance_of(0.05 + 0.6 * k as f64 / 1000.0); 3])
            .collect();
        let width = greys.len();
        let tone = Tone {
            median: 0.35,
            p10: Some(0.11),
            log_density: None,
            tint: None,
            tint_hues: None,
            ramps: None,
            chroma: None,
            p90: Some(0.8),
            split: None,
        };
        let percentiles = |tone: &Tone| {
            let out = toned(greys.clone(), tone, width, 1);
            let light: Vec<f64> = out.iter().map(|&c| lightness(c)).collect();
            // Order kept: the remap is monotone.
            assert!(light.windows(2).all(|w| w[1] >= w[0] - 1e-9));
            let at = |q: f64| light[(q * (light.len() - 1) as f64).round() as usize];
            (at(0.5), at(0.1), at(0.9))
        };
        let (median, p10, p90) = percentiles(&tone);
        assert!((median - 0.35).abs() < 0.003, "{median}");
        assert!((p10 - 0.11).abs() < 0.003, "{p10}");
        assert!((p90 - 0.8).abs() < 0.003, "{p90}");
        // It only lifts: a target below the frame's own light end leaves it as the
        // median and p10 put it.
        let (_, _, own) = percentiles(&Tone {
            p10: Some(0.11),
            p90: None,
            ..tone.clone()
        });
        let (_, _, kept) = percentiles(&Tone {
            p90: Some(0.45),
            ..tone.clone()
        });
        assert!((kept - own).abs() < 1e-9 && own > 0.45, "{kept} {own}");
        // A target the limit cannot reach is left short, not forced: from the median
        // 0.35 and a p90 of 0.59 the rise is held at three times the even slope.
        let narrow: Vec<[f64; 3]> = (0..=1000)
            .map(|k| [luminance_of(0.3 + 0.1 * k as f64 / 1000.0); 3])
            .collect();
        let short = toned(
            narrow,
            &Tone {
                median: 0.35,
                p10: None,
                p90: Some(0.9),
                ..tone.clone()
            },
            1001,
            1,
        );
        let mut light: Vec<f64> = short.iter().map(|&c| lightness(c)).collect();
        light.sort_by(f64::total_cmp);
        let (held, ceiling) = (light[900], 0.35 + (0.39 - 0.35) * HIGHLIGHT_LIMIT);
        assert!((held - ceiling).abs() < 0.005, "{held} {ceiling}");
        // A p90 at or below the median, or at 1, refuses.
        let style = |p90: f64| -> Style {
            serde_json::from_str(&format!(
                r#"{{"name": "x", "layers": [{{"kind": "palette",
                    "channel": {{"field": {{"kind": "smooth"}}}}}}],
                    "tone": {{"median": 0.5, "p90": {p90}}}}}"#
            ))
            .unwrap()
        };
        assert!(style(0.8).validate().is_ok());
        assert!(style(0.5).validate().is_err() && style(1.0).validate().is_err());
    }

    #[test]
    fn a_tone_the_picture_cannot_reach_still_draws() {
        // Every pixel half black samples and half white, which no curve moves: each
        // re-solve misses by as much again and walks the aims to their ends.
        let (width, ss) = (40, 2);
        let frame: Vec<[f64; 3]> = (0..width * 20).map(|k| [(k % 2) as f64; 3]).collect();
        for (median, p10, p90) in [
            (0.97, Some(0.9), Some(0.98)),
            (0.97, None, Some(0.98)),
            (0.995, Some(0.99), Some(0.9995)),
            (0.03, Some(0.02), Some(0.05)),
            (0.005, Some(0.001), Some(0.9995)),
        ] {
            let tone = Tone {
                median,
                p10,
                log_density: None,
                tint: None,
                tint_hues: None,
                ramps: None,
                chroma: None,
                p90,
                split: None,
            };
            let out = toned(frame.clone(), &tone, width, ss);
            assert!(out.iter().flatten().all(|c| c.is_finite()), "{median}");
        }
    }

    #[test]
    fn a_split_sends_its_share_to_the_second_ramp() {
        use crate::colormap::{linear_srgb_to_oklab, oklab_to_linear_srgb};
        let split = |share: f64, soft: f64, invert: bool| Split {
            channel: None,
            share,
            soft,
            invert,
            bands: Vec::new(),
        };
        // The top quarter of a channel's values takes the second ramp; inverted, the bottom.
        let values: Vec<f64> = (0..1000).map(|k| k as f64).collect();
        for (invert, top) in [(false, true), (true, false)] {
            let split = split(0.25, 0.0, invert);
            let band = split_band(values.iter().copied(), values.len(), &split).unwrap();
            let sides: Vec<f64> = values
                .iter()
                .map(|&v| split_position(v, &split, &band))
                .collect();
            let second = sides.iter().filter(|&&s| s >= 0.5).count();
            assert!((second as f64 / 1000.0 - 0.25).abs() < 0.01, "{second}");
            assert_eq!(sides[999] == 1.0, top);
            // An undefined value ranks below every defined one.
            assert_eq!(
                split_position(f64::NAN, &split, &band),
                if invert { 1.0 } else { 0.0 }
            );
        }
        // A soft band goes from one ramp to the other in order.
        let soft = split(0.25, 0.1, false);
        let band = split_band(values.iter().copied(), values.len(), &soft).unwrap();
        let sides: Vec<f64> = values
            .iter()
            .map(|&v| split_position(v, &soft, &band))
            .collect();
        assert!(sides.windows(2).all(|w| w[1] >= w[0]));
        assert!(sides.iter().any(|&s| s > 0.1 && s < 0.9));
        // Tinted, a grey on side 0 takes the first ramp's hue and on side 1 the second's.
        let ramps = vec![
            vec![[0.2, 0.12, 0.09], [0.8, 0.12, 0.09]],
            vec![[0.2, -0.03, -0.1], [0.8, -0.03, -0.1]],
        ];
        let tone = Tone {
            median: 0.5,
            p10: None,
            log_density: None,
            tint: Some(1.0),
            tint_hues: None,
            ramps: Some(ramps.clone()),
            chroma: Some(1.0),
            p90: None,
            split: Some(split(0.5, 0.0, false)),
        };
        let grey = oklab_to_linear_srgb([0.55, 0.0, 0.0]);
        let map = Colormap::from_stops(
            "ramp",
            crate::colormap::Kind::Sequential,
            &[(0.0, [0, 0, 0]), (1.0, [255, 255, 255])],
        )
        .unwrap();
        let out = tinted(vec![grey; 2], &tone, &map, Some(&[0.0, 1.0]));
        let (first, second) = (linear_srgb_to_oklab(out[0]), linear_srgb_to_oklab(out[1]));
        assert!(first[1] > 0.1 && first[2] > 0.07, "{first:?}");
        assert!(second[1] < 0.0 && second[2] < -0.08, "{second:?}");
        assert!((first[0] - 0.55).abs() < 1e-6 && (second[0] - 0.55).abs() < 1e-6);
        // A split needs two ramps, a share inside (0, 1), and a field of the frame's own view.
        let style = |tone: serde_json::Value| {
            serde_json::from_value::<Style>(serde_json::json!({
                "name": "x",
                "layers": [{"kind": "palette", "channel": {"field": {"kind": "smooth"}}}],
                "tone": tone,
            }))
            .unwrap()
            .validate()
        };
        let two = serde_json::to_value(&ramps).unwrap();
        let ok = [
            serde_json::json!({"share": 0.25}),
            serde_json::json!({"share": 0.25, "channel": {"field": {"kind": "de"}}}),
            serde_json::json!({"share": 0.25, "channel": {"field": {"kind": "smooth"}}}),
        ];
        for split in ok {
            let tone = serde_json::json!({"median": 0.5, "ramps": two, "split": split});
            assert!(style(tone).is_ok());
        }
        let refused = [
            serde_json::json!({"median": 0.5, "ramps": [ramps[0]], "split": {"share": 0.25}}),
            serde_json::json!({"median": 0.5, "split": {"share": 0.25}}),
            serde_json::json!({"median": 0.5, "ramps": two, "split": {"share": 0.0}}),
            serde_json::json!({"median": 0.5, "ramps": two, "split": {"share": 0.3, "soft": 0.6}}),
            serde_json::json!({"median": 0.5, "ramps": two, "split": {"share": 0.3,
                "channel": {"field": {"kind": "smooth"}, "view": {"turn": 30.0}}}}),
            serde_json::json!({"median": 0.5, "ramps": two, "split": {"share": 0.3,
                "channel": {"radial": {}}}}),
        ];
        for tone in refused {
            assert!(style(tone.clone()).is_err(), "{tone}");
        }
    }

    #[test]
    fn bands_send_each_share_to_its_own_ramp() {
        use crate::colormap::{linear_srgb_to_oklab, oklab_to_linear_srgb};
        let band = |ramp: usize, share: f64| Band { ramp, share };
        let split = Split {
            channel: None,
            share: 0.0,
            soft: 0.05,
            invert: false,
            bands: vec![band(2, 0.5), band(0, 0.3), band(1, 0.15), band(2, 0.05)],
        };
        // Each band holds its share of the rank, in order, the positions rising.
        let values: Vec<f64> = (0..10_000).map(|k| k as f64).collect();
        let keys = split_band(values.iter().copied(), values.len(), &split).unwrap();
        assert_eq!(keys.len(), 6);
        let positions: Vec<f64> = values
            .iter()
            .map(|&v| split_position(v, &split, &keys))
            .collect();
        assert!(positions.windows(2).all(|w| w[1] >= w[0]));
        for (index, share) in [0.5, 0.3, 0.15, 0.05].into_iter().enumerate() {
            let held = positions
                .iter()
                .filter(|&&p| (p - index as f64).abs() < 0.5)
                .count();
            assert!((held as f64 / 1e4 - share).abs() < 0.01, "{index} {held}");
        }
        // The narrow last band keeps its core: the soft is held under half of it.
        assert_eq!(positions[9_999], 3.0);
        assert_eq!(positions[9_990], 3.0);
        // An interior (undefined values) larger than the first band does not fill it: the
        // bands share the defined values, the interior sits wholly in the first band.
        let small = Split {
            bands: vec![band(1, 0.05), band(0, 0.95)],
            ..split.clone()
        };
        let mixed: Vec<f64> = (0..10_000)
            .map(|k| if k < 3_000 { f64::NAN } else { k as f64 })
            .collect();
        let keys = split_band(mixed.iter().copied(), mixed.len(), &small).unwrap();
        assert_eq!(split_position(f64::NAN, &small, &keys), 0.0);
        let first = mixed[3_000..]
            .iter()
            .filter(|&&v| split_position(v, &small, &keys) < 0.5)
            .count();
        assert!((first as f64 / 7e3 - 0.05).abs() < 0.01, "{first}");
        // Tinted, a grey takes its band's ramp: a grey, a red, a blue.
        let ramps = vec![
            vec![[0.2, 0.12, 0.09], [0.8, 0.12, 0.09]],
            vec![[0.2, -0.03, -0.1], [0.8, -0.03, -0.1]],
            vec![[0.2, 0.002, 0.004], [0.8, 0.002, 0.004]],
        ];
        let tone = Tone {
            median: 0.5,
            p10: None,
            log_density: None,
            tint: Some(1.0),
            tint_hues: None,
            ramps: Some(ramps.clone()),
            chroma: Some(1.0),
            p90: None,
            split: Some(split.clone()),
        };
        let lit = oklab_to_linear_srgb([0.55, 0.05, 0.05]);
        let map = Colormap::from_stops(
            "ramp",
            crate::colormap::Kind::Sequential,
            &[(0.0, [0, 0, 0]), (1.0, [255, 255, 255])],
        )
        .unwrap();
        let out = tinted(vec![lit; 3], &tone, &map, Some(&[0.0, 1.0, 2.0]));
        let lab: Vec<[f64; 3]> = out.iter().map(|&c| linear_srgb_to_oklab(c)).collect();
        assert!(lab[0][1].hypot(lab[0][2]) < 0.01, "{:?}", lab[0]);
        assert!(lab[1][1] > 0.1 && lab[1][2] > 0.07, "{:?}", lab[1]);
        assert!(lab[2][1] < 0.0 && lab[2][2] < -0.08, "{:?}", lab[2]);
        // Bands name ramps the tone has, two or more, each with a positive share.
        let style = |bands: serde_json::Value| {
            serde_json::from_value::<Style>(serde_json::json!({
                "name": "x",
                "layers": [{"kind": "palette", "channel": {"field": {"kind": "smooth"}}}],
                "tone": {"median": 0.5, "ramps": ramps, "split": {"bands": bands}},
            }))
            .unwrap()
            .validate()
        };
        assert!(
            style(serde_json::json!([{"ramp": 0, "share": 1}, {"ramp": 2, "share": 3}])).is_ok()
        );
        for refused in [
            serde_json::json!([{"ramp": 0, "share": 1}]),
            serde_json::json!([{"ramp": 0, "share": 1}, {"ramp": 3, "share": 1}]),
            serde_json::json!([{"ramp": 0, "share": 1}, {"ramp": 1, "share": 0}]),
        ] {
            assert!(style(refused.clone()).is_err(), "{refused}");
        }
    }

    /// **The tone pass reads the picture, not the samples.** Every 2x2 block here
    /// holds one black sample (a sub-pixel bead) beside three greys, so the samples'
    /// median is a grey's and the picture's, each block averaged, is darker. Toned at
    /// ss 2, the averaged picture lands both targets; the samples do not.
    #[test]
    fn a_supersampled_tone_lands_on_the_averaged_picture() {
        let (out_width, out_height, ss) = (60, 40, 2);
        let width = out_width * ss;
        let mut frame = vec![[0.0; 3]; width * out_height * ss];
        for row in 0..out_height * ss {
            for col in 0..width {
                let pixel = (row / ss) * out_width + col / ss;
                let grey = luminance_of(0.2 + 0.7 * pixel as f64 / (out_width * out_height) as f64);
                let bead = row % ss == 0 && col % ss == 0;
                frame[row * width + col] = if bead { [0.0; 3] } else { [grey; 3] };
            }
        }
        let tone = Tone {
            median: 0.4,
            p10: Some(0.2),
            log_density: None,
            tint: None,
            tint_hues: None,
            ramps: None,
            chroma: None,
            p90: None,
            split: None,
        };
        let out = toned(frame, &tone, width, ss);
        let mut picture: Vec<f64> = (0..out_width * out_height)
            .map(|pixel| {
                let (row, col) = (pixel / out_width, pixel % out_width);
                let mut sum = 0.0;
                for dy in 0..ss {
                    for dx in 0..ss {
                        sum += out[(row * ss + dy) * width + col * ss + dx][1];
                    }
                }
                lightness([sum / (ss * ss) as f64; 3])
            })
            .collect();
        picture.sort_by(f64::total_cmp);
        let median = picture[picture.len() / 2];
        let p10 = picture[picture.len() / 10];
        assert!((median - 0.4).abs() < 0.005, "picture median {median}");
        assert!((p10 - 0.2).abs() < 0.005, "picture p10 {p10}");
        let mut samples: Vec<f64> = out.iter().map(|&c| lightness(c)).collect();
        samples.sort_by(f64::total_cmp);
        assert!(
            (samples[samples.len() / 2] - 0.4).abs() > 0.02,
            "the samples' median {} is not the picture's",
            samples[samples.len() / 2]
        );
    }

    #[test]
    fn a_tone_with_shadows_lands_both_percentiles() {
        let tone = Tone {
            median: 0.36,
            p10: Some(0.2),
            log_density: None,
            tint: None,
            tint_hues: None,
            ramps: None,
            chroma: None,
            p90: None,
            split: None,
        };
        let (b, g) = tone_curve(0.5, 0.1, &tone);
        let curve = |l: f64| b + (1.0 - b) * l.powf(g);
        assert!((curve(0.5) - 0.36).abs() < 1e-9);
        assert!((curve(0.1) - 0.2).abs() < 0.01, "{}", curve(0.1));
        assert!((curve(1.0) - 1.0).abs() < 1e-9);
    }

    #[test]
    fn log_density_lifts_a_faint_thread_more_than_a_bright_one_and_keeps_the_ends() {
        assert_eq!(log_density(0.0, 50.0), 0.0);
        assert!((log_density(1.0, 50.0) - 1.0).abs() < 1e-12);
        let (faint, bright) = (0.01, 0.5);
        let lift = |y: f64| log_density(y, 50.0) / y;
        assert!(lift(faint) > 3.0 * lift(bright));
        // Through the tone pass: hue is kept, black stays black, white stays white,
        // and the median still lands.
        let frame = vec![
            [0.02, 0.06, 0.01],
            [0.02, 0.06, 0.01],
            [0.2, 0.5, 0.1],
            [0.0; 3],
            [1.0; 3],
        ];
        let out = toned(
            frame,
            &Tone {
                median: 0.3,
                p10: None,
                log_density: Some(50.0),
                tint: None,
                tint_hues: None,
                ramps: None,
                chroma: None,
                p90: None,
                split: None,
            },
            5,
            1,
        );
        assert!((out[0][1] / out[0][0] - 3.0).abs() < 1e-9);
        assert!(
            (lightness(out[0]) - 0.3).abs() < 0.01,
            "{}",
            lightness(out[0])
        );
        assert_eq!(out[3], [0.0; 3]);
        assert!((lightness(out[4]) - 1.0).abs() < 1e-9);
        // A saturated colour is never clipped channel by channel: it reaches its
        // lifted luminance by scaling while it can and then whitening, so its
        // brightest channel stays the brightest and nothing leaves [0, 1].
        let orange = [1.0, 0.5, 0.0];
        let before = luminance_of(lightness(orange));
        let after = log_density(before, 50.0);
        let out = lifted(orange, before, after);
        assert!(out.iter().all(|c| (0.0..=1.0).contains(c)), "{out:?}");
        assert!((luminance_of(lightness(out)) - after).abs() < 1e-9);
        assert!(out[0] >= out[1] && out[1] >= out[2]);
        // A dim one only scales, its hue exactly kept.
        let dim = [0.1, 0.05, 0.0];
        let before = luminance_of(lightness(dim));
        let out = lifted(dim, before, log_density(before, 50.0));
        assert!((out[0] / out[1] - 2.0).abs() < 1e-9 && out[2] == 0.0);
    }

    #[test]
    fn a_warp_is_a_palette_layers_and_reads_its_channel() {
        let text = r##"{"name": "x", "layers": [{"kind": "palette", "channel": {"radial": {}},
            "warp": {"channel": {"field": {"kind": "de"}}, "amount": 0.3}}]}"##;
        let style: Style = serde_json::from_str(text).unwrap();
        style.validate().unwrap();
        // The warp's field is gathered beside the smooth count every style reads.
        assert_eq!(style.fields().len(), 2);
        let text = r##"{"name": "x", "layers": [{"kind": "glow", "channel": {"radial": {}},
            "color": {"rgb": "#ffffff"}, "warp": {"channel": {"radial": {}}, "amount": 0.3}}]}"##;
        let style: Style = serde_json::from_str(text).unwrap();
        assert!(style.validate().unwrap_err().contains("takes no 'warp'"));
    }

    #[test]
    fn a_hex_colour_reads() {
        assert_eq!(parse_hex("#ff8000"), Some([255, 128, 0]));
        assert_eq!(parse_hex("ff8000"), None);
        assert_eq!(parse_hex("#ff80"), None);
    }

    #[test]
    fn flat_light_with_no_highlight_is_a_gain() {
        let light = Light {
            rings: 0.0,
            slope: 0.0,
            elevation: 90.0,
            ambient: 0.25,
            diffuse: 0.5,
            specular: 0.0,
            ..Light::default()
        };
        let out = shade([0.4, 0.2, 0.1], 0.3, [1.0, 0.0], &light, [1.0; 3]);
        for (got, want) in out.iter().zip([0.3, 0.15, 0.075]) {
            assert!((got - want).abs() < 1e-12);
        }
    }
}
