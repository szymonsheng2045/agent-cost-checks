# Can a successful retry hide a lost reply?

Yes. A gateway can disappear after a remote executor runs and before the sender learns the task ID. A second send can then produce the only task you see. Use the **sender's outbound journal** to check for gaps.

[Check CSV or JSONL in your browser](https://a2a-crucible.xyz/a2a-agent-compatibility-checker/#receipts) or use Python 3.9+ from the repository root. No API key or model needed.

```sh
python3 check.py reconcile --demo
```

The [three-line fixture](attempts.jsonl) has two sends and one completed task. Expect exit **1**, two attempts and one unresolved attempt on line 1. Try changing the receipt's attemptId from retry to first. The missing receipt moves to line 2. The original message ID alone cannot assign this response.

## Does your SDK generate a new message ID on each call?

[Use operationId to group the same business action](OPERATIONS.md). In that mode, preserve each outbound messageId on the send and its receipts and put the stable caller key on every send. The shared-message example below covers clients that preserve the original wire ID.

## Use existing logs

```sh
python3 check.py reconcile sends.csv receipts.jsonl
```

One combined file works too. File order does not matter. Use a complete snapshot with one row per send and per observation. The first row of a CSV is a header. Use UTF-8, one physical line per row, up to 8 files, 8 MiB and 50,000 data rows combined. Use short opaque string IDs (1–512 characters). Keep metadata only, with no prompts or credentials. The same files work in the browser.

```csv
kind,scope,messageId,attemptId,taskId,state
send,store/a,m1,try1,,
send,store/a,m1,try2,,
receipt,store/a,m1,try2,t2,COMPLETED
```

- **scope** partitions one authenticated agent, tenant and sender. Use a trusted local identifier for the combination. Never join across scopes.
- **messageId** is the original immutable outbound message, shared by retransmissions. **attemptId** is a fresh local ID for each physical send within the scope and message. Attach it to observations at the sender. Keep the same ID for later reads of that attempt. These are client-side correlation fields. Never substitute a response ID, a timestamp or a context ID.
- **kind** is `send`, `receipt` or `unknown`. An optional unknown marker needs the original send row. It supplies no outcome. A later linked receipt can resolve that attempt.
- **Task receipts** use taskId, optional contextId and state. Full TASK_STATE_ prefixes work. COMPLETED closes the attempt. CANCELED, REJECTED and FAILED are matched but need review. WORKING, SUBMITTED, AUTH_REQUIRED and INPUT_REQUIRED stay open until a final state arrives. This check is order-independent. Use the older event checker for arrival-order anomalies.
- **Direct message replies** use replyId instead of taskId and state. A reply proves only a response. JSONL may also put the native task, statusUpdate or message envelope in `event` instead of flat result fields. A response can omit kind when an event is present. Both camelCase and snake_case work for the outer ID fields.
- No attemptId on a receipt means unlinked. An unmatched receipt, duplicate send ID, multiple results for a message, or conflicting task data needs review. Exact repeated states on the same attempt and result are counted separately. Multiple attempts may validly resolve to the same task.
- IDs, states and source rows must be accurate. A completely omitted send cannot be discovered from receipts alone. If a journal is incomplete, **do not treat the result as clearance to retry**.

## Record automatically

For a dedicated HTTPX AsyncClient using buffered A2A 1.0 JSON-RPC, [attach sender hooks](HTTPX.md) and read the database directly with `python3 check.py reconcile --journal sender.sqlite`.

For a blocking Python call, put one wrapper around each actual dispatch. Use an existing private directory and an absolute SQLite path. No data leaves this recorder. Your own dispatch function still makes its normal request.

```python
from journal import send

async def tracked_send(handler, request, context, trusted_scope, db_path):
    return await send(db_path, trusted_scope, request.message.message_id,
                      lambda: handler.on_message_send(request, context))
```

The callback must return an A2A Task or Message protobuf, or a JSON envelope such as `{"task":{"id":"t1","contextId":"c","status":{"state":"TASK_STATE_COMPLETED"}}}`. The recorder commits the send before calling it once. A failed initial write prevents dispatch. A timeout or process loss leaves the send unresolved. Failure to store a returned receipt emits a warning and preserves the provider result. Put the recorder below any retry loop. Hidden retries inside a transport cannot be counted by a wrapper above it.

For an asynchronous flow, call `attempt = journal.begin(db_path, scope, message_id)` before dispatch, retain that reference and call `journal.observe(db_path, attempt, envelope)` on each linked event. For recovery, use the saved attempt reference and independently verified destination data. Never invent a receipt. Preserve full attempt groups when rotating the local file. Protect and expire the journal according to your data policy. It contains identifiers.

```sh
python3 journal.py /path/to/ledger.sqlite | python3 check.py reconcile -
```

For browser review, redirect the first command to a private JSONL file. This is an identifier-bearing export. The reconciliation report itself uses only file numbers and source lines.

## Automation contract

Read `schema: a2a-receipts-v1`. Exit **0** means every supplied attempt matched with no listed issues. Exit **1** means hold for review. Both return JSON on stdout. Exit **2** means input or usage error. Fail closed on invalid input, missing output or an unexpected exit. A failed or rejected task is matched but flagged. `matched` and `unresolved` count distinct send keys, while `issues` also includes orphan records and duplicate IDs. A location such as `2:4` means the fourth physical line of the second input file. Findings can overlap.

The checker never dispatches, grants retry permission, establishes billable work or proves exactly-once delivery. If evidence is missing, use an authenticated destination lookup or an authorized review. An empty lookup alone is inconclusive.

## Reproduce the crash test

[The original discussion](https://github.com/a2aproject/A2A/discussions/2753#discussioncomment-20972323) prompted this independent test. Run `python3 tests/crash_recovery.py` in the optional Python 3.11 SDK environment from the [main README](../README.md). It stops disposable gateway processes at controlled boundaries. An in-memory SDK executor counts calls independently. No provider or payment is involved.

| Local scenario | Executor calls | Unresolved | Result |
|---|---:|---:|---|
| Stop before dispatch | 0 | 1 | review |
| Stop before receiving the reply | 1 | 1 | review |
| Lost reply, then forced retry | 2 | 1 | review |
| Stop after receipt commit, read three times | 1 | 0 | ok |
| Two different completed tasks | 2 | 0 | review |

The first two cases leave the same sender-side evidence. Only the independent test counter distinguishes them.
