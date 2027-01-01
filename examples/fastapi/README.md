# What survived the 202?

This fixture runs a real loopback Uvicorn child. A FastAPI BackgroundTasks handler meets the parent at a pipe barrier, so the parent has read the 202 before it releases the child to exit. The receiver is a toy SQLite table. There is no remote service, account, API key or automatic retry. Only the disposable child exits abruptly.

## Reproduce

From the repository root on Linux or macOS with Python 3.11, in an empty virtual environment. Dependency installation needs network access. The experiment runs locally.

```sh
python3.11 -m venv .venv
.venv/bin/python -m pip install -r examples/fastapi/requirements.txt
.venv/bin/python examples/fastapi/after_202.py
```

| Exit point | HTTP | Receiver rows | What a separate watcher can establish |
| --- | --- | --- | --- |
| Before the first send record | 202 | 0 | No attempt to match |
| After commit, before saving the receipt | 202 | 1 | One alert, no repeat across watcher restart, then clear after reading the matching receipt |
| After both writes | 202 | 1 | No alert |

The parent checks the child exit code, both ledgers and the notification sequence. The monitor uses a zero grace period and advances its observation clock for deterministic tests. It never retries the business action. The recovered receipt comes from a read-only lookup by original attempt in this single-row fixture. Replace that lookup with authenticated receiver evidence in your application.

## Try one route

1. Put the test in CI before changing a background job. If your acceptance guarantee starts at HTTP 202, commit a durable work item **before** returning the response. Check accepted items against started attempts separately. A sender journal alone cannot see work that never started.
2. For one real outbound operation, commit `journal.begin` before sending. Keep a stable opaque operation ID across retries and append `journal.observe` only after matching peer evidence. See [the HTTPX adapter](../../a2a/HTTPX.md#en) for A2A JSON-RPC. Arbitrary background jobs need explicit instrumentation.
3. Keep the watcher outside the Uvicorn process so it can report a gap while the API is restarting. Start with a throwaway route and an isolated directory. Do not terminate a live server for this exercise.

## Keep checking

The demo discards its synthetic files. With your **own instrumented** sender journal, run this separately from the application, from the repository root.

```sh
python3 check.py watch --journal /path/to/sender.sqlite --grace 300
```

The [local watcher](../../a2a/WATCH.md#en) is free. One watcher per journal. A five-minute default grace period starts when a missing reply is first observed. Keep keys and the SQLite files private. For a later check, use a different job on another day. Repeating this fixture does not establish real adoption.

[A2A Crucible setup](https://a2a-crucible.xyz/a2a-agent-compatibility-checker/#watch) includes an optional 24-hour hosted preview without a card. It monitors the watcher itself and can notify one Slack or Discord destination. A separate subscription renews at US$15/month for up to three workflows after any introductory discount. The preview does not auto-enroll you. Only use cloud mode with approval to share timestamps, health, change markers and aggregate issue counts.

[Optional public feedback for FastAPI](https://github.com/szymonsheng2045/agent-cost-checks/issues/new?template=monitor.yml&title=%5Bfastapi%20monitor%5D%20) · Which check still needs a person, and what would replace it? Update the same issue if a later job changes the answer. Never post raw logs, keys, identifiers, personal or customer data.
