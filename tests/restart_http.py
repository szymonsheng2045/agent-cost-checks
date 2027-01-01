"""Loopback only. Drop the sender process after the HTTP server sees the POST."""
import asyncio
import json
import re
from pathlib import Path
import subprocess
import sys
import tempfile

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from sender_audit import SenderAudit


async def child(path, endpoint):
    audit = SenderAudit(path, scope="demo", endpoint=endpoint, require_operations=True)
    async with httpx.AsyncClient(event_hooks=audit.hooks, trust_env=False) as c:
        with audit.operation("A"):
            await c.post(endpoint, json={"jsonrpc": "2.0", "id": "rpc1", "method": "SendMessage",
                                         "params": {"message": {"messageId": "m1"}}})


async def exercise(path):
    received = asyncio.Event()
    calls = []

    async def peer(reader, writer):
        headers = await reader.readuntil(b"\r\n\r\n")
        size = next(int(h.split(b":")[1]) for h in headers.lower().splitlines()
                    if h.startswith(b"content-length:"))
        data = json.loads(await reader.readexactly(size))
        calls.append(data["params"]["message"]["messageId"])
        received.set()
        await reader.read()
        writer.close()

    server = await asyncio.start_server(peer, "127.0.0.1", 0)
    endpoint = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}/rpc"
    async with server:
        p = await asyncio.create_subprocess_exec(sys.executable, __file__, path, endpoint)
        try:
            await asyncio.wait_for(received.wait(), 10)
        finally:
            if p.returncode is None:
                p.kill()
            await p.wait()
        assert calls == ["m1"] and p.returncode != 0
    for _ in range(3):
        run = subprocess.run([sys.executable, str(ROOT/"check.py"), "reconcile",
                              "--require-operations", "--journal", path],
                             timeout=10, text=True, capture_output=True)
        assert run.returncode == 1, run.stderr
        r = json.loads(run.stdout)
        assert r["attempts"] == r["unresolved"] == r["operations"]["requests"] == 1
        assert not r["retry_authorized"]
    print("Loopback HTTP, killed sender, three independent reads, one unresolved attempt")


if __name__ == "__main__":
    if len(sys.argv) == 3:
        if not re.fullmatch(r"http://127[.]0[.]0[.]1:[0-9]{1,5}/rpc", sys.argv[2]):
            raise SystemExit("Loopback only")
        asyncio.run(child(*sys.argv[1:]))
    else:
        with tempfile.TemporaryDirectory() as tmp:
            asyncio.run(exercise(str(Path(tmp)/"sends.sqlite")))
