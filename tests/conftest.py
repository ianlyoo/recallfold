import base64
import hashlib
import json
import math
import os
import struct
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import psycopg
import pytest

from recallfold import store
from recallfold.text import terms

ADMIN_DSN = os.environ.get("RECALLFOLD_DSN", store.DEFAULT_DSN)
TEST_DB = "recallfold_test"


def _test_dsn():
    return psycopg.conninfo.make_conninfo(ADMIN_DSN, dbname=TEST_DB)


@pytest.fixture(scope="session")
def test_dsn():
    try:
        with psycopg.connect(ADMIN_DSN, autocommit=True, connect_timeout=5) as admin:
            if admin.execute("SELECT 1 FROM pg_database WHERE datname = %s", (TEST_DB,)).fetchone() is None:
                admin.execute(f"CREATE DATABASE {TEST_DB}")
    except psycopg.OperationalError as e:
        pytest.fail(f"integration tests need the compose database (docker compose up -d): {e}", pytrace=False)
    with store.connect(_test_dsn()) as conn:
        store.init(conn)
    return _test_dsn()


@pytest.fixture
def db(test_dsn, monkeypatch):
    monkeypatch.setenv("RECALLFOLD_DSN", test_dsn)
    conn = store.connect(test_dsn)
    conn.execute("TRUNCATE memories RESTART IDENTITY CASCADE")
    conn.commit()
    yield conn
    conn.close()


def fake_vector(text, dim=1024):
    """A deterministic stand-in for bge-m3: hashed words and Hangul bigrams, unit length."""
    vec = [0.0] * dim
    for t in terms(text) or {text}:
        h = int(hashlib.sha256(t.encode()).hexdigest(), 16)
        vec[h % dim] += 1.0 if (h >> 20) & 1 else -1.0
    norm = math.sqrt(sum(x * x for x in vec)) or 1.0
    return [x / norm for x in vec]


@pytest.fixture
def fake_embed():
    """An embed service speaking the real /encode protocol, with fake_vector inside. Yields its URL."""
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, body):
            data = json.dumps(body).encode()
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            self._send({"ok": True, "model": "fake", "dim": 1024})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["content-length"])))
            vecs = [fake_vector(t) for t in body["texts"]]
            raw = struct.pack(f"<{len(vecs) * 1024}f", *[x for v in vecs for x in v])
            self._send({"dim": 1024, "count": len(vecs), "vectors_f32_b64": base64.b64encode(raw).decode()})

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
