//! The rendering engine: escape-time fields, colormaps, and the resample that
//! turns one into a picture.
//!
//! The pipeline is a straight line, and each stage is a module:
//!
//! ```text
//! spec         a render described as JSON — family, viewport, coloring, colormap
//! mode         the named colorings: what a render asks for instead of parameters
//! viewport     the frame in the plane, and whether f64 can still resolve it
//! maxiter      the iteration cap a view's width deserves
//! family       the recurrence itself: what z starts at, and what one step does
//! iterate      one escape-time loop, and the channels an orbit is worth reading
//! field        those channels reduced over a supersampled grid → a scalar field
//! coloring     field → linear-light RGB, through a stretch and a colormap
//! colormap     stops on disk, baked through OKLab into a 4096-entry table
//! direct_trap  the one coloring that paints during iteration and makes no field
//! style        a declarative stack of layers over several channels of one orbit
//! projection   a style's per-sample pre-map of the frame: log-polar, kaleidoscope
//! stir         a style's push of each sample along a copy's level lines, before iterating
//! post         a style's whole-frame passes after its stack: mosaic, paper, rays
//! dump         a field written to disk, and the record that says what it is
//! resample     Lanczos-3 down to the target resolution, then sRGB
//! ```
//!
//! Beside that line sits the **search**, which uses it rather than extending it:
//!
//! ```text
//! rng          SplitMix64, so a walk is reproducible from a number
//! screen       the structural gates — interior cap, escape band, occupancy
//! foci         where to look next: scale-space maxima, density, uniform
//! expand       one rung of a walk, for a batch of nodes
//! ```
//!
//! And beside *that*, the one bulk producer:
//!
//! ```text
//! tiles        one field per location, many colored crops of it — the pictures
//!              a judge is trained on
//! ```
//!
//! The search decides *where* to render and never *how*: it reads fields the
//! pipeline above produced and returns coordinates. What makes a picture good is
//! not its business — that judgement lives in Python, in a scorer this half is
//! written to be steered by and does not contain.
//!
//! The seam that matters is between [`field`] and [`coloring`]. A field is a
//! plain `Vec<f32>` with `NaN` marking the samples that have no value, so it can
//! be written to disk, colored more than once, or colored by something other
//! than this crate without any of the earlier stages running again. Everything
//! downstream of the field is cheap; everything upstream is not — which is what
//! `dump-field` and `recolor` are built on, and why [`direct_trap`], the one
//! coloring that has no field, is also the one that cannot be recolored.
//!
//! And the pieces the explorer's own module needs, which a link is drawn through:
//!
//! ```text
//! autolevel    band_autolevel/v1: a recorded tone curve replayed on a map's stops
//! derive       a mode parameter taken from the view: a texture weight, an opacity
//! link         an explorer link read into a render, shallow and deep
//! deep         a deep link's lanes, by the explorer's perturbation kernel
//! embed        a finished file with its link written into its metadata
//! ```
//!
//! Two experiments sit apart from all of it, read by no catalog; `variants` reads no
//! mode, and `ghosts` draws its base through one exactly as `render` would:
//!
//! ```text
//! variants     one frame drawn N times along a parameter axis, composited into one
//! ghosts       a Julia base with copies of it at nearby c drawn into its empty ground
//! ```
//!
//! `deep` is the one stage that is not this crate's arithmetic: below the `f64` floor
//! the field comes from `../perturbation`, the kernel the explorer's Deep tab compiles
//! to wasm, behind the default `deep` feature, and goes back through [`coloring`] like
//! any other. Deliberately absent: lighting in any named mode — a style's `light`
//! layer ([`style`]) is the one place a surface is lit.

pub mod autolevel;
pub mod coloring;
pub mod colormap;
#[cfg(feature = "deep")]
pub mod deep;
pub mod derive;
pub mod direct_trap;
pub mod dump;
pub mod embed;
#[cfg(test)]
mod exact_json;
pub mod expand;
pub mod family;
pub mod field;
pub mod foci;
pub mod ghosts;
pub mod iterate;
pub mod link;
pub mod maxiter;
pub mod mode;
pub mod post;
pub mod projection;
pub mod resample;
pub mod rng;
pub mod screen;
pub mod spec;
pub mod stir;
pub mod style;
pub mod tiles;
pub mod variants;
pub mod viewport;
