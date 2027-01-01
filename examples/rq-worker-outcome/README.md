# RQ job status and actual file outcome after two crash points

This example runs a private Redis process and genuine RQ 3.1.0 workers. It uses a separate durable sender journal, a loopback authenticated HTTPS result checker, and file SHA-256 verification. No external API or model is called.

The first worker is deliberately killed just after RQ has dequeued a job from two queues and before it launches a workhorse. The job remains marked queued in this fixture, without being in either queue, its intermediate list, or the checked registries. A second real workhorse writes a uniquely bound CSV, fsyncs it, and exits before returning its outcome. RQ marks that job failed, but the actual file passes verification.

The separate sender journal records both attempted dispatches before enqueue. No terminal A2A receipt is fabricated. Downstream verification counts one confirmed effect and one unconfirmed outcome while both missing receipt incidents remain. The retry guard holds both requests for a human or policy-based decision without issuing another job.

Run from the repository root with Python 3.11+ and redis-server/openssl on PATH. The test was run with Python 3.14, RQ 3.1.0, redis-py 8.2.1 and Redis 8.6.2.

```bash
python -m venv .venv
. .venv/bin/activate
pip install rq==3.1.0 redis==8.2.1
python examples/rq-worker-outcome/verify.py
```

The script starts its own ephemeral Unix socket-only Redis, never flushes an existing database, uses synthetic data, and terminates its own worker processes. Compare the first missing job to the [related upstream RQ report](https://github.com/rq/rq/issues/2619). Our fixture is an independent check on the latest 3.1 release; it does not assert that every deployment has this failure. A reported failed job and a durable file confirmation are separate facts. Missing file evidence cannot prove that a retry is safe, and the sender's guard does not replace receiver-side idempotency.

For repeat monitoring, see the [watch guide](../../a2a/WATCH.md) and [business outcome guide](../../a2a/BUSINESS.md).
