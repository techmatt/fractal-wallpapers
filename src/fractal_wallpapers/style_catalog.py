"""The custom-mode catalog: one row per style.

`data/styles/catalog.json` (tracked) is the single record of where each style stands
as a custom mode for the explorer's dropdown:

    {"schema": 1,
     "modes": [{"style": "<style name>", "score": 1-5, "status": "publish|drop|discarded",
                "level": "great|good|okay", "rank": 1-n,
                "item": "<queue item>", "reference": "<the style file's reference image>",
                "references": ["<that image>", "<every other reference the mode was
                               fitted or tried against, kept or not>", ...],
                "variant": "<the published variant: the style file's default stack>",
                "show": [{"keep": "<keep id in <style>.keeps.json>", "caption": "..."}
                         | {"location": {...}, "colormap": "<map>", "picture":
                            "<repo-relative draft picture>", "caption": "..."}],
                "public": {"name": "<public name>", "palette": "<matched colormap>",
                           "knobs": ["<knob name in the style file's public block>", ...]},
                "what": "<one line>", "kept": "<what was kept, in words>",
                "note": "<anything more to know>",
                "palettes": [{"colormap": "<map>", "values": {...}, "keeps": [...],
                              "score": 1-5}, ...],
                "aliases": ["<a style name merged into this mode>", ...],
                "showcase": {"passes": 0-10, "item": "<queue item>", "note": "<Matt's
                             picker note>", "held": "<why it waits for a try-again>"}}]}

A row is a **mode**: one stack (its style file) and its palette set, the default first
(`style_palettes.py` has an entry's shape and the merge rule); its score is its best
palette's. An alias is a style merged into the mode, which still opens by that name.

`references` names every reference file (in `fractal-drive-sync/style-refs/`) the mode
answers, including those whose entries kept nothing, so `style refs --unused` can say
which pictures Matt marked for a mode no row has tried yet.

`showcase` is the final showcase's reading (Matt, 2026-11-26/27): every published mode
drawn at the same ten locations, `passes` the distinct cells Matt picked (a merged
mode's are the union of both rows'; levels and ranks are his, `style levels`). A mode
with no pass was deleted unless `held` for a later try-again (a mode with passes may be
held too); each picked cell is a keep, shown after the mode's earlier keeps. A mode's
showcase group (`showcase_g1`..`g8`) is the `picker` of those keeps in
`<style>.keeps.json`; a cell's drawn stack is its row in that picker's renders sidecar
(`artifacts/pickers/showcase_g<N>/renders.jsonl`), its PNG as first drawn
`artifacts/showcase/g<N>/<mode>/finals/<cell>.png` (deleted modes' cells included, whose
style and maps are gone). The modes of one group:
`git grep -l showcase_g<N> -- data/styles/*.keeps.json`.

`show` is what the website lists as a mode's **Examples** (the bundle's `shown`); each
shown keep must be one the published stack draws ([`check_reached`]). What the site
shows, field by field: the mode's name is `public.name` (the row's `style` is the file
name only); a shown `keep` is a `keeps[].id` in `<style>.keeps.json`, whose picture is the
record's `folder` (`fractal-drive-sync/style-keeps/<style>`) plus `keeps[].image`; the
caption is the `show` item's own `caption`. To draw an Example again, `shown_of(row)`
gives each one's `location`, `colormap` and `stack`, whichever of the two forms it has.

`public` is a published mode's alone, and its knobs are named here and defined in the
style file (`data/styles/README.md`'s *Public knobs*), so `check` holds the two to
agreeing. Names are proposals Matt may rename: they are data, never code.

A **round-one row** has neither `score` nor `status`: a style gets its row as soon as
its first picker exists (Matt's ruling), so its `references` stop reading as untried to
`style refs --unused`, and the score and status land with Matt's keeps. A row with a
status has a score.

Every published mode is **Custom**, at one of three **levels** (Matt's ruling, 124):
`great`, `good` or `okay`, the site's sub-groups "Custom: Great", "Custom: Good" and
"Custom: Okay" in that order (`style_levels.LEVELS`, `TITLES`), and `rank` is its place
inside its level, Matt's, running 1..n per level. The level picker sets both (`style
levels build|serve|read`, then `style levels land` writes them here). Every published mode
carries three to five public knobs (`KNOBS`), and may show an **example** in place of a
keep: a round-one draft's location and map (its picture under `artifacts/pickers/`), a
place the mode opens at and draws.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fractal_wallpapers.style_levels import LEVELS

#: The one schema the catalog carries today.
SCHEMA = 1

#: A row's status: on the site (`publish`), kept off it (`drop`), or discarded.
STATUSES = ("publish", "drop", "discarded")

#: How many public knobs a published mode carries (Matt's ruling: every mode shows
#: whatever knobs an artist would plausibly want; `data/styles/README.md`'s *Public knobs*).
KNOBS = (3, 5)

#: The JPEG quality of a picker page's thumbnails ([`shrink`]).
JPEG_QUALITY = 85


class CatalogError(ValueError):
    """A catalog that does not read, or disagrees with the styles it names."""


def catalog_path() -> Path:
    """The tracked catalog."""
    from fractal_wallpapers import styles

    return styles.styles_dir() / styles.CATALOG_FILE


def load(path: Path | None = None) -> dict[str, Any]:
    """The catalog, checked; a `CatalogError` names every disagreement."""
    path = path or catalog_path()
    if not path.is_file():
        raise CatalogError(f"no catalog at {path}")
    try:
        catalog = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as unreadable:
        # The README sends a person into this file by hand to tune an entry's values.
        raise CatalogError(f"the catalog {path.name} is not JSON: {unreadable}") from None
    problems = check(catalog)
    if problems:
        raise CatalogError("catalog out of step:\n  " + "\n  ".join(problems))
    return catalog


def write(catalog: dict[str, Any], path: Path | None = None) -> Path:
    """The catalog written back in its own shape (two-space JSON, LF).

    `json.dumps(obj, indent=2, ensure_ascii=False) + "\\n"` round-trips `catalog.json`
    and every `<style>.keeps.json` byte for byte, so a scripted edit loads and dumps
    them; seven hand-wrapped style files (`clockwork_rings`, `field_lines`,
    `floating_on_dreams`, `marbled_pour`, `molten_flow`, `pour_cells`, `stirred_ink`)
    do not, and take a text edit.
    """
    path = path or catalog_path()
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(catalog, indent=2, ensure_ascii=False) + "\n")
    return path


def keeps_of(style: str) -> dict[str, dict[str, Any]]:
    """A style's recorded keeps, by id; empty when it has none."""
    from fractal_wallpapers import style_keeps

    return {entry["id"]: entry for entry in style_keeps.read_record(style)["keeps"]}


