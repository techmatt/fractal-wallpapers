"""Writing a record as JSONL: one JSON object a line, UTF-8, LF.

`write(path, rows)` is the one plain writer: it makes the parent folder, writes each row
with `ensure_ascii=False` (a `·` or a name stays the character, not a `\\u` escape) and
returns how many rows it wrote, so a caller holding `<store>/<record>.jsonl` keeps its
path and reads the count back:

    count = jsonl.write(directory / "<record>.jsonl", rows)

It replaces the file in place. A record a crash must never leave half-written goes
through a temporary renamed over it instead (`curation.full_set.write_jsonl`), which is
kept separate on purpose. Stdlib only: the base install imports it.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from pathlib import Path


def write(path: Path, rows: Iterable[dict]) -> int:
    """Write `rows` to `path` as JSONL, making its parent; return the row count."""
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            count += 1
    return count
