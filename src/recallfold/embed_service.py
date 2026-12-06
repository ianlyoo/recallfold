"""The embed service: bge-m3 (int8 ONNX) behind a small HTTP API, in its own process.

    GET  /healthz  -> {"ok": true, "model": ..., "dim": 1024}
    POST /encode   {"texts": [...], "query": false} -> {"dim", "count", "vectors_f32_b64"}

Keeping the ~1 GB ONNX Runtime session out of the CLI and the MCP server keeps them fast to start. Requests are
served one at a time (one inference session, a capped thread count). Bind it to loopback, or publish its port on
127.0.0.1 only, as compose.yaml does: it has no authentication. Needs the `embed` extra."""

from __future__ import annotations

import base64
import json
import logging
from pathlib import Path
from typing import Any

from .embed import DIM, MAX_TEXTS, MAX_TOKENS, MODEL

log = logging.getLogger(__name__)
BODY_CAP = 2 * 1024 * 1024


class OnnxEncoder:
    def __init__(self, folder: Path, threads: int = 2):
        names = [Path(f).name for f in MODEL["files"]]
        if not all((folder / n).is_file() for n in names):
            raise FileNotFoundError(f"model files missing in {folder}: run `recallfold embed-download --dir {folder}`")
        import onnxruntime as ort
        from tokenizers import Tokenizer
        self.tok = Tokenizer.from_file(str(folder / "tokenizer.json"))
        self.tok.enable_truncation(max_length=MAX_TOKENS)
        opts = ort.SessionOptions()
        opts.intra_op_num_threads, opts.inter_op_num_threads = max(1, int(threads)), 1
        self.session = ort.InferenceSession(str(folder / names[0]), opts, providers=["CPUExecutionProvider"])

    def encode(self, texts: list[str], query: bool = False):
        """Unit vectors: bge-m3's dense output is the first token's state, for queries and passages alike. One text
        per run, no padding: a padded batch costs CPU for the pad tokens."""
        import numpy as np
        out = []
        for text in texts:
            enc = self.tok.encode(text)
            ids = np.array([enc.ids], dtype=np.int64)
            mask = np.array([enc.attention_mask], dtype=np.int64)
            out.append(self.session.run(None, {"input_ids": ids, "attention_mask": mask})[0][0, 0])
        vec = np.stack(out)
        return vec / np.linalg.norm(vec, axis=1, keepdims=True)


def build_app(encoder: Any):
    import anyio
    import numpy as np
    from starlette.applications import Starlette
    from starlette.requests import Request
    from starlette.responses import JSONResponse
    from starlette.routing import Route

    limiter = []

    def one_at_a_time():
        if not limiter:
            limiter.append(anyio.CapacityLimiter(1))
        return limiter[0]

    def err(status: int, message: str):
        return JSONResponse({"error": message}, status_code=status)

    async def healthz(request: Request):
        return JSONResponse({"ok": True, "model": MODEL["name"], "dim": DIM})

    async def encode(request: Request):
        raw = b""
        async for part in request.stream():
            raw += part
            if len(raw) > BODY_CAP:
                return err(413, f"request body over {BODY_CAP} bytes")
        try:
            body = json.loads(raw or b"{}")
            texts = body.get("texts") if isinstance(body, dict) else None
            if not isinstance(texts, list) or not texts or not all(isinstance(t, str) for t in texts):
                raise ValueError("texts must be a non-empty list of strings")
            if len(texts) > MAX_TEXTS:
                raise ValueError(f"at most {MAX_TEXTS} texts per request")
            vec = await anyio.to_thread.run_sync(encoder.encode, texts, bool(body.get("query")), limiter=one_at_a_time())
        except ValueError as e:
            return err(400, str(e))
        arr = np.asarray(vec, dtype="<f4")
        return JSONResponse({"dim": int(arr.shape[1]), "count": int(arr.shape[0]),
                             "vectors_f32_b64": base64.b64encode(arr.tobytes()).decode("ascii")})

    return Starlette(routes=[Route("/healthz", healthz, methods=["GET"]), Route("/encode", encode, methods=["POST"])])


def serve(folder: str | Path, host: str = "127.0.0.1", port: int = 18882, threads: int = 2) -> None:
    import uvicorn
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    app = build_app(OnnxEncoder(Path(folder), threads=threads))
    log.info("embed service: %s on %s:%s, %s threads", MODEL["name"], host, port, threads)
    uvicorn.run(app, host=host, port=port, log_level="warning")
