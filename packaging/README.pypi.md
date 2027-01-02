# A2A Crucible

Local-first receipt reconciliation and business outcome verification for AI agent workflows. Check missing records, duplicate effects and conditional retry evidence before deciding whether to dispatch another attempt. The CLI never dispatches retries.

## Quickstart

```sh
uvx a2a-crucible watch --business-demo
```

Or use an existing Python 3.9+ environment.

```sh
python -m pip install a2a-crucible
a2a-crucible watch --business-demo
a2a-crucible reconcile --demo
```

The business demo uses a temporary local journal and synthetic data. It opens and closes a business exception and detects a duplicate effect. It makes no model calls and needs no account.

## Monitor your own workflow

Record physical sends and independently verified results in a private journal. Keep the receiver's actual operation identifier and exact request binding stable across retries. Run:

```sh
a2a-crucible watch --journal sender.sqlite --business
a2a-crucible handoff --journal sender.sqlite --lang en
```

The [receiver and recovery guide](https://github.com/szymonsheng2045/agent-cost-checks/blob/v@VERSION@/a2a/REMOTE.md) explains how to connect an authenticated read-only receiver. The [retry evidence and handoff guide](https://github.com/szymonsheng2045/agent-cost-checks/blob/v@VERSION@/a2a/RETRY.md) explains proof limits, the optional hosted heartbeat, and separate notifications for business and monitor owners.

The CLI is free, local-first, and dependency-free. A separately enabled [hosted monitor](https://a2a-crucible.xyz/a2a-receipt-monitor/) offers a no-card trial and continuous heartbeat alerts; exact business records and the detailed handoff stay on your device.

Source, versioned runbooks and examples are available in the [MIT-licensed repository](https://github.com/szymonsheng2045/agent-cost-checks).
