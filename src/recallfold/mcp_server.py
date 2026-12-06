"""The MCP server (stdio): remember, search, read, supersede and fold, over the same store as the CLI.

Configure it in Claude Code with: claude mcp add recallfold -- recallfold mcp"""

from __future__ import annotations

import os

from mcp.server.mcpserver import MCPServer

from . import __version__, aliases, embed, store

INSTRUCTIONS = """Long-term memory. Search before you assume; results are excerpts of at most 120 characters with
their full length in `chars`: call read(id) for the whole text when an excerpt is not enough. A hit marked
[OUTDATED · superseded by #N] was reversed: follow #N. Store one fact or decision per memory; when a decision
replaces an earlier one, pass supersedes=<old id>. Never store secret values."""

server = MCPServer("recallfold", instructions=INSTRUCTIONS, version=__version__)
_conn = None


def conn():
    global _conn
    if _conn is None or _conn.closed:
        _conn = store.connect()
    return _conn


def _encoder():
    return embed.from_env(enabled=os.environ.get("RECALLFOLD_NO_EMBED", "") not in ("1", "true"))


@server.tool()
def remember(text: str, tags: list[str] | None = None, kind: str = "note", supersedes: int | None = None,
             scope: str = "") -> dict:
    """Store one memory. kind: note, decision or core. supersedes: the id of an older memory this one replaces
    (it stays searchable, marked OUTDATED). The same text again returns the existing id. Secrets are refused."""
    return store.remember(conn(), text, tags=tags, kind=kind, scope=scope, supersedes=supersedes, encoder=_encoder())


@server.tool()
def search(query: str, limit: int = 10, include_retired: bool = False, scope: str | None = None) -> dict:
    """Search memories in Korean or English (full text, plus meaning when the embed service runs). Returns up to
    `limit` (1-50) hits, each an excerpt of <= 120 characters, its full length `chars`, and superseded_by when a
    later memory reversed it. PGroonga query syntax works: OR, -word, "a phrase"."""
    glossary = aliases.load(os.environ.get("RECALLFOLD_ALIASES"))
    return store.search(conn(), query, limit=limit, scope=scope, include_retired=include_retired,
                        encoder=_encoder(), glossary=glossary)


@server.tool()
def read(id: int) -> dict:
    """One memory whole, with its validity (superseded_by) and folding state (retired_op, replaced_by, folded_into)."""
    return store.read(conn(), id)


@server.tool()
def supersede(old_id: int, new_id: int | None = None) -> dict:
    """Mark old_id as superseded by new_id; new_id null makes old_id current again."""
    return store.supersede(conn(), old_id, new_id)


@server.tool()
def fold(ids: list[int], op: str, text: str | None = None, replacement_id: int | None = None,
         path: str | None = None, commit: str | None = None, reason: str | None = None) -> dict:
    """Take memories out of search reversibly, or bring them back. op: replace (with `text` or an existing
    `replacement_id`), fold (a repository-relative `path`, optional `commit`, now holds them), settle (no longer
    needed) or restore (undo). Nothing is deleted."""
    return store.fold(conn(), ids, op, text=text, replacement_id=replacement_id, path=path, commit=commit,
                      reason=reason, encoder=_encoder())


def main() -> None:
    server.run()
