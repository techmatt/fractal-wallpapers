"""Reading and writing a record as JSONL: one JSON object a line, UTF-8, LF.

`write(path, rows)` is the one plain writer: it makes the parent folder, writes each row
with `ensure_ascii=False` (a `·` or a name stays the character, not a `\\u` escape) and
returns how many rows it wrote, so a caller holding `<store>/<record>.jsonl` keeps its
path and reads the count back:

    count = jsonl.write(directory / "<record>.jsonl", rows)

It replaces the file in place. A record a crash must never leave half-written goes
through a temporary renamed over it instead (`curation.full_set.write_jsonl`), which is
kept separate on purpose. `append(path, rows)` adds rows to a log that grows as work
lands, and `read(path)` gives a record's rows back, none for a file not there yet.
Stdlib only: the base install imports it.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from pathlib import Path
from typing import Any


def _put(path: Path, rows: Iterable[dict], how: str) -> int:
    count = 0
    with path.open(how, encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            count += 1
    return count


def write(path: Path, rows: Iterable[dict]) -> int:
    """Write `rows` to `path` as JSONL, making its parent; return the row count."""
    path.parent.mkdir(parents=True, exist_ok=True)
    return _put(path, rows, "w")


def append(path: Path, rows: Iterable[dict]) -> int:
    """Add `rows` to the end of `path` (its parent must exist); return how many."""
    return _put(path, rows, "a")


def read(path: Path) -> list[dict[str, Any]]:
    """The rows of `path`, blank lines passed over; empty when there is no such file."""
    if not path.is_file():
        return []
    text = path.read_text(encoding="utf-8")
    return [json.loads(line) for line in text.split("\n") if line.strip()]
