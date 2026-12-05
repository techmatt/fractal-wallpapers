"""The wallpaper picker: full-screen wallpapers drawn in the custom modes, kept or not.

A wallpaper round draws a few full-screen finals per mode (2560x1440) into
`fractal-drive-sync/wallpapers-custom/<mode>/`, each folder holding its pictures and a
render log (`style_picker.py`'s row, plus the seed and draft that reproduce it). This
builds the page Matt keeps them on: one section per mode, in level then rank order, each
final shown large and opened full screen on a click, nothing selected.

conductor's generic picker shows a row's options side by side and nothing full screen,
which is no way to judge a wallpaper, so the page and its server live here (as the level
picker's do, `style_levels.py`), and Save writes the generic choices file's shape for
`"kind": "many"` rows:

    {"name": "<round>", "title": "...", "manifest": "<repo>/<folder>/cards.json",
     "saved_at": "<ISO stamp with zone>", "changed": n, "notes": n,
     "rows": [{"id": "<mode>", "keys": ["<kept picture's key>", ...],
               "changed": true, "note": ""}]}

Every card appears once, in card order; `keys` are a subset of the card's own keys, in
card order. `read` is the one reader and holds a file to that.

`build` writes `cards.json` and a thumbnail per picture into the picker folder; `serve`
serves the page on `127.0.0.1`, each picture by index into `cards.json` (no part of a
URL is ever joined to a path); Save writes `<round>.choices.json` into the planner's picks
folder (`style_levels.control_picks()`) or `--picks`. Run `serve` from the main checkout;
conductor's run target for it lives in its `conductor.toml` (`serve --no-open --port <a
port in the project's block>`), never here.

Rounds. `ROUNDS` lists every round, oldest first; each verb acts on the newest unless
`--round` names another, so the one run target always opens the latest round and an
older one stays a flag away. A log row names its round (`"round"`; 131's rows carry none
and are `ROUNDS[0]`), so two rounds can share a mode's folder. `keep` moves a saved
round's kept finals into `fractal-drive-sync/final-wallpapers/` and rebuilds that round's
cards, which read the kept folder too: an old round still shows every final it showed,
kept ones from their new home.

The kept folder is what goes on a desktop: a JPG of every kept final at its top (full
size, quality 95, no chroma subsampling), the PNG masters in `png/`, and one render log
at the top whose rows name the masters (each keeping its round). `keep` ends by writing
any JPG not yet there, and moves a master it finds at the top (the layout before JPGs)
into `png/`, so a re-run finishes either half.
"""

from __future__ import annotations

import datetime
import http.server
import json
from pathlib import Path
from typing import Any, NamedTuple

from fractal_wallpapers.paths import drive_sync, under
from fractal_wallpapers.style_levels import LEVELS, choices_path, control_picks


class Round(NamedTuple):
    """A round's name (its folder under `artifacts/pickers/`, its choices file's stem)."""

    name: str
    title: str


#: Every round, oldest first: the last is the one a bare verb acts on.
ROUNDS = (
    Round("great_wallpapers_r1", "Great-mode wallpapers: keep the ones worth a desktop"),
    Round("good_wallpapers_r1", "Good-mode wallpapers: keep the ones worth a desktop"),
)

#: The newest round's name.
NAME = ROUNDS[-1].name

#: The finals' folder in `fractal-drive-sync/`, one subfolder per mode.
FINALS_NAME = "wallpapers-custom"

#: Where kept finals go in `fractal-drive-sync/`: their JPGs and one render log.
KEPT_NAME = "final-wallpapers"

#: The kept folder's subfolder holding the PNG masters its log's rows name.
MASTERS_NAME = "png"

#: A kept JPG: quality 95 with 4:4:4 chroma (PIL's `subsampling=0`), since a fractal's
#: fine colored detail is what 4:2:0 smears.
KEPT_JPEG_QUALITY = 95

#: The render log in each mode's folder (`style_picker.LOG_NAME`).
LOG_NAME = "renders.jsonl"

CARDS_FILE = "cards.json"

#: Thumbnail width: the page shows three across a 1920 screen, sharp at 1x.
THUMB_WIDTH = 960

SCHEMA = 1

#: The page, beside this module (declared in pyproject's package-data).
PAGE_FILE = Path(__file__).with_name("style_wallpapers.html")

