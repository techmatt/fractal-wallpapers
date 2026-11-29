"""The level picker: Matt puts every published mode in a level, then orders each level.

Every published mode is **Custom**, at one of three levels, shown on the site as the
sub-groups "Custom: Great", "Custom: Good" and "Custom: Okay" in that order, each mode's
place inside its level Matt's (`docs/rulings.md`). This builds the page he sets them on.

conductor's generic picker cannot ask this: its rows pick one image or keep some, and its
save holds a key per row, never an order. So the page and its server live here, and the
save is the generic choices file's shape with a level and a rank on each row:

    {"name": "<picker>", "title": "...", "manifest": "<repo>/<folder>/cards.json",
     "saved_at": "<ISO stamp with zone>", "changed": n, "notes": 0,
     "rows": [{"id": "<mode>", "key": "great", "level": "great", "rank": 1,
               "changed": true, "note": ""}]}

Every card appears once, in card order; `level` is one of `LEVELS` or null (not yet
labelled, `rank` null too), and the ranks inside a level run 1..n. `read` is the one
reader, and holds a file to that.

**A card is one published mode, showing only its accepted pictures**: the keeps Matt
picked in a showcase picker (`showcase_g<N>`, and the try-again round that re-worked five
modes), the up-to-ten per mode that became its keeps and Examples. A keep from any other
round (a style's own round one, a rekeep) is left off, and so is every showcase tile he
did not pick, which was never kept.

`build` writes `cards.json` and a thumbnail per picture into the picker folder; `serve`
serves the page on `127.0.0.1`, each picture by index into `cards.json` (no part of a URL
is ever joined to a path), and Save writes `<picker>.choices.json` into the planner's
picks folder (`control_picks()`, where every picker's choices land, so the item after
reads it there), or into `--picks`. `read` reads it back from the same place.

`land` writes the read-back round onto the catalog: each published row's `level` and
`rank` (`style_catalog.py`'s docstring), a mode merged away since the round closing up its
level ([`land`]).

Run `serve` from the main checkout, whose sibling `fractals-control/` is the planner's: a
worktree's parent holds no picks folder, and `serve` refuses rather than save elsewhere.
`--picks` is for tests. conductor's run target for it lives in its `conductor.toml`, not
here (`serve --no-open --port <a port in the project's block>`; conductor opens the URL).
"""

from __future__ import annotations

import datetime
import http.server
import json
from pathlib import Path
from typing import Any

from fractal_wallpapers.paths import drive_sync, repo_root, under

#: The levels, best first: the order the site shows its sub-groups in.
LEVELS = ("great", "good", "okay")

#: What the site calls each level's sub-group.
TITLES = {"great": "Custom: Great", "good": "Custom: Good", "okay": "Custom: Okay"}

#: This round's name: its folder under `artifacts/pickers/` and its choices file's stem.
NAME = "custom_levels_r1"

TITLE = "Custom levels: Great, Good or Okay, then the order inside each"

CARDS_FILE = "cards.json"

#: Thumbnail width; the page shows them about 150px tall, so this is sharp at 2x.
THUMB_WIDTH = 480

SCHEMA = 1

#: The page, beside this module (declared in pyproject's package-data).
PAGE_FILE = Path(__file__).with_name("style_levels.html")


class LevelsError(ValueError):
    """Cards that cannot be built, or a choices file that does not read back."""


def picker_folder(name: str = NAME) -> Path:
    """Where a round's cards, thumbnails and page go (never git), on the tier `pickers` is on."""
    return under("pickers", name)


#: The planner's control folder, a sibling of this checkout; its `picks/` holds every
#: picker's saved choices.
CONTROL_NAME = "fractals-control"


def control_picks() -> Path:
    """The picks folder every picker's choices are saved to (`<control>/picks/`)."""
    return repo_root().parent / CONTROL_NAME / "picks"


def choices_path(name: str, picks: Path | None = None) -> Path:
    """Where Save writes and `read` reads: `--picks` when given, else `control_picks()`."""
    return (picks or control_picks()) / f"{name}.choices.json"


def is_accepted(keep: dict[str, Any]) -> bool:
    """A keep Matt picked in a showcase picker (`showcase_g3`, `style_showcase_try_again_r1`)."""
    return "showcase" in keep.get("picker", "")


def picture_of(record: dict[str, Any], style: str, keep: dict[str, Any]) -> Path:
    """A keep's full picture, in the folder its record names (a merged mode's may differ)."""
    from fractal_wallpapers import style_keeps

    named = record.get("folder")
    folder = drive_sync().parent / named if named else style_keeps.keeps_folder(style)
    return folder / keep["image"]


