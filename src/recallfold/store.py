"""The memory store on PostgreSQL: remember, search, read, supersede and fold.

Search runs up to three lists and fuses them by reciprocal rank:
  words   PGroonga full text over the text and tags, with alias expansion
  joined  the same with the blanks between Hangul syllables removed on both sides (빌드 서버 = 빌드서버)
  near    the nearest chunks by meaning (pgvector HNSW), when the embed service answers
then a gentle recency vote, the OUTDATED penalty for superseded memories, and an MMR rerank, all before the top-k
cut. A superseded hit brings the memory that replaced it along, placed just before it. Each hit is an excerpt of at most 120 characters with the full length in `chars`; `read` gives the whole text."""

from __future__ import annotations

import os
from contextlib import contextmanager
from importlib import resources

import psycopg
from psycopg.rows import dict_row

from . import aliases, embed, rank, secrets
from .text import HANGUL, TEXT_MAX, chunks, excerpt, jaccard, join_hangul, norm_sha, terms

DEFAULT_DSN = "postgresql://recallfold@127.0.0.1:56432/recallfold"
KINDS = ("note", "decision", "core")
FOLD_OPS = ("replace", "fold", "settle", "restore")
LIMIT_MAX = 50
IDS_MAX = 1000
VECTOR_DEPTH = 40
JOINED_EXPR = "regexp_replace(t.text, '(?<=[가-힣])[[:space:]]+(?=[가-힣])', '', 'g')"


class Refused(ValueError):
    """A request the store refuses; the message says why."""


class SecretRefused(Refused):
    def __init__(self, kinds: list[str]):
        super().__init__("refused: the text looks like it holds a secret (" + ", ".join(kinds) + "); "
                         "store where it lives, never the value")
        self.kinds = kinds


def dsn() -> str:
    return os.environ.get("RECALLFOLD_DSN", DEFAULT_DSN)


def connect(url: str | None = None, timeout: int = 5) -> psycopg.Connection:
    return psycopg.connect(url or dsn(), row_factory=dict_row, connect_timeout=timeout, autocommit=False)


def init(conn) -> dict:
    """Create the schema; the vector table too when pgvector is installed. Safe to run again."""
    conn.execute(resources.files("recallfold").joinpath("schema.sql").read_text(encoding="utf-8"))
    conn.commit()
    try:
        conn.execute(resources.files("recallfold").joinpath("vector.sql").read_text(encoding="utf-8"))
        conn.commit()
        vectors = True
    except psycopg.Error:
        conn.rollback()
        vectors = False
    return {"schema": "ok", "vectors": vectors}


def has_vectors(conn) -> bool:
    return conn.execute("SELECT to_regclass('embeddings') IS NOT NULL AS ok").fetchone()["ok"]


@contextmanager
def transaction(conn):
    try:
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


# ---------------------------------------------------------------- writing

def _clean(text) -> str:
    if not isinstance(text, str) or not text.strip():
        raise Refused("text must be a non-empty string")
    if len(text) > TEXT_MAX:
        raise Refused(f"text is {len(text)} characters; at most {TEXT_MAX}")
    if kinds := secrets.find(text):
        raise SecretRefused(kinds)
    return text.strip()


def remember(conn, text: str, *, tags: list[str] | None = None, kind: str = "note", scope: str = "",
             supersedes: int | None = None, encoder: embed.Encoder | None = None) -> dict:
    """Store a memory -> {id, duplicate}. The same text (case, spacing and end punctuation aside) in the same scope
    returns the live copy. `supersedes` marks that older memory as superseded by this one."""
    text = _clean(text)
    if kind not in KINDS:
        raise Refused(f"kind is one of {', '.join(KINDS)}")
    tags = [t.strip() for t in tags or [] if t and t.strip()]
    if kinds := secrets.find(" ".join(tags)):
        raise SecretRefused(kinds)
    with transaction(conn):
        row = conn.execute("""INSERT INTO memories (kind, text, tags, scope, norm_sha) VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (scope, norm_sha) WHERE retired_at IS NULL DO NOTHING RETURNING id""",
                           (kind, text, tags, scope, norm_sha(text))).fetchone()
        duplicate = row is None
        if duplicate:
            row = conn.execute("SELECT id FROM memories WHERE scope = %s AND norm_sha = %s AND retired_at IS NULL",
                               (scope, norm_sha(text))).fetchone()
        if supersedes is not None:
            _supersede(conn, supersedes, row["id"])
    out = {"id": row["id"], "duplicate": duplicate}
    if encoder is not None and not duplicate:
        out["embedded"] = embed_rows(conn, encoder, [row["id"]]) == 1
    return out


