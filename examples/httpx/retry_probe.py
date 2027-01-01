"""Local HTTPX policy regression probe. A mock counts calls beneath the retry layer."""
import asyncio
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import httpx
from httpx_retries import Retry, RetryTransport

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from sender_audit import SenderAudit

URL = "https://peer.invalid/rpc"


async def probe(build_transport, *, repeat_on_503=False):
    """The factory must wrap only the supplied mock. Use a synthetic policy, never a live client."""
    observed = []

    def peer(request):
        if str(request.url) != URL or request.method != "POST":
            raise ValueError("Expected the local POST fixture")
        rpc = json.loads(request.content)
        observed.append(rpc["params"]["message"]["messageId"])
        if len(observed) == 1:
            return httpx.Response(503)
        task = {"id": "t", "status": {"state": "TASK_STATE_COMPLETED"}}
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": rpc["id"], "result": {"task": task}})

    with TemporaryDirectory() as folder:
        audit = SenderAudit(Path(folder) / "sender.db", endpoint=URL, scope="demo", require_operations=True)
        transport = build_transport(httpx.MockTransport(peer))
        statuses = []
        async with httpx.AsyncClient(transport=transport, event_hooks=audit.hooks, trust_env=False) as c:
            with audit.operation("example-action"):
                for index in range(2 if repeat_on_503 else 1):
                    rpc = {"jsonrpc": "2.0", "method": "SendMessage", "id": index,
                           "params": {"message": {"messageId": "same-wire-message"}}}
                    response = await c.post(URL, json=rpc)
                    statuses.append(response.status_code)
                    if response.status_code != 503:
                        break
        report = await audit.report()
        if not observed:
            raise RuntimeError("The supplied mock never received a call")
        return dict(statuses=statuses, mock_calls=len(observed), hook_attempts=report["attempts"],
                    unresolved=report["unresolved"], gap=len(observed)-report["attempts"])


def default_methods(mock):
    return RetryTransport(transport=mock, retry=Retry(total=1, status_forcelist=[503]))


def post_opt_in(mock):
    # Deliberate negative control, restricted to the in-memory mock.
    return RetryTransport(transport=mock, retry=Retry(total=1, allowed_methods=["POST"],
                                                    status_forcelist=[503]))


async def main():
    cases = {
        "default_methods": await probe(default_methods),
        "post_opt_in": await probe(post_opt_in),
        "explicit_repeat": await probe(default_methods, repeat_on_503=True),
    }
    print(json.dumps(cases, indent=2))
    expected = [([503], 1, 1, 1, 0), ([200], 2, 1, 0, 1), ([503, 200], 2, 2, 1, 0)]
    if [tuple(r.values()) for r in cases.values()] != expected:
        raise SystemExit("Unexpected observation. Review the policy and dependency versions.")


if __name__ == "__main__":
    asyncio.run(main())
