"""Run at examples/incidents/dropout.py in agent-cost-checks. No network or cloud account."""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

BASE = 1700000000
# Mirror the hosted status transition in milliseconds. The fixture sends no notifications.
SWEEP = "UPDATE flow SET status='offline',changed=? WHERE last>0 AND last<=? AND status!='offline' AND space IN(SELECT id FROM space WHERE expires>?)"


def sender():
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    import heartbeat
    with tempfile.TemporaryDirectory() as d, sqlite3.connect(':memory:') as db:
        db.executescript('CREATE TABLE active(reason,notified);CREATE TABLE revision(value);')
        test = Path(d) / 'synthetic'
        f = test.with_suffix('.watch.key')
        f.touch(mode=0o600)
        f.write_text('cw_' + '0' * 64)
        client = heartbeat.Heartbeat(test, db, {})
        captured = []
        with patch.object(heartbeat, 'send', lambda _, body: captured.append(body['at']) or 204):
            for second in [0, 299, 300]:
                client.tick(BASE + second, dict(attempts=0, queued=0, active=0, alerted=0))
        assert captured == [BASE, BASE + 300]
    print(json.dumps(captured), flush=True)
    time.sleep(20)


def experiment():
    # Terminate only the disposable sender after its second pulse.
    with subprocess.Popen([sys.executable, '-B', __file__, 'sender'], stdout=subprocess.PIPE, text=True) as child:
        try:
            beats = json.loads(child.stdout.readline())
            assert child.poll() is None
        finally:
            if child.poll() is None:
                child.terminate()
            child.wait(timeout=5)
    assert child.returncode != 0
    last = beats[-1] * 1000
    with sqlite3.connect(':memory:') as db:
        db.executescript("""
            CREATE TABLE space(id,expires);
            CREATE TABLE flow(space,last,status,changed);
            CREATE TABLE events(kind,at);
            CREATE TRIGGER changed AFTER UPDATE OF status ON flow WHEN new.status!=old.status
              BEGIN INSERT INTO events VALUES(new.status,new.changed); END;
        """)
        db.execute('INSERT INTO space VALUES(1,?)', (last + 86400000,))
        db.execute("INSERT INTO flow VALUES(1,?,'online',?)", (last, last))
        states = []
        for delta in (659, 660, 720):
            now = last + delta * 1000
            db.execute(SWEEP, (now, now - 660000, now))
            states.append(db.execute('SELECT status FROM flow').fetchone()[0])
        assert states == ['online', 'offline', 'offline']
        db.execute("UPDATE flow SET last=?,changed=?,status='online'", (last+750000, last+750000))
        events = [(kind, (at-last)//1000) for kind, at in db.execute('SELECT * FROM events')]
        assert events == [('offline', 660), ('online', 750)]
        print(json.dumps(dict(sender_stopped=True, pulses=beats, seconds=[659,660,720],
                              states=states, transitions=events, simulated_clock=True)))


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit("Run with assertions enabled")
    sender() if sys.argv[1:] == ['sender'] else experiment()
