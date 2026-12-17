//! Ghosts: a Julia base with copies of itself at nearby `c` drawn into its empty
//! background, behind it (an experiment, `ghost_variants.py`).
//!
//! The base is a render spec, drawn exactly as `render` draws it (a field coloring, no
//! style), so where it has structure its pixels are the render's bit for bit. A ghost is
//! the same Julia at another `c`, iterated over the same frame and shaded through the
//! **base's** palette stretch (the base's [`Spend`]), so its ground is the base's ground
//! and only its structure differs. Then:
//!
//! ```text
//! detail   how far a sample's colour sits from the base's flat ground (OKLab), eased
//!          from `near` to `far`; the interior counts as full detail
//! core     the base's samples whose detail passes `core`, or `speck` where textured:
//!          its structure
//! mask     the core grown by `halo` and feathered by `feather` (frame widths), with
//!          the base's own soft detail kept: where the base stays opaque
//! ```
//!
//! A ghost shows only through `1 - mask`, weighted by its own detail, so it never
//! touches the base's structure and the base is never averaged. A ghost's own detail
//! is measured off its own ground and kept only where it is textured, so its
//! plateaus never draw as flat patches. **Search** scores
//! candidate `c`s on a small frame: the ghost detail landing in the empty ground
//! (`fill_area`), less what lands under the base's core (`hidden_area`), in its halo
//! (`collide_area`) and past `likeness` times the base's own detail (`excess_area`:
//! a ghost much denser than its base is another picture, not a ghost); then picks a
//! few greedily, each by the empty ground it adds to those already picked. **Outputs** stack chosen ghosts behind the base, the first
//! nearest, each next one's opacity falling by `falloff`, in one of four styles:
//!
//! ```text
//! dim     the ghost's colour pulled toward the ground and desaturated: depth
//! edges   the ghost's boundary alone, from its distance estimate: fine line art
//! glow    the ghost's step off the ground blurred (the nearby detail's mean step
//!         times the square root of its density, so sparse dust still glows) and
//!         added, softly clipped: a light behind a set on a dark ground, a shadow
//!         on a light one
//! phase   the ghost shaded through the same palette at a shifted phase, its
//!         lightness step off the ground shortened
//! ```
//!
//! Nothing here is a mode or a style: it reads no catalog and none reads it.

use std::path::PathBuf;

use num_complex::Complex;
use rayon::prelude::*;
use serde::{Deserialize, Serialize};

use crate::coloring::{self, Coloring, Palette, Spend, Transform};
use crate::colormap::{self, Colormap};
use crate::family::Family;
use crate::field::{self, FieldSpec};
use crate::resample;
use crate::spec::{Pair, RenderSpec, Resolved};
use crate::viewport::Viewport;

/// The report's schema.
pub const SCHEMA: u32 = 1;
/// A lightness step under this, to both neighbours, is flat ground.
const FLAT: f64 = 0.004;
/// A lightness step to a neighbouring sample past this is texture (`textured`).
const GRAIN: f64 = 0.02;
/// How far texture reaches, in frame widths: a speck's own pixels and a little round.
const TEXTURE: f64 = 0.002;
/// The most `glow` moves a linear channel, approached softly: past it a dense ghost
/// burnt a light ground to black (the pilot's pink base).
const GLOW_CLIP: f64 = 0.3;
/// A mask past this is the base's, whole: no ghost shows there at all.
const OPAQUE: f32 = 0.999;

/// How a ghost is drawn behind the base.
#[derive(Clone, Copy, Debug, Deserialize, Serialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum Style {
    Dim,
    Edges,
    Glow,
    Phase,
}

impl Style {
    /// The nearest ghost's opacity when an output gives none.
    fn opacity(self) -> f64 {
        match self {
            Style::Dim => 0.9,
            Style::Edges => 0.85,
            Style::Glow => 0.8,
            Style::Phase => 0.7,
        }
    }
}

/// Where the base is opaque: what counts as its detail, and how far it reaches.
#[derive(Clone, Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Mask {
    /// OKLab distance from the ground where detail starts.
    #[serde(default = "near")]
    pub near: f64,
    /// Where it is full.
    #[serde(default = "far")]
    pub far: f64,
    /// The detail a base sample needs to be its structure (`core`).
    #[serde(default = "core")]
    pub core: f64,
    /// The detail a textured base sample (a lightness step past [`GRAIN`] to a
    /// neighbour) needs to be structure too: a faint speck is opaque and grows its own
    /// halo, where under `core` alone it was only partly masked and a ghost showed
    /// through it. Untextured, a gentle gradient in the ground stays ground: at a
    /// `core` this low, three bases' ghosts were cut off along their grounds' arcs.
    #[serde(default = "speck")]
    pub speck: f64,
    /// How far the core grows, in frame widths.
    #[serde(default = "halo")]
    pub halo: f64,
    /// How wide the grown edge is softened, in frame widths.
    #[serde(default = "feather")]
    pub feather: f64,
}