def check(catalog: dict[str, Any]) -> list[str]:
    """Each way the catalog disagrees with itself or the styles; empty when it holds.

    Run on every read by [`load`], which raises on any problem; only tests call it
    directly. The dearer [`check_reached`] is the fast lane's alone.
    """
    from fractal_wallpapers import style_palettes, styles

    if catalog.get("schema") != SCHEMA:
        return [f"schema {catalog.get('schema')}, expected {SCHEMA}"]
    problems = []
    seen = set()
    public_names = set()
    aliases: set[str] = set()
    files = set(styles.names())
    maps = style_palettes.library_maps()
    ranks: dict[str, list[int]] = {level: [] for level in LEVELS}
    for row in catalog["modes"]:
        name = row.get("style", "?")
        if name in seen:
            problems.append(f"{name}: two rows")
        seen.add(name)
        if name not in files:
            problems.append(
                f"{name}: no style file {name}.json (a row names a style file, never an alias)"
            )
            continue
        try:
            document = styles.load(name)
        except styles.StyleError as refusal:
            problems.append(str(refusal))
            continue
        if row.get("reference") != document["reference"]["image"]:
            problems.append(f"{name}: reference {row.get('reference')} is not the style's")
        problems += [f"{name}: {problem}" for problem in check_references(row)]
        # No status is a mode Matt has not ruled on yet.
        if "status" in row and row["status"] not in STATUSES:
            problems.append(f"{name}: status {row.get('status')} is not one of {STATUSES}")
        # Neither score nor status is a round-one row: catalogued, not yet scored.
        if ("score" in row or "status" in row) and not style_palettes.is_score(row.get("score")):
            problems.append(f"{name}: score {row.get('score')} is not 1 to 5")
        if not row.get("item"):
            problems.append(f"{name}: names no item")
        keeps = keeps_of(name)
        knobs = (document.get("public") or {}).get("knobs") or []
        problems += style_palettes.check_row(row, document["style"], keeps, maps=maps, knobs=knobs)
        for alias in row.get("aliases", []):
            if alias in aliases or alias in files:
                problems.append(f"{name}: alias {alias} is another style or another alias")
            aliases.add(alias)
        for entry in row.get("palettes", []):
            if entry.get("was") and entry["was"] not in row.get("aliases", []):
                problems.append(f"{name}: palette {entry['colormap']} was {entry['was']}, no alias")
        for shown in row.get("show", []):
            if "keep" not in shown and "location" in shown:
                problems += [f"{name}: {problem}" for problem in check_example(shown, maps)]
                continue
            if "keep" not in shown or "caption" not in shown:
                problems.append(f"{name}: a shown keep is {{keep, caption}}, not {shown}")
                continue
            if shown["keep"] not in keeps:
                problems.append(f"{name}: shows '{shown['keep']}', not in its keeps")
            elif "stack" not in keeps[shown["keep"]]["render"]:
                # The bundle and the parity run draw a shown keep from its stack.
                problems.append(f"{name}: shows '{shown['keep']}', a named-mode baseline keep")
        problems += [f"{name}: {problem}" for problem in check_showcase(row)]
        public = row.get("public")
        if row.get("status") != "publish":
            if public or {"level", "rank", "tier"} & set(row):
                problems.append(f"{name}: a {row.get('status')} mode has a public block or level")
            continue
        if "tier" in row:
            problems.append(f"{name}: tiers are gone (124): a published mode has a level and rank")
        level, rank = row.get("level"), row.get("rank")
        if level not in LEVELS:
            problems.append(f"{name}: a published mode's level is one of {LEVELS}, not {level}")
            continue
        if type(rank) is not int:
            problems.append(f"{name}: rank {rank!r} is not a whole number")
            continue
        ranks[level].append(rank)
        if not row.get("variant") or not public:
            problems.append(f"{name}: a published mode names its variant and public block")
            continue
        if not row.get("show"):
            problems.append(f"{name}: a published mode shows at least one example")
        if public.get("name") in public_names:
            problems.append(f"{name}: public name {public.get('name')} is taken")
        public_names.add(public.get("name"))
        if public.get("palette") not in maps:
            problems.append(f"{name}: no colormap '{public.get('palette')}'")
        knobs = [knob["name"] for knob in (document.get("public") or {}).get("knobs") or []]
        if public.get("knobs") != knobs:
            problems.append(f"{name}: knobs {public.get('knobs')}, the style file's {knobs}")
        low, high = KNOBS
        if not low <= len(knobs) <= high:
            problems.append(f"{name}: {len(knobs)} public knobs, not {low} to {high}")
        if knobs:
            problems += [f"{name}: {problem}" for problem in styles.check_public(document)]
    for level, held in ranks.items():
        if sorted(held) != list(range(1, len(held) + 1)):
            problems.append(f"{level}: ranks {sorted(held)} do not run 1..{len(held)}")
    return problems


