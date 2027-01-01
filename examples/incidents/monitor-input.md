# Use your own evidence and keep watching

The three browser tools and the command-line checker can be used without signing up.

| Input needed | Where to get it | Tool |
|---|---|---|
| expected / started / received job IDs | durable intake or scheduled deadline list; worker submissions; saved receipts | [Missing tasks](https://a2a-crucible.xyz/agent-missing-task-checker/) |
| operation / physical attempt / receiver record IDs | business request key; a new attempt key before each actual invocation; the committed destination record | [Duplicate writes](https://a2a-crucible.xyz/agent-duplicate-execution-checker/) |
| UTC pulse arrival timestamps | independent observer of one process | [Heartbeat gaps](https://a2a-crucible.xyz/heartbeat-monitor-calculator/) |

Select one completed observation window first. If replacing real IDs locally, preserve equality and distinctness across lists. The results refer to source row numbers. Test the same extraction on a different batch before interpreting a pattern.

## Monitor your actual agent attempts

Use the [sender ZIP and integration examples](../../a2a/HTTPX.md#en) for buffered A2A JSON-RPC requests. For ordinary application jobs, the BullMQ fixture provides a local journal format example. It records an event before each dispatch and a receipt after independently observing the durable result. This is an adaptation example, not a universal BullMQ or APScheduler SDK.

For a private SQLite journal, use the existing Python helpers when possible. The Node.js [BullMQ example](../bullmq/replay.cjs) demonstrates writing the two records directly. The SQLite table is `a2a_events(seq INTEGER PRIMARY KEY, data TEXT NOT NULL)`. Append-only JSON events use the following fields (these are dummy values).

```json
{"kind":"send","scope":"one-tenant-agent","messageId":"logical-message-key","attemptId":"new-physical-attempt-key","operationId":"stable-business-key"}
{"kind":"receipt","scope":"one-tenant-agent","messageId":"logical-message-key","attemptId":"new-physical-attempt-key","taskId":"actual-result-id","state":"COMPLETED","effectId":"durable-receiver-record-id"}
```

Use a new opaque attempt ID on every physical invocation. Keep the operation ID stable only for the same intended business effect. Commit the send record before starting the effect. If recording the receipt fails after the effect, hold for investigation and avoid causing an application retry by propagating only the telemetry error. A successful effect can have a lost receipt. Reconcile a late authoritative observation against the exact saved attempt tuple, as in [recover.py](recover.py). Never attach a legacy receipt to an attempt based only on common operation ID.

Keep the journal in a private directory with restricted permissions and backups. Always adapt on an isolated job first. From this repository root:

```sh
python3 check.py reconcile --journal /path/to/private/sender.sqlite --require-operations
python3 check.py watch --journal /path/to/private/sender.sqlite --lang en
```

The monitor reads the journal every 30 seconds. Default grace for missing/pending receipts is five minutes from first observation. It keeps its own local state so a restart does not keep opening the same incident. It does not perform destination lookups or business retries. The local heartbeat calculator accepts timestamp history manually.

## Optional hosted monitor

The free local watcher can run without a hosted service. If you want to know when the watcher itself stops, the [hosted setup guide](https://a2a-crucible.xyz/a2a-receipt-monitor/#watch) offers a separate 24-hour no-card preview. Pair using the interactive terminal prompt and keep the key private.

1. Start the preview and configure one Slack or Discord destination. Test that notification.
2. Run `python3 check.py watch --journal /path/to/private/sender.sqlite --cloud --lang en` locally and enter your sender key when prompted.
3. Confirm a green heartbeat in the console. Keep your watcher running beside the actual journal. The hosted check receives aggregate counts, categories, status and timestamps. The business IDs and raw journal stay on your machine.
4. Stop the isolated watcher after its first confirmed pulse and observe the cloud console after the 11-minute silence threshold. A scheduled check and delivery can take additional time. Restart it to verify recovery. Do this in your own test environment.
5. Decide whether the optional hosted subscription is worth it for your workload. The renewal rate is US$15/month up to three workflows with one Slack or Discord destination. The checkout displays any first-month offer and applicable terms before purchase.

The hosted monitor watches the local receipt watcher and receipt anomalies. It cannot infer jobs that were never durably recorded or automatically ingest arbitrary application's heartbeat histories. Keep your independent intake/deadline check and receiver read-back in place.

## Tell us where the workflow broke

[Optional public feedback](https://github.com/szymonsheng2045/agent-cost-checks/issues/new?template=monitor.yml) asks whether you checked a first own job, a later different job, or run continuously. Share the missing evidence, general current workaround, and whether the budget owner would consider the hosted option. Do not include logs, IDs, customers, URLs, secrets, screenshots or personal data. An open issue remains optional.

Maintained by the A2A Crucible author with AI assistance. Free scripts and fixtures are MIT licensed.
