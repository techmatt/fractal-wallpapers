"""The local page server under the pickers that draw their own page.

The level picker (`style_levels.py`) and the wallpaper picker (`style_wallpapers.py`) ask
what conductor's generic picker cannot, so each has an HTML page of its own. What they
share is here: reading the built cards and a saved choices file, and the server on
`127.0.0.1` that hands out the page, the cards, each picture by index into the cards (no
part of a URL is ever joined to a path) and writes Save to one file. A picker module keeps
its own cards, its `choices` (a save body to a choices file) and a small `Server` subclass.

Each reader takes the picker's own `error` class and raises that, so a command catches one.
"""

from __future__ import annotations

import http.server
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fractal_wallpapers.paths import repo_root

#: The built cards' file in a picker folder.
CARDS_FILE = "cards.json"

#: What a picture is served as, by suffix; any other suffix is not served.
CONTENT_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}


def load_cards(folder: Path, error: type[ValueError], command: str) -> dict[str, Any]:
    """The cards built into `folder`; an `error` naming `command`, which builds them."""
    path = folder / CARDS_FILE
    if not path.is_file():
        raise error(f"no cards at {path}: run `{command}` first")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError as unreadable:
        raise error(f"{path} is not JSON ({unreadable}): run `{command}`") from None


def manifest_ref(cards_file: Path) -> str:
    """The cards file as `<checkout>/<path>`, the way a choices file names its manifest."""
    try:
        return cards_file.relative_to(repo_root().parent).as_posix()
    except ValueError:  # the pickers tier is on another drive
        return cards_file.as_posix()


def read_saved(path: Path, error: type[ValueError]) -> dict[str, Any]:
    """A saved choices file's JSON object, its rows unchecked; an `error` when it is none."""
    if not path.is_file():
        raise error(f"no choices at {path}")
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as unreadable:
        raise error(f"{path.name} is not JSON: {unreadable}") from None
    if not isinstance(saved, dict):
        raise error(f"{path.name} is not a choices file")
    return saved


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
            return self._send(200, self.server.page_file.read_bytes(), "text/html; charset=utf-8")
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
            body = json.loads(self.rfile.read(int(length)))
            written = self.server.choices(self.server.document, body)
        except ValueError as refusal:  # bad JSON, or the picker's error naming the rows
            return self._json(400, {"error": str(refusal)})
        with self.server.target.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(written, indent=1, ensure_ascii=False) + "\n")
        self._json(200, {"saved_at": written["saved_at"], "path": str(self.server.target)})


class Server(http.server.ThreadingHTTPServer):
    """One round's page on `127.0.0.1`: `document` (its cards, built into `folder`) shown by
    `page_file`; Save writes what `choices` makes of the page's body to `target`."""

    def __init__(
        self,
        folder: Path,
        port: int,
        target: Path,
        page_file: Path,
        choices: Callable[[dict[str, Any], Any], dict[str, Any]],
        document: dict[str, Any],
        error: type[ValueError],
    ):
        self.folder = folder
        self.document = document
        self.target = target
        self.page_file = page_file
        self.choices = choices
        if not target.parent.is_dir():
            raise error(f"no picks folder at {target.parent}: pass --picks")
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
