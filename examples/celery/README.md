# Celery succeeded. Is the earlier send accounted for?

The first worker sends a synthetic A2A request and gets a read timeout. It schedules a retry on another queue. A different process runs that retry successfully. This checks whether the first receipt is still missing when the second worker has finished.

## Run locally

From the repository root with Python 3.11, in a fresh environment without your application's broker settings:

```sh
python3.11 -m venv .venv
.venv/bin/python -m pip install 'celery==5.7.0' 'httpx==0.29.0'
.venv/bin/python examples/celery/retry_handoff.py
```

This starts two local solo workers in sequence using Celery's test worker helper, separate queues and a temporary Kombu filesystem broker. Both processes can access the same temporary SQLite file. The remote peer is HTTPX MockTransport. No Redis, live agent, payment, result backend or model is needed. Synthetic task data is discarded on exit.

| Observation | Expected |
|---|---|
| Task post-run signals | RETRY, then SUCCESS |
| Worker processes | 2 |
| Celery task IDs | 1 |
| Outgoing message IDs and attempt IDs | 2 of each |
| Matched, unresolved | 1, 1 |
| Review reason | missing_receipt on the first send |

The second task signal tells you the retried function returned. The first timeout cannot tell you whether the destination applied the first action. The example deliberately calls retry in a sandbox. It is unsafe to infer permission to resend from a missing response.

## Try the next handoff

The script exits nonzero if the expected gap disappears or the two attempts lose their link. Run it in a test job after changing Celery or a routing configuration. To test your own isolated routing, adapt the fixture's two queue names and retry route together. Keep the private test broker and the mock. This is a sequential handoff, not a broker redelivery, worker crash or concurrent duplicate-delivery test.

[Celery retry](https://docs.celeryq.dev/en/stable/userguide/tasks.html#retrying) preserves the task ID. This fixture has exactly one logical action per task. A fresh producer submission can receive a different ID. If one task performs several actions or a job is re-enqueued as new, supply a separate durable business key per authorized action. Do not group by task name or payload. Workers on different hosts need an appropriate shared journal or complete exports from each host, not separate partial checks.

[Sender integration](../../a2a/HTTPX.md) · [Reconcile complete local exports](../../a2a/RECONCILE.md)

[Share a public result or blocker](https://github.com/szymonsheng2045/agent-cost-checks/issues/new?template=field-check.yml) if useful. A high-level description of what your next worker can still correlate is enough. Add a later independent check to the same issue. Keep identifiers and logs private.
