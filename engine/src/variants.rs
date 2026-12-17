//! Variants: one frame drawn several times with one parameter nudged, then the
//! drawings composited into one picture (an experiment, `variant_composites.py`).
//!
//! The recurrence is a superset of the families' own, so a nudge can leave them:
//!
//! ```text
//! z ← z^d + c + cubic·z³ + memory·z_prev
//! ```
//!
//! with a real degree `d` (the principal branch past an integer, so a seam is part of
//! the look), a start `z0` on the parameter plane, and the two extra terms off at
//! zero. Each variant is iterated once per sample for three channels at a time: the
//! smooth count, a stripe average and a distance estimate. Every output then reads
//! one of those channels across all the variants and one **operator** paints them
//! together:
//!
//! ```text
//! dispersion   each variant a hue whose sum is white: agreement neutral, change a fringe
//! contours     each variant's level lines (or its boundary) in its own hue
//! interior     the share of variants whose orbit stayed, through a colormap
//! winner       the hue of the variant whose tone is highest (or lowest): under `edges`
//!              the tone falls with distance, so lowest is the farthest boundary
//! exposure     the colormapped variants averaged, then stretched against mud
//! exposure_edges  the same, each variant weighted by its own edges
//! ```
//!
//! Round two (`detail`) never averages: with the spec's `base` naming the variant that is
//! the location itself, `base` writes that variant alone through a palette, crisp, and
//! the detail operators (`stack`, `fringe`, `interference`, `edge_exposure`) lay over it
//! a layer built only where the other variants differ from it, coloured by an `ink`.
//!
//! Nothing here is a mode or a style: it reads no catalog and none reads it.

mod detail;

use std::path::PathBuf;

use rayon::prelude::*;
use serde::{Deserialize, Serialize};

use crate::colormap::{self, Colormap};
use crate::resample;

pub use detail::Ink;

/// The report's schema.
pub const SCHEMA: u32 = 1;
/// `|z|` past this has escaped. Large, so the distance estimate is good.
const BAILOUT: f64 = 1.0e3;
/// How many cuts the joint rank table holds.
const RANK_CUTS: usize = 1024;
/// At most this many values feed a rank table: a stride past it.
const RANK_SAMPLE: usize = 1 << 21;
/// An orbit back within this squared distance of where it was is on a cycle, at most:
/// loose enough that a slowly attracting cycle is caught early (at `1e-24` a
/// near-parabolic Julia basin ran to its cap, 2.6x slower). A frame whose samples are
/// finer tightens it to [`CYCLE_SAMPLES`] of a sample spacing (`cycle_for`), so an
/// orbit shadowing a repelling cycle is never called interior at a deep frame.
const CYCLE: f64 = 1e-18;
/// The cycle check's reach as a share of the sample spacing.
const CYCLE_SAMPLES: f64 = 1e-3;
/// A neighbour pair's escape band: the joint rank of every variant drawn, cut into this
/// many bands (so a pair's change depends a little on which variants were drawn beside it).
const CHANGE_BANDS: f32 = 16.0;

/// Which plane a pixel is on.
#[derive(Clone, Copy, Debug, Deserialize, Serialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum Plane {
    /// The pixel is `c`; the orbit starts at `z0`.
    Parameter,
    /// The pixel is `z0`; `c` is fixed.
    Dynamical,
}

/// One variant's recurrence.
#[derive(Clone, Debug, Deserialize, Serialize, PartialEq)]
pub struct Recurrence {
    pub plane: Plane,
    #[serde(default)]
    pub c: [f64; 2],
    #[serde(default)]
    pub z0: [f64; 2],
    pub degree: f64,
    #[serde(default)]
    pub cubic: [f64; 2],
    #[serde(default)]
    pub memory: [f64; 2],
}

/// The frame every variant is drawn in.
#[derive(Clone, Debug, Deserialize, Serialize)]
pub struct Frame {
    pub center: [f64; 2],
    pub width: f64,
    pub resolution: [u32; 2],
    #[serde(default = "one")]
    pub supersample: u32,
    pub maxiter: u32,
}

fn one() -> u32 {
    1
}

/// Which channel an output reads. One per output: modes never mix in a composite.
#[derive(Clone, Copy, Debug, Deserialize, Serialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum Mode {
    Smooth,
    Stripe,
    Edges,
}

/// How the variants become one picture.
#[derive(Clone, Copy, Debug, Deserialize, Serialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum Operator {
    Dispersion,
    Contours,
    Interior,
    Winner,
    Exposure,
    ExposureEdges,
    /// The base variant alone, through the palette (`detail`).
    Base,
    Stack,
    Fringe,
    Interference,
    EdgeExposure,
}

impl Operator {
    /// Whether this operator lays a layer over the crisp base (`detail`).
    fn is_detail(self) -> bool {
        matches!(
            self,
            Operator::Stack | Operator::Fringe | Operator::Interference | Operator::EdgeExposure
        )
    }
}

