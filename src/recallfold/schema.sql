-- recallfold schema: one table of memories, searched by PGroonga; vectors live in vector.sql (optional).
-- Safe to run again: every statement is IF NOT EXISTS.
CREATE EXTENSION IF NOT EXISTS pgroonga;

CREATE TABLE IF NOT EXISTS memories (
    id bigserial PRIMARY KEY,
    created_at timestamptz NOT NULL DEFAULT now(),
    -- note: anything worth keeping; decision: a choice that a later decision may supersede;
    -- core: a line the Stop hook moved out of MEMORY.md to keep it under its cap
    kind text NOT NULL DEFAULT 'note' CHECK (kind IN ('note', 'decision', 'core')),
    text text NOT NULL CHECK (length(btrim(text)) > 0),
    tags text[] NOT NULL DEFAULT '{}',
    scope text NOT NULL DEFAULT '',               -- an optional namespace, such as a project name
    norm_sha text NOT NULL,                       -- sha256 of the text with case, spacing and end punctuation ignored
    -- validity: a superseded memory stays searchable, ranked lower and shown with an OUTDATED badge
    superseded_by bigint REFERENCES memories (id),
    superseded_at timestamptz,
    -- folding: a retired memory leaves search until it is restored; nothing is deleted
    retired_at timestamptz,
    retired_op text CHECK (retired_op IN ('replace', 'fold', 'settle')),
    replaced_by bigint REFERENCES memories (id),
    folded_into text,                             -- repository-relative file that now holds what the memory said
    folded_commit text,
    retired_reason text,
    CHECK (superseded_by IS DISTINCT FROM id),
    CHECK ((retired_at IS NULL) = (retired_op IS NULL))
);

-- one live copy of a text per scope
CREATE UNIQUE INDEX IF NOT EXISTS memories_live_text ON memories (scope, norm_sha) WHERE retired_at IS NULL;

-- full-text search over the text and its tags (PGroonga's default bigram tokenizer reads Korean, Japanese and Chinese);
-- English words are stemmed, so "job" finds "jobs" and "branch" finds "branches"
CREATE INDEX IF NOT EXISTS memories_words ON memories USING pgroonga ((ARRAY[text] || tags))
    WITH (plugins = 'token_filters/stem', token_filters = 'TokenFilterStem');

-- the same text with the blanks between Hangul syllables removed, so 빌드 서버 and 빌드서버 find each other
CREATE INDEX IF NOT EXISTS memories_joined ON memories
    USING pgroonga ((regexp_replace(text, '(?<=[가-힣])[[:space:]]+(?=[가-힣])', '', 'g')));