fn near() -> f64 {
    0.03
}
fn far() -> f64 {
    0.12
}
fn core() -> f64 {
    0.35
}
fn speck() -> f64 {
    0.1
}
fn halo() -> f64 {
    0.004
}
fn feather() -> f64 {
    0.003
}

impl Default for Mask {
    fn default() -> Mask {
        Mask {
            near: near(),
            far: far(),
            core: core(),
            speck: speck(),
            halo: halo(),
            feather: feather(),
        }
    }
}

/// Candidate `c`s to score on the spec's frame, and how many to pick.
#[derive(Clone, Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Search {
    pub candidates: Vec<Pair>,
    #[serde(default = "three")]
    pub pick: usize,
    /// What a share of the frame of ghost detail under the base's core costs.
    #[serde(default = "half")]
    pub hidden_weight: f64,
    /// What a share of the frame of ghost detail in the base's halo costs.
    #[serde(default = "unit")]
    pub collide_weight: f64,
    /// What a share of the frame of ghost detail past `likeness` times the base's
    /// own costs: far enough off, a `c` draws a denser Julia that fills the ground
    /// wall to wall and stops reading as a ghost of the base (the seed's pilot).
    #[serde(default = "unit")]
    pub excess_weight: f64,
    #[serde(default = "likeness")]
    pub likeness: f64,
    /// How far apart two picks' `c` must be, in frame widths: without it the
    /// picks bunched one direction (a dark-red base's three at 22-30 degrees and
    /// 0.11-0.17 widths), so a stack of them read as one ghost thickened.
    #[serde(default = "separation")]
    pub separation: f64,
}

fn separation() -> f64 {
    0.1
}

fn likeness() -> f64 {
    1.5
}

fn three() -> usize {
    3
}
fn half() -> f64 {
    0.5
}
fn unit() -> f64 {
    1.0
}

/// One picture: chosen ghosts behind the base in one style.
#[derive(Clone, Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Output {
    pub style: Style,
    /// Indices into the spec's `ghosts`, nearest first.
    pub ghosts: Vec<usize>,
    /// The nearest ghost's opacity (the style's own when absent).
    #[serde(default)]
    pub opacity: Option<f64>,
    /// Each ghost further back keeps this share of the one in front's opacity.
    #[serde(default = "falloff")]
    pub falloff: f64,
    /// `phase`: turns the palette is shifted by.
    #[serde(default = "shift")]
    pub phase_shift: f64,
    /// `phase`: the share of its lightness step off the ground a ghost keeps: at
    /// full lightness a shifted palette's light end out-shone a dark base (the
    /// pilot's blue dust on black), so the ghost read in front, not behind.
    #[serde(default = "keep")]
    pub keep: f64,
    /// `dim`: the share of its lightness step off the ground a ghost keeps.
    #[serde(default = "dim")]
    pub dim: f64,
    /// `dim`: the share of its chroma a ghost keeps.
    #[serde(default = "chroma")]
    pub chroma: f64,
    /// `edges`: the line's half-width, in output pixels.
    #[serde(default = "line")]
    pub line: f64,
    /// `edges`: how far out from the ghost its line runs, in output pixels. On the
    /// boundary itself (`0`) a dusty Julia's specks sit closer than a pixel and the
    /// lines fill whole clusters; a few pixels out they trace the clusters' outline.
    #[serde(default = "offset")]
    pub offset: f64,
    /// `glow`: the blur's reach, in frame widths.
    #[serde(default = "glow")]
    pub glow: f64,
    /// `glow`: a brightness gain on the added light.
    #[serde(default = "unit")]
    pub gain: f64,
    /// Not reported back: a record keeps its picture's name, never a path.
    #[serde(skip_serializing)]
    pub output: PathBuf,
}

fn falloff() -> f64 {
    0.6
}
fn shift() -> f64 {
    0.5
}
fn keep() -> f64 {
    0.7
}
fn dim() -> f64 {
    0.55
}
fn chroma() -> f64 {
    0.35
}
fn line() -> f64 {
    0.6
}
fn offset() -> f64 {
    2.5
}
fn glow() -> f64 {
    0.006
}

/// What `ghosts` reads.
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Spec {
    /// The base, as `render` reads it; its `output` is written only with `write_base`.
    pub base: RenderSpec,
    #[serde(default)]
    pub write_base: bool,
    /// The ghosts' `c`, as decimal strings.
    #[serde(default)]
    pub ghosts: Vec<Pair>,
    #[serde(default)]
    pub mask: Mask,
    #[serde(default)]
    pub search: Option<Search>,
    #[serde(default)]
    pub outputs: Vec<Output>,
}