#: What a full picture is served as, by suffix.
CONTENT_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}


class WallpapersError(ValueError):
    """Cards that cannot be built, or a choices file that does not read back."""


def finals_root() -> Path:
    """Where a round's finals are: `fractal-drive-sync/wallpapers-custom/`."""
    return drive_sync() / FINALS_NAME


def kept_root() -> Path:
    """Where kept finals go: `fractal-drive-sync/final-wallpapers/`."""
    return drive_sync() / KEPT_NAME


def round_named(name: str | None = None) -> Round:
    """The round called `name`, or the newest; a `WallpapersError` naming the rounds if none."""
    if name is None:
        return ROUNDS[-1]
    for known in ROUNDS:
        if known.name == name:
            return known
    raise WallpapersError(f"no round {name!r}: the rounds are {[r.name for r in ROUNDS]}")


def round_of(row: dict[str, Any]) -> str:
    """The round a log row was drawn for: 131's rows name none and are the first."""
    return row.get("round") or ROUNDS[0].name


def picker_folder(name: str = NAME) -> Path:
    """Where a round's cards and thumbnails go (never git), on the tier `pickers` is on."""
    return under("pickers", name)


def caption(row: dict[str, Any]) -> str:
    """One line under a picture: its map, family and knobs, from its render log row."""
    family = (row.get("location") or {}).get("family") or {}
    kind = family.get("kind", "?")
    degree = family.get("degree")
    place = f"{kind}{degree}" if degree and kind != "mandelbrot" else kind
    knobs = row.get("knobs") or {}
    turned = ", ".join(
        f"{name} {value:g}" if isinstance(value, int | float) else f"{name} {value}"
        for name, value in sorted(knobs.items())
    )
    return " · ".join(part for part in (row.get("colormap", "?"), place, turned) if part)


def mode_order(catalog: dict[str, Any]) -> list[dict[str, Any]]:
    """Published rows, level then rank: the order the site shows them in."""
    rows = [row for row in catalog["modes"] if row.get("status") == "publish"]
    return sorted(
        rows,
        key=lambda row: (
            LEVELS.index(row["level"]) if row.get("level") in LEVELS else len(LEVELS),
            row.get("rank") or 0,
        ),
    )


def logged_rows(folder: Path) -> dict[str, dict[str, Any]]:
    """A folder's render log by picture name, or a `WallpapersError` naming the log."""
    from fractal_wallpapers.style_picker import read_log

    try:
        return read_log(folder)
    except (ValueError, KeyError) as unreadable:
        raise WallpapersError(f"{folder / LOG_NAME} does not read: {unreadable}") from None


def cards(
    catalog: dict[str, Any], root: Path, name: str = NAME, kept: Path | None = None
) -> list[dict[str, Any]]:
    """One card per published mode with finals of round `name`, its finals in key order.

    A mode's finals are its folder under `root` plus its rows in the kept folder (`kept`,
    `fractal-drive-sync/final-wallpapers/` by default), each logged for the round. The logs
    decide which modes appear (a round draws only the modes it is about); the catalog
    decides their order and labels.
    """
    kept = kept_root() if kept is None else kept
    kept_rows = logged_rows(kept)
    out = []
    for row in mode_order(catalog):
        style = row["style"]
        found = [(root / style, entry) for entry in logged_rows(root / style).values()]
        found += [
            (kept / MASTERS_NAME, entry)
            for entry in kept_rows.values()
            if entry.get("style") == style
        ]
        found = [(folder, entry) for folder, entry in found if round_of(entry) == name]
        if not found:
            continue
        stems = [Path(entry["picture"]).stem for _, entry in found]
        if len(set(stems)) != len(stems):
            raise WallpapersError(f"{style}: two finals share a name but for the suffix")
        pictures = sorted(
            (
                {
                    "key": Path(entry["picture"]).stem,
                    "full": (folder / entry["picture"]).as_posix(),
                    "caption": caption(entry),
                }
                for folder, entry in found
            ),
            key=lambda picture: picture["key"],
        )
        public = (row.get("public") or {}).get("name")
        count = f"{len(pictures)} final" + ("" if len(pictures) == 1 else "s")
        out.append(
            {
                "id": style,
                "label": f"{style} ({public})" if public else style,
                "note": f"{row.get('level', '?')} #{row.get('rank', '?')} · {count}",
                "pictures": pictures,
            }
        )
    return out