def check_reached(catalog: dict[str, Any]) -> list[str]:
    """Each published row's shown keep that its published stack cannot draw ([`unreached`])
    and [`UNREACHED_SHOWN`] does not name; empty when every Example opens at its keep.

    Not part of [`check`] (it costs ~0.4 s, and `load` runs on every read): the fast
    lane's `tests/test_style_catalog.py` runs it, so it fires on the item whose `show`
    first names such a keep, not one website rebake later (089's marbled_pour, 090's
    veil_shards).
    """
    from fractal_wallpapers import style_keeps, styles

    problems = []
    for row in catalog["modes"]:
        if row.get("status") != "publish":
            continue
        name = row["style"]
        document = styles.load(name)
        record = style_keeps.read_record(name)
        keeps = {entry["id"]: entry for entry in record["keeps"]}
        for shown in row.get("show", []):
            keep = keeps.get(shown.get("keep"), {})
            render = keep.get("render", {})
            if keep.get("id") in UNREACHED_SHOWN or render.get("stack") not in record["stacks"]:
                continue
            drawn = {"colormap": render["colormap"], "stack": record["stacks"][render["stack"]]}
            differences = unreached(row, document, drawn)
            if differences:
                problems.append(
                    f"{name}: shows '{keep['id']}', which no palette entry or knob setting of"
                    f" the published stack draws ({differences[0]}; {len(differences)} in"
                    " all): move the stack to it (data/styles/PALETTES.md, the lever rule)"
                    " or show another keep"
                )
    return problems