/// The base's shares of its own frame: how much ground a ghost has.
#[derive(Serialize)]
pub struct BaseReading {
    /// Mean `1 - mask`: the ground a ghost may show through.
    pub empty: f64,
    /// Share of samples in the core.
    pub core: f64,
    /// Mean detail over the frame.
    pub detail: f64,
    /// Share of samples whose detail is neither ground nor structure (past a tenth,
    /// under nine tenths): how soft the base's falloff is.
    pub soft: f64,
    /// The ground's colour, OKLab.
    pub ground: [f64; 3],
    pub interior_fraction: f64,
}

/// One candidate's score.
#[derive(Serialize)]
pub struct Scored {
    pub c: Pair,
    /// Ghost detail in the empty ground, as a share of that ground.
    pub fill: f64,
    /// The same, as a share of the frame.
    pub fill_area: f64,
    pub hidden_area: f64,
    pub collide_area: f64,
    /// Ghost detail past `likeness` times the base's, as a share of the frame.
    pub excess_area: f64,
    /// Mean ghost detail over the frame.
    pub coverage: f64,
    pub score: f64,
}

/// One greedy pick.
#[derive(Serialize)]
pub struct Pick {
    pub index: usize,
    /// The ground it adds to the picks before it, less its own costs.
    pub marginal: f64,
    /// The ground every pick so far covers, as a share of that ground.
    pub union_fill: f64,
}

/// One picture written.
#[derive(Serialize)]
pub struct Written {
    pub output: String,
    pub style: Style,
    pub ghosts: Vec<usize>,
    /// Share of pixels differing from the plain base by more than two sRGB steps.
    pub changed: f64,
    /// Share of the base's empty ground a ghost strikes (alpha past a twentieth).
    pub struck: f64,
    /// The output as drawn, every default and the style's opacity filled in, so a
    /// record keeps the whole join.
    pub settings: Output,
}

/// What `ghosts` did.
#[derive(Serialize)]
pub struct Report {
    pub schema: u32,
    pub base: BaseReading,
    /// The mask as applied, every default filled in.
    pub mask: Mask,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub candidates: Option<Vec<Scored>>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub picks: Option<Vec<Pick>>,
    pub outputs: Vec<Written>,
    pub seconds: f64,
}

/// The base, drawn, measured and masked.
struct Base {
    view: Viewport,
    linear: Vec<[f64; 3]>,
    detail: Vec<f32>,
    core: Vec<f32>,
    mask: Vec<f32>,
    ground: [f64; 3],
    spend: Spend,
    interior_fraction: f64,
}

/// What a resolved base is iterated and coloured through.
struct Recipe<'a> {
    field: FieldSpec,
    transform: Transform,
    palette: &'a Palette,
    colormap: &'a Colormap,
}

fn julia(family: &Family) -> Result<u32, String> {
    match family {
        Family::Julia { degree, .. } => Ok(*degree),
        other => Err(format!("ghosts: the base is a {other:?}, not a Julia set")),
    }
}

fn parse_c(c: &Pair) -> Result<Complex<f64>, String> {
    let part = |s: &str| {
        s.parse::<f64>()
            .ok()
            .filter(|v| v.is_finite())
            .ok_or_else(|| format!("ghosts: `{s}` is not a number"))
    };
    Ok(Complex::new(part(&c[0])?, part(&c[1])?))
}

/// One Julia's samples: the field's values, the distance estimate when asked for, and
/// the interior fraction.
type Sampled = (Vec<f32>, Option<Vec<f32>>, f64);

/// Sample a Julia at `c` over the frame: the recipe's field, and the distance estimate
/// when `distance` is asked for.
fn sample(
    resolved: &Resolved,
    recipe: &Recipe,
    c: Complex<f64>,
    distance: bool,
) -> Result<Sampled, String> {
    let family = Family::Julia {
        degree: julia(&resolved.family)?,
        c,
    };
    let mut fields = vec![recipe.field];
    if distance {
        fields.push(FieldSpec::De { scale: 1.0 });
    }
    let mut sampled = field::sample(&resolved.view, &family, resolved.maxiter, &fields);
    let de = distance.then(|| sampled.fields.pop().expect("asked for").values);
    let values = sampled.fields.swap_remove(0).values;
    Ok((values, de, sampled.interior_fraction))
}

/// Shade samples through a recipe, on a stretch measured elsewhere.
fn shade(values: &[f32], spend: &Spend, recipe: &Recipe, palette: &Palette) -> Vec<[f64; 3]> {
    coloring::toned(
        coloring::shade_samples(values, spend, recipe.transform, palette, recipe.colormap),
        palette,
    )
}

fn labs(linear: &[[f64; 3]]) -> Vec<[f64; 3]> {
    linear
        .par_iter()
        .map(|c| colormap::linear_srgb_to_oklab(c.map(|v| v.max(0.0))))
        .collect()
}

