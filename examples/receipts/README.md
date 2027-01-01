# Five receipt checks in five files

Start with 03, then compare 04. Use **one CSV at a time**. Each file is a complete, independent synthetic snapshot. Combining them creates duplicate sends.

1. Open the [free browser checker](https://a2a-crucible.xyz/a2a-agent-compatibility-checker/#receipts) and choose one file. No account or model needed.
2. Check the result against the table. Download the report for the exact source lines.
3. Choose **Clear** before opening the next file.

| File | Matched / sends | Result | Why |
| --- | --- | --- | --- |
| 01 | 0 / 1 | review | No receipt. The sender cannot tell whether execution happened. |
| 02 | 1 / 1 | ok | Three reads show one task, with two repeat observations. |
| 03 | 1 / 2 | review | The second send succeeded. The first still has no receipt. |
| 04 | 2 / 2 | review | The first receipt arrived. Two different results now share one request. |
| 05 | 2 / 2 | ok | Two senders reused the same message ID in separate scopes. |

Prefer Python? From the [source repository](https://github.com/szymonsheng2045/agent-cost-checks), run the following command with Python 3.9 or newer.

```sh
python3 check.py reconcile examples/receipts/03-successful-retry.csv
```

Expect exit 1 for review, 0 for ok, 2 for invalid input. See expected.json for complete CLI output. These fixtures cannot establish that an operation executed or that a retry is safe. Use only de-identified metadata. Keep actual logs private.

A2A Crucible · MIT · Created with AI assistance.