def build(
    folder: Path,
    root: Path | None = None,
    catalog: dict[str, Any] | None = None,
    name: str = NAME,
    kept: Path | None = None,
) -> dict[str, Any]:
    """Write round `name`'s cards and their thumbnails into `folder`; what was written."""
    from fractal_wallpapers import style_catalog

    chosen = round_named(name)
    catalog = catalog or style_catalog.load()
    built = cards(catalog, root or finals_root(), chosen.name, kept)
    if not built:
        raise WallpapersError(f"no final of {chosen.name} logged under {root or finals_root()}")
    every = [picture["full"] for card in built for picture in card["pictures"]]
    missing = [full for full in every if not Path(full).is_file()]
    if missing:
        raise WallpapersError(f"{len(missing)} logged finals are missing, first {missing[0]}")
    thumbs = folder / "thumbs"
    thumbs.mkdir(parents=True, exist_ok=True)
    sources = thumbs / style_catalog.SOURCES_FILE
    drawn = json.loads(sources.read_text(encoding="utf-8")) if sources.is_file() else {}
    fresh = 0
    for card in built:
        for picture in card["pictures"]:
            target = thumbs / f"{card['id']}__{picture['key']}.jpg"
            fresh += style_catalog.shrink(Path(picture["full"]), target, THUMB_WIDTH, drawn)
            picture["thumb"] = f"thumbs/{target.name}"
    with sources.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(drawn, indent=1, sort_keys=True) + "\n")
    document = {"schema": SCHEMA, "name": chosen.name, "title": chosen.title, "cards": built}
    with (folder / CARDS_FILE).open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(document, indent=1, ensure_ascii=False) + "\n")
    return {
        "folder": folder,
        "cards": len(built),
        "pictures": sum(len(card["pictures"]) for card in built),
        "thumbs_drawn": fresh,
    }


def load_cards(folder: Path) -> dict[str, Any]:
    path = folder / CARDS_FILE
    if not path.is_file():
        raise WallpapersError(f"no cards at {path}: run `style wallpapers build` first")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError as unreadable:
        raise WallpapersError(f"{path} is not JSON ({unreadable}): build again") from None


def check_rows(rows: Any, document: dict[str, Any]) -> list[str]:
    """What is wrong with saved rows against the cards; empty when they read back."""
    if not isinstance(rows, list):
        return ["rows is not a list"]
    ids = [card["id"] for card in document["cards"]]
    if [row.get("id") if isinstance(row, dict) else None for row in rows] != ids:
        return ["rows must name every card once, in card order"]
    problems = []
    for row, card in zip(rows, document["cards"], strict=True):
        order = [picture["key"] for picture in card["pictures"]]
        keys = row.get("keys")
        if not isinstance(keys, list) or any(key not in order for key in keys):
            problems.append(f"{card['id']}: keys {keys!r} are not the card's own")
        elif keys != [key for key in order if key in keys]:
            problems.append(f"{card['id']}: keys are not once each, in card order")
    return problems


def choices(document: dict[str, Any], body: Any) -> dict[str, Any]:
    """The choices file a page's save body makes, or a `WallpapersError` naming why not.

    `changed` means what it means in every choices file: differs from the default,
    nothing selected, so a row is changed exactly when it keeps something.
    """
    if not isinstance(body, dict) or not isinstance(body.get("rows", []), list):
        raise WallpapersError("the body is not a JSON object with a rows list")
    by_id = {row.get("id"): row for row in body.get("rows", []) if isinstance(row, dict)}
    rows = []
    for card in document["cards"]:
        sent = by_id.get(card["id"], {})
        asked = sent.get("keys") or []
        if not isinstance(asked, list):
            raise WallpapersError(f"{card['id']}: keys is not a list")
        keys = [picture["key"] for picture in card["pictures"] if picture["key"] in asked]
        unknown = [key for key in asked if key not in keys]
        if unknown:
            raise WallpapersError(f"{card['id']}: {unknown} are not its pictures")
        note = str(sent.get("note") or "").strip()[:4000]
        rows.append({"id": card["id"], "keys": keys, "changed": bool(keys), "note": note})
    return {
        "name": document["name"],
        "title": document["title"],
        "manifest": manifest_ref(document["name"]),
        "saved_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "changed": sum(row["changed"] for row in rows),
        "notes": sum(bool(row["note"]) for row in rows),
        "rows": rows,
    }