/// The flat ground's colour: the per-channel median of samples whose lightness steps
/// under [`FLAT`] to both neighbours (of every sample when too few are flat).
fn ground(lab: &[[f64; 3]], w: usize, h: usize) -> [f64; 3] {
    let flat: Vec<usize> = (0..w * h)
        .filter(|&i| {
            let (x, y) = (i % w, i / w);
            x + 1 < w
                && y + 1 < h
                && (lab[i + 1][0] - lab[i][0]).abs() < FLAT
                && (lab[i + w][0] - lab[i][0]).abs() < FLAT
        })
        .collect();
    let chosen: Vec<usize> = if flat.len() * 100 >= w * h {
        flat
    } else {
        (0..w * h).collect()
    };
    let stride = (chosen.len() / (1 << 20)).max(1);
    [0, 1, 2].map(|k| {
        let mut values: Vec<f64> = chosen.iter().step_by(stride).map(|&i| lab[i][k]).collect();
        values.sort_unstable_by(f64::total_cmp);
        values.get(values.len() / 2).copied().unwrap_or(0.0)
    })
}

fn smoothstep(lo: f64, hi: f64, x: f64) -> f64 {
    let t = ((x - lo) / (hi - lo).max(1e-9)).clamp(0.0, 1.0);
    t * t * (3.0 - 2.0 * t)
}

/// Each sample's detail: its OKLab distance from the ground, eased; inside is full.
fn detail(lab: &[[f64; 3]], values: &[f32], ground: [f64; 3], mask: &Mask) -> Vec<f32> {
    lab.par_iter()
        .zip(values.par_iter())
        .map(|(l, v)| {
            if !v.is_finite() {
                return 1.0;
            }
            let d = ((l[0] - ground[0]).powi(2)
                + (l[1] - ground[1]).powi(2)
                + (l[2] - ground[2]).powi(2))
            .sqrt();
            smoothstep(mask.near, mask.far, d) as f32
        })
        .collect()
}

/// One pass of a separable filter along rows (`along_rows`) or columns.
fn pass(
    data: &[f32],
    w: usize,
    h: usize,
    along_rows: bool,
    f: impl Fn(&[f32]) -> Vec<f32> + Sync,
) -> Vec<f32> {
    if along_rows {
        data.par_chunks(w).flat_map_iter(&f).collect()
    } else {
        let columns: Vec<Vec<f32>> = (0..w)
            .into_par_iter()
            .map(|x| f(&(0..h).map(|y| data[y * w + x]).collect::<Vec<f32>>()))
            .collect();
        (0..w * h).map(|i| columns[i % w][i / w]).collect()
    }
}

/// A line's running maximum over `±r`.
fn max_line(line: &[f32], r: usize) -> Vec<f32> {
    let n = line.len();
    (0..n)
        .map(|i| {
            line[i.saturating_sub(r)..(i + r + 1).min(n)]
                .iter()
                .fold(0.0_f32, |a, b| a.max(*b))
        })
        .collect()
}

/// A line's running mean over `±r`, the window clipped at the ends.
fn mean_line(line: &[f32], r: usize) -> Vec<f32> {
    let n = line.len();
    let mut prefix = vec![0.0_f64; n + 1];
    for i in 0..n {
        prefix[i + 1] = prefix[i] + line[i] as f64;
    }
    (0..n)
        .map(|i| {
            let (a, b) = (i.saturating_sub(r), (i + r + 1).min(n));
            ((prefix[b] - prefix[a]) / (b - a) as f64) as f32
        })
        .collect()
}

/// Where a picture is textured: a lightness step past [`GRAIN`] to a neighbour,
/// grown by `r` and softened. A ghost's plateaus (a level of its count off its
/// ground, or a soft halo) are not its structure: drawn, they read as flat
/// patches of colour, not a ghost (the pilot's dark-red base under `phase`).
fn textured(lab: &[[f64; 3]], w: usize, h: usize, r: usize) -> Vec<f32> {
    let raw: Vec<f32> = (0..w * h)
        .into_par_iter()
        .map(|i| {
            let (x, y) = (i % w, i / w);
            let l = lab[i][0];
            let step = |j: usize| (lab[j][0] - l).abs();
            let mut most = 0.0_f64;
            if x + 1 < w {
                most = most.max(step(i + 1));
            }
            if y + 1 < h {
                most = most.max(step(i + w));
            }
            if most > GRAIN { 1.0 } else { 0.0 }
        })
        .collect();
    blur(&dilate(&raw, w, h, r), w, h, r.div_ceil(2))
}

fn dilate(data: &[f32], w: usize, h: usize, r: usize) -> Vec<f32> {
    if r == 0 {
        return data.to_vec();
    }
    let rows = pass(data, w, h, true, |l| max_line(l, r));
    pass(&rows, w, h, false, |l| max_line(l, r))
}

/// Two box passes each way: a tent of reach `2r`, close enough to a Gaussian here.
fn blur(data: &[f32], w: usize, h: usize, r: usize) -> Vec<f32> {
    if r == 0 {
        return data.to_vec();
    }
    let mut out = data.to_vec();
    for _ in 0..2 {
        out = pass(&out, w, h, true, |l| mean_line(l, r));
        out = pass(&out, w, h, false, |l| mean_line(l, r));
    }
    out
}