def _supersede(conn, old: int, new: int | None) -> None:
    target = conn.execute("SELECT id FROM memories WHERE id = %s", (old,)).fetchone()
    if target is None:
        raise Refused(f"no memory #{old}")
    if new is None:
        conn.execute("UPDATE memories SET superseded_by = NULL, superseded_at = NULL WHERE id = %s", (old,))
        return
    if old == new:
        raise Refused("a memory cannot supersede itself")
    if conn.execute("SELECT 1 FROM memories WHERE id = %s", (new,)).fetchone() is None:
        raise Refused(f"no memory #{new}")
    # no cycle: walking from the new memory's own successors must not reach the old one
    chain = conn.execute("""WITH RECURSIVE up(id) AS (SELECT superseded_by FROM memories WHERE id = %s
            UNION SELECT m.superseded_by FROM memories m JOIN up ON m.id = up.id WHERE m.superseded_by IS NOT NULL)
        SELECT 1 FROM up WHERE id = %s""", (new, old)).fetchone()
    if chain is not None:
        raise Refused(f"#{new} is already superseded, directly or not, by #{old}")
    conn.execute("UPDATE memories SET superseded_by = %s, superseded_at = now() WHERE id = %s", (new, old))


def supersede(conn, old: int, new: int | None) -> dict:
    """Mark memory `old` as superseded by `new` (None: undo). Both stay searchable; the old one carries the badge."""
    with transaction(conn):
        _supersede(conn, old, new)
    return {"id": old, "superseded_by": new}


def fold(conn, ids: list[int], op: str, *, text: str | None = None, replacement_id: int | None = None,
         path: str | None = None, commit: str | None = None, reason: str | None = None, scope: str = "",
         encoder: embed.Encoder | None = None) -> dict:
    """Take memories out of search, reversibly, or bring them back:
      replace  retire `ids` in favour of one memory: `text` (written now; a decision when all of `ids` are) or an
               existing live `replacement_id`
      fold     retire `ids` because a file now holds what they said: `path` (repository-relative), `commit`
      settle   retire `ids` because they no longer matter
      restore  undo any of the three
    Nothing is deleted; `read` still shows a retired memory and why it was retired."""
    if op not in FOLD_OPS:
        raise Refused(f"op is one of {', '.join(FOLD_OPS)}")
    if not isinstance(ids, list) or not 1 <= len(ids) <= IDS_MAX or not all(isinstance(i, int) and i > 0 for i in ids):
        raise Refused(f"ids is a list of 1..{IDS_MAX} memory ids")
    ids = sorted(set(ids))
    if reason is not None and len(reason) > 500:
        raise Refused("reason is at most 500 characters")
    if op == "fold":
        if not path or path.startswith(("/", "\\")) or "\\" in path or any(p in ("", ".", "..") for p in path.split("/")):
            raise Refused("fold names a repository-relative file in path")
    elif path or commit:
        raise Refused("path and commit belong to fold")
    if op != "replace" and (text or replacement_id):
        raise Refused("text and replacement_id belong to replace")
    if op == "replace" and bool(text) == bool(replacement_id):
        raise Refused("replace takes either text or replacement_id")
    with transaction(conn):
        conn.execute("SELECT pg_advisory_xact_lock(hashtext('recallfold.fold'))")
        found = conn.execute("SELECT id FROM memories WHERE id = ANY(%s)", (ids,)).fetchall()
        if missing := sorted(set(ids) - {r["id"] for r in found}):
            raise Refused("no memory " + ", ".join(f"#{i}" for i in missing))
        if op == "restore":
            changed = conn.execute("""UPDATE memories SET retired_at = NULL, retired_op = NULL, replaced_by = NULL,
                folded_into = NULL, folded_commit = NULL, retired_reason = NULL
                WHERE id = ANY(%s) AND retired_at IS NOT NULL RETURNING id""", (ids,)).fetchall()
            return {"ids": ids, "restored": sorted(r["id"] for r in changed)}
        new = None
        if op == "replace":
            if replacement_id is not None:
                live = conn.execute("SELECT 1 FROM memories WHERE id = %s AND retired_at IS NULL",
                                    (replacement_id,)).fetchone()
                if live is None:
                    raise Refused(f"replacement #{replacement_id} is missing or retired; restore it first")
                new = replacement_id
            else:
                clean = _clean(text)
                kinds = {r["kind"] for r in conn.execute("SELECT kind FROM memories WHERE id = ANY(%s)", (ids,)).fetchall()}
                kind = kinds.pop() if len(kinds) == 1 else "note"   # decisions replace into a decision
                row = conn.execute("""INSERT INTO memories (kind, text, scope, norm_sha) VALUES (%s, %s, %s, %s)
                    ON CONFLICT (scope, norm_sha) WHERE retired_at IS NULL DO NOTHING RETURNING id""",
                                   (kind, clean, scope, norm_sha(clean))).fetchone()
                new = row["id"] if row else conn.execute(
                    "SELECT id FROM memories WHERE scope = %s AND norm_sha = %s AND retired_at IS NULL",
                    (scope, norm_sha(clean))).fetchone()["id"]
            if new in ids:
                raise Refused("a memory cannot replace itself")
        changed = conn.execute("""UPDATE memories SET retired_at = now(), retired_op = %s, replaced_by = %s,
            folded_into = %s, folded_commit = %s, retired_reason = %s WHERE id = ANY(%s) AND retired_at IS NULL
            RETURNING id""", (op, new, path, commit, reason, ids)).fetchall()
    out = {"ids": ids, "retired": sorted(r["id"] for r in changed), "op": op}
    if new is not None:
        out["replacement_id"] = new
        if encoder is not None and text:
            embed_rows(conn, encoder, [new])
    return out


