---
name: recallfold
description: Long-term memory for a coding agent through the recallfold CLI or MCP tools. Use before assuming a past decision, setting or fix ("what did we decide", "예전에 정한 거"), when recording a decision or one that reverses an earlier one, and when tidying old or duplicate notes.
---

# recallfold

Your memory lives in a PostgreSQL store, not in your context. You load one small file at session start
(`MEMORY.md`, at most 50 lines); everything else you find by searching, a few lines at a time. Use the MCP tools
(`remember`, `search`, `read`, `supersede`, `fold`) when they are connected, else the `recallfold` CLI with the
same names. Both talk to the database in `RECALLFOLD_DSN`.

## Search before you assume

Search whenever an answer depends on something decided or learned before: a tool choice, a setting, why
something is the way it is, a fix that was tried. Search in the words the note would use, in Korean or English;
either finds both when search by meaning is on.

```bash
recallfold search "deploy window"        # or: search(query="deploy window")
recallfold search "deploy OR release"    # every word must match unless you join them with OR
```

Full text needs every word of the query in the note, so short queries find more: one or two words, the tool or
file name, then a second search for the other side of the task (for a new email job: the queue, and the mailer).
English word forms match (`job` finds `jobs`); Korean spacing does not matter (`빌드 서버` finds `빌드서버`).

Each hit is an excerpt of at most 120 characters, with `chars` giving the memory's full length. Read the
excerpts first; call `read(id)` only for a hit you need whole. That keeps your context small, which is the point.

A hit that starts with `[OUTDATED · superseded by #N]` was reversed. Do not act on it: the current decision is
the hit just above it (marked `[replaces #...]` when only the old one matched your words); act on that one. When you answer from memory, name the id you relied on (`#14`), so the
user can check it.

If nothing comes back, try two or three other phrasings (the other language, a synonym, the tool's name) before
you conclude there is no record. Results say `meaning off` when only full text ran; exact words matter more
then.

## Store what a later session would need

Store one fact or decision per memory, written so it makes sense with no context: what, why, and the evidence
or the file it concerns.

- Store what you were told or saw, and nothing you guessed. If the user gave no reason for a decision, store it
  without one; an inferred rule or reason either stays out or is written as yours ("probably because ...").
- A choice the team made: `--kind decision`. Anything else worth keeping: the default `note`.
- When a decision replaces an earlier one, search for the earlier one first and pass its id:
  `recallfold remember "Deploy window moves to Tuesday mornings" --kind decision --supersedes 12`.
  The old one stays searchable, marked OUTDATED and ranked lower. Do not edit or delete it.
- Found the earlier decision only after storing the new one: `recallfold supersede 12 15` links them. Linked the
  wrong pair: `recallfold supersede 12 --undo` makes #12 current again.
- Stored something wrong: `recallfold fold replace 15 --text "<the corrected memory>"` retires it in favour of the
  corrected text (a decision stays a decision).
- Never store a secret value (keys, tokens, passwords, connection strings with a password). Store where it
  lives instead: "the deploy key is in the DEPLOY_KEY environment variable". The store refuses secret-looking
  text, and the Stop hook blocks secret-looking lines in memory files.
- Don't store what the repository already holds: code, commit messages, docs. Point to the file instead.

## Keep MEMORY.md for standing rules

`MEMORY.md` is for the few lines every session needs: standing rules, where things are, how to run the project.
A Stop hook keeps it under its cap: when it goes past 50 lines, the newest lines move into the store first (then
the oldest, if needed) and one pointer line names them, such as
`- (12-06) 3 notes moved to recallfold, latest: #40 #41 #42 · recallfold search "release train"`. A pointer line is
normal; search or read its ids when the topic comes up. Mark a line that must never move with `<!-- pin -->`. If the hook blocked your stop for a secret
line, rewrite that line without the value and stop again.

## Tidy old notes, reversibly

When several notes say one thing, or a note no longer matters, retire it with `fold`. Nothing is deleted and
`restore` brings any of them back:

| op | use it when | example |
|---|---|---|
| `replace` | several notes collapse into one summary | `recallfold fold replace 21 22 23 --text "Staging is rebuilt nightly at 02:00; reseed it with make seed"` |
| `fold` | a file in the repo now says what the notes said | `recallfold fold fold 30 31 --path docs/deploy.md --commit 1a2b3c` |
| `settle` | the note is finished business | `recallfold fold settle 44 --reason "migration done"` |
| `restore` | a retired note matters again | `recallfold fold restore 21` |

Retired notes leave search; `search --all` still shows them. Use `fold` for notes that are finished or
duplicated. A decision that was reversed should be superseded, not folded, so its history stays visible.

## When the store does not answer

If the database is unreachable, say so and carry on without memory. Do not guess what a memory would have said.
The start command is `docker compose up -d` in the recallfold folder; search by meaning also needs
`docker compose --profile embed up -d` and `RECALLFOLD_EMBED_URL`. Without them results say `meaning off`.
