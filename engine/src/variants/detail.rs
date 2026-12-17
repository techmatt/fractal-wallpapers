//! The detail layer: a crisp base with only the variants' disagreement laid over it.
//!
//! The base is the location's own recurrence (the spec's `base` variant), drawn once
//! through a palette by its own smooth rank, so no nudge moves it. Each detail operator
//! builds a layer from where the other variants differ from the base: a strength in
//! `[0, 1]` and a tint per sample. Where every variant agrees with the base the strength
//! is zero and the base sample is written exactly as it was drawn; nothing is averaged.
//!
//! ```text
//! stack          each variant's level lines where they leave the base's: offset copies
//!                of one contour, read as hatching or engraving
//! fringe         each variant's tone less the base's, in that variant's hue: thin
//!                colour fringes where the tones disagree
//! interference   1 - cos(2π·cycles·Δ/typical) of each variant's value against the
//!                base's (the raw count, the stripe average, or log distance), `typical`
//!                the farthest variant's median shift: moiré bands that trace how far
//!                the nudge moves the value, however far under a pixel that is
//! edge_exposure  each variant's boundary where the base has none: ghost edges
//! ```
//!
//! A small epsilon moves the filaments chaotically and the smooth ground by a sliver, so
//! an output's `calm` may keep the layer to the calmer share of the frame
//! (`calm_fade`): the detail goes where the base is plain, not onto its noise.
//!
//! An **ink** says how the layer is coloured (`Ink`): its own colour, the base darkened
//! or lightened in OKLab, a step along the base's own palette or its colour at the
//! palette's other end, the variants' hues screened over it, or the layer lit as a
//! height field (`relief`: lighter where it rises toward the light, darker where it
//! falls, the base's own where it is flat).

use rayon::prelude::*;
use serde::{Deserialize, Serialize};

use super::{Drawn, Mode, Operator, Output, Ranks, hue, level, line_at, white_weights};
use crate::colormap::{self, Colormap};

/// How far along its palette the `shift` ink moves a fully struck sample.
const SHIFT: f64 = 0.25;
/// `stack`: each line over a sample leaves this share of what was under it.
const STACK_LEAVES: f64 = 0.35;
/// `fringe`: the tone spread that strikes a sample fully, over this.
const FRINGE_GAIN: f64 = 2.5;
/// `relief`: the layer's slope per output pixel that lights a sample fully, over this.
const RELIEF_GAIN: f64 = 1.5;

/// How the detail layer is coloured over the base.
#[derive(Clone, Copy, Debug, Default, Deserialize, Serialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum Ink {
    /// The output's `ink_colour`, mixed in by the strength.
    Colour,
    /// The base's own colour, its OKLab lightness lowered.
    #[default]
    Darken,
    /// The base's own colour, raised toward white.
    Lighten,
    /// A step along the base's own palette from where the base sample sits.
    Shift,
    /// The base's own palette read from the other end: the palette's colour opposite
    /// the base sample's, mixed in by the strength.
    Mirror,
    /// The layer lit from the upper left as a height field: lightened where it rises
    /// toward the light, darkened where it falls away, untouched where it is flat.
    Relief,
    /// Each variant's hue, screened over the base like light.
    Hues,
}

/// The base's tone per sample: its own smooth rank, `NaN` inside.
pub fn base_tone(drawn: &Drawn, base: usize) -> Vec<f32> {
    let mu: Vec<f32> = drawn.samples[base].iter().map(|s| s.mu as f32).collect();
    let ranks = Ranks::of(std::iter::once(mu.as_slice()));
    mu.par_iter()
        .map(|v| {
            if v.is_finite() {
                ranks.rank(*v)
            } else {
                f32::NAN
            }
        })
        .collect()
}

/// A triangle wave: `0 → 1 → 0` over each two units, so a palette walked by more than
/// one cycle turns back instead of jumping.
fn fold(x: f64) -> f64 {
    let m = x.rem_euclid(2.0);
    if m <= 1.0 { m } else { 2.0 - m }
}