# ---------------------------------------------------------------- reading

def badge(new_id: int) -> str:
    return f"[OUTDATED · superseded by #{new_id}]"


def read(conn, memory_id: int) -> dict:
    """One memory whole, with its validity and folding state."""
    row = conn.execute("""SELECT id, created_at, kind, text, tags, scope, superseded_by, superseded_at, retired_at,
        retired_op, replaced_by, folded_into, folded_commit, retired_reason FROM memories WHERE id = %s""",
                       (memory_id,)).fetchone()
    conn.rollback()
    if row is None:
        raise Refused(f"no memory #{memory_id}")
    out = {k: v for k, v in row.items() if v is not None and v != []}
    out["chars"] = len(row["text"])
    if row["superseded_by"] is not None:
        out["text"] = f"{badge(row['superseded_by'])} {row['text']}"
    return out


def embed_rows(conn, encoder: embed.Encoder, ids: list[int] | None = None, batch: int = 32) -> int:
    """Embed the given memories, or every live one whose vectors are missing or stale. Returns how many were
    embedded; 0 when the service fails (they stay pending for the next run)."""
    if not has_vectors(conn):
        return 0
    where = "m.id = ANY(%(ids)s)" if ids is not None else "m.retired_at IS NULL"
    pending = conn.execute(f"""SELECT m.id, m.text FROM memories m
        LEFT JOIN embeddings e ON e.memory_id = m.id AND e.chunk = 0
        WHERE {where} AND e.sha IS DISTINCT FROM encode(sha256(convert_to(%(model)s || m.text, 'UTF8')), 'hex')
        ORDER BY m.id""", {"ids": ids, "model": embed.MODEL["name"]}).fetchall()
    conn.rollback()
    done = 0
    for at in range(0, len(pending), batch):
        part = pending[at:at + batch]
        pieces = [(r, n, c) for r in part for n, c in enumerate(chunks(r["text"]))]
        try:
            vectors = encoder.encode([c for _, _, c in pieces])
        except embed.EmbedError:
            return done
        with transaction(conn):
            conn.execute("DELETE FROM embeddings WHERE memory_id = ANY(%s)", ([r["id"] for r in part],))
            with conn.cursor() as cur:
                cur.executemany("INSERT INTO embeddings (memory_id, chunk, sha, embedding) VALUES (%s, %s, %s, %s)",
                                [(r["id"], n, embed.text_sha(r["text"]), embed.literal(v))
                                 for (r, n, _), v in zip(pieces, vectors)])
        done += len(part)
    return done


