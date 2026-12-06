"""Search by meaning: the client of the embed service, the pinned model and its download.

The ONNX model runs in its own process (embed_service.py, `recallfold embed serve`), never inside the CLI or the
MCP server. No service URL, or a service that does not answer, means full-text search only."""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import math
import os
import struct
import urllib.error
import urllib.request
from pathlib import Path

log = logging.getLogger(__name__)

# pinned: repository revision and the sha256 of every file `recallfold embed-download` fetches
MODEL = {"name": "bge-m3-int8", "repo": "Xenova/bge-m3", "revision": "4de13258303883538bd53b696b452bf8099f0858",
         "files": {"onnx/model_int8.onnx": "a206e10e995aa2a833924bcd725ba5dd6c3425cd34bac3cf2b5677cd2a1c51d6",
                   "tokenizer.json": "6710678b12670bc442b99edc952c4d996ae309a7020c1fa0096dd245c2faf790"}}
DIM = 1024
MAX_TOKENS = 512
MIN_SIMILARITY = 0.50  # cosine floor for a hit by meaning
MAX_TEXTS = 256        # per /encode request


class EmbedError(RuntimeError):
    pass


class Encoder:
    """HTTP client of the embed service: encode(texts) -> unit vectors (lists of floats)."""

    def __init__(self, url: str, timeout: float = 30.0):
        self.url, self.timeout = url.rstrip("/"), timeout

    def encode(self, texts: list[str], query: bool = False) -> list[list[float]]:
        body = json.dumps({"texts": texts, "query": query}).encode("utf-8")
        req = urllib.request.Request(self.url + "/encode", body, {"content-type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                payload = json.loads(r.read())
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise EmbedError(f"embed service at {self.url}: {type(e).__name__}: {e}") from e
        raw = base64.b64decode(payload["vectors_f32_b64"])
        count, dim = int(payload["count"]), int(payload["dim"])
        flat = struct.unpack(f"<{count * dim}f", raw)
        return [list(flat[n * dim:(n + 1) * dim]) for n in range(count)]

    def healthy(self) -> bool:
        try:
            with urllib.request.urlopen(self.url + "/healthz", timeout=min(self.timeout, 3.0)) as r:
                return json.loads(r.read()).get("ok") is True
        except (urllib.error.URLError, OSError, ValueError):
            return False


def from_env(enabled: bool = True) -> Encoder | None:
    """The encoder named by RECALLFOLD_EMBED_URL, or None (full text only) when it is unset or `enabled` is False."""
    url = os.environ.get("RECALLFOLD_EMBED_URL", "").strip()
    return Encoder(url) if enabled and url else None


def literal(vec: list[float]) -> str:
    return "[" + ",".join(f"{x:.6f}" for x in vec) + "]"


def mean_unit(vectors: list[list[float]]) -> list[float]:
    """The mean of several unit vectors, made unit length again (several phrasings of one query)."""
    mean = [sum(col) / len(vectors) for col in zip(*vectors)]
    norm = math.sqrt(sum(x * x for x in mean)) or 1.0
    return [x / norm for x in mean]


def text_sha(text: str) -> str:
    return hashlib.sha256((MODEL["name"] + text).encode("utf-8")).hexdigest()


def download(folder: Path, base: str | None = None) -> list[str]:
    """Fetch the pinned model files into `folder`, each checked against its sha256; a file already there with the
    right sha256 is kept. Returns the names fetched. A mismatch is deleted and stops with SystemExit."""
    folder.mkdir(parents=True, exist_ok=True)
    base = base or os.environ.get("RECALLFOLD_MODEL_BASE_URL", "https://huggingface.co")
    fetched = []
    for name, want in MODEL["files"].items():
        target = folder / Path(name).name
        if target.is_file() and _sha(target) == want:
            continue
        part = target.with_suffix(target.suffix + ".part")
        url = f"{base}/{MODEL['repo']}/resolve/{MODEL['revision']}/{name}"
        log.info("fetching %s", url)
        with urllib.request.urlopen(url, timeout=60) as r, part.open("wb") as out:
            while block := r.read(1 << 20):
                out.write(block)
        got = _sha(part)
        if got != want:
            part.unlink()
            raise SystemExit(f"{Path(name).name}: sha256 {got} is not the pinned {want}")
        part.replace(target)
        fetched.append(target.name)
    return fetched


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while block := f.read(1 << 20):
            h.update(block)
    return h.hexdigest()
