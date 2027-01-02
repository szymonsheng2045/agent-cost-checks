# Agent cost checks

**AI agent execution reliability:** reconcile outgoing tasks and receipts, verify the actual downstream result, and catch duplicate business writes or a silent watcher.

[AI Agent Failure Experiments](https://a2a-crucible.xyz/agent-failure-experiments/) collects nine controlled fault reproductions with real frameworks, measured outcomes, pinned source and explicit limits. [Versioned results JSON](examples/agent-failure-experiments-v1.json) can be used offline. The tests use synthetic business data; they do not rank frameworks or measure production failure rates.

Run the official v0.9.0 wheel without downloading and extracting a ZIP (requires [uv](https://docs.astral.sh/uv/getting-started/installation/)):

```sh
uvx --from https://github.com/szymonsheng2045/agent-cost-checks/releases/download/v0.9.0/a2a_crucible-0.9.0-py3-none-any.whl a2a-crucible watch --business-demo
```

The local demo opens an unconfirmed business result, clears it when the receiver confirms the effect, and flags a duplicate destination write. It uses no model API key or remote account. [Connect one real workflow](https://a2a-crucible.xyz/a2a-receipt-monitor/#watch) with a private sender journal, optional read-only receiver lookup and independent hosted heartbeat. The hosted trial lasts 24 hours without a card; the CLI is free under MIT.

[Langfuse observations vs actual business receipts](examples/langfuse-business-receipts/) · local SDK 5.4.0, independent SQLite and TLS verification; detect a committed write after an error and a later corrupted artifact after a completed tool span.

[Evidence-bound retry review and business handoff](a2a/RETRY.md) · v0.9.0. Classify every operation as hold, suppress or conditional candidate from exact receiver evidence. Route business-result exceptions and technical failures to separate verified destinations. Read the private handoff locally in four languages. [AutoGen reproduction](examples/autogen/) tests four receiver and sender behaviors using real local commits and fixed model responses.

[Independent business outcome verification](a2a/BUSINESS.md) · v0.9.0. Verify a file checksum, external charge or email delivery separately from the app receipt. Detect unconfirmed, failed, reversed, stale and duplicate effects; lookup progress survives restarts.

[Smolagents SMTP handoff experiment](examples/smolagents-mail/) · a real local tool call and mailbox write, with lost acknowledgment, duplicate effects and an explicit send guard.

[Remote HTTPS recovery for API, payment and email receipts](a2a/REMOTE.md). Authenticated read-only lookup for exact physical attempts, bounded batches and conservative provider projections.

[Automatic local receipt recovery and duplicate-write protection](a2a/RECOVERY.md). Run a local recovery demo, optionally protect sender dispatches and the receiver SQLite transaction, connect the read-only source to existing monitoring.

[Three offline incident checks and framework integrations](examples/incidents/) · Compare accepted jobs with sends, distinguish retries from duplicate writes and find heartbeat gaps. Includes browser tools, a dependency-free CLI and reproducible fault tests.

[Receipt monitoring](a2a/WATCH.md#en) · [持续对账与告警](a2a/WATCH.md#zh-cn) · [Alertas de conciliación](a2a/WATCH.md#es) · [Alertas de conciliação](a2a/WATCH.md#pt-br)

Try a delayed reply offline with `python3 check.py watch --demo` from source or `python3 -m a2a_crucible watch --demo` after extracting the sender ZIP. For ongoing checks keep `python3 -m a2a_crucible watch --journal sender.sqlite` running next to the recorder. Linux/macOS, Python 3.9+. Local output by default. [Share an optional field result](https://github.com/szymonsheng2045/agent-cost-checks/issues/new?template=monitor.yml) without uploading data.

[HTTPX sender setup](a2a/HTTPX.md#en) · [简体中文](a2a/HTTPX.md#zh-cn) · [Español](a2a/HTTPX.md#es) · [Português (Brasil)](a2a/HTTPX.md#pt-br)

[Download the optional sender ZIP](https://github.com/szymonsheng2045/agent-cost-checks/releases/download/v0.9.0/a2a-crucible-sender.zip). For a dedicated async A2A 1.0 JSON-RPC client, capture outgoing attempts and incoming replies without editing the peer. Run `python3 check.py reconcile --journal sender.sqlite` from this source directory. No export step.

Offline checks to run before calculating cost per task. All three work with Python 3.9+ and the standard library. No account, key or upload. [Download ZIP](https://github.com/szymonsheng2045/agent-cost-checks/archive/refs/heads/main.zip), unzip and open a terminal in the directory.

| Question | Run | What the sample reveals |
| --- | --- | --- |
| [Could a retry hide a missing receipt?](a2a/RECONCILE.md) | `python3 check.py reconcile --demo` | Two sends, one reply, first attempt unresolved |
| [Did a repeated A2A completion mean another task?](a2a/) | `python3 check.py a2a --demo` | Three observations cover two task IDs linked to one original message. |
| [Can I sum this Portkey export?](portkey/) | `python3 check.py portkey --demo` | One duplicate ID, one missing price and USD 0.0075 in known costs. |

The sample commands intentionally return **1**. Exit 0 means the selected checks found no review flags. Exit 1 means review the JSON output. Exit 2 means invalid input and no subtotal. To use real data replace `--demo` with a local JSONL path or `-` for standard input. On Windows use `py -3` in place of `python3`.

The original event and Portkey reports include aggregate counts and up to 20 example line references per finding. They omit identifiers, prompts and responses. Use a metadata-only export and keep it private. For those two commands, limit each input to 100,000 lines and 4 MB per line. For reconcile, use up to 8 files, 50,000 rows and 8 MiB combined. Run on a complete scope to catch overlap across files. No events or telemetry are sent.

## Catch a lost reply

A second send can complete while the first has no receipt. Start with the [browser checker](https://a2a-crucible.xyz/a2a-agent-compatibility-checker/#receipts) or run `python3 check.py reconcile sends.csv receipts.jsonl`. [Record sends automatically](a2a/RECONCILE.md) with the optional SQLite journal. Reconciliation includes every finding and file/line position. The earlier `a2a` command checks visible events only. It cannot tell whether every send has a receipt.

## One business request, different wire IDs

[Check for multiple results or destination postings](a2a/OPERATIONS.md) with a stable caller key. Run `python3 check.py reconcile --require-operations a2a/operations.csv`. Expect three matches, two business requests, one flagged request and exit 1. A [local SQLite control](examples/refund_ledger.py) tests both a reused and a new posting.

## Try a failure case

- [HTTPX transport probe](examples/httpx/) compares request hooks with calls below an opt-in 503 retry layer. Includes a regression test for your next policy change.
- [Celery handoff](examples/celery/) runs two worker processes to show why a successful retry can leave one missing reply.


- [Five independent CSV snapshots](examples/receipts/) cover a lost reply, three reads, a manual retry, a late receipt and separate senders.
- [Google ADK experiment](examples/adk/) compares wire IDs, one session key and a caller-owned request ID across three explicit runs. No model required.

## Reproduce the tests

    python3 -m unittest discover -s tests -v

Optional SDK checks use an isolated Python 3.11 environment with `a2a-sdk==1.4.1` and `portkey-ai==2.3.4`. Installing packages requires internet. Running the checks is local.

    python3 tests/local_agent.py
    python3 tests/sdk_replay.py

The first runs an in-memory counter through the A2A SDK. The second serializes A2A envelopes and exercises a mocked Portkey download. No paid model was called. The examples are synthetic. Neither check proves that work was accepted or money was charged.

Maintained by [szymonsheng2045](https://github.com/szymonsheng2045) at A2A Crucible. Developed with AI assistance. Independent of the A2A Project and Portkey. [MIT](LICENSE).
