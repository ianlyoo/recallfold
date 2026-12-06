"""Reproducible benchmark on synthetic memories (bench/fixtures.py, fixed seeds). Needs the compose database.

    python bench/bench.py                 # full text only (the default, no model needed)
    python bench/bench.py --embed         # also search by meaning; needs RECALLFOLD_EMBED_URL

It writes into its own database (recallfold_bench) and prints three Markdown tables:
  1. context tokens: N memories injected whole, as a SQLite dump, or a SQLite FTS top-10 of whole rows,
     against recallfold's capped Core file and a lookup of 10 excerpts plus one whole read;
  2. the OUTDATED penalty on 40 reversed decisions: how often the current one outranks the old one;
  3. the MMR rerank on 30 topics with six near-duplicate notes each: distinct facts in the top 5.
Tokens are counted with tiktoken's o200k_base encoding (a public tokenizer; Claude's own counts differ)."""

from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from pathlib import Path

import psycopg
import tiktoken

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fixtures  # noqa: E402

from recallfold import embed, store  # noqa: E402

ENC = tiktoken.get_encoding("o200k_base")
DB = "recallfold_bench"


def tokens(text: str) -> int:
    return len(ENC.encode(text))


def bench_db() -> str:
    admin = os.environ.get("RECALLFOLD_DSN", store.DEFAULT_DSN)
    with psycopg.connect(admin, autocommit=True, connect_timeout=5) as c:
        if c.execute("SELECT 1 FROM pg_database WHERE datname = %s", (DB,)).fetchone() is None:
            c.execute(f"CREATE DATABASE {DB}")
    url = psycopg.conninfo.make_conninfo(admin, dbname=DB)
    with store.connect(url) as conn:
        store.init(conn)
    return url


def reset(conn) -> None:
    conn.execute("TRUNCATE memories RESTART IDENTITY CASCADE")
    conn.commit()


def load(conn, texts: list[str], kind: str = "note") -> list[int]:
    ids = []
    with conn.cursor() as cur:
        for t in texts:
            # fixed clock: memory n is written at 2026-01-01 00:00 UTC + n minutes, so every run on any day gives
            # the same dates, the same recency order and the same token counts
            ids.append(cur.execute("""INSERT INTO memories (kind, text, norm_sha, created_at)
                VALUES (%s, %s, %s, timestamptz '2026-01-01 00:00+00' + interval '1 minute' * currval('memories_id_seq'))
                RETURNING id""", (kind, t, store.norm_sha(t))).fetchone()["id"])
    conn.commit()
    return ids


def lookup_text(result: dict) -> str:
    """What an agent reads from one search: the CLI's lines."""
    return "\n".join(f"#{i['id']} {i['at'][:10]} {i['kind']} ({i['chars']} chars) {i['text']}" for i in result["items"])


def context(conn, sizes: list[int], encoder) -> str:
    core = fixtures.core_file()
    core_tokens = tokens(core)
    queries = fixtures.queries()
    rows = ["| memories | whole file at start | SQLite dump at start | SQLite FTS top-10 rows per lookup "
            "| recallfold Core at start | recallfold lookup (10 excerpts + 1 read) |",
            "|---:|---:|---:|---:|---:|---:|"]
    for n in sizes:
        notes = fixtures.notes(n)
        whole = tokens("".join(f"- {t}\n" for t in notes))
        lite = sqlite3.connect(":memory:")
        lite.execute("CREATE TABLE memories (id INTEGER PRIMARY KEY, created_at TEXT, kind TEXT, tags TEXT, text TEXT)")
        lite.executemany("INSERT INTO memories VALUES (?, '2026-01-01T00:00:00', 'note', '', ?)", enumerate(notes, 1))
        dump = tokens("\n".join(lite.iterdump()))
        lite.execute("CREATE VIRTUAL TABLE fts USING fts5(text, tokenize='trigram')")
        lite.executemany("INSERT INTO fts (rowid, text) VALUES (?, ?)", enumerate(notes, 1))
        fts = []
        for q in queries:
            found = lite.execute("SELECT m.id, m.created_at, m.text FROM fts JOIN memories m ON m.id = fts.rowid "
                                 "WHERE fts MATCH ? ORDER BY bm25(fts) LIMIT 10", (f'"{q}"',)).fetchall()
            fts.append(tokens("\n".join(f"{i} {at} {t}" for i, at, t in found)))
        reset(conn)
        load(conn, notes)
        if encoder:
            store.embed_rows(conn, encoder)
        ours = []
        for q in queries:
            result = store.search(conn, q, limit=10, encoder=encoder)
            first = result["items"][0]["id"] if result["items"] else None
            whole_read = store.read(conn, first)["text"] if first else ""
            ours.append(tokens(lookup_text(result)) + tokens(whole_read))
        rows.append(f"| {n:,} | {whole:,} | {dump:,} | {sum(fts) / len(fts):,.0f} | {core_tokens:,} | {sum(ours) / len(ours):,.0f} |")
    return "\n".join(rows)