#: Shown keeps (by keep id) that no palette entry or knob setting of their mode's
#: published stack draws, so the site's Example opens at the defaults instead of the kept
#: picture: the website's `UNREACHED` (`explorer/style.test.mjs`) by keep id, which does
#: not shift when `show` is edited. A new one is Matt's call: move the stack to the kept
#: reading (`data/styles/PALETTES.md`, the lever rule) or show another keep.
UNREACHED_SHOWN = frozenset(
    {
        "style_banded_lines_r1/formulations/f_glints__01_julia-mandelbrot_ac9b1000_banded_lines_rose",  # noqa: E501
        "style_chrome_stars_hairlines_r1/hairline_rays/formulations/w3__r_six__00_julia-mandelbrot_291fb1ab",  # noqa: E501
        "style_cut_paper_poster_r1/paper_layers/formulations/paper_a__p_tia__00_phoenix_fc131a7f",
        "style_flame_veil_chalk_r1/formulations/f_blades_only__01_vj_d3_r1.08_t0.124_whole_flame_veil_chalk",  # noqa: E501
        "style_flame_wisp_amber_resave/redrawn/00_amber__f_close_views__01_vj_d2_r1.08_t0.131_whole_flame_wisp",  # noqa: E501
        "style_flame_wisps_r1/flame_wisp_spark/formulations/spark__f_close_views__01_vj_d2_r1.08_t0.131_whole_flame_wisp_spark",  # noqa: E501
        "style_november_r2/feather_plumes/kept/fp2_stack_2d84_tempest",
        "style_organic_relief_r1/scaled_folds/formulations/f_nocells__01_phoenix-classic_9a93355d_horror_scales",  # noqa: E501
        "style_showcase_try_again_r1/chrome_whorl/c06/chrome_whorl__log__c06",
        "style_showcase_try_again_r1/dew_bloom/c10/dew_bloom__logstill__c10",
        "style_showcase_try_again_r1/dew_bloom/c11/dew_bloom__log__c11",
        "style_showcase_try_again_r1/dew_bloom/c14/dew_bloom__logstill__c14",
        "style_star_eye_r1/formulations/f_fine__01_rg_d3_0.65_0.0_w4.5_star_eye",
        "style_stirred_ink_r1/stirred_ink/locations/loc__01_phoenix_71e305f0_stirred_ink",
        "style_teal_filaments_r1/formulations/f_flame__00_cu_0.285_0.01_0_0_w2.8_teal_filaments",
        "style_tri_mosaic_r1/formulations_a/fo_f_inlay__00_phoenix_fc131a7f_tri_mosaic",
        "style_tri_mosaic_r1/spiral/sp_f_spiral__00_julia-mandelbrot_35b23c31_tri_mosaic",
        "style_webs_clouds_r1/storm_clouds/formulations/scf_ledges",
    }
)


