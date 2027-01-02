# A repeated AutoGen tool call can outlive its receiver's idempotency window

Run the real AutoGen 0.7.5 AssistantAgent against ReplayChatCompletionClient. The model responses are fixed, no model API credentials or paid models are used. A local SQLite provider commits a synthetic reservation and the tool then throws a simulated acknowledgement-loss exception. The agent asks for the same operation twice. A deterministic clock advances the provider's idempotency lease.

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -r examples/autogen/requirements.txt
python examples/autogen/retry_window.py
```

| Receiver / sender behavior | Tool requests | Physical sends | Durable effects |
| --- | ---: | ---: | ---: |
| New key per physical attempt | 2 | 2 | 2 |
| Same key, receiver lease still valid | 2 | 2 | 1 |
| Same key, receiver lease expired | 2 | 2 | 2 |
| Sender holds second dispatch | 2 | 1 | 1 |

The provider's 60-second TTL and lost acknowledgement are deliberately synthetic. This measures the semantics of actual AutoGen tool execution and real SQLite transactions under specific injected failures. It does not measure model quality or claim any third-party provider has this retention policy.

A2A Crucible's local retry review treats fresh proof of the enforced same-key guarantee as a conditional candidate. After expiry it holds. If the exact effect is verified, it suppresses another dispatch. The SDK never automatically resends a request. A provider-specific fence or idempotency rule must be enforced at the destination.

[Retry evidence and handoff guide](../../a2a/RETRY.md) · [Optional independent hosted monitor](https://a2a-crucible.xyz/a2a-receipt-monitor/?utm_source=github&utm_medium=opensource&utm_campaign=autogen_retry_window)