/// One picture to write from the variants.
#[derive(Clone, Debug, Deserialize, Serialize)]
pub struct Output {
    pub mode: Mode,
    pub operator: Operator,
    /// The colormap `interior` and the exposures read; the others draw hues of their own.
    #[serde(default)]
    pub colormap: Option<String>,
    /// Tone cycles over the rank (smooth), or contour bands (smooth, stripe).
    #[serde(default = "default_cycles")]
    pub cycles: f64,
    /// A brightness gain on the result.
    #[serde(default = "unit")]
    pub gain: f64,
    /// `winner` by the lowest tone, not the highest (under `edges`, whose tone falls with
    /// distance, the variant whose boundary is farthest).
    #[serde(default)]
    pub lowest: bool,
    /// Line width (`contours`) or glow reach (`edges`), in output pixels.
    #[serde(default = "unit")]
    pub line: f64,
    /// How a detail layer is coloured over the base.
    #[serde(default)]
    pub ink: Ink,
    /// The `colour` ink's colour, sRGB in `[0, 1]`.
    #[serde(default = "white")]
    pub ink_colour: [f64; 3],
    /// How hard the layer strikes where it is full, in `[0, 1]`.
    #[serde(default = "default_strength")]
    pub strength: f64,
    /// How many times the base walks its palette over its rank (folded back each time).
    #[serde(default = "unit")]
    pub base_cycles: f64,
    /// The share of the frame, calmest first by the base's own count steps, a detail
    /// layer may strike (`detail::calm_fade`); `1` strikes anywhere.
    #[serde(default = "unit")]
    pub calm: f64,
    /// More detail layers, each laid over the picture so far in order (a detail output
    /// only): hatching over satin, say.
    #[serde(default)]
    pub over: Vec<Over>,
    pub output: PathBuf,
}

/// One more detail layer over an output: the `Output` fields a layer reads.
#[derive(Clone, Debug, Deserialize, Serialize)]
pub struct Over {
    pub mode: Mode,
    pub operator: Operator,
    #[serde(default = "default_cycles")]
    pub cycles: f64,
    #[serde(default = "unit")]
    pub line: f64,
    #[serde(default)]
    pub ink: Ink,
    #[serde(default = "white")]
    pub ink_colour: [f64; 3],
    #[serde(default = "default_strength")]
    pub strength: f64,
    #[serde(default = "unit")]
    pub calm: f64,
}

impl Over {
    /// This layer as an output: the parent's palette, base and file, its own the rest.
    fn as_output(&self, parent: &Output) -> Output {
        Output {
            mode: self.mode,
            operator: self.operator,
            cycles: self.cycles,
            line: self.line,
            ink: self.ink,
            ink_colour: self.ink_colour,
            strength: self.strength,
            calm: self.calm,
            over: vec![],
            ..parent.clone()
        }
    }
}

fn default_cycles() -> f64 {
    6.0
}
fn white() -> [f64; 3] {
    [1.0, 1.0, 1.0]
}
fn default_strength() -> f64 {
    0.8
}
fn unit() -> f64 {
    1.0
}

/// Points on the parameter plane whose escape a caller wants, nothing drawn.
#[derive(Clone, Debug, Deserialize)]
pub struct Probe {
    pub recurrence: Recurrence,
    pub points: Vec<[f64; 2]>,
    pub maxiter: u32,
}

/// What `variants` reads.
#[derive(Deserialize)]
pub struct Spec {
    #[serde(default)]
    pub frame: Option<Frame>,
    #[serde(default)]
    pub variants: Vec<Recurrence>,
    #[serde(default)]
    pub outputs: Vec<Output>,
    #[serde(default = "crate::spec::default_colormap_dir")]
    pub colormap_dir: PathBuf,
    #[serde(default = "default_stripe")]
    pub stripe_density: f64,
    #[serde(default)]
    pub probe: Option<Probe>,
    /// Which variant is the location itself: what `base` draws and the detail
    /// operators measure against, and what `base_change` compares each variant with.
    #[serde(default)]
    pub base: Option<usize>,
}

fn default_stripe() -> f64 {
    5.0
}

/// One sample of one variant: `NaN` in all three where the orbit never escaped.
///
/// `mu` stays `f64`: a deep frame's count runs to thousands, where one `f32` step is
/// ~5e-4, and a small epsilon's shift is a few such steps, so in `f32` the detail
/// operators drew the rounding lattice, not the nudge (176's review: `interference` at
/// three cycles a shift vanished whole when the median shift was three steps).
#[derive(Clone, Copy, Debug)]
pub struct Sample {
    pub mu: f64,
    pub stripe: f32,
    /// Distance to the set, in the plane's units.
    pub de: f64,
}

const INTERIOR: Sample = Sample {
    mu: f64::NAN,
    stripe: f32::NAN,
    de: f64::NAN,
};

#[derive(Clone, Copy)]
struct C(f64, f64);

impl C {
    fn mul(self, o: C) -> C {
        C(self.0 * o.0 - self.1 * o.1, self.0 * o.1 + self.1 * o.0)
    }
    fn add(self, o: C) -> C {
        C(self.0 + o.0, self.1 + o.1)
    }
    fn scale(self, k: f64) -> C {
        C(self.0 * k, self.1 * k)
    }
    fn norm2(self) -> f64 {
        self.0 * self.0 + self.1 * self.1
    }
    fn div(self, o: C) -> C {
        let n = o.norm2();
        C(
            (self.0 * o.0 + self.1 * o.1) / n,
            (self.1 * o.0 - self.0 * o.1) / n,
        )
    }
    fn of(p: [f64; 2]) -> C {
        C(p[0], p[1])
    }
}

