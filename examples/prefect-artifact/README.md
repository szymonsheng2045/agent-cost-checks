# Prefect export completion and actual file delivery

A real Prefect 3.10.0 flow produces a synthetic CSV once and enters Completed. A separate application saves the physical attempt and exact file identity, size and digest. The A2A watcher calls an authenticated loopback HTTPS read-only endpoint. Replace the bytes with wrong content of the same length, remove the artifact, and restore the original file. The Prefect flow remains Completed throughout. The independent monitor sees confirmed, failed, unconfirmed and confirmed. It does not rerun the export.

Run from the repository root using an isolated Python environment and OpenSSL:

    python3 -m venv .venv
    .venv/bin/python -m pip install prefect==3.10.0
    .venv/bin/python examples/prefect-artifact/verify.py

The script starts its own temporary loopback Prefect server and closes it. If you deliberately supply PREFECT_API_URL, it must point to a loopback /api endpoint under your control. No Prefect Cloud account, model, external email, or payment is used. Only synthetic CSV data is written.

All source identifiers, expected file checksums, and artifacts remain local. A Prefect asset or flow state and an independently durable destination artifact answer distinct questions. A readable file with expected bytes is evidence of the bound artifact; it does not prove subsequent customer access. The local monitor is free. An optional [hosted heartbeat monitor](https://a2a-crucible.xyz/a2a-receipt-monitor/?utm_source=github&utm_medium=referral&utm_campaign=prefect-artifact) receives aggregate health and counts. A 24-hour preview requires no card; eligible introductory subscribers pay US$9 first month then US$15/month.

[Business verification setup](../../a2a/BUSINESS.md) · [Optional developer feedback](https://github.com/szymonsheng2045/agent-cost-checks/issues/new?template=monitor.yml). If your workflow already uses native Prefect state hooks or asset checks, which downstream outcome still takes a manual read? Please describe the task and decision, without customer logs or credentials.

Maintained by A2A Crucible, with AI-assisted development and direct execution testing. Independent of Prefect.