/// The base painted: its tone through the palette, folded over `cycles`; black inside.
pub fn paint_base(tone: &[f32], cycles: f64, map: &Colormap) -> Vec<[f64; 3]> {
    tone.par_iter()
        .map(|t| {
            if t.is_nan() {
                [0.0; 3]
            } else {
                map.lookup(fold(*t as f64 * cycles))
            }
        })
        .collect()
}

/// A count step past this (or onto the set) reads as no calm at all.
const ROUGH: f64 = 1.0e3;
/// At most this many values feed a quantile (`calm`) or a median (`interference`).
const QUANTILE_SAMPLE: usize = 1 << 18;

/// The `q` quantile of `values`, read on at most `QUANTILE_SAMPLE` of them.
fn quantile(values: &[f64], q: f64) -> f64 {
    let stride = (values.len() / QUANTILE_SAMPLE).max(1);
    let mut kept: Vec<f64> = values.iter().step_by(stride).copied().collect();
    if kept.is_empty() {
        return 0.0;
    }
    kept.sort_unstable_by(f64::total_cmp);
    kept[((kept.len() - 1) as f64 * q.clamp(0.0, 1.0)) as usize]
}

/// A box mean of radius `r` over a `w`×`h` grid, by prefix sums along each axis.
fn box_mean(values: &[f64], w: usize, h: usize, r: usize) -> Vec<f64> {
    let pass = |src: &[f64],
                along: usize,
                across: usize,
                index: &(dyn Fn(usize, usize) -> usize + Sync)| {
        let mut out = vec![0.0; src.len()];
        let lines: Vec<Vec<(usize, f64)>> = (0..across)
            .into_par_iter()
            .map(|line| {
                let mut prefix = vec![0.0; along + 1];
                for k in 0..along {
                    prefix[k + 1] = prefix[k] + src[index(line, k)];
                }
                (0..along)
                    .map(|k| {
                        let (lo, hi) = (k.saturating_sub(r), (k + r + 1).min(along));
                        (index(line, k), (prefix[hi] - prefix[lo]) / (hi - lo) as f64)
                    })
                    .collect()
            })
            .collect();
        for line in lines {
            for (i, v) in line {
                out[i] = v;
            }
        }
        out
    };
    let rows = pass(values, w, h, &|y, x| y * w + x);
    pass(&rows, h, w, &|x, y| y * w + x)
}

/// Where the layer may strike, by how calm the base is: `1` on the calmest `calm·¾` of
/// the escaped frame (by the base's smooth-count step to its neighbours, box-averaged
/// over two output pixels), `0` past the `calm` quantile and inside the set, a ramp
/// between. `None` at `calm ≥ 1`.
pub fn calm_fade(drawn: &Drawn, base: usize, calm: f64) -> Option<Vec<f32>> {
    if calm >= 1.0 {
        return None;
    }
    let (w, h) = (drawn.width, drawn.height);
    let s = &drawn.samples[base];
    let step = |a: f64, b: f64| -> f64 {
        match (a.is_nan(), b.is_nan()) {
            (true, true) => 0.0,
            (false, false) => (a - b).abs().min(ROUGH),
            _ => ROUGH,
        }
    };
    let rough: Vec<f64> = (0..w * h)
        .into_par_iter()
        .map(|i| {
            let (x, y) = (i % w, i / w);
            let right = if x + 1 < w {
                step(s[i].mu, s[i + 1].mu)
            } else {
                0.0
            };
            let below = if y + 1 < h {
                step(s[i].mu, s[i + w].mu)
            } else {
                0.0
            };
            right.max(below)
        })
        .collect();
    let rough = box_mean(&rough, w, h, 2 * drawn.supersample as usize);
    // The quantiles read escaped ground alone: the interior's zero step would otherwise
    // count as the calmest ground, and a mostly-interior frame would strike only the set.
    let escaped: Vec<f64> = (0..w * h)
        .filter(|i| s[*i].mu.is_finite())
        .map(|i| rough[i])
        .collect();
    let (lo, hi) = (quantile(&escaped, calm * 0.75), quantile(&escaped, calm));
    Some(
        rough
            .par_iter()
            .enumerate()
            .map(|(i, g)| {
                if !s[i].mu.is_finite() {
                    0.0
                } else if *g <= lo {
                    1.0
                } else if *g >= hi {
                    0.0
                } else {
                    ((hi - g) / (hi - lo).max(1e-12)) as f32
                }
            })
            .collect(),
    )
}

