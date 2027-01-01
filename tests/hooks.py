"""Optional HTTPX checks. All network requests use an in-process mock."""
import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sender_audit import SenderAudit
import journal

URL = "https://unit.invalid/rpc"


def send(mid):
    return {"jsonrpc": "2.0", "id": "reused", "method": "SendMessage",
            "params": {"message": {"messageId": mid, "parts": [{"text": "PRIVATE_PROMPT"}]}}}


def read(task):
    return dict(send("unused"), method="GetTask", params={"id": task})


def result(mid, state="COMPLETED"):
    return {"id": mid, "status": {"state": state}}


def response(data, rid="reused"):
    return httpx.Response(200, json={"jsonrpc": "2.0", "id": rid, "result": data})


class Hooks(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Path(folder.name)/"audit.db"
        self.audit = self.make()

    def make(self, scope="s", **kw):
        return SenderAudit(self.db, scope=scope, endpoint=URL, **kw)

    def client(self, handler, audit=None):
        return httpx.AsyncClient(transport=httpx.MockTransport(handler), trust_env=False,
                                 event_hooks=(audit or self.audit).hooks)

    async def test_concurrent(self):
        async def peer(req):
            m = json.loads(req.content)["params"]["message"]["messageId"]
            await asyncio.sleep((31-int(m))/1000)
            return response({"task": result("task-"+m)})
        async with self.client(peer) as client:
            async def invoke(n):
                with self.audit.operation("op-"+str(n)):
                    await client.post(URL, json=send(str(n)), headers={"Authorization":"PRIVATE_HEADER"})
            await asyncio.gather(*(invoke(n) for n in range(32)))
        report = await self.audit.report()
        self.assertEqual(report["operations"]["requests"], 32)
        self.assertEqual(report["matched"], 32)
        self.assertEqual(report["result"], "ok")
        rows = list(map(json.loads, journal.export(self.db).splitlines()))
        for r in rows:
            if r["kind"]=="send":
                self.assertEqual(r["operationId"], "op-"+r["messageId"])
            else:
                self.assertEqual(r["taskId"], "task-"+r["messageId"])
        self.assertNotIn(b"PRIVATE", self.db.read_bytes())

    async def test_recover_read(self):
        async with self.client(lambda r: response({"task": result("known","WORKING")})) as c:
            await c.post(URL, json=send("m"))
        self.assertEqual((await self.audit.report())["unresolved"], 1)
        fresh = self.make()
        async with self.client(lambda r: response(result("known")), fresh) as c:
            for _ in range(3):
                await c.post(URL, json=read("known"))
        r = await fresh.report()
        self.assertEqual((r["attempts"], r["matched"],r["repeated_observations"]), (1,1,2))

    async def test_no_guessing(self):
        async with self.client(lambda r: response({"task": result("known","WORKING")})) as c:
            for key in ("a","b"):
                await c.post(URL, json=send(key))
        async with self.client(lambda r: response(result("known"))) as c:
            await c.post(URL, json=read("known"))
        self.assertEqual((await self.audit.report())["unresolved"], 2)

    async def test_scopes(self):
        async with self.client(lambda r: response({"task": result("known","WORKING")})) as c:
            await c.post(URL, json=send("x"))
        other = self.make("s2")
        async with self.client(lambda r: response(result("known")),other) as c:
            await c.post(URL,json=read("known"))
        async with self.client(lambda r: response({"message":{"messageId":"direct"}}),other) as c:
            await c.post(URL,json=send("x"))
        self.assertEqual((await other.report())["matched"], 1)
        self.assertEqual((await self.audit.report())["unresolved"], 1)
        self.assertEqual((await self.audit.report())["attempts"], 1)

    async def test_preflight(self):
        calls=[]
        a = self.make(require_operations=True)
        async with self.client(lambda req: calls.append(req),a) as c:
            with self.assertRaises(ValueError):
                await c.post(URL, json=send("x"))
            with a.operation("order"):
                for data in [dict(send("m"),method="SendStreamingMessage"),send(""),dict(send("m"),params={"tenant":"other"})]:
                    with self.assertRaises(ValueError):
                        await c.post(URL,json=data)
                with self.assertRaises(ValueError):
                    await c.post(URL+"/other",json=send("m"))
                with patch("journal.begin", side_effect=OSError):
                    with self.assertRaises(OSError):
                        await c.post(URL,json=send("m"))
        self.assertFalse(calls)
        self.assertFalse(self.db.exists())

    async def test_invalid_responses(self):
        replies=[response({"task": result("x")},"wrong"),httpx.Response(500),
                 httpx.Response(200,content=b'{"jsonrpc":"2.0","id":"reused","id":"reused","result":{}}'),
                 response({"task": result("x"),"message":{"messageId":"m"}})]
        async with self.client(lambda req: replies.pop()) as c:
            for n in range(4):
                await c.post(URL,json=send(str(n)))
        self.assertEqual((await self.audit.report())["unresolved"], 4)

    async def test_success_preserved(self):
        async with self.client(lambda r: response({"task":result("t")})) as c:
            with patch("journal.observe",side_effect=OSError):
                r=await c.post(URL,json=send("m"))
        self.assertEqual(r.json()["result"]["task"]["id"], "t")
        self.assertEqual((await self.audit.report())["unresolved"], 1)

    async def test_timeout_and_retry(self):
        def peer(req):
            if json.loads(req.content)["params"]["message"]["messageId"]=="m":
                raise httpx.ReadTimeout("explicit test",request=req)
            return response({"task":result("t")})
        async with self.client(peer) as c:
            with self.audit.operation("one"):
                with self.assertRaises(httpx.ReadTimeout):
                    await c.post(URL,json=send("m"))
                await c.post(URL,json=send("m2"))
        r=await self.make().report()
        self.assertEqual((r["operations"]["requests"],r["unresolved"],r["matched"]), (1,1,1))
        self.assertFalse(r["retry_authorized"])


if __name__ == "__main__":
    unittest.main()
