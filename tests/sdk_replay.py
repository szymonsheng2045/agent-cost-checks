"""Optional offline integration checks. Neither SDK calls a network endpoint."""
import json
from pathlib import Path
import subprocess
import sys
import httpx
from portkey_ai import Portkey
from google.protobuf.json_format import MessageToDict
from a2a.types import (Task, TaskState, TaskStatus, TaskStatusUpdateEvent,
                       StreamResponse, SendMessageRequest, Message)

ROOT = Path(__file__).resolve().parents[1]


def run(name, raw):
    p = subprocess.run([sys.executable, str(ROOT / "check.py"), name, "-"],
                       input=raw, capture_output=True)
    assert p.returncode == 1, p.stderr
    return json.loads(p.stdout)


def a2a_fixture():
    request = SendMessageRequest(message=Message(message_id="same-send"))
    original = MessageToDict(request)["message"]["messageId"]
    done = TaskStatus(state=TaskState.TASK_STATE_COMPLETED)
    initial = StreamResponse(task=Task(id="t1", context_id="c1", status=done))
    repeat = StreamResponse(status_update=TaskStatusUpdateEvent(
        task_id="t1", context_id="c1", status=done))
    second = StreamResponse(task=Task(id="t2", context_id="c1", status=done))
    rows = [dict(scope="demo", messageId=original, event=MessageToDict(ev))
            for ev in (initial, repeat, second)]
    raw = b"".join((json.dumps(r) + "\n").encode() for r in rows)
    assert [json.loads(x) for x in (ROOT/"a2a/demo.jsonl").read_bytes().splitlines()] == rows
    report = run("a2a", raw)
    assert report["completion_observations"] == 3
    assert report["distinct_completed_tasks"] == 2
    assert report["task_first_lines"] == [[1, 3]]
    print("A2A SDK envelopes: 3 observations, 2 task IDs, 1 split message")


def export_fixture():
    # The SDK obtains a download URL. Both that endpoint and the JSONL are fixtures.
    base = "https://example.invalid/v1/"
    def mock(req):
        assert req.method == "GET" and req.url.host == "example.invalid"
        if req.url.path == "/v1/logs/exports/demo/download":
            return httpx.Response(200, json={"signed_url": base + "mock-file"})
        assert req.url.path == "/v1/mock-file"
        return httpx.Response(200, content=(ROOT/"portkey/demo.jsonl").read_bytes())

    transport = httpx.MockTransport(mock)
    with httpx.Client(transport=transport, base_url=base) as client:
        api = Portkey(api_key="demo", http_client=client, base_url=base)
        url = api.logs.exports.download(export_id="demo").signed_url
        with httpx.Client(transport=transport) as reader:
            report = run("portkey", reader.get(url).content)
    assert report["known_subtotal_usd"] == "0.0075"
    assert report["missing_cost_lines"] == [4] and report["duplicate_lines"] == [3]
    print("Portkey SDK, mocked download: 1 copy, 1 missing price, USD 0.0075 known")


if __name__ == "__main__":
    a2a_fixture()
    export_fixture()