def cards(catalog: dict[str, Any]) -> list[dict[str, Any]]:
    """One card per published mode, in catalog order, its accepted pictures in keep order."""
    from fractal_wallpapers import style_keeps

    out = []
    for row in catalog["modes"]:
        if row.get("status") != "publish":
            continue
        style = row["style"]
        record = style_keeps.read_record(style)
        public = (row.get("public") or {}).get("name")
        pictures = [
            {
                "key": keep["id"].rsplit("/", 1)[-1],
                "keep": keep["id"],
                "picker": keep["picker"],
                "full": picture_of(record, style, keep).as_posix(),
            }
            for keep in record["keeps"]
            if is_accepted(keep)
        ]
        out.append(
            {
                "id": style,
                "label": f"{style} ({public})" if public else style,
                "note": f"now {TITLES[row['level']] if row.get('level') else 'Custom'}"
                f" · {len(pictures)} accepted",
                "pictures": pictures,
            }
        )
    return out


def build(folder: Path, catalog: dict[str, Any] | None = None) -> dict[str, Any]:
    """Write the cards and their thumbnails into `folder`; what was written."""
    from fractal_wallpapers import style_catalog

    catalog = catalog or style_catalog.load()
    built = cards(catalog)
    every = [picture["full"] for card in built for picture in card["pictures"]]
    missing = [full for full in every if not Path(full).is_file()]
    if missing:
        raise LevelsError(f"{len(missing)} accepted pictures are missing, first {missing[0]}")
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
    # The round's name, never the folder's: `--out` moves the cards, not the choices file.
    document = {"schema": SCHEMA, "name": NAME, "title": TITLE, "cards": built}
    with (folder / CARDS_FILE).open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(document, indent=1, ensure_ascii=False) + "\n")
    return {
        "folder": folder,
        "cards": len(built),
        "pictures": sum(len(card["pictures"]) for card in built),
        "thumbs_drawn": fresh,
        "empty": [card["id"] for card in built if not card["pictures"]],
    }


def load_cards(folder: Path) -> dict[str, Any]:
    path = folder / CARDS_FILE
    if not path.is_file():
        raise LevelsError(f"no cards at {path}: run `style levels build` first")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError as unreadable:
        raise LevelsError(f"{path} is not JSON ({unreadable}): run `style levels build`") from None


def check_rows(rows: Any, ids: list[str]) -> list[str]:
    """What is wrong with saved rows against the cards' ids; empty when they read back."""
    if not isinstance(rows, list):
        return ["rows is not a list"]
    problems = []
    seen = [row.get("id") if isinstance(row, dict) else None for row in rows]
    if seen != ids:
        problems.append("rows must name every card once, in card order")
    ranks: dict[str, list[int]] = {level: [] for level in LEVELS}
    for row in rows:
        if not isinstance(row, dict):
            continue
        level, rank = row.get("level"), row.get("rank")
        if level is None:
            if rank is not None:
                problems.append(f"{row.get('id')}: a rank with no level")
        elif level not in LEVELS:
            problems.append(f"{row.get('id')}: level {level!r} is not one of {LEVELS}")
        elif not isinstance(rank, int) or isinstance(rank, bool):
            problems.append(f"{row.get('id')}: rank {rank!r} is not an integer")
        else:
            ranks[level].append(rank)
    for level, held in ranks.items():
        if sorted(held) != list(range(1, len(held) + 1)):
            problems.append(f"{level}: ranks {sorted(held)} do not run 1..{len(held)}")
    return problems


def choices(document: dict[str, Any], body: Any) -> dict[str, Any]:
    """The choices file a page's save body makes, or a `LevelsError` naming why not.

    `changed` means what it means in every choices file: differs from the default, which
    here is nothing selected, so a row is changed exactly when it has a level.
    """
    if not isinstance(body, dict) or not isinstance(body.get("rows", []), list):
        raise LevelsError("the body is not a JSON object with a rows list")
    ids = [card["id"] for card in document["cards"]]
    by_id = {row.get("id"): row for row in body.get("rows", []) if isinstance(row, dict)}
    rows = []
    for mode in ids:
        sent = by_id.get(mode, {})
        level, rank = sent.get("level"), sent.get("rank")
        note = str(sent.get("note") or "").strip()[:4000]
        rows.append(
            {
                "id": mode,
                "key": level or "",
                "level": level,
                "rank": rank if level else None,
                "changed": level is not None,
                "note": note,
            }
        )
    problems = check_rows(rows, ids)
    if problems:
        raise LevelsError("; ".join(problems))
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
    cards_file = picker_folder(name) / CARDS_FILE
    try:
        return cards_file.relative_to(repo_root().parent).as_posix()
    except ValueError:  # the pickers tier is on another drive
        return cards_file.as_posix()


