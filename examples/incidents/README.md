# Three incident checks for agent jobs

Use the browser links below or run the same checks offline with Node.js 18+. No installation, provider account or API key. Nothing in this folder resends a job.

| Evidence you have | Browser tool | First local input |
| --- | --- | --- |
| Accepted, dispatched and acknowledged jobs | [Find missing jobs](https://a2a-crucible.xyz/agent-missing-task-checker/) | [missing.json](missing.json) |
| Tool attempts and durable record IDs | [Check duplicate execution](https://a2a-crucible.xyz/agent-duplicate-execution-checker/) | [duplicate.json](duplicate.json) |
| One monitor’s heartbeat times | [Check heartbeat gaps](https://a2a-crucible.xyz/heartbeat-monitor-calculator/) | [heartbeat.json](heartbeat.json) |

## Reproduce the checks

Run these commands from this folder. All three supplied examples deliberately exit 1. On a shell with automatic failure handling, run them individually.

```sh
node test.cjs
node incident-check.cjs missing --demo
node incident-check.cjs duplicate --demo
node incident-check.cjs heartbeat --demo
```

For a new batch, copy a fixture outside this checkout. Edit its JSON array, keeping the order of its strings. Use a fresh destination file so an existing report is not overwritten.

```sh
node incident-check.cjs missing < /path/to/input.json > /path/to/report.json
```

Exit 0 means no flags in the supplied evidence. Exit 1 means a review is needed, including late pulses, repeated rows and shared writes. Exit 2 means invalid input. Output includes line numbers and may include calculated UTC thresholds. It omits business identifiers. Keep real inputs private. Do not automatically retry on a nonzero exit.

- **missing** takes three newline-separated ID lists in one array. Use a stable job key, one scope and one observation window. With the fixture, one job has no send and one has no receipt. An empty string means an empty observed list. A missing dispatch record alone cannot prove a missed execution.
- **duplicate** takes one CSV or tab-delimited string. Use operationId, attemptId, effectId in order. A blank final field means unknown. Use simple IDs without spaces, commas or quotes. Within one operation the fixture shows two distinct writes, while another operation has two attempts but one destination ID. Ensure one write is expected and compare the receiver ledger.
- **heartbeat** takes four strings. Provide increasing UTC timestamps separated by newlines, check time, expected interval in seconds, and total silence threshold in seconds. Use whole seconds and a UTC Z suffix. The fixture has one closed gap and one still open. Threshold crossing does not show that a message was delivered.

Limit inputs to 10,000 rows per field, 500,000 characters per string, and 8 MB of JSON on stdin. Do not paste prompts, keys or customer data. These examples are synthetic teaching cases, separate from the framework experiments.

## Reproduce the underlying failures

1. [FastAPI process exits](../fastapi/) returned HTTP 202 in all three cases. Stopping before dispatch left no attempt to reconcile. Stopping after the destination commit left one row and a missing receipt. Use an independent intake list.
2. [Agno retries](../agno/) used a real agent loop and a scripted model failure. Two tool replies corresponded to two reservation rows with per-attempt keys or one row with a stable enforced business key.
3. Run `python3 dropout.py` with Python 3.11 from this checkout. The test captures local heartbeats at 0 and 300 seconds, stops only the disposable child process, and applies the timeout predicate in temporary SQLite with an accelerated clock. At 659 seconds of silence the row stays online. The transition opens once at 660 seconds, stays offline at 720 and clears on an injected recovery at 750. The test does not contact a hosted service or measure notification latency.

For scheduled checks, start with the [local journal watcher](../../a2a/WATCH.md#en). For a reproducible citation, link a version of this folder at a specific commit and the relevant browser page’s `#experiment` section. Include the framework version and distinguish the simulated clock or model from real production outcomes.

Maintained by the A2A Crucible author. AI assistance was used for code, tests and documentation. The checks are MIT licensed.


## Framework-specific checks

- [BullMQ worker recovery](../bullmq/): two executions under the same job ID, using actual isolated Redis and SQLite.
- [APScheduler](../apscheduler/): compare three intended deadlines against coalesced execution and measure a heartbeat gap.
- [Recover a lost first observation](recover.py): a local child exits after a saved application receipt. Exact attempt identity permits read-back and closes an active watcher incident. A before-dispatch or legacy row remains unresolved.
- [Use your own data and keep monitoring](monitor-input.md): input mapping and optional independently hosted heartbeat setup.

### Adapter for a concrete gateway receipt shape

[hexagon_view.sql](hexagon_view.sql) adapts the public Hexagon synthetic fixture at commit 201016c7 (its saved receipts include the original physical attempt). Apply the view only to an isolated copy of that fixture's authoritative application receipt DB. It intentionally omits older rows missing an attempt and leaves effectId unknown. The receipt ID itself is insufficient evidence of a business write. Run `python3 examples/incidents/hexagon_adapter_test.py` from the root to test the adapter against synthetic rows, then use the v0.6.0 watch command:

```sh
sqlite3 application-copy.sqlite < examples/incidents/hexagon_view.sql
python3 check.py watch --journal journal-copy.sqlite --receipts-db application-copy.sqlite
```

The two paths must refer to compatible copies of the same run. Adapt operation_id to a trusted stable operation key if your recorder begins using one. Do not point the fixture SQL at a production database without verifying the local grant and receipt contract. See [the four-language release guide](../../a2a/RECOVERY.md).