/// Frame widths as samples across the frame.
fn reach(view: &Viewport, widths: f64) -> usize {
    (widths * view.sample_width() as f64).round().max(0.0) as usize
}

/// A ghost's detail: off its own ground, and textured.
fn ghost_detail(
    lab: &[[f64; 3]],
    values: &[f32],
    w: usize,
    h: usize,
    view: &Viewport,
    mask: &Mask,
) -> Vec<f32> {
    let off = detail(lab, values, ground(lab, w, h), mask);
    let texture = textured(lab, w, h, reach(view, TEXTURE));
    off.iter().zip(&texture).map(|(d, t)| d * t).collect()
}

/// The base's structure: detail past `core`, or past `speck` where textured.
fn structure(detail: &[f32], grain: &[f32], mask: &Mask) -> Vec<f32> {
    detail
        .iter()
        .zip(grain)
        .map(|(d, g)| {
            let d = *d as f64;
            if d >= mask.core || (d >= mask.speck && *g > 0.0) {
                1.0
            } else {
                0.0
            }
        })
        .collect()
}

fn draw_base(resolved: &Resolved, recipe: &Recipe, mask: &Mask) -> Result<Base, String> {
    let view = resolved.view;
    let (w, h) = (view.sample_width() as usize, view.sample_height() as usize);
    let sampled = field::sample(&view, &resolved.family, resolved.maxiter, &[recipe.field]);
    let base_field = &sampled.fields[0];
    // `coloring::paint` for a field coloring, split so the stretch can be kept.
    let spend = Spend::of(base_field, recipe.palette);
    let linear = shade(&base_field.values, &spend, recipe, recipe.palette);
    let lab = labs(&linear);
    let ground = ground(&lab, w, h);
    let detail = detail(&lab, &base_field.values, ground, mask);
    let core = structure(&detail, &textured(&lab, w, h, 0), mask);
    let grown = dilate(&core, w, h, reach(&view, mask.halo));
    let soft = blur(&grown, w, h, reach(&view, mask.feather).div_ceil(2));
    let mask: Vec<f32> = soft
        .iter()
        .zip(&detail)
        .zip(&core)
        .map(|((m, d), c)| {
            let m = m.max(*d).max(*c);
            if m >= OPAQUE { 1.0 } else { m }
        })
        .collect();
    Ok(Base {
        view,
        linear,
        detail,
        core,
        mask,
        ground,
        spend,
        interior_fraction: sampled.interior_fraction,
    })
}

fn mean(values: impl Iterator<Item = f64>, n: usize) -> f64 {
    values.sum::<f64>() / n.max(1) as f64
}

/// Score each candidate on the base's frame, then pick greedily.
fn search(
    resolved: &Resolved,
    recipe: &Recipe,
    base: &Base,
    search: &Search,
    mask: &Mask,
) -> Result<(Vec<Scored>, Vec<Pick>), String> {
    let n = base.mask.len();
    let empty: Vec<f32> = base.mask.iter().map(|m| 1.0 - m).collect();
    let ring: Vec<f32> = base
        .mask
        .iter()
        .zip(&base.core)
        .map(|(m, c)| (m - c).max(0.0))
        .collect();
    let ground_total: f64 = empty.iter().map(|e| *e as f64).sum::<f64>().max(1e-9);
    let allowed = search.likeness * mean(base.detail.iter().map(|d| *d as f64), n);
    let cost = |s: &Scored| {
        search.hidden_weight * s.hidden_area
            + search.collide_weight * s.collide_area
            + search.excess_weight * s.excess_area
    };
    let mut details = Vec::with_capacity(search.candidates.len());
    let mut scored = Vec::with_capacity(search.candidates.len());
    for c in &search.candidates {
        let (values, _, _) = sample(resolved, recipe, parse_c(c)?, false)?;
        let linear = shade(&values, &base.spend, recipe, recipe.palette);
        let lab = labs(&linear);
        let (w, h) = (
            base.view.sample_width() as usize,
            base.view.sample_height() as usize,
        );
        let d = ghost_detail(&lab, &values, w, h, &base.view, mask);
        let fill_sum: f64 = d.iter().zip(&empty).map(|(a, b)| (a * b) as f64).sum();
        let hidden_area = mean(d.iter().zip(&base.core).map(|(a, b)| (a * b) as f64), n);
        let collide_area = mean(d.iter().zip(&ring).map(|(a, b)| (a * b) as f64), n);
        let fill_area = fill_sum / n as f64;
        let coverage = mean(d.iter().map(|v| *v as f64), n);
        let mut s = Scored {
            c: c.clone(),
            fill: fill_sum / ground_total,
            fill_area,
            hidden_area,
            collide_area,
            excess_area: (coverage - allowed).max(0.0),
            coverage,
            score: 0.0,
        };
        s.score = fill_area - cost(&s);
        scored.push(s);
        details.push(d);
    }
    let cs: Vec<Complex<f64>> = search
        .candidates
        .iter()
        .map(parse_c)
        .collect::<Result<_, String>>()?;
    let apart = search.separation * base.view.width;
    let mut union = vec![0.0_f32; n];
    let mut picks: Vec<Pick> = vec![];
    for _ in 0..search.pick.min(details.len()) {
        let mut best: Option<(usize, f64)> = None;
        for (k, d) in details.iter().enumerate() {
            if picks
                .iter()
                .any(|p| p.index == k || (cs[p.index] - cs[k]).norm() < apart)
            {
                continue;
            }
            let added: f64 = d
                .par_iter()
                .zip(union.par_iter())
                .zip(empty.par_iter())
                .map(|((a, u), e)| ((a.max(*u) - u) * e) as f64)
                .sum();
            let marginal = added / n as f64 - cost(&scored[k]);
            if best.is_none_or(|(_, b)| marginal > b) {
                best = Some((k, marginal));
            }
        }
        let Some((index, marginal)) = best else { break };
        for (u, a) in union.iter_mut().zip(&details[index]) {
            *u = u.max(*a);
        }
        let covered: f64 = union.iter().zip(&empty).map(|(u, e)| (u * e) as f64).sum();
        picks.push(Pick {
            index,
            marginal,
            union_fill: covered / ground_total,
        });
    }
    Ok((scored, picks))
}

