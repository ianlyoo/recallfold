"""The Claude Code Stop hook: `recallfold hook stop --memory-dir DIR [--max-lines 50]`. No model call.

On each Stop it
  1. blocks the stop (at most twice a session) while a memory file holds a line that looks like a secret, naming
     file:line and the kind, never the value, so the agent rewrites the line;
  2. keeps MEMORY.md under its cap: lines added since it last fit are moved into the store, newest first, then
     the oldest older lines if needed, and one pointer line names them (core.py). If the database does not answer, the file is left as it is and the next
     Stop tries again; the hook never blocks for size or for an outage.

Claude Code sends the hook a JSON object on stdin (session_id, stop_hook_active, ...); a block is the JSON
{"decision": "block", "reason": ...} on stdout."""

from __future__ import annotations

import fcntl
import json
import os
import sys
import tempfile
import time
from pathlib import Path

from . import core, embed, secrets, store

BLOCKS_MAX = 2
LOCK_WAIT = 10.0


def _counter(session: str) -> Path:
    safe = "".join(c for c in str(session or "none") if c.isalnum() or c in "-_")[:80] or "none"
    return Path(tempfile.gettempdir()) / f"recallfold-stop-{safe}.json"


def secret_lines(memdir: Path) -> list[str]:
    """`file:line (kinds)` for every line of a markdown file in `memdir` that looks like it holds a secret."""
    found = []
    for f in sorted(memdir.glob("*.md")):
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        found += [f"{f.name}:{n} ({', '.join(kinds)})" for n, kinds in secrets.flagged_lines(text)]
    return found


def stop(memdir: Path, max_lines: int, payload: dict, connect=store.connect, log=sys.stderr) -> dict | None:
    """One Stop. Returns the block object to print, or None to let the stop through."""
    counter = _counter(payload.get("session_id"))
    blocks = 0
    if payload.get("stop_hook_active"):
        try:
            blocks = json.loads(counter.read_text()).get("blocks", 0)
        except (OSError, ValueError):
            blocks = 0
    flagged = secret_lines(memdir)
    if flagged and blocks < BLOCKS_MAX:
        counter.write_text(json.dumps({"blocks": blocks + 1}))
        return {"decision": "block", "reason": (
            "These memory lines look like they hold a secret: " + "; ".join(flagged[:20])
            + ". Rewrite each without the value (say where the secret lives, such as an environment variable name), "
            f"then stop again (block {blocks + 1} of {BLOCKS_MAX}).")}
    counter.unlink(missing_ok=True)
    if flagged:
        print(f"recallfold: secret-looking lines left in memory after {BLOCKS_MAX} blocks: {'; '.join(flagged[:20])}",
              file=log)
    _admit(memdir, max_lines, connect, log)
    return None


def _admit(memdir: Path, max_lines: int, connect, log) -> None:
    file = memdir / "MEMORY.md"
    if not file.is_file():
        return
    state = memdir / ".recallfold"
    state.mkdir(exist_ok=True)
    with open(state / "lock", "w") as lock:
        deadline = time.monotonic() + LOCK_WAIT
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() > deadline:
                    print("recallfold: another Stop hook holds this memory; skipped", file=log)
                    return
                time.sleep(0.1)
        text = file.read_text(encoding="utf-8")
        baseline_file = state / "baseline.md"
        if core.line_count(text) <= max_lines:
            core.write_atomic(baseline_file, text)
            return
        baseline = baseline_file.read_text(encoding="utf-8") if baseline_file.is_file() else ""
        units = core.plan(text, baseline, max_lines, refuse=lambda u: bool(secrets.find(u.text)))
        if not units:
            print(f"recallfold: MEMORY.md is {core.line_count(text)} lines, over its cap of {max_lines}, and only pinned "
                  "lines (headings, front matter, <!-- pin -->) are left to move; trim it by hand", file=log)
            return
        try:
            conn = connect()
        except Exception as e:  # noqa: BLE001 - an outage never blocks a Stop; the next one tries again
            print(f"recallfold: database unavailable, MEMORY.md left over its cap for now: {type(e).__name__}", file=log)
            return
        with conn:
            encoder = embed.from_env()
            ids = [store.remember(conn, u.text, kind="core", tags=["MEMORY.md"], encoder=encoder)["id"] for u in units]
        new = core.replace(text, units, core.pointer(ids, units[-1].text, core.find_pointer(text)))
        if file.read_text(encoding="utf-8") != text:  # edited while we stored: the next Stop plans again
            print("recallfold: MEMORY.md changed during the move; it will be planned again on the next Stop", file=log)
            return
        core.write_atomic(file, new)
        core.write_atomic(baseline_file, new)
        print(f"recallfold: moved {len(ids)} note(s) out of MEMORY.md (" + " ".join(f"#{i}" for i in ids)
              + f"); it is {core.line_count(new)}/{max_lines} lines", file=log)


def main(memdir: str, max_lines: int) -> int:
    raw = sys.stdin.read() if not sys.stdin.isatty() else ""
    try:
        payload = json.loads(raw) if raw.strip() else {}
    except ValueError:
        payload = {}
    path = Path(os.path.expanduser(memdir))
    if not path.is_dir():
        return 0
    result = stop(path, max_lines, payload if isinstance(payload, dict) else {})
    if result:
        print(json.dumps(result))
    return 0
