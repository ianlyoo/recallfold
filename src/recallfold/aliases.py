"""Alias expansion: a name the query holds becomes the OR of every form of it, so one search finds all of them.

The glossary is a JSON file holding a list of groups, each a list of names that mean the same thing:

    [["k8s", "kubernetes", "쿠버네티스 클러스터"], ["deploy", "ship", "배포"]]

A name matches typed with or without blanks (쿠버네티스 클러스터, 쿠버네티스클러스터) and in any case, as a whole word."""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

QUOTED = re.compile(r'"(?:\\.|[^"\\])*"')
VARIANTS = 12  # query phrasings embedded per search at most


def _key(name: str) -> str:
    return "".join(name.split()).lower()


def _pattern(key: str) -> str:
    return r"(?<!\w)" + r"\s*".join(re.escape(c) for c in key) + r"(?!\w)"


class Glossary:
    def __init__(self, groups: list[list[str]]):
        merged: list[set[str]] = []
        for names in (set(map(str, g)) for g in groups):
            for other in [m for m in merged if {_key(n) for n in names} & {_key(n) for n in m}]:
                merged.remove(other)
                names |= other
            merged.append(names)
        self.forms: dict[str, list[str]] = {}
        for names in merged:
            # each name as written and with its blanks dropped (쿠버네티스 클러스터, 쿠버네티스클러스터), one per spelling
            spelled = list({f.lower(): f for f in sorted(names) + sorted("".join(n.split()) for n in names)}.values())
            if len({_key(n) for n in spelled}) > 1:  # a group of one name expands to nothing
                self.forms.update((_key(n), spelled) for n in spelled)
        keys = sorted(self.forms, key=lambda k: (-len(k), k))  # longest first: 빌드서버 before 서버
        self.pattern = re.compile("|".join(map(_pattern, keys)), re.I) if keys else None

    def expand(self, query: str) -> tuple[str, list[str]]:
        """The query with each known name (bare, or the whole of a quoted phrase) replaced by the OR of its group's
        quoted forms, and the names as typed. Operators and other words stay as they were."""
        typed: list[str] = []
        if self.pattern is None:
            return query, typed

        def any_form(name: str) -> str:
            typed.append(name)
            return "(" + " OR ".join(f'"{f}"' for f in self.forms[_key(name)]) + ")"

        out, at = [], 0
        for m in QUOTED.finditer(query):
            out.append(self.pattern.sub(lambda n: any_form(n[0]), query[at:m.start()]))
            inner = m[0][1:-1].strip()
            out.append(any_form(inner) if self.pattern.fullmatch(inner) else m[0])
            at = m.end()
        out.append(self.pattern.sub(lambda n: any_form(n[0]), query[at:]))
        return "".join(out), typed

    def variants(self, query: str, typed: list[str]) -> list[str]:
        """The query as typed, then with each typed name swapped for each other form of it (VARIANTS at most). Search
        by meaning embeds them all and uses their mean, so no single spelling of a name decides the vector."""
        out = [query]
        for name in dict.fromkeys(typed):
            written: dict[str, str] = {}
            for form in self.forms[_key(name)]:  # one per name, as written: 쿠버네티스 클러스터, not the 쿠버네티스클러스터 added for matching
                written.setdefault(_key(form), form)
            out += [query.replace(name, form, 1) for form in written.values()]
        return list(dict.fromkeys(out))[:VARIANTS]


EMPTY = Glossary([])


@lru_cache(maxsize=8)
def _load(path: str, modified: int) -> Glossary:
    try:
        groups = json.loads(Path(path).read_text(encoding="utf-8"))
    except ValueError:
        groups = None
    if not isinstance(groups, list) or not all(isinstance(g, list) and all(isinstance(n, str) for n in g) for g in groups):
        raise ValueError(f'{path}: the glossary is a JSON list of lists of names, such as [["k8s", "kubernetes"]]')
    return Glossary(groups)


def load(path: str | None) -> Glossary:
    """The glossary at `path` (read again when the file changes), or an empty one."""
    if not path:
        return EMPTY
    p = Path(path).expanduser()
    return _load(str(p), p.stat().st_mtime_ns)
