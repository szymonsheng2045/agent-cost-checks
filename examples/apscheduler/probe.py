"""MIT. Isolated APScheduler 3.x experiments; nothing is dispatched externally."""
import datetime as dt
import json
from pathlib import Path
import subprocess
import sys
import threading
import time

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.events import EVENT_JOB_EXECUTED, EVENT_JOB_SUBMITTED

UTC = dt.timezone.utc
CLI = Path(__file__).resolve().parents[1] / 'incidents/incident-check.cjs'


def check(kind, values, expected):
    result = subprocess.run(['node', str(CLI), kind], input=json.dumps(values),
                            text=True, capture_output=True, timeout=10)
    assert result.returncode in (0, 1), result.stderr
    output = json.loads(result.stdout)
    assert output['counts'] == expected, output
    return output['counts']


def past_runs(coalesce):
    # Three known deadlines, 120 seconds apart. The first is 270 seconds old,
    # the third 30 seconds old, and the fourth is 90 seconds in the future.
    now = dt.datetime.now(UTC).replace(microsecond=0)
    start = now - dt.timedelta(seconds=270)
    intended = [start + dt.timedelta(seconds=120*i) for i in range(3)]
    submitted, completed = [], []
    done = threading.Event()

    def listener(event):
        if event.code == EVENT_JOB_SUBMITTED:
            submitted.extend(event.scheduled_run_times)
        elif event.code == EVENT_JOB_EXECUTED:
            completed.append(event.scheduled_run_time)
        if len(submitted) == len(completed) == (1 if coalesce else 3):
            done.set()

    scheduler = BackgroundScheduler(timezone=UTC)
    scheduler.add_listener(listener, EVENT_JOB_EXECUTED | EVENT_JOB_SUBMITTED)
    scheduler.start(paused=True)
    try:
        scheduler.add_job(lambda: None, 'interval', seconds=120, id='synthetic',
                          start_date=start, next_run_time=start,
                          misfire_grace_time=None, coalesce=coalesce, max_instances=1)
        scheduler.resume()
        assert done.wait(5), (submitted, completed)
    finally:
        scheduler.shutdown(wait=True)
    assert set(submitted) == set(completed)
    ids = {when: f'job-{i+1}' for i, when in enumerate(intended)}
    actual = [ids[x] for x in sorted(completed)]
    expected = {'matched': 1, 'no_send': 2} if coalesce else {'matched': 3}
    counts = check('missing', ['\n'.join(ids.values()), '\n'.join(actual), '\n'.join(actual)], expected)
    print(json.dumps(dict(coalesce=coalesce, planned=len(intended), submitted=len(submitted),
                          completed=len(completed), flags=counts)))


def pulse_gap():
    # Job success, unlike the health of the scheduler thread, emits a heartbeat.
    # The observer continues outside APScheduler while it is paused.
    beats = []
    ready = threading.Event()
    lock = threading.Lock()

    def tick():
        with lock:
            beats.append(dt.datetime.now(UTC).replace(microsecond=0))
            if len(beats) >= 2:
                ready.set()

    scheduler = BackgroundScheduler(timezone=UTC)
    scheduler.add_job(tick, 'interval', seconds=1, coalesce=True, max_instances=1)
    scheduler.start()
    try:
        assert ready.wait(5)
        scheduler.pause()
        time.sleep(4.3)
        with lock:
            paused = set(beats)
        scheduler.resume()
        deadline = time.monotonic()+5
        while time.monotonic()<deadline:
            with lock:
                if set(beats)-paused:
                    break
            time.sleep(.05)
        else:
            raise RuntimeError('No post-pause heartbeat')
    finally:
        scheduler.shutdown(wait=True)
    samples = sorted(set(beats))
    assert len(samples)>=3
    gaps = [int((b-a).total_seconds()) for a,b in zip(samples,samples[1:])]
    assert max(gaps)>=3, gaps
    ts = lambda d: d.strftime('%Y-%m-%dT%H:%M:%SZ')
    values = ['\n'.join(map(ts,samples)),ts(samples[-1]),'1','3']
    # Compare the closed-gap count to observed gaps; normal scheduling jitter
    # may change short intervals. The final zero-length observation is normal.
    expected = {}
    for seconds in gaps+[0]:
        status = 'closed_gap' if seconds>=3 else ('late' if seconds>1 else 'within')
        expected[status] = expected.get(status,0)+1
    result = check('heartbeat', values, expected)
    assert result.get('closed_gap',0)>=1
    print(json.dumps(dict(interval_seconds=1, threshold_seconds=3,
                          observed_intervals=gaps, flags=result,
                          recovered=True, clock='wall time')))


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Enable assertions')
    past_runs(False)
    past_runs(True)
    pulse_gap()