def search(conn, query: str, *, limit: int = 10, scope: str | None = None, kinds: list[str] | None = None,
           include_retired: bool = False, encoder: embed.Encoder | None = None, glossary: aliases.Glossary | None = None,
           outdated_weight: float = rank.OUTDATED_WEIGHT, mmr: bool = True, successors: bool = True) -> dict:
    """The best `limit` memories for `query` -> {meaning: on|off, items: [{id, at, kind, text (excerpt), chars,
    score, tags, superseded_by?}]}. meaning is off when no encoder is given or it does not answer."""
    if not isinstance(query, str) or not query.strip():
        raise Refused("query must be a non-empty string")
    if not 1 <= int(limit) <= LIMIT_MAX:
        raise Refused(f"limit is 1..{LIMIT_MAX}")
    glossary = glossary or aliases.EMPTY
    words_q, typed = glossary.expand(query)
    params = {"q": words_q, "joined_q": join_hangul(words_q), "depth": max(20, limit * 2),
              "vdepth": max(VECTOR_DEPTH, limit * 2), "scope": scope, "kinds": kinds}
    where = ("" if include_retired else " AND t.retired_at IS NULL") \
        + (" AND t.scope = %(scope)s" if scope is not None else "") \
        + (" AND t.kind = ANY(%(kinds)s)" if kinds else "")
    cols = "t.id, t.created_at AS at, t.kind, t.text, t.tags, t.superseded_by, t.retired_at"
    try:
        words = conn.execute(f"""SELECT {cols}, pgroonga_score(t.tableoid, t.ctid) AS score FROM memories t
            WHERE (ARRAY[t.text] || t.tags) &@~ %(q)s{where} ORDER BY score DESC, t.id DESC LIMIT %(depth)s""",
                             params).fetchall()
        joined = []
        if HANGUL.search(query):
            joined = conn.execute(f"""SELECT {cols}, 0.0 AS score FROM memories t
                WHERE {JOINED_EXPR} &@~ %(joined_q)s{where} AND NOT (t.id = ANY(%(found)s))
                ORDER BY t.created_at DESC, t.id DESC LIMIT %(depth)s""",
                                  {**params, "found": [r["id"] for r in words]}).fetchall()
    except psycopg.errors.Error as e:
        conn.rollback()
        raise Refused(f"query not understood by PGroonga: {e.diag.message_primary}") from e
    near, vectors = [], encoder is not None and has_vectors(conn)
    if vectors:
        try:
            qvec = embed.mean_unit(encoder.encode(glossary.variants(query, typed), query=True))
        except embed.EmbedError:
            vectors = False
        else:
            conn.execute("SET LOCAL hnsw.ef_search = 100")
            conn.execute("SET LOCAL hnsw.iterative_scan = relaxed_order")  # a filter that drops hits reads on
            params["v"] = embed.literal(qvec)
            seen = set()
            for r in conn.execute(f"""SELECT {cols}, e.chunk, 1 - (e.embedding <=> %(v)s::vector) AS score
                    FROM embeddings e JOIN memories t ON t.id = e.memory_id WHERE true{where}
                    ORDER BY e.embedding <=> %(v)s::vector LIMIT %(vdepth)s""", params).fetchall():
                if r["score"] >= embed.MIN_SIMILARITY and r["id"] not in seen:  # a memory's best chunk only
                    seen.add(r["id"])
                    near.append(r)
    keywords = conn.execute("SELECT pgroonga_query_extract_keywords(%s) AS k", (words_q,)).fetchone()["k"] or []
    typed_flat = [" ".join(t.lower().split()) for t in typed]
    # an alias-only word hit follows those holding every name as typed
    words.sort(key=lambda r: (not all(t in " ".join(r["text"].lower().split()) for t in typed_flat),
                              -r["score"], -r["at"].timestamp()))
    fused = rank.fuse(words + joined, near)
    fused = rank.demote_outdated(fused, outdated_weight)
    if mmr:
        fused = rank.diversify(fused, limit, _similarity(conn, fused[:max(rank.MMR_POOL, 3 * limit)]))
    found = _with_successors(conn, fused[:limit], limit, cols) if successors else fused[:limit]
    conn.rollback()
    return {"meaning": "on" if vectors else "off", "items": [_item(r, keywords) for r in found]}


