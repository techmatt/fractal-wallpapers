# What `fractal-drive-sync/` holds

The folder beside this checkout (`paths.drive_sync()`) that Drive mirrors. Nothing in
it is in git. Before clearing a folder, look at what it holds and search both repositories
for its name; what no record can redraw, or nobody here made, is Matt's to decide.

| folder | what it is | who reads it | safe to clear? |
| --- | --- | --- | --- |
| `style-refs/` | reference images | every style file's `reference`, `style gallery` | no |
| `final-selection/` | the last selection's records: `renders.jsonl`, `alternates.jsonl` (the unchosen, with recipes), `maps/`, `repalette-targets.json` (target palettes as hex) | `style final-selection` | no: the recipes redraw it |
| `target-palette-finals/` | each target-palette master's `renders.jsonl` row and `maps/` | `style finals` (a logged pick is skipped), `style ledger` | no, same reason |
| `final-wallpapers/` | kept wallpaper finals' log; `target-palettes/`, the first masters' records | `style wallpapers` | no, same reason |
| `wallpapers-custom/` | each round's render logs, a folder per mode | `style wallpapers` | no, same reason |
| `style-keeps/`, `custom-modes/` | kept tiles' pictures; the page `style gallery` builds from them | `style gallery`, `style levels build` | cleared on 2026-12-13; `style keep` adds only its own picker's pictures |
| `votes/` | the website's vote store, `events.jsonl` | `fractal-website`'s `builder/votes.py` | no: votes cannot be redrawn |
| `preserve/` | durable notes, listed in its `INDEX.md` | both repositories' docs | only on Matt's ruling |
| `prose/`, `review/` | the article's text and review pages | `fractal-website`'s docs and `builder/prose.py` | no |
| `reports/` | copies of item reports up to 180; conductor keeps the originals in `fractals-control/reports/` | nothing | Matt approved clearing it (2026-12-26); it waits until no memory note asks for the copy. Don't add to it |
| `prompts/`, `palettes/`, `unused-refs/` | older prompts, the first palette generator's files, `style refs --unused --sheet`'s output | nothing | cleared on 2026-12-26, with two stray `0001-*.patch` files |

The finals folders hold records without pictures: Matt moved the pictures to their own
collection in December 2026. A record redraws its picture; a missing PNG is not a fault.

**A kept picture under `style-keeps/` is the picker's JPEG**, not a full render, and the
keep record in `data/styles/<name>.keeps.json` draws it again. `style gallery` copies the
pictures, so until the cleared ones are redrawn it stops at the first one missing.

**Exporting JPEGs.** `style wallpapers keep` writes quality 95 at 4:4:4. The final
selection's one-off export used quality 97, 4:4:4, `optimize`. The engine's PNGs carry no
sRGB or ICC chunk, so there is no profile to copy; viewers assume sRGB.

**Recycling from a headless session** is safe from the "permanently delete?" dialog while
the item fits the Recycle Bin: every volume's quota on this box was at least 50 GB on
2026-12-13.
