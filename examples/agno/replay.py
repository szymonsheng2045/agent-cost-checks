"""Run an actual Agno agent over a scripted, offline model transport and toy ledger."""
import json
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import time

os.environ["AGNO_TELEMETRY"] = "false"
os.environ["AGNO_TRACING"] = "false"
from agno.agent import Agent
from agno.models.openai.like import OpenAILike
import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import journal
from reconcile import reconcile
import watch


def probe(root, deduplicate):
    path = root / "sender.sqlite"
    requests = []
    attempts = []
    operation = "reserve-one-seat"

    def reserve_seat() -> str:
        """Reserve one synthetic seat for this request."""
        attempt = journal.begin(path, "offline", f"send-{len(attempts)}", operation_id=operation)
        attempts.append(attempt)
        # Compare one stable business key with a new key on each execution.
        key = operation if deduplicate else attempt["attemptId"]
        with sqlite3.connect(root / "reservations.sqlite") as db:
            db.execute("CREATE TABLE IF NOT EXISTS reservation(id INTEGER PRIMARY KEY, dedupe TEXT UNIQUE)")
            db.execute("INSERT OR IGNORE INTO reservation(dedupe) VALUES (?)", (key,))
            row = db.execute("SELECT id FROM reservation WHERE dedupe=?", (key,)).fetchone()[0]
        # This is a local adapter. Only the receiver's committed row establishes the effect.
        journal.observe(path, attempt, {"message": {"messageId": "reply-" + str(len(attempts))}},
                        effect_id=f"seat-{row}")
        return "reserved"

    def script(req):
        if req.url.host != "fixture.invalid" or req.url.path != "/v1/chat/completions":
            raise RuntimeError("Unexpected request")
        requests.append(req.method)
        n = len(requests)
        if n == 2:
            assert len(attempts) == 1
            return httpx.Response(500, json={"error": {"message": "simulated post-tool failure",
                                                        "type": "server_error"}})
        ask = n in (1, 3)
        msg = {"role": "assistant", "content": None if ask else "done"}
        if ask:
            msg["tool_calls"] = [{"id": f"call-{n}", "type": "function",
                                  "function": {"name": "reserve_seat", "arguments": "{}"}}]
        return httpx.Response(200, json={"id": f"mock-{n}", "object": "chat.completion",
                                        "created": 1, "model": "fixture",
                                        "choices": [{"index": 0, "message": msg,
                                                     "finish_reason": "tool_calls" if ask else "stop"}]})

    with httpx.Client(transport=httpx.MockTransport(script), trust_env=False) as client:
        model = OpenAILike(id="fixture", api_key="offline", base_url="https://fixture.invalid/v1",
                           max_retries=0, http_client=client)
        agent = Agent(model=model, tools=[reserve_seat], retries=1, delay_between_retries=0, telemetry=False)
        result = agent.run("Reserve one seat")
    with sqlite3.connect(root / "reservations.sqlite") as db:
        rows = db.execute("SELECT count(*) FROM reservation").fetchone()[0]
    report = reconcile([journal.export(path)], require_operations=True)
    events = []
    with watch.state(path) as db:
        observer = watch.Monitor(path, db, output=events.append)
        observer.tick(int(time.time()))
        observer.tick(int(time.time())+30)
    reasons = sorted(event["reason"] for event in events)
    print(json.dumps(dict(stable_key=deduplicate, model_requests=len(requests), tool_calls=len(attempts),
                          final=result.content, receipts=report["matched"], rows=rows, reasons=reasons)))
    assert len(requests) == 4 and len(attempts) == report["matched"] == 2
    assert result.content == "done" and rows == (1 if deduplicate else 2)
    assert reasons == (["operation_multiple_results"] if deduplicate else
                       ["operation_multiple_effects", "operation_multiple_results"])


if __name__ == "__main__":
    for stable in (False, True):
        with TemporaryDirectory() as tmp:
            probe(Path(tmp), stable)
