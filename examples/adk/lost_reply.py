"""One synthetic timeout, one manual repeat, one unrelated request. No model."""
import asyncio
import json
from pathlib import Path
import subprocess
import sys

import httpx
from a2a.client import ClientConfig, ClientFactory
from a2a.types import AgentCapabilities, AgentCard, AgentInterface
from google.adk.agents.remote_a2a_agent import RemoteA2aAgent
from google.adk.runners import InMemoryRunner
from google.genai import types

CHECK = Path(__file__).resolve().parents[2] / "check.py"
# Test oracle, set by the caller before each run. Never inferred from text.
INTENTS = ["request-A", "request-A", "request-B"]


async def exercise(recorder=None):
    messages, tasks = [], []

    def peer(request):
        rpc = json.loads(request.content)
        assert request.url.host == "peer.invalid" and rpc["method"] == "SendMessage"
        messages.append(rpc["params"]["message"])
        if recorder:
            recorder.before(operation, messages[-1]["messageId"])
        n = len(messages)
        task = {
            "id": f"t{n}", "contextId": "c",
            "status": {"state": "TASK_STATE_COMPLETED", "message": {
                "messageId": f"reply{n}", "role": "ROLE_AGENT",
                "parts": [{"text": "ok"}],
            }},
        }
        tasks.append(task)  # independent fixture record, including the withheld reply
        if n == 1:
            raise httpx.ReadTimeout("simulated reply loss", request=request)
        if recorder:
            recorder.returned(task)
        return httpx.Response(200, json={
            "jsonrpc": "2.0", "id": rpc["id"], "result": {"task": task},
        })

    card = AgentCard(
        name="peer", description="fixture", version="1",
        capabilities=AgentCapabilities(),
        supported_interfaces=[AgentInterface(
            url="https://peer.invalid/rpc", protocol_binding="JSONRPC",
            protocol_version="1.0",
        )],
        default_input_modes=["text/plain"], default_output_modes=["text/plain"],
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(peer), trust_env=False) as http:
        factory = ClientFactory(ClientConfig(httpx_client=http, streaming=False))
        agent = RemoteA2aAgent(name="peer", agent_card=card, a2a_client_factory=factory)
        async with InMemoryRunner(agent=agent, app_name="lab") as runner:
            session = await runner.session_service.create_session(app_name="lab", user_id="u")
            for index, operation in enumerate(INTENTS):
                msg = types.Content(role="user", parts=[types.Part(text="check stock")])
                events = [e async for e in runner.run_async(
                    user_id="u", session_id=session.id, new_message=msg
                )]
                assert len(messages) == index + 1, "expected one send per explicit invocation"
                if index == 0:
                    assert any(e.error_code == "A2A_CLIENT_ERROR" and
                               "timed out" in e.error_message.lower() for e in events)
                else:
                    assert not any(e.error_code for e in events)
                    assert any(e.content and any(p.text == "ok" for p in e.content.parts)
                               for e in events)
    return messages, tasks


def check(label, keys, tasks, late, expected):
    rows = []
    for i, (key, task) in enumerate(zip(keys, tasks)):
        ids = dict(scope="demo", messageId=key, attemptId=f"attempt-{i+1}")
        rows.append(dict(kind="send", **ids))
        if i:
            rows.append(dict(kind="receipt", event={"task": task}, **ids))
        else:
            held = dict(kind="receipt", event={"task": task}, **ids)
    if late:
        rows.append(held)  # simulate a verified, correctly linked receipt arriving later
    run = subprocess.run(
        [sys.executable, str(CHECK), "reconcile", "-"],
        input="".join(json.dumps(row) + "\n" for row in rows),
        capture_output=True, text=True, timeout=15,
    )
    assert run.returncode == int(bool(expected)), run.stderr
    report = json.loads(run.stdout)
    reasons = [issue["reason"] for issue in report["issues"]]
    assert reasons == expected and report["retry_authorized"] is False
    assert report["unresolved"] == int(not late)
    print(label, report["result"], *reasons)


def main():
    if not __debug__:
        raise SystemExit("Run without -O so the checks execute.")
    messages, tasks = asyncio.run(exercise())
    wire = [m["messageId"] for m in messages]
    assert len(set(wire)) == 3
    print("Distinct outbound message IDs", len(set(wire)))
    print("Parts per send", [len(m["parts"]) for m in messages])
    print("Context present", [bool(m.get("contextId")) for m in messages])
    check("Before lookup, caller keys", INTENTS, tasks, False, ["missing_receipt"])
    check("Before lookup, one session key", ["session"] * 3, tasks, False,
          ["missing_receipt", "multiple_results"])
    check("After lookup, wire keys", wire, tasks, True, [])
    check("After lookup, caller keys", INTENTS, tasks, True, ["multiple_results"])


if __name__ == "__main__":
    main()