/// `(z^d, d·z^(d-1))`: by multiplication for an integer `d`, else the principal branch.
fn power(z: C, d: f64, integer: Option<u32>) -> (C, C) {
    if let Some(k) = integer {
        let mut below = C(1.0, 0.0);
        for _ in 1..k {
            below = below.mul(z);
        }
        return (below.mul(z), below.scale(k as f64));
    }
    let n2 = z.norm2();
    if n2 == 0.0 {
        return (C(0.0, 0.0), C(0.0, 0.0));
    }
    let r = n2.sqrt().powf(d);
    let theta = z.1.atan2(z.0) * d;
    let zd = C(r * theta.cos(), r * theta.sin());
    (zd, zd.div(z).scale(d))
}

/// The cycle check's squared reach for samples `spacing` apart in the plane.
pub fn cycle_for(spacing: f64) -> f64 {
    CYCLE.min((spacing * CYCLE_SAMPLES).powi(2))
}

/// Iterate one sample of one recurrence, `cycle` the squared reach of its cycle check.
pub fn iterate(
    r: &Recurrence,
    pixel: [f64; 2],
    maxiter: u32,
    stripe_density: f64,
    cycle: f64,
) -> Sample {
    let integer = {
        let k = r.degree.round();
        ((r.degree - k).abs() < 1e-12 && k >= 1.0).then_some(k as u32)
    };
    let (mut z, c, mut dz, dc) = match r.plane {
        Plane::Parameter => (C::of(r.z0), C::of(pixel), C(0.0, 0.0), C(1.0, 0.0)),
        Plane::Dynamical => (C::of(pixel), C::of(r.c), C(1.0, 0.0), C(0.0, 0.0)),
    };
    let cubic = C::of(r.cubic);
    let memory = C::of(r.memory);
    let has_cubic = r.cubic != [0.0, 0.0];
    let has_memory = r.memory != [0.0, 0.0];
    let (mut z_prev, mut dz_prev) = (C(0.0, 0.0), C(0.0, 0.0));
    let (mut sum, mut last) = (0.0_f64, 0.0_f64);
    let (mut saved, mut saved_prev, mut next_save) = (z, z_prev, 2u32);
    for n in 0..maxiter {
        let (zd, slope) = power(z, r.degree, integer);
        let mut next = zd.add(c);
        let mut dnext = slope.mul(dz).add(dc);
        if has_cubic {
            let z2 = z.mul(z);
            next = next.add(cubic.mul(z2.mul(z)));
            dnext = dnext.add(cubic.mul(z2).scale(3.0).mul(dz));
        }
        if has_memory {
            next = next.add(memory.mul(z_prev));
            dnext = dnext.add(memory.mul(dz_prev));
        }
        z_prev = z;
        dz_prev = dz;
        z = next;
        dz = dnext;
        let n2 = z.norm2();
        if !n2.is_finite() {
            return INTERIOR;
        }
        if n > 0 {
            last = 0.5 + 0.5 * (stripe_density * z.1.atan2(z.0)).sin();
            sum += last;
        }
        if n2 > BAILOUT * BAILOUT {
            let modulus = n2.sqrt();
            let log_z = modulus.ln();
            let degree = r.degree.max(1.5);
            let fraction = (log_z / BAILOUT.ln()).ln() / degree.ln();
            let mu = (n + 1) as f64 - fraction;
            let count = n.max(1) as f64;
            let (now, before) = (
                sum / count,
                if n > 1 {
                    (sum - last) / (count - 1.0)
                } else {
                    sum / count
                },
            );
            let mix = (1.0 - fraction).clamp(0.0, 1.0);
            let dz_mod = dz.norm2().sqrt();
            let de = if dz_mod > 0.0 {
                modulus * log_z / dz_mod
            } else {
                f64::INFINITY
            };
            return Sample {
                mu,
                stripe: (before + (now - before) * mix) as f32,
                de,
            };
        }
        // Brent's cycle check: an orbit back where it was is interior.
        let back = C(z.0 - saved.0, z.1 - saved.1).norm2();
        let back_prev = C(z_prev.0 - saved_prev.0, z_prev.1 - saved_prev.1).norm2();
        if back < cycle && back_prev < cycle {
            return INTERIOR;
        }
        if n + 1 == next_save {
            saved = z;
            saved_prev = z_prev;
            next_save = next_save.saturating_mul(2);
        }
    }
    INTERIOR
}

/// Every variant's channels over a frame's supersampled grid.
pub struct Drawn {
    pub width: usize,
    pub height: usize,
    pub supersample: u32,
    /// Per variant, per sample.
    pub samples: Vec<Vec<Sample>>,
    /// Plane units per output pixel: what a distance is divided by.
    pub pixel: f64,
}

/// Draw each recurrence over the frame.
pub fn draw(frame: &Frame, variants: &[Recurrence], stripe_density: f64) -> Drawn {
    let ss = frame.supersample.max(1);
    let (w, h) = (
        (frame.resolution[0] * ss) as usize,
        (frame.resolution[1] * ss) as usize,
    );
    let height_plane = frame.width * h as f64 / w as f64;
    let cycle = cycle_for(frame.width / w as f64);
    let samples = variants
        .iter()
        .map(|r| {
            (0..h)
                .into_par_iter()
                .flat_map_iter(|row| {
                    let down = 0.5 - (row as f64 + 0.5) / h as f64;
                    (0..w).map(move |col| {
                        let across = (col as f64 + 0.5) / w as f64 - 0.5;
                        let point = [
                            frame.center[0] + across * frame.width,
                            frame.center[1] + down * height_plane,
                        ];
                        iterate(r, point, frame.maxiter, stripe_density, cycle)
                    })
                })
                .collect()
        })
        .collect();
    Drawn {
        width: w,
        height: h,
        supersample: ss,
        samples,
        pixel: frame.width / frame.resolution[0] as f64,
    }
}

