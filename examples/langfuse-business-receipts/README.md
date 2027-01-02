# Langfuse tool observations and independent business receipts

A real Langfuse Python SDK 5.4.0 creates two tool observations with a custom in-memory span exporter. The synthetic receiver commits a reservation in SQLite before the tool raises a controlled acknowledgement-loss exception. A second tool writes a real CSV; later, one character changes without changing the length. The local A2A watcher reads the receiver through authenticated loopback HTTPS, verifies the exact original attempt, and checks the file against the trusted checksum.

No Langfuse server, paid model, customer data or real business transaction is needed. The unused SDK base URL is loopback, and the actual spans are captured locally.

## Run

Requires Python 3.11+ and OpenSSL. From this repository root:

```sh
python3 -m venv .venv-lf
. .venv-lf/bin/activate
python -m pip install -r examples/langfuse-business-receipts/requirements.txt
mkdir -p /tmp/a2a-lf-demo-sdk
curl --fail --location https://github.com/szymonsheng2045/agent-cost-checks/releases/download/v0.9.0/a2a-crucible-sender.zip -o /tmp/a2a-lf-demo-sdk/sender.zip
unzip -n /tmp/a2a-lf-demo-sdk/sender.zip -d /tmp/a2a-lf-demo-sdk
PYTHONPATH=/tmp/a2a-lf-demo-sdk python examples/langfuse-business-receipts/reproduce.py
```

These commands install only the Langfuse dependency and use the versioned A2A package extracted from the public release. The experiment itself uses a private temporary directory and exits after cleanup.

## Observed result

| Tool observation | Actual receiver evidence | Local review |
| --- | --- | --- |
| Reserve: OTel ERROR after local commit | One persisted reservation, original terminal receipt recovered | Suppress duplicate |
| Write-export: completed, no span error | Initially matching file | Suppress duplicate |
| Earlier export observation unchanged | Same-length file edit fails SHA-256 comparison | Hold, business exception |
| Earlier export observation unchanged | Correct bytes restored | Two confirmed results, zero open incidents |

See [the machine-readable run](results.json). These are controlled synthetic failures with real local SQLite, files, TLS and Langfuse SDK calls. An unset OTel status is not itself proof of business success. No external model or provider was invoked. The watcher never dispatches a retry.

## Adapt to an existing application

1. Keep your existing Langfuse instrumentation. Record the stable business operation ID and physical attempt in your private sender journal before dispatch. Attach only a suitable synthetic/pseudonymous correlation key to your trace. Do not send customer records, request fingerprints or private receipt identifiers to an unapproved destination.
2. Let the receiver expose authenticated, read-only evidence for the exact attempt, independent of the observed tool status. If the only evidence is a trace or transport result, keep the outcome unconfirmed.
3. Run the local business watcher beside your journal. See the [receiver integration guide](../../a2a/REMOTE.md) and [retry review guide](../../a2a/RETRY.md).
4. For independent monitoring of a stopped watcher or owner-specific notification routing, optionally connect a [24-hour no-card hosted preview](https://a2a-crucible.xyz/a2a-receipt-monitor/?utm_source=github&utm_medium=opensource&utm_campaign=langfuse_business_receipts). The hosted service receives aggregate state; your exact evidence stays local.

If you try it with your own workflow, share only a description of the failure category and the missing evidence. No private trace export, token or business file is needed.
