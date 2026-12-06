"""recallfold command line. Run `recallfold <command> --help` for each command."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import __version__, aliases, embed, store


def _encoder(args):
    return embed.from_env(enabled=not getattr(args, "no_embed", False))


def _print(args, value, lines=None):
    if getattr(args, "json", False) or lines is None:
        print(json.dumps(value, ensure_ascii=False, indent=1, default=str))
    else:
        for line in lines:
            print(line)


def cmd_init(args, conn):
    _print(args, store.init(conn))


def cmd_remember(args, conn):
    out = store.remember(conn, args.text, tags=args.tag, kind=args.kind, scope=args.scope,
                         supersedes=args.supersedes, encoder=_encoder(args))
    _print(args, out, [f"#{out['id']}" + (" (already stored)" if out["duplicate"] else "")
                       + (f", supersedes #{args.supersedes}" if args.supersedes else "")])


def cmd_search(args, conn):
    try:
        glossary = aliases.load(args.aliases or os.environ.get("RECALLFOLD_ALIASES"))
    except (OSError, ValueError) as e:
        sys.exit(f"recallfold: alias glossary: {e}")
    out = store.search(conn, args.query, limit=args.limit, scope=args.scope, kinds=args.kind or None,
                       include_retired=args.all, encoder=_encoder(args), glossary=glossary, mmr=not args.no_mmr)
    lines = [f"#{i['id']} {i['at'][:10]} {i['kind']} ({i['chars']} chars){' [retired]' if i.get('retired') else ''}"
             f"{' [replaces #' + str(i['successor_of']) + ']' if i.get('successor_of') else ''} {i['text']}"
             for i in out["items"]]
    lines.append(f"-- {len(out['items'])} hit(s), meaning {out['meaning']}; `recallfold read <id>` gives one whole")
    _print(args, out, lines)


def cmd_read(args, conn):
    out = store.read(conn, args.id)
    head = [f"#{out['id']} {out['created_at']:%Y-%m-%d %H:%M} {out['kind']}" + (f" tags: {', '.join(out['tags'])}" if out.get("tags") else "")]
    if out.get("retired_at"):
        how = {"replace": f"replaced by #{out.get('replaced_by')}", "fold": f"folded into {out.get('folded_into')}"
               + (f" @ {out['folded_commit']}" if out.get("folded_commit") else ""), "settle": "settled"}[out["retired_op"]]
        head.append(f"retired {out['retired_at']:%Y-%m-%d}: {how}" + (f" ({out['retired_reason']})" if out.get("retired_reason") else ""))
    _print(args, out, head + [out["text"]])


def cmd_supersede(args, conn):
    out = store.supersede(conn, args.old, None if args.undo else args.new)
    _print(args, out, [f"#{args.old} " + ("is current again" if args.undo else f"superseded by #{args.new}")])


def cmd_fold(args, conn):
    out = store.fold(conn, args.ids, args.op, text=args.text, replacement_id=args.replacement, path=args.path,
                     commit=args.commit, reason=args.reason, scope=args.scope, encoder=_encoder(args))
    _print(args, out)


def cmd_embed(args, conn):
    if args.action == "sync":
        enc = embed.from_env()
        if enc is None:
            sys.exit("RECALLFOLD_EMBED_URL is not set")
        _print(args, {"embedded": store.embed_rows(conn, enc)})
    elif args.action == "status":
        enc = embed.from_env()
        _print(args, {"url": enc.url if enc else None, "healthy": bool(enc and enc.healthy()),
                      "vector_table": store.has_vectors(conn)})


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="recallfold", description="Bounded agent memory on PostgreSQL + PGroonga + pgvector.")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="command", required=True)

    def command(name, fn, help, db=True, embedding=False):
        c = sub.add_parser(name, help=help, description=help)
        c.set_defaults(fn=fn, db=db)
        c.add_argument("--json", action="store_true", help="print JSON")
        if embedding:
            c.add_argument("--no-embed", action="store_true", help="full text only, even if RECALLFOLD_EMBED_URL is set")
        return c

    command("init", cmd_init, "create the schema (safe to run again)")
    c = command("remember", cmd_remember, "store a memory", embedding=True)
    c.add_argument("text")
    c.add_argument("--tag", action="append", default=[])
    c.add_argument("--kind", choices=store.KINDS, default="note")
    c.add_argument("--scope", default="")
    c.add_argument("--supersedes", type=int, metavar="ID", help="this memory replaces decision ID")
    c = command("search", cmd_search, "search memories (excerpts of <= 120 characters)", embedding=True)
    c.add_argument("query")
    c.add_argument("--limit", type=int, default=10)
    c.add_argument("--scope")
    c.add_argument("--kind", action="append", choices=store.KINDS)
    c.add_argument("--all", action="store_true", help="include retired (folded, replaced, settled) memories")
    c.add_argument("--aliases", help="alias glossary JSON (default: $RECALLFOLD_ALIASES)")
    c.add_argument("--no-mmr", action="store_true", help="turn off the diversity rerank")
    c = command("read", cmd_read, "one memory, whole")
    c.add_argument("id", type=int)
    c = command("supersede", cmd_supersede, "mark OLD as superseded by NEW (both stay searchable)")
    c.add_argument("old", type=int)
    c.add_argument("new", type=int, nargs="?")
    c.add_argument("--undo", action="store_true", help="make OLD current again")
    c = command("fold", cmd_fold, "retire memories reversibly: replace, fold, settle, or restore them", embedding=True)
    c.add_argument("op", choices=store.FOLD_OPS)
    c.add_argument("ids", type=int, nargs="+")
    c.add_argument("--text", help="replace: the memory that replaces them")
    c.add_argument("--replacement", type=int, metavar="ID", help="replace: an existing memory that replaces them")
    c.add_argument("--path", help="fold: the repository-relative file that now holds them")
    c.add_argument("--commit")
    c.add_argument("--reason")
    c.add_argument("--scope", default="")
    c = command("embed", cmd_embed, "vectors: sync pending memories, or show the service status")
    c.add_argument("action", choices=("sync", "status"))
    c = command("embed-download", None, "fetch the pinned bge-m3 int8 ONNX model (~590 MB), checking sha256", db=False)
    c.add_argument("--dir", default="models/bge-m3")
    c = command("embed-serve", None, "run the embed service (needs the embed extra)", db=False)
    c.add_argument("--dir", default="models/bge-m3")
    c.add_argument("--host", default="127.0.0.1")
    c.add_argument("--port", type=int, default=int(os.environ.get("RECALLFOLD_EMBED_PORT", 18882)))
    c.add_argument("--threads", type=int, default=2)
    c = command("hook", None, "Claude Code Stop hook: block secret lines, keep MEMORY.md under its cap", db=False)
    c.add_argument("event", choices=("stop",))
    c.add_argument("--memory-dir", required=True)
    c.add_argument("--max-lines", type=int, default=50)
    command("mcp", None, "run the MCP server on stdio", db=False)

    args = p.parse_args(argv)
    if args.command == "embed-download":
        fetched = embed.download(Path(args.dir))
        print(f"{args.dir}: " + (", ".join(fetched) + " fetched" if fetched else "already complete"))
        return 0
    if args.command == "embed-serve":
        from . import embed_service
        try:
            embed_service.serve(args.dir, args.host, args.port, args.threads)
        except FileNotFoundError as e:
            sys.exit(f"recallfold: {e}")
        return 0
    if args.command == "hook":
        from . import hook
        return hook.main(args.memory_dir, args.max_lines)
    if args.command == "mcp":
        from . import mcp_server
        mcp_server.main()
        return 0
    try:
        conn = store.connect()
    except Exception as e:  # noqa: BLE001
        sys.exit(f"recallfold: cannot reach PostgreSQL at $RECALLFOLD_DSN: {type(e).__name__}: {e}")
    with conn:
        try:
            args.fn(args, conn)
        except store.Refused as e:
            sys.exit(f"recallfold: {e}")
    return 0
