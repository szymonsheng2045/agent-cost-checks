# BullMQ: a completed job can still have an unresolved attempt

This local experiment uses BullMQ 6.9.13, ioredis 6.2.0, Redis 8.6.2 and Node.js 24.22.1. Python 3.9+ runs the existing journal checker. The parent terminates a disposable worker immediately after its synthetic reservation is committed in SQLite. The Redis job has not completed at that point. A new worker picks up the stalled job. The Redis instance uses a private Unix socket in a temporary directory, with no TCP listener, persistence, external requests or actual reservations.

```sh
# From the repository root
cd examples/bullmq
npm ci --ignore-scripts --no-audit --no-fund
node replay.cjs
```

| Receiver policy | Completed Redis job | Physical executions | Receiver rows | Missing attempt receipts |
|---|---:|---:|---:|---:|
| Separate key on each attempt | 1 | 2 | 2 | 1 |
| Stable business key enforced by a unique constraint | 1 | 2 | 1 | 1 |

Both cases use the same job ID and attempts: 1. Stalled-job recovery is a separate mechanism. The toy receiver's unique key prevents duplicate simulated reservations. The checker reports the remaining receipt gap in both cases.

Background: [BullMQ important notes](https://docs.bullmq.io/bull/important-notes) and [a developer's duplicate-email report](https://github.com/taskforcesh/bullmq/issues/5220). This fixture tests worker termination and stalled recovery. The report's specific connection-loss behavior is separate.

## Try your own data

[Duplicate execution checker](https://a2a-crucible.xyz/agent-duplicate-execution-checker/) takes three spreadsheet columns: operationId, attemptId, effectId. The same business intent must have a stable ID across deliveries. Each actual worker execution gets its own attempt ID, for example an opaque UUID created before work. Use a durable destination record ID from the receiver as effectId. Leave it empty if the outcome is unknown. Scope a batch to one relevant namespace and use synthetic or redacted keys.

For the CLI, create an input JSON array with one CSV string using [the template](../incidents/duplicate.json), then run `node ../incidents/incident-check.cjs duplicate < input.json`. Exit 1 requests review. A record that appears more than once may be legitimate. Confirm expected cardinality and destination evidence before classifying damage or relaunching.

## Continuous check

[Private journal pattern](../incidents/monitor-input.md) shows the recording boundary. The test actually creates the same append-only SQLite schema as the receipt watcher and runs the local checker on it. Copy the two recording points from replay.cjs into a copy of your own processor and use your real receiver's persistent ID. Set a unique per-invocation attempt ID; do not copy our fixture's first/retry constants.

Use the [optional field feedback form](https://github.com/szymonsheng2045/agent-cost-checks/issues/new?template=monitor.yml&title=%5BBullMQ%20receipt%20monitor%5D%20) to describe whether a first own job was checked, which evidence was missing, and how you currently decide a safe rerun. Please share counts and a general description only.

Maintained by the A2A Crucible author. AI assistance was used to draft the test and documentation. The experiment is MIT licensed.
