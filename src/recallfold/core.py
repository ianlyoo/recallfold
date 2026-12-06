"""The Core file (MEMORY.md) and its cap: what an agent reads at every session start stays under a fixed number of
lines. When it goes over, blocks are moved into the store until it fits, and one pointer line names them.

Blocks added since the file last fit (the baseline, kept in .recallfold/baseline.md next to it) move first, newest
first; if that is not enough, the oldest older blocks follow. Headings, front matter, the pointer line and any block
holding `<!-- pin -->` never move. The file keeps a single pointer line: each move rewrites it with the running count
and the latest ids, so moving one block frees one line. This module only plans and rewrites text; hook.py stores."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .text import norm_sha

MAX_LINES = 50
HEADING = re.compile(r"^\s{0,3}#{1,6}\s")
FENCE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
LIST = re.compile(r"^(\s*)(?:[-*+]|\d+[.)])\s+")
PIN = "<!-- pin -->"
PHRASE_WORDS = 4
POINTER = re.compile(r"^- \(\d\d-\d\d\) (\d+) notes? moved to recallfold, latest: ((?:#\d+ ?)+)")
POINTER_IDS = 6


@dataclass
class Unit:
    text: str
    start: int   # 0-based first line
    end: int     # 0-based line after the last
    kind: str
    pinned: bool = field(default=False)

    @property
    def key(self) -> str:
        return norm_sha(self.text)


def line_count(text: str) -> int:
    return len(text.splitlines())


def parse(text: str) -> list[Unit]:
    """Blocks of a markdown file: front matter, headings, fences, list items (with their indented lines), tables and
    paragraphs. Blank lines separate and belong to no block."""
    lines, out, i = text.splitlines(), [], 0
    while i < len(lines):
        if not lines[i].strip():
            i += 1
            continue
        start, kind = i, "paragraph"
        if i == 0 and lines[i] == "---":
            kind, i = "frontmatter", i + 1
            while i < len(lines) and lines[i] not in ("---", "..."):
                i += 1
            i = min(len(lines), i + 1)
        elif HEADING.match(lines[i]):
            kind, i = "heading", i + 1
        elif fence := FENCE.match(lines[i]):
            kind, i = "fence", i + 1
            while i < len(lines) and not lines[i].lstrip().startswith(fence[1]):
                i += 1
            i = min(len(lines), i + 1)
        elif bullet := LIST.match(lines[i]):
            kind, i = "list", i + 1
            indent = len(bullet[1].expandtabs(4))
            while i < len(lines) and lines[i].strip() and len(lines[i].expandtabs(4)) - len(lines[i].expandtabs(4).lstrip()) > indent:
                i += 1
        elif lines[i].lstrip().startswith("|"):
            kind, i = "table", i + 1
            while i < len(lines) and lines[i].lstrip().startswith("|"):
                i += 1
        else:
            i += 1
            while i < len(lines) and lines[i].strip() and not (HEADING.match(lines[i]) or LIST.match(lines[i])
                                                                or FENCE.match(lines[i]) or lines[i].lstrip().startswith("|")):
                i += 1
        body = "\n".join(lines[start:i])
        out.append(Unit(body, start, i, kind, kind in ("heading", "frontmatter") or PIN in body or bool(POINTER.match(body))))
    return out


def find_pointer(text: str) -> tuple[int, int, list[int]] | None:
    """(line index, notes moved so far, latest ids) of the file's pointer line, or None."""
    for n, row in enumerate(text.splitlines()):
        if m := POINTER.match(row):
            return n, int(m[1]), [int(i) for i in re.findall(r"\d+", m[2])]
    return None


def pointer(ids: list[int], phrase_text: str, prior: tuple[int, int, list[int]] | None = None,
            now: datetime | None = None) -> str:
    """The pointer line after a move: when, how many notes moved in all, the latest ids and a search phrase."""
    now = now or datetime.now().astimezone()
    total = (prior[1] if prior else 0) + len(ids)
    latest = ((prior[2] if prior else []) + list(ids))[-POINTER_IDS:]
    words = LIST.sub("", phrase_text.splitlines()[0], count=1).replace('"', "'").split()
    phrase = " ".join(words[:PHRASE_WORDS])[:40]
    return (f"- ({now:%m-%d}) {total} note{'s' * (total != 1)} moved to recallfold, latest: "
            + " ".join(f"#{i}" for i in latest) + f' · recallfold search "{phrase}"')


def replace(text: str, units: list[Unit], line: str) -> str:
    """`text` with `units` removed and `line` as its one pointer line: where the old pointer was, else where the
    first moved unit began."""
    chosen = sorted(units, key=lambda u: u.start)
    old = find_pointer(text)
    at = old[0] if old else chosen[0].start
    removed = {n for u in chosen for n in range(u.start, u.end)} | ({old[0]} if old else set())
    out = []
    for n, row in enumerate(text.splitlines()):
        if n == at:
            out.append(line)
        elif n not in removed:
            out.append(row)
    return "\n".join(out) + ("\n" if text.endswith("\n") else "")


def plan(text: str, baseline: str, max_lines: int = MAX_LINES, refuse=lambda unit: False) -> list[Unit]:
    """The units to move so the file fits in `max_lines`: unpinned units not in the baseline, newest (lowest in the
    file) first, then the baseline's own unpinned units, oldest first; skipping any `refuse` rejects. [] when the file
    fits already or nothing movable makes it fit."""
    if line_count(text) <= max_lines:
        return []
    old = {u.key for u in parse(baseline)}
    units = parse(text)
    seen: dict[str, int] = {}
    for u in units:
        seen[u.key] = seen.get(u.key, 0) + 1
    movable = [u for u in units if not u.pinned and seen[u.key] == 1 and not refuse(u)]
    candidates = [u for u in reversed(movable) if u.key not in old] + [u for u in movable if u.key in old]
    prior = find_pointer(text)
    chosen: list[Unit] = []
    for u in candidates:
        chosen.append(u)
        if line_count(replace(text, chosen, pointer([0] * len(chosen), u.text, prior))) <= max_lines:
            return sorted(chosen, key=lambda u: u.start)
    return []


def write_atomic(path: Path, text: str) -> None:
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)