def manifest_ref(name: str) -> str:
    """The cards file as `<checkout>/<path>`, the way a choices file names its manifest."""
    from fractal_wallpapers.paths import repo_root

    cards_file = picker_folder(name) / CARDS_FILE
    try:
        return cards_file.relative_to(repo_root().parent).as_posix()
    except ValueError:  # the pickers tier is on another drive
        return cards_file.as_posix()


def read(path: Path, folder: Path | None = None) -> dict[str, list[str]]:
    """A saved round as `{mode: [kept keys]}`, held to the cards it was saved against."""
    if not path.is_file():
        raise WallpapersError(f"no choices at {path}")
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as unreadable:
        raise WallpapersError(f"{path.name} is not JSON: {unreadable}") from None
    if not isinstance(saved, dict):
        raise WallpapersError(f"{path.name} is not a choices file")
    document = load_cards(folder or picker_folder(saved.get("name", NAME)))
    problems = check_rows(saved.get("rows"), document)
    if problems:
        raise WallpapersError(f"{path.name} does not read back: " + "; ".join(problems))
    return {row["id"]: row["keys"] for row in saved["rows"]}


def write_log(folder: Path, rows: dict[str, dict[str, Any]]) -> None:
    """Rewrite a folder's render log as `rows`, built beside and swapped in."""
    from fractal_wallpapers.paths import writing_path

    path = folder / LOG_NAME
    scratch = writing_path(path)
    with scratch.open("w", encoding="utf-8", newline="\n") as handle:
        for picture in sorted(rows):
            handle.write(json.dumps(rows[picture], ensure_ascii=False) + "\n")
    scratch.replace(path)


def keep(
    kept_keys: dict[str, list[str]], name: str, root: Path | None = None, kept: Path | None = None
) -> dict[str, int]:
    """Move round `name`'s kept finals and their log rows into the kept folder.

    `kept_keys` is `read`'s answer. Each final moves with its row (the row gaining its
    round, so the kept log says where every picture came from); the row is written to the
    kept log before the picture moves and leaves the mode's log after, so a run killed
    midway leaves the row in both logs, which `cards` refuses until `keep` runs again: a
    re-run finishes the move, never duplicating a row. A final already moved is counted,
    not moved again; one in neither place refuses. The masters go to the kept folder's
    `png/`, and `jpgs` then writes the JPGs: `jpg` in the answer counts those written.
    """
    from fractal_wallpapers.style_picker import append_log

    root = root or finals_root()
    kept = kept_root() if kept is None else kept
    (kept / MASTERS_NAME).mkdir(parents=True, exist_ok=True)
    masters(kept)
    moved = already = 0
    for style, keys in kept_keys.items():
        held = logged_rows(root / style)
        by_key = {Path(picture).stem: picture for picture in held}
        for key in keys:
            picture = by_key.get(key)
            if picture is None or round_of(held[picture]) != name:
                if any(Path(p).stem == key for p in logged_rows(kept)):
                    already += 1
                    continue
                raise WallpapersError(f"{style}: kept final {key} is in no log of round {name}")
            source, target = root / style / picture, kept / MASTERS_NAME / picture
            if not source.exists() and not target.exists():
                raise WallpapersError(f"{style}: kept final {picture} has no picture")
            row = held.pop(picture)
            if picture not in logged_rows(kept):
                if target.exists():
                    raise WallpapersError(f"{target} already exists: not overwriting it")
                append_log([{**row, "round": name}], kept)
            if source.exists():
                if target.exists():
                    raise WallpapersError(f"{target} already exists: not overwriting it")
                source.replace(target)
            write_log(root / style, held)
            moved += 1
    return {"moved": moved, "already": already, "jpg": jpgs(kept)}


def masters(kept: Path) -> int:
    """Move each logged master still at the kept folder's top into `png/`; how many."""
    moved = 0
    for picture in logged_rows(kept):
        top, home = kept / picture, kept / MASTERS_NAME / picture
        if top.is_file() and top.suffix.lower() == ".png":
            if home.exists():
                raise WallpapersError(f"{picture} is both at {kept} and in {home.parent}")
            home.parent.mkdir(parents=True, exist_ok=True)
            top.replace(home)
            moved += 1
    return moved


