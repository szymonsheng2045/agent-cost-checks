# Can a response hook count every POST?

One call to an HTTPX client can reach a transport twice. This offline test puts a counter below a retry transport and a sender journal above it. The mock returns 503 once, then 200. The mock counts requests it sees. It does not run a provider or perform a business action.

## Reproduce

Use a clean checkout and run from the repository root. Tested on Python 3.11 with HTTPX 0.29.0 and httpx-retries 0.6.0. Package installation needs network access. The probe uses an in-memory mock.

```sh
python3.11 -m venv .venv
.venv/bin/python -m pip install 'httpx==0.29.0' 'httpx-retries==0.6.0'
.venv/bin/python examples/httpx/retry_probe.py
```

| 503 policy | Client statuses | Mock calls | Journal sends | Missing replies |
|---|---|---:|---:|---:|
| Default method list, one allowed retry | 503 | 1 | 1 | 1 |
| Explicit POST opt-in inside RetryTransport | 200 | 2 | 1 | 0 |
| Default list, second explicit client call | 503 then 200 | 2 | 2 | 1 |

The middle row is a deliberate blind spot. The first and last rows treat a 503 as missing an A2A receipt. A status code cannot establish whether a write landed. Never enable POST retries on the strength of this example. The tested retry policy belongs to the third-party transport. HTTPX itself did not add this 503 retry.

## Keep a check for the next dependency change

Save this as a test in the checkout. Recreate only the configuration you want to check. Keep the mock as the innermost transport. Never supply a production client, URL or credentials.

```python
import asyncio
from httpx_retries import Retry, RetryTransport
from examples.httpx.retry_probe import probe

def local_policy(mock):
    return RetryTransport(transport=mock, retry=Retry(total=1, status_forcelist=[503]))

def test_one_hook_per_mock_call():
    counts = asyncio.run(probe(local_policy))
    assert counts["gap"] == 0, counts
```

As a negative control in the isolated test, add `allowed_methods=["POST"]` to Retry. The assertion should fail with a gap of one. Then restore your test configuration. Run the check again after a policy or dependency change. The supplied probe tests a single 503 case. A passing result does not establish coverage for timeouts, redirects, proxies or downstream execution.

[HTTPX event hooks](https://www.python-httpx.org/advanced/event-hooks/) · [RetryTransport](https://will-ockmore.github.io/httpx-retries/api/) · [Sender integration and limits](../../a2a/HTTPX.md)

If you tried a different test policy, [share a short public result](https://github.com/szymonsheng2045/agent-cost-checks/issues/new?template=field-check.yml). Keep logs and identifying data local. A later policy change can go in the same thread.