/// One ghost drawn over the frame: its colour at the base's phase, its detail, and
/// what the styles asked of it.
struct Ghost {
    values: Vec<f32>,
    linear: Vec<[f64; 3]>,
    lab: Vec<[f64; 3]>,
    detail: Vec<f32>,
    de: Option<Vec<f32>>,
}

/// The base's highlight, OKLab: the mean of its brightest tenth of structure, a
/// little darker, for the `edges` lines.
fn highlight(base: &Base) -> [f64; 3] {
    let lab = labs(&base.linear);
    let mut chosen: Vec<[f64; 3]> = lab
        .iter()
        .zip(&base.detail)
        .filter(|(_, d)| **d >= 0.9)
        .map(|(l, _)| *l)
        .collect();
    if chosen.is_empty() {
        return [0.85, 0.0, 0.0];
    }
    chosen.sort_unstable_by(|a, b| b[0].total_cmp(&a[0]));
    let top = &chosen[..chosen.len().div_ceil(10)];
    let m = [0, 1, 2].map(|k| top.iter().map(|l| l[k]).sum::<f64>() / top.len() as f64);
    [m[0] * 0.9, m[1], m[2]]
}

fn mix(under: [f64; 3], over: [f64; 3], a: f64) -> [f64; 3] {
    [0, 1, 2].map(|k| under[k] + (over[k] - under[k]) * a)
}