/// A joint rank: where a value falls among every variant's values, in `[0, 1]`.
pub struct Ranks {
    cuts: Vec<f32>,
}

impl Ranks {
    pub fn of<'a>(columns: impl Iterator<Item = &'a [f32]> + Clone) -> Ranks {
        let total: usize = columns.clone().map(<[f32]>::len).sum();
        let stride = (total / RANK_SAMPLE).max(1);
        let mut values: Vec<f32> = columns
            .flat_map(|c| c.iter().step_by(stride).copied())
            .filter(|v| v.is_finite())
            .collect();
        values.sort_unstable_by(f32::total_cmp);
        let cuts = if values.is_empty() {
            vec![0.0; RANK_CUTS + 1]
        } else {
            (0..=RANK_CUTS)
                .map(|k| values[k * (values.len() - 1) / RANK_CUTS])
                .collect()
        };
        Ranks { cuts }
    }

    pub fn rank(&self, x: f32) -> f32 {
        let at = self.cuts.partition_point(|c| *c < x);
        if at == 0 {
            return 0.0;
        }
        if at > RANK_CUTS {
            return 1.0;
        }
        let (lo, hi) = (self.cuts[at - 1], self.cuts[at]);
        let fraction = if hi > lo { (x - lo) / (hi - lo) } else { 1.0 };
        ((at - 1) as f32 + fraction) / RANK_CUTS as f32
    }
}

/// Per variant, per sample: the mode's value in `[0, 1]`, `NaN` inside.
fn tones(drawn: &Drawn, mode: Mode, line: f64) -> Vec<Vec<f32>> {
    match mode {
        Mode::Smooth | Mode::Stripe => {
            let columns: Vec<Vec<f32>> = drawn
                .samples
                .iter()
                .map(|v| {
                    v.iter()
                        .map(|s| {
                            if mode == Mode::Smooth {
                                s.mu as f32
                            } else {
                                s.stripe
                            }
                        })
                        .collect()
                })
                .collect();
            let ranks = Ranks::of(columns.iter().map(Vec::as_slice));
            columns
                .into_par_iter()
                .map(|c| {
                    c.into_iter()
                        .map(|v| {
                            if v.is_finite() {
                                ranks.rank(v)
                            } else {
                                f32::NAN
                            }
                        })
                        .collect()
                })
                .collect()
        }
        Mode::Edges => drawn
            .samples
            .par_iter()
            .map(|v| {
                v.iter()
                    .map(|s| {
                        if s.de.is_nan() {
                            f32::NAN
                        } else {
                            let px = s.de / drawn.pixel / line.max(1e-3);
                            (1.0 + px).powf(-0.75) as f32
                        }
                    })
                    .collect()
            })
            .collect(),
    }
}

/// A hue for variant `i` of `n`, equal in lightness and chroma (OKLCh), linear RGB.
fn hue(i: usize, n: usize) -> [f64; 3] {
    let angle = std::f64::consts::TAU * (i as f64 / n.max(1) as f64) + 0.5;
    let rgb = colormap::oklab_to_linear_srgb([0.72, 0.16 * angle.cos(), 0.16 * angle.sin()]);
    rgb.map(|c| c.clamp(0.0, 1.0))
}

/// The hues scaled so they sum to white: agreement is neutral.
fn white_weights(n: usize) -> Vec<[f64; 3]> {
    let hues: Vec<[f64; 3]> = (0..n).map(|i| hue(i, n)).collect();
    let mut total = [0.0; 3];
    for h in &hues {
        for k in 0..3 {
            total[k] += h[k];
        }
    }
    hues.iter()
        .map(|h| [0, 1, 2].map(|k| h[k] / total[k].max(1e-9)))
        .collect()
}

/// A tone's brightness: cyclic bands for the smooth count, the value itself otherwise.
fn level(mode: Mode, t: f32, cycles: f64) -> f64 {
    if t.is_nan() {
        return 0.0;
    }
    match mode {
        Mode::Smooth => 0.5 - 0.5 * (std::f64::consts::TAU * cycles * t as f64).cos(),
        Mode::Stripe | Mode::Edges => t as f64,
    }
}

