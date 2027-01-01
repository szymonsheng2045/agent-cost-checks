"""Unmodified ADK peer. Three explicit invocations and no remote model."""
import asyncio
from contextlib import nullcontext
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import httpx
from a2a.client import ClientConfig, ClientFactory
from a2a.types import AgentCapabilities, AgentCard, AgentInterface
from google.adk.agents.remote_a2a_agent import RemoteA2aAgent
from google.adk.runners import InMemoryRunner
from google.genai import types

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from sender_audit import SenderAudit

URL = "https://peer.invalid/rpc"


async def run(db, instrument):
    seen = []

    def peer(request):
        rpc = json.loads(request.content)
        assert rpc["method"] == "SendMessage"
        seen.append(rpc["params"]["message"]["messageId"])
        assert b"private-key-" not in request.content
        n = len(seen)
        if n == 1:
            raise httpx.ReadTimeout("simulated reply loss", request=request)
        task = {"id": f"t{n}", "contextId": "c", "status": {
            "state": "TASK_STATE_COMPLETED", "message": {
                "messageId": f"response{n}", "role": "ROLE_AGENT", "parts": [{"text": "ok"}]}}}
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": rpc["id"], "result": {"task": task}})

    card = AgentCard(
        name="peer", description="fixture", version="1", capabilities=AgentCapabilities(),
        supported_interfaces=[AgentInterface(url=URL, protocol_binding="JSONRPC", protocol_version="1.0")],
        default_input_modes=["text/plain"], default_output_modes=["text/plain"],
    )
    audit = SenderAudit(db, scope="demo", endpoint=URL, require_operations=True)
    results = []
    async with httpx.AsyncClient(transport=httpx.MockTransport(peer), trust_env=False,
                                 event_hooks=audit.hooks if instrument else {}) as http:
        factory = ClientFactory(ClientConfig(httpx_client=http, streaming=False))
        agent = RemoteA2aAgent(name="peer", agent_card=card, a2a_client_factory=factory)
        async with InMemoryRunner(agent=agent, app_name="lab") as runner:
            session = await runner.session_service.create_session(app_name="lab", user_id="user")
            for key in ["private-key-A", "private-key-A", "private-key-B"]:
                msg = types.Content(role="user", parts=[types.Part(text="same stock inquiry")])
                with audit.operation(key) if instrument else nullcontext():
                    events = [e async for e in runner.run_async(
                        user_id="user", session_id=session.id, new_message=msg)]
                results.append([(e.error_code, [p.text for p in e.content.parts] if e.content else [])
                                for e in events])
    assert len(seen) == len(set(seen)) == 3
    assert any(code == "A2A_CLIENT_ERROR" for code, _ in results[0])
    assert all(any("ok" in parts for _, parts in result) for result in results[1:])
    return results


async def main():
    if not __debug__:
        raise SystemExit("Run without -O so the checks execute.")
    with TemporaryDirectory() as folder:
        db = Path(folder) / "sender.db"
        baseline = await run(db, False)
        assert not db.exists()
        assert baseline == await run(db, True)
        # A fresh reader has only the durable journal, with no in-memory request association.
        report = await SenderAudit(db, scope="demo", endpoint=URL, require_operations=True).report()
        assert (report["attempts"], report["matched"], report["unresolved"]) == (3, 2, 1)
        assert report["operations"]["requests"] == 2
        assert [f["reason"] for f in report["issues"]] == ["missing_receipt"]
        assert "private-key-" not in json.dumps(report)
        assert b"same stock inquiry" not in db.read_bytes()
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
