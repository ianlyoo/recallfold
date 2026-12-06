"""Text helpers with no database: normalization, chunks, excerpts and the word sets MMR compares."""

from __future__ import annotations

import hashlib
import re

HIT_CHARS = 120   # characters of each search hit's excerpt; `read` returns the whole text
LEAD = 20         # characters kept before the first matched word
CHUNK = 1000      # characters per vector; the embed service also cuts each chunk at the model's 512-token window
TEXT_MAX = 20_000

HANGUL = re.compile(r"[가-힣]")
HANGUL_GAP = re.compile(r"(?<=[가-힣])\s+(?=[가-힣])")


def norm_sha(text: str) -> str:
    """The dedupe key: case, runs of blanks and trailing punctuation do not make a new memory."""
    norm = " ".join(text.lower().split()).rstrip(".!?。 ")
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()


def join_hangul(text: str) -> str:
    """Blanks between two Hangul syllables removed: 빌드 서버 -> 빌드서버. Other text is unchanged."""
    return HANGUL_GAP.sub("", text)


def chunks(text: str) -> list[str]:
    """<= CHUNK characters each, cut at a line end when one falls in the second half of the chunk."""
    out, text = [], text.strip() or "-"
    while text:
        if len(text) <= CHUNK:
            cut = len(text)
        else:
            cut = text.rfind("\n", CHUNK // 2, CHUNK) + 1 or CHUNK
        out.append(text[:cut].strip())
        text = text[cut:].strip()
    return out


def clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def excerpt(text: str, terms: list[str], chunk: int | None = None, size: int = HIT_CHARS) -> str:
    """<= size characters of a hit, blanks collapsed. A short text whole. A longer one from LEAD characters before
    the first matched word (full-text hit), from the start of its nearest chunk (hit by meaning only), else the head;
    `…` marks each cut."""
    flat = " ".join(text.split())
    if len(flat) <= size:
        return flat
    at, low = 0, flat.lower()
    if chunk is None:
        words = [join_hangul(w.lower()) for w in terms if w.strip()]
        # a word typed joined (빌드서버) also finds its spaced form (빌드 서버) in the text, and the reverse
        patterns = [re.sub(r"(?<=[가-힣])(?=[가-힣])", lambda _: r"\s*", re.escape(w)) for w in words]
        found = [m.start() for p in patterns if (m := re.search(p, low))]
        at = min(found) - LEAD if found else 0
    elif chunk:
        parts = chunks(text)
        at = flat.find(" ".join(parts[min(chunk, len(parts) - 1)].split())[:40])
    at = min(at, len(flat) - size + 1)
    if 0 < at and flat[at - 1] != " " and (space := flat.find(" ", at, at + LEAD)) != -1:
        at = space + 1  # start at a word, not inside one
    if at <= 0:
        return clip(flat, size)
    return "…" + (flat[at:] if at + size > len(flat) else flat[at:at + size - 2] + "…")


def terms(text: str) -> set[str]:
    """Words of two or more characters, plus the syllable bigrams of Hangul words (an ASCII tokenizer drops Korean)."""
    words = [w for w in re.findall(r"\w+", text.lower()) if len(w) > 1]
    return set(words) | {w[n:n + 2] for w in words if HANGUL.search(w) for n in range(len(w) - 1)}


def jaccard(a: set[str], b: set[str]) -> float:
    union = a | b
    return len(a & b) / len(union) if union else 0.0
