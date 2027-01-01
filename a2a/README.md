# Three completions, two tasks, one original message

**Did the first reply disappear?** [Reconcile outbound attempts with receipts](RECONCILE.md) to keep a successful retry from hiding a missing first result. This page covers event-only mode. Its `ok` result applies only to supplied events.

From the [repository root](../), run `python3 check.py a2a --demo` on the [three sample observations](demo.jsonl). A review result exits 1.

| Line | Observation | Effect |
|---|---|---|
| 1 | Task t1 completes | First completed task |
| 2 | A status update repeats completion for t1 | No new task |
| 3 | Task t2 completes for the same outbound message | Review a possible second execution |

Try deleting the third line in a private copy. Run `python3 check.py a2a copy.jsonl`. Expect one completed task, one repeated observation and no split. Identical state observations can also come from polling or snapshots.

## Bring your own events

Use one wrapper per line. Keep only task snapshots and status updates. The wrapper is a local convention. Inside `event`, use an A2A v1 JSON task or statusUpdate envelope.

    {"scope":"agent-a/tenant-b/sender-c","messageId":"outbound-1","event":{"task":{"id":"task-a","contextId":"context-1","status":{"state":"TASK_STATE_COMPLETED"}}}}

- Supply a stable scope per agent, tenant and sender. Use the **original outbound messageId** captured at send time. Keep it attached to stream observations using your client-side correlation map. If it is unknown, skip this analysis. Never substitute a response message ID or group solely by context.
- Use arrival order. Keep the same scope and message ID for retransmissions. A new message can continue the same task. Different scopes can reuse task IDs.
- Conflicting terminal states, missing terminal observations, nonterminal observations after a terminal state or multiple task IDs for a message require review. Conflicting terminals are excluded from completed counts. A context change for one scoped task invalidates the input. A failed, canceled or rejected task can be consistently recorded without counting as completed.
- Review the first line numbers for each split. Check executor records and provider receipts separately. Two IDs can be intentional. A single task may perform multiple calls. Completion alone cannot establish acceptance, execution count or cost.

## Independent execution counter

The [in-memory test](../tests/local_agent.py) sends the same message ID twice to the Python SDK 1.4.1 default handler and deliberately observes the first returned task twice. In this setup the executor ran twice. The checker sees three completed observations, two completed task IDs and one split. Different handlers can produce different results. Compare [the prior idempotency experiment](https://github.com/a2aproject/A2A/discussions/2206) and the [protocol specification](https://a2a-protocol.org/latest/specification/).

If agent versions changed too, you can also [compare their declared capabilities locally in the browser](https://a2a-crucible.xyz/a2a-agent-compatibility-checker/). That separate check takes Agent Cards, not these event rows.