/// Paint one output over the supersampled grid, in linear light.
fn paint(drawn: &Drawn, out: &Output, colormap: Option<&Colormap>) -> Vec<[f64; 3]> {
    let tone = tones(drawn, out.mode, out.line);
    let n = tone.len();
    let count = drawn.width * drawn.height;
    let gain = out.gain;
    let painted: Vec<[f64; 3]> = match out.operator {
        Operator::Dispersion => {
            let weights = white_weights(n);
            (0..count)
                .into_par_iter()
                .map(|i| {
                    let mut rgb = [0.0; 3];
                    for (v, w) in tone.iter().zip(&weights) {
                        let l = level(out.mode, v[i], out.cycles);
                        for k in 0..3 {
                            rgb[k] += w[k] * l;
                        }
                    }
                    rgb.map(|c| c * gain)
                })
                .collect()
        }
        Operator::Contours => contours(drawn, &tone, out),
        Operator::Interior => {
            let map = colormap.expect("interior reads a colormap");
            (0..count)
                .into_par_iter()
                .map(|i| {
                    let inside = tone.iter().filter(|v| v[i].is_nan()).count();
                    if inside == 0 {
                        // Outside every variant: a grey print of the mode, so the
                        // probability bands are the only colour.
                        let mean = tone
                            .iter()
                            .map(|v| level(out.mode, v[i], out.cycles))
                            .sum::<f64>()
                            / n as f64;
                        [0.02 + 0.22 * mean; 3]
                    } else {
                        map.lookup(0.2 + 0.8 * inside as f64 / n as f64)
                            .map(|c| c * gain)
                    }
                })
                .collect()
        }
        Operator::Winner => {
            let hues: Vec<[f64; 3]> = (0..n).map(|i| hue(i, n)).collect();
            (0..count)
                .into_par_iter()
                .map(|i| {
                    let mut best: Option<(usize, f32)> = None;
                    for (k, v) in tone.iter().enumerate() {
                        let x = v[i];
                        if x.is_nan() {
                            continue;
                        }
                        let better = match best {
                            None => true,
                            Some((_, b)) => (x < b) == out.lowest && x != b,
                        };
                        if better {
                            best = Some((k, x));
                        }
                    }
                    match best {
                        None => [0.0; 3],
                        Some((k, x)) => {
                            let shade = 0.25 + 0.75 * level(out.mode, x, out.cycles);
                            hues[k].map(|c| c * shade * gain)
                        }
                    }
                })
                .collect()
        }
        Operator::Exposure | Operator::ExposureEdges => exposure(drawn, &tone, out, colormap),
        Operator::Base
        | Operator::Stack
        | Operator::Fringe
        | Operator::Interference
        | Operator::EdgeExposure => unreachable!("`run` paints the base and its layers"),
    };
    painted
}

/// Each variant's level lines (or its near-boundary band, under `edges`) in its hue.
fn contours(drawn: &Drawn, tone: &[Vec<f32>], out: &Output) -> Vec<[f64; 3]> {
    let (w, h) = (drawn.width, drawn.height);
    let n = tone.len();
    let hues: Vec<[f64; 3]> = (0..n).map(|i| hue(i, n)).collect();
    let reach = ((out.line * drawn.supersample as f64) / 2.0)
        .round()
        .max(1.0) as usize;
    let middle = n / 2;
    (0..w * h)
        .into_par_iter()
        .map(|i| {
            let mut rgb = [0.0; 3];
            // A faint ground: the middle variant's own tone.
            let ground = 0.05 * level(out.mode, tone[middle][i], out.cycles);
            for (v, colour) in tone.iter().zip(&hues) {
                let hit = if out.mode == Mode::Edges {
                    // Under edges the tone is already a falloff from the boundary.
                    let t = v[i];
                    if t.is_nan() { 0.0 } else { (t as f64).powi(3) }
                } else if line_at(v, i, w, h, reach, out.cycles) {
                    1.0
                } else {
                    0.0
                };
                for k in 0..3 {
                    rgb[k] += colour[k] * hit;
                }
            }
            rgb.map(|c| ground + (1.0 - (-c * out.gain * 1.6).exp()))
        })
        .collect()
}

/// Whether sample `i` of a `w`×`h` tone sits on a level line: its band (the tone cut
/// into `cycles` bands, inside its own) steps by exactly one to a neighbour `reach`
/// away. A neighbourhood stepping more than one is too dense to hold a line.
fn line_at(v: &[f32], i: usize, w: usize, h: usize, reach: usize, cycles: f64) -> bool {
    let band = |t: f32| -> i64 {
        if t.is_nan() {
            -1
        } else {
            (t as f64 * cycles).floor() as i64
        }
    };
    let (x, y) = (i % w, i / w);
    let here = band(v[i]);
    let mut steps = [0i64; 4];
    let mut taken = 0;
    for (ok, j) in [
        (x + reach < w, i + reach),
        (x >= reach, i.wrapping_sub(reach)),
        (y + reach < h, i + reach * w),
        (y >= reach, i.wrapping_sub(reach * w)),
    ] {
        if ok {
            let there = band(v[j]);
            steps[taken] = if (here < 0) != (there < 0) {
                1
            } else {
                (there - here).abs()
            };
            taken += 1;
        }
    }
    let steps = &steps[..taken];
    steps.contains(&1) && steps.iter().all(|s| *s <= 1)
}