/// A detail layer: how hard each sample is struck, and in what tint.
pub struct Layer {
    pub strength: Vec<f32>,
    pub tint: Vec<[f32; 3]>,
}

/// Build the operator's layer. `tone` is the output mode's joint tone (`super::tones`).
pub fn layer(drawn: &Drawn, tone: &[Vec<f32>], base: usize, out: &Output) -> Result<Layer, String> {
    let n = tone.len();
    let hues: Vec<[f64; 3]> = (0..n).map(|i| hue(i, n)).collect();
    let count = drawn.width * drawn.height;
    let others: Vec<usize> = (0..n).filter(|k| *k != base).collect();
    if others.is_empty() {
        return Err("variants: a detail layer needs a variant beside the base".into());
    }
    let fade = calm_fade(drawn, base, out.calm);
    let tinted = |weights: &[(usize, f64)]| -> [f32; 3] {
        let total: f64 = weights.iter().map(|(_, w)| w).sum();
        if total <= 0.0 {
            return [0.0; 3];
        }
        let mut rgb = [0.0; 3];
        for (k, w) in weights {
            for c in 0..3 {
                rgb[c] += hues[*k][c] * w / total;
            }
        }
        rgb.map(|c| c as f32)
    };
    let pairs: Vec<(f32, [f32; 3])> = match out.operator {
        Operator::Stack => {
            if out.mode == Mode::Edges {
                return Err(
                    "variants: stack reads smooth or stripe; edge_exposure is edges".into(),
                );
            }
            let (w, h) = (drawn.width, drawn.height);
            let reach = ((out.line * drawn.supersample as f64) / 2.0)
                .round()
                .max(1.0) as usize;
            let lines: Vec<Vec<bool>> = tone
                .par_iter()
                .map(|v| {
                    (0..count)
                        .map(|i| line_at(v, i, w, h, reach, out.cycles))
                        .collect()
                })
                .collect();
            (0..count)
                .into_par_iter()
                .map(|i| {
                    if lines[base][i] {
                        return (0.0, [0.0; 3]);
                    }
                    let hit: Vec<(usize, f64)> = others
                        .iter()
                        .filter(|k| lines[**k][i])
                        .map(|k| (*k, 1.0))
                        .collect();
                    let strength = 1.0 - STACK_LEAVES.powi(hit.len() as i32);
                    (strength as f32, tinted(&hit))
                })
                .collect()
        }
        Operator::Fringe => {
            let weights = white_weights(n);
            (0..count)
                .into_par_iter()
                .map(|i| {
                    let at = level(out.mode, tone[base][i], out.cycles);
                    let (mut spread, mut up, mut down) = (0.0, [0.0; 3], [0.0; 3]);
                    for k in &others {
                        let d = level(out.mode, tone[*k][i], out.cycles) - at;
                        spread += d * d;
                        for c in 0..3 {
                            up[c] += weights[*k][c] * d.max(0.0);
                            down[c] += weights[*k][c] * (-d).max(0.0);
                        }
                    }
                    let strength = ((spread / others.len() as f64).sqrt() * FRINGE_GAIN).min(1.0);
                    let side = if up.iter().sum::<f64>() >= down.iter().sum::<f64>() {
                        up
                    } else {
                        down
                    };
                    let top = side.iter().cloned().fold(0.0, f64::max);
                    let tint = if top > 0.0 {
                        side.map(|c| (c / top) as f32)
                    } else {
                        [0.0; 3]
                    };
                    (strength as f32, tint)
                })
                .collect()
        }
        Operator::Interference => {
            let value = |s: &super::Sample| -> f64 {
                match out.mode {
                    Mode::Smooth => s.mu,
                    Mode::Stripe => s.stripe as f64,
                    // Interior (a NaN distance) and a degenerate one (infinite) read as
                    // NaN, so they take the interior branches below.
                    Mode::Edges if s.de.is_finite() => (s.de / drawn.pixel).max(1e-12).log2(),
                    Mode::Edges => f64::NAN,
                }
            };
            // `cycles` counts fringes per typical shift: the median shift of the variant
            // farthest from the base, over the ground the layer may strike. A shift far
            // under a pixel's worth of count still draws its bands.
            let far = *others
                .iter()
                .max_by_key(|k| (**k as i64 - base as i64).abs())
                .expect("others is not empty");
            let shifts: Vec<f64> = (0..count)
                .filter(|i| fade.as_ref().is_none_or(|f| f[*i] > 0.5))
                .map(|i| (value(&drawn.samples[far][i]) - value(&drawn.samples[base][i])).abs())
                .filter(|d| d.is_finite() && *d > 0.0)
                .collect();
            let typical = quantile(&shifts, 0.5);
            let cycles = if typical > 0.0 {
                out.cycles / typical
            } else {
                out.cycles
            };
            let tau = std::f64::consts::TAU;
            (0..count)
                .into_par_iter()
                .map(|i| {
                    let at = value(&drawn.samples[base][i]);
                    let hit: Vec<(usize, f64)> = others
                        .iter()
                        .map(|k| {
                            let there = value(&drawn.samples[*k][i]);
                            let c = match (at.is_nan(), there.is_nan()) {
                                (true, true) => 0.0,
                                (true, false) | (false, true) => 1.0,
                                (false, false) => 0.5 - 0.5 * (tau * cycles * (there - at)).cos(),
                            };
                            (*k, c)
                        })
                        .collect();
                    let strength = hit.iter().map(|(_, c)| c).sum::<f64>() / others.len() as f64;
                    (strength as f32, tinted(&hit))
                })
                .collect()
        }
        Operator::EdgeExposure => {
            let edge = |s: &super::Sample| -> f64 {
                if s.de.is_nan() {
                    0.0
                } else {
                    (1.0 - s.de / drawn.pixel / out.line.max(1e-3)).clamp(0.0, 1.0)
                }
            };
            (0..count)
                .into_par_iter()
                .map(|i| {
                    let at = edge(&drawn.samples[base][i]);
                    let mut best = (others[0], 0.0);
                    for k in &others {
                        let e = edge(&drawn.samples[*k][i]) - at;
                        if e > best.1 {
                            best = (*k, e);
                        }
                    }
                    (best.1 as f32, tinted(&[(best.0, 1.0)]))
                })
                .collect()
        }
        other => return Err(format!("variants: {other:?} is not a detail operator")),
    };
    let (mut strength, tint): (Vec<f32>, Vec<[f32; 3]>) = pairs.into_iter().unzip();
    if let Some(fade) = fade {
        strength
            .par_iter_mut()
            .zip(fade.par_iter())
            .for_each(|(s, f)| *s *= f);
    }
    Ok(Layer { strength, tint })
}