def outdated(conn, encoder) -> str:
    sets = fixtures.decisions()
    reset(conn)
    pairs = []
    for s in sets:
        old = load(conn, [s["old"]], "decision")[0]
        new = load(conn, [s["new"]], "decision")[0]
        load(conn, s["notes"])
        pairs.append((s["query"], old, new))
    if encoder:
        store.embed_rows(conn, encoder)
    rows = ["| setting | current decision ranked above the old one | old one still in the top 10 |", "|---|---:|---:|"]
    for label, weight, linked in (("not linked (plain search)", 1.0, False), ("linked, OUTDATED penalty 0.5", 0.5, True)):
        for _, old, new in pairs:
            store.supersede(conn, old, new) if linked else store.supersede(conn, old, None)
        above = kept = 0
        for q, old, new in pairs:
            got = [i["id"] for i in store.search(conn, q, limit=10, encoder=encoder, outdated_weight=weight, mmr=False)["items"]]
            above += new in got and (old not in got or got.index(new) < got.index(old))
            kept += old in got
        n = len(pairs)
        rows.append(f"| {label} | {above}/{n} | {kept}/{n} |")
    return "\n".join(rows)


def mmr(conn, encoder) -> str:
    sets = fixtures.duplicates()
    reset(conn)
    groups = []
    for s in sets:
        facets = load(conn, s["facets"])
        dup = set(load(conn, s["dup"]))
        groups.append((s["query"], dup, facets))
    if encoder:
        store.embed_rows(conn, encoder)
    rows = ["| setting | distinct facts in the top 5 (of 5 possible) | near-duplicate copies in the top 5 |", "|---|---:|---:|"]
    for label, on in (("MMR off", False), ("MMR on (lambda 0.7)", True)):
        distinct = copies = 0
        for q, dup, facets in groups:
            got = [i["id"] for i in store.search(conn, q, limit=5, encoder=encoder, mmr=on)["items"]]
            in_dup = [i for i in got if i in dup]
            distinct += len([i for i in got if i in facets]) + (1 if in_dup else 0)
            copies += max(0, len(in_dup) - 1)
        n = len(groups)
        rows.append(f"| {label} | {distinct / n:.2f} | {copies / n:.2f} |")
    return "\n".join(rows)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--sizes", default="100,1000,10000")
    p.add_argument("--embed", action="store_true", help="search by meaning too (RECALLFOLD_EMBED_URL)")
    a = p.parse_args()
    encoder = embed.from_env() if a.embed else None
    if a.embed and (encoder is None or not encoder.healthy()):
        sys.exit("--embed needs a running embed service at RECALLFOLD_EMBED_URL")
    with store.connect(bench_db()) as conn:
        mode = "full text + meaning (bge-m3)" if encoder else "full text only (--no-embed)"
        print(f"## recallfold benchmark: {mode}; tokens: tiktoken o200k_base\n")
        print("### 1. Context tokens\n")
        print(context(conn, [int(s) for s in a.sizes.split(",")], encoder))
        print("\n### 2. OUTDATED penalty (40 reversed decisions, query = the topic)\n")
        print(outdated(conn, encoder))
        print("\n### 3. MMR rerank (30 topics, 6 near-duplicates + 4 distinct facts each)\n")
        print(mmr(conn, encoder))
    return 0


if __name__ == "__main__":
    sys.exit(main())