/// The colormapped variants averaged (plain, or weighted by each variant's edges),
/// then stretched in OKLab so the average reads as more than mud.
fn exposure(
    drawn: &Drawn,
    tone: &[Vec<f32>],
    out: &Output,
    colormap: Option<&Colormap>,
) -> Vec<[f64; 3]> {
    let map = colormap.expect("exposure reads a colormap");
    let (w, h) = (drawn.width, drawn.height);
    let n = tone.len() as f64;
    let edges = out.operator == Operator::ExposureEdges;
    let ss = drawn.supersample as f64;
    let mixed: Vec<[f64; 3]> = (0..w * h)
        .into_par_iter()
        .map(|i| {
            let (x, y) = (i % w, i / w);
            let mut rgb = [0.0; 3];
            for v in tone {
                let l = level(out.mode, v[i], out.cycles);
                let weight = if edges {
                    let right = if x + 1 < w { v[i + 1] } else { v[i] };
                    let below = if y + 1 < h { v[i + w] } else { v[i] };
                    let step = |a: f32| {
                        let (p, q) = (level(out.mode, a, out.cycles), l);
                        if a.is_nan() != v[i].is_nan() {
                            1.0
                        } else {
                            (p - q).abs()
                        }
                    };
                    ((step(right) + step(below)) * ss * 4.0).min(1.0)
                } else {
                    1.0
                };
                if v[i].is_nan() {
                    // Inside stays dark, but its edge (above) still counts.
                    continue;
                }
                let colour = map.lookup(l);
                for k in 0..3 {
                    rgb[k] += colour[k] * weight;
                }
            }
            rgb.map(|c| c / n)
        })
        .collect();
    // Stretch lightness between its 1st and 99.5th percentile and lift chroma.
    let labs: Vec<[f64; 3]> = mixed
        .par_iter()
        .map(|c| colormap::linear_srgb_to_oklab(*c))
        .collect();
    let mut lights: Vec<f64> = labs.iter().step_by(7).map(|l| l[0]).collect();
    lights.sort_unstable_by(f64::total_cmp);
    let at = |q: f64| lights[((lights.len() - 1) as f64 * q) as usize];
    let (lo, hi) = if lights.is_empty() {
        (0.0, 1.0)
    } else {
        (at(0.01), at(0.995))
    };
    let span = (hi - lo).max(1e-6);
    labs.into_par_iter()
        .map(|[l, a, b]| {
            let stretched = ((l - lo) / span).clamp(0.0, 1.0) * 0.92 * out.gain.min(1.2);
            let lift = 1.5 * stretched / l.max(1e-3);
            let lift = lift.clamp(0.0, 3.0);
            colormap::oklab_to_linear_srgb([stretched, a * lift, b * lift])
                .map(|c| c.clamp(0.0, 1.0))
        })
        .collect()
}

/// How colourful and how bright one written picture reads: pruning's first look.
#[derive(Serialize)]
pub struct Reading {
    pub chroma_mean: f64,
    /// Share of pixels with OKLab chroma past 0.05.
    pub colourful: f64,
    pub lightness_mean: f64,
    pub lightness_sd: f64,
    /// The mean OKLab lightness step between a pixel and its right and lower neighbours:
    /// how crisp (or how busy) the picture reads. A detail composite should not read
    /// under its base.
    pub sharpness: f64,
    /// Share of pixels whose lightness steps under `FLAT` to both neighbours: how
    /// much of the picture is smooth ground.
    pub flat: f64,
}

/// A lightness step under this is smooth ground (`Reading::flat`).
const FLAT: f64 = 0.004;

fn read(pixels: &[u8], width: usize) -> Reading {
    let labs: Vec<[f64; 3]> = pixels
        .chunks_exact(3)
        .step_by(3)
        .map(|p| colormap::srgb8_to_oklab([p[0], p[1], p[2]]))
        .collect();
    let n = labs.len().max(1) as f64;
    let chroma: Vec<f64> = labs.iter().map(|l| l[1].hypot(l[2])).collect();
    let mean_l = labs.iter().map(|l| l[0]).sum::<f64>() / n;
    let var_l = labs.iter().map(|l| (l[0] - mean_l).powi(2)).sum::<f64>() / n;
    // Every pixel's lightness for the steps (the colour stats above read every third).
    let lights: Vec<f64> = pixels
        .chunks_exact(3)
        .map(|p| colormap::srgb8_to_oklab([p[0], p[1], p[2]])[0])
        .collect();
    let height = lights.len() / width.max(1);
    let (mut steps, mut flat, mut counted) = (0.0, 0usize, 0usize);
    for y in 0..height.saturating_sub(1) {
        for x in 0..width.saturating_sub(1) {
            let i = y * width + x;
            let right = (lights[i + 1] - lights[i]).abs();
            let below = (lights[i + width] - lights[i]).abs();
            steps += right + below;
            flat += usize::from(right < FLAT && below < FLAT);
            counted += 1;
        }
    }
    let counted_f = counted.max(1) as f64;
    Reading {
        chroma_mean: chroma.iter().sum::<f64>() / n,
        colourful: chroma.iter().filter(|c| **c > 0.05).count() as f64 / n,
        lightness_mean: mean_l,
        lightness_sd: var_l.sqrt(),
        sharpness: steps / 2.0 / counted_f,
        flat: flat as f64 / counted_f,
    }
}

/// Share of pixels any of whose channels differ from `under`'s by more than two steps.
fn changed(pixels: &[u8], under: &[u8]) -> f64 {
    let differ = pixels
        .chunks_exact(3)
        .zip(under.chunks_exact(3))
        .filter(|(a, b)| a.iter().zip(*b).any(|(p, q)| p.abs_diff(*q) > 2))
        .count();
    differ as f64 / (pixels.len() / 3).max(1) as f64
}

/// One output written.
#[derive(Serialize)]
pub struct Written {
    pub output: String,
    pub mode: Mode,
    pub operator: Operator,
    pub reading: Reading,
    /// A detail composite's share of pixels that differ from its base (more than two
    /// sRGB steps in any channel).
    #[serde(skip_serializing_if = "Option::is_none")]
    pub changed: Option<f64>,
}

/// What `variants` did.
#[derive(Serialize)]
pub struct Report {
    pub schema: u32,
    /// Per variant: the share of samples that never escaped.
    pub interior_fraction: Vec<f64>,
    /// Per neighbouring pair: the share of samples whose escape band differs (the
    /// joint smooth rank cut into sixteen bands, inside its own band).
    pub neighbour_change: Vec<f64>,
    /// With a `base`: per variant, the share of samples whose escape band differs from
    /// the base's (the base's own smooth rank cut into sixteen bands, applied to each).
    #[serde(skip_serializing_if = "Option::is_none")]
    pub base_change: Option<Vec<f64>>,
    pub outputs: Vec<Written>,
    /// Per probed point: its smooth count, or `None` inside.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub probe: Option<Vec<Option<f64>>>,
    pub seconds: f64,
}

