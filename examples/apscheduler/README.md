# APScheduler: distinguish skipped deadlines and a silent scheduler

Two scenarios run on APScheduler 3.11.2 and Python 3.11.15 with Node.js installed for the existing offline incident checker. No external job is run. The scheduler starts paused with three deliberately overdue interval times and resumes with unlimited misfire grace.

```sh
# In an empty virtual environment, from the repository root
python3 -m pip install -r examples/apscheduler/requirements.txt
python3 examples/apscheduler/probe.py
```

| Recovery policy | Expected timestamps | Submitted | Completed | Missing among the expected timestamps |
|---|---:|---:|---:|---:|
| coalesce=False | 3 | 3 | 3 | 0 |
| coalesce=True | 3 | 1 | 1 | 2 |

Coalescing is intended scheduler behavior. Whether the two bypassed deadlines are incidents depends on the business contract. The independent expected list is generated before scheduler recovery. The comparison maps submission and success events to the original scheduled timestamps, rather than inferring IDs from callback counts.

A second experiment schedules a one-second callback, pauses the scheduler for roughly four seconds, then resumes it. Actual timestamped callbacks show a gap exceeding a three-second threshold, followed by recovery. Seconds are rounded down for the UTC input format; regular scheduling jitter can change individual measured intervals. These are local timing tests. Cloud alert delivery and production incident frequency require separate measurement.

See the [APScheduler misfire and coalescing documentation](https://apscheduler.readthedocs.io/en/stable/userguide.html#missed-job-executions-and-coalescing).

## Use your own data

- [Missing agent task checker](https://a2a-crucible.xyz/agent-missing-task-checker/): for one closed observation window, paste IDs from the independently expected deadline/business-job list, EVENT_JOB_SUBMITTED scheduled timestamps and EVENT_JOB_EXECUTED scheduled timestamps. Take timezone, scope and stable job ID into account. If a failed job emits a terminal receipt, retain that state separately. This calculator checks whether evidence exists.
- [Heartbeat gap calculator](https://a2a-crucible.xyz/heartbeat-monitor-calculator/): paste UTC arrival timestamps from the *observer* of successful pings, expected interval and full timeout. It flags closed and still-open gaps. Choose the job-specific interval. The 3-second threshold here is only for the experiment.

Offline templates are [missing.json](../incidents/missing.json) and [heartbeat.json](../incidents/heartbeat.json). Use `node ../incidents/incident-check.cjs missing < input.json` or `node ../incidents/incident-check.cjs heartbeat < input.json` from this folder.

## Ongoing monitoring and field feedback

The [journal guide](../incidents/monitor-input.md) explains how to monitor actual agent sends/receipts and the watcher itself. A completed scheduled callback may contain multiple agent attempts. Instrument those attempts inside the job with their own stable business keys. The A2A hosted watcher currently consumes receipt-monitor health and aggregate issue counts. Keep intended schedule and business result checks alongside it.

If you have a job that needs every individual deadline, [field feedback](https://github.com/szymonsheng2045/agent-cost-checks/issues/new?template=monitor.yml&title=%5BAPScheduler%20receipt%20monitor%5D%20) would help us understand which source records expected work and which incident still needs a person to resolve it. Counts and general descriptions are sufficient.

Maintained by the A2A Crucible author with AI assistance. MIT licensed.
