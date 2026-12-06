import json
import os
import subprocess
import sys

import anyio
import pytest
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

pytestmark = pytest.mark.integration


def cli(*args, env):
    return subprocess.run([sys.executable, "-m", "recallfold", *args], capture_output=True, text=True, env=env, check=False)


def test_cli_round_trip(db, test_dsn):
    env = {**os.environ, "RECALLFOLD_DSN": test_dsn}
    env.pop("RECALLFOLD_EMBED_URL", None)
    out = cli("remember", "the staging cluster is in Frankfurt", "--json", env=env)
    assert out.returncode == 0, out.stderr
    new = json.loads(out.stdout)["id"]
    found = json.loads(cli("search", "staging cluster", "--json", env=env).stdout)
    assert found["items"][0]["id"] == new and found["meaning"] == "off"
    refused = cli("remember", "token: " + "ghp" + "_" + "x1Y2" * 9, env=env)
    assert refused.returncode != 0 and "secret" in refused.stderr and "x1Y2" not in refused.stderr


def test_mcp_server_tools(db, test_dsn):
    env = {**os.environ, "RECALLFOLD_DSN": test_dsn, "RECALLFOLD_NO_EMBED": "1"}

    async def run():
        params = StdioServerParameters(command=sys.executable, args=["-m", "recallfold", "mcp"], env=env)
        async with stdio_client(params) as (r, w), ClientSession(r, w) as s:
            await s.initialize()
            names = sorted(t.name for t in (await s.list_tools()).tools)
            assert names == ["fold", "read", "remember", "search", "supersede"]
            a = await s.call_tool("remember", {"text": "We pick Postgres for the queue", "kind": "decision"})
            old = json.loads(a.content[0].text)["id"]
            b = await s.call_tool("remember", {"text": "Queue moved to SQS", "kind": "decision", "supersedes": old})
            new = json.loads(b.content[0].text)["id"]
            found = json.loads((await s.call_tool("search", {"query": "queue"})).content[0].text)
            assert {i["id"] for i in found["items"]} == {old, new}
            assert any(i["text"].startswith("[OUTDATED") for i in found["items"])
            whole = json.loads((await s.call_tool("read", {"id": old})).content[0].text)
            assert whole["superseded_by"] == new
    anyio.run(run)