def stale_unreached(catalog: dict[str, Any]) -> list[str]:
    """Each id in [`UNREACHED_SHOWN`] that no longer belongs there: a published row's stack
    now draws it (a new knob reached it), or no published row shows it. All of them at
    once, since one new knob can reach several; the website's `UNREACHED` moves with it."""
    from fractal_wallpapers import styles

    unshown, reached = set(UNREACHED_SHOWN), []
    for row in catalog["modes"]:
        listed = [s for s in row.get("show", []) if s.get("keep") in UNREACHED_SHOWN]
        if row.get("status") != "publish" or not listed:
            continue
        document = styles.load(row["style"])
        for shown in shown_of(row):
            if shown.get("keep") in unshown:
                unshown.discard(shown["keep"])
                if not unreached(row, document, shown):
                    reached.append(f"{row['style']}: '{shown['keep']}' is reached now")
    return reached + [f"'{keep}' is shown by no published row" for keep in sorted(unshown)]


def knob_check(row: dict[str, Any], document: dict[str, Any]) -> dict[str, Any]:
    """What someone writing a mode's knobs reads after each edit: `problems` ([`check`] and
    [`check_reached`] on the one row, its knobs taken from the style file, so a knob is
    checked before the catalog names it) and per knob its `readings`, the settings its
    shown keeps and its palette entries sit at, which its range has to hold."""
    from fractal_wallpapers import style_keeps, style_palettes, styles

    knobs = (document.get("public") or {}).get("knobs") or []
    if any(styles.knob_shape(knob) is not None for knob in knobs):
        return {"problems": [], "readings": {}}  # `styles.check_public` names what is wrong
    row = dict(row)
    if row.get("public") or row.get("status") == "publish":
        row["public"] = {**(row.get("public") or {}), "knobs": [k["name"] for k in knobs]}
    if "rank" in row:
        row["rank"] = 1  # alone in its level: its place among the others is not asked
    alone = {"schema": SCHEMA, "modes": [row]}
    problems = check(alone) + check_reached(alone)
    record = style_keeps.read_record(row["style"])
    keeps = {entry["id"]: entry["render"] for entry in record["keeps"]}
    stacks = [
        record["stacks"][keeps[shown["keep"]]["stack"]]
        for shown in row.get("show", [])
        if keeps.get(shown.get("keep"), {}).get("stack") in record["stacks"]
    ]
    readings = {}
    for knob in knobs:
        pointer, scale, offset = styles.knob_targets(knob)[0]
        members = [found[0] for stack in stacks if (found := styles.targets(stack, pointer))]
        values = [node[key] for node, key in members]
        entries = row.get("palettes", [])
        readings[knob["name"]] = {
            "shown": sorted(
                {
                    round(styles.knob_setting(value, scale, offset), 4)
                    for value in values
                    if isinstance(value, int | float) and not isinstance(value, bool)
                }
            ),
            "entries": sorted(
                {
                    round(reading, 4)
                    for entry in entries
                    for reading in style_palettes.knob_readings(
                        document["style"], entry.get("values") or {}, knob
                    )
                }
            ),
        }
    return {"problems": problems, "readings": readings}


def _as_read(stack: dict[str, Any]) -> dict[str, Any]:
    """A stack as the site compares it: each layer's `blend` ("normal") and `opacity`
    (1.0), and each post stage's `opacity` (1.0), filled where left out. A knob on a post
    stage's `opacity` (cube_facets' `facets`) spells the default a draft never did. The
    defaults are `style_palettes.DEFAULTED`, the engine's own."""
    import copy

    from fractal_wallpapers.style_palettes import DEFAULTED

    stack = copy.deepcopy(stack)
    layers = stack.get("layers")
    for layer in layers if isinstance(layers, list) else []:
        for member, default in DEFAULTED.items():
            layer.setdefault(member, default)
    post = stack.get("post")
    for stage in post if isinstance(post, list) else []:
        if isinstance(stage, dict):
            stage.setdefault("opacity", DEFAULTED["opacity"])
    return stack


def _differences(ours: Any, theirs: Any, path: str = "") -> list[str]:
    """Each pointer where two stacks differ, numbers compared exactly as the site does."""
    if isinstance(ours, dict) and isinstance(theirs, dict):
        out = []
        for key in sorted(set(ours) | set(theirs)):
            if key not in ours or key not in theirs:
                out.append(f"{path}/{key} only in the {'keep' if key in theirs else 'stack'}")
            else:
                out += _differences(ours[key], theirs[key], f"{path}/{key}")
        return out
    if isinstance(ours, list) and isinstance(theirs, list) and len(ours) == len(theirs):
        pairs = enumerate(zip(ours, theirs, strict=True))
        return [d for i, (a, b) in pairs for d in _differences(a, b, f"{path}/{i}")]
    if ours == theirs:
        return []
    return [f"{path}: {json.dumps(theirs)[:40]}, not {json.dumps(ours)[:40]}"]