def jpgs(kept: Path) -> int:
    """Write the JPG of each logged master that has none at the kept folder's top; how many.

    Full size, `KEPT_JPEG_QUALITY`, 4:4:4; built beside and swapped in, so a killed run
    leaves no half JPG under the final name.
    """
    from PIL import Image

    from fractal_wallpapers.paths import writing_path

    written = 0
    for picture in logged_rows(kept):
        master = kept / MASTERS_NAME / picture
        target = kept / f"{Path(picture).stem}.jpg"
        if target.is_file():
            continue
        if not master.is_file():
            raise WallpapersError(f"{picture} is logged in {kept} but has no master in png/")
        scratch = writing_path(target)
        with Image.open(master) as image:
            image.convert("RGB").save(
                scratch, "JPEG", quality=KEPT_JPEG_QUALITY, subsampling=0, optimize=True
            )
        scratch.replace(target)
        written += 1
    return written


class Handler(http.server.BaseHTTPRequestHandler):
    """The page, its cards (with the last save), pictures by index, and Save."""

    server: Server

    def log_message(self, format, *args) -> None:  # noqa: A002 - the base class's name
        pass

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, obj: Any) -> None:
        self._send(code, json.dumps(obj).encode("utf-8"), "application/json")

    def _picture(self, parts: list[str]) -> Path | None:
        kind, card, index = parts
        if kind not in ("thumb", "full") or not card.isdigit() or not index.isdigit():
            return None
        listed = self.server.document["cards"]
        if int(card) >= len(listed) or int(index) >= len(listed[int(card)]["pictures"]):
            return None
        picture = listed[int(card)]["pictures"][int(index)]
        return Path(picture["full"]) if kind == "full" else self.server.folder / picture["thumb"]

    def do_GET(self) -> None:
        parts = [part for part in self.path.split("/") if part]
        if not parts:
            return self._send(200, PAGE_FILE.read_bytes(), "text/html; charset=utf-8")
        if parts == [CARDS_FILE]:
            return self._json(200, self.server.document | {"saved": self.server.saved()})
        if len(parts) == 3:
            path = self._picture(parts)
            ctype = CONTENT_TYPES.get(path.suffix.lower()) if path is not None else None
            if path is not None and ctype and path.is_file():
                return self._send(200, path.read_bytes(), ctype)
        self._send(404, b"not found", "text/plain")

    def do_POST(self) -> None:
        if self.path != "/save" or self.headers.get("Content-Type") != "application/json":
            return self._send(404, b"not found", "text/plain")
        length = self.headers.get("Content-Length") or ""
        if not length.isdigit() or int(length) > 1_000_000:
            return self._json(400, {"error": "a body needs a Content-Length of at most 1 MB"})
        try:
            written = choices(self.server.document, json.loads(self.rfile.read(int(length))))
        except ValueError as refusal:  # bad JSON, or a WallpapersError naming the rows
            return self._json(400, {"error": str(refusal)})
        with self.server.target.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(written, indent=1, ensure_ascii=False) + "\n")
        self._json(200, {"saved_at": written["saved_at"], "path": str(self.server.target)})


class Server(http.server.ThreadingHTTPServer):
    """One round's page on `127.0.0.1`; saves one at a time, to `target`."""

    def __init__(self, folder: Path, port: int, picks: Path | None = None):
        self.folder = folder
        self.document = load_cards(folder)
        self.target = choices_path(self.document["name"], picks or control_picks())
        if not self.target.parent.is_dir():
            raise WallpapersError(f"no picks folder at {self.target.parent}: pass --picks")
        super().__init__(("127.0.0.1", port), Handler)
        self.daemon_threads = True

    def saved(self) -> dict[str, Any] | None:
        if not self.target.is_file():
            return None
        try:
            saved = json.loads(self.target.read_text(encoding="utf-8"))
        except ValueError:
            return None
        # A file of another shape is ignored, as conductor ignores one: the page opens empty.
        ok = isinstance(saved, dict) and isinstance(saved.get("rows"), list)
        return saved if ok else None

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}/"
