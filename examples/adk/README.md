# Which ID survived a second ADK run?

One caller wants a stock check. The first reply times out. The caller deliberately repeats the request in a lab. Later the same caller independently asks for another stock check in the same session, with exactly the same words. Which two requests belong together?

## Reproduce without a model

Download the [repository](https://github.com/szymonsheng2045/agent-cost-checks/archive/refs/tags/v0.1.0.zip), extract it and run these commands from its root. Tested on Python 3.11. Package installation uses the network. The test uses HTTPX MockTransport in memory. No API keys, remote agent, model or payment required.

```sh
python3.11 -m venv .venv
.venv/bin/python -m pip install 'google-adk[a2a]==2.17.1' 'a2a-sdk==1.4.1' 'httpx==0.29.0' 'google-genai==3.12.0'
.venv/bin/python examples/adk/lost_reply.py
```

One timeout in the log is intentional. A successful run exits 0 after checking all four comparisons. The inner CLI exits 1 on a finding. [Source](lost_reply.py) uses a real RemoteA2aAgent, non-streaming JSON-RPC and InMemoryRunner. Each invocation explicitly submits a new user message. This does not test ADK Resume or automatic transport retries.

| Explicit call | Local original request | Wire message ID | Mock task | Initially visible |
| --- | --- | --- | --- | --- |
| First | A | unique 1 | t1 | No |
| Manual repeat | A | unique 2 | t2 | Yes |
| Independent request | B | unique 3 | t3 | Yes |

All three messages had different wire IDs. The first two had no context ID. The mock keeps the first task and raises ReadTimeout before returning it. Only the test harness knows the task at this point. No side effect has been measured.

| Snapshot and grouping | Finding | Interpretation |
| --- | --- | --- |
| Initially, caller keys | missing_receipt | A still needs review despite the second response. |
| Initially, one key for the session | missing_receipt and multiple_results | False grouping of t2 and t3. They serve different requests. |
| After a simulated verified lookup, wire IDs | ok | Each wire message has a receipt. This misses the split for A. |
| After that lookup, caller keys | multiple_results | t1 and t2 both belong to A. B is separate. |

## Map this to a real sender

Before dispatch, persist a local key for the authorized request. Use a fresh attempt ID per physical send and keep a mapping to the outbound wire ID. Keep that wire ID intact. In the [offline export](../../a2a/RECONCILE.md), use the **local original request** as the normalized messageId within its trusted sender scope. A new request gets its own key even when the text is identical. Recovery reads keep the old attempt ID.

The test supplies the mapping as ground truth. It does not recover it from logs. If all you retained was a transcript, leave the relationship unknown. Avoid merging by text, time or session. No outcome here proves duplicate execution, charges or permission to retry.

For a no-install exercise, compare [two small CSV snapshots](../receipts/) with and without the late receipt. Independent example from A2A Crucible, built and tested with AI assistance.
