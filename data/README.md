Tracked text records that the project is built from: labels, palettes, anchors,
and the tracked inputs to the training-tile build.

Six label stores, because six questions are being asked. `labels/` holds
verdicts on **places** — is this worth rendering — one row per location.
`smooth_render/` and `strange_render/` hold verdicts on **finished pictures** —
does this colouring of that place work — one row per picture, because a place
appears in them many times at many recipes and the verdicts differ.

`spiral/` is a fourth store and a different kind of question. Those three ask how
*good* something is, all on one 1–4 scale; an **attribute** store asks what a
place *is*, in named classes, and exists to be counted rather than maximized — a
share cap in the solve, a probe on the neutral embeddings. It keys on the
location like `labels/` does, it carries `class` and deliberately carries **no**
`score` field, and its writer refuses a row that has one: every quality reader
here keys on `score`, so an attribute written as `1` and `2` would read as a
corpus of tiers the day somebody pooled the stores by field name. Its own README
says how the reservation in its `eval_split.jsonl` differs from a finished
store's pin.

`repeat_ab/` is a fifth store and the second **attribute** one — the same
machinery, the same absent `score`, a different shape of question. It asks which
of **two** renders of one place is the better picture, on a three-point
comparative scale, and its unit is a single composite tile carrying both. A `3`
there says *the repeat won*, never *tier 3*, and no transformation makes the two
commensurable; its README says so because a verdict from it in a quality store corrupts every reading taken off
that store.

`gallery_grade/` is a sixth store and the second one that is not a judge's. It is
cast on the same four ordinals as the three above and asks a **conditional**
question: how good is this picture *given* that the render judge already let it
through. A 1 there is "this does not work"; a 1 here is "genuinely surprised this
cleared the bar". It exists because the render judge is a gate with no order
inside its own top, so every choice the solve makes after the bar is made by a
quantity nobody fitted to it. Three things keep the two scales apart and each is
asserted rather than intended: the store is not one of `finished.HEADS`, so
`finished_train.population` dies naming it; a row carries `grade` and its writer
refuses one carrying `score`, exactly as `spiral/`'s does; and **no batch here can
ever be eval-eligible** — the population is model-selected twice over, and
`gallery_grade.register` refuses a registration claiming `score_unconditioned` or
`eval_only`.

`smooth_render/` and `strange_render/` are named after the two judges that used to
read them, and since 2026-08-23 one judge reads both. **The stores did not merge and are not renamed**:
a store is a corpus, these are two populations with two blind sheets and two
floors, and the names are what every row already written spells. What the names
select now is a floor, a slot and a mode roster — no longer a model.

None of them is where a labeling page writes. A page saves to an untracked
**drop** under `labels/` at the repository root, named for both the head and the
sheet, and `fractal-wallpapers label ingest` resolves what is in it against that
sheet and appends rows here. Nothing under the drop is tracked: a verdict that
only exists there is a verdict no store has resolved yet. The naming convention
and why it is both halves is
[the labeling rig's](../src/fractal_wallpapers/labeling/README.md#one-ingest-every-store).

`batch_caveats.md` is what a registration deliberately does not carry: how a live
population was assembled, where that shapes what its rows can be asked, and what
reading them wrong looks like. It is the one file under `data/` that names live
batches on purpose — a caveat has no shape to illustrate — and it sits here rather
than in any one store because its entries span them.

`palette_choice/` is the fourth head's material and the only one here that no
human wrote: the palette head is distilled from a pretrained teacher, and what is
committed is that teacher's answers plus the real candidate sets it was asked in
production. Its README says so in a paragraph, because a machine-labeled corpus
that does not announce itself is the kind of thing a reader takes for evidence.

`palettes/` is the colormap library. A render chooses from the candidate pool,
`palette_choice/pool.json`, one member a group (the three counts are in
`palettes/README.md`'s *Which maps are the same choice*); the rest of the library
arrived with the finished-render corpora, the palette head's vendored candidate sets
and later drops, because a row — or a recorded decision — naming a map nobody holds is about a
picture nobody can rebuild. The files in there that are not maps are named
`.jsonl` so no reader globbing `*.json` mistakes them for one: `provenance.jsonl`
says how the authored and extracted maps were made, and `groups.jsonl` says which
maps are near enough to be one choice.
`batches/` holds the generator runs that authored the maps added
since, one directory per drop, and is the other half of what `provenance.jsonl`
records.

`palette_authoring/` is how a palette gets written in the first place: the briefs a
generator run is given (by mood, by colour region, by named pairing), the opener
handed to a run first, and the standalone checker every brief names. It sits apart
from the library because none of it is a colormap and none of it is read at render
time — a handful of files among a thousand maps are files nobody finds.

The rest:

- `anchors.jsonl`: three known-good places an engine change is compared at.
- `coloring/`: the tone band autolevel projects onto, and the renders whose texture
  layer carried nothing.
- `curation/`: what each release run decided, the pins, the rank key, and manifests of
  the untracked stores.
- `discovery/`: the seed pools a walk starts from.
- `judges/`: the recipes and expected scores `judges check` compares with.
- `styles/`: one JSON file a style, its keeps, and the style guides.
- `supply/`: the release mix, the cost-to-find tables and the cheap cut.
- `tiles/`: the colormaps a training tile may draw.