def _with_successors(conn, found: list[dict], limit: int, cols: str) -> list[dict]:
    """Each superseded hit is preceded by the current end of its supersede chain, when that is not a hit already,
    so a search in the old wording also shows what replaced it. The window stays `limit` long: the lowest hits give
    way. A successor brought in this way carries `successor_of`."""
    have = {r["id"] for r in found}
    old = [r["id"] for r in found if r.get("superseded_by") is not None]
    if not old:
        return found
    # the chain follows supersede links, and through a successor that was later folded by `replace`, its replacement
    ends = {r["start"]: r["id"] for r in conn.execute("""WITH RECURSIVE chain(start, id, depth) AS (
            SELECT id, superseded_by, 1 FROM memories WHERE id = ANY(%s)
            UNION ALL SELECT c.start, coalesce(m.superseded_by, CASE WHEN m.retired_op = 'replace' THEN m.replaced_by END),
                c.depth + 1 FROM chain c JOIN memories m ON m.id = c.id
            WHERE coalesce(m.superseded_by, CASE WHEN m.retired_op = 'replace' THEN m.replaced_by END) IS NOT NULL
              AND c.depth < 100)
        SELECT DISTINCT ON (start) start, id FROM chain ORDER BY start, depth DESC""", (old,)).fetchall()}
    missing = sorted({i for i in ends.values() if i not in have})
    rows = {r["id"]: r for r in conn.execute(f"SELECT {cols} FROM memories t WHERE t.id = ANY(%s)", (missing,)).fetchall()}
    out, added = [], set()
    for r in found:
        new = ends.get(r["id"])
        if new in rows and new not in added:
            out.append({**rows[new], "score": r["score"], "successor_of": r["id"]})
            added.add(new)
        out.append(r)
    return out[:limit]


def _item(r: dict, keywords: list[str]) -> dict:
    text = excerpt(r["text"], keywords, r.get("chunk"))
    item = {"id": r["id"], "at": r["at"].isoformat(timespec="seconds"), "kind": r["kind"], "chars": len(r["text"]),
            "score": round(r["score"], 5)}
    if r.get("superseded_by") is not None:
        item["superseded_by"] = r["superseded_by"]
        text = f"{badge(r['superseded_by'])} {text}"
    if r.get("retired_at") is not None:
        item["retired"] = True
    if r.get("successor_of") is not None:
        item["successor_of"] = r["successor_of"]
    if r["tags"]:
        item["tags"] = r["tags"]
    item["text"] = text
    return item


def _similarity(conn, pool: list[dict]):
    """similar(i, j) over the pool: cosine of stored vectors (each memory's matched chunk, else its first) when both
    have one, else the Jaccard overlap of words and Hangul bigrams."""
    cosine = {}
    if len(pool) > 1 and has_vectors(conn):
        for v in conn.execute("""WITH p AS (
                SELECT DISTINCT ON (x.n) x.n, e.embedding FROM unnest(%(ids)s::bigint[], %(chunks)s::int[])
                    WITH ORDINALITY AS x(id, chunk, n)
                JOIN embeddings e ON e.memory_id = x.id
                ORDER BY x.n, coalesce(e.chunk = x.chunk, false) DESC, e.chunk)
            SELECT a.n AS a, b.n AS b, 1 - (a.embedding <=> b.embedding) AS s FROM p a JOIN p b ON a.n < b.n""",
                              {"ids": [r["id"] for r in pool], "chunks": [r.get("chunk") for r in pool]}).fetchall():
            cosine[v["a"] - 1, v["b"] - 1] = min(max(v["s"], 0.0), 1.0)
    words = [terms(r["text"]) for r in pool]

    def similar(i: int, j: int) -> float:
        i, j = min(i, j), max(i, j)
        return cosine[i, j] if (i, j) in cosine else jaccard(words[i], words[j])
    return similar
