# How much of a Portkey export can you price?

From the [repository root](../), run `python3 check.py portkey --demo`. This [synthetic export](demo.jsonl) intentionally returns review (exit 1).

| Rows | What happened | Included cents |
|---|---|---:|
| 1 and 2 | Different log IDs on one trace | 0.25 + 0.50 |
| 3 | First log copied into the export twice | No additional cost |
| 4 | Missing price | Unknown |
| 5 | Explicit zero price | 0 |

The known subtotal is **0.75 cents = USD 0.0075**. Counting the copy would give USD 0.0100. Dropping the second request just because the trace matched would also give a wrong result. A missing price keeps the full amount unknown.

## Check a file locally

1. In [Portkey Logs Export](https://portkey.ai/docs/aigw/product/observability/logs-export), select ID, Trace ID, Cost and Cost Currency. Optional AI Model and Created At help detect conflicting copies. Omit request and response payloads. Use a single workspace and verify that Cost is in **USD cents**.
2. Run `python3 check.py portkey export.jsonl`. Use one JSON object per line. If an export uses other names, map them locally to the fields below before running.

| Column | Accepted names |
|---|---|
| Log ID | id, log_id, ID |
| Trace | trace_id, Trace ID |
| Cost in cents | cost, Cost |
| Currency | cost_currency, Cost Currency |
| Optional comparison columns | ai_model, AI Model, created_at, Created At |

IDs must be nonempty strings. Only USD is supported. Do not use already converted dollar amounts, gateway pricing tables or per-token rates. Use nonnegative numeric costs or plain decimal strings, with up to 16 integer and 18 fractional digits. A missing trace is flagged but a known amount still contributes. Missing costs are counted separately. If all prices are absent, a key is ambiguous, or one log ID has conflicting selected fields, there is no subtotal. Distinct log IDs are retained, including retries. Never infer acceptance from a trace.

The [SDK check](../tests/sdk_replay.py) tests a mock download using portkey-ai 2.3.4. It cannot verify the field names in a particular live tenant or reconcile an invoice. Compare the result to the original data before making decisions.

Once prices are complete, you can [calculate cost per accepted item](https://a2a-crucible.xyz/monitor/) using daily totals and independently confirmed acceptance counts. Keep raw logs private.