/// The layer laid over the base by the output's ink. A sample the layer does not strike
/// is the base's own, bit for bit, but under `relief`, which lights the layer's slope:
/// an unstruck sample beside a struck one is lit too, the far side of the same ridge,
/// and the set's black beside one takes a lit rim.
pub fn composite(
    base_rgb: &[[f64; 3]],
    base_tone: &[f32],
    layer: &Layer,
    out: &Output,
    map: &Colormap,
    grid: (usize, usize),
) -> Vec<[f64; 3]> {
    let ink = out.ink_colour.map(colormap::srgb_to_linear);
    let (w, h, ss) = (grid.0, base_rgb.len() / grid.0.max(1), grid.1 as f64);
    let s = &layer.strength;
    (0..base_rgb.len())
        .into_par_iter()
        .map(|i| {
            let under = base_rgb[i];
            if out.ink == Ink::Relief {
                // The slope toward the upper left, in strength per output pixel.
                let (x, y) = (i % w, i / w);
                let (left, right) = (
                    if x > 0 { i - 1 } else { i },
                    if x + 1 < w { i + 1 } else { i },
                );
                let (up, down) = (
                    if y > 0 { i - w } else { i },
                    if y + 1 < h { i + w } else { i },
                );
                let slope = ((s[left] - s[right]) + (s[up] - s[down])) as f64 * ss / 2.0;
                let lit = (slope * RELIEF_GAIN * out.strength).clamp(-1.0, 1.0);
                if lit == 0.0 {
                    return under;
                }
                let [l, a, b] = colormap::linear_srgb_to_oklab(under);
                let lifted = if lit > 0.0 {
                    l + (1.0 - l) * lit
                } else {
                    l * (1.0 + lit)
                };
                let keep = if lit > 0.0 { 1.0 - lit } else { 1.0 + lit };
                return colormap::oklab_to_linear_srgb([lifted, a * keep, b * keep])
                    .map(|c| c.clamp(0.0, 1.0));
            }
            let d = (s[i] as f64 * out.strength).clamp(0.0, 1.0);
            if d <= 0.0 {
                return under;
            }
            match out.ink {
                Ink::Relief => unreachable!("lit above"),
                Ink::Colour => [0, 1, 2].map(|c| under[c] + (ink[c] - under[c]) * d),
                Ink::Darken => {
                    let [l, a, b] = colormap::linear_srgb_to_oklab(under);
                    let keep = 1.0 - d;
                    colormap::oklab_to_linear_srgb([l * keep, a * keep, b * keep])
                        .map(|c| c.clamp(0.0, 1.0))
                }
                Ink::Lighten => {
                    let [l, a, b] = colormap::linear_srgb_to_oklab(under);
                    let keep = 1.0 - d;
                    colormap::oklab_to_linear_srgb([l + (1.0 - l) * d, a * keep, b * keep])
                        .map(|c| c.clamp(0.0, 1.0))
                }
                // The palette inks leave the set's black alone, having no palette there.
                Ink::Shift | Ink::Mirror if base_tone[i].is_nan() => under,
                Ink::Shift => {
                    // The palette's own step from the base's place, added to what lies
                    // under (the base, or the layers an `over` paints above it).
                    let at = base_tone[i] as f64 * out.base_cycles;
                    let (own, moved) = (map.lookup(fold(at)), map.lookup(fold(at + d * SHIFT)));
                    [0, 1, 2].map(|c| (under[c] + moved[c] - own[c]).clamp(0.0, 1.0))
                }
                Ink::Mirror => {
                    let at = fold(base_tone[i] as f64 * out.base_cycles);
                    let opposite = map.lookup(1.0 - at);
                    [0, 1, 2].map(|c| under[c] + (opposite[c] - under[c]) * d)
                }
                Ink::Hues => {
                    let tint = layer.tint[i];
                    [0, 1, 2].map(|c| 1.0 - (1.0 - under[c]) * (1.0 - d * tint[c] as f64))
                }
            }
        })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::super::{Frame, Plane, Recurrence, draw};
    use super::*;

    fn julia(c: [f64; 2]) -> Recurrence {
        Recurrence {
            plane: Plane::Dynamical,
            c,
            z0: [0.0, 0.0],
            degree: 2.0,
            cubic: [0.0, 0.0],
            memory: [0.0, 0.0],
        }
    }

    fn output(operator: Operator, mode: Mode, ink: Ink) -> Output {
        Output {
            mode,
            operator,
            colormap: None,
            cycles: 8.0,
            gain: 1.0,
            lowest: false,
            line: 1.0,
            ink,
            ink_colour: [1.0, 1.0, 1.0],
            strength: 1.0,
            base_cycles: 1.0,
            calm: 1.0,
            over: vec![],
            output: std::path::PathBuf::new(),
        }
    }

    #[test]
    fn identical_variants_leave_the_base_untouched() {
        let frame = Frame {
            center: [0.0, 0.0],
            width: 3.0,
            resolution: [24, 16],
            supersample: 1,
            maxiter: 200,
        };
        let drawn = draw(&frame, &vec![julia([-0.4, 0.6]); 3], 5.0);
        for (operator, mode) in [
            (Operator::Stack, Mode::Smooth),
            (Operator::Fringe, Mode::Smooth),
            (Operator::Interference, Mode::Smooth),
            (Operator::Interference, Mode::Stripe),
            (Operator::EdgeExposure, Mode::Edges),
        ] {
            let out = output(operator, mode, Ink::Darken);
            let tone = super::super::tones(&drawn, mode, out.line);
            let layer = layer(&drawn, &tone, 1, &out).unwrap();
            assert!(layer.strength.iter().all(|s| *s == 0.0), "{operator:?}");
        }
    }

    #[test]
    fn a_nudge_strikes_some_samples_and_unstruck_ones_keep_the_base() {
        let frame = Frame {
            center: [0.0, 0.0],
            width: 3.0,
            resolution: [48, 32],
            supersample: 1,
            maxiter: 300,
        };
        let variants = vec![
            julia([-0.4, 0.6]),
            julia([-0.402, 0.6]),
            julia([-0.404, 0.6]),
        ];
        let drawn = draw(&frame, &variants, 5.0);
        let out = output(Operator::Fringe, Mode::Smooth, Ink::Darken);
        let tone = super::super::tones(&drawn, Mode::Smooth, 1.0);
        let layer = layer(&drawn, &tone, 0, &out).unwrap();
        let struck = layer.strength.iter().filter(|s| **s > 0.0).count();
        assert!(struck > 0, "nothing struck");
        let map = Colormap::from_stops(
            "grey",
            colormap::Kind::Sequential,
            &[(0.0, [0, 0, 0]), (1.0, [255, 255, 255])],
        )
        .unwrap();
        let base_t = base_tone(&drawn, 0);
        let base_rgb = paint_base(&base_t, 1.0, &map);
        for ink in [
            Ink::Colour,
            Ink::Darken,
            Ink::Lighten,
            Ink::Shift,
            Ink::Mirror,
            Ink::Hues,
        ] {
            let out = Output { ink, ..out.clone() };
            let done = composite(&base_rgb, &base_t, &layer, &out, &map, (48, 1));
            for i in 0..done.len() {
                if layer.strength[i] == 0.0 {
                    assert_eq!(done[i], base_rgb[i], "{ink:?}");
                }
            }
        }
        // Relief lights the layer's slope: a flat neighbourhood is the base's.
        let out = Output {
            ink: Ink::Relief,
            ..out
        };
        let done = composite(&base_rgb, &base_t, &layer, &out, &map, (48, 1));
        let s = &layer.strength;
        for i in 49..done.len() - 49 {
            if [i - 48, i - 1, i, i + 1, i + 48]
                .iter()
                .all(|j| s[*j] == s[i])
            {
                assert_eq!(done[i], base_rgb[i]);
            }
        }
    }

    #[test]
    fn fold_turns_back() {
        assert_eq!(fold(0.25), 0.25);
        assert_eq!(fold(1.5), 0.5);
        assert_eq!(fold(2.25), 0.25);
    }
}