def unreached(row: dict[str, Any], document: dict[str, Any], shown: dict[str, Any]) -> list[str]:
    """Where a shown keep's stack differs from every way the site can draw it; empty when
    an entry plus an in-range knob setting rebuilds it (the keep is *reached*).

    A Python twin of the website's `exampleCustom` (`explorer/style.js`): the entry for
    the keep's map (else the default) on the published stack, `tone` dropped when the keep
    drew none, then each knob set from the keep's value at its first target when that is
    in range. It ignores projection knobs, which no published mode carries.
    """
    from fractal_wallpapers import style_palettes, styles

    entry = style_palettes.entry_for(row, shown["colormap"]) or row["palettes"][0]
    base = style_palettes.apply(document["style"], entry.get("values") or {})
    keep = {**shown["stack"], "name": document["style"]["name"]}
    if "tone" not in keep:
        base.pop("tone", None)

    def first(stack: dict[str, Any], pointer: str) -> Any:
        found = styles.targets(stack, pointer)
        return found[0][0][found[0][1]] if found else None

    settings = {}
    for knob in (document.get("public") or {}).get("knobs") or []:
        pointer, scale, offset = styles.knob_targets(knob)[0]
        theirs = first(keep, pointer)
        if isinstance(theirs, bool) or not isinstance(theirs, int | float):
            continue
        if theirs != first(base, pointer):
            value = styles.knob_setting(theirs, scale, offset)
            if knob["range"][0] <= value <= knob["range"][1]:
                settings[knob["name"]] = value
    turned = styles.with_knobs({**document, "style": base}, settings)["style"]
    return _differences(_without_dropped(_as_read(turned), keep), _as_read(keep))


def _without_dropped(turned: dict[str, Any], keep: dict[str, Any]) -> dict[str, Any]:
    """`turned` less the layers its entry drops (`opacity` 0) when the keep was drawn
    without them: an entry writes a layer a reading left out as its opacity at 0
    (`style_palettes.values_between`), which draws the same picture. Only when that
    many layers are missing from the keep, and the rest then line up."""
    ours, theirs = turned.get("layers"), keep.get("layers")
    if not isinstance(ours, list) or not isinstance(theirs, list) or len(theirs) >= len(ours):
        return turned
    kept = [layer for layer in ours if layer.get("opacity") != 0]
    if len(kept) != len(theirs):
        return turned
    return {**turned, "layers": kept}


#: A `showcase` reading's fields; `passes` and `item` are required.
SHOWCASE_FIELDS = {"passes", "item", "note", "held"}

#: The showcase's locations: a mode passes at most this many.
SHOWCASE_CELLS = 10


def check_showcase(row: dict[str, Any]) -> list[str]:
    """A row's showcase reading: a published mode's, its passes 0 to 10, and held when 0."""
    showcase = row.get("showcase")
    if showcase is None:
        return []
    if not isinstance(showcase, dict) or not {"passes", "item"} <= set(showcase):
        return [f"a showcase reading is {{passes, item, ...}}, not {showcase}"]
    problems = []
    if set(showcase) - SHOWCASE_FIELDS:
        problems.append(f"showcase fields {sorted(set(showcase) - SHOWCASE_FIELDS)} are unknown")
    passes = showcase["passes"]
    if type(passes) is not int or not 0 <= passes <= SHOWCASE_CELLS:
        problems.append(f"showcase passes {passes!r} is not 0 to {SHOWCASE_CELLS}")
    elif passes == 0 and not showcase.get("held"):
        problems.append("a mode with no showcase pass is deleted unless held (Matt's ruling)")
    if row.get("status") != "publish":
        problems.append("only a published mode has a showcase reading")
    return problems


