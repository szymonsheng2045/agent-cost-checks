# Did a second send repeat the same business action?

Run this offline with Python 3.9+ from the repository root, or choose **Try a duplicate refund** in the [browser checker](https://a2a-crucible.xyz/a2a-agent-compatibility-checker/#receipts).

```sh
python3 check.py reconcile --require-operations a2a/operations.csv
```

Expected exit 1. All three sends matched. The first request has two distinct task IDs and two destination records on lines 4 and 5. The other request is independent. This example is synthetic. No funds move.

## Two independent checks

Use [the usual send/receipt format](RECONCILE.md) with two optional columns. Keep your actual outbound messageId unchanged. Match a reply using scope, outbound messageId and attemptId. Each new send needs its own attemptId. Repeated reads retain it.

- **operationId** on each send is your stable, authorized action key. For example, two retries of refund A share a key. A second partial refund B on the same order requires another key. A queue delivery ID that changes on redelivery is unsuitable. Never infer this key from prompts, sessions, timestamps or amounts.
- **effectId** on a receipt is a distinct, verified record in the destination ledger, such as a posted refund. Use the same ID for every observation of that posting. A task ID or reply ID is insufficient. Leave this blank when unknown. If verified evidence arrives later, append the same linked receipt with its effectId. No separate lookup runs automatically.
- Both columns also accept snake_case names. IDs are opaque strings, unique within the correct scope. Partition by agent, tenant and sender and use a consistent destination namespace and action type. Don't combine unrelated ledgers. Use metadata only.

In the Python recorder, persist the key **before** sending. Retain the returned reference in your own durable job mapping. The new operation_id argument is optional on both begin and send.

```python
ref = journal.begin(db, scope, outbound_message_id, operation_id=caller_key)
# Dispatch once. Record only a response that is known to belong to this attempt.
journal.observe(db, ref, envelope, effect_id=verified_posting_id)
```

Use the [ADK fixture](../examples/adk/operations.py) to see how fresh wire IDs map to a stable caller key. Existing v0.1 logs with no such mapping can be checked for missing receipts, but cannot be reliably regrouped. If you previously put the local request key into messageId, keep that export intact. Start a new complete snapshot for native wire IDs.

## Automation and limits

The optional `operations` object appears on reports with either column or the strict flag. Without it only send/receipt coverage was checked. Use `--require-operations` in automation so a missing column cannot silently disable the business check. Exit 0 means no listed finding, 1 requires review, 2 is invalid input. Reject missing reports. See [size and format limits](RECONCILE.md).

- `requests` counts distinct scoped caller keys. `mapped_sends` and `unmapped_sends` count send rows, including duplicate rows. Missing keys or conflicting assignments require review. An orphan receipt cannot create a request.
- `with_multiple_results` counts requests linked to different task or direct reply IDs. Different responses can represent one actual action. Failed and pending tasks can also have IDs.
- `with_effect_ids` counts requests with any supplied posting evidence. It does not measure complete ledger coverage. `with_multiple_effects` counts requests with distinct supplied postings. Verify partial postings, reversals and intended splits with the destination before acting. A shared posting across separate requests also needs review.
- Findings can overlap. The report contains file numbers and line numbers. Use the same input order when following references. It never authorizes a retry, reversal or charge. This tool cannot detect an omitted send or verify the truth of a submitted posting ID.

## Reproduce the control with SQLite

```sh
python3 examples/refund_ledger.py > ledger.jsonl
python3 check.py reconcile --require-operations ledger.jsonl
```

Two temporary SQLite files model a sender and a destination. Both runs deliberately lose the first reply after commit. The destination is reopened for a verified lookup using the original wire ID. In both runs three tasks cover two caller actions. Reusing the first posting yields two ledger rows and zero requests with multiple postings. Creating a new posting yields three rows and one flagged request. The script exports the latter case. This sequential fixture does not implement concurrency control.
