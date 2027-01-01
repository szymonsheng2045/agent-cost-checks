# A tool call, an SMTP acknowledgment, and an actual mailbox write

A reproducible smolagents 1.26.2 example using a scripted Model to invoke a real smolagents Tool, with an actual SMTP listener bound only to localhost and read-only authenticated HTTPS outcome checks. No paid model calls, external mail, external service credentials or customer data.

The isolated receiver saves and fsyncs a synthetic message, then commits an exact physical-attempt-to-record mapping. On the first attempt it deliberately disconnects before SMTP acknowledgment. The tool sees an unknown transport outcome even though a local write exists. The independent watcher sees the gateway result and an unconfirmed business outcome until the trusted destination exposes its exact file binding. It verifies the actual stored bytes against the receiver's saved size and SHA-256.

A deliberate unsafe second dispatch uses the same operation ID and Message-ID but writes a second actual local message. The watcher confirms two distinct effects and flags the duplicate business operation. On a third attempted dispatch, the sender's explicit hold-retries guard refuses the physical send. A real local mailbox retains two writes and one distinct Message-ID.

| Step | Tool observation | Actual local mailbox writes | Independent business result |
| --- | --- | ---: | --- |
| First dispatch | Acknowledgment lost | 1 | Unconfirmed until exact evidence is published |
| Destination lookup | No new dispatch | 1 | One confirmed effect |
| Deliberate second dispatch | Accepted | 2 | Two confirmed effects, one duplicate operation |
| Guarded third dispatch | Held | 2 | Duplicate remains visible; no third write |

Run from the repository root using an isolated Python 3.11+ environment and OpenSSL:

    python3 -m venv .venv
    .venv/bin/python -m pip install smolagents==1.26.2
    HF_HUB_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1 .venv/bin/python examples/smolagents-mail/verify.py

This is a deterministic tool execution test, not an evaluation of model behavior, SMTP reliability, or external recipient delivery. Actual SMTP negotiation and local file writes are used. A local SMTP acceptance does not establish delivery to an external mailbox or human readership. The trusted receiver's own exact attempt mapping is essential. An independent monitor never authorizes a resend from missing evidence.

[Business verification guide](../../a2a/BUSINESS.md) · [Open-source receipt and outcome monitor](https://a2a-crucible.xyz/a2a-receipt-monitor/?utm_source=github&utm_medium=referral&utm_campaign=smolagents-mail) · [Optional developer feedback](https://github.com/szymonsheng2045/agent-cost-checks/issues/new?template=monitor.yml). The local checker is free; the optional 24-hour no-card hosted heartbeat receives only aggregate counts and health. It is useful when a tool's destination can report authoritative findings. Please describe actual workflow friction without submitting private logs, message content, IDs or credentials.

Maintained by A2A Crucible; independent of Hugging Face. AI-assisted implementation and direct local execution testing.