def check_example(shown: dict[str, Any], maps: Any) -> list[str]:
    """A shown example (a draft's location in place of a keep)."""
    problems = []
    if not shown.get("caption"):
        problems.append(f"an example has a caption: {shown}")
    location = shown.get("location")
    if not isinstance(location, dict) or not {"family", "viewport"} <= set(location):
        problems.append("an example's location is a {family, viewport, maxiter} record")
    if shown.get("colormap") not in maps:
        problems.append(f"an example's colormap {shown.get('colormap')} is not in the library")
    picture = shown.get("picture", "")
    if picture and (Path(picture).is_absolute() or "\\" in picture):
        problems.append(f"an example's picture is repo-relative with /: {picture}")
    return problems


def shown_of(row: dict[str, Any]) -> list[dict[str, Any]]:
    """Each picture a row shows, as a page opens it: `{caption, location, colormap, stack}`
    (`keep` too for a keep), a keep's own render record or an example's draft.

    An example draws the mode's own stack.
    """
    from fractal_wallpapers import style_keeps, styles

    keeps = keeps_of(row["style"])
    stacks = style_keeps.read_record(row["style"])["stacks"]
    out = []
    for shown in row.get("show", []):
        if "keep" in shown:
            render = keeps[shown["keep"]]["render"]
            out.append(
                {
                    "keep": shown["keep"],
                    "caption": shown["caption"],
                    "location": render["location"],
                    "colormap": render["colormap"],
                    # The stack the keep was drawn with, which an earlier round's keep may
                    # have drawn before the published stack settled.
                    "stack": stacks[render["stack"]],
                }
            )
        else:
            out.append(
                {
                    "caption": shown["caption"],
                    "location": shown["location"],
                    "colormap": shown["colormap"],
                    "stack": styles.load(row["style"])["style"],
                }
            )
    return out


def check_references(row: dict[str, Any]) -> list[str]:
    """A row's `references`: file names, no repeats, the style's own first, and every
    palette entry's reference among them."""
    names = row.get("references")
    if not isinstance(names, list) or not all(isinstance(n, str) and n for n in names):
        return ["references is a list of reference file names (README's *The catalog*)"]
    problems = []
    if not names or names[0] != row.get("reference"):
        problems.append(f"references starts {names[:1]}, not the style's {row.get('reference')}")
    if len(set(names)) != len(names):
        problems.append("references names one file twice")
    problems += [
        f"a path in references: {n}" for n in names if "/" in n or "\\" in n
    ]  # names only: the folder is the style file's
    for entry in row.get("palettes", []):
        if entry.get("reference") and entry["reference"] not in names:
            problems.append(
                f"palette {entry['colormap']}'s reference {entry['reference']} is not in references"
            )
    return problems


def triage_id(name: str) -> str:
    """A reference file's row id in a triage picker: its stem lowercased, each character
    other than a letter or digit an underscore (`fish-head-25.jpg` is `fish_head_25`)."""
    stem = Path(name).stem.lower()
    return "".join(ch if ch.isascii() and ch.isalnum() else "_" for ch in stem)


def named_references(catalog: dict[str, Any]) -> dict[str, list[str]]:
    """Every reference file the catalog names, and the modes naming it."""
    found: dict[str, list[str]] = {}
    for row in catalog["modes"]:
        for name in row.get("references", []):
            found.setdefault(name, []).append(row["style"])
    return found