/// The share of samples whose band differs between each neighbouring pair.
pub fn neighbour_change(drawn: &Drawn) -> Vec<f64> {
    let tone = tones(drawn, Mode::Smooth, 1.0);
    let band = |t: f32| {
        if t.is_nan() {
            -1
        } else {
            (t * CHANGE_BANDS).floor().min(CHANGE_BANDS - 1.0) as i32
        }
    };
    tone.windows(2)
        .map(|pair| {
            let differ = pair[0]
                .par_iter()
                .zip(pair[1].par_iter())
                .filter(|(a, b)| band(**a) != band(**b))
                .count();
            differ as f64 / pair[0].len().max(1) as f64
        })
        .collect()
}

/// Per variant, the share of samples whose band (the base's own rank, cut into sixteen)
/// differs from the base's. The base's own entry is zero. A band is hundreds of `f32`
/// steps wide, so it is read in `f32`.
pub fn base_change(drawn: &Drawn, base: usize) -> Vec<f64> {
    let mu: Vec<f32> = drawn.samples[base].iter().map(|s| s.mu as f32).collect();
    let ranks = Ranks::of(std::iter::once(mu.as_slice()));
    let band = |m: f32| {
        if m.is_nan() {
            -1
        } else {
            (ranks.rank(m) * CHANGE_BANDS)
                .floor()
                .min(CHANGE_BANDS - 1.0) as i32
        }
    };
    let at: Vec<i32> = mu.par_iter().map(|m| band(*m)).collect();
    drawn
        .samples
        .iter()
        .map(|v| {
            let differ = v
                .par_iter()
                .zip(at.par_iter())
                .filter(|(s, b)| band(s.mu as f32) != **b)
                .count();
            differ as f64 / v.len().max(1) as f64
        })
        .collect()
}

