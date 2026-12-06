"""Secret shapes a memory must never hold. Each check names a kind; the matched value is never returned or printed.

A value that only says where a secret lives ($VAR, {{name}}, <placeholder>, os.environ[...], ****) is not a secret."""

from __future__ import annotations

import re

REFERENCE = re.compile(r"""^["']?(?:\$|\{\{|%\(|os\.environ|process\.env|getpass|<[^>]*>|\*{3,}|x{4,}["']?$|none["']?$|null["']?$|changeme|example|your[_-])""", re.I)

# key = "value", key: value, "key": "value" where the key names a secret
ASSIGNMENT = re.compile(
    r"""(?i)\b[\w.-]*(?:password|passwd|secret|api[_-]?key|access[_-]?key|auth[_-]?token|token|private[_-]?key)["']?\s*[:=]\s*"""
    r"""(?P<value>"[^"\s]{6,}"|'[^'\s]{6,}'|[^\s"',;]{8,})""")

PATTERNS = [
    ("private_key", re.compile(r"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----")),
    ("aws_access_key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("github_token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,255}|github_pat_[A-Za-z0-9_]{40,255})")),
    ("anthropic_key", re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{20,255}")),
    ("openai_key", re.compile(r"\bsk-(?:proj-|svcacct-)?[A-Za-z0-9_\-]{20,255}")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b")),
    ("slack_token", re.compile(r"\bxox[abprs]-[A-Za-z0-9\-]{10,255}")),
    ("stripe_key", re.compile(r"\b(?:sk|rk|pk)_(?:live|test)_[0-9A-Za-z]{20,255}")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}")),
    ("bearer_token", re.compile(r"\b[Bb]earer\s+(?=[A-Za-z0-9\-._~+/]*\d)[A-Za-z0-9\-._~+/]{16,}")),
    ("url_credentials", re.compile(r"\b[a-z][a-z0-9+.\-]{0,20}://[^\s/:@]{1,128}:[^\s/@]{3,128}@")),
]


def find(text: str) -> list[str]:
    """The kinds of secret the text looks like it holds; [] when none."""
    kinds = [name for name, pattern in PATTERNS if pattern.search(text or "")]
    for m in ASSIGNMENT.finditer(text or ""):
        if not REFERENCE.match(m["value"]):
            kinds.append("assigned_secret")
            break
    return kinds


def flagged_lines(text: str) -> list[tuple[int, list[str]]]:
    """(1-based line number, kinds) for every line that looks like it holds a secret."""
    return [(n, kinds) for n, line in enumerate(text.splitlines(), 1) if (kinds := find(line))]