def unused_references(choices: Path, catalog: dict[str, Any]) -> list[dict[str, str]]:
    """A triage picker's `yes` rows that no catalog row names, in the choices' order:
    each `{id, file, picture}` when its manifest is readable, `file` the picker row's
    label and `picture` its thumbnail's path (the row's first option image, beside the
    manifest); both `""` when the manifest is not. An untried reference is often not in
    `style-refs/` yet: its original is in the wallpaper folder the triage was drawn from,
    copied into `style-refs/` before a style names it."""
    try:
        document = json.loads(choices.read_text(encoding="utf-8"))
        rows = document["rows"]
    except (OSError, ValueError, KeyError, TypeError) as unreadable:
        raise CatalogError(f"cannot read the choices {choices}: {unreadable}") from None
    labels: dict[str, str] = {}
    pictures: dict[str, str] = {}
    manifest = document.get("manifest")
    if manifest:
        # Written from the folder above the checkouts (`<repo>/artifacts/pickers/...`).
        from fractal_wallpapers.paths import repo_root

        path = repo_root().parent / manifest
        try:
            for row in json.loads(path.read_text(encoding="utf-8"))["rows"]:
                labels[row["id"]] = row.get("label", "")
                options = row.get("options") or [{}]
                if options[0].get("image"):
                    pictures[row["id"]] = str(path.parent / options[0]["image"])
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            labels, pictures = {}, {}
    used = {triage_id(name) for name in named_references(catalog)}
    return [
        {
            "id": row["id"],
            "file": labels.get(row["id"], ""),
            "picture": pictures.get(row["id"], ""),
        }
        for row in rows
        if row.get("key") == "yes" and row["id"] not in used
    ]


#: `style refs --unused --sheet`'s layout: at most thirty thumbnails to a sheet (the rows
#: split evenly over as few sheets as hold them), six across at
#: 320 wide, a JPEG of about a megabyte or less, small enough to open over a file bridge.
UNUSED_PER_SHEET = 30
UNUSED_COLUMNS = 6
UNUSED_TILE_WIDTH = 320
UNUSED_LIST = "unused.txt"
UNUSED_SHEET = "unused-{:02d}.jpg"


def unused_sheets(rows: list[dict[str, str]], folder: Path) -> dict[str, Any]:
    """Write `rows` (from `unused_references`) into `folder` as captioned contact sheets
    (`unused-01.jpg`, ...; each file's name under its thumbnail) and `unused.txt`, one
    `<id>\\t<file>` line per row. Sheets from an earlier, longer run are deleted first.
    A row with no thumbnail is listed and marked, never drawn."""
    from fractal_wallpapers import style_sheet
    from fractal_wallpapers.paths import writing_path

    folder.mkdir(parents=True, exist_ok=True)
    for stale in folder.glob(UNUSED_SHEET.replace("{:02d}", "*")):
        stale.unlink()
    drawn = [row for row in rows if row["picture"] and Path(row["picture"]).is_file()]
    missing = [row for row in rows if row not in drawn]
    sheets = []
    count = -(-len(drawn) // UNUSED_PER_SHEET)  # at most thirty each, split evenly
    for index in range(count):
        chunk = drawn[index * len(drawn) // count : (index + 1) * len(drawn) // count]
        out = folder / UNUSED_SHEET.format(len(sheets) + 1)
        style_sheet.contact_sheet(
            [Path(row["picture"]) for row in chunk],
            out,
            columns=UNUSED_COLUMNS,
            width=UNUSED_TILE_WIDTH,
            names=[row["file"] or row["id"] for row in chunk],
        )
        sheets.append(out)
    listing = folder / UNUSED_LIST
    scratch = writing_path(listing)
    with scratch.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            mark = "\t(no thumbnail)" if row in missing else ""
            handle.write(f"{row['id']}\t{row['file']}{mark}\n")
    scratch.replace(listing)
    return {"sheets": sheets, "list": listing, "drawn": len(drawn), "missing": len(missing)}


#: Beside a picker page's thumbnails (`style_levels.py`, `style_wallpapers.py`): which
#: source and stamp each was shrunk from, so a rebuild redraws only what changed.
SOURCES_FILE = "sources.json"


def shrink(source: Path, target: Path, width: int, drawn: dict[str, str]) -> bool:
    """A JPEG of `source` at most `width` wide; False when `drawn` says it is current."""
    from PIL import Image

    if not source.is_file():
        raise CatalogError(f"no picture at {source}")
    stamp = f"{source.as_posix()}@{source.stat().st_mtime_ns}"
    current = drawn.get(target.name) == stamp and target.is_file()
    drawn[target.name] = stamp
    if current:
        return False
    with Image.open(source) as image:
        image = image.convert("RGB")
        if image.width > width:
            image = image.resize((width, round(image.height * width / image.width)), Image.LANCZOS)
        image.save(target, "JPEG", quality=JPEG_QUALITY, optimize=True)
    return True