/// Run a spec: probe, draw, measure, and write each output.
pub fn run(spec: &Spec) -> Result<Report, String> {
    let started = std::time::Instant::now();
    let probe = spec.probe.as_ref().map(|p| {
        p.points
            .par_iter()
            .map(|point| {
                let s = iterate(&p.recurrence, *point, p.maxiter, spec.stripe_density, 1e-24);
                s.mu.is_finite().then_some(s.mu)
            })
            .collect()
    });
    let (mut interior_fraction, mut change, mut outputs) = (vec![], vec![], vec![]);
    let mut against_base = None;
    if let Some(frame) = &spec.frame {
        if spec.variants.is_empty() {
            return Err("variants: a frame with no variants draws nothing".into());
        }
        if let Some(b) = spec.base
            && b >= spec.variants.len()
        {
            return Err(format!(
                "variants: base {b} is past the {} variants",
                spec.variants.len()
            ));
        }
        let drawn = draw(frame, &spec.variants, spec.stripe_density);
        interior_fraction = drawn
            .samples
            .iter()
            .map(|v| v.iter().filter(|s| s.mu.is_nan()).count() as f64 / v.len().max(1) as f64)
            .collect();
        change = neighbour_change(&drawn);
        against_base = spec.base.map(|b| base_change(&drawn, b));
        let [ow, oh] = frame.resolution;
        let finish = |linear: &[[f64; 3]]| {
            resample::downsample(
                linear,
                drawn.width,
                drawn.height,
                ow as usize,
                oh as usize,
                drawn.supersample,
            )
        };
        let base_tone = spec.base.map(|b| detail::base_tone(&drawn, b));
        // The base painted once per (palette, cycles' bits), linear light and pixels:
        // every layer over it reads the same one.
        type Painted = (String, u64, Vec<[f64; 3]>, Vec<u8>);
        let mut bases: Vec<Painted> = vec![];
        for out in &spec.outputs {
            let on_base = out.operator == Operator::Base || out.operator.is_detail();
            if !out.over.is_empty() && !out.operator.is_detail() {
                return Err(format!(
                    "variants: `over` lies on a detail layer, not on {:?}",
                    out.operator
                ));
            }
            let needs_map = on_base
                || matches!(
                    out.operator,
                    Operator::Interior | Operator::Exposure | Operator::ExposureEdges
                );
            let map = match (&out.colormap, needs_map) {
                (Some(name), _) => Some(Colormap::load(&spec.colormap_dir, name)?),
                (None, true) => {
                    return Err(format!("variants: {:?} needs a colormap", out.operator));
                }
                (None, false) => None,
            };
            let (pixels, changed_share) = if on_base {
                let (Some(b), Some(tone_b), Some(map)) = (spec.base, &base_tone, &map) else {
                    return Err(format!("variants: {:?} needs a base", out.operator));
                };
                let key = (map.name().to_string(), out.base_cycles.to_bits());
                let at = match bases.iter().position(|e| (&e.0, e.1) == (&key.0, key.1)) {
                    Some(at) => at,
                    None => {
                        let linear = detail::paint_base(tone_b, out.base_cycles, map);
                        let pixels = finish(&linear);
                        bases.push((key.0, key.1, linear, pixels));
                        bases.len() - 1
                    }
                };
                if out.operator == Operator::Base {
                    (bases[at].3.clone(), None)
                } else {
                    let tone = tones(&drawn, out.mode, out.line);
                    let layer = detail::layer(&drawn, &tone, b, out)?;
                    let grid = (drawn.width, drawn.supersample as usize);
                    let mut linear =
                        detail::composite(&bases[at].2, tone_b, &layer, out, map, grid);
                    for extra in &out.over {
                        let next = extra.as_output(out);
                        if !next.operator.is_detail() {
                            return Err(format!(
                                "variants: {:?} cannot lie over a picture",
                                next.operator
                            ));
                        }
                        let tone = tones(&drawn, next.mode, next.line);
                        let layer = detail::layer(&drawn, &tone, b, &next)?;
                        linear = detail::composite(&linear, tone_b, &layer, &next, map, grid);
                    }
                    let pixels = finish(&linear);
                    let share = changed(&pixels, &bases[at].3);
                    (pixels, Some(share))
                }
            } else {
                (finish(&paint(&drawn, out, map.as_ref())), None)
            };
            resample::write_image(&out.output, &pixels, ow, oh)?;
            outputs.push(Written {
                output: out.output.display().to_string(),
                mode: out.mode,
                operator: out.operator,
                reading: read(&pixels, ow as usize),
                changed: changed_share,
            });
        }
    }
    Ok(Report {
        schema: SCHEMA,
        interior_fraction,
        neighbour_change: change,
        base_change: against_base,
        outputs,
        probe,
        seconds: started.elapsed().as_secs_f64(),
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn mandelbrot(degree: f64) -> Recurrence {
        Recurrence {
            plane: Plane::Parameter,
            c: [0.0, 0.0],
            z0: [0.0, 0.0],
            degree,
            cubic: [0.0, 0.0],
            memory: [0.0, 0.0],
        }
    }

    #[test]
    fn the_origin_stays_and_one_escapes() {
        let r = mandelbrot(2.0);
        assert!(iterate(&r, [0.0, 0.0], 500, 5.0, CYCLE).mu.is_nan());
        assert!(iterate(&r, [-1.0, 0.0], 500, 5.0, CYCLE).mu.is_nan());
        let s = iterate(&r, [1.0, 0.0], 500, 5.0, CYCLE);
        assert!(s.mu.is_finite() && s.de > 0.0);
    }

    #[test]
    fn a_real_degree_at_an_integer_is_the_integer() {
        // Outside the set, near it: a count to compare, not a NaN.
        let point = [0.45, 0.3];
        let a = iterate(&mandelbrot(2.0), point, 500, 5.0, CYCLE);
        assert!(a.mu.is_finite());
        let b = iterate(&mandelbrot(2.0 + 1e-13), point, 500, 5.0, CYCLE);
        let mut real = mandelbrot(2.0);
        real.degree = 2.0000001;
        let c = iterate(&real, point, 500, 5.0, CYCLE);
        // The principal branch a hair off the integer matches the multiplied power to
        // rounding (the count is `f64`, so the two paths' last bits show).
        assert!((a.mu - b.mu).abs() < 1e-9, "{} {}", a.mu, b.mu);
        assert!((a.mu - c.mu).abs() < 1e-3, "{} {}", a.mu, c.mu);
    }

    #[test]
    fn identical_variants_agree_and_disperse_to_grey() {
        let frame = Frame {
            center: [-0.5, 0.0],
            width: 3.0,
            resolution: [24, 16],
            supersample: 1,
            maxiter: 200,
        };
        let variants = vec![mandelbrot(2.0); 3];
        let drawn = draw(&frame, &variants, 5.0);
        assert!(neighbour_change(&drawn).iter().all(|c| *c == 0.0));
        let out = Output {
            mode: Mode::Smooth,
            operator: Operator::Dispersion,
            colormap: None,
            cycles: 6.0,
            gain: 1.0,
            lowest: false,
            line: 1.0,
            ink: Ink::Darken,
            ink_colour: [1.0; 3],
            strength: 1.0,
            base_cycles: 1.0,
            calm: 1.0,
            over: vec![],
            output: PathBuf::new(),
        };
        for [r, g, b] in paint(&drawn, &out, None) {
            assert!((r - g).abs() < 1e-9 && (g - b).abs() < 1e-9);
        }
    }

    #[test]
    fn a_nudge_changes_some_samples() {
        let frame = Frame {
            center: [-0.75, 0.1],
            width: 0.2,
            resolution: [32, 20],
            supersample: 1,
            maxiter: 500,
        };
        let mut moved = mandelbrot(2.0);
        moved.z0 = [0.02, 0.0];
        let drawn = draw(&frame, &[mandelbrot(2.0), moved], 5.0);
        let change = neighbour_change(&drawn)[0];
        assert!(change > 0.0 && change < 1.0, "{change}");
    }

    #[test]
    fn the_cycle_check_tightens_only_on_a_fine_frame() {
        assert_eq!(cycle_for(1e-3), CYCLE);
        assert!(cycle_for(2e-9) < 1e-23);
    }

    #[test]
    fn ranks_are_monotone_and_bounded() {
        let values: Vec<f32> = (0..1000).map(|i| (i as f32).sqrt()).collect();
        let ranks = Ranks::of(std::iter::once(values.as_slice()));
        assert_eq!(ranks.rank(-1.0), 0.0);
        assert_eq!(ranks.rank(1e9), 1.0);
        assert!(ranks.rank(10.0) < ranks.rank(20.0));
    }
}
