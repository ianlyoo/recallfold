# recallfold

Long-term memory for coding agents that doesn't grow the context as it grows. The file an agent reads at every
session start has a hard cap. Everything else lives in PostgreSQL and comes back as short excerpts when the agent
searches for it. A decision that was later reversed still turns up in search, marked `OUTDATED` and ranked below
the decision that replaced it. Search handles Korean and English: full text (PGroonga) plus meaning (bge-m3 via
pgvector).

It ships as a Python CLI, an MCP server, a Claude Code Stop hook and a skill. The database runs in Docker
Compose.

[Quick start](#quick-start) · [Numbers](#numbers) · [Claude Code setup](#use-it-from-claude-code)

```text
        session start                         during the session                     at every Stop
 ┌──────────────────────────┐   search   ┌──────────────────────────────┐   ┌──────────────────────────────┐
 │ MEMORY.md (Core)         │──────────▶ │ 10 hits × ≤120-char excerpts │   │ Stop hook (no model call)    │
 │ capped at 50 lines       │            │ + `chars`, the full length   │   │ · secret-looking line: block │
 │ (the only thing loaded)  │   read id  │ read(id) → one memory whole  │   │ · over 50 lines: move new    │
 └──────────────────────────┘──────────▶ └──────────────────────────────┘   │   lines into the store, leave│
              ▲                                                             │   one pointer line           │
              └─────────────────────────────────────────────────────────────┴──────────────────────────────┘
```

## Why

Most agent memory either loads a file that keeps growing, or returns whole rows from a search. Both get more
expensive as memories pile up, and old decisions sit next to new ones with nothing to say which is current.
recallfold fixes three things that I kept running into with my own agents:

**1. Bounded context by construction.**
- `MEMORY.md` is capped at 50 lines. When an agent stops with the file over the cap, the Stop hook moves blocks
  into the database until it fits: the ones added since it last fit go first, newest first, then the oldest
  older ones if that is not enough. One pointer line names what moved and is rewritten on each move, so the file
  stays at the cap. It makes no model call. Headings and any line marked `<!-- pin -->` never move. If a memory file holds a line that looks like a secret (an API key, a
  token, `password = "..."`), the hook blocks the stop and names `file:line` and the kind of secret, never the
  value, so the agent rewrites the line. It blocks at most twice a session.
- Search returns excerpts of at most 120 characters, cut around the matched words, with each memory's full
  length in `chars`. The agent calls `read(id)` only for the one it needs whole.
- Long memories are embedded in chunks of at most 1,000 characters, each within bge-m3's 512-token window, so a
  hit by meaning points to the part that matched.
- Old notes can be retired without deleting anything. `replace` swaps several notes for one summary. `fold`
  records that a file in your repo now holds what they said. `settle` marks them as no longer needed.
  `restore` undoes any of the three.

**2. Supersede-aware validity.** When a decision replaces an earlier one (`remember --supersedes 12`), the old
one stays searchable. Its excerpt starts with `[OUTDATED · superseded by #13]` and its score is halved *before*
the top-k cut, so the current decision is ranked above the old one. A search that matches only the old wording
brings the current decision along, placed just above the old one.

**3. Korean + English hybrid search.** PostgreSQL 17 with:
- PGroonga full text over the text and tags. English words are stemmed (`job` finds `jobs`). Korean spacing is normalized, so `빌드 서버` finds `빌드서버` and
  the reverse.
- An optional alias glossary: `k8s` also searches `kubernetes` and `쿠버네티스`. It is a JSON file holding a list of
  groups of names that mean the same thing, `[["k8s", "kubernetes", "쿠버네티스"], ["deploy", "배포"]]`, passed as
  `search --aliases FILE` or `$RECALLFOLD_ALIASES`.
- pgvector HNSW over bge-m3 int8 ONNX vectors, so a Korean question finds an English note and the reverse.

The lists are fused by reciprocal rank (k = 60), with a small recency vote over the candidates they found. Then
the OUTDATED penalty applies, and an MMR rerank (λ 0.7) moves near-duplicate notes down so other facts reach the top. With
the embed service off, search falls back to PGroonga alone.

## Numbers

From `python bench/bench.py` on synthetic notes (seeded; no real data). Tokens are counted with tiktoken's
`o200k_base`; Claude's own tokenizer gives other counts. Full-text-only run:

| memories | whole file at start | SQLite dump at start | SQLite FTS top-10 rows per lookup | recallfold Core at start | recallfold lookup (10 excerpts + 1 read) |
|---:|---:|---:|---:|---:|---:|
| 100 | 7,554 | 10,006 | 247 | 1,261 | 253 |
| 1,000 | 72,555 | 96,761 | 982 | 1,261 | 796 |
| 10,000 | 730,020 | 980,751 | 1,564 | 1,261 | 988 |

What stays flat is the session-start cost: a full 50-line Core file is 1,261 tokens here, however many memories
sit in the database. Per lookup, 10 excerpts plus one whole read cost about the same as 10 whole rows at 100
memories and 37% less at 10,000, where more of the matches are long notes.

Reversed decisions, 40 topics, each with an old decision, its replacement and four other notes. The query is
the topic. In half the topics the old decision is the wordier one:

| setting | current decision ranked above the old one | old one still in the top 10 |
|---|---:|---:|
| not linked (plain search) | 20/40 | 40/40 |
| linked, OUTDATED penalty 0.5 | 40/40 | 40/40 |

Near-duplicates, 30 topics, each with four distinct facts followed by six near-identical status notes about a
fifth:

| setting | distinct facts in the top 5 | near-duplicate copies in the top 5 |
|---|---:|---:|
| MMR off | 1.10 | 3.77 |
| MMR on, similarity by shared words (full text only) | 1.97 | 2.90 |
| MMR off, with bge-m3 | 2.00 | 2.90 |
| MMR on, similarity by bge-m3 vectors | 3.40 | 1.50 |

The bge-m3 rows come from `python bench/bench.py --embed --sizes 100,1000`. In that run the reversed-decision
result is 21/40 unlinked and 40/40 linked.

## Quick start

Needs Docker with Compose and Python 3.10 or newer.

```bash
git clone https://github.com/ianlyoo/recallfold && cd recallfold
docker compose up -d                    # PostgreSQL 17 + PGroonga + pgvector on 127.0.0.1:56432
python3 -m venv .venv && . .venv/bin/activate
pip install -e .
recallfold init
./examples/demo.sh                      # the 30-second tour below
```

Its output, without the `-- n hit(s)` footer lines:

```text
== search: job queue      (the old decision is still found, marked and ranked below the new one)
#2 2026-12-06 decision (84 chars) Decision: the job queue moves from Postgres to SQS after the March backlog incident.
#1 2026-12-06 decision (86 chars) [OUTDATED · superseded by #2] Decision: the job queue runs on Postgres (SKIP LOCKED); no new infrastructure for now.
== search: SKIP LOCKED    (words only the old decision has; its replacement comes along, just above it)
#2 2026-12-06 decision (84 chars) [replaces #1] Decision: the job queue moves from Postgres to SQS after the March backlog incident.
#1 2026-12-06 decision (86 chars) [OUTDATED · superseded by #2] Decision: the job queue runs on Postgres (SKIP LOCKED); no new infrastructure for now.
== search: 빌드 서버 테스트  (typed with a space; the note says 빌드서버)
#3 2026-12-06 note (50 chars) 빌드서버에서 야간 테스트를 돌린다. 테스트 캐시는 /var/cache/build 에 있다.
== search: batch fix      (a long note comes back as a 120-character excerpt...)
#4 2026-12-06 note (621 chars) …line. context line. context line. context line. context line. context line. The fix was to cap the batch at 500 rows.
== read 1              (...and read gives any memory whole)
#1 2026-12-06 14:58 decision
[OUTDATED · superseded by #2] Decision: the job queue runs on Postgres (SKIP LOCKED); no new infrastructure for now.
```

The database URL comes from `RECALLFOLD_DSN` (default
`postgresql://recallfold@127.0.0.1:56432/recallfold`, the compose database). If port 56432 or 18882 is taken on
your machine, pick others before `docker compose up`:

```bash
export RECALLFOLD_DB_PORT=56532 RECALLFOLD_EMBED_PORT=18982
export RECALLFOLD_DSN=postgresql://recallfold@127.0.0.1:56532/recallfold
```

A second checkout on the same machine also needs its own `COMPOSE_PROJECT_NAME` (for example
`export COMPOSE_PROJECT_NAME=recallfold2`); otherwise compose treats both as one project.

## Search by meaning (optional)

```bash
recallfold embed-download --dir models/bge-m3      # ~590 MB from Hugging Face, pinned revision, sha256-checked
docker compose --profile embed up -d               # the embed service on 127.0.0.1:18882 (or $RECALLFOLD_EMBED_PORT)
export RECALLFOLD_EMBED_URL=http://127.0.0.1:18882
recallfold embed sync                              # vectors for memories stored before the service ran
recallfold remember "Rollback uses the blue-green switch: if a deploy fails, flip traffic back to the previous release."
recallfold search "배포가 실패하면 어떻게 되돌리나"     # a Korean question finds the English note: 1 hit, meaning on
```

The model is not in the image or the repo. To run the service without Docker: `pip install -e ".[embed]"`, then
`recallfold embed-serve --dir models/bge-m3` (port 18882, or `$RECALLFOLD_EMBED_PORT`). With `RECALLFOLD_EMBED_URL` unset, or the service down, search is
full text only and every result says `meaning off`. `--no-embed` forces that.

## Use it from Claude Code

MCP server (tools `remember`, `search`, `read`, `supersede`, `fold`):

```bash
claude mcp add recallfold -e RECALLFOLD_DSN=postgresql://recallfold@127.0.0.1:56432/recallfold \
  -- /path/to/recallfold/.venv/bin/recallfold mcp
```

Stop hook, in `.claude/settings.json`. Point `--memory-dir` at the folder holding the `MEMORY.md` your agent
reads at session start:

```json
{
  "hooks": {
    "Stop": [{ "hooks": [{ "type": "command",
      "command": "/path/to/recallfold/.venv/bin/recallfold hook stop --memory-dir \"$CLAUDE_PROJECT_DIR/memory\" --max-lines 50" }] }]
  }
}
```

Claude Code passes the hook a JSON object on stdin. To try it by hand: `echo '{}' | recallfold hook stop
--memory-dir DIR`. It prints nothing unless it blocks; what it moved goes to stderr.

Skill: copy `skills/recallfold/` to `~/.claude/skills/recallfold/`. It tells the agent when to search, when to
store, how to mark a reversed decision and how to fold old notes. Codex, Gemini CLI and other agents that read
`SKILL.md` files can use it too: point at the file from your `AGENTS.md` or `GEMINI.md`, and register
`recallfold mcp` as an MCP server in that agent's config.

## Commands

| command | what it does |
|---|---|
| `recallfold init` | create the schema (safe to run again) |
| `recallfold remember TEXT [--kind note\|decision\|core] [--tag T] [--supersedes ID] [--scope S]` | store a memory; the same text again returns the same id; secrets are refused |
| `recallfold search QUERY [--limit 10] [--all] [--scope S] [--kind K] [--aliases FILE] [--no-embed] [--no-mmr]` | excerpts, best first; `--all` includes retired memories |
| `recallfold read ID` | one memory whole, with what superseded or retired it |
| `recallfold supersede OLD NEW` / `--undo` | mark OLD as reversed by NEW, or make it current again |
| `recallfold fold replace\|fold\|settle\|restore IDS... [--text T] [--path P --commit C] [--reason R]` | retire memories reversibly, or bring them back |
| `recallfold embed sync\|status`, `embed-download`, `embed-serve` | vectors |
| `recallfold hook stop --memory-dir DIR [--max-lines 50]` | the Claude Code Stop hook |
| `recallfold mcp` | the MCP server on stdio |

Every command takes `--json`. PGroonga's query syntax works in `search`: `OR`, `-word`, `"a phrase"`.

## Tests

```bash
pip install -e ".[dev]"
docker compose up -d
pytest                        # 28 unit tests and 20 integration tests against the compose database
python bench/bench.py         # the tables above; writes only to its own database, recallfold_bench
```

The integration tests use a database of their own (`recallfold_test`). The vector tests use a small fake embed
service that speaks the real protocol, so they need no model.

## Limits

- One database is one memory. `--scope` separates projects inside it. There are no users or permissions.
- The compose database takes connections without a password and the embed service has no authentication.
  Compose publishes both on 127.0.0.1 only; keep them there, or set a password and put it in `RECALLFOLD_DSN`.
- The hook only manages the `MEMORY.md` in the folder you give it. It does not read the conversation. A file
  made only of headings and pinned lines can stay over the cap; the hook then says so and you trim it.
- The benchmark is synthetic. It shows how cost and ranking behave, not recall on your own notes.

## Where it comes from

These pieces come from the memory layer of my own multi-agent setup, where they run every day. This repo is
the standalone version, without the roles and bookkeeping around it. Each rule in it comes from something that
went wrong there. Memory files kept going over their budget, so the cap is enforced by the hook, not asked for
in a prompt. A secret once reached a memory file, so the hook blocks secret-looking lines. Reversed decisions
kept outranking the ones that replaced them, so supersede links and the OUTDATED penalty were added.

## License

MIT