def read(path: Path, folder: Path | None = None) -> dict[str, tuple[str | None, int | None]]:
    """A saved round as `{mode: (level, rank)}`, held to the cards it was saved against."""
    if not path.is_file():
        raise LevelsError(f"no choices at {path}")
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as unreadable:
        raise LevelsError(f"{path.name} is not JSON: {unreadable}") from None
    if not isinstance(saved, dict):
        raise LevelsError(f"{path.name} is not a choices file")
    folder = folder or picker_folder(saved.get("name", NAME))
    ids = [card["id"] for card in load_cards(folder)["cards"]]
    problems = check_rows(saved.get("rows"), ids)
    if problems:
        raise LevelsError(f"{path.name} does not read back: " + "; ".join(problems))
    return {row["id"]: (row.get("level"), row.get("rank")) for row in saved["rows"]}


def ordered(levels: dict[str, tuple[str | None, int | None]]) -> list[tuple[str, int, str]]:
    """`(level, rank, mode)` best first, the unlabelled left out."""
    placed = [(level, rank, mode) for mode, (level, rank) in levels.items() if level]
    return sorted(placed, key=lambda row: (LEVELS.index(row[0]), row[1]))


def land(
    catalog: dict[str, Any], levels: dict[str, tuple[str | None, int | None]]
) -> dict[str, Any]:
    """Write a read-back round's level and rank onto every published row of `catalog`
    (in place); how many rows took one (`landed`) and the placed modes no longer published
    (`gone`).

    A mode the round placed that is no longer published (deleted, or merged into another
    mode after the round) is `gone`, and the modes below it in its level close up, so
    ranks still run 1..n: the merged mode keeps its base's slot. A published mode the
    round did not place refuses, since the catalog holds every published mode to a level.
    """
    published = [row for row in catalog["modes"] if row.get("status") == "publish"]
    names = {row["style"] for row in published}
    unplaced = sorted(name for name in names if not (levels.get(name) or (None,))[0])
    if unplaced:
        raise LevelsError(f"the round places no level for {', '.join(unplaced)}")
    gone = [mode for _, _, mode in ordered(levels) if mode not in names]
    placed: dict[str, tuple[str, int]] = {}
    for level in LEVELS:
        kept = [mode for at, _, mode in ordered(levels) if at == level and mode in names]
        placed.update({mode: (level, rank) for rank, mode in enumerate(kept, start=1)})
    for row in published:
        level, rank = placed[row["style"]]
        if "tier" not in row:
            row["level"], row["rank"] = level, rank  # in place: a re-land moves no key
            continue
        # Where the row's old `tier` stood (the tiers are gone: 124).
        fields = list(row.items())
        row.clear()
        for key, value in fields:
            if key == "tier":
                row.update(level=level, rank=rank)
            elif key not in ("level", "rank"):
                row[key] = value
    return {"landed": len(published), "gone": gone}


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
            if path is not None and path.is_file():
                return self._send(200, path.read_bytes(), "image/jpeg")
        self._send(404, b"not found", "text/plain")

    def do_POST(self) -> None:
        if self.path != "/save" or self.headers.get("Content-Type") != "application/json":
            return self._send(404, b"not found", "text/plain")
        length = self.headers.get("Content-Length") or ""
        if not length.isdigit() or int(length) > 1_000_000:
            return self._json(400, {"error": "a body needs a Content-Length of at most 1 MB"})
        try:
            written = choices(self.server.document, json.loads(self.rfile.read(int(length))))
        except ValueError as refusal:  # bad JSON, or a LevelsError naming the rows
            return self._json(400, {"error": str(refusal)})
        with self.server.target.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(written, indent=1, ensure_ascii=False) + "\n")
        self._json(200, {"saved_at": written["saved_at"], "path": str(self.server.target)})


class Server(http.server.ThreadingHTTPServer):
    """One round's page on `127.0.0.1`; saves one at a time, to `target`."""

    def __init__(self, folder: Path, port: int, picks: Path | None = None):
        self.folder = folder
        self.document = load_cards(folder)
        self.target = choices_path(self.document["name"], picks)
        if not self.target.parent.is_dir():
            raise LevelsError(f"no picks folder at {self.target.parent}: pass --picks")
        super().__init__(("127.0.0.1", port), Handler)
        self.daemon_threads = True

    def saved(self) -> dict[str, Any] | None:
        if not self.target.is_file():
            return None
        try:
            saved = json.loads(self.target.read_text(encoding="utf-8"))
        except ValueError:
            return None
        # A file of another shape is ignored, as conductor ignores one, so the page opens empty.
        ok = isinstance(saved, dict) and isinstance(saved.get("rows"), list)
        return saved if ok else None

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}/"