fn finish(view: &Viewport, linear: &[[f64; 3]]) -> Vec<u8> {
    resample::downsample(
        linear,
        view.sample_width() as usize,
        view.sample_height() as usize,
        view.out_width as usize,
        view.out_height as usize,
        view.supersample,
    )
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

/// Paint one output: the base with its ghosts behind it, farthest first.
fn paint(
    base: &Base,
    ghosts: &[Ghost],
    phased: &dyn Fn(usize, f64) -> Vec<[f64; 3]>,
    out: &Output,
    edge_colour: [f64; 3],
) -> (Vec<[f64; 3]>, f64) {
    let view = &base.view;
    let (w, h) = (view.sample_width() as usize, view.sample_height() as usize);
    let opacity = out.opacity.unwrap_or_else(|| out.style.opacity());
    let mut picture = base.linear.clone();
    let mut alpha_total = vec![0.0_f32; picture.len()];
    let ground = base.ground;
    let ground_linear = colormap::oklab_to_linear_srgb(ground);
    let edge_linear = colormap::oklab_to_linear_srgb(edge_colour).map(|c| c.clamp(0.0, 1.0));
    for (depth, &g) in out.ghosts.iter().enumerate().rev() {
        let ghost = &ghosts[g];
        let op = opacity * out.falloff.powi(depth as i32);
        let phase_colour = (out.style == Style::Phase).then(|| phased(g, out.phase_shift));
        let glow_light = (out.style == Style::Glow).then(|| {
            let r = reach(view, out.glow).div_ceil(2);
            let channel = |k: usize| {
                let emitted: Vec<f32> = ghost
                    .linear
                    .iter()
                    .zip(&ghost.detail)
                    .map(|(c, d)| ((c[k] - ground_linear[k]) * *d as f64) as f32)
                    .collect();
                blur(&emitted, w, h, r)
            };
            let density = blur(&ghost.detail, w, h, r);
            let [r0, g0, b0] = [channel(0), channel(1), channel(2)];
            let lift = |light: Vec<f32>| -> Vec<f32> {
                light
                    .iter()
                    .zip(&density)
                    .map(|(l, d)| if *d > 1e-4 { l / d.sqrt() } else { 0.0 })
                    .collect()
            };
            [lift(r0), lift(g0), lift(b0)]
        });
        let pixel = view.pixel_size();
        picture
            .par_iter_mut()
            .zip(alpha_total.par_iter_mut())
            .enumerate()
            .for_each(|(i, (p, total))| {
                let open = 1.0 - base.mask[i] as f64;
                if open <= 0.0 {
                    return;
                }
                let a = match out.style {
                    Style::Edges => {
                        let de = ghost.de.as_ref().expect("edges asked for distance")[i];
                        if de.is_finite() {
                            let d = (de as f64 / pixel - out.offset) / out.line.max(1e-3);
                            (-d * d).exp()
                        } else {
                            0.0
                        }
                    }
                    _ => ghost.detail[i] as f64,
                } * open
                    * op;
                match out.style {
                    Style::Dim => {
                        let l = ghost.lab[i];
                        let shaded = [
                            ground[0] + (l[0] - ground[0]) * out.dim,
                            l[1] * out.chroma,
                            l[2] * out.chroma,
                        ];
                        let c = colormap::oklab_to_linear_srgb(shaded).map(|v| v.clamp(0.0, 1.0));
                        *p = mix(*p, c, a);
                    }
                    Style::Phase => {
                        let c = phase_colour.as_ref().expect("phase colour")[i];
                        let l = colormap::linear_srgb_to_oklab(c.map(|v| v.max(0.0)));
                        let kept = [ground[0] + (l[0] - ground[0]) * out.keep, l[1], l[2]];
                        let c = colormap::oklab_to_linear_srgb(kept).map(|v| v.clamp(0.0, 1.0));
                        *p = mix(*p, c, a);
                    }
                    Style::Edges => *p = mix(*p, edge_linear, a),
                    Style::Glow => {
                        let light = glow_light.as_ref().expect("glow light");
                        let e = ghost.detail[i] as f64;
                        for k in 0..3 {
                            let own = (ghost.linear[i][k] - ground_linear[k]) * e * 0.3;
                            let step = (light[k][i] as f64 * out.gain + own) * open * op;
                            p[k] += GLOW_CLIP * (step / GLOW_CLIP).tanh();
                        }
                    }
                }
                let struck = if out.style == Style::Glow {
                    let light = glow_light.as_ref().expect("glow light");
                    ((light[0][i].abs() + light[1][i].abs() + light[2][i].abs()) as f64
                        * out.gain
                        * open
                        * op)
                        .min(1.0)
                } else {
                    a
                };
                *total = total.max(struck as f32);
            });
    }
    let (mut struck, mut ground_total) = (0.0, 0.0);
    for (t, m) in alpha_total.iter().zip(&base.mask) {
        let open = 1.0 - *m as f64;
        ground_total += open;
        if *t > 0.05 {
            struck += open;
        }
    }
    (picture, struck / ground_total.max(1e-9))
}

/// Run a spec: draw and measure the base, then search or paint.
pub fn run(spec: Spec) -> Result<Report, String> {
    let started = std::time::Instant::now();
    let resolved = spec.base.resolve()?;
    julia(&resolved.family)?;
    if resolved.style.is_some() {
        return Err("ghosts: the base is drawn through a field coloring, not a style".into());
    }
    let Coloring::Field { field, transform } = resolved.coloring else {
        return Err("ghosts: the base's coloring must be one field (a mode like `smooth`)".into());
    };
    let colormap = Colormap::load_baked(
        &resolved.colormap_dir,
        &resolved.colormap,
        resolved.palette.bake,
    )?;
    let recipe = Recipe {
        field,
        transform,
        palette: &resolved.palette,
        colormap: &colormap,
    };
    let base = draw_base(&resolved, &recipe, &spec.mask)?;
    let plain = finish(&base.view, &base.linear);
    if spec.write_base {
        resample::write_image(
            &resolved.output,
            &plain,
            base.view.out_width,
            base.view.out_height,
        )?;
    }
    let n = base.mask.len();
    let reading = BaseReading {
        empty: mean(base.mask.iter().map(|m| 1.0 - *m as f64), n),
        core: mean(base.core.iter().map(|c| *c as f64), n),
        detail: mean(base.detail.iter().map(|d| *d as f64), n),
        soft: base
            .detail
            .iter()
            .filter(|d| **d > 0.1 && **d < 0.9)
            .count() as f64
            / n.max(1) as f64,
        ground: base.ground,
        interior_fraction: base.interior_fraction,
    };
    let (candidates, picks) = match &spec.search {
        Some(s) => {
            let (scored, picks) = search(&resolved, &recipe, &base, s, &spec.mask)?;
            (Some(scored), Some(picks))
        }
        None => (None, None),
    };
    let mut outputs = vec![];
    if !spec.outputs.is_empty() {
        for out in &spec.outputs {
            if let Some(bad) = out.ghosts.iter().find(|g| **g >= spec.ghosts.len()) {
                return Err(format!(
                    "ghosts: an output names ghost {bad} of {}",
                    spec.ghosts.len()
                ));
            }
        }
        let used: Vec<bool> = (0..spec.ghosts.len())
            .map(|g| spec.outputs.iter().any(|o| o.ghosts.contains(&g)))
            .collect();
        let ghosts: Vec<Ghost> = spec
            .ghosts
            .iter()
            .enumerate()
            .map(|(g, c)| {
                if !used[g] {
                    return Ok(Ghost {
                        values: vec![],
                        linear: vec![],
                        lab: vec![],
                        detail: vec![],
                        de: None,
                    });
                }
                let distance = spec
                    .outputs
                    .iter()
                    .any(|o| o.style == Style::Edges && o.ghosts.contains(&g));
                let (values, de, _) = sample(&resolved, &recipe, parse_c(c)?, distance)?;
                let linear = shade(&values, &base.spend, &recipe, recipe.palette);
                let lab = labs(&linear);
                let (w, h) = (
                    base.view.sample_width() as usize,
                    base.view.sample_height() as usize,
                );
                let detail = ghost_detail(&lab, &values, w, h, &base.view, &spec.mask);
                Ok(Ghost {
                    values,
                    linear,
                    lab,
                    detail,
                    de,
                })
            })
            .collect::<Result<_, String>>()?;
        let phased = |g: usize, turns: f64| {
            let mut palette = resolved.palette;
            palette.phase = (palette.phase + turns).rem_euclid(1.0);
            shade(&ghosts[g].values, &base.spend, &recipe, &palette)
        };
        let edge_colour = highlight(&base);
        for out in &spec.outputs {
            let (picture, struck) = paint(&base, &ghosts, &phased, out, edge_colour);
            let pixels = finish(&base.view, &picture);
            resample::write_image(
                &out.output,
                &pixels,
                base.view.out_width,
                base.view.out_height,
            )?;
            outputs.push(Written {
                output: out.output.display().to_string(),
                style: out.style,
                ghosts: out.ghosts.clone(),
                changed: changed(&pixels, &plain),
                struck,
                settings: Output {
                    opacity: Some(out.opacity.unwrap_or_else(|| out.style.opacity())),
                    ..out.clone()
                },
            });
        }
    }
    Ok(Report {
        schema: SCHEMA,
        base: reading,
        mask: spec.mask.clone(),
        candidates,
        picks,
        outputs,
        seconds: started.elapsed().as_secs_f64(),
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn dilate_grows_a_point_into_a_square() {
        let (w, h) = (7, 5);
        let mut data = vec![0.0; w * h];
        data[2 * w + 3] = 1.0;
        let grown = dilate(&data, w, h, 1);
        let on: Vec<usize> = (0..w * h).filter(|&i| grown[i] > 0.0).collect();
        assert_eq!(
            on,
            vec![
                w + 2,
                w + 3,
                w + 4,
                2 * w + 2,
                2 * w + 3,
                2 * w + 4,
                3 * w + 2,
                3 * w + 3,
                3 * w + 4
            ]
        );
    }

    #[test]
    fn blur_keeps_a_flat_field_flat_and_spreads_a_point() {
        let (w, h) = (9, 9);
        let flat = vec![0.5; w * h];
        assert!(blur(&flat, w, h, 2).iter().all(|v| (v - 0.5).abs() < 1e-6));
        let mut point = vec![0.0; w * h];
        point[4 * w + 4] = 1.0;
        let spread = blur(&point, w, h, 1);
        assert!(spread[4 * w + 4] < 1.0 && spread[4 * w + 5] > 0.0);
    }

    #[test]
    fn detail_is_zero_on_the_ground_and_full_inside() {
        let ground = [0.3, 0.01, -0.05];
        let lab = vec![ground, [0.9, 0.0, 0.0], ground];
        let values = vec![1.0, 2.0, f32::NAN];
        let d = detail(&lab, &values, ground, &Mask::default());
        assert_eq!(d, vec![0.0, 1.0, 1.0]);
    }

    #[test]
    fn a_faint_speck_is_structure_and_a_faint_gradient_is_not() {
        // Strong detail; a faint textured speck; the same faint detail untextured.
        let detail = vec![0.5, 0.2, 0.2, 0.05];
        let grain = vec![0.0, 1.0, 0.0, 1.0];
        let core = structure(&detail, &grain, &Mask::default());
        assert_eq!(core, vec![1.0, 1.0, 0.0, 0.0]);
    }

    #[test]
    fn a_base_that_is_not_julia_is_refused() {
        let text = r#"{"base": {"schema": 1, "family": {"kind": "mandelbrot"},
            "resolution": [8, 5], "mode": "smooth", "colormap": "twilight_shifted",
            "output": "unused.png"}}"#;
        let spec: Spec = serde_json::from_str(text).expect("parses");
        let err = run(spec).err().expect("refused");
        assert!(err.contains("not a Julia set"), "{err}");
    }
}
