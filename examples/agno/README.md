# Two tool calls, how many reservations?

A regression probe for an Agno agent doing a write. Inspired by [the post-tool retry report](https://github.com/agno-agi/agno/issues/10366). This uses the real Agno run loop, a scripted HTTPX model transport and a temporary SQLite seat ledger. The model client has zero SDK retries. Agent retries are set to one. No API key, paid requests or real reservations.

## Reproduce

From the repository root on Linux or macOS with Python 3.11, in an empty virtual environment. Dependency installation needs network access. The experiment runs locally.

```sh
python3.11 -m venv .venv
.venv/bin/python -m pip install -r examples/agno/requirements.txt
.venv/bin/python examples/agno/replay.py
```

The transport requests a tool, returns a synthetic 500 after the tool commits, asks for the same operation on replay and finally answers `done`. The error and warning lines are expected. A failing assertion or a nonzero exit means the regression needs review.

| Receiver rule | Model requests | Tool calls | Replies | Committed rows | Findings |
| --- | ---: | ---: | ---: | ---: | --- |
| Unique key per attempt | 4 | 2 | 2 | 2 | Multiple results and multiple effects |
| Stable key per business operation | 4 | 2 | 2 | 1 | Multiple results only |

## Try one tool

1. Copy the probe to a test branch and replace the seat fixture with a disposable version of one write. Keep model traffic mocked. Keep this check in CI when changing retries or upgrading Agno.
2. In the tool, assign one opaque operation ID **before** the run starts. Use a fresh attempt per invocation. The local adapter in [replay.py](replay.py) projects a tool return into the journal message format. It is not a wire-level A2A trace.
3. Record a stable receiver-issued effect ID only after a committed write. A lookup returning the existing row must return the same ID. Two tool-call IDs alone cannot prove two writes. Enforce deduplication at the receiver and check payload equivalence before reusing a key. The tiny fixture uses a fixed payload.
4. Keep results-only alerts separate from verified multiple effects. Missing effect IDs leave the write count unknown. The monitor can detect evidence of duplication but cannot reverse or prevent a write.

## Keep checking

The demo discards its synthetic files. With your **own instrumented** sender journal, run this separately from the application, from the repository root.

```sh
python3 check.py watch --journal /path/to/sender.sqlite --grace 300
```

The [local watcher](../../a2a/WATCH.md#en) is free. One watcher per journal. A five-minute default grace period starts when a missing reply is first observed. Keep keys and the SQLite files private. For a later check, use a different job on another day. Repeating this fixture does not establish real adoption.

[A2A Crucible setup](https://a2a-crucible.xyz/a2a-agent-compatibility-checker/#watch) includes an optional 24-hour hosted preview without a card. It monitors the watcher itself and can notify one Slack or Discord destination. A separate subscription renews at US$15/month for up to three workflows after any introductory discount. The preview does not auto-enroll you. Only use cloud mode with approval to share timestamps, health, change markers and aggregate issue counts.

[Optional public feedback for Agno](https://github.com/szymonsheng2045/agent-cost-checks/issues/new?template=monitor.yml&title=%5Bagno%20monitor%5D%20) · Which check still needs a person, and what would replace it? Update the same issue if a later job changes the answer. Never post raw logs, keys, identifiers, personal or customer data.
